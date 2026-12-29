"""Offline tests: a plan is done while Claude is still writing it (Plan, Along, Haiku.along), and nothing is done twice.
The Mac below act is made up; the socket between the two blackbirds is a real one."""
import importlib.util, json, random, sys, tempfile, threading, time
from pathlib import Path
from types import SimpleNamespace as NS

sys.argv = ["blackbird.py"]
spec = importlib.util.spec_from_file_location("blackbird", str(Path(__file__).resolve().parent.parent / "blackbird.py"))
sd = importlib.util.module_from_spec(spec); sys.modules["blackbird"] = sd; spec.loader.exec_module(sd)
good = bad = 0


def check(name, ok, detail=""):
    global good, bad
    good, bad = good + bool(ok), bad + (not ok)
    print(("  ✓ " if ok else "  ✗ ") + name + ("" if ok else f"   {str(detail)[:500]}"))


tmp = Path(tempfile.mkdtemp(prefix="al", dir="/tmp"))
sd.LIVE_DIR, sd.LOOK_FILE, sd.STOP_FILE, sd.HOLD_FILE = tmp, tmp / "look.json", tmp / "stop", tmp / "hold"
did: list[tuple[float, str]] = []
window = NS(pid=7, app="Notes", title="Notes", id=1, box=(0, 0, 900, 700))
sd.D = NS(target=lambda: window, last_look={}, last_look_t=0.0, last_look_pid=0, last_input_t=0.0, snapshot=lambda **k: NS(elements=[], note=""), focus_target=lambda: None)
class Mac:
    def __getattr__(self, name): return lambda *a, **k: name == "in_a_field" or None
sd.MAC = Mac()
sd.before_input = lambda step: None
sd.clear_spot = lambda spot: None
sd.front_text = lambda: "Notes"
sd.look_text = lambda *a: "#1 button \"One\""
sd.news = lambda **k: ""
sd.settle_browser = lambda **k: None
sd._type_over_number = lambda *a: None
sd._offered = lambda *a: []
sd._standing = lambda: []


def find_spot(words, changed=False):
    if "gone" in words: raise LookupError(f"could not find {words!r} on screen")
    return sd.Spot(10, 10, words, "button", (0, 0, 20, 20))
def judge(step, spot):
    if spot is not None and spot.name == "Send": raise sd.NeedsOK("this sends it")
waits = []
def run_step(step, run, more, spot=None):
    did.append((time.monotonic(), spot.name if spot else step.label))
    if step.opens_app: waits.append(more() if callable(more) else more)
    if "slowly" in step.label: time.sleep(0.15)
sd.find_spot, sd.judge, sd.run_step = find_spot, judge, run_step
names = lambda: [name for _, name in did]
desk = threading.Lock()
def locked(plan):
    with desk: return sd.act(plan)
server = sd.Along(tmp / "along.sock", locked)
h = sd.Haiku(); h.proc = NS(along=tmp / "along.sock", line=None)
number = [0]


def raw(steps, **rest): return json.dumps({"steps": steps, **rest})
def fresh():
    did.clear(); waits.clear(); number[0] += 1; sd.PRESSED["name"] = ""; sd.BEGUN["steps"] = []; sd.STOP_FILE.unlink(missing_ok=True)
    return f"toolu_{number[0]}"
def call(tool, steps, confirmed=False, look=False, last=False):
    """What act_tool does with the finished call."""
    plan = server.taken_up(tool)
    if plan is None:
        with desk: return sd.act(steps, confirmed, look, last)
    plan.finish(steps, confirmed, look, last); assert plan.over.wait(5), "it hangs"
    return plan.result
def write(tool, text, pieces=6, gap=0.02, since=None):
    """Claude writes: told as Haiku._turn tells it."""
    told, cuts = ([], False, False), sorted(random.sample(range(1, len(text)), min(pieces, len(text) - 1))) + [len(text)]
    for cut in cuts:
        now = sd.steps_written(text[:cut])
        if now[0] and now != told:
            h.along(tool, steps=now[0], more=now[1], closed=now[2], since=since or time.time() - 0.5); told = now
        time.sleep(gap)
