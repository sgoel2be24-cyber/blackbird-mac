"""A Mac where not all is as it should be: windows that tell nothing, speech models that are missing, an app that macOS keeps shut, a line that says so
(blackbird-check.py). With a made-up desktop; nothing on your screen is read and nothing is downloaded."""
import importlib.util, json, os, sys, tempfile, threading, time, types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ["BLACKBIRD_PEN"] = "off"
sys.argv = ["blackbird.py"]
spec = importlib.util.spec_from_file_location("blackbird", str(ROOT / "blackbird.py")); sd = importlib.util.module_from_spec(spec); spec.loader.exec_module(sd)
from localdive.a11y.types import Element, Snapshot
W, C = sd.WINDOW, sd.WINDOW.CHECK
live = Path(tempfile.mkdtemp(prefix="check")) / "live"; live.mkdir()
sd.LIVE_DIR, sd.LOOK_FILE, C.KEPT = live, live / "look.json", live / "check.json"
good = bad = 0


def check(name, ok, more=""):
    global good, bad
    good, bad = good + bool(ok), bad + (not ok)
    print(("✓ " if ok else "✗ ") + name + ("" if ok else f"   {more}"), flush=True)


def El(n, role, name, box, **more):
    return Element(n, role, name, None, box, **more)


class Desk:
    last_look, last_look_t, last_look_pid, last_input_t, last_shot, seen = {}, 0.0, 0, 0.0, None, types.SimpleNamespace(on_page=1)
    window, elements, note, reads = types.SimpleNamespace(id=7, pid=100, app="Chess", title="Chess", box=(100, 50, 1000, 800)), (), "", 0
    def target(self): return self.window
    def snapshot(self, window=None, **_):
        self.reads += 1
        elements = self.elements() if callable(self.elements) else self.elements
        return Snapshot(app="Chess", window="Chess", elements=tuple(elements), source="ax", note=self.note)


def fresh(**what):
    global desk
    desk = sd.D = Desk()
    for name, value in what.items(): setattr(desk, name, value)
    sd.OPENED[0] = -1e9; pictures.clear(); (live / "look.json").unlink(missing_ok=True); state(ago=30)


def state(ago):
    (live / "state.json").write_text(json.dumps({"t": time.time() + 60, "ax": True, "screen": True, "frame_w": 1280, "big_frame_t": time.time() - ago, "apps": {"100": {"struct_t": time.time() - ago}}}))
    sd.LIVE._read_at = -1


def timed(do):
    t = time.monotonic()
    try: got = do()
    except LookupError as exc: got = exc
    return got, time.monotonic() - t


pictures, SHOWN = [], [{"text": "New Game", "x": 0.4, "y": 0.5, "w": 0.2, "h": 0.05}, {"text": "Offer a draw", "x": 0.1, "y": 0.9, "w": 0.1, "h": 0.03}]
sd.read_picture = lambda window: (pictures.append(window.id), list(SHOWN))[1]
sd.front_browser = lambda *a: None

# ---- a window that tells nothing
dots = [El(n, "button", name, (108 + 20 * n, 58, 14, 14)) for n, name in enumerate(("close", "minimize", "zoom"))]
is_told = El(3, "button", "Resign", (300, 300, 80, 30))
for what, elements, nothing in [("empty", [], True), ("only its own three buttons", dots, True), ("a button", [*dots, is_told], False), ("a text", [El(1, "text", "Hello", (300, 300, 80, 30))], False),
                                ("a button without a name", [El(1, "button", "", (300, 300, 30, 30))], False), ("one that is out of sight", [El(1, "button", "Resign", (300, 300, 80, 30), visible=False)], True),
                                ("a frame without words", [El(1, "other", "", (100, 50, 1000, 800))], True)]:
    check(f"tells nothing? {what}", sd.tells_nothing(Snapshot("Chess", "Chess", tuple(elements), "ax"), Desk.window.box) is nothing)
