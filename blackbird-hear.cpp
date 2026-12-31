// blackbird-hear: Cohere Transcribe 2 Nano (Apache-2.0) on this Mac's graphics chip, for blackbird-listen.
//
// blackbird-hear <text.gguf> <mmproj.gguf> loads the model and writes {"ready":true,"ms":…}. Then, for each request on
// standard input (two little-endian 32-bit counts: samples, and bytes of expected names; the names, one per
// line; the samples, 16 kHz mono floats) it writes one line: {"text":"…","sure":-0.05,"least":-0.4,"ms":45}
//   A name written "?Up" is not expected: it is what may have been said when the answer is none of the other names (see instead).
//   "?Undo|Under" is asked about only when the answer is "Under": do the sounds fit "Undo" about as well?
//   sure: how certain the model was on average (0 is certain), least: of its least certain word piece.
// It ends when standard input closes.
//
// Built by blackbird (hear_binary) from this file and cohere/libllama-all.a, which blackbird --install-cohere makes.
// A program of its own, because llama.cpp and whisper.cpp each bring their own ggml, and one program cannot hold two.
#include "llama.h"
#include "mtmd.h"
#include "mtmd-helper.h"
#include "ggml-backend.h"
#include <algorithm>
#include <cctype>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <string>
#include <unistd.h>
#include <vector>
#include <map>
#include <functional>

static const int WIDTH = 4;           // ways to write a sentence down that are kept side by side
static const double FAVOUR = 2.0;  // for each piece of a name it may hear: 1 changes little, 4 bends other sentences (394 recordings, 2026-12-28)
static const double LIKELY = 8.0;  // so much less likely than its first answer a "?" name may be. "Up" said alone it writes as "Oh." or "Huh." (15 of 24
                                   // recordings), but was never further off than that; for "oh", "yeah", "no", "okay", "wow" it always was (2026-12-29)

static const double AS_WELL = 6.2;  // the same for a pair. Said "undo" and written "Under", "I do" or "And who": 3.2 to 5.4 off; really said "under" 6.9 and more,
                                    // "I do" no fit at all. "Mute" written "Music", "Nude", "Meals": 4.6 to 6.5, real "music" 21 and more (380 recordings, 2026-12-31)

static double now() { return std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now().time_since_epoch()).count(); }
static void quiet(enum ggml_log_level, const char *, void *) {}

static bool take(void * into, size_t bytes) { return bytes == 0 || fread(into, 1, bytes, stdin) == bytes; }

static std::string quoted(const std::string & s) {
    std::string out = "\"";
    char hex[8];
    for (size_t i = 0; i < s.size(); i++) {
        const unsigned char c = s[i];
        if (c >= 128) {  // a whole letter or nothing: half of one would spoil the line
            const size_t more = c >= 240 ? 3 : c >= 224 ? 2 : c >= 194 ? 1 : 0;
            bool whole = more > 0 && c < 245 && i + more < s.size();
            for (size_t k = 1; whole && k <= more; k++) whole = (static_cast<unsigned char>(s[i + k]) & 0xC0) == 0x80;
            if (whole) { out.append(s, i, more + 1); i += more; }
            continue;
        }
        if (c == '"' || c == '\\') { out += '\\'; out += c; }
        else if (c < 32) { snprintf(hex, sizeof hex, "\\u%04x", c); out += hex; }
        else out += c;
    }
    return out + "\"";
}

struct Hear {
    llama_model * model = nullptr;
    llama_context * context = nullptr;
    mtmd_context * sound = nullptr;
    const llama_vocab * vocab = nullptr;
    std::string after;
    int nothing = -1;  // the model's word for "nobody speaks"

    bool load(const char * text, const char * mmproj) {
        llama_log_set(quiet, nullptr);
        mtmd_helper_log_set(quiet, nullptr);
        llama_backend_init();
        auto how = llama_model_default_params();
        how.n_gpu_layers = 99;
        model = llama_model_load_from_file(text, how);
        if (!model) return false;
        vocab = llama_model_get_vocab(model);
        if (llama_tokenize(vocab, "<|nospeech|>", 12, &nothing, 1, false, true) != 1) nothing = -1;
        auto c = llama_context_default_params();
        c.n_ctx = 2048; c.n_batch = 2048; c.n_ubatch = 2048; c.n_seq_max = 2 * WIDTH; c.kv_unified = true; c.n_threads = c.n_threads_batch = 4; c.no_perf = true;
        context = llama_init_from_model(model, c);
        auto m = mtmd_context_params_default();
        m.use_gpu = true; m.print_timings = false; m.n_threads = 4; m.warmup = false;
        sound = mtmd_init_from_file(mmproj, model, m);
        return context && sound && mtmd_support_audio(sound);
    }