def until(what, seconds=1.0):
    end = time.monotonic() + seconds
    while not what() and time.monotonic() < end: time.sleep(0.003)
    return what()


# ---- what is written so far
whole = raw(["click #1", "type say \"hi\"\nand é", "press enter"], last=True)
seen = [sd.steps_written(whole[:n]) for n in range(len(whole) + 1)]
check("steps are told only when they are whole", all(s == ["click #1", "type say \"hi\"\nand é", "press enter"][:len(s)] for s, _, _ in seen), seen)
check("... each as soon as its quote is closed", seen[whole.index('"click #1"') + len('"click #1"')][0] == ["click #1"])
check("... that another one follows is known when it is begun", seen[whole.index('"type') + 1] == (["click #1"], True, False), seen[whole.index('"type') + 1])
check("... and that there is none when the list is closed", seen[whole.index("]") + 1][2] and not seen[whole.index("]")][2])
check("what stands before the steps does not matter", sd.steps_written('{"confirmed": true, "steps": ["a"]')[0] == ["a"])
for odd in ('{"steps": "[\\"a\\"]"}', '{"steps": [1, 2]}', "", "{", '{"last": true}'): check(f"{odd!r}: nothing is told", sd.steps_written(odd)[0] == [])

# ---- done while it is written
tool = fresh(); h.along(tool, steps=["click One"], more=False, closed=False, since=time.time())
check("whether anything follows is waited for", not until(lambda: did, 0.12), names())
h.along(tool, steps=["click One"], more=True, closed=False, since=time.time())
check("the first step is done while the second is written", until(lambda: names() == ["One"]), names())
h.along(tool, steps=["click One", "click Two"], more=False, closed=True, since=time.time())
check("the last one before the call itself is there", until(lambda: names() == ["One", "Two"]), names())
r = call(tool, ["click One", "click Two"], last=True)
check("the call only fetches how it went", r["ok"] and r["done"] == 2 and r.get("turn_over") == sd.TURN_OVER and names() == ["One", "Two"], (r, names()))
tool = fresh(); r = call(tool, ["click One"], last=True); h.along(tool, steps=["click One"], more=False, closed=True, since=time.time()); time.sleep(0.1)
check("a call that is here first is done as ever, and once", names() == ["One"] and r["ok"], names())
tool = fresh(); write(tool, raw(["click One", "click Two", "click Three"])); r = call(tool, ["click One", "click Two", "click Three"], look=True)
check("look is known only at the end, and heeded", r["ok"] and "One" in r.get("controls", "") and "turn_over" not in r, r)
tool = fresh(); write(tool, raw(["open Notes"])); until(lambda: did); call(tool, ["open Notes"], look=True)
check("an app that was opened: it is waited for when the screen is to be read", waits == [True], waits)
tool = fresh(); write(tool, raw(["open Notes"])); until(lambda: did); call(tool, ["open Notes"], last=True)
check("... and not when that was all", waits == [False], waits)

# ---- what needs a yes
tool = fresh(); write(tool, raw(["click One", "click Send"])); time.sleep(0.05)
check("what sends waits until it is known whether it may", names() == ["One"], names())
r = call(tool, ["click One", "click Send"], confirmed=True); check("... and goes with the yes", names() == ["One", "Send"] and r["ok"], (names(), r))
tool = fresh(); write(tool, raw(["click One", "click Send"])); r = call(tool, ["click One", "click Send"])
check("... and not without", names() == ["One"] and r["needs_ok"] == "click Send" and r["remaining"] == ["click Send"], (names(), r))

