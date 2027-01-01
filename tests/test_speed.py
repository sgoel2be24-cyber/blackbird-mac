"""Stalls, head starts, early endings, dictation and half-finished commands (2026-12-22). Nothing here
touches the screen, the microphone or Claude."""
import importlib.util, os, sys, tempfile, threading, time, types
from pathlib import Path
here = Path(__file__).resolve().parent
tmp = Path(tempfile.mkdtemp())
os.environ.update(BLACKBIRD_CLAUDE=str(here / "fake_claude.py"), FAKE_LOG=str(tmp / "log"), FAKE_HOLD=str(tmp / "hold"))
os.chmod(here / "fake_claude.py", 0o755)
sys.argv = ["blackbird.py", "--voice"]
spec = importlib.util.spec_from_file_location("blackbird", str(here.parent / "blackbird.py"))
sd = importlib.util.module_from_spec(spec); spec.loader.exec_module(sd)
sd.may_control = lambda: True  # (whoever runs this may have no Accessibility permission)
sd.HOLD_FILE, sd.STOP_FILE = tmp / "hold", tmp / "stop"
log = tmp / "log"

ok = fail = 0
def check(name, cond, more=""):
    global ok, fail
    ok += bool(cond); fail += (not cond)
    print(("✓ " if cond else "✗ ") + name + ("" if cond else f"   {more}"), flush=True)
def lines(): return log.read_text().splitlines() if log.exists() else []

# ---------------------------------------------------------------- Haiku: stalls
real, names = sd.socket.create_connection, sd.socket.getaddrinfo  # (no test depends on the internet)
v6, v4 = ("2001:db8::1", 443), ("192.0.2.1", 443)
sd.socket.getaddrinfo = lambda *a, **k: [(30, 1, 6, "", v6 + (0, 0)), (2, 1, 6, "", v4)]
sd.socket.create_connection = lambda *a, **k: types.SimpleNamespace(close=lambda: None)
H = sd.Haiku
H.START, H.FIRST_START, H.SILENT, H.SPARE, H.RACE, H.FIRST_LATER, H.BOTH = 0.4, 0.8, 0.8, 0.1, 0.2, 0.2, 0.8
def haiku():
    log.write_text(""); (tmp / "hold").unlink(missing_ok=True)
    h = H(); h.warm(prime=True); return h
def ask(h, text):
    shown = []; t = time.monotonic(); trace = h.ask(text, shown.append)
    return trace, shown, time.monotonic() - t

h = haiku()
trace, shown, took = ask(h, "hello")
check("a plain request is answered", trace["reply"] == "Fine.", shown)
trace, shown, took = ask(h, "ONCE please")
check("a hung request goes to a second session as well, which answers", trace["reply"] == "Fine." and lines().count("start") == 2 and any("second session" in x for x in shown), (shown, lines()))
check("... within a second", took < 1.0, took)
check("... which is told what was done before", "hello" in [l for l in lines() if l.startswith("ask") and "ONCE" in l][-1], lines())
trace, shown, took = ask(h, "after that")
check("the session still answers after it", trace["reply"] == "Fine.", shown)
before = h.proc; trace, shown, took = ask(h, "SLOW ACT one"); time.sleep(.3)
check("a slow answer that comes first after all: this session goes on, the second one is closed and does nothing", trace["reply"] == "Clicked it." and h.proc is before and sum(l.startswith("act ") for l in lines()) == 1, (shown, lines()))
starts = lines().count("start"); trace, shown, took = ask(h, "a quick one"); check("... and a quick one needs no second", trace["reply"] == "Fine." and lines().count("start") == starts, lines())
for n in range(6): trace, shown, took = ask(h, f"ONCE ACT, number {n}")
check("six silences: the second session does it, once each", trace["reply"] == "Clicked it." and sum(l.startswith("act ") for l in lines()) == 7 and took < 0.8, (took, lines()))
was = h.proc; threading.Timer(0.3, h.interrupt).start(); trace, shown, took = ask(h, "HANG ACT"); time.sleep(.2)
check("stop while both are asked: nothing is done", trace.get("stopped") and took < 1 and sum(l.startswith("act ") for l in lines()) == 7, (took, shown, lines()))
trace, shown, took = ask(h, "hello there"); check("no second session is left open", h.spare is None and trace["reply"] == "Fine.", shown)
trace, shown, took = ask(h, "HANG now")
check("a request that hangs every time is given up", not trace["ok"] and any("not answering" in x for x in shown) and took < 4, (took, shown))
trace, shown, took = ask(h, "HANG once more")
check("... and the next one that hangs, sooner", trace.get("silent") and not trace["ok"] and not any("asking again" in x for x in shown) and took < 1.4, (took, shown))
trace, shown, took = ask(h, "hello again")
check("and the next request works, told what happened before", trace["reply"] == "Fine.", shown)
trace, shown, took = ask(h, "ONCE again please")
check("... and it answers again, so it is asked twice again", trace["reply"] == "Fine." and any("second session" in x for x in shown), shown)
def dead(*a, **k): raise OSError()
def half(address, limit): return (time.sleep(limit), dead()) if address == v6 else types.SimpleNamespace(close=lambda: None)
sd.socket.create_connection = half; t = time.monotonic()
check("IPv6 leads nowhere: that is not 'no internet', and costs no time", "not answering" in sd.why_silent() and time.monotonic() - t < .5, time.monotonic() - t)
sd.socket.create_connection = dead
check("no internet: it says so", "no internet" in sd.why_silent()); sd.socket.create_connection = lambda *a, **k: types.SimpleNamespace(close=lambda: None)
check("... Claude is busy: it says so", "busy" in sd.why_silent("529") and "busy" not in sd.why_silent()); 
sd.socket.getaddrinfo = dead; check("... the name cannot be looked up: no internet", "no internet" in sd.why_silent()); sd.socket.create_connection, sd.socket.getaddrinfo = real, names
# ---- something said to a request that goes on
import types as _t
def during(h, words, act):
    shown, got = [], {}
    t = threading.Thread(target=lambda: got.update(trace=h.ask(words, shown.append))); t.start()
    act(); t.join(6); return got.get("trace"), shown
