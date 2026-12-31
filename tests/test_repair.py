"""Repairing itself (blackbird-repair.py): which fault is taken, what Opus is told, that nothing it does reaches this Mac, what makes a repair a good one, and whether it helped.
With a pretend Opus (fake_opus.py) and a history made up for it, in a copy of the folder; Claude is not asked."""
import importlib.util, json, os, shutil, subprocess, sys, tempfile, threading, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEMP = Path(tempfile.mkdtemp(prefix="skre", dir="/tmp")).resolve()
HOME = TEMP / "s"
os.environ["BLACKBIRD_PEN"] = "off"
shutil.copytree(ROOT, HOME, ignore=shutil.ignore_patterns("live", "whisper", "cohere", ".git", "tests", "*.log", "settings.json", "__pycache__", "*.bak-*"))
(HOME / "tests").mkdir(); (HOME / "live").mkdir()
for name in ("stand.py", "talk.txt"): shutil.copy(ROOT / "tests" / name, HOME / "tests" / name)
(HOME / "tests" / "test_small.py").write_text('from pathlib import Path\nimport sys\nsys.path.insert(0, str(Path(__file__).resolve().parent))\nfrom stand import *\ncheck("new tab", does("new tab") == ["press cmd+t"])\ncheck("undo", does("undo") == ["press cmd+z"])\ndone()\n')
(HOME / "tests" / "test_not_here.py").write_text('print("✗ needs the screen\\n3 right, 1 wrong"); raise SystemExit(1)\n')
(HOME / ".gitignore").write_text("live/\n__pycache__/\nblackbird-bar\nblackbird-keys\nblackbird-watch\nblackbird-pen\nblackbird-read\nblackbird-listen\nblackbird-hear\ncohere/\nwhisper/\n")
git = lambda *a: subprocess.run(["git", "-C", str(HOME), "-c", "user.name=Nora", "-c", "user.email=nora@example.com", *a], check=True, capture_output=True, text=True).stdout
git("init", "-q", "-b", "main"); git("add", "-A"); git("commit", "-qm", "As it is")


def load(name):
    spec = importlib.util.spec_from_file_location(f"blackbird_{name}", str(HOME / f"blackbird-{name}.py")); module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module); return module


R, L, M = load("repair"), load("learn"), load("memory"); L.make(HOME / "live" / "learned.json", M)
ok = fail = 0


def check(name, cond, more=""):
    global ok, fail
    ok += bool(cond); fail += (not cond)
    print(("✓ " if cond else "✗ ") + name + (f"   {more}" if more != "" and not cond else ""), flush=True)


NOW = time.time(); clock = [NOW - 5 * 86400]


def said(text, steps=(), who="instant", seconds=0.1, ok=True, gap=300, app="Google Chrome", **more):
    clock[0] += gap; return dict(t=clock[0], text=text, steps=list(steps), who=who, ok=ok, seconds=seconds, reply="", app=app, site="", why="", away=False) | more


# ---- which fault
again = said("freshen the page", ["press cmd+z"]); then = said("no, load the page again", ["press cmd+r"], gap=6)
asked = [said("new tab", ["press cmd+t"]), again, then, said("freshen this page please", ["press cmd+z"]), said("undo", ["press cmd+z"]),
         said("click on the first mail", ["click Invoice 3311 from Ada"], "Sonnet", 3.0), said("click on the top mail", ["click Lunch with Ada?"], "Sonnet", 3.1), said("click on the last mail there", ["click Your parcel"], "Sonnet", 2.9),
         said("what does this page say", ["look"], "Sonnet", 6.0), said("my password is tiger", ["press cmd+a"]), said("mail ada@example.com", ["open Mail"]), said("type dear Ada I miss you", ["type dear Ada I miss you"]),
         said("open the chart", [], "Haiku", 9.0, ok=False, away=True), said("open the garden plan", ["click Garden 2027"], "Sonnet", 4.0, ok=False, why="could not find 'Garden 2027': there are Ada's letters, Taxes")]