fresh(); state(ago=0.1); sd.LIVE.app = lambda pid: None  # (the watcher does not know this app)
text, took = timed(sd.look_text)
check(f"looking at one takes a moment, not 3 s ({took:.2f} s)", took < 1.0, took)
check("... and the words of its picture are what Claude gets", '"New Game"' in text and '"Offer a draw"' in text and "word" in text, text)
check("... with what that means", "tells nothing about its buttons" in text, text)
number = next(line.split()[0] for line in text.splitlines() if "New Game" in line)
del sd.LIVE.app; state(ago=30)
check("a word is clicked by its number, in the middle", (lambda s: (s.x, s.y))(sd.find_spot(number)) == (600, 470), sd.find_spot(number))
desk.last_input_t = time.time() + 1; SHOWN[0]["y"] = 0.7
check("... also where it has gone to meanwhile", (lambda s: (s.x, s.y))(sd.find_spot(number)) == (600, 630), sd.find_spot(number))
gone = SHOWN.pop(0); spot, _ = timed(lambda: sd.find_spot(number)); check("... and not at all when it has gone", isinstance(spot, LookupError) and "no longer on screen" in str(spot), spot); SHOWN.insert(0, gone)
check("what is new is not told from a picture", sd.news() == "")
fresh(elements=[*dots, is_told]); text, took = timed(sd.look_text)
check(f"a window that tells: no picture, no waiting ({took:.2f} s)", not pictures and took < 0.3 and "Resign" in text, (pictures, took, text))
fresh(note="Accessibility permission is required to read windows"); sd.LIVE.app = lambda pid: None; _, took = timed(sd.settled_snapshot); check(f"no permission at all: no waiting ({took:.2f} s)", took < 0.1, took); del sd.LIVE.app
began = time.monotonic(); fresh(elements=lambda: [is_told] if time.monotonic() - began > 1.2 else []); state(ago=0.0); sd.OPENED[0] = time.monotonic(); sd.LIVE.app = lambda pid: None
snap, took = timed(sd.settled_snapshot); check(f"what was just opened gets its time ({took:.2f} s)", len(snap.elements) == 1 and 1.2 < took < 2.0, (took, snap)); del sd.LIVE.app
fresh(); spot, took = timed(lambda: sd.find_spot("New Game")); check(f"“click New Game” finds it in the picture ({took:.2f} s)", getattr(spot, "x", 0) == 600 and took < 0.6, (spot, took))
fresh(); spot, took = timed(lambda: sd.find_spot("Castle")); check(f"what is not there: said soon ({took:.2f} s)", isinstance(spot, LookupError) and took < 1.4, (spot, took))

# ---- the screen that goes with a request
eyes = sd.Eyes(); eyes.proc = types.SimpleNamespace(poll=lambda: None); eyes.status.update(ax=True, screen=True)
fresh(); C.answer_of, was_answer = (lambda pid: 0), C.answer_of; C.asked.__defaults__ = (lambda pid: codes[0],); codes = [0]
eyes.for_request(); check("with a request it is known that the window tells nothing", eyes.untold is True and C.shut() == [])
desk.elements = [is_told]; eyes.cache = None; eyes.for_request(); check("... and that another does", eyes.untold is False)

# ---- an app that macOS keeps shut
for code, times, want in [(-25211, 1, ["Chess"]), (C.BUSY, 1, []), (C.BUSY, 3, ["Chess"]), (0, 4, [])]:
    C.SHUT.clear(); codes[0] = code
    for _ in range(times): C.asked("Chess", 100, False)
    check(f"macOS answers {code}, {times} times: {'shut' if want else 'not shut'}", C.shut() == want, C.shut())
codes[0] = -25211; C.asked("Chess", 100, False); C.asked("Chess", 100, True); check("read again: no longer", C.shut() == [])
check("this very program answers for itself", was_answer(os.getpid()) != 1)

# ---- what is wrong here
there = {"whisper_ready": lambda: True, "cohere_ready": lambda: True, "HEAR_BIN": ROOT / "blackbird.py"}
C.low_power, C.system, on = (lambda: False), (lambda name, kind=None: 1), dict(W.DEFAULTS)
ids = lambda S=there, settings=on, minds=None: [w["id"] for w in C.wrong(S, settings, minds)]
check("all is well: nothing is said", ids() == [])
check("the better speech model is missing", ids(there | {"cohere_ready": lambda: False}) == ["hearing"] and "0.5 GB" in C.wrong(there | {"cohere_ready": lambda: False}, on)[0]["text"])
check("both are", "1.1 GB" in C.wrong(there | {"cohere_ready": lambda: False, "whisper_ready": lambda: False}, on)[0]["text"])
check("... but you do not want it", ids(there | {"cohere_ready": lambda: False}, on | {"whisper": False}) == [])
away = types.SimpleNamespace(down_until=time.monotonic() + 600, haiku=types.SimpleNamespace(NAME="Haiku"))
check("Haiku stands in for Sonnet", ids(minds=away) == ["mind"] and "thinks with Haiku" in C.state(there, on, away)["line"], C.state(there, on, away))
check("... which is no news when you chose Haiku", ids(settings=on | {"smart": False}, minds=away) == [])
C.asked("Safari", 100, False); check("the shut app comes first, with its name", ids(minds=away) == ["shut", "mind"] and "Safari" in C.wrong(there, on)[0]["name"] and "At Any Time" in C.wrong(there, on)[0]["text"], C.wrong(there, on))
C.SHUT.clear(); C.low_power = lambda: True; C.system = lambda name, kind=None: 4; check("Low Power Mode, and little memory", ids() == ["power", "memory"]); C.low_power, C.system = (lambda: False), (lambda name, kind=None: 1)
rows = [{"who": "Sonnet", "ok": True, "seconds": s} for s in (2.0, 3.0, 9.0, 2.5, 3.5)] + [{"who": "instant", "ok": True, "seconds": 0.2}, {"who": "Sonnet", "ok": False, "seconds": 30}, {"day": "x"}]
check("how long it usually takes", C.usual(rows) == (3.0, 5) and C.state(there, on, None, rows)["line"] == "hears with Cohere, thinks with Sonnet, about 3 s", C.state(there, on, None, rows))
check("... not from two or three", "about" not in C.state(there, on, None, rows[:3])["line"])

