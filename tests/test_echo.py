"""Only you are listened to, not what the Mac itself plays (blackbird-echo.swift): a video full of commands runs, and you speak in the middle of it. Offline, no
microphone, no sound: the video, the room and you are made up, with macOS's own voices, and given to the real program as files."""
import importlib.util, json, re, subprocess, sys, tempfile, threading, time, wave
from pathlib import Path

sys.argv = ["blackbird.py", "--voice"]
HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("blackbird", str(HERE.parent / "blackbird.py"))
sd = importlib.util.module_from_spec(spec); spec.loader.exec_module(sd)
count = [0, 0]


def check(name, ok, detail=""):
    count[not ok] += 1
    print(("✓ " if ok else "✗ ") + name + ("" if ok else f"   {str(detail)[:400]}"), flush=True)


# ------------------------------------------------ the words: what is left of what was heard without what the Mac said

for heard, mac, mine in (
        ("Right. So what happens if we delete all of them? Let's find", "Right, so what happens if we delete all of this? Let's find out.", ""),
        ("Right. So what happens if we delete all of this? Scroll down", "Right, so what happens if we delete all of this? Let's find out.", "Scroll down"),
        ("Scroll down. Hit that subscribe button", "if you are new here hit that subscribe button", "Scroll down."),
        ("the first thing you want to do is open the second video and then it is over", "so the first thing you want to do is go there and then it is over", "open the second video"),
        ("and then you press the button pause the video please", "and then you press the button and it will be gone", "pause the video please"),
        ("open my mail and then you see the red one", "so and then you see the red one here", "open my mail"),
        ("I was talking to a Tom yesterday", "I was talking to my tongue yesterday", ""),
        ("Scroll down.", "Open the settings. Scroll down.", ""), ("Scroll down.", "Press enter and go.", "Scroll down."),
        ("Open notes.", "open note s", ""), ("Next tab", "next tab previous tab", ""), ("Stop", "stop", ""), ("Stop", "we can go", "Stop"),
        ("Turn it up", "turn it on and off", "Turn it up"), ("What is this video about?", "and this video is about what you", "What is this video about?"),
        ("Pause the video.", "Just open YouTube and search for", "Pause the video."), ("Close the window", "", "Close the window"), ("", "go on", "")):
    check(f"heard “{heard}” while the Mac said “{mac}”: “{mine}”", (left := sd.not_the_macs(heard, mac)) == mine, left)


# ------------------------------------------------ a sentence, with made-up readings

class Pretend:
    """blackbird-listen as WhisperEars sees it; answer: what it adds to a reading."""
    def __init__(self, text, apple="", knows=False, **answer):
        self.got, self.stdin, self.answer = [], self, {"text": text, "sure": -0.05, "seconds": 1.0, **answer}
        self.ears = sd.WhisperEars(lambda kind, value: self.got.append((kind, value)), pause_for=sd.voice_pause)
        self.ears.ready, self.ears.proc, self.ears.by, self.t0 = True, self, "cohere", time.monotonic()
        self.ears.result("sound", {"copy": True}); self.ears.result("sound", {"knows": knows})
        threading.Thread(target=self.ears._watch, daemon=True).start()
        self.ears.result("voice", {"on": True, "at": 0.0, "now": 0.06}); time.sleep(0.5)
        if apple:
            with self.ears.lock: self.ears.draft = self.ears.draft_all = apple.split(); self.ears.draft_end = 0.5; self.ears._update()
        now = time.monotonic() - self.t0; self.ears.result("voice", {"on": False, "at": now - 0.16, "now": now}); time.sleep(1.6); self.ears.closed = True
    def write(self, line):
        ask = json.loads(line); threading.Timer(0.05, lambda: self.ears.result("whisper", {"id": ask["id"], **self.answer})).start()
    def flush(self): pass
    def finals(self): return [v for k, v in self.got if k == "final"]


def one(name, want, *a, mixed=None, **k):
    p = Pretend(*a, **k)
    check(name, p.finals() == want and (mixed is None or p.ears.mixed == mixed), (p.got, p.ears.mixed))


