"""Offline tests of blackbird's screen watcher logic, with a fake desktop (no Accessibility needed)."""
import importlib.util
import json
import os
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

tmp = Path(tempfile.mkdtemp())
downloads = tmp / "Downloads"
downloads.mkdir()
os.environ["BLACKBIRD_DOWNLOADS"] = str(downloads)
sys.argv = ["blackbird.py"]
spec = importlib.util.spec_from_file_location("blackbird", str(Path(__file__).resolve().parent.parent / "blackbird.py"))
sd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sd)

live = tmp / "live"
live.mkdir()
sd.LIVE_DIR, sd.LOOK_FILE, sd.WATCHES_DIR = live, live / "look.json", live / "watches"
sd.mac_notification = lambda text: None

passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    passed, failed = passed + bool(ok), failed + (not ok)
    print(f"  {'✓' if ok else '✗'} {name}{'' if ok else '  ' + str(detail)}")


def El(i, role, name, box, value=None, visible=True):
    return SimpleNamespace(id=i, role=role, name=name, value=value, box=box, visible=visible, enabled=True,
                           focused=False, checked=None, selected=None,
                           center=(box[0] + box[2] // 2, box[1] + box[3] // 2))


class FakeDesk:
    def __init__(self):
        self.window = SimpleNamespace(id=7, pid=100, app="Safari", title="Hacker News", box=(0, 0, 1000, 800))
        self.elements = [El(1, "link", "Hacker News", (10, 10, 100, 20)), El(2, "link", "314 comments", (50, 100, 90, 16)),
                         El(3, "text", "Anna's Archive", (50, 80, 200, 16))]
        self.last_look, self.last_look_t, self.last_input_t = {}, 0.0, 0.0
        self.reads = 0
        self.windows = SimpleNamespace(windows=lambda: [self.window] if self.window else [])

    def target(self):
        return self.window

    def snapshot(self, window=None, **_):
        self.reads += 1
        return SimpleNamespace(app=self.window.app, window=self.window.title, note="", elements=list(self.elements))


desk = FakeDesk()
sd.D = desk


def write_state(**changes):
    state = {"t": time.time(), "ax": True, "screen": True, "apps": {"100": {"struct_t": time.time() - 5}},
             "big_frame_t": time.time() - 5, "frame_w": 1280}
    state.update(changes)
    (live / "state.json").write_text(json.dumps(state))
    sd.LIVE._read_at = -1


print("LiveState")
check("dead without state.json", not sd.LIVE.alive())
write_state()
check("alive with a fresh heartbeat", sd.LIVE.alive())
check("quiet: no change for 5 s", sd.LIVE.quiet(100, 0.3))
check("not quiet for an app it does not observe", not sd.LIVE.quiet(999, 0.3))
write_state(apps={"100": {"struct_t": time.time() - 0.1}})
check("not quiet just after a change", not sd.LIVE.quiet(100, 0.3))
write_state(big_frame_t=time.time() - 0.05)
check("not quiet while something big moves on screen", not sd.LIVE.quiet(100, 0.3))
write_state(t=time.time() - 10)
check("a stale heartbeat counts as no watcher", not sd.LIVE.alive() and sd.LIVE.changed_since(100, time.time()))

print("look ids shared between processes, click #id")
write_state()
text, ids = sd._look(desk.snapshot(), 150)
check("look lists the controls", '#2 link "314 comments"' in text, text)
sd.publish_look(ids)
desk.last_look, desk.last_look_t = {}, 0.0  # as if the MCP server process: only the file
reads = desk.reads
spot = sd._spot_for_id(2)
check("#2 from look.json, no re-read when nothing changed", (spot.x, spot.y) == (95, 108) and desk.reads == reads,
      (spot.x, spot.y, desk.reads - reads))
write_state(apps={"100": {"struct_t": time.time() + 1}})  # the page changed after the look: moved down 200
desk.elements = [El(9, "link", "314 comments", (50, 300, 90, 16)), El(4, "link", "other", (50, 100, 90, 16))]
spot = sd._spot_for_id(2)
check("#2 found again where it moved", (spot.x, spot.y) == (95, 308), (spot.x, spot.y))
desk.elements = [El(4, "link", "other", (50, 100, 90, 16))]
try:
    sd._spot_for_id(2)
    check("#2 gone: an error, not a wrong click", False)
except LookupError as exc:
    check("#2 gone: an error, not a wrong click", "no longer on screen" in str(exc), exc)
write_state()
desk.last_input_t = time.time() + 1  # blackbird itself clicked or scrolled since the look
desk.elements = [El(9, "link", "314 comments", (50, 500, 90, 16))]
spot = sd._spot_for_id(2)
check("after blackbird's own input: checks again", spot.y == 508, spot.y)
desk.last_input_t = 0.0

print("Eyes: the screen sent with a request")
eyes = sd.Eyes()
eyes.proc = SimpleNamespace(poll=lambda: None, stdin=SimpleNamespace(write=lambda s: None, flush=lambda: None))
eyes.status.update(ax=True, screen=True)
desk.elements = [El(1, "link", "Hacker News", (10, 10, 100, 20)), El(2, "link", "314 comments", (50, 100, 90, 16))]
eyes.retarget()
check("observes the target app", eyes.target_pid == 100 and 100 in eyes.observed)
time.sleep(0.01)
lines = []
first = eyes.for_request(lines.append)
check("first request reads the window", "read in" in lines[-1] and '"314 comments"' in first, lines)
check("header tells Haiku to act at once", first.startswith("(What was on screen") and "no look needed" in first)
reads = desk.reads
second = eyes.for_request(lines.append)
check("second request uses the ready copy (no read)", desk.reads == reads and "ready" in lines[-1], lines[-1])
eyes.changed[100] = time.time()
eyes.for_request(lines.append)
check("after an Accessibility event it reads again", desk.reads == reads + 1, lines[-1])
desk.window.title = "Comments | Hacker News"
eyes.for_request(lines.append)
check("a new title means a new read", desk.reads == reads + 2)
eyes.status["ax"] = False
check("no Accessibility: sends nothing", eyes.for_request() == "")
eyes.status["ax"] = True
eyes.frames.append((time.time(), 0.2, [[20, 20, 50, 50]]))
check("last_change sees a frame inside the window", eyes.last_change(100, desk.window.box) > time.time() - 1)
eyes2 = sd.Eyes()
eyes2.frames.append((time.time(), 0.2, [[2000, 20, 50, 50]]))
check("but not one outside it", eyes2.last_change(100, desk.window.box) == 0.0)

print("frames count as changes (apps that send no Accessibility events)")
eyes.cache = None
eyes.for_request(lines.append)
reads = desk.reads
eyes.home_box = (600, 500, 400, 300)  # blackbird's Terminal, overlapping the window's corner
eyes.frames.append((time.time() + 0.01, 0.001, [[650, 550, 100, 20]]))
eyes.for_request(lines.append)
check("typing in blackbird's own Terminal keeps the copy", desk.reads == reads, lines[-1])
eyes.frames.append((time.time() + 0.02, 0.001, [[100, 100, 40, 20]]))
eyes.for_request(lines.append)
check("a frame inside the window means a new read", desk.reads == reads + 1, lines[-1])
eyes.target_box = desk.window.box
eyes.wake.clear()
eyes.proc = SimpleNamespace(poll=lambda: None, stdin=SimpleNamespace(write=lambda s: None, flush=lambda: None),
                            stdout=iter([json.dumps({"e": "frame", "area": 0.01, "rects": [[100, 100, 40, 20]],
                                                     "t": time.time()}) + "\n"]))
eyes._events()
check("such a frame wakes the background reader", eyes.wake.is_set())

print("picture search time limit")
import localdive.api as ldapi
real = ldapi.locate
ldapi.locate = lambda d: (time.sleep(3), {"ok": True})[1]
t0 = time.monotonic()
r = sd._locate_by_picture("comments", 0.5)
check("gives up after its limit", not r["ok"] and time.monotonic() - t0 < 1.0 and "gave up" in r["error"], r)
for error, code in (("Cannot connect to Ollama at http://127.0.0.1:11434.", "model_error"), ("The model x is not installed in Ollama.", "missing"), ("No model server was found.", "")):
    ldapi.locate = lambda d: {"ok": False, "error": error, "code": code, "fix": "Start it.", "found": False}
    r = sd._locate_by_picture("Send", 0.5)
    check("without Ollama it only says that it is not there", not r["ok"] and "could not find 'Send'" in r["error"] and "screenshot" in r["error"] and "llama" not in str(r) and "Start" not in str(r), r)
ldapi.locate = lambda d: {"ok": True, "x": 5, "y": 6, "note": "Send"}; check("what it finds is used as before", sd._locate_by_picture("Send", 0.5)["x"] == 5)
ldapi.locate = real

print("watches")
notes = []
ran = []
sd.act = lambda steps, confirmed=False, look=False: (ran.append(list(steps)), {"ok": True})[1]
write_state()
engine = sd.Watches.__new__(sd.Watches)
engine.eyes, engine.notify, engine.active = eyes, notes.append, {}
engine.wake = __import__("threading").Event()


def tick(times=1):
    for _ in range(times):
        engine._load()
        for w in list(engine.active.values()):
            engine._check(w, time.time())


r = sd.add_watch("download")
check("download watch armed", r["ok"] and "no download in progress" in r["now"], r)
tick()
(downloads / "big.zip.crdownload").write_text("x")
time.sleep(1.05); tick()
check("sees the download running, no alert yet", not notes and engine.active and
      next(iter(engine.active.values()))["_seen"] == ["big.zip.crdownload"], notes)
(downloads / "big.zip.crdownload").rename(downloads / "big.zip")
time.sleep(1.05); tick()
check("alert when it finishes", notes == ["Download finished: big.zip"], notes)
check("watch ended and its file is gone", not engine.active and not list(sd.WATCHES_DIR.glob("*.json")))

notes.clear()
desk.elements = [El(1, "button", "Play", (10, 10, 50, 20))]
r = sd.add_watch("appears", "Skip", then=["click Skip"], repeat=True)
check("appears watch armed, not on screen now", r["ok"] and "not on screen now" in r["now"], r)
tick()
check("nothing yet", not notes and not ran)
desk.elements.append(El(5, "button", "Skip Ad", (900, 600, 80, 30)))
eyes.changed[100] = time.time() + 0.001
tick()
check("Skip shows up: clicked, and no notice about it", not notes and ran == [["click Skip"]], (notes, ran))
eyes.changed[100] = time.time() + 0.002
tick()
check("still there: no second click", ran == [["click Skip"]], ran)
desk.elements.pop()
for w in engine.active.values():
    w["_fired"] -= 3  # past the 2 s cool-down
eyes.changed[100] = time.time() + 0.003
tick()
desk.elements.append(El(6, "button", "Skip", (900, 600, 80, 30)))
eyes.changed[100] = time.time() + 0.004
tick()
check("next ad: clicked again (repeat)", len(ran) == 2, ran)
desk.elements = [El(7, "button", "Skipper", (900, 600, 80, 30))]
check("words must match whole: 'Skipper' is not 'Skip'", not sd._shows(desk.window, "Skip"))
desk.elements = [El(7, "button", "Skip Ad", (900, 600, 80, 30))]
check("'Skip Ad' contains the word 'Skip'", sd._shows(desk.window, "Skip"))
r = sd.watch_cancel = sd.cancel_watches("all")
tick()
check("cancel all stops it", not engine.active)

notes.clear()
desk.window.title = "Inbox (2) - Gmail"
r = sd.add_watch("title")
tick()
check("title watch: quiet while the title stays", not notes)
desk.window.title = "Inbox (3) - Gmail"
eyes.changed[100] = time.time() + 0.01
tick()
check("new mail: title changed alert", notes == ["Safari: Inbox (3) - Gmail"], notes)

notes.clear()
r = sd.add_watch("disappears", "Uploading", say="Your upload is done")
desk.elements = [El(1, "text", "Uploading 40%", (10, 10, 50, 20))]
check("disappears needs the words", r["ok"])
eyes.changed[100] = time.time() + 0.02
tick()
check("still uploading: no alert", not notes, notes)
desk.elements = [El(1, "text", "Upload complete", (10, 10, 50, 20))]
eyes.changed[100] = time.time() + 0.03
tick()
check("uploading gone: the say text", notes == ["Your upload is done"], notes)

notes.clear()
r = sd.add_watch("still", "1")
eyes.changed[100] = time.time()
tick()
check("still: not yet", not notes)
time.sleep(1.1)
tick()
check("still for 1 s: alert", notes == ["Safari has stopped changing"], notes)

notes.clear()
write_state()  # the fake heartbeat is only good for 3 s
r = sd.add_watch("appears", "Done", minutes=1)
engine._load()
for w in engine.active.values():
    w["until"] = time.time() - 1
tick()
check("time up: says so and ends", notes and "time is up" in notes[0] and not engine.active, notes)

notes.clear()
r = sd.add_watch("appears", "Done")
desk.window = None
tick()
check("window closed: says so", notes == ["The Safari window I was watching has closed."], notes)
desk.window = SimpleNamespace(id=7, pid=100, app="Safari", title="x", box=(0, 0, 1000, 800))

# what only eyes can tell: a picture of the window, judged by a small session of its own
notes.clear(); ran.clear()
judged, asked = [], []
sd.window_picture = lambda box, max_side=1024: "PICTURE"
engine.glance = SimpleNamespace(holds=lambda picture, text: (judged.append(text), answers.pop(0))[1], close=lambda: judged.append("closed"))
sd.ASKS[:] = [lambda text, note: asked.append((text, note))]; sd.screen_picture = lambda *a: "SCREEN"
frame = lambda ago=0.3: eyes.frames.append((time.time() - ago, 0.2, [(100, 100, 300, 300)]))
answers = [False, None, True, True, False, True]
r = sd.add_watch("looks", "Luke, on the left, has won", then=["click Take photo", "ask draw the winning move on the screen"], repeat=True)
check("watching by picture", r["ok"], r)
frame(); tick(); check("judged once, not true yet", len(judged) == 1 and not ran, judged)
tick(3); check("the same picture is not judged again", len(judged) == 1, judged)
time.sleep(0.02); frame(0.0); tick(); check("while it moves it waits", len(judged) == 1, judged)
time.sleep(0.2); tick(3); check("no answer: not again at once", len(judged) == 2, judged)
for w in engine.active.values(): w["_again"] = 0.0
time.sleep(1.0); tick(3); check("... but a little later", len(judged) == 3, judged)
check("true: the photo at once, and the drawing goes to Haiku", ran == [["click Take photo"]] and asked and asked[0][0].startswith("draw the winning move") and "just happened" in asked[0][1], (ran, asked))
check("... with the picture of that moment, so that it need not fetch one", asked[0][1].picture == "SCREEN" and "No screenshot is needed" in asked[0][1] and "picture=true" not in asked[0][1] and ("a " + asked[0][1] + " b").picture == "SCREEN", asked)
check("... and what was done since, and how old it is", "done since: click Take photo" in asked[0][1] and ("a " + asked[0][1] + " b").at == asked[0][1].at > time.time() - 60, asked)
check("nothing is shown about it", not notes, notes)
for w in engine.active.values(): w["_fired"] -= 3
time.sleep(1.0); frame(0.0); time.sleep(0.2); tick(3); check("still true: not twice", len(ran) == 1, ran)
time.sleep(1.0); frame(0.0); time.sleep(0.2); tick(3); time.sleep(1.0); frame(0.0); time.sleep(0.2); tick(3); check("the next round: once more", len(ran) == 2, ran)
before, looks_at = len(judged), desk.target
desk.target = lambda *a, **k: SimpleNamespace(id=99, pid=5, app="Mail", title="private", box=(200, 200, 600, 500))
time.sleep(1.0); frame(0.0); time.sleep(0.2); tick(3); check("another window lies over it: that is not looked at", len(judged) == before, judged)
desk.target = looks_at
sd.cancel_watches("all"); tick()
check("cancelled: its session is closed", judged[-1] == "closed", judged)
write_state()
won = "Luke, the person on the left, has won the round"; first = sd.add_watch("looks", won, then=["click Take photo"], repeat=True); again = sd.add_watch("looks", "Luke, the person on the left, has won the round again", then=["click Take photo", "ask draw the winning move"])
check("the same again, with more to do: in place of the first, or both take a photo", [w["id"] for w in sd.list_watches()] == [again["id"]], sd.list_watches())
sound = sd.add_watch("looks", won, then=["click Play sound"]); check("... but nothing the first one was to do gets lost", len(sd.list_watches()) == 2, sd.list_watches())
lost = sd.add_watch("looks", "Luke, the person on the left, has lost the round", then=["click Take photo", "ask draw the winning move"]); check("... and won is not lost", len(sd.list_watches()) == 3)
sd.cancel_watches("all"); tick()
sd.window_picture = lambda box, max_side=1024: None
write_state()
r = sd.add_watch("looks", "a goal"); check("no picture of the window: says so at once", not r["ok"] and "main display" in r["error"], r)
r = sd.add_watch("looks", ""); check("needs to know what to look for", not r["ok"])

r = sd.add_watch("explodes")
check("unknown kind refused", not r["ok"])
r = sd.add_watch("appears", "")
check("appears without words refused", not r["ok"])
r = sd.add_watch("appears", "X", then=["fly to the moon"])
check("then with a command act does not know refused", not r["ok"], r)
write_state(t=time.time() - 10)
r = sd.add_watch("download")
check("refused when blackbird's watcher is not running", not r["ok"] and "not running" in r["error"], r)

for a, b in (("Luke has won the round", "Andrew has won the round"), ("White has won the game of chess", "Black has won the game of chess"), ("Luke shows a thumbs up", "Luke shows a thumbs down"), ("Payment to Anna is complete", "Payment to Ben is complete"),
             ("The cat is in the box", "The cat is out of the box"), ("✓", "✗")): check(f"two things to wait for: {a!r}, {b!r}", not sd._alike(a, b))
check("the same thing again", sd._alike("Luke has won the round", "Luke has won the round again") and sd._alike("✓", "✓"))

# the yes or no about a picture ("- yes or no? No." took the photo before anybody had shown a hand, 2026-12-25)
glance = sd.Glance()
for said, right in (("Two figures, no hands or gestures shown, no result displayed - yes or no? No.", False), ("left rock, right scissors, left won - yes or no? Yes.", True), ("left won. Yes or no: yes", True),
                    ("nothing yet - yes/no: no", False), ("nothing to see - yes or no", None), ("left won - no or yes? yes", True), ("left paper, right rock, paper wins, left won - yes", True), ("left rock, right paper, right won - no", False),
                    ("No hands are shown - not yet", False), ("yes", True), ("an empty room", None)):
    glance.ask = lambda *a, said=said: said
    check(f"the answer {said!r}", glance.holds("", "Luke wins") is right, glance.holds("", "Luke wins"))
glance.ask = lambda *a: None; check("... and none at all", glance.holds("", "Luke wins") is None)

print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