# ---- what goes wrong
tool = fresh(); write(tool, raw(["click One", "click gone", "click Three"])); r = call(tool, ["click One", "click gone", "click Three"])
check("a step that fails ends it, and what is left is told", names() == ["One"] and not r["ok"] and r["remaining"] == ["click gone", "click Three"], (names(), r))
began = time.time(); tool = fresh(); h.along(tool, steps=["click One"], more=True, closed=False, since=began); until(lambda: did)
sd.request_stop(); t0 = time.monotonic(); until(lambda: not desk.locked())
check("\"stop\" while it is written: nothing more, and the hands are free at once", time.monotonic() - t0 < 0.3 and not desk.locked(), time.monotonic() - t0)
h.along(tool, steps=["click One", "click Two"], more=False, closed=True, since=began); time.sleep(0.1); check("... whatever still comes of it", names() == ["One"], names())
tool, began = fresh(), time.time() - 0.2; sd.request_stop(); h.along(tool, steps=["click One"], more=False, closed=True, since=began); time.sleep(0.1)
check("a stop said just before the first step counts, too", names() == [], names())
tool = fresh(); h.along(tool, steps=["click One"], more=True, closed=False, since=time.time()); until(lambda: did); h.along(tool, drop="over"); until(lambda: not desk.locked())
check("an answer that ends in the middle does not keep the hands", not desk.locked()); r = call(fresh(), ["click One"]); check("... and the next request is done in full", names() == ["One"], names())
tool = fresh(); h.along(tool, steps=["click One", "type hello"], more=True, closed=False, since=time.time()); until(lambda: len(did) == 2); h.along(tool, drop="again"); until(lambda: not desk.locked())
number[0] += 1; again = f"toolu_{number[0]}"; write(again, raw(["click One", "type hello", "press enter"])); r = call(again, ["click One", "type hello", "press enter"], last=True)
check("an answer that broke off and is written anew: what was done is not done twice", names() == ["One", "type 'hello'", names()[-1]] and len(did) == 3 and r["ok"] and r["done"] == 3, (names(), r))
tool = fresh(); write(tool, raw(["click One"])); until(lambda: did); r = call(tool, ["click Two"])
check("a call that says something else than was read: it is told what was done", names() == ["One"] and not r["ok"] and "One" in r["error"], (names(), r))
sound, sd.act = sd.act, lambda plan: did.append((0, "One")) or 1 / 0
tool = fresh(); h.along(tool, steps=["click One"], more=False, closed=True, since=time.time()); until(lambda: did); sd.act = sound; r = call(tool, ["click One"])
check("it breaks before the call is there: the call says so, and does not begin anew", names() == ["One"] and not r["ok"], (names(), r))
tool = fresh(); sd.Plan.WAIT = 0.3; h.along(tool, steps=["click One"], more=True, closed=False, since=time.time()); time.sleep(0.5); sd.Plan.WAIT = 15.0
check("nothing comes any more: it gives up by itself", not desk.locked() and names() == ["One"], names())
h.proc = NS(along=tmp / "nobody.sock", line=None)
check("nobody there to take it: no harm, it is done when it is whole", h.along("x", steps=["click One"], more=True, closed=False, since=0) is False and h.proc.along is None)
h.proc = NS(along=tmp / "along.sock", line=None); check("the socket is for this user alone", (tmp / "along.sock").stat().st_mode & 0o077 == 0)

# ---- the blackbird that reads along: Claude Code's events, as they come
import queue
def turn(*events):
    """One turn of the real reader; events: what comes, or seconds to wait."""
    h.events, h.fresh, h._settle, h._send, h._no_spare = queue.Queue(), False, lambda: None, lambda text: None, lambda: None
    def come():
        for e in events:
            if isinstance(e, float): time.sleep(e)
            elif callable(e): e()
            else: h.events.put((time.monotonic(), e))
    threading.Thread(target=come, daemon=True).start(); h.interrupted = h.warming = False
    return h._turn("do it", lambda line: None, None)
