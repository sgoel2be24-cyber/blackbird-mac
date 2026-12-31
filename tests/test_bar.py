"""The small bar that is there instead of blackbird's window while you talk and it works (2026-12-23): when it is there, what it says,
the talk key, and the window stepping aside. A stand-in draws nothing on your screen; no sound, no microphone."""
import importlib.util, io, json, os, shutil, socket, sys, tempfile, threading, time, types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEMP = tempfile.mkdtemp(prefix="skb", dir="/tmp")
HOME = Path(TEMP) / "s"
shutil.copytree(ROOT, HOME, ignore=shutil.ignore_patterns("live", "whisper", "cohere", ".git", "*.log", "settings.json", "__pycache__", "*.bak-*"))
sys.argv = ["blackbird.py"]
spec = importlib.util.spec_from_file_location("blackbird", str(HOME / "blackbird.py"))
sd = importlib.util.module_from_spec(spec); spec.loader.exec_module(sd)
W = sd.WINDOW
pressed = []  # no key and no click of these checks reaches the Mac
class Hands:
    def __getattr__(self, name): return lambda *what, **named: pressed.append((name, what))
type(sd.D).actuator = property(lambda self: Hands())
ok = fail = 0


def check(name, cond, more=""):
    global ok, fail
    ok += bool(cond); fail += (not cond)
    print(("✓ " if cond else "✗ ") + name + (f"   {more}" if more != "" and not cond else ""))