h2 = haiku()
def told():
    end = time.monotonic() + 3
    while time.monotonic() < end and not any(l.startswith("act press left 1") for l in lines()): time.sleep(.01)
    got.append(h2.tell("(faster please)")); time.sleep(.4); got.append(h2.untold()); h2.interrupt()
got = []; check("nothing is told when nothing runs", h2.tell("x") is False and not sd.said_file(h2.hold).exists())
trace, shown = during(h2, "PLAYS a game", told)
check("“faster” reaches the request that goes on with its next act", got == [True, ""] and "told (faster please)" in lines(), (got, lines()))
check("... which is neither stopped nor asked again for it", lines().count("interrupt") == 1 and sum(l.startswith("ask") and "PLAYS" in l for l in lines()) == 1 and trace["tools"] >= 4, lines())
sd.said_file(h2.hold).write_text("old"); ask(h2, "hello"); check("what nobody picked up is not told to the next request", not sd.said_file(h2.hold).exists()); h2.stop()
h2 = haiku()
def told_once():
    end = time.monotonic() + 3
    while time.monotonic() < end and not any(l.startswith("act press left 1") for l in lines()): time.sleep(.01)
    h2.tell("(faster please)")
trace, shown = during(h2, "PLAYS and FADES", told_once); asked = [l for l in lines() if l.startswith("ask") and "FADES" in l]
check("Claude falls silent after “faster”: the new session is told it too", trace["reply"] == "Fine." and len(asked) == 2 and "faster" not in asked[0] and asked[1].endswith("(faster please)"), (asked, shown)); h2.stop()
trace, shown, took = ask(h, "DEAF one")
check("a session that ignores interrupts is replaced", lines().count("start") >= 4 and took < 6, (took, lines()))
trace, shown, took = ask(h, "still there")
check("and the next request works", trace["reply"] == "Fine.", shown)
h.stop()

h = haiku()
threading.Timer(0.15, h.interrupt).start()
trace, shown, took = ask(h, "HANG on")
check("stop works while Claude hangs", trace.get("stopped") and took < 1, (took, shown))
threading.Timer(0.15, h.interrupt).start()
trace, shown, took = ask(h, "DEAF on")
check("stop works even when Claude Code hangs", trace.get("stopped") and took < 2.5, (took, shown))
h.stop()

h = haiku()
w = threading.Thread(target=lambda: h.ask("HANG warm-up", lambda l: None, warmup=True)); w.start(); time.sleep(0.1)
trace, shown, took = ask(h, "you first")
check("your request does not wait for a hung warm-up", trace["reply"] == "Fine." and took < 0.35, (took, shown)); w.join()

# ---------------------------------------------------------------- the turn ends with the act
trace, shown, took = ask(h, "OVER now")
check("an act that finishes the request ends the turn", trace["over"] and trace["ok"] and not trace["reply"] and took < 0.7, (took, trace))
trace, shown, took = ask(h, "next one")
check("the next request starts cleanly", trace["reply"] == "Fine." and not trace["over"], shown)

ask(h, "OVER again"); trace, shown, took = ask(h, "SULK please")
check("'I've stopped' after an early finish is asked again", trace["reply"] == "Fine." and any("asking again" in x for x in shown), (shown, trace["reply"]))
trace, shown, took = ask(h, "SULK please")
check("... but only right after one", "stopped here" in trace["reply"], shown)
check("Haiku is told the turn finished, not stopped", sd.Haiku.FINISHED in sd.Haiku.END_TURN and "'" not in sd.Haiku.FINISHED)

