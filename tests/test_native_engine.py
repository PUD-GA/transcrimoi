"""Tests opt-in du binaire expérimental, jamais des doubles présentés comme natifs.

TRANSCRIMOI_TEST_ENGINE=/chemin/transcrimoi-engine active les tests sans modèles.
TRANSCRIMOI_TEST_ENGINE_MODELS=1 ajoute les essais avec les modèles verrouillés.
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import uuid
from unittest.mock import patch
import wave

from tests.paths import ROOT
from tests.tools.probe_unified_engine import make_request, run_native_request
from tests.tools.api_client import run_api
from transcrimoi.backend import Backend, UnifiedBackend
from transcrimoi.engine_protocol import PREFIX, parse_event
from transcrimoi.job import Job
from transcrimoi.process import Cancelled, ProcessError
from transcrimoi.storage import read_json, sha256_file, write_json

ENGINE = os.environ.get("TRANSCRIMOI_TEST_ENGINE")


@unittest.skipUnless(ENGINE, "Moteur expérimental : définir TRANSCRIMOI_TEST_ENGINE")
class NativeEngineProtocolTests(unittest.TestCase):
    def setUp(self):
        self.engine = Path(ENGINE).resolve()
        self.temp = tempfile.TemporaryDirectory(prefix="engine été ")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.directory = self.root / "travail 🗂"
        self.directory.mkdir()
        self.request = {"protocol_version": 1, "run_id": "a" * 32, "job_id": "b" * 64,
                        "audio_path": str(self.root / "audio.wav"), "work_dir": str(self.directory),
                        "phases": ["asr"], "models": {"asr": str(self.root / "absent-asr.gguf"),
                                                     "vad": str(self.root / "absent-vad.gguf")},
                        "threads_asr": 4, "ack_timeout_seconds": 1}

    def launch(self, raw=None, control=None, close_input=False):
        path = self.root / "request.json"
        path.write_bytes(raw if raw is not None else json.dumps(self.request).encode())
        with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
            process = subprocess.Popen([str(self.engine), "run", "--request", str(path)],
                                       stdin=subprocess.PIPE, stdout=out, stderr=err)
            try:
                if control is not None:
                    process.stdin.write(control)
                    process.stdin.flush()
                if close_input:
                    process.stdin.close()
                code = process.wait(timeout=10)
                err.seek(0)
                logs = err.read()
                events = [parse_event(line) for line in logs.splitlines() if line.startswith(PREFIX)]
                return code, events
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
                if not process.stdin.closed:
                    process.stdin.close()

    def test_capabilities_without_models(self):
        result = subprocess.run([str(self.engine), "capabilities"], capture_output=True, check=True, timeout=10)
        value = json.loads(result.stdout)
        self.assertEqual(value["component"], "transcrimoi-engine")
        self.assertEqual(value["protocol_versions"], [1])
        self.assertTrue(value["experimental"])

    def test_valid_unicode_request_reaches_expected_missing_model_error(self):
        for ensure_ascii in (True, False):
            with self.subTest(ensure_ascii=ensure_ascii):
                code, events = self.launch(json.dumps(self.request, ensure_ascii=ensure_ascii).encode())
                self.assertEqual(code, 1)
                self.assertEqual(events[0]["event"], "phase_started")
                self.assertEqual(events[-1]["code"], "model_load")

    def test_invalid_request_fields_are_rejected_before_loading(self):
        valid = dict(self.request)
        for change in ({"protocol_version": 2}, {"protocol_version": True}, {"threads_asr": True},
                       {"threads_asr": 0}, {"threads_asr": 1025}, {"threads_asr": 1.5},
                       {"ack_timeout_seconds": 0}, {"ack_timeout_seconds": 301},
                       {"phases": []}, {"phases": ["diarization", "asr"]},
                       {"phases": ["asr", "asr"]}, {"work_dir": "relative"},
                       {"job_id": "x" * 64}, {"extra": "refusé"},
                       {"audio_path": "/bad\u0000path"}, {"models": {}}):
            self.request = {**valid, **change}
            with self.subTest(change=change):
                code, events = self.launch()
                self.assertEqual(code, 2)
                self.assertFalse(any(item["event"] == "phase_started" for item in events))

    def test_duplicate_keys_malformed_utf8_and_unpaired_surrogates(self):
        valid = json.dumps(self.request).encode()
        for raw in (valid.replace(b'"protocol_version": 1', b'"protocol_version": 1, "protocol_version": 1'),
                    valid.replace(b'"audio_path": "', b'"audio_path": "\xff'),
                    valid.replace(b'"audio_path": "', b'"audio_path": "\\ud800'),
                    valid + b"{}", b"{" * 100, b" " * 65537):
            with self.subTest(prefix=raw[:30]):
                code, _ = self.launch(raw)
                self.assertEqual(code, 2)

    def test_existing_result_or_partial_is_never_overwritten(self):
        for name in ("asr.json", "asr.json.part"):
            path = self.directory / name
            path.write_bytes(b"sentinel")
            code, events = self.launch()
            self.assertEqual(code, 2)
            self.assertEqual(path.read_bytes(), b"sentinel")
            self.assertEqual(events[-1]["code"], "protocol")
            path.unlink()

    def test_early_ack_wrong_run_and_overlong_control_fail(self):
        for control in (
                {"command": "ack_result", "phase": "asr", "result_seq": 1},
                {"command": "cancel", "run_id": "c" * 32}, {"command": "unknown"}):
            value = {"protocol_version": 1, "run_id": "a" * 32, **control}
            with self.subTest(control=control):
                code, events = self.launch(control=json.dumps(value).encode() + b"\n")
                self.assertEqual(code, 2)
                self.assertEqual(events[-1]["code"], "protocol")
        code, events = self.launch(control=b"x" * 4097 + b"\n")
        self.assertEqual(code, 2)
        self.assertEqual(events[-1]["code"], "protocol")

    def test_parent_eof_cancels_without_publishing_a_result(self):
        code, events = self.launch(close_input=True)
        self.assertEqual(code, 130)
        self.assertEqual(events[-1]["code"], "cancelled")
        self.assertFalse((self.directory / "asr.json").exists())


@unittest.skipUnless(ENGINE and os.environ.get("TRANSCRIMOI_TEST_ENGINE_MODELS") == "1",
                     "Essais natifs réels : activer le moteur et TRANSCRIMOI_TEST_ENGINE_MODELS=1")
class NativeEngineModelTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="engine modèles été ")
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.engine = Path(ENGINE).resolve()
        self.backend = Backend.verified(ROOT)
        self.audio = self.directory / "silence.wav"
        with wave.open(str(self.audio), "wb") as audio:
            audio.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            audio.writeframes(b"\0\0" * 16000)

    def run_engine(self, *, phases=("asr", "diarization"), missing_diar=False, acknowledge=True):
        request = make_request(self.backend, self.audio, self.directory, phases=phases)
        request["ack_timeout_seconds"] = 1
        if missing_diar:
            request["models"]["diarization"] = str(self.directory / "absent.gguf")
        return run_native_request(self.engine, request, self.directory, acknowledge=acknowledge)

    def test_combined_real_inference_has_two_validated_checkpoints(self):
        report = self.run_engine()
        self.assertEqual(report["returncode"], 0)
        self.assertEqual(set(report["checkpoints"]), {"asr", "diarization"})
        self.assertEqual(report["events"][-1]["event"], "completed")

    def test_asr_loads_vad_weights_from_a_unicode_model_path(self):
        # Reproduit la réouverture des poids après l'en-tête GGUF sur Windows.
        # Seul le petit modèle VAD est copié, pas les gros poids ASR/diarisation.
        models = self.directory / "modèles été 🗂"
        models.mkdir()
        vad = models / "silero été.gguf"
        shutil.copy2(self.backend.vad_model, vad)
        request = make_request(self.backend, self.audio, self.directory, phases=("asr",))
        request["models"]["vad"] = str(vad.resolve())
        report = run_native_request(self.engine, request, self.directory)
        self.assertEqual(report["returncode"], 0, report)
        self.assertEqual(set(report["checkpoints"]), {"asr"})
        self.assertEqual(report["events"][-1]["event"], "completed")

    def test_failure_after_asr_keeps_its_validated_checkpoint(self):
        report = self.run_engine(missing_diar=True)
        self.assertEqual(report["returncode"], 1)
        self.assertEqual(set(report["checkpoints"]), {"asr"})
        self.assertEqual(report["events"][-1]["code"], "model_load")
        self.assertEqual(set(read_json(self.directory / "probe-checkpoints.json")["completed"]), {"asr"})
        self.assertFalse((self.directory / "diarization.json").exists())

    def test_ack_timeout_does_not_start_diarization_or_create_a_checkpoint(self):
        report = self.run_engine(acknowledge=False)
        self.assertEqual(report["returncode"], 2)
        self.assertEqual(report["events"][-1]["code"], "protocol")
        self.assertFalse(report["checkpoints"])
        self.assertFalse(any(e["event"] == "phase_started" and e["phase"] == "diarization" for e in report["events"]))

    def test_diarization_only_does_not_load_or_repeat_asr(self):
        report = self.run_engine(phases=("diarization",))
        self.assertEqual(report["returncode"], 0)
        self.assertEqual(set(report["checkpoints"]), {"diarization"})
        self.assertFalse((self.directory / "asr.json").exists())

    def test_asr_only_can_complete_without_a_diarization_model(self):
        report = self.run_engine(phases=("asr",))
        self.assertEqual(report["returncode"], 0)
        self.assertEqual(set(report["checkpoints"]), {"asr"})
        self.assertFalse((self.directory / "diarization.json").exists())


@unittest.skipUnless(ENGINE and os.environ.get("TRANSCRIMOI_TEST_ENGINE_MODELS") == "1" and shutil.which("ffmpeg"),
                     "Intégration Job native : moteur, modèles et FFmpeg requis")
class NativeEngineJobTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="job natif été ")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = ROOT / "vendor/parakeet.cpp/tests/fixtures/speech.wav"
        self.work, self.output = self.root / "work", self.root / "out.srt"
        engine = Path(ENGINE).resolve()
        explicit = os.environ.get("TRANSCRIMOI_TEST_ENGINE_BUILD")
        if explicit:
            manifest = Path(explicit)
        else:
            manifest = next((parent / "engine-build.json" for parent in engine.parents
                             if (parent / "engine-build.json").is_file()), None)
        if manifest is None:
            self.fail("Manifeste engine-build.json requis ; définir TRANSCRIMOI_TEST_ENGINE_BUILD")
        self.manifest = manifest.resolve()
        self.backend = UnifiedBackend.verified(ROOT, self.manifest)
        self.assertEqual(self.backend.engine, engine)
        self.job = Job(self.backend)

    def runs(self):
        return [read_json(path) for path in sorted((self.work / "engine-runs").glob("*/request.json"))]

    def test_real_job_matches_legacy_and_reexports_without_restarting_engine(self):
        result = self.job.run(self.source, self.output, self.work)
        state = read_json(self.work / "state.json")
        self.assertEqual([run["phases"] for run in self.runs()], [["asr", "diarization"]])
        self.assertEqual(state["completed"]["asr"]["engine_run_id"], state["completed"]["diarization"]["engine_run_id"])
        legacy_work = self.root / "legacy-work"
        legacy_output = self.root / "legacy.srt"
        legacy = Job(Backend.verified(ROOT)).run(self.source, legacy_output, legacy_work)
        self.assertGreater(len(result["words"]), 0)
        for field in ("words", "turns", "cues", "omitted_tokens"):
            self.assertEqual(result[field], legacy[field])
        self.assertEqual(self.output.read_bytes(), legacy_output.read_bytes())
        with self.assertRaisesRegex(ValueError, "autre source/version"):
            self.job.run(self.source, self.root / "incompatible.srt", legacy_work)
        self.assertEqual(self.job.run(self.source, self.root / "out.vtt", self.work, output_format="vtt"), result)
        self.assertEqual(len(self.runs()), 1)

    def test_real_failure_after_asr_resumes_only_diarization(self):
        original = UnifiedBackend.request
        def fail_request(backend, *args, **kwargs):
            value = original(backend, *args, **kwargs)
            # Injection après vérification : simule une ressource devenue inaccessible.
            # Aucun modèle partagé n'est déplacé, altéré ou supprimé.
            value["models"]["diarization"] = str(self.root / "missing.gguf")
            return value
        with patch.object(UnifiedBackend, "request", new=fail_request), self.assertRaises(ProcessError):
            self.job.run(self.source, self.output, self.work)
        self.assertEqual(set(read_json(self.work / "state.json")["completed"]), {"audio", "asr"})
        original_asr = (self.work / "asr.json").read_bytes()
        self.job.run(self.source, self.output, self.work)
        self.assertEqual((self.work / "asr.json").read_bytes(), original_asr)
        self.assertCountEqual([tuple(run["phases"]) for run in self.runs()], [("asr", "diarization"), ("diarization",)])

    def test_real_cancellation_after_asr_preserves_checkpoint_for_resume(self):
        cancel = threading.Event()
        def event(value):
            if value["phase"] == "asr" and value["status"] == "completed":
                cancel.set()
        with self.assertRaises(Cancelled):
            Job(self.backend, cancel=cancel, event=event).run(self.source, self.output, self.work)
        self.assertEqual(set(read_json(self.work / "state.json")["completed"]), {"audio", "asr"})
        self.job.run(self.source, self.output, self.work)
        self.assertCountEqual([tuple(run["phases"]) for run in self.runs()], [("asr", "diarization"), ("diarization",)])

    def test_real_cli_runs_full_pipeline_without_importing_qt(self):
        code = ("import sys\n"
                "class NoQt:\n"
                " def find_spec(self, fullname, path=None, target=None):\n"
                "  if fullname == 'PySide6' or fullname.startswith('PySide6.') or fullname == 'transcrimoi.gui':\n"
                "   raise AssertionError('Qt interdit dans la CLI')\n"
                "sys.meta_path.insert(0, NoQt())\n"
                "from transcrimoi.__main__ import main\n"
                "raise SystemExit(main(sys.argv[1:]))\n")
        result = subprocess.run([sys.executable, "-c", code, "transcribe", str(self.source),
                                 "-o", str(self.output), "--work-dir", str(self.work),
                                 "--project-root", str(ROOT), "--engine-build", str(self.manifest), "--json-events"],
                                cwd=ROOT, capture_output=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", errors="replace"))
        events = [json.loads(line) for line in result.stdout.splitlines()]
        self.assertEqual({e["phase"] for e in events if e["status"] == "progress"}, {"asr", "diarization"})
        self.assertTrue(self.output.is_file())

    def api_request(self):
        value = {"protocol_version": 1, "run_id": uuid.uuid4().hex, "source": str(self.source),
                 "output": str(self.output), "work_dir": str(self.work), "project_root": str(ROOT),
                 "engine_build": str(self.manifest)}
        path = self.root / "api-request.json"
        write_json(path, value)
        return path, value

    def test_real_api_without_qt_streams_progress_and_returns_verified_result(self):
        path, request = self.api_request()
        guard = ("import sys\n"
                 "class NoQt:\n"
                 " def find_spec(self, fullname, path=None, target=None):\n"
                 "  if fullname == 'PySide6' or fullname.startswith('PySide6.') or fullname == 'transcrimoi.gui':\n"
                 "   raise AssertionError('Qt interdit dans l’API')\n"
                 "sys.meta_path.insert(0, NoQt())\n"
                 "from transcrimoi.__main__ import main\n"
                 "raise SystemExit(main(sys.argv[1:]))\n")
        report = run_api([sys.executable, "-c", guard], path, timeout=60)
        self.assertEqual(report["code"], 0, report["stderr"])
        self.assertEqual({e["phase"] for e in report["events"] if e["event"] == "progress"}, {"asr", "diarization"})
        terminal = report["events"][-1]
        self.assertEqual(terminal["event"], "completed")
        self.assertEqual(terminal["run_id"], request["run_id"])
        snapshot = Path(terminal["result"]["path"])
        self.assertEqual(terminal["result"]["sha256"], sha256_file(snapshot))
        self.assertGreater(len(read_json(snapshot)["words"]), 0)

    def test_real_api_control_cancels_the_native_worker(self):
        path, request = self.api_request()
        sent = False
        def receive(value, process):
            nonlocal sent
            if value["event"] == "progress" and not sent:
                sent = True
                process.stdin.write(json.dumps({"protocol_version": 1, "run_id": request["run_id"], "command": "cancel"}).encode() + b"\n")
                process.stdin.flush()
        report = run_api([sys.executable, "-m", "transcrimoi"], path, on_event=receive, timeout=60)
        self.assertEqual(report["code"], 130, report["stderr"])
        self.assertEqual(report["events"][-1]["reason"], "requested")
        self.assertEqual(set(read_json(self.work / "state.json")["completed"]), {"audio"})
        self.assertFalse(self.output.exists())

    @unittest.skipUnless(shutil.which("node"), "Node 18+ requis pour l’exemple Electron")
    def test_node_example_imports_real_api_result(self):
        path, _ = self.api_request()
        result = subprocess.run([shutil.which("node"), str(ROOT / "tests/tools/node_api_probe.mjs"), sys.executable,
                                 json.dumps(["-m", "transcrimoi"]), str(path)], cwd=ROOT, capture_output=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
        report = json.loads(result.stdout)
        self.assertTrue(report["ok"], report)
        self.assertGreater(report["words"], 0)
        self.assertEqual({e["phase"] for e in report["progress"]}, {"asr", "diarization"})

    def test_real_cancellation_during_loading_does_not_publish_asr(self):
        cancel = threading.Event()
        def event(value):
            if value["status"] == "progress":
                cancel.set()
        with self.assertRaises(Cancelled):
            Job(self.backend, cancel=cancel, event=event).run(self.source, self.output, self.work)
        self.assertEqual(set(read_json(self.work / "state.json")["completed"]), {"audio"})
        self.assertFalse(self.output.exists())