    /// Names it may hear, as word pieces: a tree. A sentence that follows a branch is favoured, and pays that
    /// back when it leaves the branch before its end.
    struct Branch { std::map<llama_token, int> next; bool whole = false; };
    std::vector<Branch> tree;
    std::vector<std::string> known;  // the names themselves
    std::string perhaps;             // the one with the question mark
    std::vector<std::pair<std::string, std::string>> pairs;  // what may have been said, and what is written then
    bool only = false;               // write down that one, if the sound allows it at all
    double told = 0;                 // how likely the last answer was
    double gap = -1;

    void expect(const std::string & names) {
        tree.assign(1, {});
        known.clear(); perhaps.clear(); pairs.clear();
        for (size_t at = 0; at < names.size();) {
            size_t end = std::min(names.find('\n', at), names.size());
            if (names[at] == '?') {
                const std::string name = names.substr(at + 1, end - at - 1);
                const size_t bar = name.find('|');
                if (bar == std::string::npos) perhaps = name; else pairs.push_back({ name.substr(0, bar), name.substr(bar + 1) });
                at = end + 1;
                continue;
            }
            known.push_back(names.substr(at, end - at));
            llama_token pieces[64];
            int n = llama_tokenize(vocab, names.data() + at, int(end - at), pieces, 64, false, false);
            int node = 0;
            for (int i = 0; i < n; i++) {
                auto found = tree[node].next.find(pieces[i]);
                if (found != tree[node].next.end()) { node = found->second; continue; }
                tree[node].next[pieces[i]] = int(tree.size());
                node = int(tree.size());
                tree.push_back({});
            }
            if (node) tree[node].whole = true;
            at = end + 1;
        }
    }

    struct Line {  // one way to write down what was said
        std::vector<llama_token> pieces;
        double told = 0, least = 0, favour = 0, owed = 0;  // owed: the part of the favour that is lost if the name breaks off
        int node = 0;
        bool over = false, named = false;
        double worth() const { return told + favour; }
    };

    /// The sound itself, for every line at once (the library's own way ties it to one).
    bool listen(const mtmd_input_chunk * chunk) {
        if (mtmd_encode_chunk(sound, chunk) != 0) return false;
        const int n = int(mtmd_input_chunk_get_n_tokens(chunk)), wide = llama_model_n_embd_inp(model);
        llama_batch batch = llama_batch_init(n, wide, 2 * WIDTH);
        std::memcpy(batch.embd, mtmd_get_output_embd(sound), sizeof(float) * n * wide);
        batch.n_tokens = n;
        for (int i = 0; i < n; i++) {
            batch.pos[i] = i; batch.n_seq_id[i] = 2 * WIDTH; batch.logits[i] = 0;
            for (int line = 0; line < 2 * WIDTH; line++) batch.seq_id[i][line] = line;
        }
        const bool fine = llama_encode(context, batch) == 0;
        llama_batch_free(batch);
        return fine;
    }