signs = {again["t"]: "corrected", asked[3]["t"]: "wrong", asked[9]["t"]: "wrong", asked[10]["t"]: "wrong", asked[11]["t"]: "wrong", asked[12]["t"]: "failed", asked[13]["t"]: "failed"}
found = R.problems(asked, signs, L, {}, NOW)
check("what went wrong is there, the weightiest first", [p["key"] for p in found] == ["wrong freshen page", "wrong open garden plan", "slow click click"], [(p["key"], p["weight"]) for p in found])
check("the same fault twice is one", len(found[0]["cases"]) == 2, found[0])
texts = json.dumps(found)
check("nothing with a password, an address or dictated words", not any(w in texts for w in ("tiger", "example.com", "miss you")), texts)
check("nor names that stood on the screen", not any(w in texts for w in ("Invoice", "Lunch", "parcel", "Ada", "2027", "Taxes")), texts)
check("nor what failed because Claude could not be had", "chart" not in texts, texts)
check("what you said right after is told", found[0]["cases"][-1]["then"] == "no, load the page again", found[0]["cases"])
slow = next(p for p in found if p["kind"] == "slow")
check("three requests that waited for Claude, for one simple step each, are a kind", len(slow["cases"]) == 3 and slow["cases"][0]["did"] == ["click (something on the screen)"], slow)
game = [said(words, ["click Go"], "Haiku", 9.0) for words in ("next move", "next move", "your next move", "next move", "next move")]
check("the same few words again and again are no kind: a move in a game needs thought", R.problems(game, {}, L, {}, NOW) == [], R.problems(game, {}, L, {}, NOW))
check("a fault it has tried is left alone for a month", R.problems(asked, signs, L, {found[0]["key"]: NOW - 86400}, NOW)[0]["key"] != found[0]["key"] and R.problems(asked, signs, L, {found[0]["key"]: NOW - 40 * 86400}, NOW)[0]["key"] == found[0]["key"])
check("what you marked as fine is none", not R.problems([again], {again["t"]: "fine"}, L, {}, NOW))
check("a name you said yourself stays", R._clean(["click Sign in"], "click sign in") == ["click Sign in"] and R._clean(["type hello ; press enter"], "say hello") == ["type hello", "press enter"] and R._clean(["type hello Ada"], "greet her") == ["type (a text)"], R._clean(["type hello Ada"], "greet her"))
told = R.told(found[0], [{"said": c["said"], "heard": c["said"], "does": ["press cmd+z"], "rest": [], "ran": ["_parse (2615)"]} for c in found[0]["cases"]], "tests/test_repair_1.py")
check("Opus is told what was said, what was done, and what you said then", all(w in told for w in ("“freshen the page”", "press cmd+z", "They marked it as wrong", "“no, load the page again”", "_parse (2615)", "tests/test_repair_1.py")), told)

check("links and long numbers are taken out", R._bare("open https://example.org/a?b=1 and call 030 1234567, then go back 30 seconds on example.org/x") == "open (a link) and call (a number), then go back 30 seconds on (a link)", R._bare("open https://example.org/a?b=1 and call 030 1234567, then go back 30 seconds on example.org/x"))

# ---- what speaks against a change
base = {"blackbird.py": "import os\n\ndef judge(x):\n    return x\n\ndef plan(x):\n    return [x]\n", "blackbird-mac.py": "import re\n\ndef everyday(x):\n    return None\n"}; T = "tests/test_repair_1.py"
against = lambda changed=("blackbird.py", T), theirs=(), test="done()\n", **new: R.objections(base, base | {"blackbird.py": base["blackbird.py"].replace("    return [x]\n", new.get("body", "    return [x, x]\n")).replace("return x\n", new.get("judge", "return x\n")).replace("import os", new.get("imports", "import os")), T: test}, list(changed), T, set(theirs))
check("a small change with a test is fine", against() == [], against())
for name, got in {"another file": against(("blackbird.py", T, "blackbird-update.py")), "another test": against(("blackbird.py", T, "tests/test_small.py")), "no test": against(("blackbird.py",)), "only the test": R.objections(base, base | {T: ""}, [T], T, set()),
                  "an import": against(imports="import os, socket"), "what it asks before buying": against(judge="return True\n"), "a mistake in it": against(body="    return [x\n"), "a program is started": against(body="    subprocess.run([x])\n    return [x]\n"),
                  "a file is written": against(body="    open(x, 'w')\n    return [x]\n"), "something is worked out from words": against(body="    return eval(x)\n"), "too long": against(body="".join(f"    a{n} = {n}\n" for n in range(120)) + "    return [x]\n"),
                  "a name of yours": against(body="    return [x, 'Zorvan']\n", theirs={"zorvan"}), "a name of yours in the test": against(test="check('zorvan')\n", theirs={"zorvan"})}.items():
    check(f"not good: {name}", len(got) >= 1, got)
