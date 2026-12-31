"""Short commands heard nearly right, and time lost before Claude acts: the tab words, a head start that was lost, a thing that is not there.
No microphone, no Claude, nothing on your screen."""
import importlib.util, json, os, sys, tempfile, time, types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ["BLACKBIRD_PEN"] = "off"
sys.argv = ["blackbird.py"]
spec = importlib.util.spec_from_file_location("blackbird", str(ROOT / "blackbird.py"))
sd = importlib.util.module_from_spec(spec); spec.loader.exec_module(sd)
sd.LIVE_DIR = Path(tempfile.mkdtemp(prefix="sks", dir="/tmp")); sd.LOOK_FILE = sd.LIVE_DIR / "look.json"
sd.may_control = lambda: True
ok = fail = 0


def check(name, cond, more=""):
    global ok, fail
    ok += bool(cond); fail += (not cond)
    print(("✓ " if cond else "✗ ") + name + (f"   {more}" if more != "" and not cond else ""))


class E:
    def __init__(self, role, name, enabled=True):
        self.role, self.name, self.visible, self.enabled, self.value, self.box, self.center = role, name, True, enabled, "", (10, 10, 100, 20), (60, 20)


front = types.SimpleNamespace(app="Google Chrome", title="Tents", pid=7, id=1, bundle="", box=(0, 0, 900, 900), focused=True)
screen, looks = [], []
real = sd.D
class Desk:
    actuator = types.SimpleNamespace(press_keys=lambda keys: None, click=lambda *a: None, type_text=lambda t: None)
    def __getattr__(self, name): return getattr(real, name)
    def target(self): return front
    def snapshot(self, *a, **k): looks.append(time.monotonic()); return types.SimpleNamespace(elements=list(screen), note="", window=front.title, app=front.app)
sd.D = Desk()
sd.MAC.close_panel = lambda: False
does = lambda said: " + ".join(s.label for s in sd.plan(sd.fix_heard(said)) or [])

# ---------------------------------------------------------------- a tab, heard nearly right
for said, want in [("Next time.", "next tab"), ("next tap", "next tab"), ("News app.", "press cmd+t"), ("No tab.", "press cmd+t"), ("Open the new tab.", "press cmd+t"), ("Lost tab.", "previous tab"),
                   ("Close this time.", "press cmd+w"), ("Close time.", "press cmd+w"), ("Switch tag.", "next tab"), ("Switch times.", "next tab"), ("Reloads.", "press cmd+r"),
                   ("to go forward.", "press cmd+]"), ("second tab", "tab 2 (cmd+2)"), ("tab two", "tab 2 (cmd+2)"), ("go to tab 3", "tab 3 (cmd+3)"), ("open the fourth tab", "tab 4 (cmd+4)")]:
    check(f"in a browser “{said}” does: {want}", does(said) == want, does(said))
for said in ("maybe next time", "See you next time.", "the next time we meet", "I have no time", "Next time I want to come along", "close to him", "Last time.", "The first time.", "Second time.", "new time"):
    check(f"“{said}” stays what it is", sd.fix_heard(said) == said and not does(said), (sd.fix_heard(said), does(said)))
for said in ("Open a new tab", "Last tab.", "Close the tab"): check(f"“{said}” was heard right: not a letter is changed", sd.fix_heard(said) == said, sd.fix_heard(said))
sd.TABBED["at"] = time.monotonic()
check("right after a tab was changed, “Last time.” means one too", does("Last time.") == "previous tab" and does("Second time.") == "tab 2 (cmd+2)", (does("Last time."), does("Second time.")))
sd.TABBED["at"] = -1e9
front.app = "Mail"; check("with no tabs in front the words stay", sd.fix_heard("Next time.") == "Next time." and sd.fix_heard("News app.") == "News app."); front.app = "Google Chrome"
sd.TYPED.update(text="I can't come", at=time.monotonic()); check("... and in a text you are saying", sd.fix_heard("Next time.") == "Next time."); sd.TYPED.update(text="", at=0.0)
names = sd.expected_names(0.7)
check("the short tab commands are listened for", {"Next tab", "New tab", "Last tab", "Second tab"} <= set(names), names[-40:])
check("what closes or loads anew is not: a “last tab” became “Close tab.”", not {"Close tab", "Close this tab", "Reload", "Refresh"} & set(names))
check("“Under” is compared with “Undo”, by its sound", "?Undo|Under" in names and "?Mute|Music" in names)
check("... only when it was short", not any("|" in n for n in sd.expected_names(2.0)) and "Next tab" not in sd.expected_names(2.0))
sd.run_step, was = (lambda *a, **k: None), sd.run_step
sd.run_fast(sd.plan("next tab"), out=lambda x: None); check("a tab changed at your word is noted", time.monotonic() - sd.TABBED["at"] < 1); sd.TABBED["at"] = -1e9
sd.run_fast(sd.plan("scroll down"), out=lambda x: None); check("... scrolling is not", sd.TABBED["at"] < 0); sd.run_step = was

# ---------------------------------------------------------------- a thing that is not there
asked = []
sd.read_spot = lambda words, *o: asked.append(words)
sd.page_is_told, sd.tells_nothing, sd.MCP_MODE = (lambda: True), (lambda *a: False), True


def seek(words, **more):
    looks.clear(); asked.clear(); t0 = time.monotonic()
    try: got = sd.find_spot(words, **more)
    except LookupError as exc: got = exc
    return got, time.monotonic() - t0