# ---------------------------------------------------------------- a head start
log.write_text("")
check("a request can be sent ahead", h.prefetch("ACT on it", "(screen)\nACT on it"))
time.sleep(0.25)
check("its act waits until you have finished", not any(l.startswith("act") for l in lines()), lines())
trace, shown, took = ask(h, "act, on it")
check("your finished sentence takes it up, whatever its punctuation", lines().count("ask (screen) | ACT on it") == 1 and "act click #1" in lines() and trace["tools"] == 1, (lines(), shown))
check("and it is quicker for it", trace["first_action"] < 0.05 and trace["head_start"] > 0.2, trace)
log.write_text("")
h.prefetch("ACT on", "ACT on"); time.sleep(0.15); h.drop_prefetch(); time.sleep(0.1)
trace, shown, took = ask(h, "ACT on the second")
check("a sentence that went on: the first part never acts", lines().count("act click #1") == 1 and "act refused" in lines(), lines())
check("... and the whole sentence does", trace["steps"] == ["act click #1"] and trace["reply"] == "Clicked it.", trace)
log.write_text("")
h.prefetch("ACT on", "ACT on"); time.sleep(0.15); h.drop_prefetch(); sent = h.prefetch("ACT on the third", "ACT on the third"); time.sleep(0.25)
check("you paused and went on: the longer sentence gets a head start of its own", sent and h.early is not None and h.owed == 0, (sent, h.owed))
trace, shown, took = ask(h, "ACT on the third")
check("... which only does what the longer one says, and at once", lines().count("act click #1") == 1 and "act refused" in lines() and trace.get("head_start", 0) > 0.2 and trace["first_action"] < 0.05, (lines(), trace))
for part in ("ACT on", "ACT on the", "ACT on the fourth"): sent = h.prefetch(part, part); time.sleep(0.1); part.endswith("fourth") or h.drop_prefetch()
log.write_text(""); trace, shown, took = ask(h, "ACT on the fourth"); check("... also after several pauses", sent and lines().count("act click #1") == 1 and "head_start" in trace, (lines(), trace))
sd.HOLD_FILE.parent.mkdir(exist_ok=True); sd.HOLD_FILE.write_text("wait 1"); held = []; w = threading.Thread(target=lambda: held.append(sd.held_back())); w.start(); time.sleep(0.05); sd.HOLD_FILE.write_text("wait 2"); w.join(1)
check("an act of the shorter sentence is not let go by the longer one", held == [True], held); sd.HOLD_FILE.unlink(missing_ok=True)
h.prefetch("ACT alone", "ACT alone"); trace, shown, took = ask(h, "something else")
check("a different request drops the head start", trace["reply"] == "Fine." and trace["tools"] == 0, (trace, lines()))
h.prefetch("ACT never taken up", "ACT never taken up"); time.sleep(0.15)  # the microphone went off here
check("one that was never taken up is thrown away before the next, which still gets its own", h.prefetch("say one", "say one") is True and h.early["request"] == "say one" and h.owed == 0, (h.early, h.owed))
sent_at = h.early["t0"]; check("a breath, and the same words again: it stays the same one", h.prefetch("Say one.", "Say one.") and h.early["t0"] == sent_at)
trace, shown, took = ask(h, "say two"); check("... so the next answer belongs to its own request", trace["reply"] == "Fine." and trace["tools"] == 0 and h.owed == 0, trace)
h.START = h.FIRST_START = 3.0
w = threading.Thread(target=lambda: h.ask("SLOW wake up", out=lambda line: None, warmup=True)); w.start(); until = time.monotonic() + 2
while not h.warming and time.monotonic() < until: time.sleep(0.01)
time.sleep(0.5); log.write_text(""); t0 = time.monotonic(); sent = h.prefetch("ACT after a break", "ACT after a break"); took = time.monotonic() - t0; w.join(2)
check(f"while it is being woken a request waits for that, and has its head start ({took:.2f} s)", sent and 0.1 < took < 0.9, (sent, took)); del h.START, h.FIRST_START
trace, shown, took = ask(h, "ACT after a break"); check("... and is done", trace["steps"] == ["act click #1"] and "head_start" in trace and h.owed == 0, (trace, h.owed))
h.prefetch("ACT later", "ACT later"); h.early["t0"] -= 20; trace, shown, took = ask(h, "ACT later"); check("an old one is not taken up", "head_start" not in trace, trace.get("head_start"))
h.stop()

# ---------------------------------------------------------------- instant commands
def labels(text):
    got = sd.plan(text); return [x.label for x in got] if got else None
sd.D.target = lambda: Win
class Win: app = "Notes"; title = "x"; pid = 1; box = (0, 0, 900, 700); focused = True; own = launcher = False
for said, want in {
        "scroll down a little bit": ["scroll down 2"], "scroll down a little": ["scroll down 2"], "scroll up more": ["scroll up 8"],
        "can you scroll down": ["scroll down 5"], "Scroll to the top": ["press cmd+up"], "go to the bottom of the page": ["press cmd+down"],
        "scroll all the way down": ["press cmd+down"], "go back back": ["press cmd+["] * 2, "go to the third tab": ["tab 3 (cmd+3)"],
        "switch to tab 2": ["tab 2 (cmd+2)"], "open Terminal": ["back to the Terminal running blackbird"], "click on": None,
        "Can you type": None, "close": ["press cmd+w"], "open my desktop": None}.items():
    check(f"{said!r} → {want}", labels(said) == want, labels(said))