    /// The words in this sound: the best of `width` ways to write them down, step by step.
    std::string read(const std::vector<float> & audio, double & sure, double & least) {
        sure = least = 0;
        std::string prompt = mtmd_default_marker() + after, words;
        mtmd_input_text text { prompt.c_str(), prompt.size(), true, true };
        mtmd_bitmap * bitmap = mtmd_bitmap_init_from_audio(audio.size(), audio.data());
        const mtmd_bitmap * all[] = { bitmap };
        mtmd_input_chunks * chunks = mtmd_input_chunks_init();
        auto memory = llama_get_memory(context);
        llama_memory_clear(memory, true);
        llama_pos at = 0;
        bool fine = mtmd_tokenize(sound, chunks, &text, all, 1) == 0;
        const size_t parts = fine ? mtmd_input_chunks_size(chunks) : 0;
        for (size_t i = 0; fine && i < parts; i++) {
            auto chunk = mtmd_input_chunks_get(chunks, i);
            fine = mtmd_input_chunk_get_type(chunk) == MTMD_INPUT_CHUNK_TYPE_AUDIO ? listen(chunk)
                 : mtmd_helper_eval_chunk_single(sound, context, chunk, at, 0, 2048, i + 1 == parts, &at) == 0;
        }
        mtmd_input_chunks_free(chunks);
        mtmd_bitmap_free(bitmap);
        if (!fine) return "";
        const int size = llama_vocab_n_tokens(vocab), most = int(audio.size() / 16000.0 * 9) + 16;
        const int width = tree.size() > 1 ? WIDTH : 1;
        const double favour = only ? 40 : FAVOUR;
        std::vector<Line> lines(1), over;
        std::vector<int> row(1, -1);  // where each line's logits are
        int bank = 0;                 // the lines live in sequences bank … bank + width - 1
        llama_batch batch = llama_batch_init(WIDTH, 0, 1);
        std::vector<std::pair<float, int>> top;
        for (int step = 0; step < most && !lines.empty(); step++) {
            struct Next { double worth; int from; llama_token piece; Line line; };
            std::vector<Next> nexts;
            for (int i = 0; i < int(lines.size()); i++) {
                const float * logits = llama_get_logits_ith(context, row[i]);
                float high = *std::max_element(logits, logits + size);
                double sum = 0;
                for (int t = 0; t < size; t++) sum += std::exp(double(logits[t] - high));
                const double norm = high + std::log(sum);
                top.clear();
                for (int t = 0; t < size; t++) if (logits[t] > high - 12) top.push_back({ logits[t], t });
                size_t keep = std::min(top.size(), size_t(width + 1));
                std::partial_sort(top.begin(), top.begin() + keep, top.end(), std::greater<>());
                std::vector<llama_token> tries;
                for (size_t k = 0; k < keep; k++) tries.push_back(top[k].second);
                for (int node : { lines[i].node, 0 }) {
                    if (tree.empty()) break;
                    for (auto & [piece, _] : tree[node].next)
                        if (logits[piece] > high - 8 && std::find(tries.begin(), tries.end(), piece) == tries.end()) tries.push_back(piece);
                }
                for (llama_token piece : tries) {
                    Line line = lines[i];
                    const double p = logits[piece] - norm;
                    line.told += p;
                    line.over = piece == nothing || llama_vocab_is_eog(vocab, piece);
                    if (!line.over) { line.pieces.push_back(piece); line.least = std::min(line.least, p); }
                    if (tree.size() > 1) {
                        auto next = tree[line.node].next.find(piece);
                        if (line.over || next == tree[line.node].next.end()) {
                            line.favour -= line.owed; line.owed = 0; line.node = 0;
                            next = tree[0].next.find(piece);
                        }
                        if (!line.over && next != tree[line.node].next.end() && !(only && line.named)) {
                            line.node = next->second; line.favour += favour; line.owed += favour;
                            if (tree[line.node].whole) { line.owed = 0; line.named = true; }
                        }
                    }
                    nexts.push_back({ line.worth(), i, piece, std::move(line) });
                }
            }
            std::sort(nexts.begin(), nexts.end(), [](const Next & a, const Next & b) { return a.worth > b.worth; });
            std::vector<Line> fresh;
            batch.n_tokens = 0;
            row.clear();
            const int other = width > 1 ? WIDTH - bank : 0;
            for (auto & next : nexts) {
                if (int(fresh.size()) >= width) break;
                if (next.line.over) { over.push_back(next.line); if (width == 1) break; continue; }
                const int n = batch.n_tokens++;
                if (width > 1) llama_memory_seq_cp(memory, step ? bank + next.from : 0, other + n, -1, -1);
                batch.token[n] = next.piece; batch.pos[n] = at + step; batch.n_seq_id[n] = 1;
                batch.seq_id[n][0] = width > 1 ? other + n : 0; batch.logits[n] = 1;
                row.push_back(n);
                fresh.push_back(std::move(next.line));
            }
            if (width > 1) { for (int i = 0; i < width; i++) llama_memory_seq_rm(memory, bank + i, -1, -1); bank = other; }
            lines = std::move(fresh);
            double best = -1e9;
            for (auto & line : over) best = std::max(best, line.worth());
            if (lines.empty() || (!over.empty() && best >= lines[0].worth() + (tree.size() > 1 ? favour : 0))) break;
            if (llama_decode(context, batch) != 0) break;
        }
        llama_batch_free(batch);
        if (over.empty()) over = lines;
        if (over.empty()) return "";
        const Line & line = *std::max_element(over.begin(), over.end(), [](const Line & a, const Line & b) { return a.worth() < b.worth(); });
        for (llama_token piece : line.pieces) {
            char part[256];
            int n = llama_token_to_piece(vocab, piece, part, sizeof part, 0, false);
            if (n > 0) words.append(part, n);
        }
        // A name it was told to expect is less of a guess than the sound alone says.
        sure = std::min(0.0, line.told + line.favour / 2) / double(line.pieces.size() + 1);
        least = line.least; told = line.told;
        size_t from = words.find_first_not_of(" \n\t"), to = words.find_last_not_of(" \n\t");
        return from == std::string::npos ? "" : words.substr(from, to - from + 1);
    }

