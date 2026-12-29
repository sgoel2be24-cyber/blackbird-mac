"""Building by hand in Blender (2026-12-22). First the words, the order of things and the key codes, with nothing real behind
them; then a real Blender in a window of its own, whose keys come in through its test entrance (--enable-event-simulate),
so your mouse and keyboard are left alone. "quick" as argument leaves out the second part. Saves nothing."""
import re, importlib.util, json, os, socket, subprocess, sys, tempfile, threading, time
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
BLENDER = "/Applications/Blender.app/Contents/MacOS/Blender"
good = bad = 0


def check(name, ok, detail=""):
    global good, bad
    good, bad = good + bool(ok), bad + (not ok)
    print(("  ✓ " if ok else "  ✗ ") + name + ("" if ok else f"   {str(detail)[:500]}"), flush=True)


def load(name, file):
    spec = importlib.util.spec_from_file_location(name, HERE.parent / file)
    module = sys.modules[name] = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


box = Path(tempfile.mkdtemp(prefix="sky", dir="/tmp"))
os.environ |= {"BLACKBIRD_BLENDER_SOCKET": str(box / "b.sock"), "BLACKBIRD_DESKTOP": str(box)}
H = load("blackbird_hands", "blackbird-hands.py")

# ---------------------------------------------------------------- the words
C = H.clauses
check("a line with several steps", C("add cube Body size 4 2 1 at 0 0 .5 color red metal .3")
      == [("add", ["cube", "Body"]), ("size", ["4", "2", "1"]), ("at", ["0", "0", ".5"]), ("color", ["red"]), ("metal", [".3"])])
check("a face, pulled and made smaller", C("face top extrude .4 scale .8 .9 1") == [("face", ["top"]), ("extrude", [".4"]), ("scale", [".8", ".9", "1"])])
check("names that are steps too", C("add cube Top at 0 0 1")[0] == ("add", ["cube", "Top"]) and C("pick Face") == [("pick", ["Face"])] and C("add cube row size 1") [0] == ("add", ["cube", "row"]))
check("the places of cuts are not the place of a thing", C("cut x at -.5 1.2") == [("cut", ["x", "at", "-.5", "1.2"])])
check("several names", C("pick Tire, Hub color black") == [("pick", ["Tire", ",", "Hub"]), ("color", ["black"])])
check("quoted words are never steps", C('add text "at the top" Sign size 2') == [("add", ["text", "at the top", "Sign"]), ("size", ["2"])])
check("other words for the same", [v for v, _ in C("select Hat rotate 0 0 9 colour red")] == ["pick", "turn", "color"])
check("a movement", C("make Snowman dance") == [("make", ["Snowman", "dance"])])
try:
    C("hello there"); check("nonsense is refused", False)
except H.Trouble as exc:
    check("nonsense is refused", "'hello' is not a step" in str(exc), exc)
L = H.lines_of
check("unfinished: the last line still waits", L("add cube A\nsize 1 2", whole=False) == ["add cube A"] and L("add cube A\nsize 1 2", whole=True) == ["add cube A", "size 1 2"])
check("remarks go, colours stay", L("color #ff0000 # red\n# the hat\nadd cone Hat // pointed\nlast\n", whole=True) == ["color #ff0000", "add cone Hat"])
check("numbers as Blender takes them", [H.typed(v) for v in (.5, -1.25, 0, -0.00001, 3)] == ["0.5", "1.25-", "0", "0", "3"])

# ---------------------------------------------------------------- the order of things
class Fake:
    """Hands that write down what they are told."""
    log, wait = [], threading.Event()
    def __init__(s, stopped): s.stopped = stopped; Fake.log.append("new")
    def run(s, line):
        if s.stopped(): raise H.Halt("stopped")
        if "WAIT" in line: Fake.wait.wait(3)
        if "BAD" in line: raise H.Trouble("no such thing")
        if "AWAY" in line: raise H.Halt("another app came in front")
        if "BROKEN" in line: raise OSError("Blender closed")
        Fake.log.append(line)
    def finish(s): Fake.log.append("finish")
    def begin(s): Fake.log.append("begin")
    def leave(s): Fake.log.append("leave")