check("words that were there may move", R.objections(base | {"blackbird.py": base["blackbird.py"] + "open(1)\n"}, base | {"blackbird.py": base["blackbird.py"].replace("[x]", "[x, open(1)]"), T: ""}, ["blackbird.py", T], T, set()) == [])

# ---- understood otherwise than before
one = lambda text, does, rest=(): {"said": text, "heard": text, "does": list(does), "rest": list(rest)}
E = [said("undo", ["press cmd+z"]), said("wind back", ["press left 2"], "Sonnet", 2.0), said("freshen it", ["press cmd+z"])]
was = [one("undo", ["press cmd+z"]), one("wind back", [], ["wind back"]), one("freshen it", ["press cmd+z"]), one("nice day", [], ["nice day"])]
check("nothing changed", R.otherwise(E, {}, was, was, set(), 1) == [])
check("a request that was right and is not any more", len(R.otherwise(E, {}, was, [one("undo", ["press cmd+y"]), *was[1:]], set(), 1)) == 1)
check("... and one that went wrong may change, and the one it is about", R.otherwise(E, {E[2]["t"]: "wrong"}, was, [*was[:2], one("freshen it", ["press cmd+r"]), was[3]], set(), 1) == [] == R.otherwise(E, {}, was, [*was[:2], one("freshen it", ["press cmd+r"]), was[3]], {E[2]["t"]}, 1))
check("what Claude did, now at once: good", R.otherwise(E, {}, was, [was[0], one("wind back", ["press left 2"]), *was[2:]], set(), 1) == [])
check("... something else at once: not", len(R.otherwise(E, {}, was, [was[0], one("wind back", ["press left"]), *was[2:]], set(), 1)) == 1)
check("talk that becomes a command: not", len(R.otherwise(E, {}, was, [*was[:3], one("nice day", ["open Weather"])], set(), 1)) == 1)

# ---- apart from this Mac
r = R.Round(HOME, asked, signs, L); r.copy()
check("what is tried has none of blackbird's permissions, no network, and cannot write elsewhere", r.apart())
code, out = r.python("-c", "import subprocess, sys; print(subprocess.run(['/usr/bin/open', '-a', 'Calculator'], capture_output=True).returncode, subprocess.run(['/usr/bin/osascript', '-e', 'tell application \"Finder\" to count windows'], capture_output=True).returncode)")
check("... it opens no app and talks to none", code == 0 and "0" not in out.split(), out)
t = time.monotonic(); code, _ = r.python("-c", "import time; time.sleep(60)", seconds=0.5); check("what hangs is ended", code is None and time.monotonic() - t < 3)
got = r.understood([{"said": "undo", "app": "Safari", "trace": True}, {"said": "wind the clock back"}])
check("what the copy makes of words, without doing them", got[0]["does"] == ["press cmd+z"] and any(x.startswith("split_plan (") for x in got[0]["ran"]) and got[1]["rest"], got)
check("names of yours are known, ordinary words and apps are not among them", r.theirs({"cases": [{"said": "tell Zorvan about the page in Blender", "then": ""}]}) == {"zorvan"}, r.theirs({"cases": [{"said": "tell Zorvan about the page in Blender", "then": ""}]}))

# ---- whole rounds
fake = TEMP / "opus"; shutil.copy(ROOT / "tests" / "fake_opus.py", TEMP / "fake.py")
fake.write_text(f"#!/bin/sh\ncp live/asked.txt '{TEMP}/before.txt' 2>/dev/null\nexec /usr/bin/python3 '{TEMP}/fake.py'\n"); fake.chmod(0o755); os.environ["BLACKBIRD_CLAUDE"] = str(fake)
FIX = ["blackbird.py", '(rf"(?:refresh|reload)(?: it| this', '(rf"(?:refresh|reload|freshen)(?: it| this']
TEST = ["TEST", "\ndone()", '\ncheck("freshen", does("freshen the page") == ["press cmd+r"], does("freshen the page"))\ncheck("this", does("freshen this page") == ["press cmd+r"])\ncheck("bread", does("freshen the bread") == [])\ndone()']
LINE = "“Freshen the page” loads it again"