def shown(title="Tents", pid=7, ago=1.0, opened=60.0):
    sd.LOOK_FILE.write_text(json.dumps({"t": time.time() - ago, "pid": pid, "title": title, "ids": {}}))
    (sd.LIVE_DIR / "opened.json").write_text(json.dumps({"url": "https://a.b", "app": "Google Chrome", "at": time.time() - opened}))
    sd.OPENED[0] = time.monotonic() - opened


screen[:] = [E("button", "Reserve"), E("link", "Maps")]
shown(); got, took = seek("Images")
check(f"not on the page Claude was shown: said at once ({took:.2f} s)", isinstance(got, LookupError) and took < 0.3, (got, took))
check("... after two looks and one at the picture", len(looks) == 2 and asked == ["Images"], (len(looks), asked))
got, took = seek("Maps"); check("what is there is found as ever", got.name == "Maps" and took < 0.1, (got, took))
for what, more in [("the page has changed since", dict(title="Boats")), ("another app was shown", dict(pid=8)), ("it was opened a moment ago", dict(opened=2.0)), ("it was read right after it was opened", dict(ago=8.0, opened=9.0))]:
    shown(**more); check(f"{what}: it may still be loading", not sd.as_shown(front))
shown(); sd.WORKED["at"] = time.monotonic() - 1; check("something was done there a second ago: it may still change", not sd.as_shown(front)); sd.WORKED["at"] = -1e9
shown(title="Boats"); began = time.monotonic(); snap = Desk.snapshot
Desk.snapshot = lambda self, *a, **k: (screen.append(E("link", "Images")) if time.monotonic() - began > 0.8 and len(screen) == 2 else None, snap(self))[1]
got, took = seek("Images"); check(f"... and what comes late is waited for ({took:.2f} s)", getattr(got, "name", "") == "Images" and 0.7 < took < 1.6, (got, took))
Desk.snapshot = snap; screen[:] = [E("button", "Send", enabled=False)]; shown(); got, took = seek("Send")
check("greyed out is said as that", "greyed out" in str(got), got)
sd.D.last_look, sd.D.last_look_t = {}, 0.0; sd.publish_look({}); check("what Claude is shown goes with the title of its window", json.loads(sd.LOOK_FILE.read_text())["title"] == "Tents")

# ---------------------------------------------------------------- a head start for short requests too
events = []
ears = sd.WhisperEars(lambda kind, value: events.append((kind, value)), pause_for=lambda text: 0.45 if "bold" in text else 0.15)
for said, want in [("make it bold", True), ("stop", False)]:
    events.clear(); ears.began, ears.spoke, ears.ended, ears.asked, ears.asked_whole, ears.on, ears.ready = 0.0, 0.0, 1.0, 5, True, True, True
    ears.voice, ears.guess, ears.words, ears.text, ears.breaths, ears.hurry, ears.stray = False, None, None, said, [], False, False
    ears._answer({"id": 5, "text": said, "sure": -0.01, "seconds": 1.0})
    check(f"“{said}”: {'Claude may begin while it is still waited for more' if want else 'nothing to begin with'}", (("pausing", said) in events) is want, events)

# ---------------------------------------------------------------- woken when you begin to speak after a break
woke, playing = [], [False]
minds = sd.Minds.__new__(sd.Minds); now = time.monotonic()
minds.haiku = types.SimpleNamespace(last_asked=now - 20, last_primed=now - 900, renewed=0.0, lock=sd.threading.Lock(), early=None)
minds.warm = lambda prime=False: woke.append(prime)
sd.sound_playing = lambda: playing[0]


def wakes(sure=False):
    woke.clear(); said = minds.wake(sure); time.sleep(0.02)
    return said and woke == [True]


check("asked 20 s ago: its prompt is still kept", not wakes() and not wakes(sure=True) and not woke)
minds.haiku.last_asked = now - 400
check("nothing asked for more than five minutes: woken as you begin to speak", wakes())
check("... once", not wakes() and not woke)
minds.haiku.last_primed, minds.haiku.last_asked, minds.woken = now - 900, now - 700, now - 600
check("only talk came after the last time: the room does not wake it again so soon", not wakes())
check("... your key does", wakes(sure=True))
minds.haiku.last_primed, minds.woken = now - 2000, now - 1900; check("... and half an hour later anybody", wakes())
minds.haiku.last_primed, minds.haiku.last_asked, minds.woken = now - 900, now - 500, now - 600; check("a request came after it: the next break counts anew", wakes())
minds.haiku.last_primed, minds.woken, playing[0] = now - 900, -1e9, True; check("a video plays on this Mac: not by that", not wakes()); playing[0] = False
minds.haiku.last_primed, minds.haiku.last_asked, minds.haiku.renewed, minds.woken = now - 60, now - 90, now - 5, now - 60
check("the Mac slept, so its session is a new one: woken, though this clock says a minute", wakes()); check("... once", not wakes())
minds.haiku.last_primed, minds.haiku.last_asked, minds.haiku.renewed = now - 900, now - 500, 0.0
with minds.haiku.lock: check("it is at work: left alone", not wakes())
minds.haiku.early = {"request": "x"}; check("... or thinks ahead", not wakes()); minds.haiku.early = None

print(f"\n{ok} right, {fail} wrong"); sys.stdout.flush(); os._exit(bool(fail))