def until(test, seconds=2.0):
    end = time.monotonic() + seconds
    while not test() and time.monotonic() < end:
        time.sleep(0.002)
    return bool(test())


stop_at = [0.0]
b = H.Builder(Fake, lambda: Fake.log.append("ready"), lambda t: stop_at[0] >= t)
b.part("k1", "add cube A\nadd cu")
check("the first line is done while the second is still being written", until(lambda: Fake.log == ["ready", "new", "add cube A"]), Fake.log)
b.part("k1", "add cube A\nadd cube B\nadd c")
r = b.run("add cube A\nadd cube B\nadd cube C")
check("nothing twice, the rest at the end, then it is shown", Fake.log == ["ready", "new", "add cube A", "add cube B", "add cube C", "finish"] and r["ok"] and r["done"] == 3, (Fake.log, r))
Fake.log.clear(); r = b.run("add cube A\nadd cube B\nadd cube C")
check("asked again, it is built again", Fake.log.count("add cube A") == 1 and r["done"] == 3, Fake.log)
Fake.log.clear(); r = b.run("add cube A\nBAD step\nadd cube C")
check("one bad step does not end it, and is told", Fake.log[-2:] == ["add cube C", "finish"] and not r["ok"] and r["done"] == 2 and "1 of 3 steps did not work" in r["error"] and "no such thing" in r["error"], r)
Fake.log.clear(); b.part("k2", "add cube A\nadd cube X\n"); until(lambda: "add cube X" in Fake.log); r = b.run("add cube Q\nadd cube R")
check("another list than was announced: built from its start", r["done"] == 2 and Fake.log[-3:] == ["add cube Q", "add cube R", "finish"], Fake.log)
Fake.log.clear(); Fake.wait.clear(); out = []
t = threading.Thread(target=lambda: out.append(b.run("WAIT\nadd cube B\nadd cube C"))); t.start(); time.sleep(0.05); stop_at[0] = time.time(); Fake.wait.set(); t.join(3)
check("stop: nothing more is done, and Opus hears it", out and out[0].get("stopped") and "add cube B" not in Fake.log and "finish" not in Fake.log and "leave" in Fake.log, (out, Fake.log))
Fake.log.clear(); time.sleep(0.01); r = b.run("add cube D")
check("after a stop the next one works, and starts by tidying up", r["ok"] and Fake.log == ["ready", "new", "begin", "add cube D", "finish"], (r, Fake.log))
r = b.run("add cube A\nAWAY\nadd cube B")
check("another app in front ends it", not r["ok"] and r.get("left") and "Stopped after 1 of 3 steps: another app came in front" in r["error"], r)
Fake.log.clear(); b.part("k9", "add cube A\nAWAY\n"); check("... also while it is still being written: said at once, nothing more is done", until(lambda: b.part("k9", "add cube A\nAWAY\nadd cube B\n")) and "add cube B" not in Fake.log, Fake.log)
r = b.run("add cube A\nAWAY\nadd cube B\nadd cube C"); check("... and at the end", r.get("left") and r["done"] == 1 and "add cube C" not in Fake.log, (r, Fake.log))
r = b.run("add cube A\nadd cube B"); check("... the next one works", r["ok"] and not r.get("left"), r)
r = b.run("add cube A\nBAD step"); check("a failed step leaves a line for the log", "how" not in r or "BAD step" in r["how"][0], r)
r = b.run("BROKEN\nadd cube B")
check("Blender closed: said, not waited for", not r["ok"] and "Blender closed" in r["error"], r)