for said, want in {"send it": ["send it"], "send the message": ["send it"], "save it": ["press cmd+s"], "click on don't save": ["don't save"], "no don't save": ["don't save"],
                   "discard changes": ["don't save"], "save the file as report": None}.items():
    check(f"{said!r} → {want}", labels(said) == want, labels(said))
lines = [{"text": "Save changes before closing?", "x": .3, "y": .4, "w": .4, "h": .04}, {"text": "Don’t Save", "x": .3, "y": .5, "w": .1, "h": .04}, {"text": "Save", "x": .6, "y": .5, "w": .1, "h": .04}]
near = lambda got, x, y: got is not None and abs(got[0] - x) < .02 and abs(got[1] - y) < .02
check("words in a picture: a button before the same word in a sentence", near(sd.written_match("save", lines), .65, .52), sd.written_match("save", lines))
check("... don't save is not save", near(sd.written_match("don't save", lines), .35, .52), sd.written_match("don't save", lines))
check("... and what is not there is not found", sd.written_match("cancel", lines) is None)
for kind, data in (("press", "Send"), ("press", "Don't Save")):
    try: sd.judge(sd.Step("x", lambda: None, kind=kind, data=data), None); asked = False
    except sd.NeedsOK: asked = True
    check(f"Haiku itself needs your OK for {data!r}", asked)
if sd.find_app("claude"):
    check("'new Claude chat' is instant", labels("open a new Claude chat") == ["open Claude", "press cmd+n"], labels("open a new Claude chat"))
    check("'open Claude desktop' opens the app", labels("open Claude desktop") == ["open Claude"], labels("open Claude desktop"))
act = lambda t: [x.data for x in sd.act_steps(t)]
check("Haiku's text is typed as written", act("type . The things, and more. Then rest") == [(". The things, and more. Then rest", False)], act("type . The things, and more. Then rest"))
check("... leading space and enter too", act("type  in that box and press enter") == [(" in that box", True)], act("type  in that box and press enter"))

# ---------------------------------------------------------------- half-finished commands
def hear(*sentences, gap=0.02):
    sent, notes = [], []
    c = sd.Clauses(lambda clause, part_of, first: sent.append(clause), note=notes.append)
    c.HOLD, c.HOLD_CUT = 0.15, 0.15
    for x in sentences: c.begin(); c.partial(x); c.partial(x); c.final(x); time.sleep(gap)
    time.sleep(0.25); return sent, notes
for sentences, want in [(("click on", "Send"), ["click on Send"]), (("Can you type", "hello"), ["Can you type hello"]),
                        (("click on", "click on send button"), ["click on send button"]), (("click",  "the blue one"), ["click the blue one"]),
                        (("click on",), []), (("open YouTube",), ["open YouTube"]), (("open the", "settings"), ["open the settings"]),
                        (("scroll down",), ["scroll down"]), (("close",), ["close"])]:
    got, notes = hear(*sentences)
    check(f"{' … '.join(sentences)!r} → {want}", got == want, (got, notes))

# ---------------------------------------------------------------- the queue: dictation, follow-ups, hush, lanes
class P:
    def __init__(s): s.lines = []
    def line(s, t): s.lines.append(t)
class FakeHaiku:
    acted = stalled = False; early = None; trace = {}; lock = threading.Lock()
    def drop_prefetch(s): pass
handled, ran = [], []
gate = threading.Event(); gate.set()
def handle(text, out, note):
    if sd.plan(text): ran.append(text); [sd.typed(x.data[0]) for x in sd.plan(text) if x.kind == "type"]
    else: handled.append(text); gate.wait(2)
def run_fast(steps, out=print):
    for x in steps: ran.append(x.label)
real_run_fast, sd.run_fast = sd.run_fast, run_fast
fh, printer = FakeHaiku(), P()
live = sd.Live(handle, fh, printer)
def say(*texts):
    handled.clear(); ran.clear(); printer.lines.clear(); live.last_command = ("", 0.0)
    for t in texts:
        live.submit(t, heard=True, part_of=t); time.sleep(0.06)
    return handled[:], ran[:]