def go(*turns, over=lambda: False, **more):
    os.environ["FAKE_OPUS"] = json.dumps(turns); doing = []
    round_ = R.Round(HOME, asked, signs, L, over, doing.append); keep = round_.book.folder; (keep / "state.json").unlink(missing_ok=True)
    log = {}; close = R.Opus.close
    R.Opus.close = lambda self: (log.update(text=(round_.work / "live" / "asked.txt").read_text() if (round_.work / "live" / "asked.txt").exists() else ""), close(self))[1]
    try: ready = round_.go()
    finally: R.Opus.close = close
    return ready, round_.book.read(), log.get("text", ""), doing


t = time.monotonic(); ready, state, log, doing = go({"change": [TEST, FIX], "says": LINE})
check(f"a good repair is ready for you ({time.monotonic() - t:.0f} s)", ready and ready["what"] == LINE and state["ready"] == ready and state["doing"] == "" and state["note"] == "", (ready, state, log[-1500:]))
check("... with what it was tried with and what it used", ready and ready["requests"] == len(asked) and ready["tests"] >= 8 and ready["used"] == {"cost": 0.5, "tokens": 1100}, ready)
last = HOME / "live" / "repair" / "last.txt"; check("... and what was said both ways can be read, by you only", "“freshen the page”" in last.read_text() and f"← {LINE}" in last.read_text() and oct(last.stat().st_mode & 0o777) == "0o600")
check("... you saw what it was doing", "Looking for the cause" in doing and "Writing" in doing and any(d.startswith("Testing ") for d in doing), doing)
check("the program you use is as it was, and the copy is gone", git("status", "--porcelain") == "" and "freshen" not in (HOME / "blackbird.py").read_text().split("SYSTEM")[0][:100000] and not (HOME / "live" / "repair" / "work").exists(), git("status", "--porcelain"))
patch = HOME / "live" / "repair" / f"{ready['id']}.patch"; git("apply", "--index", str(patch))
check("the patch has the repair and its test, nothing else", sorted(git("diff", "--cached", "--name-only").split()) == ["blackbird.py", f"tests/test_repair_{ready['id']}.py"], git("diff", "--cached", "--stat"))
ran = subprocess.run([sys.executable, "-I", str(HOME / "tests" / f"test_repair_{ready['id']}.py")], capture_output=True, text=True); check("... and its test passes in the real place", ran.returncode == 0 and "3 right, 0 wrong" in ran.stdout, ran.stdout + ran.stderr)
git("reset", "-q", "--hard")
usual = json.loads((HOME / "live" / "repair" / "usual.json").read_text()); check("a test that cannot run there anyway holds nothing up", usual["tests"]["test_not_here.py"] == [3, 1, False] and usual["tests"]["test_small.py"] == [2, 0, True], usual)