# ---------------------------------------------------------------- the real keyboard and mouse, as far as the system's door
sent = []
Quartz = SimpleNamespace(kCGEventSourceStateHIDSystemState=1, kCGEventFlagMaskSecondaryFn=1 << 23, kCGEventFlagMaskNumericPad=1 << 21, kCGWindowListOptionOnScreenOnly=1,
    kCGWindowListExcludeDesktopElements=16, kCGNullWindowID=0, kCGMouseButtonLeft=0, kCGMouseEventClickState=1, kCGHIDEventTap=0, kCGScrollEventUnitLine=1,
    CGEventSourceCreate=lambda s: "source", CGEventSourceSetLocalEventsSuppressionInterval=lambda s, n: None,
    CGEventCreateKeyboardEvent=lambda s, code, down: {"key": code, "down": down, "flags": 0}, CGEventGetFlags=lambda e: e["flags"], CGEventSetFlags=lambda e, f: e.update(flags=f),
    CGEventKeyboardSetUnicodeString=lambda e, n, c: e.update(char=c), CGEventPostToPid=lambda pid, e: sent.append(e | {"pid": pid}),
    CGEventCreateMouseEvent=lambda s, kind, at, button: {"mouse": kind, "at": at, "flags": 0}, CGEventSetIntegerValueField=lambda e, f, v: e.update(clicks=v), CGEventPost=lambda tap, e: sent.append(e),
    CGEventCreateScrollWheelEvent=lambda s, u, n, by: {"wheel": by}, CGEventCreate=lambda s: None, CGEventGetLocation=lambda e: SimpleNamespace(x=110, y=120),
    CGWindowListCopyWindowInfo=lambda *a: [{"kCGWindowOwnerPID": 7, "kCGWindowLayer": 0, "kCGWindowBounds": {"X": 100, "Y": 50, "Width": 1000, "Height": 600}},
                                           {"kCGWindowOwnerPID": 9, "kCGWindowLayer": 0, "kCGWindowBounds": {"X": 0, "Y": 0, "Width": 3000, "Height": 3000}}])
was = sys.modules.get("Quartz"); sys.modules["Quartz"] = Quartz
front = [7]
hand = H.MacHand(lambda: front[0], lambda: {"z": (16, 0)})
hand.window({"pid": 7, "window": [2000, 1200]})
hand.key("a", shift=True)
check("shift and a key: down, down, up, up, to Blender only", [(e["key"], e["down"], bool(e["flags"] & (1 << 17)), e["pid"]) for e in sent] == [(56, True, True, 7), (0, True, True, 7), (0, False, True, 7), (56, False, False, 7)], sent)
sent.clear(); made = Quartz.CGEventCreateKeyboardEvent; Quartz.CGEventCreateKeyboardEvent = lambda s, code, down: {"key": code, "down": down, "flags": 1 << 23 | (1 << 21 if code in (83, 124) else 0)}
hand.tap("a"); hand.tap("num1"); hand.tap("f3"); Quartz.CGEventCreateKeyboardEvent = made
check("fn is held, or stuck: a letter and the keypad go out without it, F3 has it in itself", [e["flags"] for e in sent if e["down"]] == [0, 1 << 21, 1 << 23], sent)
sent.clear(); hand.key("z")
check("your keyboard's own layout decides where a letter is", sent[0]["key"] == 16, sent)
sent.clear(); hand.text("-1.5é")
check("text comes as written", [e["char"] for e in sent if e["down"]] == list("-1.5é"), sent)
sent.clear(); hand.click(400, 1000)
check("Blender counts from below and in fine pixels, the screen from above in points", [e["at"] for e in sent] == [(300.0, 150.0)] * 3 and [e["mouse"] for e in sent] == [5, 1, 2], sent)
sent.clear(); hand.click(400, 1000, shift=True)
check("a click with shift", [e.get("key") or e.get("mouse") for e in sent] == [5, 56, 1, 2, 56] and all(e["flags"] & (1 << 17) for e in sent[1:4]), sent)
sent.clear(); front[0] = 9; hand.read = -1e9
try:
    hand.window({"pid": 7, "window": [2000, 1200]}); check("you went to another app: nothing more is pressed", False)
except H.Halt:
    check("you went to another app: nothing more is pressed", not sent)
