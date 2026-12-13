#pragma once
// Small, bounded JSON vocabulary for protocol v1 requests/commands only:
// objects, arrays, UTF-8 strings and non-negative safe integers. No floats,
// booleans or null are valid in these messages. Not a general JSON library.
#include <cstdint>
#include <map>
#include <set>
#include <stdexcept>
#include <string>
#include <vector>

namespace tc {
struct ProtocolError : std::runtime_error { using std::runtime_error::runtime_error; };
struct Json {
    enum Kind { object, array, string, integer } kind = object;
    std::map<std::string, Json> fields;
    std::vector<Json> items;
    std::string text;
    uint64_t number = 0;

    const Json& at(const std::string& key) const {
        if (kind != object || !fields.count(key)) throw ProtocolError("Missing object field: " + key);
        return fields.at(key);
    }
    void keys(const std::set<std::string>& expected) const {
        std::set<std::string> actual;
        for (const auto& pair : fields) actual.insert(pair.first);
        if (kind != object || actual != expected) throw ProtocolError("Unexpected object fields");
    }
    std::string str() const {
        if (kind != string) throw ProtocolError("Expected string");
        return text;
    }
    uint64_t uint(uint64_t lo, uint64_t hi) const {
        if (kind != integer || number < lo || number > hi) throw ProtocolError("Integer out of range");
        return number;
    }
};

inline bool hex_id(const std::string& value, size_t size) {
    if (value.size() != size) return false;
    for (char c : value) if (!(c >= '0' && c <= '9') && !(c >= 'a' && c <= 'f')) return false;
    return true;
}

class JsonParser {
    const std::string& data;
    size_t pos = 0;
    void whitespace() { while (pos < data.size() && (data[pos] == ' ' || data[pos] == '\n' || data[pos] == '\r' || data[pos] == '\t')) ++pos; }
    bool take(char c) { whitespace(); if (pos < data.size() && data[pos] == c) { ++pos; return true; } return false; }
    void need(char c) { if (!take(c)) throw ProtocolError("Invalid JSON delimiter"); }
    unsigned hex4() {
        unsigned n = 0;
        for (int i = 0; i < 4; ++i) {
            if (pos == data.size()) throw ProtocolError("Incomplete JSON escape");
            char c = data[pos++];
            int v = c >= '0' && c <= '9' ? c-'0' : c >= 'a' && c <= 'f' ? c-'a'+10 : c >= 'A' && c <= 'F' ? c-'A'+10 : -1;
            if (v < 0) throw ProtocolError("Invalid JSON hex escape");
            n = n * 16 + (unsigned)v;
        }
        return n;
    }
    static void utf8(std::string& out, unsigned cp) {
        if (cp <= 0x7f) out += (char)cp;
        else if (cp <= 0x7ff) { out += (char)(0xc0 | (cp >> 6)); out += (char)(0x80 | (cp & 63)); }
        else if (cp <= 0xffff) { out += (char)(0xe0 | (cp >> 12)); out += (char)(0x80 | ((cp >> 6) & 63)); out += (char)(0x80 | (cp & 63)); }
        else { out += (char)(0xf0 | (cp >> 18)); out += (char)(0x80 | ((cp >> 12) & 63)); out += (char)(0x80 | ((cp >> 6) & 63)); out += (char)(0x80 | (cp & 63)); }
    }
    static void validate_utf8(const std::string& value) {
        for (size_t i = 0; i < value.size();) {
            unsigned c = (unsigned char)value[i++], cp, minimum;
            int count;
            if (c < 0x80) continue;
            if (c >= 0xc2 && c <= 0xdf) { count = 1; cp = c & 31; minimum = 0x80; }
            else if (c >= 0xe0 && c <= 0xef) { count = 2; cp = c & 15; minimum = 0x800; }
            else if (c >= 0xf0 && c <= 0xf4) { count = 3; cp = c & 7; minimum = 0x10000; }
            else throw ProtocolError("Invalid UTF-8");
            while (count--) {
                if (i == value.size()) throw ProtocolError("Incomplete UTF-8");
                unsigned next = (unsigned char)value[i++];
                if ((next & 0xc0) != 0x80) throw ProtocolError("Invalid UTF-8 continuation");
                cp = (cp << 6) | (next & 63);
            }
            if (cp < minimum || cp > 0x10ffff || (cp >= 0xd800 && cp <= 0xdfff)) throw ProtocolError("Invalid UTF-8 code point");
        }
    }
    std::string string_value() {
        need('"');
        std::string out;
        while (pos < data.size()) {
            unsigned char c = (unsigned char)data[pos++];
            if (c == '"') { validate_utf8(out); return out; }
            if (c < 0x20) throw ProtocolError("Unescaped JSON control character");
            if (c != '\\') { out += (char)c; continue; }
            if (pos == data.size()) throw ProtocolError("Incomplete JSON escape");
            c = (unsigned char)data[pos++];
            if (c == '"' || c == '\\' || c == '/') out += (char)c;
            else if (c == 'b') out += '\b';
            else if (c == 'f') out += '\f';
            else if (c == 'n') out += '\n';
            else if (c == 'r') out += '\r';
            else if (c == 't') out += '\t';
            else if (c == 'u') {
                unsigned cp = hex4();
                if (cp >= 0xd800 && cp <= 0xdbff) {
                    if (pos + 2 > data.size() || data[pos] != '\\' || data[pos+1] != 'u') throw ProtocolError("Missing low surrogate");
                    pos += 2;
                    unsigned low = hex4();
                    if (low < 0xdc00 || low > 0xdfff) throw ProtocolError("Invalid low surrogate");
                    cp = 0x10000 + ((cp - 0xd800) << 10) + low - 0xdc00;
                } else if (cp >= 0xdc00 && cp <= 0xdfff) throw ProtocolError("Unexpected low surrogate");
                utf8(out, cp);
            } else throw ProtocolError("Unknown JSON escape");
        }
        throw ProtocolError("Unterminated JSON string");
    }
    Json value(unsigned depth) {
        if (depth > 8) throw ProtocolError("JSON nesting too deep");
        whitespace();
        Json out;
        if (take('{')) {
            out.kind = Json::object;
            if (take('}')) return out;
            do {
                std::string key = string_value();
                need(':');
                Json item = value(depth + 1);
                if (!out.fields.emplace(key, std::move(item)).second) throw ProtocolError("Duplicate JSON key");
                if (take('}')) return out;
                need(',');
            } while (true);
        }
        if (take('[')) {
            out.kind = Json::array;
            if (take(']')) return out;
            do {
                out.items.push_back(value(depth + 1));
                if (take(']')) return out;
                need(',');
            } while (true);
        }
        if (pos < data.size() && data[pos] == '"') { out.kind = Json::string; out.text = string_value(); return out; }
        if (pos == data.size() || data[pos] < '0' || data[pos] > '9') throw ProtocolError("Expected protocol JSON value");
        out.kind = Json::integer;
        bool zero = data[pos] == '0';
        do {
            unsigned digit = (unsigned)(data[pos++] - '0');
            if (out.number > (9007199254740991ULL - digit) / 10) throw ProtocolError("JSON integer too large");
            out.number = out.number * 10 + digit;
            if (pos == data.size() || data[pos] < '0' || data[pos] > '9') break;
            if (zero) throw ProtocolError("Leading zero in JSON integer");
        } while (true);
        return out;
    }
public:
    explicit JsonParser(const std::string& input) : data(input) {}
    Json parse() {
        Json out = value(0);
        whitespace();
        if (pos != data.size()) throw ProtocolError("Trailing JSON data");
        return out;
    }
};
} // namespace tc