    static std::string plain(const std::string & s) {
        std::string out;
        for (unsigned char c : s) if (std::isalnum(c) || c == ' ' || c >= 128) out += char(std::tolower(c));
        return out;
    }

    /// Was it perhaps the name with the question mark? Only when the answer is none of the others, or one it was unsure of and only
    /// just preferred: 8 of 96 times "up" came out as "Stop.", never by more than 2; for a real "stop" it was never close (2026-12-29).
    bool instead(const std::vector<float> & audio, std::string & words) {
        if (words.empty()) return false;
        const double first = told;
        double far = LIKELY;
        std::string name;
        for (auto & pair : pairs) if (plain(pair.second) == plain(words)) { name = pair.first; far = AS_WELL; }
        if (name.empty()) {
            if (perhaps.empty()) return false;
            for (auto & one : known) if (plain(one) == plain(words)) { if (first > -0.7) return false; far = 3.0; }
            name = perhaps;
        }
        double sure, least;
        expect(name);
        only = true;
        const std::string other = read(audio, sure, least);
        only = false;
        gap = first - told;
        if (plain(other) != plain(name) || gap > far) return false;
        words = name + ".";
        return true;
    }
};

int main(int argc, char ** argv) {
    if (argc < 3) return 2;
    Hear hear;
    double begun = now();
    hear.after = "<|startofcontext|><|startoftranscript|><|pnc|><|verbatim|><|en|>";  // the model's own chat template
    double sure, least;
    bool ready = hear.load(argv[1], argv[2]);
    if (ready) hear.read(std::vector<float>(16000, 0.f), sure, least);  // the first run is slow: not on your words
    printf("{\"ready\":%s,\"ms\":%d}\n", ready ? "true" : "false", int(now() - begun));
    fflush(stdout);
    uint32_t head[2];
    while (ready && take(head, sizeof head) && head[0] <= 16000 * 120 && head[1] <= 65536) {
        std::string names(head[1], 0);
        std::vector<float> audio(head[0]);
        if (!take(names.data(), head[1]) || !take(audio.data(), size_t(head[0]) * 4)) break;
        double start = now();
        hear.expect(names);
        std::string words;
        sure = least = 0;
        // The model hears 30 s at a time: more is cut where it is quietest.
        for (size_t at = 0, left; (left = audio.size() - at) > 0 || at == 0;) {
            size_t cut = left;
            if (left > 28 * 16000) {
                double best = 1e30;
                for (size_t to = 20 * 16000; to <= 28 * 16000; to += 800) {
                    double loud = 0;
                    for (size_t i = at + to - 1600; i < at + to; i++) loud += double(audio[i]) * audio[i];
                    if (loud < best) { best = loud; cut = to - 800; }
                }
            }
            std::vector<float> part(audio.begin() + at, audio.begin() + at + cut);
            float loudest = 0;
            for (float x : part) loudest = std::max(loudest, std::fabs(x));
            if (part.size() < 17600) part.resize(17600, 0.f);
            double s = 0, l = 0;
            std::string more = loudest > 1e-4f ? hear.read(part, s, l) : "";  // (of nothing at all it makes "So, uh,")
            if (at == 0 && cut == audio.size()) hear.instead(part, more);
            words += (words.empty() || more.empty() ? "" : " ") + more;
            sure += s * double(cut) / double(std::max<size_t>(audio.size(), 1));
            least = std::min(least, l);
            at += std::max<size_t>(cut, 1);
            if (at >= audio.size()) break;
        }
        printf("{\"text\":%s,\"sure\":%.3f,\"least\":%.3f,\"ms\":%d}\n", quoted(words).c_str(), sure, least, int(now() - start));
        fflush(stdout);
    }
    _exit(ready ? 0 : 1);  // Metal complains when it is taken down in order
}