def refused(do):
    sent.clear()
    try: do(); return False
    except H.Halt: return not [e for e in sent if e.get("mouse") != 5]
seen = {"pid": 7, "window": [2000, 1200]}
check("... and it stays so, even if Blender is in front again", not front.__setitem__(0, 7) and refused(lambda: hand.window(seen)) and refused(lambda: hand.click(400, 1000)))
hand.fresh(); hand.window(seen); sent.clear(); hand.click(400, 1000); check("... until the next list of steps", len(sent) == 3, sent)
front[0] = 9; check("left between the last look and a click: no click", refused(lambda: hand.click(400, 1000)))
front[0] = 7; hand.fresh(); hand.window(seen); front[0] = 9; check("... nor a turn of the wheel", refused(lambda: hand.wheel(True)))
front[0] = 7; hand.fresh(); hand.window(seen); front[0] = 9; check("... nor a drag", refused(lambda: hand.drag(1, 1, 9, 9)))
front[0] = 7; hand.fresh(); hand.window(seen); time.sleep(0.03); front[0] = 9; time.sleep(0.03); front[0] = 7
check("away for only 30 ms, as when a click brings Blender back: noticed", refused(lambda: hand.window(seen)))
if was is None: del sys.modules["Quartz"]
else: sys.modules["Quartz"] = was

# ---------------------------------------------------------------- blackbird's side: one pair of hands for two processes
sys.argv = ["blackbird.py"]
sd = load("blackbird", "blackbird.py")
sd.BLENDER.ask = lambda **what: {"ok": True, "hands": True, "objects": ["A"]}
Fake.log.clear(); stop_at[0] = 0.0
sd.BUILD.builder = H.Builder(Fake, lambda: None, lambda t: False)
check("no blackbird listens: the tool server uses its own hands", sd.BUILD.build("add cube A")["objects"] == ["A"] and Fake.log[-1] == "finish")
sd.BUILD.listen()
Fake.log.clear(); left = sd.BUILD.build("add cube A\nAWAY\nadd cube B"); second = sd.BUILD.build("add cube C")
check("you left: nothing more is built by another call of the same request", left.get("left") and second.get("left") and second["done"] == 0 and "add cube C" not in Fake.log and "ready" not in Fake.log[3:], (left, second, Fake.log))
check("... nor by one being written", sd.BUILD.part("w", "add cube D\nadd") is True and "add cube D" not in Fake.log)
sd.BUILD.welcome(); check("... but by your next request", sd.BUILD.build("add cube E")["ok"] and Fake.log[-2:] == ["add cube E", "finish"], Fake.log)
sd.BUILD.part("x", "add cube F\nAWAY\nadd"); until(lambda: sd.BUILD.part("x", "add cube F\nAWAY\nadd")); r = sd.BUILD.build("add cube F\nother words\nadd cube G")
check("the list came out differently than announced: still not begun again", r.get("left") and Fake.log.count("add cube F") == 1 and "add cube G" not in Fake.log, (r, Fake.log))
sd.BUILD.part("y", "add cube H\n"); sd.BUILD.welcome(); sd.BUILD.part("y2", "add cube I\nAWAY\nadd"); until(lambda: sd.BUILD.away or sd.BUILD.part("y2", "add cube I\nAWAY\nadd")); sd.BUILD.welcome()
check("cut off and never finished: the next request does not wait for it", sd.BUILD.build("add cube J")["ok"], Fake.log)
sd.BUILD.part("t", "add cube Early\nadd cu"); until(lambda: "add cube Early" in Fake.log)
other = sd.Build(); other.builder = "must not be used"
r = other.build("add cube Early\nadd cube Late")
check("it listens: the list is finished where it was begun", r["ok"] and r["done"] == 2 and Fake.log.count("add cube Early") == 1, (r, Fake.log))
check("the door is yours alone", sd.BUILD.address().stat().st_mode & 0o077 == 0)
Fake.log.clear(); sd.BLENDER.alive = lambda: True
for said, step in {"make the hat smaller": "grow 0.7 the hat", "make it bigger": "grow 1.4 it", "clear everything": "clear", "two more": "more 2 it", "another snowman": "more 1 the snowman"}.items():
    got = sd.blender_said(said)
    check(f"{said!r} is done by hand too", got and sd._by_hand(got[1]) == step, (got, got and sd._by_hand(got[1])))