def fresh(): sd.TYPED["text"] = ""
got = say("type I want to make a new company", "in that I want to basically", "make an AI plus software related company")
check("dictation goes on without Haiku", got == ([], ["type I want to make a new company", "type ' in that I want to basically'", "type ' make an AI plus software related company'"]), got)
got = say("type hello there friend", "make it shorter")
check("... but 'make it shorter' is for Haiku", got[0] == ["make it shorter"], got)
got = say("type hello there friend", "that is wrong"); check("... and so is 'that is wrong'", got[0] == ["that is wrong"], got)
got = say("type hello there friend", "press enter"); check("... and a command is a command", got == ([], ["type hello there friend", "press enter"]), got)
got = say("type hello there friend", "can you fix the last word"); check("... and so is a request", len(got[0]) == 1, got)
sd.typed("hello there"); Win.app = "Safari"
got = say("the things that I have built"); check("not in another app", got[0] == ["the things that I have built"], got); Win.app = "Notes"
sd.typed("hello there"); sd.TYPED["at"] -= 30
got = say("the things that I have built"); check("not half a minute later", got[0] == ["the things that I have built"], got); fresh()
got = say("close", "the tab"); check("'close' … 'the tab' closes one tab", got == ([], ["close"]), got)
got = say("scroll down", "a little more", "again"); check("'scroll down' … 'a little more' … 'again'", got == ([], ["scroll down", "scroll down a little more", "scroll down"]), got)
got = say("open Google", "Chrome"); check("'open Google' … 'Chrome' still works", got[0] == [] and labels(got[1][-1]) == ["open Google Chrome"], got)
got = say("shut up"); check("'shut up' only hushes", got == ([], []) and any("quiet" in l for l in printer.lines), got)
got = say("it"); check("a lone 'it' is not a request", got == ([], []), got)
live.asked_at = time.monotonic(); got = say("that"); check("... unless Haiku asked something", got[0] == ["that"], got)
got = say("10"); check("'10' still is", got[0] == ["10"], got)
gate.clear(); live.submit("summarise this", heard=True); time.sleep(0.05); fh.stalled = True; ran.clear()
live.submit("scroll down", heard=True); time.sleep(0.1)
check("a known command runs while Claude hangs", ran == ["scroll down"], ran)
fh.stalled = False; ran.clear(); live.submit("scroll up", heard=True); time.sleep(0.1)
check("... but keeps its place while Haiku is about to act", ran == [], ran); gate.set(); time.sleep(0.1)
check("... and runs after it", ran == ["scroll up"], ran)

worth = lambda reply, req, steps=("act click",), good=True: sd.worth_saying(reply, req, {"steps": list(steps), "ok": good})
check("confirmations are not spoken", not worth("Opened a new tab.", "open a new tab please"))
check("questions, answers and problems are", worth("Which one?", "open it") and worth("It is 391.", "what is on screen") and worth("Hello.", "hi", ()) and worth("No such button.", "click x", good=False))

# ---------------------------------------------------------------- the recognizer's hint, and what follows from it
events = []
ears = sd.AppleEars(lambda k, v: events.append((k, v)), pause_for=lambda t: 0.9)
threading.Thread(target=ears._watch, daemon=True).start()
t = time.monotonic(); ears.result("volatile", {"text": "summarise this page", "start": 0.0, "end": 1.0})
while not any(k == "final" for k, _ in events) and time.monotonic() - t < 2: time.sleep(0.01)
check("a pause is announced once, before the sentence ends", [k for k, _ in events] == ["start", "partial", "pausing", "final"], events)
ears.closed = True
sent, dropped = [], []
fh.prefetch = lambda text, message, still: sent.append((text, message)) if still() else None
fh.drop_prefetch = lambda: dropped.append(1)
live.compose = lambda text: f"(screen) {text}"
def ahead(text): sent.clear(); live.think_ahead(text); time.sleep(0.08); return [x for x, _ in sent]
check("a request for Haiku gets a head start", ahead("Can you summarise this page.") == ["Can you summarise this page"], sent)
live.went_on("can you summarise this page"); check("the same words again keep it", not dropped)
live.went_on("can you summarise this page in French"); check("more words drop it", dropped == [1], dropped)
for text in ["scroll down", "click on the", "can you type", "no the other one", "stop", "open YouTube and play the first video"]:
    check(f"no head start for {text!r}", ahead(text) == [], sent)
for title, want in {"youtube.com/results?search_query=x": True, "https://a.com": True, "Untitled": True, "New Tab": True, "": True,
                    "x - YouTube": False, "Hacker News": False, "Mars - Wikipedia": False, "Calculator": False, "About": False,
                    "Untitled 🔊": True, "news.ycombinator.com 🔊": True, "New Tab 🔇": True, "Hacker News 🔊": False, "🔊 Loud - YouTube": False}.items():
    check(f"title {title!r} is {'still loading' if want else 'a page'}", sd.still_loading(title) == want)

# ---------------------------------------------------------------- never type into the wrong window
def raises(fn):
    try: fn(); return ""
    except Exception as exc: return str(exc)
pressed = []
class Hands:
    def type_text(s, x): pressed.append(x)
    def press_keys(s, x): pressed.append(x)
class Runtime:
    windows = type("W", (), {"activate": staticmethod(lambda w: None)})()
    def get_actuator(s): return Hands()
