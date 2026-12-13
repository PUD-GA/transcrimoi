// Experimental one-process ASR + diarization worker. The Python controller
// remains responsible for validation, checkpoints, attribution and exports.
#include "protocol_json.hpp"
#include "audio_io.hpp"
#include "ggml_graph.hpp"
#include "model.hpp"
#include "parakeet_capi.h"
#include "silero_vad.hpp"
#include "transcription_json.hpp"
#include "vad_segmenter.hpp"

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <limits>
#include <locale>
#include <memory>
#include <sstream>
#include <thread>
#ifdef _WIN32
#include <windows.h>
#include "dr_wav.h"
#else
#include <cerrno>
#include <poll.h>
#include <unistd.h>
#endif

namespace fs = std::filesystem;
using Clock = std::chrono::steady_clock;
namespace tc {
constexpr size_t kMaxLine = 4096;
constexpr size_t kMaxRequest = 65536;

struct Failure : std::runtime_error {
    std::string code;
    Failure(std::string c, const std::string& message) : std::runtime_error(message), code(std::move(c)) {}
};

static std::string json_quote(const std::string& value) {
    std::string out;
    pk::append_json_string(out, value);
    return out;
}

static fs::path absolute_path(const Json& value) {
    const std::string name = value.str();
    if (name.empty() || name.find('\0') != std::string::npos) throw ProtocolError("Invalid file path");
    fs::path path = fs::u8path(name);
    if (!path.is_absolute()) throw ProtocolError("Absolute file path required");
    return path;
}

struct Request {
    std::string run_id;
    fs::path audio, directory;
    std::vector<std::string> phases;
    std::map<std::string, fs::path> models;
    int threads = 4;
    unsigned ack_timeout = 30;
};

static std::string read_request(const fs::path& path) {
    if (!path.is_absolute()) throw ProtocolError("Request path must be absolute");
    std::ifstream input(path, std::ios::binary);
    if (!input) throw ProtocolError("Cannot open request");
    std::string data(kMaxRequest + 1, '\0');
    input.read(&data[0], (std::streamsize)data.size());
    data.resize((size_t)input.gcount());
    if (data.size() > kMaxRequest) throw ProtocolError("Request too long");
    if (input.bad()) throw ProtocolError("Cannot read request");
    return data;
}

static Request request_from(const Json& value) {
    value.keys({"protocol_version", "run_id", "job_id", "audio_path", "work_dir", "phases", "models", "threads_asr", "ack_timeout_seconds"});
    value.at("protocol_version").uint(1, 1);
    Request request;
    request.run_id = value.at("run_id").str();
    if (!hex_id(request.run_id, 32) || !hex_id(value.at("job_id").str(), 64)) throw ProtocolError("Invalid request identity");
    request.audio = absolute_path(value.at("audio_path"));
    request.directory = absolute_path(value.at("work_dir"));
    const Json& phases = value.at("phases");
    if (phases.kind != Json::array) throw ProtocolError("Expected phases array");
    for (const Json& phase : phases.items) request.phases.push_back(phase.str());
    if (request.phases != std::vector<std::string>{"asr"} && request.phases != std::vector<std::string>{"diarization"} &&
        request.phases != std::vector<std::string>{"asr", "diarization"}) throw ProtocolError("Invalid phase selection");
    std::set<std::string> roles;
    for (const auto& phase : request.phases) {
        if (phase == "asr") { roles.insert("asr"); roles.insert("vad"); }
        else roles.insert("diarization");
    }
    value.at("models").keys(roles);
    for (const auto& role : roles) request.models[role] = absolute_path(value.at("models").at(role));
    request.threads = (int)value.at("threads_asr").uint(1, 1024);
    request.ack_timeout = (unsigned)value.at("ack_timeout_seconds").uint(1, 300);
    if (!fs::is_directory(request.directory)) throw ProtocolError("Run directory does not exist");
    for (const auto& phase : request.phases) {
        const fs::path output = request.directory / (phase + ".json");
        if (fs::exists(output) || fs::exists(fs::path(output).concat(".part"))) throw ProtocolError("Run output already exists");
    }
    return request;
}

struct Events {
    std::string run_id;
    uint64_t seq = 0;
    uint64_t emit(const std::string& event, const std::string& fields = "") {
        if (seq == 9007199254740991ULL) throw ProtocolError("Event sequence exhausted");
        std::string line = "TRANSCRIMOI_ENGINE {\"protocol_version\":1,\"run_id\":" + json_quote(run_id) +
            ",\"seq\":" + std::to_string(++seq) + ",\"event\":" + json_quote(event) + fields + "}\n";
        if (line.size() > kMaxLine) throw ProtocolError("Event too long");
        if (std::fwrite(line.data(), 1, line.size(), stderr) != line.size() || std::fflush(stderr) != 0)
            throw Failure("output_io", "Cannot write engine event");
        return seq;
    }
    void progress(const std::string& phase, const char* stage, double done, double total) {
        std::ostringstream fields;
        fields.imbue(std::locale::classic());
        fields << ",\"phase\":" << json_quote(phase) << ",\"stage\":" << json_quote(stage)
               << ",\"completed\":" << std::setprecision(12) << done << ",\"total\":" << total;
        emit("progress", fields.str());
    }
};

// Read stdin without an unjoinable reader thread or an unbounded line buffer.
// Calls are made at phase boundaries and progress callbacks. A supervisor must
// still force-stop a model load/compute that does not reach a cancellation point.
class Control {
    std::string run_id, pending, phase;
    uint64_t result_seq = 0;
    bool acknowledged = false;