sd._in_blender("clear()"); check("... by the same hands", Fake.log[-2:] == ["clear", "finish"], Fake.log)
check("a movement is not", not any(sd._by_hand(sd.blender_said(q)[1]) for q in ("make it dance", "stop dancing", "faster", "show it from the side")))
sd.BLENDER.ask = lambda **what: {"ok": True}; sd.BLENDER.ready = lambda: None
sd.may_control = lambda: True
try:
    sd.Build.ready(); check("a Blender from before the update is named as such", False)
except RuntimeError as exc:
    check("a Blender from before the update is named as such", "quit Blender" in str(exc), exc)

check("Opus is told to begin at once (without this it thinks for 13 to 20 s first)", "Begin the call at once with the main shape" in sd.BLENDER_DOC)
check("every step it is told of exists", all(f" {v} " in f" {sd.BLENDER_DOC} ".replace("\n", " ").replace("/", " ") for v in ("add", "pick", "copy", "mirror", "row", "cut", "extrude", "inset", "bevel", "grow", "more", "undo")))

if "quick" in sys.argv[1:] or os.environ.get("QUICK") or not Path(BLENDER).exists():
    print(f"{good} passed, {bad} failed"); sys.stdout.flush(); os._exit(bool(bad))

# ---------------------------------------------------------------- a real Blender
proc = subprocess.Popen([BLENDER, "--factory-startup", "--enable-event-simulate", "--no-window-focus", "--window-geometry", "60", "60", "1200", "800", "--python", str(HERE.parent / "blackbird-blender.py")],
                        stdin=subprocess.DEVNULL, stdout=open(box / "log", "w"), stderr=subprocess.STDOUT)