sd.Desktop.runtime = property(lambda s: Runtime())
sd.run_fast = real_run_fast
real_locked, sd.screen_locked = sd.screen_locked, lambda: True
said = sd.run_fast([sd._type("17*23", True)], lambda l: None)
check("nothing is typed while the screen is locked", said and "locked" in said and not pressed, (said, pressed))
sd.screen_locked = lambda: False
check("... and it is when it is not", sd.run_fast([sd._type("hi")], lambda l: None) is None and pressed == ["hi"], pressed); pressed.clear()
real_front, sd.wait_front = sd.wait_front, lambda name, seconds=3.0: False
opener = sd.Step("open Calculator", lambda: None, opens_app="/System/Applications/Calculator.app", kind="open", data="Calculator")
said = sd.run_fast([opener, sd._type("17*23", True)], lambda l: None)
check("an app that does not come up: nothing is typed elsewhere", said and "did not come to the front" in said and not pressed, (said, pressed))
sd.wait_front = lambda name, seconds=3.0: True
check("... and it is typed when it does", sd.run_fast([opener, sd._type("17*23")], lambda l: None) is None and pressed == ["17*23"], pressed); pressed.clear()
Win.focused = False; sd.wait_keyboard = lambda pid, seconds=1.0: False
said = sd.run_fast([sd._type("secret")], lambda l: None)
check("a window that does not get the keyboard: nothing is typed", said and "did not get the keyboard" in said and not pressed, (said, pressed))

# ---- Blender in front: movements, one more and views need no Haiku ("let it dance" took 2 to 10 s)
KNOWN = """let it dance|make it dance|can it dance|let him dance|let them dance|both of them do breakdance|let both of them do a breakdance|can they do headstand|can they do a headstand|let them fight with each other|create another one|make another one|one more|add two more|another snowman|draw another house|let it shake it|make him walk|let him run fast|can he jump|make the snowman jump|make them walk around|let him wave his right hand|make her wave|it should get crushed into pieces|crush it|break it into pieces|reassemble the pieces|put it back together|make it fall on the ground|let it fall down|stop dancing|stop the animation|stop all this nonsense|play|pause|show it from the top|front view|show me from the side|zoom in|zoom out|clear everything|make it bigger|make him a bit smaller|make it faster|slower|dance faster|do a backflip|let the dog sit down|make the rocket launch|launch the rocket|make the car drive around|make it fly|let it spin|make it spin slowly|now make him clap his hands|let them hug each other|they should fight|make him nod|let him shake his head|stand still|can you make it dance please|let it start dancing|keep dancing|i want him to walk|let the two snowmen dance together|make it sit|let the dog run around him|let him walk to the house|let him hug the dog|make it fight with the dog|let him raise his hand|hands up|raise both hands|let him run around in circles|make him put his arms down|draw two more trees|stop""".split("|")
NOT_KNOWN = """draw a snowman|make the hat green|change the color of the hat to green|let it rotate its eyes also|make the length of the legs half|the legs are not symmetrical|let it hold its head in right hand|draw a man running|make a dancing robot|create another tab|another tab|make it red|let it hold a flag|run|roll|give it legs|make the legs shorter|draw a dog and make it sit next to the house|let it dance on the table|show the desktop|go back|save it|undo|open youtube|add a hat|turn the head to the left|make the hat bigger and red|delete the hat|put a tree next to the house|make it look like a dancer|let it dance around the table|let him hold the dog|cancel|create another one with a red hat|left|right|back|make it move|let him eat an apple""".split("|")
was, sd._front_app = sd._front_app, lambda: "blender"
wrong = [s for s in KNOWN if not (got := sd.split_plan(s))[0] or got[2] or got[0][0].kind != "blender"]
check(f"{len(KNOWN)} things to say to a figure in Blender run at once", not wrong, wrong)
wrong = [(s, [x.data for x in sd.split_plan(s)[0]]) for s in NOT_KNOWN if any(x.kind == "blender" for x in sd.split_plan(s)[0])]
check(f"{len(NOT_KNOWN)} others do not", not wrong, wrong)
for phrase, code in {"let them fight with each other": "do('them', 'fight')", "let him wave his left hand": "do('him', 'wave', side='left')", "make it spin slowly": "do('it', 'spin', speed=0.6)",
                     "let the dog run around him": "do('the dog', 'run', around='him')", "add two more": "another('it', 2)", "it should get crushed into pieces": "do('it', 'crush')"}.items():
    check(f"{phrase}", sd.parse(phrase)[0].data == code, sd.parse(phrase)[0].data)
sd._front_app = lambda: "google chrome"
wrong = [s for s in KNOWN if any(x.kind == "blender" for x in sd.split_plan(s)[0])]
check("... and none of them outside Blender", not wrong, wrong)
sd._front_app = was
real, sd.BLENDER.ask = sd.BLENDER.ask, lambda **k: {"ok": False, "error": "line 1: LookupError: no figure here is called 'cat' (the 0 statements before it are done: do not repeat them)"}
said = sd.run_fast([sd.Step("dance", lambda: sd._in_blender("do('the cat', 'dance')"), kind="blender")], lambda l: None)
check("a figure that is not there: Haiku gets it, with the reason", said == "dance failed: no figure here is called 'cat'", said)
sd.BLENDER.ask = real
for phrase, names in {"draw a funny snowman with a hat and a dog": ["snowman", "dog"], "Draw me a man in Blender": ["man"], "make the hat green": [], "build a red race car, then a house": ["car", "house"]}.items():
    check(f"what is drawn: {phrase}", sd.drawn_names(phrase) == names, sd.drawn_names(phrase))