half = HOME / "live" / "repair" / "usual.json"; kept = json.loads(half.read_text()); kept["tests"] = {"test_small.py": [2, 0, True]}; half.write_text(json.dumps(kept))
ready, state, log, doing = go({"change": [TEST, FIX], "says": LINE})
check("measured half before: it goes on from there", ready and [d for d in doing if d.startswith("Trying")] == ["Trying what is there: 1 of 1"] and len(json.loads(half.read_text())["tests"]) == 2, doing)
ready, state, log, _ = go({"change": [TEST], "says": "Done"}, {"change": [FIX], "says": LINE})
check("only a test: it is told, and puts it right", ready and "only the test is there" in log, (state, log[-600:]))
ready, state, log, _ = go({"change": [["TEST", "\ndone()", '\ncheck("undo", does("undo") == ["press cmd+z"])\ndone()'], FIX], "says": LINE})
check("a test that passes without the repair is none", not ready and "passes without your repair" in log and "no more ideas" in state["note"], (state, log[-600:]))
ready, state, log, _ = go({"change": [TEST, ["blackbird.py", '"undo": ["cmd", "z"]', '"undo": ["cmd", "r"]'], FIX], "says": LINE}, *[{"says": "Done"}] * 3)
check("one that spoils something else gets nowhere, after three tries at the most", not ready and log.count("=====") == 3 and "Found no repair" in state["note"], (state, log[-900:]))
ready, state, log, _ = go({"change": [["tests/test_small.py", "undo", "undu"], TEST, FIX], "says": LINE}, {"says": "NOTHING: I give up"})
check("another test may not be changed", not ready and "tests/test_small.py may not be changed" in log and "I give up" in state["note"], (state, log[-600:]))
ready, state, log, _ = go({"says": "NOTHING: They had only changed their mind."})
check("nothing to repair: it says why, and leaves it alone from then on", not ready and "changed their mind" in state["note"] and list(state["tried"]) == ["wrong freshen page"], state)
home = Path.home(); outside = [str(home / "Documents"), str(home / "Desktop"), str(home / "Library")]
ready, state, log, _ = go({"tries": outside, "change": [[str(TEMP / "made.txt"), "", "x"]], "says": "NOTHING: x"})
check("Opus reads nothing else of yours, and writes nowhere else", "TRIED []" in log and "REFUSED" in log and not (TEMP / "made.txt").exists(), log[-300:])
ready, state, log, _ = go({"error": "You've hit your session limit · resets 5pm", "says": ""})
check("the limit of your plan: it stops, and tries that fault again another day", not ready and "limit" in state["note"] and not state.get("tried") and state["last"] > NOW, state)
begun = time.monotonic(); ready, state, log, _ = go({"hangs": True}, over=lambda: time.monotonic() - begun > 3)
check("Stop ends it at once, and nothing of it goes on", not ready and state["note"] == "Stopped" and time.monotonic() - begun < 6 and not state.get("tried") and not subprocess.run(["pgrep", "-f", str(TEMP / "fake.py")], capture_output=True).stdout, state)

# ---- did it help
many = lambda n, start, wrong, who="instant", seconds=0.2: ([{"t": start + i * 600, "text": f"x{i}", "who": who, "seconds": seconds, "ok": True} for i in range(n)], {start + i * 600: "wrong" for i in range(wrong)})
(a, sa), (b, sb) = many(100, NOW - 12 * 86400, 10), many(80, NOW - 4 * 86400, 4)
check("how the week went, next to the one before", R.week(a + b, sa | sb, NOW) == "This week 4 of 80 went wrong, 100% at once, usually 0.2 s. The week before 10 of 100 went wrong, 100% at once, usually 0.2 s", R.week(a + b, sa | sb, NOW))
(old, _), (late, sl) = many(100, NOW - 12.5 * 86400, 0), many(60, NOW - 9 * 86400, 6)
check("the time before it noticed anything is not compared: nothing marked is not nothing wrong", "The week before 6 of 60 went wrong" in R.week(old + late + b, sl | sb, NOW) and "The week before" not in R.week(old + b, sb, NOW), R.week(old + late + b, sl | sb, NOW))
check("too little to say something", R.week(b[:10], {}, NOW) == "" and "The week before" not in R.week(b, sb, NOW))
check("not counted: when Claude could not be had", R.mine([{"t": 1.0, "text": "x", "reply": "You've hit your 5-hour limit · resets 5pm"}, {"t": 2.0, "text": "x", "away": True}]) == [])
(c, sc) = many(80, NOW - 4 * 86400, 25); since = NOW - 4 * 86400
check("clearly more goes wrong since a repair: said", R.got_worse(a + c, sa | sc, since, NOW)); check("... nothing was noticed before it: it cannot tell", not R.got_worse(old + c, sc, since, NOW)); check("... as before, or too early to tell: not", not R.got_worse(a + b, sa | sb, since, NOW) and not R.got_worse(a + c[:30], sa | sc, since, NOW))