try:
    check("Blender opens", until(lambda: (box / "b.sock").exists(), 30)); time.sleep(1.0)
    line = sd.Line()
    stop = [False]
    hands = H.Hands(line.ask, H.TestHand(line.ask), lambda: stop[0], lambda code: line.ask(op="run", code=code))
    near = lambda a, b, by=0.004: a is not None and len(a) == len(b) and all(abs(x - y) <= by for x, y in zip(a, b))
    def do(text):
        for one in H.lines_of(text, True): hands.run(one)
        return hands.look(names=True, made=hands.made)
    def fails(name, text, *words):
        try: do(text); check(name, False, "it said nothing")
        except H.Trouble as exc: check(name, all(w in str(exc) for w in words), exc)

    s = do("add cube Body size 4 2 1 turn 0 0 30 at 1 -2 .5 color #336699 metal .4 rough .2")
    check("size, turn, place and name in one go", s["active"] == "Body" and near(s["size"], (4, 2, 1)) and near(s["turn"], (0, 0, 30)) and near(s["at"], (1, -2, .5)), s)
    check("colour, metal and roughness", s["material"]["color"] == "#336699" and s["material"]["metal"] == .4 and s["material"]["rough"] == .2, s["material"])
    check("Blender's own start things are gone", s["names"] == ["Body"], s["names"])
    s = do("move 0 0 1\nturn 0 0 -30\nsize - - 2"); check("move, turn back, one side only", near(s["at"], (1, -2, 1.5)) and near(s["size"], (4, 2, 2)), s)
    s = do("at 0 0 1\nedit\nface top inset .2 extrude .5"); check("a face goes in and up", s["mesh"][2] == 14 and near([s["middle_of_picked"][2]], [2.5]) and near(s["span_of_picked"], (3.6, 1.6, 0)), s)
    s = do("color yellow"); check("one face in another colour", len(s["slots"]) == 2 and s["picked_slots"] == [1], (s["slots"], s["picked_slots"]))
    picked = s["picked"]; lost = [2]; text = hands.hand.text
    def slip(what):  # the colour's code gets lost, twice: every way back is needed
        if re.fullmatch("[0-9a-f#]{6,7}", what) and lost[0]: lost[0] -= 1; return
        text(what)
    hands.hand.text = slip
    s = do("color #20c060 glow 3"); check("a slip while colouring a face: it is still picked, and coloured", not lost[0] and s["material"]["color"] == "#20c060" and s["material"]["glow"] == 3 and s["picked"] == picked and s["picked_slots"] == [2], (lost, s["material"], s["picked"], picked, s["picked_slots"]))
    whole, hands.mix_once, went = hands.mix_once, lambda look: (went.append(1), whole(look), do_nothing())[0], []
    def do_nothing():
        if len(went) == 1: hands.over_view(); hands.hand.key("a", alt=True); raise H.Trouble("a click went wrong")
    s = do("color #c02060"); check("... also when the faces are let go of and it goes wrong once", len(went) == 2 and s["material"]["color"] == "#c02060" and s["picked"] == picked and s["picked_slots"] == [3], (went, s["material"], s["picked"], s["picked_slots"]))
    del hands.mix_once; del hands.hand.text
    s = do("row - - 0 scale .5 .5 1"); check("a row of corners, made narrower", s["picked"][0] == 4 and near(s["span_of_picked"], (2, 1, 0)), s)
    s = do("row 2 - 2 at 1.5 - -"); check("... and put elsewhere", near([s["middle_of_picked"][0]], [1.5]), s["middle_of_picked"])
    s = do("done\nadd cube Wall size 4 .2 2 at 0 4 1\ncut x at -1 .5"); check("cuts where they were asked for", s["mesh"][0] == 16, s["mesh"])
    s = do("row .5 - -"); check("... exactly there", s["picked"][0] == 4 and near([s["middle_of_picked"][0]], [.5], .01), s)
    s = do("face front drop"); check("a hole", s["mesh"][2] == 13, s["mesh"])
    s = do("done\nadd cube Soap size 2 at 4 4 1\nround .2"); hands.do_edit([]); s = hands.look(); check("round edges, with a curve", s["mesh"][2] > 26, s["mesh"])
    s = do("done\nadd cylinder Can size 1 1 2 at 6 4 1\nround .1"); check("only sharp edges get round", near(s["size"], (1, 1, 2), .01) and s["smooth"], s)
    s = do("add sphere Eye size .4 at 1 -3 2 color #102030\nmirror x as Eye2"); check("mirrored to the other side", s["active"] == "Eye2" and near(s["at"], (-1, -3, 2)), s)
    s = do("copy Eye as Eye3 at 0 -3 2.5"); check("copied, with its colour", s["active"] == "Eye3" and near(s["at"], (0, -3, 2.5)) and s["material"]["color"] == "#102030", s)
    s = do("color white glow 4"); check("a copy gets a colour of its own, and glows", s["material"]["glow"] == 4 and hands.look()["material"]["users"] == 1, s["material"])
    s = do("pick Eye"); check("... the first one keeps its colour", s["material"]["color"] == "#102030" and s["material"]["glow"] == 0, s["material"])
    s = do("pick " + ", ".join(n for n in s["names"] if n != "Body")); check("all but one", len(s["selected"]) == s["count"] - 1 and s["active"] in s["selected"], (s["active"], s["selected"]))
    s = do("pick Eye, Eye2, Eye3"); check("several at once", s["selected"] == ["Eye", "Eye2", "Eye3"], s["selected"])
    s = do("color #ff0000"); check("... all in one colour", s["all_same"] and s["material"]["color"] == "#ff0000", s["material"])
    s = do("add cube Seed size .1 at 0 0 1\npick Wall\npick Seed"); check("something hidden inside another is found", s["selected"] == ["Seed"], s["selected"])
    s = do('add text "Hi you" Sign size 3 .3 .8 at 0 6 2 color red'); check("words, upright and solid", s["type"] == "MESH" and near(s["span"], (3, .3, .8), .02) and near(s["at"], (0, 6, 2), .02), s)
    n = s["count"]; s = do("pick Soap\ndelete"); check("deleted", s["count"] == n - 1 and "Soap" not in s["names"], s["names"])
    s = do("undo"); check("undone", s["count"] == n, s["names"])
    s = do("pick Eye, Eye2\njoin"); check("two become one", s["count"] == n - 1, s["names"])
    fails("a name that is not there: said, with those that are", "pick Nose", "there is no 'Nose'", "Body")
    fails("no such corner: said, with those that are", "edit Wall\nrow 9 - -", "no corner is at 9 - -", "Corners are at x")
    fails("no such shape", "add spaceship Falcon", "no shape 'spaceship'")
    hands.finish(); s = hands.look()
    check("left as one would show it", s["mode"] == "OBJECT" and not s["selected"] and not s["facing"] and not hands.look(names=True)["far"], s)
    check("movements know what was built by hand", line.ask(op="scene")["objects"] and line.ask(op="run", code="print(len(drawing()))")["printed"] == [str(s["count"])], line.ask(op="run", code="print(len(drawing()))"))
    do("make Body spin"); got = line.ask(op="run", code='print([o.name for o in bpy.context.scene.objects if o.get("moves")])')
    check("a movement (blackbird's own, not by hand)", "Body" in str(got.get("printed")), got)

    again = H.Hands(line.ask, H.TestHand(line.ask), lambda: stop[0], lambda code: line.ask(op="run", code=code))
    hands = again; n = s["count"]; s = do("add cube Next size 1 at 8 0 .5"); check("a new request builds beside what is there", s["count"] == n + 1, s["names"])
    s = do("clear"); check("clear takes all that blackbird made", s["count"] == 0, s["names"])
    do("add cube Body size 1 1 2 at 0 0 1 color blue\nadd sphere Head size .8 at 0 0 2.4\nadd cone Hat size .6 at 0 0 3"); hands.finish()
    s = do("grow 1.5 it"); s = do("pick Body"); check("'make it bigger': all of it, standing where it stood", near(s["size"], (1.5, 1.5, 3)) and near(s["at"], (0, 0, 1.5)), s)
    s = do("grow .5 the hat"); check("'make the hat smaller': only the hat, still on the head", s["active"] == "Hat" and near(s["size"], (.45, .45, .45)) and near([s["at"][2]], [4.05 + .225], .01), s)
    s = do("more 2 it"); check("'two more of it': beside it, all parts", s["count"] == 9 and s["at"][0] > 3, s["names"])
    fails("something that is not there", "grow 2 the wheels", "wheel")
    s = do("clear")
    s = do("add cube Cube size 2 at 0 0 0"); hands.finish(); hands = H.Hands(line.ask, H.TestHand(line.ask)); s = do("add sphere Ball at 3 0 1")
    check("a cube of yours that looks like Blender's own stays", s["names"] == ["Cube", "Ball"], s["names"])
    hands.finish(); line.ask(op="run", code="clear()"); hands = H.Hands(line.ask, H.TestHand(line.ask), lambda: stop[0])
    hands.look(); hands.over_view(); hands.hand.key("a", shift=True); hands.hand.text("cone"); hands.hand.key("enter"); hands.until(lambda s: s["count"] == 1)
    fails("things you made yourself are not cleared", "clear", "did not make")
    s = do("add cube Mine size 1 at 5 0 .5\nclear"); check("... also when blackbird's stand beside them", s["names"] == ["Cone"], s["names"])
    stop[0] = True
    try: do("add cube Late"); check("stop", False)
    except H.Halt: stop[0] = False; check("stop", hands.look()["count"] == 1)
except Exception:
    import traceback
    check("no surprise", False, traceback.format_exc()[-480:])
finally:
    proc.terminate(); proc.wait(10)
    print(f"{good} passed, {bad} failed"); sys.stdout.flush()
    import shutil
    shutil.rmtree(box, ignore_errors=True)
    os._exit(bool(bad))