# ---- everyday words for things the grammar knew under another name (2026-12-22: ninety phrases tried)
class Page:
    app, title, pid, box = "Google Chrome", "Inbox - Gmail", 1, (0, 0, 1200, 800)
class Finder: app, title, pid, box = "Finder", "Downloads", 2, (0, 0, 900, 600)
class Tube(Page): title = "lofi beats - YouTube"
class Chat: app, title, pid, box = "Claude", "Claude", 3, (0, 0, 900, 600)
real_target = sd.D.target
def labels(phrase, window):
    sd.D.target = lambda *a, **k: window
    steps, _, rest = sd.split_plan(phrase)
    return [st.label for st in steps] + (["🧠"] if rest else [])
for window, phrase, want in [
        (Page, "refresh the page", ["press cmd+r"]), (Page, "reload this tab", ["press cmd+r"]), (Finder, "refresh the page", ["🧠"]),
        (Page, "delete this tab", ["press cmd+w"]), (Page, "close this tab only", ["press cmd+w"]), (Page, "close all tabs", ["🧠"]), (Page, "close all the tabs", ["🧠"]),
        (Page, "close the YouTube tab", ["close the youtube tab"]), (Page, "back arrow", ["press cmd+["]), (Page, "go down a bit", ["scroll down 5"]), (Finder, "go up", ["🧠"]),
        (Page, "volume up a bit", ["volume up"]), (Page, "turn the volume down a little", ["volume down"]), (Page, "make it louder", ["volume up"]), (Page, "increase the volume", ["volume up"]),
        (Page, "make the text bigger", ["press cmd+="]), (Finder, "make the text bigger", ["🧠"]), (Page, "copy everything", ["press cmd+a", "press cmd+c"]),
        (Page, "open incognito", ["press cmd+shift+n"]), (Page, "new private window", ["press cmd+shift+n"]), (Page, "open history", ["press cmd+y"]), (Finder, "open history", ["🧠"]),
        (Page, "skip the ad", ["skip the ad"]), (Page, "skip the ads", ["🧠"]), (Chat, "open a new chat", ["press cmd+n"]), (Page, "open a new chat", ["🧠"]),
        (Page, "create a new mail", ["new mail"]), (Page, "compose an email", ["new mail"]), (Page, "write an email to Sam about lunch", ["🧠"]),
        (Page, "write a poem about rain", ["🧠"]), (Page, "write a short funny story", ["🧠"]), (Page, "write my name", ["🧠"]), (Page, "write something", ["🧠"]),
        (Page, "write hello world", ["type 'hello world'"]), (Page, "type a poem", ["type 'a poem'"]), (Page, "write a message saying hello", ["type 'hello'"]), (Page, "type this is a list", ["type 'this is a list'"]),
        (Page, "search that", ["🧠"]), (Page, "google it", ["🧠"]), (Page, "search for thatched roofs", ["search 'thatched roofs' on the site in front, else Google"]),
        (Tube, "open the first video", ["click video 1 on YouTube"]), (Tube, "open the first link", ["click video 1 on YouTube"]), (Page, "click on the third link", ["🧠"]),
        (Page, "play lofi on YouTube", ["play the first 'lofi' on YouTube"]), (Tube, "play mozart", ["play the first 'mozart' on YouTube"]), (Page, "play mozart", ["🧠"]), (Tube, "play some music", ["🧠"]),
        (Page, "open YouTube and play lofi", ["play the first 'lofi' on YouTube"]), (Page, "search YouTube for lofi", ["youtube search 'lofi'"]),
        (Page, "Scroll to the top open Terminal", ["press cmd+up", "back to the Terminal running blackbird"]), (Page, "open notes search recipes", ["open Notes", "🧠"]),
        (Page, "close the Finder", ["close the Finder's windows"]), (Page, "close this app", ["🧠"]), (Chat, "close this app", ["quit this app"]), (Page, "close chrome", ["🧠"])]:
    check(f"{phrase} ({window.app})", (got := labels(phrase, window)) == want, got)
sd.D.target = lambda *a, **k: Finder
t0 = time.monotonic()
try: sd.nth_video(1); said = "?"
except LookupError as exc: said = str(exc)
check("the first video, with no YouTube in front and nothing just opened: known at once", "not YouTube" in said and time.monotonic() - t0 < 0.3, (said, time.monotonic() - t0))
opened, clicked, real_open, real_nth = [], [], sd._open, sd.nth_video
titles = iter(["Inbox - Gmail", "cats - YouTube", "YouTube", "lofi beats - YouTube"] + ["lofi beats - YouTube"] * 5)
class Moving(Page):
    @property
    def title(self): return next(titles)