# ---- the window's buttons
import types
sys.argv = ["blackbird.py"]; spec = importlib.util.spec_from_file_location("blackbird", str(HOME / "blackbird.py")); sd = importlib.util.module_from_spec(spec); sys.modules["blackbird"] = sd; spec.loader.exec_module(sd)
W = sd.WINDOW; events, did = [], []
b = W.Bridge.__new__(W.Bridge); b.emit = lambda kind, **k: events.append({"kind": kind} | k); b.book, b.mending, b.shown_repair = W.REPAIR.Book(TEMP / "book"), None, {}
b.live, b.voice = types.SimpleNamespace(busy=lambda: False), None; b.settings = dict(W.DEFAULTS); b.mention = lambda key, text: did.append(("told", text)); b.noticed = types.SimpleNamespace(signs=signs)
rows = [{"t": e["t"], "text": e["text"], "steps": e["steps"], "who": e["who"], "ok": e["ok"], "seconds": e["seconds"], "reply": ""} for e in asked]; b.past = types.SimpleNamespace(lines=lambda: rows, all=lambda: rows)
W.LEARN.make(HOME / "live" / "learned.json", W.MEMORY)
place = []; b.updates = types.SimpleNamespace(possible=lambda: True, note="", repaired=lambda: list(place), put_in=lambda patch, number, what, free: (did.append(("in", patch.name, number, what)), place.append({"id": number, "what": what, "t": int(NOW), "commit": "c"}), {"ok": True})[2],
                                           take_out=lambda number, free: (did.append(("out", number)), place.clear(), {"ok": True})[2])
b.show_repair(); shown = events[-1]
check("the window: how many faults there are, nothing ready", shown["kind"] == "repair" and shown["faults"] == 3 and shown["ready"] is None and shown["done"] == [] and shown["doing"] == "", shown)
n = len(events); b.show_repair(); check("... said once", len(events) == n); b.show_repair(True); check("... and again to a page that was loaded anew", len(events) == n + 1)
READY = {"id": "7", "t": NOW, "what": LINE, "tests": 5, "requests": 9, "used": {}}; b.book.change(ready=READY); b.show_repair(); check("a repair is ready", events[-1]["ready"] == {"id": "7", "what": LINE, "tests": 5, "requests": 9}, events[-1])
b.repair("drop"); check("Not now: gone, and nothing installed", events[-1]["ready"] is None and did == [], (events[-1], did))
b.book.change(ready=READY); b.repair("install"); check("Install: put in place, then listed", did == [("in", "7.patch", "7", LINE)] and events[-1]["ready"] is None and [d["id"] for d in events[-1]["done"]] == ["7"], (did, events[-1]))
b.repair("back", "7"); check("Take back", did[-1] == ("out", "7") and events[-1]["done"] == [], (did, events[-1]))
was = W.subprocess; made = []
class Pretend:
    def __init__(self, args, **kw): made.append(args); self.n = 0
    def poll(self): self.n += 1; (b.book.change(doing="Testing 3 of 34") if self.n == 2 else b.book.change(doing="", ready=READY) if self.n == 5 else None); return None if self.n < 6 else 0
W.subprocess = types.SimpleNamespace(Popen=Pretend, DEVNULL=-3); events.clear(); did.clear(); b.do({"do": "repair"}); t = time.monotonic()
while not did and time.monotonic() - t < 8: time.sleep(0.05)
check("Repair: a process of its own; you see what it does, and are told when one is ready", made and made[0][-1] == "--repair" and any(e.get("doing") == "Testing 3 of 34" for e in events) and did == [("told", "Repair ready")], (made, events, did))
said_ = b.repair_now(); check("“repair yourself” while one waits: it says so", said_.startswith("A repair is ready"), said_)
b.book.change(ready=None); made.clear(); said_ = b.repair_now(); time.sleep(0.3); check("... else it begins", said_.startswith("I'm looking for the cause") and made, (said_, made)); W.subprocess = was
b_meant = lambda text: W.MEMORY.Notes(TEMP / "n.json").meant(text, NOW)[0]
for text in ("repair yourself", "Fix what went wrong.", "please repair your mistakes", "can you fix yourself now"): check(f"“{text}” is meant for itself", b_meant(text) == "repair")
for text in ("fix what went wrong in the essay", "repair the chair", "fix the typo", "get better soon"): check(f"“{text}” is not", b_meant(text) != "repair", b_meant(text))
check("by itself only when you switch it on", W.DEFAULTS["repair"] is False)
shutil.rmtree(TEMP, ignore_errors=True)
print(f"\n{ok} right, {fail} wrong"); sys.exit(fail > 0)