jobs = [threading.Thread(target=one, args=a, kwargs=k) for a, k in (
    (("what you say while nothing plays goes its way", ["Scroll down."], "Scroll down."), dict(mixed=False)),
    (("what the video says is left", [], "Scroll down.", "scroll down"), dict(mac="Open the settings. Scroll down.", yours=0.9)),
    (("... by Apple's recognizer as well", [], "", "scroll down"), dict(mac="Open the settings. Scroll down.", yours=0.9)),
    (("your words in the middle of it are kept, and Apple's mixture of both is not preferred", ["Pause the video."], "Pause the video.", "just open pause the video"), dict(mac="Just open YouTube and search for", yours=0.95, mixed=True)),
    (("Whisper alone does not read the Mac's sound as well: then it stays in doubt", ["Scroll down."], "Scroll down."), dict(mac="", yours=0.9, mixed=True)),
    (("nobody near: it is the video, whatever was read", [], "Close this tab."), dict(mac="Finder. Make the window", yours=0.3)),
    (("hardly anybody near, and read badly: the same", [], "Thank you."), dict(mac="to build a small game", yours=0.6, sure=-0.5)),
    (("beyond doubt you: nothing is compared", ["Next tab."], "Next tab."), dict(knows=True, yours=1.0, mixed=False)))]
for j in jobs: j.start()
for j in jobs: j.join()

voice = sd.Voice.__new__(sd.Voice); voice.ears = sd.WhisperEars(lambda *a: None, pause_for=sd.voice_pause); voice.remarks, voice.told_at = [], -1e9
class Live: standing = taking = None; acted_at = -1e9; expects_answer = staticmethod(lambda: False); busy = staticmethod(lambda: True); stopped = 0
Live.stop = staticmethod(lambda: setattr(Live, "stopped", Live.stopped + 1))
class Lines: said = []; line = only_log = staticmethod(lambda text: Lines.said.append(text))
class Clauses: typing = None
voice.live, voice.printer, voice.clauses, voice.speaking = Live, Lines, Clauses, False
sd.sound_playing, sd.in_front = lambda: True, lambda: ("Safari", "")
long = "honestly this is one of the best laptops that I have ever had on my desk"
voice.ears.apart = False; check("without a copy of the sound, a long remark over a video stays in doubt, as before", voice._over_sound(long, long) == voice.PERHAPS)
voice.ears.apart = True; check("with it there is no doubt: the video is not in what was heard", voice._over_sound(long, long) == "" and voice._over_sound("hit the like button", "hit the like button") == "")
voice.ears.mixed = True; check("... except when it may have been in it", voice._over_sound(long, long) == voice.PERHAPS)
voice.ears.ready, voice.ears.words = True, None
voice.ears.knows = False; check("a video's “stop” stops nothing as long as the room is not known", not voice._stop_said("stop") and not Live.stopped)
voice.ears.knows = True; check("yours does, at once", voice._stop_said("stop") and Live.stopped == 1)
sd.sound_playing = lambda: False; voice.ears.knows = False; check("... also when nothing plays", voice._stop_said("stop") and Live.stopped == 2)
Lines.said.clear()
for event in ({"copy": True}, {"knows": True}, {"less": 18.0, "delay_ms": 31.0, "sure": True}, {"copy": False, "why": "not allowed"}, {"moved_ms": 1900.0}): voice._heard("sound", event)
check("the log tells how well it works, in numbers only", [x.split(": ", 1)[1] for x in Lines.said] == ["kept out", "18 dB taken out, heard 31 ms after it is played", "cannot be kept out: not allowed", "found it 1900 ms after it is played"], Lines.said)

swift, python = (HERE.parent / "blackbird-echo.swift").read_text(), (HERE.parent / "blackbird.py").read_text()
patterns = [re.sub(r"[()?:]|\\b", "", x) for x in re.findall(r'has\(#"(.*?)"#\)', swift)]
names = ("AirPods Pro", "WH-1000XM5", "Galaxy Buds2", "External Headphones", "JBL Flip 6", "Sonos Roam", "MacBook Air Speakers", "HomePod", "Soundcore Motion+", "Soundcore Life Q30")
def swift_says(name, wireless): ears, speaker = re.findall(r'has\(#"(.*?)"#\)', swift); return bool(re.search(ears, name, re.I)) or wireless and not re.search(speaker, name, re.I)
def python_says(name, wireless): return bool(sd._EARPHONES.search(name)) or wireless and not sd._SPEAKERS.search(name)
check("headphones and loudspeakers are told apart by the same names in both programs", all(swift_says(n, w) == python_says(n, w) for n in names for w in (True, False)), [(n, w) for n in names for w in (True, False) if swift_says(n, w) != python_says(n, w)])


# ------------------------------------------------ the whole way: a video, a room and you