def until(test, seconds=2.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if test(): return True
        time.sleep(0.005)
    return bool(test())


# a stand-in for blackbird-bar: keeps what it is told, and "presses" what a line asks for
seen = Path(TEMP) / "seen"; seen.touch()
fake = Path(TEMP) / "bar"
fake.write_text(f"""#!{sys.executable} -I
import json, sys
for line in sys.stdin:
    open({str(seen)!r}, "a").write(line)
    if "press" in (said := json.loads(line)): print(json.dumps({{"press": said["press"]}}), flush=True)
    if "at" in said: print(json.dumps({{"at": said["at"]}}), flush=True)
""")
fake.chmod(0o755)
os.environ["BLACKBIRD_BAR"] = str(fake)
live_dir = HOME / "live"; live_dir.mkdir(exist_ok=True)


def window(shown, box=(515, 718, 440, 222)):
    new = live_dir / "w.new"; new.write_text(json.dumps({"pid": os.getpid(), "shown": shown, "key": False, "pass": False, "box": box})); new.replace(live_dir / "window.json")


class Pipe(io.StringIO):
    """The app: does what it is told with its window, as Swift does."""
    def write(self, text):
        for line in text.splitlines():
            event = json.loads(line); events.append(event)
            if event["kind"] in ("show", "hide"): window(event["kind"] == "show")
        return len(text)


class Voice:
    listening = speaking = by_press = False
    ears, listener, engine, muted = object(), None, "", False
    def key_down(self): self.listening = not self.listening
    def key_up(self): pass
    def hush(self): pass


class Live:
    current, waiting = None, []
    def __init__(self): self.asked = []
    def busy(self): return self.current is not None
    def submit(self, text): self.asked.append(text)


events = []
b = W.Bridge.__new__(W.Bridge); b.notes, b.shown_notes, b.news, b.asked = W.MEMORY.Notes(Path(TEMP) / "notes.json"), [], [], False
b.learned = b.notes.also = W.LEARN.make(Path(TEMP) / "learned.json", W.MEMORY)
b.lock, b.pipe, b.shown, b.turns, b.open, b.count = threading.Lock(), Pipe(), False, threading.local(), {}, 0
b.past, b.settings, b.live, b.voice = W.History(live_dir / "history.jsonl"), dict(W.DEFAULTS), Live(), Voice()
b.noticed, b.meant = W.NOTICE.Noticed(live_dir / "noticed.json", sd.asks_you, lambda text: text.startswith(sd.PIECE)), ""; b.place = {}
b.haiku = types.SimpleNamespace(now=types.SimpleNamespace(NAME="Haiku"))
sd.may_control = lambda: True
sd.BRIDGE = b; sd.MAC.place_now = lambda: {}  # (what is on your screen is no part of a test)
b.bar = W.Bar(b)
b.settings["bar"] = True  # first the bar as you can switch it on; how it is at first comes further down
window(False)
check("the bar starts", b.bar.start() and b.bar.works() and b.bar.pid)
check("the window stays closed unless you want it: that is how it is at first", b.quiet() and W.DEFAULTS["popup"] is False)
now = lambda: b.bar.sent
told = lambda: [json.loads(line) for line in seen.read_text().splitlines()]
time.sleep(0.1)
check("nothing to say: nothing is there", not now()["shown"] and told() == [], told())

# ---- the talk key
t = time.monotonic(); b.talk(True); b.talk(False)
check("fn twice: it listens, and the bar says so", until(lambda: now().get("text") == "Listening") and b.voice.listening and now()["shown"] and now()["lamp"] == "listening", now())
check(f"... at once ({(time.monotonic() - t) * 1000:.0f} ms)", time.monotonic() - t < 0.12)
check("... and the window stays closed", not any(e["kind"] == "show" for e in events) and not W.PANEL_STATE(), events)
check("clicks on it count while blackbird does nothing", now()["through"] is False)
b.emit("level", value=0.04); check("it follows your voice", until(lambda: any("level" in x for x in told())) and 0 < told()[-1]["level"] <= 1, told()[-1:])
b.emit("hearing", text="open youtube and"); check("your words, as you say them", until(lambda: now()["text"] == "open youtube and" and now()["soft"]), now())
b.emit("hearing", text="word " * 80); check("of many words, the last ones", until(lambda: now()["text"].startswith("…")) and len(now()["text"]) < 175 and now()["text"].endswith("word"), now())
b.emit("hearing", text="")

# ---- working
b.live.current = "x"; b.begin("open youtube", spoken=True)
check("clicks go through it from the first moment", now()["through"] is True)
check("what you asked", until(lambda: now()["text"] == "open youtube" and now()["lamp"] == "instant"), now())
check("who is thinking about it", until(lambda: now()["lamp"] == "Haiku", 0.8) and now()["text"] == "open youtube", now())
b.line(sd.Said("x", kind="says", at=1.1, text="Opus: thinking …")); check("Opus thinks", until(lambda: now()["lamp"] == "Opus" and "thinking" in now()["text"]), now())
b.line(sd.Said("x", kind="step", who="Opus", tool="act", at=0.5, text="type 'def f():\\n    " + "x" * 300)); check("a long text is cut short", until(lambda: len(now()["text"]) < 125 and now()["text"].endswith("…")), now())
b.line(sd.Said("x", kind="step", who="instant", at=0.1, text="open YouTube")); check("what is done, and that it was instant", until(lambda: now()["text"] == "Open YouTube" and now()["lamp"] == "instant"), now())
b.line(sd.Said("x", kind="step", who="Haiku", tool="look", at=0.5, text="")); check("Haiku looks", until(lambda: now()["text"] == "Looks at the window" and now()["lamp"] == "Haiku"), now())
b.line(sd.Said("x", kind="step", who="Opus", tool="blender", at=0.5, text="12 steps")); check("Opus is named, so that you see when it is used", until(lambda: now()["text"] == "Opus: Builds in Blender (12 steps)" and now()["lamp"] == "Opus"), now())
b.end(""); b.live.current = None
check("done, with the time it took", until(lambda: now()["text"].startswith("Done in 0.") and now()["lamp"] == "good"), now())
check("then it is small again, for as long as it listens", until(lambda: now()["text"] in ("", "Listening") and now()["lamp"] == "listening", 3), now())
b.talk(True); b.talk(False)
check("fn twice again: it goes away", until(lambda: not now()["shown"], 0.5) and not b.voice.listening, now())

# ---- answers and questions
def answer(reply, good=True, stopped=False):
    b.live.current = "x"; b.begin("what is this")
    if not good: b.line("  ✗ no button “Subscribe” here")
    if stopped: b.line("  ⏹ stopped")
    b.end(reply); b.live.current = None
answer("It is a page about bees."); check("an answer can be read", until(lambda: now()["text"] == "A page about bees" and now()["shown"]) and now()["through"] is False, now())
check("however long an answer is: a few words of it, and gone soon", b.bar.card[3] - time.monotonic() < 3.1 and (answer("bees " * 40) or len(b.bar.card[0].split()) <= 8 and b.bar.card[3] - time.monotonic() < 6), b.bar.card)
check("... the window has all of it", next(e for e in reversed(events) if e["kind"] == "end")["reply"].count("ees") == 40)
answer("What should the subject and the message say?"); check("a question that is not for yes or no has no such buttons", until(lambda: "ubject" in now()["text"]) and not now()["buttons"], now()); b.begin("lunch"); b.end("")
b.voice.speaking, b.bar.card = True, ("bees", "good", [], time.monotonic() + 0.2); time.sleep(0.5)
check("... and as long as it is being said", until(lambda: now()["text"] == "bees") and now()["shown"], now()); b.voice.speaking = False
answer("This is not saved. Close it?"); check("a question has Yes and No", until(lambda: now()["buttons"] == ["Yes", "No"]) and now()["through"] is False, now())
b.bar.tell(press="Yes"); check("... and Yes answers it", until(lambda: b.live.asked == ["Yes"]), b.live.asked)
b.begin("Yes"); check("... after which it is gone", until(lambda: now()["buttons"] == []), now()); b.end("")
answer(None, good=False); check("what went wrong", until(lambda: now()["lamp"] == "bad" and "Subscribe" in now()["text"]), now())
answer(None, stopped=True); check("stopped", until(lambda: now()["text"] == "Stopped"), now())
b.emit("note", turn=None, text="Tell me when: the download is done"); check("a watch that came true", until(lambda: "download is done" in now()["text"]) and not W.PANEL_STATE(), now())
events.clear(); b.bar.tell(press=""); check("a click on the bar opens the window, to write in", until(lambda: any(e["kind"] == "show" and e["keys"] for e in events)), events)
check("the bar is not there while the window is", until(lambda: not now()["shown"]), now())

# ---- one while another is under way
window(False); b.live.current = "x"
b.begin("tell me about this page"); first = b.turns.id
def quick(): b.begin("volume up"); b.end("")
other = threading.Thread(target=quick); other.start(); other.join()
check("a quick one in between: back to what Haiku is doing", until(lambda: now()["text"] == "tell me about this page" and now()["lamp"] == "Haiku"), now())
b.end("Bees."); b.live.current = None

# ---- the window steps aside
events.clear(); window(True); b.live.current = "x"; b.begin("what is 12 times 12")
b.line(sd.Said("x", kind="says", who="Haiku", at=1, text="144")); b.line(sd.Said("x", kind="step", who="Haiku", tool="look", at=1, text=""))
check("a question typed into the window leaves it open", not any(e["kind"] == "hide" for e in events) and W.PANEL_STATE(), events)
b.line(sd.Said("x", kind="step", who="Haiku", tool="act", at=1, text="click Sign in"))
check("the first click closes it, and the bar goes on", any(e["kind"] == "hide" for e in events) and until(lambda: now()["shown"] and now()["text"] == "Click Sign in"), (events, now()))
b.end("Done."); b.live.current = None
events.clear(); window(True); order = []
sd.DRY = False
sd.before_input = lambda step: order.append(bool(W.PANEL_STATE()))
sd.screen_locked = lambda: False
sd.run_fast([sd.Step("open x", lambda: None, kind="open", data="x")], lambda line: None)
check("an instant step waits until it is closed", order == [False], order)
window(True); events.clear(); sd.run_fast([sd.Step("tell you when it is there", lambda: None, kind="watch")], lambda line: None)
check("... but not one that does nothing on the screen", events == [], events)

# ---- the window's own key, and the old way
window(False); events.clear(); b.voice.listening = False
b.talk(True); b.talk(False); b.talk(True); b.talk(False)
check("the talk key twice, however quickly: on and off, never the window", events == [] and not b.voice.listening, events)
b.toggle(); check("right Shift twice: the window, ready to write in, not listening", events == [{"kind": "show", "keys": True}] and not b.voice.listening, events)
b.toggle(); check("... and once more: it goes", [e["kind"] for e in events] == ["show", "hide"] and not W.PANEL_STATE(), events)
b.talk(True); b.talk(False); b.toggle(); b.toggle(); check("... while you talk: it goes on listening", b.voice.listening and [e["kind"] for e in events] == ["show", "hide"] * 2, events)
b.talk(True); b.talk(False); b.toggle()
b.talk(True); b.talk(False); check("with the window open the key listens there", b.voice.listening and W.PANEL_STATE() and [e["kind"] for e in events] == ["show", "hide", "show", "hide", "show"], events)
b.talk(True); check("... and stops", not b.voice.listening)
window(False); events.clear(); b.settings["popup"] = True
b.talk(True); check("“Show the window when I tap fn twice”: as before", b.voice.listening and [e["kind"] for e in events] == ["show"], events)
check("... without the bar", until(lambda: not now()["shown"]) and not b.quiet()); b.talk(True); b.settings["popup"] = False

# ---- what only the window can put right
window(False); events.clear(); sd.may_control = lambda: False
b.talk(True); check("macOS does not allow clicks: the window, with its Fix button", any(e["kind"] == "show" for e in events), events); b.talk(True)
sd.may_control = lambda: True; window(False); events.clear()
b.begin("tell me a joke"); b.line("  🔑 Claude is signed out"); check("signed out: the window, with its button", [e["kind"] for e in events if e["kind"] != "begin"] == ["show", "signed_out"], events); b.end("")
window(False); events.clear(); b.voice.listening = False
b.do({"do": "key", "down": True, "shown": False}); check("started by the key: the window goes at once, and it listens", [e["kind"] for e in events] == ["hide"] and b.voice.listening, events)
b.do({"do": "key", "down": False, "shown": True}); b.do({"do": "key", "down": True, "shown": True}); b.do({"do": "key", "down": False, "shown": True})
check("... and the key again while it starts only stops listening", [e["kind"] for e in events] == ["hide"] and not b.voice.listening, events)
window(False); events.clear(); b.settings["voice"] = False
b.talk(True); b.talk(False); check("without the microphone: the window", [e["kind"] for e in events] == ["show"], events)
window(True); b.talk(True); b.talk(False); check("... and the next time it closes", [e["kind"] for e in events] == ["show", "hide"], events); b.settings["voice"] = True
window(False)
b.do({"do": "set", "name": "popup", "value": True}); check("the setting is kept", json.loads(W.SETTINGS.read_text())["popup"] is True); b.settings["popup"] = False

# ---- how it is at first: nothing on the screen while you talk and it works
b.settings.update(W.DEFAULTS); window(False); seen.write_text(""); b.bar.card = ("", "", [], 0.0); b.bar.sent = {"shown": False}
check("the bar is off at first, and answers are on", W.DEFAULTS["bar"] is False and W.DEFAULTS["answers"] is True and b.quiet())
def nothing(seconds=0.35):
    time.sleep(seconds); return not any(x.get("shown") for x in told())
b.voice.listening = False; b.talk(True); b.talk(False)
check("fn twice: it listens, and nothing shows", b.voice.listening and nothing(), told())
b.emit("hearing", text="open youtube and"); check("nor your words", nothing(), told()); b.emit("hearing", text="")
b.live.current = "x"; b.begin("make a new folder on the desktop", spoken=True); b.line(sd.Said("x", kind="step", who="Haiku", tool="act", at=1, text="press cmd+shift+n"))
check("nor what it does", nothing(), told()); b.end("Made a new folder."); b.live.current = None
check("nor that it is done, or a word about it", nothing(), told())
answer(None, stopped=True); check("nor that it stopped", nothing(), told())
b.emit("note", turn=None, text="(heard only “so”)"); check("nor a remark", nothing(), told())
answer("It is a page about bees."); check("the answer to your question does", until(lambda: now()["shown"] and now()["text"] == "A page about bees"), now())
check("... as words next to the animation, in its color: no box and no lamp to see", now()["plain"] is True and [now()[k] for k in ("color", "spot", "alone")] == ["mist", "corner", False], now())
b.settings["glow"] = False; b.bar.wake.set(); check("... also when the animation is switched off", until(lambda: now()["alone"] is True, 0.4) and now()["plain"] and now()["shown"], now()); b.settings["glow"] = True
b.begin("open notes", spoken=True); check("... until you go on", until(lambda: not now()["shown"], 0.5), now()); b.end("")
b.begin("close it"); b.line(sd.Said("x", kind="step", who="Haiku", tool="act", at=1, text="press cmd+w")); b.end("This is not saved. Close it?")
check("so does a question, with its buttons", until(lambda: now()["shown"] and now()["buttons"] == ["Yes", "No"]), now()); b.begin("Yes"); b.end("")
answer(None, good=False); check("so does what went wrong", until(lambda: now()["shown"] and "Subscribe" in now()["text"]), now())
b.begin("x"); b.end(""); b.bar.show("The download is done", matters=True); check("so does what you asked to be told", until(lambda: now()["shown"] and "download" in now()["text"]), now())
b.settings["answers"] = False; b.bar.wake.set(); check("without “Show answers”: nothing at all", until(lambda: not now()["shown"], 0.5), now())
b.voice.listening = False; b.settings.update(W.DEFAULTS)

# ---- what must be seen is seen (a review, 2026-12-24): not lost behind the next part, a remark, or because Haiku said it in words
def step(tool, text, who="Haiku"): b.line(sd.Said("x", kind="step", who=who, tool=tool, at=1, text=text))
def result(why="", ask=False): b.line(sd.Said("x", kind="result", at=1.2, done=0, front="Safari", why=why, ask=ask))
def fresh():
    b.voice.listening = False; b.bar.hearing = ""; b.live.current = None
    b.bar.matters = False; b.bar.card = ("", "", [], 0.0); b.bar.wake.set(); until(lambda: not now()["shown"], 0.5)
ended = lambda: next(e for e in reversed(events) if e["kind"] == "end")  # (what was noticed comes after it)
def turn(ask, does, reply):
    fresh(); b.live.current = "x"; b.begin(ask, spoken=True); does(); b.end(reply); b.live.current = None
    return now()["text"] if until(lambda: now()["shown"], 0.2) else ""
lost = "I can't find a Subscribe button here."
failed = lambda: (step("act", "click Subscribe"), result("'click Subscribe' failed: no button Subscribe"))
check("Haiku could not do it, and says so: shown", turn("click on subscribe", failed, lost) == "Can't find Subscribe button here" and now()["lamp"] == "bad" and ended()["ok"] is False, (now(), events[-1]))
check("... but not when it worked in the end", turn("click on subscribe", lambda: (failed(), step("act", "click #4"), result()), "Subscribed.") == "" and ended()["ok"] is True, now())
check("... nor when a dialog came up after a click that worked", turn("click on export", lambda: (step("act", "click Export"), result("came up: a dialog “Export”")), "Opened the export.") == "", now())
check("... and when you said stop it is no failure", turn("click on subscribe", lambda: (failed(), b.line("  \033[2m  1.2s\033[0m  🧠 ⏹ stopped")), None) == "" and events[-1]["stopped"], (now(), events[-1]))
check("... nor what was broken off by it", turn("open notes", lambda: (step("act", "open Notes"), result("Stopped: the person said stop. Do nothing more until they ask.")), None) == "", now())
check("it needs your OK: a question with its buttons, no failure", turn("quit it", lambda: (step("act", "quit Notes"), result("needs your OK: this can close programs with unsaved work", ask=True)), "Quit Notes?") == "Quit Notes?"
      and until(lambda: now()["buttons"] == ["Yes", "No"]) and ended()["ok"], (now(), events[-1]))
for line, want in [("  Haiku error: API Error: 529 Overloaded", "Claude is busy"), ("  Opus stopped unexpectedly; it will restart on the next request.", "Ask again"), ("  ✋ you went to another app, so the rest was not typed there", "you switched apps"),
                   ("  ⏸ " + sd.Haiku.PAUSED, "go on")]:
    check(f"shown: {line.strip()[:50]}", want in turn("write a poem", lambda: b.line(line), None) and now()["lamp"] == "bad", now())
check("an answer found by looking at the page is shown", turn("any new mail from Sam on this page", lambda: step("look", ""), "Yes, two from Sam.") == "Yes, two from Sam", now())
check("... also with a picture of it", turn("any new mail from Sam on this page", lambda: step("screenshot", ""), "Yes, two from Sam.") != "", now())
check("... a word about what it did is not", turn("open the mail from Sam", lambda: (step("look", ""), step("act", "click #3"), result()), "Opened it.") == "", now())
check("... nor one about what is drawn while you talk", turn(sd.PIECE + "first there is speed", lambda: step("look", ""), "Added Speed.") == "", now())
for ask, reply in {"open the mail from Sam and tell me what he wants": "He wants to meet on Friday.", "go to my calendar and read the next event": "Dentist at 3."}.items():
    check(f"asked for in its second half, after a deed: {ask[-26:]!r} is answered", turn(ask, lambda: (step("act", "click #3"), result(), step("look", "")), reply) == reply.rstrip("."), now())
for ask, reply in {"check the first box": "Checked it.", "say hello in the chat": "Sent hello."}.items(): check(f"... “{reply}” is no answer", turn(ask, lambda: (step("act", "click #3"), result()), reply) == "", now())
why = "'click Subscribe' failed: could not find 'Subscribe' on screen, and nothing was clicked. The nearest thing there is: 'Subscribed'"
check("it did not work and Haiku says nothing: the reason, in a few words", turn("click on subscribe", lambda: (step("act", "click Subscribe"), result(why)), "") == "No “Subscribe” here" and now()["lamp"] == "bad" and ended()["why"] == "could not find 'Subscribe' on screen, and nothing was clicked", (now(), ended()))
check("... one that ends in a question is no question", turn("save it", lambda: (step("act", "x"), result("'x' not done, nothing was typed: this came up: “Replace it?”. Answer or close that yourself.")), None) == "Something is in the way" and now()["buttons"] == [], now())
check("... and never more than a few lines", len(W.reason("'x' failed: " + "word " * 200)) < 165 and W.reason("Only the person may do 'pay': money") == "Only the person may do 'pay': money")
missed = lambda: (step("act", 'sketch box "Speed"'), result("'sketch box \"Speed\"' failed: the Excalidraw page is still loading, so nothing was drawn. Try the same again in a moment"))
b.missed = 0; check("you talk on and one piece of it cannot be drawn: nothing", turn(sd.PIECE + "first there is speed", missed, "") == "" and ended()["ok"] is False, now())
check("... the next one can: nothing", turn(sd.PIECE + "then the network", lambda: (step("act", 'sketch box "Network"'), result()), "") == "", now())
check("... then one again, and small talk: nothing", turn(sd.PIECE + "then the model", missed, "") == "" and turn(sd.PIECE + "nice weather today", lambda: (step("act", "that was all"), result()), "") == "", now())
check("... but two in a row: why", turn(sd.PIECE + "then the client", missed, "") == "The Excalidraw page is still loading", now())
check("... and at once when Claude cannot be reached", turn(sd.PIECE + "then the client", lambda: b.line("  Haiku error: API Error: 529 Overloaded"), None) == "Claude is busy", now()); b.missed = 0
check("the history keeps what it kept before, and why it went wrong", set(b.past.all()[-1]) == {"t", "text", "steps", "who", "ok", "seconds", "reply", "why"} and "Overloaded" in b.past.all()[-1]["why"], b.past.all()[-1])

ill = {"  🎙 the microphone sends only silence. Allow Blackbird in System Settings → Privacy & Security → Microphone, then start blackbird again.": "The microphone is silent", "  🎙 microphone problem: no input device": "Check the microphone",
       "  🎙 could not listen again: no microphone": "Check the microphone", "  🎙 listening stopped for good; typing still works. Type blackbird --voice to start afresh.": "Check the microphone"}
for line, want in ill.items():
    fresh(); b.line(line); check(f"only you can put it right: {line.strip()[2:40]}", until(lambda: now()["shown"] and want in now()["text"], 0.4) and now()["lamp"] == "bad", now())
b.line("  🎙 listening again"); check("it hears again: that is gone", until(lambda: not now()["shown"], 0.4), now())
for line in (f"  🎙 microphone problem: {sd.AppleEars.GONE}", "  🎙 microphone back", "  🎙 Whisper could not be loaded; listening with Apple's recognition", "🎙 microphone problem: that is what I said", "🎙 listening · fn twice again to stop"):
    fresh(); b.line(line); check(f"not worth it: {line.strip()[:46]}", not until(lambda: now()["shown"], 0.15), now())

for remark in ("  🔇 you talked over the reply", "  (heard only “so”)", "  🎙 microphone back"):
    turn("close it", lambda: step("act", "press cmd+w"), "This is not saved. Close it?"); b.line(remark); time.sleep(0.06)
    check(f"a question stays when this is printed: {remark.strip()}", now()["shown"] and now()["buttons"] == ["Yes", "No"], now())
b.bar.show("The download is done", matters=True); check("... and with something else to see it is still there", until(lambda: "download" in now()["text"]) and "Close it?" in now()["text"] and now()["buttons"] == ["Yes", "No"], now())
b.begin("Yes", spoken=True); check("... until you answer", until(lambda: not now()["shown"], 0.4), now()); b.end("")
turn("close it", lambda: step("act", "press cmd+w"), "This is not saved. Close it?"); b.line("  🎙 microphone problem: it delivers no sound"); check("the microphone fails while a question waits: both", until(lambda: "microphone" in now()["text"] and "Close it?" in now()["text"], 0.4), now())
b.line("  🎙 microphone back"); check("... it is back: the question is still there, by itself", until(lambda: now()["text"] == "Not saved. Close it?", 0.4) and now()["shown"] and now()["buttons"] == ["Yes", "No"], now())
for n in range(5): b.bar.show(f"Download {n} is done", matters=True)
check("notices do not pile up on it", until(lambda: "Download 4" in now()["text"]) and now()["text"].count("\n") <= 2 and now()["text"].endswith("Close it?"), now())
for card in b.bar.cards: card.until = card.until if card.buttons else min(card.until, time.monotonic() + 0.2)
check("... and go when their own time is over", until(lambda: now()["text"] == "Not saved. Close it?", 2) and now()["buttons"] == ["Yes", "No"] and b.bar.card[3] - time.monotonic() > 15, now())
fresh(); b.live.current = "x"; b.begin("open notes"); b.bar.show("The download is done", matters=True); until(lambda: now()["shown"]); b.end(""); b.live.current = None; time.sleep(0.06)
check("what you asked to be told outlasts the end of a request", now()["shown"] and "download" in now()["text"], now())
turn("close it", lambda: step("act", "press cmd+w"), "Close it?"); b.live.current = "x"; b.begin("open notes"); b.line("  ⏹ stopped"); b.end(None); b.live.current = None; check("“stop” takes a question away", until(lambda: not now()["shown"], 0.4), now())

class Paper:  # a paragraph in the real queue
    def line(self, text): b.line(text)
    def live(self, text): b.emit("hearing", text=text)
    def clear(self): b.emit("hearing", text="")
    def only_log(self, text): pass
class Mind:
    acted = stalled = False; trace = {}
    def interrupt(self): pass
    def renew(self): pass
    def drop_prefetch(self): pass
    def prefetch(self, *a, **k): pass
at_work = []
def handle(text, out=print, note="", fast=True):
    time.sleep(0.08)
    if m := next((name for name in ("Subscribe", "Like") if name.lower() in text), None): raise LookupError(f"no button {m} here")
    if "time is it" in text: return "It is 5 o'clock."
    if "close" in text: return "This is not saved. Close it?"
    out(sd.Said("x", kind="step", who="instant", at=0.1, text="open Notes")); time.sleep(0.06); at_work.append(dict(now()))
handle.ask = lambda text, out=print, note="": handle(text, out, note)
stub, b.live = b.live, sd.Live(handle, Mind(), Paper()); b.follow(b.live)
sd.hold_blender = lambda *a: None
sd.Live._type_along = lambda self, job: None  # (nothing is typed here)
def paragraph(*parts, late=""):
    fresh(); at_work.clear()
    for n, part in enumerate(parts): b.live.submit(part, heard=True, first=n == 0)
    if late:  # you were in the middle of saying it when the first one ended
        until(lambda: b.open); b.voice.listening = True; b.emit("hearing", text=late[:9]); until(lambda: b.bar.card[3] > time.monotonic()); b.emit("hearing", text=""); b.live.submit(late, heard=True, first=False)
    until(lambda: b.live.busy(), 0.2); until(lambda: not b.live.busy(), 2); time.sleep(0.05)
    return now()["shown"] and now()["text"]
check("a paragraph: the question of its first part is there while the others run", paragraph("close it", "open notes", "open safari") == "Not saved. Close it?" and len(at_work) == 2 and all(w["shown"] and w["buttons"] for w in at_work), (now(), at_work))
check("... and lets clicks through as long as they do", all(w["through"] for w in at_work) and until(lambda: now()["through"] is False), (now(), at_work))
b.live.submit("Yes", heard=True); check("... and is gone when you have answered", until(lambda: not now()["shown"], 0.4), now())
check("... so is what went wrong in it", paragraph("click on subscribe", "open notes") == "No button Subscribe here", now())
check("... also when you were still saying the next part", paragraph("close it", late="open notes") == "Not saved. Close it?", now())
time.sleep(0.5); b.live.submit("open safari", heard=True); check("what you say after that takes it away", until(lambda: not now()["shown"], 0.4), now())
def talk_on(*parts, gap=0.2):  # you say them without a pause, and each is handed over when the next has begun, as Clauses does
    fresh(); b.voice.listening, said, seen_ = True, "", []
    for n, part in enumerate(parts):
        said += (" and " if said else "") + part; end = time.monotonic() + gap
        while time.monotonic() < end: b.emit("hearing", text=said + (" and" if n + 1 < len(parts) else "")); time.sleep(0.05); seen_.append(now()["shown"])
        if n + 1 == len(parts): b.emit("hearing", text="")
        b.live.submit(part, heard=True, part_of=said, first=n == 0)
    until(lambda: b.live.busy(), 0.2); until(lambda: not b.live.busy(), 2); time.sleep(0.05)
    up = seen_.index(True) if True in seen_ else 0
    return now()["shown"] and all(seen_[up:]) and now()["text"]
check("a paragraph said without a pause: the question of its first part stays through three more", talk_on("close it", "open notes", "open safari", "go to youtube") == "Not saved. Close it?" and now()["buttons"] == ["Yes", "No"], now())
time.sleep(0.55); b.live.submit("save it first", heard=True); check("... until you answer it, in whatever words", until(lambda: not now()["shown"], 0.4), now())
check("... so does what went wrong", talk_on("click on subscribe", "open notes", "open safari") == "No button Subscribe here", now())
check("... “yes” in the same breath answers it", talk_on("close it", "yes") is False, now())
check("... what is typed along belongs to it too", talk_on("close it", "open notes") and (job := b.live.begin_typing(False)) and not job.update("hello", done=True) and until(lambda: not b.live.busy()) and now()["shown"] and now()["text"] == "Not saved. Close it?", now())
check("two parts of it go wrong: both can be read", paragraph("click on subscribe", "click on like") == "No button Subscribe here\nNo button Like here", now())
check("... one goes wrong and one is an answer: both", paragraph("click on subscribe", "what time is it") == "No button Subscribe here\n5 o'clock", now())
fresh(); b.voice.listening = True; b.live.submit("close it", heard=True); until(lambda: b.open); b.emit("hearing", text="uh"); until(lambda: now()["shown"]); b.emit("hearing", text=""); time.sleep(0.6)
b.emit("hearing", text="save it first"); b.emit("hearing", text=""); b.live.submit("save it first", heard=True); check("a sound you made when the question came up is not what you were saying: your answer takes it away", until(lambda: not now()["shown"], 0.4), now()); until(lambda: not b.live.busy())
b.live.parts.append("open safari"); b.live.stop(quiet=True); check("the rest of a sentence you took back is forgotten", not b.live.parts, b.live.parts)
for word in ("stop", "cancel", "never mind"):
    paragraph("close it"); there = now()["shown"]; b.live.submit(word, heard=True); check(f"“{word}” with nothing running takes a question away", there and until(lambda: not now()["shown"], 0.3), now())
paragraph("click on subscribe"); there = now()["shown"]; b.live.submit("stop", heard=True); check("... and what went wrong", there and until(lambda: not now()["shown"], 0.3), now())
fresh(); b.live.submit("press sand", heard=True); there = until(lambda: now()["text"] == "Send?" and now()["shown"], 0.4); b.live.submit("no", heard=True); check("“no” to “Shall I press Send?” too", there and until(lambda: not now()["shown"], 0.3), now())
fresh(); b.live.submit("click on subscribe", heard=True); until(lambda: now()["shown"]); b.live.current = "x"; b.begin("write a poem"); b.bar.show("no button Subscribe here", "bad", matters=True); b.live.stop(); b.line("  ⏹ stopped"); b.end(None); b.live.current = None
check("... and “stop” while something runs, what went wrong before it", until(lambda: not now()["shown"], 0.3) and not b.live.parts, now())
fresh(); b.bar.show("no button Like here", "bad", matters=True); there = until(lambda: now()["shown"], 0.3); b.line("🎙 stop drawing\n  ⏹ no longer: draw what we talk about"); check("... “stop drawing” as well", there and until(lambda: not now()["shown"], 0.3), now())
until(lambda: not b.live.busy()); b.live = stub; fresh(); b.settings.update(W.DEFAULTS)

# ---- the animation: while you talk and it works, and then it goes
fresh(); window(False); glow = lambda: now()["glow"]
check("it is on at first: Veil in Mist, in the corner", [W.DEFAULTS[k] for k in ("glow", *W.CHOICES)] == [True, "veil", "mist", "corner", "lively"])
check("nothing going on: no animation", until(lambda: glow() == ""), now())
b.talk(True); b.talk(False)
check("you talk: it listens with you, and there is nothing else", until(lambda: glow() == "listen", 0.3) and not now()["shown"] and [now()[k] for k in ("shape", "color", "spot")] == ["veil", "mist", "corner"], now())
b.emit("level", value=0.09); check("it moves with your voice", until(lambda: told()[-1].get("level", 0) > 0.5, 0.3), told()[-1])
check("... with how loud you are for this microphone", 0 <= told()[-1].get("voice", -1) <= 1, told()[-1])
b.live.current = "x"; b.begin("open youtube", spoken=True); check("blackbird works: so does the animation", until(lambda: glow() == "work", 0.3) and not now()["shown"], now())
def voice_comes():
    """Does how loud you are reach the animation just now?"""
    before = len(told()); b.emit("level", value=0.08)
    return until(lambda: any("voice" in line for line in told()[before:]), 0.2)
check("you go on talking while it works: it moves with that too", voice_comes(), told()[-1])
b.voice.speaking = True; check("... but not with its own voice", not voice_comes(), told()[-1]); b.voice.speaking = False
b.live.current = None; b.end(""); check("done, and the microphone is still on: it listens again", until(lambda: glow() == "listen", 0.5), now())
b.voice.speaking = True; b.bar.wake.set(); check("it speaks", until(lambda: glow() == "work", 0.3)); b.voice.speaking = False
b.talk(True); b.talk(False); check("you are done: it goes", until(lambda: glow() == "" and told()[-1] == {"glow": ""}, 0.5), told()[-1])
b.live.current = "x"; b.begin("open youtube"); until(lambda: glow() == "work", 0.3)
window(True); b.bar.wake.set(); check("with blackbird's window open it is not there: you see it all in the window", until(lambda: glow() == "", 0.5), now())
window(False); b.bar.wake.set(); b.settings["popup"] = True; check("... also if the window always comes up, once it has stepped aside", until(lambda: glow() == "work", 0.5), now())
b.settings.update(W.DEFAULTS); b.settings["glow"] = False; b.bar.wake.set(); check("switched off, it never comes", until(lambda: glow() == "", 0.5) and not until(lambda: glow(), 0.4), now())
b.settings.update(W.DEFAULTS); b.live.current = None; b.end(""); fresh()

def loudness(*parts, gain=1.0):
    """What comes out for so many seconds of so loud a sound, twenty times a second: the mean of each part."""
    ear, means = W.Loudness(), []
    for rms, seconds in parts:
        got = [ear(level * gain, 0.05) for _ in range(int(seconds * 20)) for level in [rms if not isinstance(rms, tuple) else rms[_ % len(rms)]]]
        means.append(sum(got[len(got) // 2:]) / len(got[len(got) // 2:]))
    return means
word = (0.02, 0.06, 0.085, 0.07, 0.03, 0.012)  # a syllable or two of the user's, and the gap after it
pause, talk, after = loudness((0.01, 2), (word, 3), (0.01, 2)); check("a pause is nothing, a word is a lot", pause < 0.05 and after < 0.05 and talk > 0.45, (pause, talk, after))
usual = talk; pause, talk, after = loudness((0.01, 2), (word, 12), (0.01, 2), gain=0.2); check("... and a microphone five times as quiet shows you as lively, after a while", pause < 0.05 and after < 0.05 and abs(talk - usual) < 0.08, (pause, talk, after, usual))
fan, talk = loudness((0.03, 16), ((0.03, 0.09, 0.16, 0.12, 0.05, 0.03), 3)); check("a fan is soon nothing either, and you are heard over it", fan < 0.05 and talk > 0.3, (fan, talk))
check("a microphone that sends only silence", loudness((0.0, 5), (0.01, 1)) == [0.0, 0.0] and all(0 <= v <= 1 for v in loudness((1.0, 1), (0.0, 1))))

real_save, b.save = b.save, lambda: None
window(True); b.set("glow_shape", "dune"); b.set("glow_color", "lagoon"); b.set("glow_spot", "bottom")
check("what you choose in the settings shows at once, with the window open", until(lambda: glow() == "work" and [now()[k] for k in ("shape", "color", "spot")] == ["dune", "lagoon", "bottom"], 0.3), now())
check("... for some seconds", 3 < b.bar.tries - time.monotonic() <= 4); b.bar.tries = 0.0; b.bar.wake.set(); check("... and goes again", until(lambda: glow() == "", 0.4))
b.set("glow_motion", "strong"); check("how strongly it moves shows with a pretended voice", until(lambda: glow() == "listen" and now()["demo"] is True and now()["motion"] == "strong", 0.3), now())
b.set("glow_shape", "dune"); check("... the other choices without one", until(lambda: glow() == "work" and now()["demo"] is False, 0.3), now()); b.set("glow_motion", "gentle")
window(False); b.bar.tries = 0.0; b.live.current = "x"; b.bar.wake.set(); check("... nor when it really works", until(lambda: glow() == "work" and now()["demo"] is False and now()["motion"] == "gentle", 0.4), now()); b.live.current = None; b.bar.wake.set(); until(lambda: glow() == "", 0.4)
for name, value in (("glow_shape", "cube"), ("glow_color", True), ("glow_spot", ""), ("glow_motion", "wild"), ("glow", "veil"), ("glow_shape", ["veil"]), ("bar", "yes"), ("nothing", True)): b.set(name, value)
check("what is no choice changes nothing", {k: b.settings[k] for k in W.CHOICES} == {"glow_shape": "dune", "glow_color": "lagoon", "glow_spot": "bottom", "glow_motion": "gentle"} and b.settings["glow"] is True and b.settings["bar"] is False, b.settings)
b.set("glow", False); check("switched off: gone at once", b.bar.tries == 0.0 and until(lambda: glow() == "", 0.3)); b.settings.update(W.DEFAULTS); b.save = real_save

asked, sd.EYES = [], types.SimpleNamespace(listeners=[], tell=lambda line: asked.append(line))
window(False); b.live.current = "x"; b.bar.wake.set(); until(lambda: glow() == "work", 0.5)
b.bar.tell(at=[1338, 33, 132, 132]); check("the screen watcher is asked how light it is under it", until(lambda: asked == ["ground 1338 33 132 132"]), asked)
under = lambda light: [listen({"e": "ground", "light": light}) for listen in sd.EYES.listeners]
under(0.95); check("something light is under it: dark dots", until(lambda: now().get("dark") is False, 0.3), now())
under(0.1); check("something dark: light ones", until(lambda: now().get("dark") is True, 0.3), now())
under(0.53); check("something grey: they stay as they are", not until(lambda: now().get("dark") is False, 0.2), now()); under(0.6); check("... until it is clearly light", until(lambda: now().get("dark") is False, 0.3), now())
b.bar.tell(at=[]); check("gone: nobody needs to look there", until(lambda: asked[-1] == "ground"), asked)
b.bar.tell(at=[0, 0, 132, 132]); until(lambda: len(asked) == 3); check("the watcher is told each time, and listened to once", len(sd.EYES.listeners) == 1 and asked[-1] == "ground 0 0 132 132", asked)
sd.EYES = None; b.live.current = None; fresh()

check("none of this pressed a key", pressed == [], pressed)

# ---- without the bar all is as it was
b.bar.proc.stdin.close(); b.bar.proc.wait(3)
check("the bar ends with blackbird", b.bar.proc.returncode == 0)
b.emit("hearing", text="x"); b.emit("level", value=0.1)
check("without it, the window is used", not b.quiet())
os.environ["BLACKBIRD_BAR"] = "off"; check("it can be off", not W.Bar(b).start())

# ---- the talk key's socket: blackbird has it, and gives it back
heard = []; path = live_dir / "talk.sock"
old = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM); old.bind(str(path))  # the app's
keys = sd.TalkSocket(lambda: heard.append("down"), lambda: heard.append("up"), lambda: heard.append("window"))
helper = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
for word in ("down", "up", "window"): helper.sendto(word.encode(), str(path))
check("the key comes to blackbird, not to the app's window", until(lambda: heard == ["down", "up", "window"]), heard)
keys.close(); check("afterwards the app takes it back", not path.exists())

# ---- the real one, without a screen
if shutil.which("swiftc"):
    binary, picture = sd.swift_binary(HOME / "blackbird-bar.swift", HOME / "blackbird-bar"), Path(TEMP) / "bar.png"
    import subprocess
    subprocess.run([str(binary), "--picture", str(picture)], input='{"lamp":"instant","text":"Open YouTube"}\n{"lamp":"Haiku","text":"Close it?","buttons":["Yes","No"]}\n', text=True, timeout=20)
    check("the bar builds and draws", picture.exists() and picture.stat().st_size > 5000)
    import AppKit
    if subprocess.run([str(binary), "--glow", str(picture)], input="{}\n", text=True, capture_output=True, timeout=20).returncode == 0:  # (1: no graphics chip)
        def drawn(**look):
            """How much of the picture is not the ground any more, and how light and how colourful that is."""
            subprocess.run([str(binary), "--glow", str(picture)], input=json.dumps({"side": 120, "t": 40.0} | look) + "\n", text=True, capture_output=True, timeout=20)
            page = AppKit.NSBitmapImageRep.imageRepWithData_(AppKit.NSData.dataWithContentsOfFile_(str(picture)))
            data, row, step = bytes(page.bitmapData()[:page.bytesPerRow() * 120]), page.bytesPerRow(), page.bitsPerPixel() // 8
            dots = [data[y * row + x * step:][:3] for y in range(120) for x in range(120)]; ground = 15 if look.get("dark", True) else 247
            there = [d for d in dots if max(abs(c - ground) for c in d) > 12]
            return len(there) / 14400, sum(map(sum, there)) / 3 / max(1, len(there)), [sum(d[c] for d in there) / max(1, len(there)) for c in range(3)]
        def edge(**look):
            """How many dots are on the outermost lines, at several moments."""
            lines = "\n".join(json.dumps({"side": 120, "t": 13.0 * n + 3} | look) for n in range(6)) + "\n"
            subprocess.run([str(binary), "--glow", str(picture)], input=lines, text=True, capture_output=True, timeout=20)
            page = AppKit.NSBitmapImageRep.imageRepWithData_(AppKit.NSData.dataWithContentsOfFile_(str(picture)))
            data, row, step = bytes(page.bitmapData()[:page.bytesPerRow() * 120]), page.bytesPerRow(), page.bitsPerPixel() // 8
            return sum(data[y * row + x * step] > 30 for y in range(120) for x in range(720) if y in (0, 119) or x % 120 in (0, 119))
        def moves(**look):
            """How different the same dots look while you speak and while you do not, at three moments."""
            lines = "\n".join(json.dumps({"side": 120, "t": 13.0 * n + 3, "work": 0.0, "whole": True, "says": says} | look) for n in range(3) for says in ([0.0] * 20, [0.0] * 8 + [0.7] * 12)) + "\n"
            subprocess.run([str(binary), "--glow", str(picture)], input=lines, text=True, capture_output=True, timeout=20)
            page = AppKit.NSBitmapImageRep.imageRepWithData_(AppKit.NSData.dataWithContentsOfFile_(str(picture)))
            data, row, step = bytes(page.bitmapData()[:page.bytesPerRow() * 120]), page.bytesPerRow(), page.bitsPerPixel() // 8
            block = lambda x, y: sum(data[(y + j) * row + (x + i) * step] for j in range(6) for i in range(6)) / 36
            return round(sum(abs(block(n * 240 + x, y) - block(n * 240 + 120 + x, y)) for n in range(3) for x in range(0, 120, 6) for y in range(0, 120, 6)) / 1200, 2)
        for shape in W.CHOICES["glow_shape"]:
            full, light, _ = drawn(shape=shape); check(f"{shape}: fine dots, with room between them", 0.04 < full < 0.75 and light > 25, (full, light))
            full, light, _ = drawn(shape=shape, dark=False); check("... dark ones on something light", full > 0.03 and light < 235, (full, light))
            check("... and once it has dissolved, nothing", drawn(shape=shape, gone=1.0)[0] < 0.001)
            sum_of = lambda **look: (lambda full, light, _: full * (light - 15))(*drawn(shape=shape, work=0.0, **look))
            calm, loud, was, still = sum_of(says=[0.0] * 20), sum_of(says=[0.0] * 14 + [0.9] * 6), sum_of(says=[0.9] * 6 + [0.0] * 40), sum_of(says=[0.0] * 14 + [0.9] * 6, still=True)
            check("... it swells while you speak, within 0.3 s, and settles again", loud > calm * 1.2 and was < calm * 1.12, (calm, loud, was))
            check("... less if you want less motion", still < (calm + loud) / 2, (calm, loud, still))
            works = lambda says, **look: sum_of(says=says, glow="work", **look)
            check("... it swells as well while it works", works([0.0] * 14 + [0.9] * 6) > works([0.0] * 20) * 1.15)
            moved = {motion: moves(shape=shape, motion=motion) for motion in W.CHOICES["glow_motion"]}
            check("... further, the stronger you want it", moved["gentle"] * 1.1 < moved["lively"] and moved["lively"] * 1.1 < moved["strong"], moved)
            check("... never as far as the end of its room", not edge(shape=shape, work=1.0, whole=True, motion="strong", says=[1.0] * 30))
        def begins(pause, motion):
            """How much of your voice shows when you go on after such a pause."""
            line = json.dumps({"side": 60, "motion": motion, "says": [0.6] * 2 + [0.0] * pause + [0.6] * 4}) + "\n"
            return json.loads(subprocess.run([str(binary), "--glow", str(picture)], input=line, text=True, capture_output=True, timeout=20).stdout)["voice"]
        went = {motion: (begins(20, motion), begins(7, motion)) for motion in W.CHOICES["glow_motion"]}
        check("you begin again after a pause: it shows more than a word in between", all(went[m][0] > went[m][1] * 1.07 for m in ("lively", "strong")) and abs(went["gentle"][0] - went["gentle"][1]) < 0.03, went)
        check("a quiet word shows more, the stronger you want it", went["gentle"][0] < went["lively"][0] < went["strong"][0], went)
        tints = {color: [round(v) for v in drawn(shape="veil", color=color)[2]] for color in W.CHOICES["glow_color"]}
        check("each color is one of its own", len({tuple(v) for v in tints.values()}) == 6 and tints["dawn"][0] > tints["dawn"][2] and tints["lagoon"][2] > tints["lagoon"][0], tints)
shutil.rmtree(TEMP, ignore_errors=True)
print(f"\n{ok} ok, {fail} wrong")
sys.exit(bool(fail))