# ---- said once on the screen, and in the window
said, sent = [], []
b = W.Bridge.__new__(W.Bridge); b.lock, b.settings, b.haiku, b.live, b.past = threading.Lock(), on, None, None, types.SimpleNamespace(all=lambda: rows)
b.bar, b.emit = types.SimpleNamespace(show=lambda text, **_: said.append(text)), lambda kind, **what: sent.append((kind, what))
S_was, W.PANEL_STATE_was = dict(W.S), W.PANEL_STATE
W.S.update(there | {"LIVE_DIR": live}); W.PANEL_STATE = lambda: {}
b.check(); check("all is well: one line for the window, nothing on the screen", [k for k, _ in sent] == ["check"] and said == [] and sent[0][1]["wrong"] == [], (sent, said))
b.check(); check("... which is not sent twice", len(sent) == 1)
C.asked("Safari", 100, False); b.check(); b.checked = {}; b.check()
check("an app that is shut: said once", said == ["Can’t read Safari"], said)
check("... and kept for blackbird --check", json.loads(C.KEPT.read_text())["shut"] == ["Safari"])
b.tell_update(version="29 December", new=["Faster"], doing="", note=""); b.tell_update(version="29 December", new=["Faster"], doing="", note="")
check("a newer version: said once", said[1:] == ["Update ready"], said)
b.tell_update(version="29 December", new=["Faster"], doing="updating", note=""); b.tell_update(version="30 December", new=[], doing="", note="Up to date"); check("... and not while it updates, or when there is none", len(said) == 2, said)
b.tell_update(version="30 December", new=["Hears better"], doing="", note=""); check("... but the next one is", said[2:] == ["Update ready"], said)
W.PANEL_STATE = lambda: {"shown": True}; b.tell_update(version="", new=["Another"], doing="", note=""); check("nothing on the screen while the window is there: it says so itself", len(said) == 3); W.PANEL_STATE = lambda: {}

# ---- getting the speech models
C.SHUT.clear(); ran, C.subprocess = [], types.SimpleNamespace(run=lambda command, **_: (ran.append(command[-1]), types.SimpleNamespace(returncode=codes[0], stdout="", stderr="no room\nThe disk is full"))[1], DEVNULL=None, SubprocessError=OSError)
W.S["cohere_ready"] = lambda: False; codes[0] = 0; sent.clear(); b.fix("hearing")
check("Get it: both are fetched, one after the other", ran == ["--install-whisper", "--install-cohere"], ran)
check("... the window sees how far it is", [w["getting"] for k, w in sent if k == "check"] == ["Getting it", "Getting 0.6 GB", "Getting 0.5 GB", ""] and sent[-1][1]["got"] == "done", sent)
codes[0] = 1; ran.clear(); b.fix("hearing"); check("... and why it did not work", ran == ["--install-whisper"] and sent[-1][1]["got"] == "The disk is full", (ran, sent[-1]))

# ---- the reading voice
v = sd.Voice.__new__(sd.Voice); loaded = []; v.setup = types.SimpleNamespace(speaker=lambda: loaded.append(1) or "voice"); v.speaker = v.loader = v.talker = None; v.speaking = False; v.printer = types.SimpleNamespace(line=lambda text: None)
v.let_speak(False); check("answers are not read aloud: its voice is not loaded", v.loader is None and v.muted and loaded == [])
v.let_speak(True); v.loader.join(2); check("... until you want it", v.speaker == "voice" and not v.muted)
v.let_speak(False); v.let_speak(True); check("... and only once", loaded == [1] and not v.muted)
check("a new Mac does not read aloud", W.DEFAULTS["speak"] is False)
print(f"\n{good} right, {bad} wrong"); sys.exit(bad > 0)