if sd.cohere_ready() and sd.hear_binary() and sd.listen_binary():
    import numpy as np
    R = 16000
    VIDEO = ("So the first thing you want to do is open the settings. Scroll down to the bottom. Now close the window, and then go back. If you are new here, hit that subscribe button. Open a new tab, "
             "and type the command. Press enter. Take a screenshot, and send it to your friends. Delete all of this. Turn off the wifi. It costs less than you think, and it is the best laptop I have ever used.")
    MINE = ["Click on the third video.", "Pause the video.", "Scroll up a little."]
    with tempfile.TemporaryDirectory() as folder:
        reader = Path(folder) / "reader"; reader.symlink_to(sd.hear_binary()); sd.hear_binary = lambda: reader  # (by another name: test_ears.py counts those left running)
        def say(voice, text, name):
            file = Path(folder) / name
            subprocess.run(["say", "-v", voice, "-o", str(file), "--data-format=LEI16@16000", text], check=True)
            with wave.open(str(file)) as w: return np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16) / 32768
        def save(name, x):
            with wave.open(str(Path(folder) / name), "wb") as w: w.setnchannels(1); w.setsampwidth(2); w.setframerate(R); w.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())
            return Path(folder) / name
        def room(seed, echo, direct):
            g = np.random.default_rng(seed); t = np.arange(int(0.4 * R)) / R; h = g.normal(size=len(t)) * np.exp(-6.9 * t / 0.35) * echo; d = int(direct * R); h[:d] = 0; h[d] = 1
            return h
        loud = lambda x: np.sqrt(np.mean(x[np.abs(x) > 0.01 * np.abs(x).max()] ** 2))
        played = np.concatenate([np.zeros(R // 2), say("Daniel", VIDEO, "video.wav") * 0.5]); you = [say("Tara", text, f"{i}.wav") for i, text in enumerate(MINE)]
        small = np.tanh(1.6 * played / np.abs(played).max()); small = small + 0.03 * small * np.abs(small)  # a small loudspeaker: not quite what was played
        def scene(later):
            heard = np.convolve(small, room(1, 0.1, 0.01))[:len(played)]; n = int(later * R); heard = np.concatenate([np.zeros(n), heard])[:len(played)] if n >= 0 else np.concatenate([heard[-n:], np.zeros(-n)])
            heard *= 0.05 / loud(heard); at = [7.0, 11.5, 16.0]
            for t, x in zip(at, you): x = np.convolve(x, room(2, 0.05, 0.002))[:len(x)]; i = int(t * R); heard[i:i + len(x)] += x * 0.05 / loud(x)
            return save(f"heard{later}.wav", heard + np.random.default_rng(3).normal(size=len(heard)) * 0.0006)
        copy, seconds, results = save("played.wav", played), len(played) / R, {}
        plain = lambda x: " ".join(sd.plain_words(x))
        def hear(what, file, *more):
            got = []
            ears = sd.WhisperEars(lambda kind, value: got.append((kind, value)), pause_for=sd.voice_pause, expect=sd.expected_words)
            ears.extra += ["--file", str(file), "--stay", *more]; ears.start(); time.sleep(seconds + 2.0); until = time.monotonic() + 8
            while len([k for k, _ in got if k == "final"]) < len(MINE) and time.monotonic() < until: time.sleep(0.2)  # (on a busy Mac)
            ears.close()
            results[what] = [plain(v) for k, v in got if k == "final"], [v for k, v in got if k == "sound"]
        runs = [threading.Thread(target=hear, args=a) for a in (("as it was", scene(0.03)), ("now", scene(0.03), "--mac", str(copy)), ("late", scene(1.2), "--mac", str(copy)))]
        for r in runs: r.start()
        for r in runs: r.join()
        want = [plain(x) for x in MINE]
        check("without the copy the video is heard, as it was until now", any("window" in x or "screenshot" in x or "wifi" in x for x in results["as it was"][0]), results["as it was"])
        check("with it: your three commands, and not a word of the video", results["now"][0] == want, results["now"])
        less = next((e for e in results["now"][1] if "less" in e), {})
        check("... at least 10 dB of the video are taken out, and the room's delay is found", less.get("less", 0) >= 10 and 30 <= less.get("delay_ms", 0) <= 50, results["now"][1])
        check("a loudspeaker over the air, 1.2 s late: it finds the sound, and hears your commands", any("moved_ms" in e for e in results["late"][1]) and results["late"][0][-3:] == want, results["late"])
else:
    print("(Cohere's model is not installed: the recordings were skipped)")
print(f"{count[0]} passed, {count[1]} failed"); sys.stdout.flush()
import os; os._exit(count[1] > 0)