stream = lambda **e: {"type": "stream_event", "event": e}
begin = lambda tool: (stream(type="message_start"), stream(type="content_block_start", content_block={"type": "tool_use", "id": tool, "name": "mcp__blackbird__act"}))
piece = lambda text: stream(type="content_block_delta", delta={"type": "input_json_delta", "partial_json": text})
def ends(tool, steps, seen_at=None):
    result = {}
    return ({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": tool, "name": "mcp__blackbird__act", "input": {"steps": steps, "last": True}}]}},
            lambda: (seen_at is not None and seen_at.append(names()), result.update(call(tool, steps, last=True))),
            lambda: h.events.put((time.monotonic(), {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": tool, "content": [{"type": "text", "text": json.dumps(result)}]}]}})),
            {"type": "result", "subtype": "success", "result": ""})
tool, before = fresh(), []; trace = turn(*begin(tool), piece('{"steps": ["click O'), piece('ne", "cl'), 0.1, piece('ick Two"]'), 0.1, piece(', "last": true}'), *ends(tool, ["click One", "click Two"], before))
check("from Claude's events: both steps are done before the call is there", before == [["One", "Two"]] and names() == ["One", "Two"], (before, names()))
check("... and count as one act", trace["tools"] == 1 and trace["ok"] and trace["over"] and trace["steps"] == ["act click One → click Two"] and trace["first_action"] < 0.1, trace)
tool = fresh(); number[0] += 1; again = f"toolu_{number[0]}"
trace = turn(*begin(tool), piece('{"steps": ["click One", "ty'), 0.1, *begin(again), piece('{"steps": ["click One", "type hello"], "last": true}'), 0.1, *ends(again, ["click One", "type hello"]))
check("the connection breaks in the middle and Claude Code asks anew: nothing twice", names() == ["One", "type 'hello'"] and trace["ok"], (names(), trace))
tool = fresh(); trace = turn(*begin(tool), piece('{"steps": ["click One", "cl'), 0.1, lambda: (setattr(h, "interrupted", True), setattr(h, "stopped_at", time.monotonic())), piece('ick Two"]}'), {"type": "result", "subtype": "error_during_execution", "is_error": True})
until(lambda: not desk.locked(), 0.1); check("interrupted: what comes after it is not done, and what was done is known", names() == ["One"] and trace.get("stopped") and trace["steps"] == ["act click One"] and not desk.locked(), (names(), trace))

import os, subprocess
gone = subprocess.Popen(["true"]); gone.wait(); (tmp / f"along-{gone.pid}-1.sock").touch(); (tmp / f"along-{os.getpid()}-9.sock").touch(); (tmp / "along-x-1.sock").touch(); sd.Haiku.opened = 0
config, path = h._with_along(); left = sorted(p.name for p in tmp.glob("along-*"))
check("what a blackbird that broke off left behind is cleared away, and nothing else", left == sorted([f"along-{os.getpid()}-9.sock", "along-x-1.sock"]), left)
check("the tools are told the place, and a path a socket can have", json.loads(config)["mcpServers"]["blackbird"]["env"]["BLACKBIRD_ALONG"] == str(path) and len(str(Path.home() / ".local/share/blackbird/live" / path.name)) < 104)

# ---- the same either way, wherever the pieces are cut
random.seed(5); words = ["click One", "click Two", "type hello", "press enter", "click gone", "click Send", "open Notes", "slowly", "scroll down", "look"]
keep, differ = ("ok", "done", "remaining", "needs_ok", "error", "turn_over", "controls"), []
for n in range(60):
    steps, flags = [random.choice(words) for _ in range(random.randint(1, 5))], dict(confirmed=random.random() < 0.5, look=random.random() < 0.3, last=random.random() < 0.5)
    fresh(); plain, order = sd.act(list(steps), **flags), names()
    tool = fresh(); write(tool, raw(steps, **{k: v for k, v in flags.items() if v}), pieces=random.randint(1, 8), gap=0.002); got = call(tool, steps, **flags)
    if names() != order or any(plain.get(k) != got.get(k) for k in keep): differ.append((steps, flags, order, names(), {k: (plain.get(k), got.get(k)) for k in keep if plain.get(k) != got.get(k)}))
check("60 plans, cut anywhere: the same is done, in the same order, with the same answer", not differ, differ[:2])

print(f"{good} right, {bad} wrong"); import shutil; shutil.rmtree(tmp, ignore_errors=True); sys.stdout.flush()
import os; os._exit(bad > 0)