sd._open, sd.D.target, sd.nth_video = (lambda url, app=None: opened.append(url)), (lambda *a, **k: type("W", (Page,), {"title": next(titles)})), (lambda n: sd.Spot(5, 6, "x", "link"))
Hands.click = lambda s, *a, **k: clicked.append(a)
sd._play_first("lofi beats")
check("a song on YouTube: searched, then its first video once the results are there", opened == ["https://www.youtube.com/results?search_query=lofi+beats"] and clicked and clicked[0][:2] == (5, 6) and next(titles).startswith("lofi"), (opened, clicked))
sd._open, sd.nth_video, sd.D.target = real_open, real_nth, real_target
del Hands.click
# what went wrong on 2026-12-23
labels = lambda text: [s.label for s in sd.split_plan(text)[0]]
real_front, real_apps, real_has = sd._front_app, sd.APPS, sd.has_windows
sd.APPS = {"claude": "/Applications/Claude.app", "claude code url handler": "/Users/x/Applications/Claude Code URL Handler.app", "profilehelper": "/System/Library/CoreServices/ProfileHelper.app",
           "visual studio code": "/Applications/Visual Studio Code.app", "photoshop": "/Applications/Photoshop.app", "photo booth": "/System/Applications/Photo Booth.app"}
sd._front_app = lambda: "blender"
for said in ("Close this window", "close the render window", "close the window", "shut this window"): check(f"{said!r}: at once", labels(said) == ["press cmd+w"], labels(said))
sd._front_app = real_front
for said in ("open Claude code", "open Claude code desktop app", "go to Claude code again", "switch to claude code", "open the claude desktop app"): check(f"{said!r}: the Claude app", labels(said) == ["open Claude"], labels(said))
sd.has_windows = lambda app: app == "Claude"
check("'go back to Claude again': the app that is open", labels("go back to Claude again") == ["open Claude"], labels("go back to Claude again"))
sd.has_windows = lambda app: False
check("... not one that is not", labels("go back to Claude") == [], labels("go back to Claude"))
check("'go to my profile' opens none of macOS's helpers", labels("go to my profile") == [], labels("go to my profile"))
check("part of a name is whole words", sd.find_app("visual studio") and sd.find_app("photo") == "/System/Applications/Photo Booth.app" and sd.find_app("photosh") is None, sd.find_app("photo"))
sd.APPS, sd.has_windows = real_apps, real_has
sd.TYPED.update(text="GitHub", at=time.monotonic(), app="Google Chrome")
real_field = sd.MAC.in_search_field; sd.MAC.in_search_field = lambda: True
check("'search it' after typing into a search field: Return", labels("Search it") == ["press enter"], labels("Search it"))
sd.MAC.in_search_field = lambda: False
check("... not in a chat, where Return sends", labels("Search it") == [], labels("Search it"))
sd.MAC.in_search_field = lambda: True
sd.TYPED.update(text="", at=0.0, app="")
check("... else Haiku knows what", labels("Search it") == [], labels("Search it")); sd.MAC.in_search_field = real_field
# a text of several lines goes in at once, and your clipboard comes back
import AppKit
board = AppKit.NSPasteboard.pasteboardWithName_(f"blackbird-test-{os.getpid()}"); board.clearContents(); board.setString_forType_("mine", AppKit.NSPasteboardTypeString)
real_board, sd._clipboard, went = sd._clipboard, (lambda: board), []
text_on = lambda: str(board.stringForType_(AppKit.NSPasteboardTypeString))
real_keys, real_typing = getattr(Hands, "press_keys", None), getattr(Hands, "type_text", None)
Hands.press_keys = lambda s, keys: went.append((keys, text_on())); Hands.type_text = lambda s, text: went.append(("typed", text))
code = "def f(x):\n    if x:\n        return 'then click the button and press x'\n    return \"no\""
steps = sd.act_steps("type " + code); check("code is one step, exactly as written", len(steps) == 1 and steps[0].data[0] == code, steps and steps[0].data)
steps[0].run(); check("it is pasted in one go", went == [(["cmd", "v"], code)], went)
sd.act_steps("type " + code)[0].run(); time.sleep(1.1); check("then your clipboard is as it was, also after two in a row", text_on() == "mine", text_on())
went.clear(); sd.act_steps("type " + code)[0].run(); board.clearContents(); board.setString_forType_("newer", AppKit.NSPasteboardTypeString); time.sleep(1.0)
check("... unless you copied something meanwhile", text_on() == "newer", text_on())
went.clear(); sd.act_steps("type hello world")[0].run(); check("one line is typed as before", went == [("typed", "hello world")], went)
board.releaseGlobally(); sd._clipboard = real_board
for name, real in (("press_keys", real_keys), ("type_text", real_typing)):
    if real is not None: setattr(Hands, name, real)
for reply, want in [("Close the render window? The snowman stays open, but the render isn't saved.", True), ("Which one?", True), ("Send it to Sam? (y/n)", True), ("It is 5.", False),
                    ("Is it open? Yes, it is open.", False), ("", False), (None, False)]:
    check(f"a question: {reply!r}" if want else f"no question: {reply!r}", sd.asks_you(reply) is want)
print(f"\n{ok} passed, {fail} failed", flush=True); os._exit(bool(fail))