    void command(const std::string& line) {
        Json value = JsonParser(line).parse();
        std::string kind = value.at("command").str();
        value.keys(kind == "ack_result" ? std::set<std::string>{"protocol_version", "run_id", "command", "phase", "result_seq"}
                                         : std::set<std::string>{"protocol_version", "run_id", "command"});
        value.at("protocol_version").uint(1, 1);
        if (value.at("run_id").str() != run_id) throw ProtocolError("Control command belongs to another run");
        if (kind == "cancel") throw Failure("cancelled", "Controller requested cancellation");
        if (kind != "ack_result" || result_seq == 0 || value.at("phase").str() != phase ||
            value.at("result_seq").uint(1, 9007199254740991ULL) != result_seq)
            throw ProtocolError("Unexpected result acknowledgement");
        result_seq = 0;
        acknowledged = true;
    }
    void consume(const char* data, size_t count) {
        for (size_t i = 0; i < count; ++i) {
            char c = data[i];
            if (pending.size() + 1 > kMaxLine) throw ProtocolError("Control command too long");
            if (c == '\n') { command(pending); pending.clear(); }
            else pending += c;
        }
    }
public:
    explicit Control(std::string id) : run_id(std::move(id)) {}
    void check() {
        // Bound work per check, even if a misbehaving controller keeps writing.
        for (unsigned batch = 0; batch < 4; ++batch) {
            char data[1024];
            size_t count = 0;
#ifdef _WIN32
            HANDLE handle = GetStdHandle(STD_INPUT_HANDLE);
            DWORD available = 0, received = 0;
            if (!PeekNamedPipe(handle, nullptr, 0, nullptr, &available, nullptr))
                throw Failure("cancelled", "Controller input closed or is not a pipe");
            if (!available) return;
            if (!ReadFile(handle, data, (DWORD)std::min<size_t>(sizeof(data), available), &received, nullptr) || !received)
                throw Failure("cancelled", "Controller input closed");
            count = received;
#else
            pollfd descriptor{STDIN_FILENO, POLLIN, 0};
            int ready = poll(&descriptor, 1, 0);
            if (ready < 0 && errno == EINTR) return;
            if (ready < 0) throw Failure("cancelled", "Cannot poll controller input");
            if (!ready) return;
            ssize_t received = read(STDIN_FILENO, data, sizeof(data));
            if (received < 0 && errno == EINTR) return;
            if (received <= 0) throw Failure("cancelled", "Controller input closed");
            count = (size_t)received;
#endif
            consume(data, count);
            // Return after an ACK so EOF immediately following the last ACK does
            // not erase a successfully committed final result.
            if (acknowledged) return;
        }
    }
    void wait_ack(const std::string& result_phase, uint64_t seq, unsigned seconds) {
        phase = result_phase;
        result_seq = seq;
        acknowledged = false;
        const auto deadline = Clock::now() + std::chrono::seconds(seconds);
        while (!acknowledged) {
            check();
            if (Clock::now() >= deadline) throw ProtocolError("Result acknowledgement timed out");
            if (!acknowledged) std::this_thread::sleep_for(std::chrono::milliseconds(20));
        }
        acknowledged = false;
    }
};

// Declare before model objects: destruction order guarantees that all model
// weights/streams disappear before the global backend is freed or reconfigured.
struct BackendScope {
    ~BackendScope() { pk::shutdown_backend(); pk::set_num_threads(0); }
};

static bool load_work_audio(const fs::path& path, pk::Audio& audio) {
#ifdef _WIN32
    // Les requêtes transportent de l'UTF-8 ; fopen_s(char*) utilise l'ACP.
    // Employer l'API wchar de dr_wav, sans changer les CLI de référence ni
    // ajouter une copie de tout le WAV encodé en mémoire.
    unsigned channels = 0, rate = 0;
    drwav_uint64 frames = 0;
    struct FreePcm { void operator()(float* p) const { drwav_free(p, nullptr); } };
    std::unique_ptr<float, FreePcm> pcm(drwav_open_file_and_read_pcm_frames_f32_w(
        path.c_str(), &channels, &rate, &frames, nullptr));
    if (!pcm || channels != 1 || rate != 16000) return false;
    audio.samples.assign(pcm.get(), pcm.get() + frames);
    audio.sample_rate = 16000;
    return true;
#else
    return pk::load_audio_16k_mono(path.u8string(), audio);
#endif
}

static std::string asr(const Request& request, Events& events, Control& control) {
    BackendScope backend;
    pk::set_num_threads(request.threads);
    events.progress("asr", "loading", 0, 1);
    control.check();
    auto model = pk::Model::load(request.models.at("asr").u8string());
    if (!model) throw Failure("model_load", "Cannot load ASR model");
    control.check();
    std::string message;
    auto vad = pk::SileroVad::load(request.models.at("vad").u8string(), &message);
    if (!vad) throw Failure("model_load", "Cannot load VAD model: " + message);
    control.check();
    pk::Audio audio;
    if (!load_work_audio(request.audio, audio)) throw Failure("inference", "Cannot read working WAV (mono 16 kHz)");
    auto options = pk::default_segmenter_opts(pk::VadKind::kSilero);
    options.max_seg_sec = 30;
    pk::Model::VadProbabilityFn probabilities = [&](const std::vector<float>& pcm) {
        control.check();
        auto result = vad->probabilities(pcm.data(), pcm.size(), 16000);
        if (result.empty() && !pcm.empty()) throw Failure("inference", "Silero VAD failed");
        return result;
    };
    pk::Model::ProgressFn progress = [&](const char* stage, size_t done, size_t total) {
        control.check();
        events.progress("asr", stage, (double)done, (double)total);
    };
    auto result = model->transcribe_pcm_vad_with_timestamps(audio.samples, audio.sample_rate, pk::Decoder::kTDT,
        "", options, &probabilities, pk::WordFilter(), progress);
    const auto& config = model->config();
    float frame_sec = (float)config.hop_length * (float)config.subsampling_factor / (float)config.sample_rate;
    return pk::transcription_to_json(result, frame_sec) + "\n";
}

static std::string diarization(const Request& request, Events& events, Control& control) {
    BackendScope backend;
    pk::set_num_threads(0);  // Preserve the standalone diarize executable's policy.
    events.progress("diarization", "loading", 0, 1);
    control.check();
    std::unique_ptr<parakeet_ctx, decltype(&parakeet_capi_free)> context(
        parakeet_capi_load(request.models.at("diarization").u8string().c_str()), parakeet_capi_free);
    if (!context) throw Failure("model_load", std::string("Cannot load diarization model: ") + parakeet_capi_load_error());
    if (parakeet_capi_model_kind(context.get()) != PARAKEET_MODEL_KIND_DIARIZATION)
        throw Failure("model_load", "Not a diarization model");
    control.check();
    pk::Audio audio;
    if (!load_work_audio(request.audio, audio)) throw Failure("inference", "Cannot read working WAV (mono 16 kHz)");
    if (audio.samples.size() > (size_t)std::numeric_limits<int>::max()) throw Failure("inference", "Audio too long for reference diarization API");
    std::unique_ptr<parakeet_diar_stream, decltype(&parakeet_capi_diarize_stream_free)> stream(
        parakeet_capi_diarize_stream_begin_latency(context.get(), PARAKEET_DIAR_LATENCY_MODEL), parakeet_capi_diarize_stream_free);
    if (!stream) throw Failure("inference", parakeet_capi_last_error(context.get()));
    std::vector<parakeet_diar_segment> all;
    const int count = (int)audio.samples.size();
    float reported = -1;
    auto report = [&]() {
        const float done = parakeet_capi_diarize_stream_time(stream.get());
        if (done == reported) return;
        reported = done;
        events.progress("diarization", "diarization", std::min<double>(done, count / 16000.0), count / 16000.0);
    };
    report();
    for (int offset = 0; offset < count || offset == 0;) {
        control.check();
        int length = std::min(1600, count - offset);
        parakeet_diar_segment* raw = nullptr;
        int n = 0;
        int status = parakeet_capi_diarize_stream_feed(stream.get(), audio.samples.data() + offset, length,
                                                     offset + length >= count, &raw, &n);
        std::unique_ptr<parakeet_diar_segment, decltype(&parakeet_capi_free_diar_segments)> segments(raw, parakeet_capi_free_diar_segments);
        if (status != 0) throw Failure("inference", parakeet_capi_last_error(context.get()));
        if (n > 0) all.insert(all.end(), raw, raw + n);
        report();
        if (offset + length >= count) break;
        offset += length;
    }
    std::sort(all.begin(), all.end(), [](const auto& a, const auto& b) {
        return a.start != b.start ? a.start < b.start : a.speaker < b.speaker;
    });
    std::ostringstream json;
    json.imbue(std::locale::classic());
    json << "{\"speakers\":8,\"segments\":[" << std::fixed << std::setprecision(2);
    for (size_t i = 0; i < all.size(); ++i)
        json << (i ? "," : "") << "{\"speaker\":" << all[i].speaker << ",\"start\":" << all[i].start << ",\"end\":" << all[i].end << "}";
    json << "]}\n";
    return json.str();
}

static void publish(const fs::path& output, const std::string& result) {
    fs::path partial = fs::path(output).concat(".part");
    try {
        std::ofstream file(partial, std::ios::binary);
        if (!file) throw Failure("output_io", "Cannot create temporary result");
        file.write(result.data(), (std::streamsize)result.size());
        file.flush();
        if (!file) throw Failure("output_io", "Cannot write temporary result");
        file.close();
        if (!file) throw Failure("output_io", "Cannot close temporary result");
        // Hard-link publication, like Python's no-overwrite export: atomic and
        // never replaces an existing result. Requires a local filesystem with
        // hard-link support (normal NTFS/ext4/APFS work directories).
        fs::create_hard_link(partial, output);
        std::error_code cleanup;
        fs::remove(partial, cleanup);  // A locked leftover is not a checkpoint.
    } catch (const std::exception& error) {
        std::error_code cleanup;
        fs::remove(partial, cleanup);
        throw Failure("output_io", error.what());
    }
}

static int execute(const std::vector<std::string>& arguments) {
    if (arguments.size() == 2 && arguments[1] == "capabilities") {
        std::cout << "{\"component\":\"transcrimoi-engine\",\"experimental\":true,\"protocol_versions\":[1],"
                     "\"phases\":[\"asr\",\"diarization\"],\"max_request_bytes\":65536,\"max_line_bytes\":4096}\n";
        return 0;
    }
    Events events;
    std::string phase;
    try {
        if (arguments.size() != 4 || arguments[1] != "run" || arguments[2] != "--request")
            throw ProtocolError("Usage: transcrimoi-engine capabilities | run --request <absolute.json>");
        Json value = JsonParser(read_request(fs::u8path(arguments[3]))).parse();
        const std::string id = value.at("run_id").str();
        if (hex_id(id, 32)) events.run_id = id;
        Request request = request_from(value);
        Control control(request.run_id);
        for (const auto& next : request.phases) {
            phase = next;
            control.check();
            events.emit("phase_started", ",\"phase\":" + json_quote(phase));
            std::string result = phase == "asr" ? asr(request, events, control) : diarization(request, events, control);
            control.check();
            publish(request.directory / (phase + ".json"), result);
            uint64_t seq = events.emit("result_ready", ",\"phase\":" + json_quote(phase) + ",\"artifact\":" + json_quote(phase + ".json") +
                                      ",\"bytes\":" + std::to_string(result.size()));
            control.wait_ack(phase, seq, request.ack_timeout);
            phase.clear();
        }
        events.emit("completed");
        return 0;
    } catch (const std::exception& error) {
        std::string code = "inference";
        if (dynamic_cast<const ProtocolError*>(&error)) code = "protocol";
        if (auto failure = dynamic_cast<const Failure*>(&error)) code = failure->code;
        std::fprintf(stderr, "transcrimoi-engine diagnostic: %s\n", json_quote(error.what()).c_str());
        if (!events.run_id.empty()) {
            try { events.emit("error", ",\"phase\":" + (phase.empty() ? std::string("null") : json_quote(phase)) + ",\"code\":" + json_quote(code)); }
            catch (...) {} // Preserve the original failure if stderr itself broke.
        }
        return code == "cancelled" ? 130 : code == "protocol" ? 2 : 1;
    }
}
} // namespace tc

#ifdef _WIN32
int wmain(int argc, wchar_t** argv) {
    std::vector<std::string> arguments;
    for (int i = 0; i < argc; ++i) arguments.push_back(fs::path(argv[i]).u8string());
    return tc::execute(arguments);
}
#else
int main(int argc, char** argv) { return tc::execute(std::vector<std::string>(argv, argv + argc)); }
#endif
