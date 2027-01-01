"""A paragraph done step by step while you say it, and what OpenAI's Skydive video asks for besides (2026-12-24): moves called out, "faster",
playing on, drawing along with what you say, hanging up, writing on the screen. No microphone, no Haiku, nothing on your screen."""
import importlib.util, json, os, re, shutil, subprocess, sys, tempfile, threading, time, types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEMP = Path(tempfile.mkdtemp(prefix="skt", dir="/tmp"))
os.environ["BLACKBIRD_PEN"] = "off"
sys.argv = ["blackbird.py"]
spec = importlib.util.spec_from_file_location("blackbird", str(ROOT / "blackbird.py"))
sd = importlib.util.module_from_spec(spec); spec.loader.exec_module(sd)
sd.LIVE_DIR = TEMP
P = sd.PEN
P._screen = lambda: (1470.0, 956.0)
front = types.SimpleNamespace(app="Google Chrome", title="Inbox", pid=77, id=1, bundle="")
sd.in_front = lambda: (front.app, front.title)
sd.may_control = lambda: True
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


# ---- how a paragraph is cut
def cut(text, going_on=False): return [(p.kind, p.text) for p in sd.spoken_parts(text, going_on)]
for text, want in [
    ("Open YouTube. Search for lofi beats. Then open a new tab.", ["fast", "fast", "fast"]),
    ("Open Notes and write a shopping list with milk and eggs. Then open Calculator.", ["fast", "model", "fast"]),
    ("Type hello Sam, I will be late today. Then press enter.", None),
    ("Draw a snowman with a red hat. Make it big.", ["model", "model"]),
    ("Click on the upload button. In the top right.", ["model"]),
    ("left, down, left, up", ["fast"] * 4),
    ("Left. Down. Left. Up. Left.", ["fast"] * 5),
]:
    got = cut(text)
    check(f"parts: {text[:46]}", [k for k, _ in got] == want if want else got and got[0][0] == "type", got)
check("the parts keep their words", [t for _, t in cut("Open YouTube. Search for lofi beats.")] == ["Open YouTube", "Search for lofi beats"], cut("Open YouTube. Search for lofi beats."))
for said, want in [("type hello Sam", ("hello Sam", "")), ("type hello Sam and press enter", ("hello Sam", "enter")), ("Type. The weather is nice.", None), ("type and send I am late", None),
                   ("type I love cats hashtag cats", None)]:
    got = sd.typed_words(said, False)
    check(f"typed: {said}", got == want if want else got[0] and not got[0].lower().startswith("type"), got)
check("“type and send” sends it", sd.typed_words("type and send I am late", False)[1].startswith("send"), sd.typed_words("type and send I am late", False))
check("a hashtag is written as one", "#cats" in sd.typed_words("type I love cats hashtag cats", False)[0], sd.typed_words("type I love cats hashtag cats", False))

# ---- parts go while you talk on
gone, jobs = [], []
class Job(sd.Typing): pass
def begin(going_on): jobs.append(sd.Typing(going_on)); return jobs[-1]
c = sd.Clauses(lambda text, whole, first: gone.append(text), typing=begin)
c.begin()
for so_far in ["Open", "Open YouTube", "Open YouTube. Search", "Open YouTube. Search for", "Open YouTube. Search for lofi beats", "Open YouTube. Search for lofi beats. Then open a new tab"]:
    c.partial(so_far); c.partial(so_far)
    if so_far == "Open YouTube. Search for": check("the first is under way before you have finished the second", gone == ["Open YouTube"], gone)
check("the second while you say the third", gone == ["Open YouTube", "Search for lofi beats"], gone)
c.final("Open YouTube. Search for lofi beats. Then open a new tab."); check("the last one at the end, each once", [g.lower() for g in gone[:2]] == ["open youtube", "search for lofi beats"] and len(gone) == 3 and "new tab" in gone[2], gone)
gone.clear(); c.begin()
for so_far in ["Left.", "Left. Down.", "Left. Down. Left.", "Left. Down. Left. Up."]: c.partial(so_far); c.partial(so_far)
check("moves go one by one", gone == ["left", "down", "left"], gone); c.final("Left. Down. Left. Up."); check("... and the last at the end", gone == ["left", "down", "left", "up"], gone)
gone.clear(); c.begin()
words = "type dear team we will meet on Monday at nine in the big room please bring the plan".split()
for n in range(2, len(words) + 1): c.partial(" ".join(words[:n])); c.partial(" ".join(words[:n]))
check("dictated text is typed while you say it", jobs and jobs[-1].text.startswith("dear team we will meet on Monday") and not jobs[-1].done, jobs[-1].text if jobs else None)
c.final(" ".join(words)); check("... and complete at the end", jobs[-1].text.endswith("bring the plan") and jobs[-1].done, jobs[-1].text)

# ---- moves are arrow keys
sd._front_app = lambda: front.app.lower()  # (whatever is in front on this Mac now)
def labels(text): return [s.label for s in sd.plan(text) or []]
check("“left” is the arrow key", labels("left") == ["press left"], labels("left"))
check("“down left up”", labels("down left up") == ["press down", "press left", "press up"], labels("down left up"))
check("“move right”", labels("move right, right") == ["press right", "press right"], labels("move right, right"))
check("“go down” and “scroll up” still scroll", labels("go down")[0].startswith("scroll down") and labels("scroll up")[0].startswith("scroll up"))
sd.MOVED["at"] = -1e9; check("“right” alone is just a word", labels("right") == [], labels("right"))
front.title = "2048 Game"; check("... but a move in a game", labels("right") == ["press right"], labels("right")); front.title = "Inbox"
sd.MOVED["at"] = time.monotonic(); check("... and after another move", labels("right") == ["press right"]); sd.MOVED["at"] = -1e9
check("“on the left” is none", sd._called_out("on the left") == [] and sd._called_out("left side") == [])

sd.MOVED["at"] = time.monotonic()
check("“Done.” and “Pop.” are down and up while moves are called out", labels("Done.") == ["press down"] and [t for _, t in cut("Left. Pop. Done.")] == ["left", "up", "down"], (labels("Done."), cut("Left. Pop. Done.")))
sd.MOVED["at"] = -1e9; check("... and are words otherwise", labels("Done.") == [] and labels("pop") == [], labels("Done."))
told = sd.told_parts("So Blackbird works because of three things. First there is speed. For that the model has to be fast, then the network. Right?")
check("what you explain is cut into sentences", [t.text for t in told] == ["So Blackbird works because of three things.", "First there is speed.", "For that the model has to be fast, then the network.", "Right?"], [t.text for t in told])
gone.clear(); c = sd.Clauses(lambda text, whole, first: gone.append(text), typing=begin, telling=lambda: True); c.begin()
for so_far in ["So it works because of three things.", "So it works because of three things. First there is", "So it works because of three things. First there is speed. Then open"]: c.partial(so_far); c.partial(so_far)
check("... and each goes when the next begins", gone == ["So it works because of three things.", "First there is speed."], gone)

# ---- the queue: faster, playing on, along, hanging up
class Printer:
    lines = []
    def line(self, text): self.lines.append(text)
    def live(self, text): pass
    def clear(self): pass
    def only_log(self, text): pass
class Mind:
    acted = stalled = False; trace = {}
    def interrupt(self): stopped.set()
    def renew(self): pass
    def drop_prefetch(self): pass
    def prefetch(self, *a, **k): ahead.append(a[0])
asked, ahead, stopped, slow = [], [], threading.Event(), {"on": False}
def handle(text, out=print, note="", fast=True):
    asked.append((text, note, fast)); stopped.clear()
    if slow["on"]: stopped.wait(5)
handle.ask = lambda text, out=print, note="": handle(text, out, note, False)
handle.compose = lambda text, extra="": text
sd.request_stop = lambda: None
sd.hold_blender = lambda: None
live = sd.Live(handle, Mind(), Printer())
def say(text, first=True): live.submit(text, heard=True, first=first)
def idle(): return until(lambda: not live.busy())
slow["on"] = True
say("now play the game yourself"); until(lambda: asked)
say("go faster"); check("“go faster” cuts in and it goes on with the same thing", until(lambda: len(asked) == 2) and asked[1][0] == "now play the game yourself" and "'go faster'" in asked[1][1], asked)
say("even faster"); check("... and again", until(lambda: len(asked) == 3) and asked[2][0] == "now play the game yourself" and "'even faster'" in asked[2][1], asked[2:])
say("as fast as you possibly can"); check("... as fast as it can", until(lambda: len(asked) == 4) and asked[3][0] == "now play the game yourself", asked[3:])
say("I think this is going really well for a first try"); time.sleep(0.1); check("a remark to somebody else leaves it alone", len(asked) == 4 and live.busy(), asked[4:])
say("close the window"); check("the next request ends it at once", until(lambda: len(asked) == 5) and asked[4][0] == "close the window" and "is over" in asked[4][1], asked[4:]); stopped.set(); idle()
asked.clear(); say("find me a good pasta recipe"); until(lambda: asked); say("open Notes"); time.sleep(0.1)
check("anything else waits its turn as before", len(asked) == 1 and len(live.waiting) == 1, asked); stopped.set(); until(lambda: len(asked) == 2); stopped.set(); idle()
check("“make it faster” with nothing running is a request of its own", not live.busy()); slow["on"] = False
# ... and without stopping it, when it can be told
class Told(Mind):
    left = ""; takes = True; heard = []
    def tell(self, text): self.heard.append(text); return self.takes
    def untold(self): left, self.left = self.left, ""; return left
was, live.haiku = live.haiku, Told(); mind = live.haiku; asked.clear(); slow["on"] = True; stopped.clear()
say("now play the game yourself"); until(lambda: asked); say("go faster"); time.sleep(.1)
check("“go faster” is told to the game that goes on: no stop, no second request", len(asked) == 1 and not stopped.is_set() and len(mind.heard) == 1 and "'go faster'" in mind.heard[0] and live.busy(), (asked, mind.heard))
mind.left = mind.heard[0]; slow["on"] = False; stopped.set()
check("... and asked, when the game had just ended", until(lambda: len(asked) == 2) and asked[1][0] == "now play the game yourself" and "'go faster'" in asked[1][1], asked); say("stop"); idle()
slow["on"] = True; asked.clear(); mind.takes = False; say("now play the game yourself"); until(lambda: asked); say("go faster")
check("... or done as before when it cannot be told", until(lambda: len(asked) == 2) and "'go faster'" in asked[1][1], asked); say("stop"); stopped.set(); idle()
slow["on"] = False; live.haiku = was; asked.clear()
# a line for the end, heard in two ways: Haiku chooses the word; heard alike: at once
for whisper, apple, quick in [("Add a line at the end that says see you at the lake.", "Add a line at the end that says see you at the cake", False), ("Add a line at the end that says see you at the lake.", "add a line at the end that says see you at the lake", True)]:
    asked.clear(); live.heard_twice = (whisper, apple); say(whisper.rstrip(".")); until(lambda: asked); idle(); live.heard_twice = ("", "")
    check(f"last line, Apple heard {apple[-4:]!r}: {'at once' if quick else 'Haiku, told of both'}", len(asked) == 1 and asked[0][2] == quick and (quick or "cake" in asked[0][1]), asked)
asked.clear()

for text, want in [("draw what we talk about, live", True), ("Draw a diagram of what I'm talking about while I explain it", True), ("take notes while I talk", True), ("draw a live graphic of what we are discussing", True),
                   ("write down everything I say", True), ("sketch this as I explain it", True), ("type what I say", False), ("draw a snowman", False), ("do you know what I'm talking about", False),
                   ("open notes and write a list", False), ("what I said was open the door", False), ("draw what I describe in Blender", False), ("show me the weather", False)]:
    check(f"along: {text}", sd.along(text) == want)
check("drawing along is not for Blender", not sd.wants_drawing("draw a picture of what we talk about") and not sd.for_opus(sd.PIECE + "then we draw a snowman with a hat") and sd.wants_drawing("draw a snowman"))
asked.clear(); say("draw what we talk about, live"); idle()
check("drawing along: a whiteboard opens at once, nothing to think about", len(asked) == 1 and asked[0][0] == "open excalidraw" and live.standing, asked)
say("so blackbird works because three things happen at the same time"); idle()
check("what you say then is for it", len(asked) == 2 and asked[1][0].startswith(sd.PIECE) and "three things" in asked[1][0] and "Standing instruction" in asked[1][1] and asked[1][2] is False, asked[1:])
slow["on"] = True; say("first of all there is the speed of the model"); until(lambda: len(asked) == 3); say("then the network"); say("and open the client as well")
time.sleep(0.05); check("nothing you say is taken for a command meanwhile", len(asked) == 3, asked[3:]); stopped.set()
check("what you said while it was drawing comes in one piece", until(lambda: len(asked) == 4) and "the network" in asked[3][0] and "open the client" in asked[3][0], asked[3:]); stopped.set(); idle(); slow["on"] = False
live.think_ahead("this is the last part"); time.sleep(0.05); check("no head start on what is only told", ahead == [], ahead)
check("nor is it typed", live.begin_typing(False) is None and not live.dictates("and one more thing"))
asked.clear(); say("Stop drawing in Excalidraw now and close this"); idle()
check("“stop drawing … and close this”: over, and the rest is done", live.standing is None and len(asked) == 1 and "close this" in asked[0][0].lower(), (asked, live.standing))
say("open Safari"); idle(); check("after that everything is a command again", asked[-1][0] == "open Safari", asked)
n = len(asked); say("take notes while I talk"); idle(); check("notes: Haiku gets ready for them", len(asked) == n + 1 and "piece by piece" in asked[n][1], asked[n:]); say("stop"); check("“stop” ends it too", live.standing is None)
front.title = "Excalidraw Whiteboard"; n = len(asked); say("draw what we talk about, live"); idle(); check("with a whiteboard in front there is nothing to open", len(asked) == n and live.standing, asked[n:])
say("the client sends a request to the server"); idle(); check("... and what you say is drawn, that and nothing from before", len(asked) == n + 1 and asked[n][0].startswith(sd.PIECE) and "nothing from before" in asked[n][1], asked[n:]); say("stop"); front.title = "Inbox"
live.over_at = time.monotonic(); n = len(asked); say("Stop drawing now and open Safari"); idle(); check("“stop drawing now and open Safari”, when “stop” was heard first", len(asked) == n + 1 and asked[-1][0] == "open Safari", asked[n:])
say("draw what we talk about"); idle(); n = len(asked); say("So Blackbird works because of its speed"); idle(); check("its own name in what you tell is not an order", "Blackbird works" in asked[-1][0] and asked[-1][0].startswith(sd.PIECE), asked[n:])
n = len(asked); say("Blackbird, open Calculator"); idle(); check("“Blackbird, …” is one", asked[-1][0] == "open Calculator" and live.standing, asked[n:]); say("stop")
say("take notes while I talk"); idle(); live.standing["at"] -= 500; n = len(asked); say("open Safari"); idle(); check("so does a long silence", live.standing is None and asked[-1][0] == "open Safari", asked[n:])

hung = []
live.voice = types.SimpleNamespace(hang_up=lambda: hung.append(1), hush=lambda: None, ears=None, current="", say=lambda text: None)
n = len(asked)
for text in ("hang up", "okay, you can stop listening now", "bye"): say(text)
check("“hang up”, “stop listening”, “bye”: it stops listening", until(lambda: len(hung) == 3) and len(asked) == n, (hung, asked[n:]))
front.app = "FaceTime"; say("hang up"); idle(); check("in a call that is for the call", len(hung) == 3 and asked[-1][0] == "hang up", asked[n:]); front.app = "Google Chrome"
live.voice = None

# ---- 2026-12-24: what three reviewers and the first run of the video's tasks found
def flow(readings, final=None, telling=False):
    """What is handed over while you talk, and what in the end. Each reading comes once, as in real speech."""
    out, typing = [], []
    def begin(going_on): typing.append(sd.Typing(going_on)); return typing[-1]
    c = sd.Clauses(lambda text, whole, first: out.append(text), typing=begin, telling=lambda: telling); c.begin()
    for r in readings: c.partial(r)
    early = list(out); c.final(final or readings[-1])
    if c.timer: c.timer.cancel()
    return early, out, [(t.text, t.then) for t in typing]
def grow(text): w = text.split(); return [" ".join(w[:n]) for n in range(1, len(w))]
low = lambda xs: [x.lower() for x in xs]
_, all_, _ = flow(["Make it big. Click", "Make it big. Click on compose. Open", "Make it big, click on compose. Open Calculator,", "Make it big, click on compose. Open Calculator, then scroll"], "Make it big, click on compose. Open Calculator, then scroll down.")
check("a full stop that becomes a comma loses nothing", low(all_) == ["make it big", "click on compose", "open calculator", "scroll down"], all_)
_, all_, _ = flow(["Draw a snowman and make it big. Then open", "Draw a snowman and make it big. Then open Safari"], "Draw a snowman. And make it big. Then open Safari.")
check("... nor is it done twice", low(all_) == ["draw a snowman and make it big", "open safari"], all_)
_, all_, _ = flow(["Scroll down. Scroll down. Then", "Scroll down. Scroll down. Then go back"], "Scroll down. Then go back.")
check("... nor cut short when a repetition goes away", all_[-1] == "go back", all_)
for part, more, whole in [("Delete the first draft.", "Delete the first draft. When you", "Delete the first draft when you have sent the second one."), ("Send it.", "Send it. To", "Send it to Sam."),
                          ("Close the tab.", "Close the tab. With", "Close the tab with Gmail."), ("Delete the files.", "Delete the files. Shown in", "Delete the files shown in red."),
                          ("Delete the old files.", "Delete the old files. Show me the", "Delete the old files. Show me the list first.")]:
    early, all_, _ = flow([part, more], whole); check(f"a breath in “{whole}”", early == [] and len(all_) == 1, (early, all_))
for text, want in [("When the video ends then close the tab.", 1), ("If there is a popup then close it.", 1), ("Wait for the download to finish and then close the window.", 1), ("Once the download finishes then quit Chrome.", 1),
                   ("Write a reply to Rahul saying I accept. Then send it.", 1), ("Summarise this page. Then copy it. Then open Notes.", 2), ("Find the file named invoice. Move it to the desktop. Then open Safari.", 2),
                   ("Send the mail to Sam. Do not attach the file.", 1), ("Write a reply to Sam about the offer. Do not send it.", 1), ("Send a message to Rahul. Say I am coming at five.", 1),
                   ("Reply to Sam and type see you on Monday. Bring the plan. Then open Safari.", 2), ("Set a reminder for 5 p.m. call Mom.", 1), ("Search for. Cats.", 1),
                   ("Now play it yourself. You can probably do better than that.", 1), ("Draw a snowman. Go crazy with it. Then open Notes.", 2)]:
    _, all_, _ = flow(grow(text), text); check(f"{want} thing{'s' if want > 1 else ''}: {text[:64]}", len(all_) == want, all_)
early, all_, _ = flow(["Send the photo to Mom.", "Send the photo to Mom. Wait.", "Send the photo to Mom. Wait. Ask"], "Send the photo to Mom. Wait. Ask me first."); check("“Wait.” in time: nothing is sent", early == [] and not any("photo" in x for x in all_), all_)
_, all_, typed = flow(grow("Click on the search box. Type how to bake a cake and press enter. Then click on the first result."), "Click on the search box. Type how to bake a cake and press enter. Then click on the first result.")
check("“… and press enter” ends what you dictate", typed == [("how to bake a cake", "enter")] and low(all_) == ["click on the search box", "click on the first result"], (typed, all_))
text = "Type dear Sam. Please open the file and send it back. Thank you. Then press send."
_, all_, typed = flow(grow(text), text); check("a dictated sentence that begins like a command is text", typed[0][0] == "dear Sam. Please open the file and send it back. Thank you" and all_ == ["press send"], (typed, all_))
_, all_, typed = flow(["Type Sam, then press tab and type Sharma"], "Type Sam, then press tab and type Sharma."); check("filling a form", [t for t, _ in typed] == ["Sam", "Sharma"] and all_ == ["press tab"], (typed, all_))
_, all_, typed = flow(["Open WhatsApp. Search for Rahul and type hello and send it"], "Open WhatsApp. Search for Rahul and type hello and send it."); check("a message right after a search: Haiku sees first whose chat it is", typed == [] and any("hello" in x for x in all_), (typed, all_))
check("... also when written", not any(st.data == "Send" for st in sd.split_plan("open WhatsApp, search for Rahul and type hello and send it")[0]))
steps, _, rest = sd.split_plan("type the build is done. I will test it and close the window. Bye."); check("text you want typed stays text", len(steps) == 1 and not rest and steps[0].data[0] == "the build is done. I will test it and close the window. Bye", (steps, rest))
for said, want in [("type and send it", ("", "")), ("type can you check the numbers and send it", ("can you check the numbers", "send?")), ("type the hashtag is trending", ("the hashtag is trending", "")), ("type out of milk", ("out of milk", "")),
                   ("type if it fails press enter", ("if it fails press enter", "")), ("type hello press enter", ("hello", "enter"))]:
    check(f"typed: {said}", sd.typed_words(said) == want, sd.typed_words(said))
for text, want in [("make a list of what we discussed", False), ("start making a list of my expenses", False), ("take notes from this video", False), ("start drawing a house", False), ("start taking notes", True), ("draw what we are discussing", True)]:
    check(f"along: {text}", sd.along(text) == want)
for text, want in [("play the game yourself", True), ("keep scrolling", True), ("do it until I say stop", True), ("reply to the mail that I keep getting errors", False), ("find a do it yourself guide for shelves", False), ("find the lyrics of Forever Young", False)]:
    check(f"goes on until you want something else: {text}", bool(sd._GOES_ON.search(text)) == want)
for text, want in [("In the search box type cats and press enter", True), ("It's too loud, please bring it down a bit", True), ("The second email from the bottom, archive it please", True), ("White has a very strong position in the middle of the board now", False),
                   ("And that is how the knight gets to the other side of the board", False), ("If Luke wins at rock paper scissors, take a photo, without a countdown", True),
                   ("This is Luke on the left, photo label above his head. And this is Ryan on the right. Also give us a score of zero", True), ("When the timer ends, play a song", True),
                   ("And if he takes the knight here, he loses the queen in two moves", False), ("If you want to see more of this, subscribe to the channel", False), ("I also give my students this position as homework", False)]:
    check(f"asks for something: {text[:50]}", sd.asks_within(text) == want)
check("“search for 2048” searches", labels("search for 2048")[0].startswith("search"), labels("search for 2048"))
check("“move up” scrolls outside a game", labels("move up") != ["press up"], labels("move up"))
front.title = "2048 Game"; sd.LAST.update(reply="Shall I throw away this game?", at=time.monotonic()); check("“yep” to a question is no move", not labels("yep") or labels("yep") != ["press up"], labels("yep")); sd.LAST["reply"] = ""
check("“new game” in a game", labels("click on new game") == ["new game"] and labels("start a new game") == ["new game"], labels("click on new game"))
clicks = []; E1 = lambda name: types.SimpleNamespace(role="button", name=name, visible=True, enabled=True, center=(1, 1))
shown = iter([["New Game"], ["New Game"], ["Start New Game", "Cancel"]]); real = sd.D.snapshot; sd.D.snapshot = lambda *a, **k: types.SimpleNamespace(elements=[E1(n) for n in next(shown, [])])
class Hand:
    def click(self, *a, **k): clicks.append(a)
    def press_keys(self, keys): clicks.append(keys)
    def type_text(self, text): clicks.append(text)
real_actuator = type(sd.D).actuator; type(sd.D).actuator = property(lambda self: Hand())
sd._new_game(); check("... and its “Are you sure?”", len(clicks) == 2, clicks)
clicks.clear(); shown = iter([["New Game"], ["New Game"], *[["Start New Game", "Cancel"]] * 400]); sd._new_game(); check("... pressed once more when it is still there: it had only been opening", len(clicks) == 3, clicks)
clicks.clear(); shown = iter([["New Game", "Start New Game"]] * 400); sd._new_game(); check("... not when it is part of the page: the new game would be thrown away", len(clicks) == 2, clicks)
clicks.clear(); shown = iter([["New Game", "Yes", "No"]] * 400); sd._new_game(); check("... but not the “Yes” of a poll that was there before", len(clicks) == 1, clicks)
clicks.clear(); shown = iter([["New Game"], ["New Game"], ["Yes", "No"]]); sd._new_game(); check("... only one that comes up then", len(clicks) == 2, clicks)
clicks.clear(); shown = iter([["N or R New Game", "Start a new game with friends today or never"]] * 400); sd._new_game(); check("... and the button is found with its keys in front", len(clicks) == 1, clicks)
names = [["To", "Andrew Miller andrew@a.example", "Andrew Stone stone@b.example", "Send"]]; sd.D.snapshot = lambda *a, **k: types.SimpleNamespace(elements=[types.SimpleNamespace(**vars(E1(n)) | {"role": "textbox" if n in ("To", "Search", "Subject", "From", "Contact name") else "button"}, value="", focused=n in ("To", "Search", "Contact name"), box=(1, 1 + 30 * i, 300, 24)) for i, n in enumerate(names[0])])
check("“Andrew” typed, and two of them are offered: which?", len(sd._offered("type Andrew")) == 2, sd._offered("type Andrew"))
names[0] = ["To", "Subject", "André Lee", "André Park"]; check("... also with accents", len(sd._offered("type Andre")) == 2); names[0] = ["To", "Subject", "Sam Lee", "Sam Leeson"]; check("... and when one name begins the other", len(sd._offered("type Sam")) == 2)
names[0] = ["Search", "cats movie", "cats and dogs"]; t = time.monotonic(); check("... a search with suggestions is no such question, and costs no time", sd._offered("type cats") == [] and time.monotonic() - t < .1)
names[0] = ["To", "Subject", "Andrew Miller", "Send"]; check("... one alone is no question: take it", sd._offered('type "Andrew"') == ["Andrew Miller"] and "click it" in sd._which(["Andrew Miller"]) and "ask" not in sd._which(["Andrew Miller"]))
names[0] = ["To", "Subject", "Send"]; check("... nobody by that name", sd._offered("type Andrew") == [])
names[0] = ["From", "To", "Berlin Hbf", "Berlin Südkreuz"]; t = time.monotonic(); check("... a train to Berlin is no mail", sd._offered("type Berlin") == [] and time.monotonic() - t < .1)
names[0] = ["To", "Subject", "sam@example.com", "sam@example.com.au"]; t = time.monotonic(); check("... a whole address needs no choice", sd._offered("type sam@example.com") == [] and time.monotonic() - t < .1)
names[0] = ["Cats are great", "All about cats"]; check("... nor is a longer text", sd._offered("type cats are the best animals there are") == [] and sd._offered("press enter") == [])
offered = lambda *n, typed="type Andrew", stood=None: (names.__setitem__(0, ["To", "Subject", *n]), sd._offered(typed, stood))[1]
check("the short name itself is offered too", offered("Mom", "Mom Work", typed="type Mom") == ["Mom", "Mom Work"], offered("Mom", "Mom Work", typed="type Mom"))
check("“Sam” is Samantha too: which?", offered("Samantha Fox", "Sam Stone", typed="type Sam") == ["Samantha Fox", "Sam Stone"])
check("what offers to search or to add somebody is nobody", offered("Search contacts for Andrew", "Add Andrew as a new contact", "No results for Andrew", "From: Andrew Miller", "Hi Andrew, see you at noon.") == [], offered("Search contacts for Andrew", "Add Andrew as a new contact", "No results for Andrew", "From: Andrew Miller", "Hi Andrew, see you at noon."))
check("nor what was there before", offered("Andrew Miller", "Andrew Stone", stood=[("andrew miller", 1, 61)]) == ["Andrew Stone"], offered("Andrew Miller", "Andrew Stone", stood=[("andrew miller", 1, 61)]))
many = [f"Andrew {n}" for n in "Ames Bell Cole Dunn East Ford Gray Hart Iven".split()]; check("nine of them: that is unclear too, and it says so", len(offered(*many)) == 9 and "and 4 more" in sd._which(offered(*many)), sd._which(offered(*many)))
names[0] = ["Contact name", "Andrew Miller", "Andrew Stone"]; t = time.monotonic(); check("the name field of a form asks nothing and waits for nothing", sd._offered("type Andrew") == [] and time.monotonic() - t < .1)
check("which fields are for people", all(sd._FOR_PEOPLE.match(n) for n in ("To", "To recipients", "Cc", "Add guests", "Invite people", "Recipients", "Add people or groups")) and not any(sd._FOR_PEOPLE.match(n) for n in ("Search people", "Search contacts", "Guest name", "Number of guests", "Contact phone", "To date", "Total", "Find members")))
two = ["Andrew Miller andrew@a.example", "Andrew Stone stone@b.example"]
check("does the next step say which?", sd._chooses("click Andrew Stone", two) and sd._chooses("click on Andrew Stone", two) and not sd._chooses("click Andrew", two) and not sd._chooses("press enter", two) and sd._chooses("press enter", two[:1])
      and not sd._chooses("click Andrew Stone", two[:1]) and not sd._chooses("click Subject", two) and sd._chooses("click Mom", ["Mom", "Mom Work"]))
eyes_was, sd.EYES = sd.EYES, types.SimpleNamespace(cache={"text": '#4 combobox "Font"'}); check("“big comics and somewhere” where there are fonts", sd.fix_heard("Put big comics and somewhere in the email") == "Put big Comic Sans somewhere in the email", sd.fix_heard("Put big comics and somewhere in the email"))
sd.EYES = types.SimpleNamespace(cache={"text": "Amazon"}); check("... but not in what somebody tells", sd.fix_heard("Reply that he put the comics and in the box he found a letter") == "Reply that he put the comics and in the box he found a letter"); check("... but comics elsewhere", sd.fix_heard("look for the comics and in the cart put two") == "look for the comics and in the cart put two"); sd.EYES = eyes_was
check("expecting moves, Whisper hears them one by one", sd.expected_words() == sd._MOVES_LIKE and sd.moves_heard("Down. Down.", 0.4) == "Down." and sd.moves_heard("Bap.", 0.4) == "Up." and sd.moves_heard("Close the window.", 1.0) == "Close the window.", sd.moves_heard("Bap.", 0.4))
check("... a hint it repeats, a doubled word", sd.moves_heard("Left. Down. Left. Down. Left.", 1.4, "", 3) == "Left. Down. Left." and sd.moves_heard("Down. Duh.", 0.9) == "Down. Down." and sd.moves_heard("Mhm.", 0.4, "left down") == "Down.",
      (sd.moves_heard("Left. Down. Left. Down. Left.", 1.4, "", 3), sd.moves_heard("Down. Duh.", 0.9), sd.moves_heard("Mhm.", 0.4, "left down")))
check("... Whisper has the newest, Apple is still at the move before: none is made twice, none is lost", [sd.moves_heard("Left.", 0.9, "up right", 2), sd.moves_heard("Right.", 0.9, "right left", 2), sd.moves_heard("Left.", 0.9, "right", 2)] == ["Right. Left.", "Right. Left.", "Right. Left."],
      [sd.moves_heard("Left.", 0.9, "up right", 2), sd.moves_heard("Right.", 0.9, "right left", 2), sd.moves_heard("Left.", 0.9, "right", 2)])
check("... “up” and “left” with a breath between them, and of the two only “Left.” was read", [sd.moves_heard("Left.", 0.6, "", 2, "Up."), sd.moves_heard("Up. Left.", 0.6, "", 2, "Up."), sd.moves_heard("Left.", 0.6, "", 2, "")] == ["Up. Left.", "Up. Left.", "Left."],
      [sd.moves_heard("Left.", 0.6, "", 2, "Up."), sd.moves_heard("Up. Left.", 0.6, "", 2, "Up."), sd.moves_heard("Left.", 0.6, "", 2, "")])
check("... Cohere is less sure of a short one: it counts, a noise does not", sd.believable("Up.", -1.45, "", 0.3, -2.5) and not sd.believable("Up.", -1.45, "", 0.3) and not sd.believable("Up.", -2.6, "", 0.3, -2.5))
check("... “up” is asked for, only for a short word in a game", "?Up" in sd.expected_names(0.3) and "?Up" not in sd.expected_names(0.9), sd.expected_names(0.3))
check("... Apple's words do not replace them", sd.likelier("Up. Left. Down. Down. Right. Up.", "Left down down right", -0.07).startswith("Up.") and sd.believable("Up.", -0.8, "", 0.4) and not sd.believable("Close.", -0.8, "", 0.4))
sd.LATELY.clear(); heard = ("Add a line that says there should be another blackbird to underlying.", "Add a line that says there should be another blackbird to underline"); check("a word nobody said yet: Whisper's", sd.likelier(*heard, -.09) == heard[0])
sd.LATELY.extend((w, time.monotonic()) for w in "underline every blackbird in the documents".split()); check("... one you used a moment ago, and Apple heard it again: that one", sd.likelier(*heard, -.09).endswith("another blackbird to underline."), sd.likelier(*heard, -.09))
check("... not a mere ending, nor another word", sd.said_before("Open the document.", "Open the documents") == "Open the document." and sd.said_before("Make a list of undertakings there.", "Make a list of underline there") == "Make a list of undertakings there.")
sd.LATELY.extend((w, time.monotonic()) for w in "change the title message andrea underlying".split()); pairs = (("Type the plan keeps changing.", "Type the plan keeps change"), ("the plan keeps changing.", "the plan keeps change"), ("Message Andrew that I am late.", "Message Andrea that I am late"), ("Underline every Blackbird.", "Underlying every blackbird"), ("Type I like Blackbard.", "Type I like Blackbird"))
check("... nor another ending of the word, another name, or a command it knows already", all(sd.said_before(w, a) == w for w, a in pairs), [sd.said_before(*p) for p in pairs])
sd.LATELY.append(("blackbird", time.monotonic())); check("... but “bold every” takes any word, so there it is put right", sd.said_before("Bold every Blackbard.", "bold every blackbird") == "Bold every Blackbird.", sd.said_before("Bold every Blackbard.", "bold every blackbird")); sd.LATELY.clear()
early, all_, _ = flow(["Up. Left. Down"], "Up. Left. Down. Right."); check("... each is done as soon as the next has begun", low(early) == ["up", "left"] and low(all_) == ["up", "left", "down", "right"], (early, all_))
front.title = "Inbox"; sd.MOVED["at"] = -1e9
check("the subject of a mail", labels("make the subject Blackbird") == ["subject 'Blackbird'"] and labels("set the subject line to lunch on Friday") == ["subject 'Lunch on Friday'"] and labels("subject: hello") == ["subject 'Hello'"], labels("make the subject Blackbird"))
check("... but not how it should be", not any(sd._subject(t) for t in ("make the subject shorter", "make the subject more friendly", "make the subject a bit funnier", "write the subject in bold")))
front.title = "Chess club"; check("... and only in a mail", not labels("make the subject Blackbird"))
for said, line in (("Add a line at the end that says there should be another Blackbird to underline.", "There should be another Blackbird to underline."), ("Write a last line at the bottom of the email saying see you soon", "See you soon"), ("add a sentence to the end which reads: we are nearly done with it", "We are nearly done with it.")):
    check(f"a line at the end, word for word: {said!r}", labels(said) == [f"at the end: {line!r}"], labels(said))
check("... what Haiku has to word, or more than that, is left to it", not any(sd._last_line(t) for t in ("add a line at the end that says how excited we are", "add a line at the end that says something nice", "add a line at the end that says thank you and send it", "add a line at the end", "add a line at the end that says thanks", "add a line about the end that says hello")))
END = "add a line at the end that says "
yes = lambda t: bool(sd._YES_DO.fullmatch(sd.bare_command(t)))  # to "Shall I press Send?" (2026-12-24: "Yes, go ahead and send it" was not taken as one)
check("a yes in several words", all(yes(t) for t in ("Yes, go ahead and send it.", "yes go ahead and send it", "go ahead and press it", "Yes and send it now, please", "send it")) and not any(yes(t) for t in ("yes and add a line", "yes, go ahead and send it to Luke", "don't send it", "yes but not yet", "and")))
check("... nor what tells how to write it (review of 2026-12-24)", not any(sd._last_line(END + t) for t in ("to call me if anything changes", "best regards and my name", "today's date", "goodbye in French", "see you soon in bold", "see you soon with a smiley", "a bit about our team",
      "politely that we cannot come", "do you have time on Friday", "are you coming", "see you soon, please", "they should call me", "it", "the same", "iPhone sales are up", "our CEO is Mr. Smith", "we ate and then we went home", "I love you in French")), [t for t in ("goodbye in French",) if sd._last_line(END + t)])
for t in ("I will sign the contract tonight and send it", "I will sign it tonight and then send it", "I will fix the bug and close it", "please read the plan and bring your laptop", "see you soon and make it bold", "the shop is open from nine, then it closes at five", "our CEO is Mr. Smith", "please call Dr. Miller before noon", "see you soon. Can you also make the title bold?"):
    check(f"one request, for Haiku: “… that says {t}”", len(sd.split_clauses(END + t)) == 1 and not sd.split_plan(END + t)[0], (sd.split_clauses(END + t), [s.label for s in sd.split_plan(END + t)[0]]))
check("... a sentence of its own after it is a command of its own", [s.label for s in sd.split_plan(END + "we will meet again on Friday. Then open Safari")[0]] == ["at the end: 'We will meet again on Friday.'", "open Safari"] and sd.split_clauses(END + "the kids play the piano on Sunday") == [END + "the kids play the piano on Sunday"], [s.label for s in sd.split_plan(END + "we will meet again on Friday. Then open Safari")[0]])
check("... with an empty line before it only where the text has them", [sd.MAC._gap(t) for t in ("milk\neggs\nbread", "milk\neggs\n", "Hi Anna,\n\nthe plan is attached.", "", "  \n", "one line")] == ["\n", "", "\n\n", "", "", "\n"] and sd.MAC._gap("a\nb\n", False, False) == "\n" and sd.MAC._gap("a\nb", True) == "\n\n", [sd.MAC._gap(t) for t in ("milk\neggs\nbread", "milk\neggs\n", "", "one line")])
keep_mac, wrote = {k: getattr(sd.MAC, k) for k in ("keys_arrived", "writing_place", "gap_here")}, []; keep_paste, sd.paste_text = sd.paste_text, wrote.append; sd.MAC.keys_arrived = lambda *a: None
for place, gap, there in (("Message body", "\n\n", ["\n\nSee you soon"]), ("", "\n", ["\nSee you soon"]), ("", "", ["See you soon"]), (None, "", None)):
    clicks.clear(); wrote.clear(); sd.MAC.writing_place, sd.MAC.gap_here = lambda *a: place, lambda *a: gap
    try: sd._write_last("See you soon"); got = wrote + [k for k in clicks if isinstance(k, str)]
    except LookupError: got = None
    check(f"... below what stands there ({place!r}, {gap!r})", got == there and [k for k in clicks if not isinstance(k, str)] == ([["cmd", "down"]] if there else []), (got, clicks))
for k, f in keep_mac.items(): setattr(sd.MAC, k, f)
sd.paste_text = keep_paste; sd.TYPED["text"] = ""
was_typed, was_mac, letter = dict(sd.TYPED), (sd.MAC.keys_arrived, sd.MAC.before_cursor), ["."]; sd.MAC.keys_arrived, sd.MAC.before_cursor = lambda *a: None, lambda: letter[0]
for before, there, said, keys in (("It is really exciting.", ".", "Put a colon after that", [["backspace"], ":"]), ("Are you there.", ".", "add a question mark", [["backspace"], "?"]), ("It is exciting", "g", "put a colon", [":"]), ("And so on...", ".", "add a comma", [","]),
                                  ("It is exciting.", "5", "add a comma", [","]), ("It is exciting.", None, "add a comma", [","]), ("We start at 9 a.m.", ".", "put a comma after that", [","]), ("Paper etc.", ".", "add a comma", [","]), (".", ".", "put a dot", ["."]),
                                  ("The answer is no.", ".", "add an exclamation mark", [["backspace"], "!"]), ("The rating is 4.5.", ".", "add an exclamation mark", [["backspace"], "!"]), ("It is exciting.", ".", "put a full stop after that", []), ("It is exciting", "g", "put a full stop", ["."])):
    clicks.clear(); letter[0] = there; sd.TYPED.update(text=before, at=time.monotonic(), app="Notes"); got = sd.split_plan(said)[0]; got[0].run(); check(f"{before!r}, {there!r} before the cursor, {said!r}: {keys}", clicks == keys and len(got) == 1, (clicks, got))
sd.TYPED.update(was_typed); sd.MAC.keys_arrived, sd.MAC.before_cursor = was_mac
front.title = "Inbox"; field = types.SimpleNamespace(role="textbox", name="Subject", visible=True, enabled=True, center=(5, 5)); sd.D.snapshot = lambda *a, **k: types.SimpleNamespace(elements=[field])
clicks.clear(); keep = {n: getattr(sd.MAC, n) for n in ("in_text_field", "keyboard_at", "holds", "keys_arrived", "all_selected", "marked")}
sd.MAC.in_text_field, sd.MAC.keyboard_at, sd.MAC.holds, sd.MAC.keys_arrived, sd.MAC.all_selected, sd.MAC.marked = lambda: True, lambda x, y, name: True, lambda: "Blackbird", lambda *a: None, lambda *a: None, lambda: (None, "")
sd._fill_subject("Blackbird"); check("... filled in, then on to the message", clicks == [(5, 5), ["cmd", "a"], "Blackbird", ["tab"]], clicks)
clicks.clear(); there, stands = iter([False, False, True]), iter(["lackbird"] * 200); sd.MAC.keyboard_at = lambda x, y, name: (clicks.append("?"), next(there, True))[1]; sd.MAC.holds = lambda: next(stands) if clicks.count("Blackbird") < 2 else "Blackbird"
sd.D.snapshot = lambda *a, **k: (looked.append(1), types.SimpleNamespace(elements=[field]))[1]; looked = []
sd._fill_subject("Blackbird"); check("... looked for again then: it may have moved", len(looked) == 2, looked); clicks.clear(); there, stands = iter([False, False, True]), iter(["lackbird"] * 200)
sd._fill_subject("Blackbird"); check("... not before the keyboard is there, and once more when a letter is missing", clicks[:4] == [(5, 5), "?", "?", "?"] and [c for c in clicks if c != "?"] == [(5, 5), ["cmd", "a"], "Blackbird"] * 2 + [["tab"]], clicks)
[setattr(sd.MAC, n, f) for n, f in keep.items()]
keep = {n: getattr(sd.MAC, n) for n in ("app_element", "frame", "get", "_all_marked")}; sd.MAC._all_marked = lambda e: False; about = {"AXTitle": "Subject"}
sd.MAC.app_element, sd.MAC.frame, sd.MAC.get = lambda pid: "app", lambda e: (0, 0, 100, 24), lambda e, n: "field" if n == "AXFocusedUIElement" else about.get(n)
check("... also when it has moved up as the field above it lost the keyboard; another field there is not it", sd.MAC.keyboard_at(5, 36, "subject") is True and sd.MAC.keyboard_at(5, 36) is False
      and sd.MAC.keyboard_at(5, 12) is True and (about.update(AXTitle="To"), sd.MAC.keyboard_at(5, 36, "subject"))[1] is False)
check("... and never the mail itself, which stands there now", (about.update(AXTitle="", AXDescription="Message Body", AXRole="AXTextArea"), sd.MAC.keyboard_at(5, 12, "subject"))[1] is False and sd.MAC.keyboard_at(5, 12) is True)
about.update(AXRole="AXTextField", AXValue="Blackbird")
got = {t: sd.MAC.begins_there(t) for t in ("Blackbird", "blackbird  Launch", "Sky", "Another")}; check("does the field hold the beginning of it already?", got == {"Blackbird": True, "blackbird  Launch": True, "Sky": False, "Another": False}, got)
sd.MAC._all_marked = lambda e: True; about.update(AXValue="130"); check("... not when all of it is marked already: it is typed over anyway", sd.MAC.begins_there("130") is False); sd.MAC._all_marked = lambda e: False
about.update(AXValue="Hi"); few = sd.MAC.begins_there("Hi there"); about.update(AXValue=""); none = sd.MAC.begins_there("Hi there"); about.update(AXRole="AXTextArea", AXValue="Blackbird"); check("... not for two letters, an empty field, or a text of several lines", not (few or none or sd.MAC.begins_there("Blackbird")), (few, none))
[setattr(sd.MAC, n, f) for n, f in keep.items()]
keep = {n: getattr(sd.MAC, n) for n in ("begins_there", "keyboard_at", "select_all")}
def into(holds: bool, *steps, one: bool = True) -> list:
    """What goes to the keyboard, in one call or in one after another. holds: the field has the beginning of it already."""
    clicks.clear(); sd.CLICKED["at"] = -1e9; sd.MAC.begins_there, sd.MAC.keyboard_at, sd.MAC.select_all = lambda text: holds, lambda *a: True, lambda: clicks.append(["cmd", "a"])
    run = sd.Run()
    for step in steps: sd.run_step(step, run if one else sd.Run(), False)
    return [c for c in clicks if c != "field"]
field_ = sd.Step("click 'Subject'", lambda spot=None: clicks.append("field"), kind="click", data=("Subject", "left", False)); word = sd._type("Blackbird")
got = into(True, field_, word), into(True, field_, word, one=False), into(False, field_, word); check("typed into a field that holds it already: it stands there once, also when the click was a call of its own", got == ([["cmd", "a"], "Blackbird"], [["cmd", "a"], "Blackbird"], ["Blackbird"]), got)
got = into(True, word), into(True, field_, word, word); check("... where you only go on typing, as ever", got == (["Blackbird"], [["cmd", "a"], "Blackbird", "Blackbird"]), got)
[setattr(sd.MAC, n, f) for n, f in keep.items()]
type(sd.D).actuator = real_actuator; sd.D.snapshot = real
check("“open Excalibur”", sd.fix_heard("Open Excalibur.") == "Open Excalidraw." and sd.fix_heard("close this and open excaliber") == "close this and open Excalidraw" and sd.fix_heard("search for Excalibur") == "search for Excalibur", sd.fix_heard("Open Excalibur."))
check("a text Haiku made up does not go on with your next sentence", sd.in_own_words("write that I am late today", "I am late today") and not sd.in_own_words("write a haiku about rain", "Quiet morning light, new ideas take flight"))
keep_target, sd.D.target = sd.D.target, lambda: types.SimpleNamespace(app="Google Chrome", title="Inbox", pid=77)
sd.TYPED.update(text="hello Sam, see you on Monday.", at=time.monotonic(), app="Google Chrome")
check("what is said about the text is not typed into it", sd.dictation("Underline every Blackbird in the email") is None and sd.dictation("Use the word Blackbird in the haiku") is None and sd.dictation("I will bring the plan with me") is not None, sd.dictation("Underline every Blackbird in the email"))
front.title = "Claude"; check("... what you dictate to Claude is", sd.dictation("Use the word company in the title too") is not None); front.title = "Inbox"; sd.TYPED["text"] = ""; sd.D.target = keep_target

slow["on"] = True; asked.clear(); say("now play the game yourself"); until(lambda: asked); say("You can probably do better than that"); time.sleep(0.05); check("a remark about it changes nothing", len(asked) == 1 and not live.waiting, (asked, list(live.waiting)))
with live.cv: live.waiting.append(("open Notes", "", True))
say("go faster"); check("“go faster” does not wait behind something else", until(lambda: len(asked) == 2) and asked[1][0] == "now play the game yourself" and len(live.waiting) == 1, asked); say("stop"); stopped.set(); idle(); slow["on"] = False
asked.clear(); live.submit("make it big", heard=True, part_of="Click on compose. Make it big", first=False); idle(); check("Haiku hears what is done already", "Click on compose" in asked[0][1] and "none of it again" in asked[0][1], asked)
began, ended, spoken = [], [], []; live.on_begin = lambda *w: began.append(w); live.on_end = lambda *w: ended.append(w[0] if w else None)
live.voice = types.SimpleNamespace(hang_up=lambda: None, hush=lambda: None, ears=None, current="", say=spoken.append)
asked.clear(); say("Press and"); check("“press and” is probably “press send”: it asks", ended == ["Shall I press Send?"] == spoken and asked == [], (ended, asked)); say("Yes, send it"); idle(); check("... and a yes sends it", [a[0] for a in asked] == ["send it"], asked)
asked.clear(); say("Press and"); say("no"); idle(); check("... a no does not", asked == [], asked)
def fails(text, out=print, note="", fast=True): asked.append((text, note, fast)); time.sleep(0.05); return "This is not saved. Close it?" if "close" in text else None
fails.ask, fails.compose = fails, handle.compose; live.handle, keep_handle = fails, live.handle
spoken.clear(); say("close this window for me"); say("open Notes", first=False); idle(); check("a question in the middle of a paragraph is asked aloud", spoken == ["This is not saved. Close it?"], spoken)
live.handle = keep_handle; live.voice = None; live.on_begin = live.on_end = lambda *w: None; live.asked_at = 0.0; sd.LAST.update(reply="", at=-1e9)

v = object.__new__(sd.Voice); v.live = types.SimpleNamespace(busy=lambda: True, standing=None, taking=None, stop=lambda: stops.append(1)); v.speaking, v.printer, stops = False, Printer(), []
v.clauses = types.SimpleNamespace(typing=None); v.ears = object.__new__(sd.WhisperEars); v.ears.ready, v.ears.words = True, None
check("“then stop” … “the music” stops nothing", not v._stop_said("Write a list. Then stop") and not v._stop_said("Then open Spotify. Then stop the music") and stops == [], stops); check("“stop” alone does, at once", v._stop_said("Stop.") and stops == [1])

screen = {"text": ""}
class Keys:
    def press_keys(self, keys): screen["text"] = screen["text"][:-1] if keys == ["backspace"] else screen["text"]
    def type_text(self, text): screen["text"] += text
real_actuator = type(sd.D).actuator; type(sd.D).actuator = property(lambda self: Keys()); keep_target, sd.D.target = sd.D.target, lambda: front; keep, sd.MAC.in_text_field = sd.MAC.in_text_field, lambda: True
words = "hello Sam I will be late today because the train is not going so please start without me and I will join you there".split()
keep_before, sd.before_input = sd.before_input, lambda step: None
job = live.begin_typing(False)
for n in range(3, len(words)): job.update(" ".join(words[:n]).replace("Sam I", "Sam, I") if n > 13 else " ".join(words[:n])); time.sleep(0.004)
check("a comma far back does not hold up the typing", until(lambda: "join you" in screen["text"]), screen["text"]); job.update(" ".join(words).replace("Sam I", "Sam, I"), done=True); idle(); check("... and every word is there once", screen["text"].replace(",", "") == " ".join(words), screen["text"])
keep_mac, long = (sd.MAC.stands_there, sd.MAC.keys_arrived), "hello Andru it has been a while since we caught up and I would love to show you something new that we are working on"; sd.MAC.keys_arrived = lambda *a: None
for others, end in (("", long.replace("Andru", "Andrew")), (" and what you wrote", long + " and what you wrote")):  # a name heard better at the end
    screen["text"] = ""; sd.MAC.stands_there = lambda text: screen["text"].endswith(text); job = live.begin_typing(False); job.update(long); until(lambda: screen["text"] == long); screen["text"] += others
    job.update(long.replace("Andru", "Andrew"), done=True); idle(); check("a name heard better at the end is put right, however far back" if not others else "... not where something else stands before the cursor, and what stands there is remembered", screen["text"] == end and sd.TYPED["text"] == (long if others else end), (screen["text"], sd.TYPED["text"]))
sd.MAC.stands_there, sd.MAC.keys_arrived = keep_mac
type(sd.D).actuator = real_actuator; sd.D.target = keep_target; sd.MAC.in_text_field = keep; sd.TYPED["text"] = ""; sd.before_input = keep_before

# ---- the same click asked for twice
asked.clear(); sd.plan("click on send"); say("click on the blue button"); idle(); say("click on the blue button"); idle()
check("the same click again: Haiku looks, instead of the same thing again", len(asked) == 2 and asked[1][2] is False and "Look at the screen" in asked[1][1] or not live.last_click[0], asked)

# ---- the cross
E = lambda role, name, x, y: types.SimpleNamespace(role=role, name=name, visible=True, enabled=True, value="", bounds=(x, y, 20, 20), box=(x, y, 20, 20), center=(x + 10, y + 10))
try:
    one = sd._the_cross([E("button", "Close", 800, 300), E("button", "Send", 700, 500)])
    check("the cross: the one close button of the page", "Close" in str(getattr(one, "name", one)), one)
except Exception as exc:
    check("the cross: the one close button of the page", False, repr(exc))
try:
    sd._the_cross([E("button", "Close", 800, 300), E("button", "Dismiss", 700, 500)]); check("two of them: Haiku chooses", False)
except LookupError:
    check("two of them: Haiku chooses", True)
check("sound: a yes or a no, quickly", isinstance(sd.sound_playing(), bool)); t = time.monotonic(); sd.sound_playing(); check(f"... in {(time.monotonic() - t) * 1000:.0f} ms", time.monotonic() - t < 0.05)

class Core:
    """A pretend Core Audio: devices with their name, way in, source and terminal; programs that play, and where to."""
    def __init__(self, devices, programs, default=1): self.d, self.p, self.default = devices, programs, default
    def one(self, thing, name, scope=b"glob"):
        n = lambda code: int.from_bytes(code, "big")
        if name == b"dOut": return self.default
        if name == b"piro": return 1
        if name == b"ppid": return thing
        if name == b"tran": return n(self.d[thing].get("tran", b"bltn"))
        if name == b"ssrc": return n(self.d[thing].get("ssrc", b"\0"))
        return self.d[thing - 1000].get("term", 0) if name == b"term" else 0
    def many(self, thing, name, scope=b"glob"):
        return {b"prs#": lambda: list(self.p), b"pdv#": lambda: self.p[thing], b"agrp": lambda: self.d[thing].get("parts", []), b"stm#": lambda: [thing + 1000]}[name]()
    def name(self, thing): return self.d[thing].get("name", "")
jack, inside = {"name": "External Headphones", "ssrc": b"hdpn", "term": 0x302}, {"name": "MacBook Air Speakers", "ssrc": b"ispk", "term": 0x301}
blue = lambda name: {"name": name, "tran": b"blue"}
for what, device, want in [("the jack", jack, True), ("the Mac's own speakers", inside, False), ("a USB headset", {"name": "Plantronics C320", "tran": b"usb ", "term": 0x402}, True), ("USB speakers", {"name": "Audioengine A2", "tran": b"usb ", "term": 0x301}, False),
                           ("a television", {"name": "LG TV", "tran": b"hdmi"}, False), *[(n, blue(n), True) for n in ("AirPods Pro", "WH-1000XM5", "Bose QC45", "Beats Studio Pro", "MOMENTUM 4", "JBL TUNE 770NC", "Nothing Ear (2)", "Soundcore Life Q30")],
                           *[(n, blue(n), False) for n in ("JBL Flip 5", "SoundLink Mini II", "Sonos Roam", "HomePod", "Beats Pill+", "Echo Dot", "MEGABOOM 3", "My Car", "")]]:
    check(f"in your ears only: {what or 'without a name'}", sd.in_your_ears(Core({1: device}, {}), 1) == want)
both = {1: jack, 2: inside, 3: {"name": "Multi-Output Device", "tran": b"grup", "parts": [1, 2]}, 4: {"name": "Two headsets", "tran": b"grup", "parts": [1]}, 5: {"name": "Empty", "tran": b"grup"}}
check("two outputs at once: heard when one is a speaker", not sd.in_your_ears(Core(both, {}), 3) and sd.in_your_ears(Core(both, {}), 4) and not sd.in_your_ears(Core(both, {}), 5))
check("a program that plays to its own device: that one counts", sd.sound_heard(Core(both, {77: [2]}, 1), set()) and not sd.sound_heard(Core(both, {77: [1]}, 2), set()))
check("... none told: the Mac's output", not sd.sound_heard(Core(both, {77: []}, 1), set()) and sd.sound_heard(Core(both, {77: []}, 2), set()))
check("... blackbird's own voice is not counted, nor silence", not sd.sound_heard(Core(both, {77: [2]}), {77}) and not sd.sound_heard(Core(both, {}), set()))

def someone(remarks, submit, acted=-1e9):
    me = types.SimpleNamespace(remarks=remarks, told_at=-1e9, PERHAPS=sd.Voice.PERHAPS, RATHER=sd.Voice.RATHER, printer=types.SimpleNamespace(line=lambda t: None),
                               live=types.SimpleNamespace(standing=None, acted_at=acted, expects_answer=lambda: False, submit=submit, think_ahead=lambda c, aloud: submit(c, aloud=aloud)))
    me._over_sound, me._faint = types.MethodType(sd.Voice._over_sound, me), lambda clause, count=True: ""  # (test_quiet.py)
    me._small_talk = lambda clause: ""  # (test_box.py)
    return me


def heard(text, remarks=0, sound=True):
    """What reaches Live of this, cut as it is when you speak, while a loudspeaker plays; and the notes that go along."""
    got, me = [], someone([time.monotonic()] * remarks, lambda c, **k: got.append((c, k["aloud"])))
    was, front, sd.sound_playing, sd.in_front = sd.sound_playing, sd.in_front, lambda: sound, lambda: ("Google Chrome", "YouTube")
    parts = []; c = sd.Clauses(lambda x, whole, first: parts.append((x, whole)))
    try:
        c.final(text)
        if c.timer: c.timer.cancel(); parts.append((c.held, c.held))
        for x, whole in parts: sd.Voice._hand_on(me, x, whole, True)
    finally: sd.sound_playing, sd.in_front = was, front
    return len(got) == len(parts), len(got), [n for _, n in got if n]
for text in ["This is Luke on the left and Ryan on the right. Take a photo.", "This is Luke on the left. Also can you give us a score of zero?", "This is Luke on the left, and also give us a score of zero.", "This is Luke on the left. Also change the score to zero.",
             "If Luke wins at rock paper scissors, give him a point on the screen.", "If this song ends, stop the music right away.", "If you see that Luke wins, take a photo without a countdown.", "Hey, if Luke wins the next round, take a photo.", "If anyone rings the bell, let me know right away.",
             "When the download is done, open the file", "The one on the left is Luke. Put his name in red.", "Click the link in the description of this video", "like this video",
             "Someone is at the door, pause the video for a minute.", "The volume is too much, reduce it.", "My hands are full, so could you scroll down a bit?", "This song is really annoying. Can you skip to the next one?", "If the video gets to the end, start the next one.",
             "Blackbird, hit the like button on this video please.", "Blackbird, open YouTube and subscribe to the channel Veritasium.", "Can you subscribe to this channel?", "Click on the subscribe button.", "Find the part where he says like and subscribe.",
             "Ryan won that one, so update the score.", "Perfect, now make the text a little bit bigger.", "My wife is asleep, so put the volume down to ten percent.", "Go ahead and click on the icon that looks like a gear.", "Go ahead and like this song.", "Go ahead and click the like button.", "Go ahead and give it a name like budget 2027.",
             "Make sure to give it a title like quarterly report.", "Make sure to turn on the bell sound for the timer.", "Text my brother that I will be home at eight.", "Rewind the video by about thirty seconds or so.", "Lower the brightness of the screen a little bit.", "Reduce the size of the picture on the right.",
             "Print two copies of the letter on the screen.", "Help me find a good laptop for my sister.", "I think you should close all of the other tabs.", "Maybe you could make the picture a little bit smaller.",
             "Close the popup that says subscribe for more.",
             "Get rid of the banner that says please subscribe to our newsletter.", "Tell Anna to like and subscribe to my channel.", "Copy the comment that says like and subscribe.", "Change the title to like and subscribe for more.",
             "Move the subscribe button next to the like button.", "Hey, Blackbird, hit the like button and subscribe.", "Hit the like button and subscribe, Blackbird.", "Press the bell icon next to the subscribe button.",
             "Show me how many subscribers this channel has.", "Click on the bell to see my notifications.", "Put a text on the screen that says like and subscribe."]:
    check(f"you, in the middle of a video that talks: {text[:60]}", heard(text, 3)[0], heard(text, 3))
check("a remark before a request may be left out, the request never is", heard("The music is far too loud for me. Turn it down.", 3)[1] >= 1 and heard("The music is far too loud for me. Turn it down.", 0)[0])
for text in ["This is a great opening and I play it a lot in my own games.", "The knight is pinned. Also keep in mind that the king is weak.", "If White takes the pawn, move the king to the corner.", "Once the onions are soft, add the garlic and the spices.", "White has a very strong position in the middle of the board now"]:
    check(f"a video that talks on and on: {text[:60]}", heard(text, 3)[1] == 0, heard(text, 3))
    check("... said once, it may be you: Haiku decides", heard(text, 0)[1] == 1 and "Sound is playing" in heard(text, 0)[2][0], heard(text, 0))
    check("... and with no sound it is you", heard(text, 3, sound=False) == (True, 1, []), heard(text, 3, sound=False))
for text in ["If this video helped you out, like and subscribe for more.", "If this is your first time here, hit subscribe and the bell.", "Hit the like button and subscribe to the channel", "Hit the like button and hit subscribe.", "So hit the like button, click subscribe, and turn on notifications.",
             "Like and subscribe.", "Smash that like button.", "Subscribe to my channel.", "Like, share and subscribe.", "Drop a like on the video if you enjoyed it.", "Click on the like button and click on the subscribe button.", "Click the bell so you never miss a video.", "And click the bell to get notified when I upload.", "If you haven't already, click the subscribe button.",
             "When you're done, hit the like button and subscribe.", "What are you waiting for, hit the subscribe button.", "Why don't you hit the subscribe button while you're here?", "Hit that subscribe button right now.",
             "Smash that like button and let me know what you think", "Don't forget to like, share and subscribe.", "Please hit the like button and subscribe, and I'll see you in the next one.", "Go ahead and subscribe to the channel."]:
    check(f"said to everybody who watches: {text[:60]}", heard(text)[1] == 0, heard(text))
for text in ["Make sure to like and subscribe. Click on the cross.", "Hit the like button and subscribe. Click on the first link in the description.", "Make sure to like and subscribe. Press the mute button.", "Don't forget to like and subscribe. Click pause."]:
    got = []; parts = []; c = sd.Clauses(lambda x, whole, first: parts.append((x, whole))); c.final(text); c.timer and (c.timer.cancel(), parts.append((c.held, text)))
    calls = [sd.from_the_video(x, whole) for x, whole in parts]; check(f"the call for likes is the video's, what comes after it is yours: {text[-40:]}", calls[0] and not calls[-1] and "subscribe" not in parts[-1][0], (parts, calls))
got = []; me = someone([time.monotonic() - 100] * 5, lambda c, **k: got.append(c))
sp, sd.sound_playing = sd.sound_playing, lambda: True; f, sd.in_front = sd.in_front, lambda: ("Google Chrome", "YouTube")
line = "White has a very strong position in the middle of the board now"
for _ in range(6): sd.Voice._think_ahead(me, line, line); sd.Voice._hand_on(me, line, line, True)
check("two go through, then the rest of the video is left out, also ahead of time", len(got) == 4 and len(me.remarks) == 6, (len(got), len(me.remarks)))
sd.Voice._hand_on(me, "Go to my mail", "Go to my mail", True); sd.Voice._hand_on(me, "The one from Anna about the trip to Italy next week", "Go to my mail. The one from Anna about the trip to Italy next week", False)
check("... not what you add to what you just asked for", got[-2:] == ["Go to my mail", "The one from Anna about the trip to Italy next week"], got)
got.clear(); me = someone([time.monotonic()] * 5, lambda c, **k: got.append((c, k["aloud"])), acted=time.monotonic() - 5); sd.Voice._hand_on(me, "The second paragraph has a typo in the first line", "", True)
check("... nor what you say about what it has just done", len(got) == 1 and "Sound is playing" in got[0][1], got)
got.clear(); me = someone([time.monotonic()] * 5, lambda c, **k: got.append((c, k["aloud"]))); sd.Voice._hand_on(me, "He looked at me and said nothing. Turn off the lights, he whispered.", "", True)
check("something in it asks: it goes, with a word of caution", len(got) == 1 and "part of a story" in got[0][1], got)
sd.sound_playing, sd.in_front = sp, f

# ---- the note goes along with the head start too, and a remark holds nothing up
sent, started_ = [], []
class Mind:
    acted = stalled = False; trace = None
    def prefetch(self, text, message, still=None): sent.append(message)
    def ask(self, *a, **k): pass
def handle(text, out, note=""): started_.append((text, note)); time.sleep(.5 if "remark" in text else 0)
handle.compose = lambda text, extra="": f"{extra}{text}"
quiet = types.SimpleNamespace(line=lambda t: None, live=lambda t: None, clear=lambda: None, only_log=lambda t: None)
live = sd.Live(handle, Mind(), quiet); live.ahead = token = object(); live._think_ahead("White has a strong position here", token, sd.Voice.PERHAPS)
check("the head start has the note", sent and sent[0].startswith(sd.Voice.PERHAPS), sent)
live.submit("a remark about the weather outside today", heard=True, aloud=sd.Voice.PERHAPS); time.sleep(.1); t = time.monotonic(); live.submit("scroll down", heard=True)
while len(started_) < 2 and time.monotonic() - t < 2: time.sleep(.005)
check("while Haiku thinks about a remark, what blackbird knows is done at once", [x[0] for x in started_][1:] == ["scroll down"] and time.monotonic() - t < .2, (started_, time.monotonic() - t))
for said, first in (("send the email", False), ("close the tab", False), ("volume up", True), ("pause the video", True)):
    started_.clear(); live.submit("a remark that the time in the last line should be eight", heard=True, aloud=sd.Voice.PERHAPS); time.sleep(.1); live.submit(said, heard=True); time.sleep(.2); early = len(started_) == 2
    end = time.monotonic() + 2
    while len(started_) < 2 and time.monotonic() < end: time.sleep(.01)
    time.sleep(.35); check(f"“{said}” {'need not wait for it' if first else 'waits: it may have been a correction'}", early == first and len(started_) == 2, (early, started_))
live.standing = {"text": "draw what we talk about", "heard": [], "at": time.monotonic(), "busy": False}
check("“Okay, Blackbird has three parts” goes into the drawing, “Okay, Blackbird, …” is said to it", live.overhear("Okay, Blackbird has three parts, the ears, the model and the hands.") and not live.overhear("Okay, Blackbird, open Notes")); live.standing = None
check("“Hey, Blackbird, …” is the name too", all(sd.WAKE.match(t) for t in ("Hey, Blackbird, open Notes", "Okay, Blackbird, stop", "hey blackbird open notes", "Blackbird")) and not sd.WAKE.match("the blackbird video"))

# ---- in Blender the letters go by your keyboard's own layout
layout_was = type(sd.D).actuator
type(sd.D).actuator = property(lambda self: types.SimpleNamespace(backend=types.SimpleNamespace(_layout=lambda: {"z": (16, 0), "Z": (16, 1 << 17), "y": (6, 0), "2": (19, 1 << 17), "/": (26, 1 << 17)})))
check("a German keyboard: z is where its z is, digits stay by their key", sd.Build.layout() == {"z": (16, 0), "y": (6, 0)}, sd.Build.layout())
type(sd.D).actuator = layout_was

# ---- the keys go out as blackbird means them, whatever macOS believes is held (fn+e is Emoji & Symbols, fn+cmd+w closes nothing)
FN, PAD, CMD = 1 << 23, 1 << 21, 1 << 20
class Keys:
    """The library's own way of sending: what a new event took over of fn goes along."""
    def __init__(self): self.sent = []
    def _post(self, event, modifiers, *, release=False, keyboard=False): self.sent.append((event["key"], event["flags"] & (FN | PAD) | modifiers, release, keyboard))
was_q = sys.modules.get("Quartz")
sys.modules["Quartz"] = types.SimpleNamespace(kCGKeyboardEventKeycode=9, kCGEventFlagMaskSecondaryFn=FN, CGEventGetIntegerValueField=lambda e, f: e["key"], CGEventGetFlags=lambda e: e["flags"], CGEventSetFlags=lambda e, f: e.update(flags=f))
try:
    k = Keys(); sd.own_keys(k); sd.own_keys(k); sd.own_keys(None); sd.own_keys(object())
    for key, flags, mods in [(0, FN, 0), (13, FN, CMD), (124, FN | PAD, 0), (119, FN, CMD), (3, 0, FN)]: k._post({"key": key, "flags": flags}, mods, keyboard=True)
    check("fn is held: a letter goes out without it", k.sent[0] == (0, 0, False, True), k.sent)
    check("... and so does cmd+w", k.sent[1] == (13, CMD, False, True), k.sent)
    check("... an arrow and cmd+end keep the fn they have in themselves", k.sent[2:4] == [(124, FN | PAD, False, True), (119, FN | CMD, False, True)], k.sent)
    check("fn+f, asked for, keeps it", k.sent[4] == (3, FN, False, True), k.sent)
    k._post({"key": 0, "flags": FN}, 0); check("a click is left as it is", k.sent[5] == (0, FN, False, False), k.sent)
    check("wrapped once", len(k.sent) == 6, k.sent)
finally:
    sys.modules.pop("Quartz", None)
    if was_q is not None: sys.modules["Quartz"] = was_q

# ---- can you hear me
check("“can you hear me” is answered at once", [s.label for s in sd.plan("can you hear me?") or []] == ["answer"] and [s.label for s in sd.plan("hey, can you hear me") or []] == ["answer"], sd.plan("can you hear me?"))

# ---- the pen
def nowhere(what, **k): raise LookupError(f"no {what}")
sd.find_spot = nowhere
sd.D.last_shot = None
P.clear()
by = lambda name: next(i for i in P.items() if i["id"].lower() == name.lower())
P.do('write "Yes, I can hear you."'); check("written at the top", by("Yes, I can hear you.")["y"] < 150 and by("Yes, I can hear you.")["bubble"])
sd.LAST.update(pen=True, reply="", at=time.monotonic())
check("“write that in red”", labels("write that same text in red") == ["make it red"], labels("write that same text in red")); [s.run() for s in sd.plan("write that same text in red")]
check("... is red", by("Yes, I can hear you.")["color"] == P.COLORS["red"] and not by("Yes, I can hear you.")["bubble"], P.items())
size = by("Yes, I can hear you.")["size"]; [s.run() for s in sd.plan("make it way bigger")]; check("“make it way bigger”", by("Yes, I can hear you.")["size"] > 3 * size, P.items())
[s.run() for s in sd.plan("clear it")]; check("“clear it”", P.items() == [])
check("with nothing written these are requests like any other", P.quick("clear it") is None and P.quick("make it bigger") is None)
P.do('write "Luke" at 500,200 as luke'); sd.LAST.update(pen=False, at=time.monotonic()); check("after something else “make it bigger” is about that", P.quick("make it bigger") is None); check("“clear the drawings” always works", P.quick("clear the drawings") is not None)
sd.LAST.update(pen=False, reply="It is 4 pm.", at=time.monotonic()); check("“write that in blue”: the answer it just gave", P.quick("write that in blue") == ("write it in blue", ['write "It is 4 pm." color blue size 30 at top']), P.quick("write that in blue"))
check("places are as in a usual screenshot", abs(by("luke")["x"] - 500 * 1470 / 1024) < 1, by("luke"))
P.do('change luke words "Luke 1" color yellow'); check("a score that goes up", by("luke")["text"] == "Luke 1" and by("luke")["color"] == P.COLORS["yellow"])
P.do('list "Ideas" "Red hand" "Bars" "Dot"'); P.do("tick 1"); P.do('tick "dot"'); check("a list, ticked off", [e["done"] for e in P.items()[-1]["items"]] == [True, False, True], P.items()[-1])
P.do("clear"); P.do('box "Blackbird" filled color green'); [P.do(f'box "{n}" below "Blackbird"') for n in ("Speed", "Audio", "Video")]
boxes = [P._extent(by(n)) for n in ("Speed", "Audio", "Video")]
check("three boxes under one: side by side, none on another", len({round(b[1]) for b in boxes}) == 1 and all(a[0] + a[2] < b[0] for a, b in zip(sorted(boxes), sorted(boxes)[1:])), boxes)
P.do('arrow "Blackbird" to "Audio"'); a = by("arrow")["points"]; top = P._extent(by("Blackbird")); check("an arrow from one to the other", a[0][1] > top[1] + top[3] and a[1][1] < boxes[0][1] and a[1][1] > a[0][1], a)
P.do('ring 700,400 90 "12" "3" "6" "9"'); r = [i for i in P.items() if i.get("group", "").startswith("ring")]
check("numbers round a clock, the first on top", len(r) == 4 and r[0]["y"] < r[1]["y"] < r[2]["y"] and r[1]["x"] > r[0]["x"] > r[3]["x"], r)
P.do("ticks 700,400 100 60"); check("60 marks", sum(i.get("group", "").startswith("ticks") for i in P.items()) == 60); P.do("erase ticks"); check("... gone in one", not any(i.get("group", "").startswith("ticks") for i in P.items()))
P.do("hand 700,400 60 second color red"); check("a hand that moves", by("second hand")["kind"] == "hand" and by("second hand")["text"] == "second")
P.do("hand 700,400 60 90 as east"); e = by("east")["points"]; check("a hand by its angle", e[1][0] > e[0][0] + 80 and abs(e[1][1] - e[0][1]) < 1, e)
check("Haiku is told what is there", "'Blackbird' box" in P.there() and "numbers' (12 3 6 9)" in P.there() and len(P.there()) < 2500, P.there())
for bad in ("dance", "write", "tick 9", "erase nothing here", "circle"):
    try: P.do(bad); check(f"“pen {bad}” is refused", False)
    except LookupError: check(f"“pen {bad}” is refused", True)
check("act knows them", [s.kind for s in sd.act_steps('pen write "hi" at top')] == ["pen"] and [s.kind for s in sd.act_steps('sketch box "A"')] == ["keys"] and sd.act_steps("pen is mightier") != "pen")
P.clear()

# ---- the same into Excalidraw
sd.act_commands = P.merge(["open excalidraw", 'sketch box "A"', 'sketch box "B" below "A"', 'press esc'])
check("sketches in a row are one paste", sd.act_commands == ["open excalidraw", 'sketch box "A"\nsketch box "B" below "A"', "press esc"], sd.act_commands)
sent, pointer = [], []
sd.D.target = lambda: front
sd.paste_text = lambda text: sent.append(json.loads(text))
sd.MAC.mouse = lambda what, x, y, *a, **k: pointer.append((x, y))
class Act:
    def press_keys(self, keys): pass
type(sd.D).actuator = property(lambda self: Act())
try: P.sketch('sketch box "A"'); check("only where Excalidraw is in front", False)
except LookupError as exc: check("only where Excalidraw is in front", "Excalidraw" in str(exc))
front.title = "Excalidraw Whiteboard"
P.sketch('sketch box "A" filled color green\nsketch box "B" below "A"\nsketch arrow "A" to "B"')
els = sent[-1]["elements"]; check("two boxes with their words, and an arrow", [e["type"] for e in els] == ["rectangle", "text", "rectangle", "text", "arrow"] and els[1]["containerId"] == els[0]["id"], [e["type"] for e in els])
left, right = min(e["x"] for e in els), max(e["x"] + e["width"] for e in els); check("the pointer is in the middle of them", abs(pointer[-1][0] - (left + right) / 2) < 2, pointer)
P.sketch('sketch box "C" below "B"\nsketch arrow "B" to "C"'); check("later ones find the earlier ones", sent[-1]["elements"][0]["y"] > els[2]["y"] + els[2]["height"], sent[-1]["elements"][0])
check("“excalidraw” and “2048” open", "excalidraw.com" in str([s.data for s in sd.plan("open excalidraw")]) and "2048" in str([s.data for s in sd.plan("open 2048")]) and "2048" in str([s.data for s in sd.plan("open the game 2048")]))
front.title = "Inbox"

# ---- the program that shows it
if shutil.which("swiftc"):
    binary = sd.swift_binary(ROOT / "blackbird-pen.swift", ROOT / "blackbird-pen")
    P.do('write "hello" color red'); P.do('hand 500,400 60 second'); P.do('list "A" "b"')
    subprocess.run([str(binary), "--picture", str(TEMP / "p.png"), "1470", "956"], input=json.dumps(P.items()), text=True, timeout=20)
    check("it builds and draws", (TEMP / "p.png").exists() and (TEMP / "p.png").stat().st_size > 5000)
shutil.rmtree(TEMP, ignore_errors=True)

# ---- what the first runs of the video's tasks showed (2026-12-24)
front.app = "Google Chrome"
check("“write: hello …” and “write hello …” are dictation", labels("write: the end is near") == ["type 'the end is near'"] and labels("write hello Andrew, it has been a while") == ["type 'hello Andrew, it has been a while'"])
check("“write hi to Sam” and “write hello world in python” are not", labels("write hi to Sam") == [] == labels("write hello world in python"), (labels("write hi to Sam"), labels("write hello world in python")))
check("“write a haiku” is for Haiku", labels("write a haiku about rain") == [])
check("... typed while you say it", sd._TYPE_WORD.match("Then write: Hello Andrew") and sd._TYPE_WORD.match("write hello Andrew, it") and not sd._TYPE_WORD.match("write a poem") and not sd._TYPE_WORD.match("write hello to Sam"))
acts = lambda text: [s.label for s in sd.act_steps(text) or []]
for said, want in (("Press Enter twice", ["press enter"] * 2), ("press tab three times", ["press tab"] * 3), ("Undo that twice.", ["press cmd+z"] * 2), ("please scroll down two times", ["scroll down 5"] * 2), ("zoom in 3 times", ["press cmd+="] * 3), ("undo twice and press enter", ["press cmd+z"] * 2 + ["press enter"])):
    steps, _, rest = sd.split_plan(said); check(f"{said!r}: so often", [s.label for s in steps] == want and not rest, ([s.label for s in steps], rest))
for said in ("click on next twice", "press send twice", "make it twice as big"): check(f"{said!r} is for Claude", not sd.split_plan(said)[0], sd.split_plan(said))
check("... a text or a search that ends so is one", [sd.split_plan(t)[0][0].label for t in ("type hello twice", "search for think twice")] == ["type 'hello twice'", "search 'think twice' on the site in front, else Google"], [sd.split_plan(t)[0] for t in ("type hello twice", "search for think twice")])
check("the same key several times", acts("press down 5 times") == ["press down"] * 5 and acts("press cmd+z x3") == ["press cmd+z"] * 3 and acts("press tab") == ["press tab"], acts("press down 5 times"))
check("ctrl+end is cmd+down here", acts("press ctrl+end") == ["press cmd+down"] and acts("press ctrl+shift+home") == ["press cmd+shift+up"])
check("every Blackbird underlined, at once", labels("Underline every Blackbird in the email") == ["underline every 'blackbird'"] and labels("make every blackbird bold") == ["bold every 'blackbird'"], labels("Underline every Blackbird in the email"))
check("... but “underline every heading” needs a look", labels("underline every heading") == [] and labels("make every word bold") == [] and labels("put every window side by side") == [])
check("text commands for Haiku", acts('select 2nd "Blackbird"') and acts("select paragraph 2") and acts('choose "Huge" in "Font size"') and acts('underline every "Blackbird"') and acts("select all") == ["press cmd+a"])
check("the Finder's window is only for the Finder", labels("go into the videos folder") == [])
front.app = "Finder"
check("“go into the Videos folder, open the Concert video and make it full screen”", labels("go into the videos folder, open the concert video and make it full screen")
      == ["open 'videos' from this window", "open 'concert' from this window", "full screen"], labels("go into the videos folder, open the concert video and make it full screen"))
check("... “open a new folder”, “open the photos app” stay what they were", not any("this window" in l for t in ("open a new folder", "open the photos app", "open the downloads folder") for l in labels(t)))
front.app = "Google Chrome"
check("misheard fonts and scores", sd.fix_heard("change the font to comics and") == "change the font to Comic Sans" and sd.fix_heard("make it comic sands") == "make it Comic Sans"
      and sd.fix_heard("he likes comics and games") == "he likes comics and games" and "score of zero" in sd.fix_heard("give us a score or zero"))
check("“draw … on the screen” is for the pen, never Blender", not sd.wants_drawing("Do it again, and also draw the winning move on the screen") and sd.wants_drawing("draw a cat") and sd.wants_drawing("draw a cat in Blender"))
sent = []; c = sd.Clauses(lambda text, part, first: sent.append(text)); c.begin(); c.final("Press and")
check("“Press and” is handed over at once", sent == ["Press and"], (sent, c.held))
sent.clear(); c.begin(); c.final("Open the mail and"); check("... “Open the mail and” waits for the rest", sent == [] and c.held, (sent, c.held))
real_ask = sd.SafetyPolicy if hasattr(sd, "SafetyPolicy") else None
target_was = sd.D.target
sd.D.target = lambda: types.SimpleNamespace(app="WhatsApp", title="Sam", pid=5, box=(0, 0, 9, 9), id=1)
def refused(step):
    try: sd.judge(step, None); return False
    except sd.NeedsOK: return True
typed = lambda c: sd.act_steps(c)[0].data  # 2026-12-24: a haiku in quotation marks left one in the mail
got = [typed(c)[0] for c in ("type two line breaks then the haiku in one step:\n\nSomething new takes shape,\nquiet gears turn", "type (an empty line)\nSomething new takes shape,\nquiet gears turn")]
check("what Haiku tells itself about line breaks is not written", got == ["\n\nSomething new takes shape,\nquiet gears turn"] * 2, got)
real = ["Add a new line to your .zshrc:\n\nexport PATH=$HOME/bin:$PATH", "A new line of winter jackets:\n- Parka\n- Anorak", "Two blank lines before every function (PEP 8):\n\ndef a():\n    pass", "A line break in HTML:\n<br>", "(A new line of thinking)\nI walked", "One line break:\n<br>\nTwo line breaks:\n<br><br>", "An empty line:\n\nmeans a new paragraph"]
got = [typed("type " + t)[0] for t in real]; check("... and a first line that is about new lines is written", got == real, got)
got = [typed(c)[0] for c in ("type A new line of clothes,\nsoft as rain", "type Two lines meet:\nhere and there", "type A blank line waits", "type # two new lines\nprint()")]
check("... a text that only begins like that stays whole", got == ["A new line of clothes,\nsoft as rain", "Two lines meet:\nhere and there", "A blank line waits", "# two new lines\nprint()"], got)
check("a text of several lines in quotation marks is typed without them", typed('type "\nNew ideas,\nquiet hands."') == ("\nNew ideas,\nquiet hands.", False) and typed("type “one\ntwo”") == ("one\ntwo", False) and typed('type "one\ntwo" and press enter') == ("one\ntwo", True))
check("code and speech of several lines keep theirs", all(typed("type " + t) == (t, False) for t in ('"a": 1,\n"b"', '"Hello," she said.\nThen "bye"', 'print("x")\nprint("y")', "'x\ny'", '"""\ndoc\n"""', '"one\ntwo')))
check("a pasted text of several lines sends nothing", not refused(sd._type("one\ntwo")) and refused(sd._type("one", True)))
sd.D.target = lambda: types.SimpleNamespace(app="Terminal", title="zsh", pid=5, box=(0, 0, 9, 9), id=1)
check("... in a terminal it still asks", refused(sd._type("ls\nrm x")))
sd.D.target = target_was

class El:  # a part of a window, as macOS tells it
    def __init__(self, role, above=None, **more): self.d = {"AXRole": role, "AXEditableAncestor": above, "AXParent": above} | more

# the words of a text, with a stand-in for macOS
M = sd.MAC
sd.D.focus_target = lambda *a: None
text = "Hello Andrew, 🎈 Blackbird is new.\n\nBlackbird and black birds. BLACKBIRD!"
check("finds every one, whatever its capitals", [text[a:b] for a, b in M._places(text, "blackbird")] == ["Blackbird", "Blackbird", "BLACKBIRD"] and len(M._places(text, "black bird")) == 3)
check("paragraphs", [text[a:b] for a, b in M._paragraphs(text)] == ["Hello Andrew, 🎈 Blackbird is new.", "Blackbird and black birds. BLACKBIRD!"])
class Area:
    def __init__(self, breaks=True): self.breaks, self.range, self.styled = breaks, (0, 0), []
    def plain(self): return (text if self.breaks else text.replace("\n", "")).encode("utf-16-le")
    def words(self): return self.plain()[2 * self.range[0]:2 * sum(self.range)].decode("utf-16-le", "ignore")
keep = {k: getattr(M, k) for k in ("get", "AXUIElementSetAttributeValue", "AXValueCreate", "AXValueGetValue", "text_area", "_word_boxes")}
M.get = lambda e, name: {"AXSelectedTextRange": e.range, "AXSelectedText": e.words()}.get(name)
M.AXValueCreate = lambda kind, value: value
M.AXValueGetValue = lambda value, kind, _: (True, value)
def put(e, name, value): e.range = value; return 0
M.AXUIElementSetAttributeValue = put
keys = []
class Hands:
    stop = types.SimpleNamespace(stopped=False)
    def press_keys(self, k): keys.append(("+".join(k), area.words()))
actuator_was = sd.D.__dict__.get("actuator"); sd.D.__class__.actuator_was = sd.D.__class__.actuator; sd.D.__class__.actuator = property(lambda self: Hands())
for breaks in (True, False):
    area = Area(breaks); keys.clear(); M.text_area = lambda holds=None, long=False: (area, text)
    M.style_words("blackbird", "u")
    check("underlined one after the other" + ("" if breaks else ", in an app that does not count line breaks"), keys[:-1] == [("cmd+u", "Blackbird"), ("cmd+u", "Blackbird"), ("cmd+u", "BLACKBIRD")] and keys[-1][0] == "cmd+down", keys)
M.select_paragraph(2); check("the second paragraph", area.words() == "Blackbird and black birds. BLACKBIRD!", area.words())
M.AXUIElementSetAttributeValue = lambda e, name, value: -25205; M._word_boxes = lambda area, words: []
try: M.select_words("Hello Andrew"); check("says when an app cannot be told what to select", False)
except LookupError as exc: check("says when an app cannot be told what to select", "could not select" in str(exc), exc)
M.AXUIElementSetAttributeValue = put
# what is underlined (bold, italic) already is left alone: the key would take it away again. Chrome tells it in other words than TextEdit
class Styled:
    def __init__(self, looks): self.looks = looks
    def length(self): return len(self.looks)
    def attributesAtIndex_effectiveRange_(self, at, _): return self.looks[at], None
FONTS = {"u": {"AXUnderline": True, "AXFont": {"AXFontSize": 14}}, "b": {"AXFont": {"AXFontSize": 14, "AXFontBold": True}}, "i": {"AXFont": {"AXFontItalic": True}}, "b in TextEdit": {"AXFont": {"AXFontName": "Helvetica-Bold"}}, "i in TextEdit": {"AXFont": {"AXFontName": "Helvetica-Oblique"}}}
ask_was, front_was = M.AXUIElementCopyParameterizedAttributeValue, M.S["front_browser"]; M.S["front_browser"] = lambda *a: None
for name, look in FONTS.items():
    key = name[0]; area = Area(); keys.clear(); M.text_area = lambda holds=None, long=False: (area, text); first = len(text[:text.index("Blackbird")].encode("utf-16-le")) // 2
    M.AXUIElementCopyParameterizedAttributeValue = lambda e, what, place, _: (0, Styled([look if place[0] == first else {"AXFont": {"AXFontName": "Helvetica", "AXFontSize": 14}}] * place[1]))
    M.style_words("blackbird", key)
    check(f"the one that has it ({name}) keeps it, the two others get it", keys[:-1] == [(f"cmd+{key}", "Blackbird"), (f"cmd+{key}", "BLACKBIRD")], keys)
M.AXUIElementCopyParameterizedAttributeValue, M.S["front_browser"] = ask_was, front_was
for k, v in keep.items(): setattr(M, k, v)
sd.D.__class__.actuator = sd.D.__class__.actuator_was
import Foundation, tempfile
clip = Path(tempfile.mkdtemp()) / "Größe 1.mp4"; clip.write_bytes(b""); number = Foundation.NSURL.fileURLWithPath_(str(clip)).fileReferenceURL(); was = M.many  # as the real Finder gives it: file:///.file/id=...
M.many = lambda e, names: ("AXTextField", None, e, None, clip.name, None)
check("a file the Finder names by its number gets its path, which can be opened", str(number.absoluteString()).startswith("file:///.file/id=") and Path(M.unquote(M._file_name(number.absoluteString())[1].removeprefix("file://"))).samefile(clip) and M._file_name(number.absoluteString())[0] == clip.name, M._file_name(number.absoluteString()))
check("... and a file that is gone is still named, without an address", M._file_name("file:///.file/id=1.2") == (clip.name, ""), M._file_name("file:///.file/id=1.2")); M.many = was
check("which file is meant", M.fitting("concert", ["Concert.mp4", "Concert notes.txt", "Other.mp4"]) == ["Concert.mp4"] and M.fitting("holiday", ["My holiday 2026.mov", "x.txt"]) == ["My holiday 2026.mov"] and M.fitting("beach", ["x.txt"]) == [])

# the text above the word the keyboard is in, as a page gives it: a paragraph, inside it, inside the message (2026-12-24: the two were compared as boxes, and it broke off)
body = El("AXTextArea", AXValue="Blackbird here"); line = El("AXStaticText", El("AXGroup", body)); line.d["AXEditableAncestor"] = body; was = {k: getattr(M, k) for k in ("get", "app_element", "AXUIElementSetAttributeValue")}
body.d["AXEditableAncestor"] = body; body.d["AXParent"] = None  # (it is its own, in Chrome)
M.app_element, M.get = (lambda pid: "app"), lambda e, name: (line if name == "AXFocusedUIElement" else None) if e == "app" else e.d.get(name)
check("the message round the line the keyboard is in", M.text_area(lambda t: "Blackbird" in t, long=True) == (body, "Blackbird here"))
field = El("AXTextField", AXValue="100"); M.get = lambda e, name: (field if name == "AXFocusedUIElement" else None) if e == "app" else e.d.get(name)
for value, role, is_number in (("100", "AXTextField", True), (100, "AXIncrementor", True), ("15:50", "AXTextField", True), ("120 %", "AXTextField", True), ("", "AXTextField", False), ("Room 100", "AXTextField", False), ("100", "AXTextArea", False), (True, "AXCheckBox", False)):
    field.d |= {"AXValue": value, "AXRole": role}; check(f"holds a number and nothing else: {value!r} in {role}: {is_number}", M.number_there() == is_number)
field.d |= {"AXValue": "+91 ", "AXRole": "AXTextField"}; check("a country code stays when the number is typed after it, any other number does not", not M.number_there("9876543210") and M.number_there("5") and M.number_there("+4912345678"))
for k, v in was.items(): setattr(M, k, v)
pressed = []; was = M.number_there, sd.D.__class__.actuator; M.number_there = lambda *a: True; sd.D.__class__.actuator = property(lambda self: types.SimpleNamespace(press_keys=lambda k: pressed.append("+".join(k))))
for words, kinds, over in (("120", ["click"], True), ("+0.3", ["click"], True), ("120", ["click", "type"], False), ("120", [], False), ("hello", ["click"], False)):
    pressed.clear(); sd._type_over_number(sd._type(words), kinds); check(f"{words!r} after {kinds}: " + ("takes the old number's place" if over else "is added"), pressed == (["cmd+a"] if over else []), pressed)
M.number_there, sd.D.__class__.actuator = was

# a list on a page: the item is clicked where it shows, and no letter goes into the text (2026-12-24: "Large" took the place of a line)
class Item(El): pass
def popup(options, visible=None, takes=True, opens=True):
    """A list like Chrome's: the button, an AXMenu below it once it is open, a window of its own for the items."""
    here = {"open": False, "chosen": options[0], "typed": [], "clicks": [], "keys": []}
    button = El("AXPopUpButton", AXValue=options[0]); items = [El("AXMenuItem", AXValue=o, AXTitle=o, box=(995.0, 805.0 + 24 * n, 92.0, 24.0)) for n, o in enumerate(options)]
    shows = items[:visible or len(items)]; menu = El("AXMenu")
    def click(x, y, *a):
        here["clicks"].append((x, y))
        if not here["open"]: here["open"] = opens; return
        hit = next((i for i in shows if i.d["box"][1] <= y <= i.d["box"][1] + 24), None)
        here["open"] = False
        if hit and takes: button.d["AXValue"] = hit.d["AXTitle"]
    def keys(k):
        here["keys"].append("+".join(k))
        if here["open"] and k == ["enter"] and here["typed"]: button.d["AXValue"] = next(o for o in options if o.startswith(here["typed"][-1]))
        here["open"] = False
    M._menu_windows = lambda pid: {77: (995.0, 800.0, 92.0, 24.0 * len(shows) + 10)} if here["open"] else {}
    M.menu_open = lambda pid: here["open"]; M.app_element = lambda pid: "app"; M.frame = lambda e: e.d.get("box")
    M.at_point = lambda pid, x, y: button if y > 900 else next((i for i in shows if i.d["box"][1] <= y < i.d["box"][1] + 24), menu)
    M.children = lambda e: [menu] if e is button and here["open"] else items if e is menu else []
    M.get = lambda e, name: (items[0] if here["open"] else body) if e == "app" else e.d.get(name)
    sd.D.__class__.actuator = property(lambda self: types.SimpleNamespace(click=click, press_keys=keys, type_text=lambda t: here["typed"].append(t)))
    return here, button
was = {k: getattr(M, k) for k in ("_menu_windows", "menu_open", "app_element", "frame", "at_point", "children", "get", "target")}, sd.find_spot, sd.D.snapshot, sd.D.__class__.actuator
M.target = lambda: types.SimpleNamespace(pid=7, app="Google Chrome", title="Mail", box=(0, 0, 900, 950), id=1); sd.find_spot = lambda where, *a, **k: sd.Spot(1040, 915, where); sd.D.snapshot = lambda *a, **k: types.SimpleNamespace(elements=[])
def choosing(item, *a, **k):
    here, button = popup(*a, **k)
    try: M.choose(item, "Font size"); return here, button.d["AXValue"], ""
    except LookupError as exc: return here, button.d["AXValue"], str(exc)
here, now, told = choosing("Large", ["Small", "Normal", "Large", "Huge"]); check("chosen from the open list with a click, and nothing is typed", now == "Large" and not here["typed"] and len(here["clicks"]) == 2 and not told, (here, now, told))
here, now, told = choosing("Comic Sans", ["Arial", "Comic Sans MS", "Georgia"]); check("... also by the beginning of its name", now == "Comic Sans MS" and not here["typed"], (here, now, told))
here, now, told = choosing("Gigantic", ["Small", "Normal", "Large", "Huge"]); check("... not in the list: it is closed, nothing typed, and what there is gets named", now == "Small" and not here["typed"] and here["keys"] == ["esc"] and "Small, Normal, Large, Huge" in told, (here, now, told))
here, now, told = choosing("Verdana", [f"Font {n}" for n in range(30)] + ["Verdana"], visible=20); check("... too long to show it: its letters, into the open list", now == "Verdana" and here["typed"] == ["Verdana"], (here, now, told))
here, now, told = choosing("On", ["Off", "On"]); check("... “On”, a word that is left out elsewhere", now == "On" and not told, (here, now, told))
here, now, told = choosing("Large", ["Small", "Normal", "Large"], opens=False); check("... the list does not open: nothing is typed", now == "Small" and not here["typed"] and "no list" in told, (here, now, told))
for k, v in was[0].items(): setattr(M, k, v)
sd.find_spot, sd.D.snapshot = was[1:3]; sd.D.__class__.actuator = was[3]

# Chrome leaves blank lines out of a message's text, and does not count the break between two lines (seen in the real one, 2026-12-24)
LINES = ["Hello Andrew,", "", "Blackbird is new.", "", "one becomes two,", "two becomes four, four becomes eight,", "sky full of tiles", "", "There should be another blackbird to underline."]
message = "\n".join(line for line in LINES if line); inside = "".join(line if line and not (n and LINES[n - 1]) else "\0" + line if line else "\n" for n, line in enumerate(LINES)).replace("\0", "")
mail = El("AXTextArea"); groups = [El("AXGroup", mail, words=line) for line in LINES]; mail.range = (0, 0)
was = {k: getattr(M, k) for k in ("get", "children", "AXUIElementSetAttributeValue", "AXValueCreate", "AXValueGetValue", "text_area")}, sd.front_browser
def told_of(e, name):
    if e is mail and name == "AXSelectedTextRange": return mail.range
    if e is mail and name == "AXSelectedText": return inside[mail.range[0]:sum(mail.range)]
    return e.d.get(name)
def told_to(e, name, value):
    if sum(value) <= len(inside): mail.range = value  # (it takes nothing that goes beyond the end)
    return 0
M.get, M.children, M.AXUIElementSetAttributeValue = told_of, lambda e: groups if e is mail else [El("AXStaticText", e, AXValue=e.d["words"])] if e.d.get("words") else [], told_to
M.AXValueCreate, M.AXValueGetValue, M.text_area, sd.front_browser = lambda kind, value: value, lambda value, kind, _: (True, value), lambda holds=None, long=False: (mail, message), lambda: True
taken = []  # shift+right takes the last letter, so that what is typed over a line leaves the next one where it is (2026-12-24)
hands_was = sd.D.__class__.actuator; sd.D.__class__.actuator = property(lambda self: types.SimpleNamespace(press_keys=lambda k: (taken.append("+".join(k)), setattr(mail, "range", (mail.range[0], mail.range[1] + 1)))))
got = []
for n in range(1, 5): M.select_paragraph(n); got.append(told_of(mail, "AXSelectedText"))
check("a line selected to its end ends inside it, the last one does anyway", taken == ["shift+right"] * 3, taken)
M.select_paragraph(6, lines=True); check("line 6 is a line, not a paragraph", told_of(mail, "AXSelectedText") == LINES[-1], mail.range); M.select_paragraph(4, lines=True); check("... in the middle of a poem", told_of(mail, "AXSelectedText") == LINES[5], told_of(mail, "AXSelectedText"))
check("“select line 2” and “select paragraph 2” are told apart", [s.label for c in ("select line 2", "select paragraph 2") for s in sd.act_steps(c)] == ["select line 2", "select paragraph 2"])
check("each paragraph of a mail in Chrome, a poem of three lines is one", got == ["Hello Andrew,", "Blackbird is new.", "one becomes two,two becomes four, four becomes eight,sky full of tiles", LINES[-1]], got)
M.select_words("There should be another blackbird to underline."); check("... the last line", told_of(mail, "AXSelectedText") == LINES[-1], mail.range); M.select_words("sky full"); check("... words in the middle", told_of(mail, "AXSelectedText") == "sky full", mail.range)
real, M._counted = M._counted, lambda area, text, a, b, told=None: (len(inside) - len(LINES[-1]) - 1, len(LINES[-1]) - 1); M.select_words(LINES[-1])
check("... it began in the blank line before and broke off in the last word: the end is put right", told_of(mail, "AXSelectedText") == LINES[-1], mail.range); M._counted = real
M._counted = lambda area, text, a, b, told=None: (real(area, text, a, b)[0] - 1, real(area, text, a, b)[1] + 2); M.select_paragraph(3); poem = "".join(LINES[4:7])
check("... a paragraph without the blank lines around it, so that what is typed over it stays one", told_of(mail, "AXSelectedText") == poem, mail.range); M._counted = real
was_place, M._writing_in = M._writing_in, lambda pid=None: mail; mail.d["AXValue"] = message; check("the paragraphs Haiku is told of, a poem as one", [len(p.split("\n")) for p in M.paragraphs_here()] == [1, 1, 3, 1], M.paragraphs_here())
mail.d["AXValue"] = ""; before = mail.range; check("... an empty one has none, and the keyboard stays there", M.paragraphs_here() == [] and mail.range == before); M._writing_in = was_place
real, M._counted = M._counted, lambda area, text, a, b, told=None: (a, b - a); M.select_words("sky full of tiles"); check("... counted in another way: found by how far off the first try was", told_of(mail, "AXSelectedText") == "sky full of tiles", mail.range); M._counted = real

def tree(role, *inside, **more): e = El(role, **more); e.d["AXChildren"] = list(inside); return e
word = lambda text: tree("AXStaticText", AXValue=text); line = lambda *words: tree("AXGroup", *[word(w) if isinstance(w, str) else w for w in words])
M.children = lambda e: e.d.get("AXChildren") or []
area = tree("AXTextArea", line("Hello ", tree("AXGroup", word("big"), AXSubrole="AXStrongStyleGroup"), " world,"), line(), tree("AXList", line(tree("AXListMarker", word("• ")), "one"), line(tree("AXListMarker", word("• ")), "two")), line("after", "\n"),
            line("\n"), line("-- ", line("Name", line("Company"))))
told = M._blanks(area, "Hello big world,\n• one\n• two\nafter\n--\nName\nCompany"); check("lines with bold words, a list, a signature in blocks: the blank ones are found", told == ({1, 4}, True), (told, M._tree_lines(area)))
for k, v in was[0].items(): setattr(M, k, v)
sd.front_browser = was[1]; sd.D.__class__.actuator = hands_was; del sd.D.focus_target
check("paragraphs without a blank line: every line", len(M._paragraphs("one\ntwo\nthree")) == 3)

# a number in a field, in one step
was = {k: getattr(M, k) for k in ("number_field", "number_there")}; F = lambda value: types.SimpleNamespace(value=value); M.number_field = lambda name, told=False: {"exposure": F("0"), "scale": F("100 %"), "steve audio": F("-3"), "width": F("800")}.get(name); there = {"number": False}; M.number_there = lambda *a: there["number"]
for said, at_once in (("Put the exposure at 1.", "put exposure at 1"), ("set the scale to 120 percent", "put scale at 120"), ("turn the exposure down to minus 0.5", "put exposure at -0.5"), ("Raise Steve's audio by two.".replace("two", "2"), "raise steve's audio by 2"), ("put the timer at 5", None), ("put it at 130", None), ("Go 10 more.", None), ("raise the bar by 2", None),
                      ("reduce the width by 50 percent", None), ("reduce the width by 50", "reduce the width by 50"), ("raise the scale by 10%", "raise the scale by 10%"), ("Set volume to 40", "volume 40"), ("set the volume to 40 percent", "volume 40"), ("set a timer to 5 minutes", None)):
    got = sd.split_plan(said); check(f"{said!r}: " + (at_once or "for Haiku"), [s.label for s in got[0]] == ([at_once] if at_once else []), got)
there["number"] = True; got = sd.split_plan("Put it at 130."); check("“put it at 130” when the keyboard is in a number", [s.label for s in got[0]] == ["put it at 130"], got); got = sd.split_plan("Go 10 more."); check("... and “ten more”", [s.label for s in got[0]] == ["10 more"], got)
was_fields, M.number_fields = M.number_fields, lambda: [(n, F("0")) for n in ("exposure", "scale", "audio steve", "saturation", "audio", "contrast", "quantity", "quantity", "value", "opacity", "shadow opacity")]; was_field, M.number_field = M.number_field, lambda name: F("0"); was_last = dict(sd.LAST)
for asked, said, want in (("What saturation value should I set for Danny's clip?", "Put it at 130.", ["put saturation at 130"]), ("Danny's scale is now 120%. What saturation value?", "put it at 130", ["put saturation at 130"]),
                          ("How much louder should Steve's audio be?", "3 more", ["3 more"]), ("How much louder should Steve's audio be?", "raise it by 3", ["raise it by 3"]),
                          ("The exposure is at 10 now. Should I change the contrast too?", "10 more", []), ("Done, the exposure is 10. Anything else?", "10 more", ["10 more"]), ("How does the exposure look?", "10 more", []), ("Exposure is at 0.5 now, what should it be?", "put it at 1", ["put exposure at 1"]),
                          ("Which one: exposure (1.5) or saturation (100)?", "put it at 130", []), ("What quantity for the blue shirt?", "put it at 5", []), ("What value should it have?", "put it at 130", []), ("The saturation is at 100. Do you want it at 130 or 150?", "put it at 130", []), ("What should the saturation be (e.g. 130)?", "put it at 130", ["put saturation at 130"]), ("The saturation is at 100. Should it go higher?", "put it at 130", []),
                          ("What opacity should the shadows have?", "put it at 30", ["put shadow opacity at 30"]), ("What saturation value should I set? It is at 100 now.", "put it at 130", ["put saturation at 130"]), ("Done. What's next?", "10 more", ["10 more"]), ("Done. What would you like me to do next?", "10 more", ["10 more"]), ("What value?", "Put it at 130.", []), ("The scale or the saturation?", "put it at 130", []), ("What value?", "10 more", []), ("Danny's scale is now 120%.", "Put it at 130.", ["put it at 130"])):
    sd.LAST.update(reply=asked, at=time.monotonic()); got = sd.split_plan(said); check(f"asked {asked!r}: {said!r} is " + (want[0] if want else "for Haiku"), [s.label for s in got[0]] == want, got)
sd.LAST.update(reply="How much louder should Steve's audio be?", at=time.monotonic()); check("... nor when the next one is asked for: the field just set keeps its value", all((sd.LAST.update(reply=q, at=time.monotonic()), M.number_meant())[1] is None for q in ("Danny's clip is at 130 now. What should the next one be?", "What value should the next clip get?")) and all((sd.LAST.update(reply=q, at=time.monotonic()), M.number_meant())[1] == "" for q in ("What's next?", "What would you like me to do next?")))
sd.LAST.update(reply="How much louder should Steve's audio be?", at=time.monotonic()); check("... the longer name when two fit", M.number_meant() == "audio steve", M.number_meant())
reads = []; fields_now = M.number_fields; M.number_fields = lambda told=False: (reads.append(1), fields_now())[1]; sd.LAST.update(reply="What saturation value?", at=time.monotonic()); [sd.split_plan("put it at 130") for _ in range(5)]; check("... the window is read once for it", len(reads) == 1, len(reads))
sd.LAST.update(reply="What saturation value?", at=time.monotonic() - 40); check("... and a while later the field with the keyboard again", M.number_meant() == ""); sd.LAST.clear(); sd.LAST.update(was_last); M.number_fields, M.number_field = was_fields, was_field
M.number_field = lambda name, told=False: types.SimpleNamespace(name="Opacity (%)", value="50") if name == "opacity" else None; got = sd.split_plan("raise the opacity by 10 percent"); check("a page says per cent in the name of the field", [s.label for s in got[0]] == ["raise the opacity by 10 percent"], got)
M.number_field = lambda name, told=False: F("6500") if name == "temperature" else None; got = sd.split_plan("set the temperature to 5500"); check("a photo has a temperature", [s.label for s in got[0]] == ["put temperature at 5500"], got)
for said, label in (("Turn it down 10 more.", "10 less"), ("go down 5 more", "5 less"), ("5 less", "5 less"), ("up 5 more", "5 more")): got = sd.split_plan(said); check(f"... {said!r}: {label}", [s.label for s in got[0]] == [label], got)
was_page, M._page = M._page, lambda e: (7, "Photo", ""); M.SET.update(name="Exposure", was="0", field=None, focus=None, earlier={}, pid=sd.focused_pid(), at=time.monotonic(), page=M._page(None), box=None, now="1"); was_get, M.get = M.get, lambda e, a: None  # (the keyboard is still in it)
for said in ("Go back.", "No, I don't like that, go back.", "No, I don't like that. Go back.", "undo that", "No put it back", "I don't like that, undo it please"): got = sd.split_plan(said); check(f"a number was set at once: {said!r} puts the old one there", [s.label for s in got[0]] == ["put Exposure back at 0"] and not got[2], got)
check("“go back” after something else that you did not like stays one request", sd.split_clauses("No, I don't like that, go back") == ["No, I don't like that, go back"] and sd.split_clauses("I don't like that, open Safari")[-1] == "open Safari", sd.split_clauses("I don't like that, open Safari"))
was_frame, M.frame = M.frame, lambda e: (0, 0, 50, 20); M.SET["focus"] = M.SET["field"] = "elsewhere"; got = sd.split_plan("undo that"); check("... “undo that” after you clicked elsewhere is about that", [s.label for s in got[0]] == ["press cmd+z"], got)
for said in ("Go back.", "No, go back", "I don't like that, go back"): got = sd.split_plan(said); check(f"... {said!r} is about the number as long as its field is there", [s.label for s in got[0]] == ["put Exposure back at 0"], got)
M._page = lambda e: (7, "Mail", ""); got = sd.split_plan("Go back."); check("... on another page, or in another tab, it is the page", [s.label for s in got[0]] == ["press cmd+["], got); M.SET["was"] = None; got = sd.split_plan("Go back."); check("... also when the number is back already", [s.label for s in got[0]] == ["press cmd+["], got)
M.SET.update(focus=None, field=None, was="0"); M._page = lambda e: (7, "Photo", ""); M.get, M.frame, M._page = was_get, was_frame, was_page
M.SET["at"] -= 100; got = sd.split_plan("undo that"); check("... later it is undone as ever", [s.label for s in got[0]] == ["press cmd+z"], got); M.SET.clear()
for said, want in (("No. Undo that.", ["press cmd+z"]), ("I don't like that, undo it", ["press cmd+z"]), ("No, go back", []), ("I don't like that, go back", [])):
    sd.LAST_KIND["kind"] = "text"; got = sd.split_plan(said); check(f"no number was set: {said!r} " + ("at once" if want else "is for Haiku, which knows what was done"), [s.label for s in got[0]] == want, got)
for said, want in (("No, set it back to 50", "put it at 50"), ("No, go back to Finder", "Finder")): there["number"] = True; got = sd.split_plan(said); check(f"{said!r} names where to: at once", len(got[0]) == 1 and want in got[0][0].label, got)
there["number"] = False; front_was, sd.in_front = sd.in_front, lambda: ("Google Chrome", "Pay"); sd.LAST_KIND.update(kind="click", was=("Google Chrome", "Pay")); got = sd.split_plan("No, go back")[0]; sd.LAST_KIND["was"] = ("Google Chrome", "Cart"); check("a click that opened nothing: “No, go back” is for Haiku; one that opened a page: at once", got == [] and [s.label for s in sd.split_plan("No, go back")[0]] == ["press cmd+["], got); sd.in_front = front_was
sd.LAST_KIND["kind"] = "url"; got = [[s.label for s in sd.split_plan(said)[0]] for said in ("No, go back", "I don't like that, go back")]; check("a page was opened just now: “No, go back” is about that, at once", got == [["press cmd+["], []], got); sd.LAST_KIND["kind"] = ""
front_was, sd.in_front = sd.in_front, lambda: ("Google Chrome", "Inbox")
check("while you dictate: “No. Undo that.” is not more of the text", sd.leaves_typing("No. Undo that.") and sd.leaves_typing("I don't like that, undo that.") and not sd.leaves_typing("No, go back.") and not sd.leaves_typing("No, go back to the first draft and tell Sam that I want it shorter."))
shot = sd.D.snapshot; button = types.SimpleNamespace(name="Send (⌘Enter)", role="button", visible=True, enabled=True, center=(5, 5)); shown = [button]; sd.D.snapshot = lambda *a, **k: types.SimpleNamespace(elements=shown)
check("“Press N” where there is a Send button is probably “press send”", sd.send_heard("Press N.") and sd.send_heard("press and") and not sd.send_heard("press enter") and not sd.send_heard("press new game") and sd.leaves_typing("Press N."))
shown[0] = types.SimpleNamespace(name="Send feedback", role="link", visible=True, enabled=True, center=(5, 5)); shown.append(types.SimpleNamespace(name="Send a message", role="textbox", visible=True, enabled=True, center=(5, 5))); check("... “Send feedback” is no Send button", not sd.send_heard("Press N."))
for name, on in (("Send prompt", True), ("Send", False), ("Send message", True)): shown[:] = [types.SimpleNamespace(name=name, role="button", visible=True, enabled=on, center=(5, 5))]; check(f"... {name!r} is one" + ("" if on else ", also when it cannot be pressed yet"), sd.send_heard("Press N."))
shown[:] = [types.SimpleNamespace(name=n, role="button", visible=True, enabled=True, center=(5, 5)) for n in ("Send email", "Send")]; check("... and it says which", sd.send_heard("Press N.") == "send" and sd.send_heard("press and") == "send")
reads = []; sd.D.snapshot = lambda *a, **k: reads.append(1) or types.SimpleNamespace(elements=shown); sd.leaves_typing("Press N."); check("... while you dictate the window is not read for that", reads == []); sd.D.snapshot = lambda *a, **k: types.SimpleNamespace(elements=shown)
shown = []; check("... elsewhere it is the letter", not sd.send_heard("Press N.") and sd.send_heard("Press and")); sd.D.snapshot, sd.in_front = shot, front_was
for k, v in was.items(): setattr(M, k, v)
check("... and for Haiku", sd.act_steps('set "Exposure" to 1')[0].label == 'set "Exposure" to 1')
check("what a field shows, as a number", [M._exactly(v) for v in ("1,200", "1,20,000", "0,5", "-0.25", "1,234,567.5", "100 %", 60, "10:30")] == [1200, 120000, .5, -.25, 1234567.5, 100, 60, "10:30"] and M._written(1234567 + 1000.0) == "1235567" and M._written(51.507351 + .01) == "51.517351" and M._written(-2.0) == "-2",
      [M._exactly(v) for v in ("1,200", "1,20,000", "0,5", "-0.25", "1,234,567.5", "100 %", 60, "10:30")])


class Fields:
    """A page with two number fields. slow: the focus is told a little later than the click. lost: this many first figures get lost after cmd+a."""
    def __init__(self, slow=0.0, lost=0, takes=True):
        self.all = [El("AXIncrementor", AXValue="800", AXDescription="Width", box=(0, 0, 50, 20)), El("AXIncrementor", AXValue="1,200", AXDescription="Height", box=(0, 40, 50, 20))]
        self.at, self.told, self.since, self.slow, self.lost, self.takes, self.keys, self.marked = 0, 0, 0.0, slow, lost, takes, [], False
    def go(self, n): self.told, self.at, self.since = self.at, n, time.monotonic()
    def focus(self): return self.all[self.told if time.monotonic() - self.since < self.slow else self.at]
    def click(self, x, y, *a): self.keys.append((x, y)); self.takes and self.go(1 if y > 30 else 0)
    def press_keys(self, k):
        self.keys.append("+".join(k)); self.marked = k == ["cmd", "a"]
        if k == ["tab"]: self.go(1 - self.at)
        if k == ["shift", "tab"]: self.go(1 - self.at)
    def type_text(self, t):
        self.keys.append(t); t, self.lost = t[self.lost:], 0; f = self.all[self.at]; f.d["AXValue"] = t if self.marked else f.d["AXValue"] + t; self.marked = False
was = {k: getattr(M, k) for k in ("get", "app_element", "frame", "number_field", "select_all", "AXUIElementSetAttributeValue", "_page")}, sd.D.__class__.actuator
where = [(7, "Cart (1)", "")]; M._page = lambda e: where[0]
M.AXUIElementSetAttributeValue = lambda e, name, value: page.go(page.all.index(e)) if name == "AXFocused" and e in page.all and page.takes else None
M.app_element = lambda pid: "app"; M.frame = lambda e: e.d.get("box"); M.get = lambda e, name: (page.focus() if name == "AXFocusedUIElement" else None) if e == "app" else e.d.get(name); M.select_all = lambda: page.press_keys(["cmd", "a"])
M.number_field = lambda name, told=False: types.SimpleNamespace(center=(20, 50) if name == "height" else (20, 10), value=page.all[name == "height"].d["AXValue"]); sd.D.__class__.actuator = property(lambda self: page)
def put(name, number, by=False, **how):
    global page; page = Fields(**how); M.SET.clear()
    try: M.set_number(name, number, by); told = ""
    except LookupError as exc: told = str(exc)
    return [f.d["AXValue"] for f in page.all], told
check("a second field, while the first still has the keyboard: the right one is read and set", put("height", "100", True, slow=.12) == (["800", "1300"], ""), page.keys)
check("... the click does not get there: said so, and no key is pressed", (got := put("height", "5", takes=False))[0] == ["800", "1,200"] and "did not go" in got[1] and all(isinstance(k, tuple) for k in page.keys), (got, page.keys))
check("a first figure that got lost: once more", put("width", "130", lost=1) == (["130", "1,200"], "") and page.keys.count("130") == 2, page.keys)
check("... what it had is kept for “go back”", (M.SET.get("name"), M.SET.get("was")) == ("width", "800"), M.SET)
for has in ("00:00", "00:00:00:00"): page = Fields(); M.SET.clear(); page.all[0].d["AXValue"] = has; M.set_number("width", "15:50", told=True); check(f"a time in place of {has}", page.all[0].d["AXValue"] == "15:50" and page.keys.count("15:50") == 1 and "tab" in page.keys, page.keys)
check("a time, however it is written", M._clock("15:50") == M._clock("00:15:50:00") == M._clock("15:50.00") == [15, 50] != M._clock("15:05"))
for told in ('set "Playhead time" to 15:50', 'set "Start" to 00:15:50:12', 'set "Price" to 1,200', 'set the "Scale" to "120"', 'set "Exposure" to -0.5'): check(f"{told} is a step", (got := sd.act_steps(told)) and got[0].label == told, got)
for told in ('set "Name" to Nora', 'set "Date" to 3/4', 'set "Scale" to 12:3'): check(f"{told} is none", not M.in_text(told))
page = Fields(); M.SET.clear(); M.set_number("width", "130")
page.keys.clear(); M.set_number("", "5", True); check("“5 more” in the field the keyboard is in: no click", page.all[0].d["AXValue"] == "135" and not any(isinstance(k, tuple) for k in page.keys), (page.all[0].d, page.keys))
steps = M.put_back("go back"); check("... then “go back” is about that, not about the page", steps is not None and "Width back at 130" in steps[0].label, (steps, M.SET)); page.keys.clear(); steps[0].run(); check("... and it is as before", page.all[0].d["AXValue"] == "130" and not any(isinstance(k, tuple) for k in page.keys), page.keys)
steps = M.put_back("undo that"); check("... a second “undo that”: the number set before that one", "width back at 800" in steps[0].label, (steps[0].label, M.SET)); steps[0].run(); check("... it is there again", page.all[0].d["AXValue"] == "800", page.all[0].d)
try: M.put_back("undo that")[0].run(); check("... a third has nothing left, and brings back nothing", False)
except M.Told as told: check("... a third has nothing left, and brings back nothing", "as it was" in str(told) and page.all[0].d["AXValue"] == "800", told)
M.set_number("width", "200"); check("a field that has the keyboard already is not clicked", page.all[0].d["AXValue"] == "200" and not any(isinstance(k, tuple) for k in page.keys), page.keys); page.go(1); check("... the keyboard went elsewhere by hand: “undo that” is about that", M.put_back("undo that") is None and M.put_back("i don't like that, go back") is not None)
for called in ("Quantity", ""):  # two rows of a cart, or two fields without a name: each gets its own number back
    page = Fields(); M.SET.clear(); [f.d.update(AXDescription=called) for f in page.all]; page.go(1); M.set_number("", "5"); page.go(0); M.set_number("", "3"); got = []
    for _ in range(2): M.put_back("go back")[0].run(); got.append([f.d["AXValue"] for f in page.all])
    check(f"two fields called {called!r}: “go back” twice, each has its own again", got == [["800", "5"], ["800", "1200"]], got)
page = Fields(); M.SET.clear(); M.set_number("", "5"); page.go(1); page.takes = False; page.keys.clear()
try: M.put_back("go back")[0].run(); check("... the field does not get the keyboard: said so, and nothing is typed", False)
except LookupError as exc: check("... the field does not get the keyboard: said so, and nothing is typed", "in front" in str(exc) and not page.keys, page.keys)
def drawn_anew(dy=0):
    """The page draws its fields anew after the number has changed; dy: further down."""
    global page; old, page = page, Fields(); page.at = page.told = None
    for new, was_ in zip(page.all, old.all): new.d.update(AXValue=was_.d["AXValue"], box=(0, was_.d["box"][1] + dy, 50, 20)); was_.d.pop("box")
    page.focus = lambda: None if page.at is None else page.all[page.at]
page = Fields(); M.SET.clear(); M.set_number("width", "5"); drawn_anew(); where[0] = (7, "Cart (2)", ""); step = M.put_back("go back"); step and step[0].run(); check("a cart draws its rows anew: “go back” finds the field again, and does not leave the page", step and page.all[0].d["AXValue"] == "800", (step, page.keys))
page = Fields(); M.SET.clear(); M.set_number("width", "5"); drawn_anew(); M.SET["box"] = (0, 300, 50, 20); check("... another place on the page: not that field", M.put_back("go back") is None)
page = Fields(); M.SET.clear(); M.set_number("width", "0"); drawn_anew(); page.all[0].d["AXValue"] = "4"; check("... the row is gone, and the next one stands there with its own number: left alone", M.put_back("go back") is None)
page = Fields(); M.SET.clear(); M.set_number("width", "5"); drawn_anew(); step = M.put_back("go back")[0]; page.all[0].d["AXValue"] = "4"
try: step.run(); check("... it changes in the last moment: said so, nothing typed", False)
except LookupError as exc: check("... it changes in the last moment: said so, nothing typed", "not certain" in str(exc) and page.all[0].d["AXValue"] == "4", str(exc))
page = Fields(); M.SET.clear(); M.set_number("width", "5"); page.go(1); where[0] = (7, "News", ""); check("... another tab: “go back” is about that", M.put_back("go back") is None); where[0] = (7, "Cart (1)", "")
check("the same page: by its address where that is known, else by its title without figures", M._same_page((7, "Cart (1)", ""), (7, "Cart (12)", "x")) and M._same_page((7, "Shop", "x/cart"), (7, "• Shop", "x/cart")) and not M._same_page((7, "Shop", "x/1"), (7, "Shop", "x/2")) and not M._same_page((7, "Red shoe", "x/p?id=5"), (7, "Blue shoe", "x/p?id=9")) and M._same_page((7, "Cart (1)", "x/cart"), (7, "Cart (2)", "x/cart?up=1")) and not M._same_page((7, "Shop", ""), (8, "Shop", "")))
target_was, sd.D.target = sd.D.target, lambda: types.SimpleNamespace(id=7, app="Google Chrome", title="Shop"); outer = El("AXWebArea", AXURL="https://a.example/cart?n=1#top"); inner = El("AXWebArea", AXURL="https://b.example/form", AXParent=outer); check("... the address is that of the page, not of a frame in it", was[0]["_page"](El("AXTextField", AXParent=inner)) == (7, "Shop", "https://a.example/cart?n=1"), was[0]["_page"](El("AXTextField", AXParent=inner))); del sd.D.target
M.SET.clear(); page = Fields(); page.all[0].d.update(AXSelectedText="800"); page.go(1); M.set_number("width", "130"); check("right after a click the selection told is an old one: cmd+a all the same", "cmd+a" in page.keys and page.all[0].d["AXValue"] == "130", page.keys)
page = Fields(); page.all[0].d.update(AXSelectedText="800"); check("all of the field is selected already: no second cmd+a", (M._all_marked(page.all[0]), M._all_marked(page.all[1])) == (True, False)); M.set_number("", "130"); check("... so that no figure is lost", page.keys[0] == "130", page.keys)
label = El("AXStaticText", AXValue="Exposure"); page.all[1].d.pop("AXDescription"); page.all[1].d["AXTitleUIElement"] = label; check("the name of a field is what stands beside it", M._called(page.all[1]) == "Exposure"); M.SET.clear()
for k, v in was[0].items(): setattr(M, k, v)
sd.D.__class__.actuator = was[1]

# on the way to a field its text goes over: the keys that were typed must have arrived
class Late:
    def __init__(self): self.at = time.monotonic()
    def value(self): return ("Dear Sam, first li" if time.monotonic() - self.at < .06 else "Dear Sam, first line and more")
late = Late(); box = El("AXTextArea"); was = M.get, M.app_element; M.app_element = lambda pid: "app"; M.get = lambda e, name: (box if name == "AXFocusedUIElement" else None) if e == "app" else late.value() if name == "AXValue" else e.d.get(name)
M.SENT.update(text="first line and more", at=time.monotonic()); M.keys_arrived(); took = time.monotonic() - late.at; check("typed text is waited for before something else is selected", .06 <= took < 1 and late.value().endswith("more"), took)
began = time.monotonic(); M.keys_arrived(); check("... once", time.monotonic() - began < .06); M.SENT.update(text="never comes", at=time.monotonic()); began = time.monotonic(); M.keys_arrived(.1); check("... and not for ever", time.monotonic() - began < 1); M.get, M.app_element = was

# where what they ask for is written
was = sd.D.target, M.writing_place; M.writing_place = lambda pid=None: "Message body"; ahead = {"app": "Google Chrome", "title": "Notes on the trip - Google Docs"}; sd.D.target = lambda: types.SimpleNamespace(pid=7, **ahead)
for said, here in (("write a haiku about the product", True), ("write an email to Andrew", False), ("write a message to Mama on WhatsApp", False), ("write a haiku in Notes", False), ("write a list of ideas on my screen", False), ("put a list of ideas on the screen", False)):
    check(f"{said!r} goes " + ("into the text the keyboard is in" if here else "somewhere else"), (sd.writes_here(said) is not None) == here)
ahead["title"] = "Compose Mail"; check("... a mail to somebody, in an open mail: there", sd.writes_here("write a mail to Andrew") == "Message body"); ahead["app"] = "Terminal"; check("... never into a terminal", sd.writes_here("write a haiku") is None)
sd.D.target, M.writing_place = was

# a page that Chrome tells nothing of: its button is read in the picture (play2048.co while its adverts load, 2026-12-24)
was = {k: getattr(sd, k) for k in ("read_spot", "page_is_told", "in_front")}, sd.D.snapshot, sd.D.__class__.actuator; clicks = []; asked = []; sd.D.snapshot = lambda *a, **k: types.SimpleNamespace(elements=[]); sd.in_front = lambda: ("Google Chrome", "2048")
window_was, sd.D.target = sd.D.target, lambda: types.SimpleNamespace(app="Google Chrome", title="2048", pid=7, id=1, box=(0, 0, 900, 500))
sd.D.__class__.actuator = property(lambda self: types.SimpleNamespace(click=lambda x, y, *a: clicks.append((x, y)), move=lambda *a: None)); told = {"page": False}; sd.page_is_told = lambda: told["page"]
sd.read_spot = lambda *names: (asked.append(names), sd.Spot(50 * len(asked), 9, names[0]) if len(asked) < 3 else None)[1]
sd._new_game(); check("New Game and its “Are you sure?” by eye", clicks == [(50, 9), (100, 9)] and asked[0][0] == "New Game" and asked[1] == ("Start New Game",), (clicks, asked[:3]))
told["page"] = True; clicks.clear(); asked.clear()
try: sd._new_game(); check("... a page that is told and has none: said so, without reading the picture", False)
except LookupError: check("... a page that is told and has none: said so, without reading the picture", not asked and not clicks, asked)
for k, v in was[0].items(): setattr(sd, k, v)
sd.D.snapshot, sd.D.__class__.actuator = was[1:]; sd.D.target = window_was
lines = [{"text": "Game over!", "x": .4, "y": .3, "w": .2, "h": .05}, {"text": "Play Again", "x": .4, "y": .5, "w": .2, "h": .05}]; check("the first of several words that is there", sd.written_match("New Game", lines) is None and sd.written_match("Play Again", lines)[2] == "Play Again")

# what can only be seen gets a picture along
for said, sees in (("write an email to everyone on the team", False), ("what's the name of the man who invented the telephone", False), ("write that this is great", False), ("this is important, highlight it", False), ("this is my address, put it in the form", False),
                   ("this is Andrew, write him an email", False), ("write his name above his head", True), ("put a name above the man on the left", True), ("write Luke next to his face", True), ("This is Luke on the left, put a label above his head.", True), ("circle the man with the hat", True), ("put a crown on her", True), ("draw an arrow to his face", True), ("write that in red", False),
                   ("draw what we talk about", False), ("underline every Blackbird", False), ("write it to Andrew", False), ("put the playhead at 15 minutes", False),
                   ("put milk on my shopping list", False), ("put a meeting on my calendar at five", False), ("what is the name of the song on my playlist", False), ("write Luke on his shirt", True), ("put a name on everyone", True), ("write a number over each door", True)):
    check(f"needs a picture: {said!r}: {sees}", sd.needs_seeing(said) == sees)
for said in ("draw an arrow to his face", "draw a crown on his head", "draw a circle around the man", "draw a hat on Luke's head"): check(f"for the pen, not for Blender: {said!r}", not sd.wants_drawing(said, "QuickTime Player", "film") and sd.wants_drawing("draw a hat"))
with_it = "news " + (sd.WithPicture.of("note ", "PIC") + "ask"); check("the picture stays with the request, whatever is put before or after it", with_it == "news note ask" and with_it.picture == "PIC")
wrote = []; mind = object.__new__(sd.Haiku); mind.write_lock = threading.Lock(); mind.proc = types.SimpleNamespace(stdin=types.SimpleNamespace(write=wrote.append, flush=lambda: None))
mind._send(with_it); mind._send("plain"); sent = [json.loads(w)["message"]["content"] for w in wrote]
check("... and goes to Haiku as a picture and the words; without one, only the words", [c["type"] for c in sent[0]] == ["image", "text"] and sent[0][0]["source"]["data"] == "PIC" and sent[0][1]["text"] == "news note ask" and sent[1] == "plain", sent)

# "find the spot where ..., and pause it there": through the film in seconds
target_was = sd.D.target; film = types.SimpleNamespace(app="QuickTime Player", title="Concert.mp4", box=(0, 0, 900, 500), pid=7, id=1, focused=True); sd.D.target = lambda: film
for said, steps in (("Find the spot where the man with sunglasses is on stage, and pause it there.", ["find 'the man with sunglasses is on stage' in the film", "pause the film"]), ("go to the part where he falls", ["find 'he falls' in the film"]),
                    ("jump to the moment when the goal is scored and stop there", ["find 'the goal is scored' in the film"]), ("pause it there", ["pause the film"])):
    got = sd.split_plan(said); check(f"at once: {said!r}", [s.label for s in got[0]] == steps and not got[2], got)
from PIL import Image
place, clicks, stills, shown = {"at": 0.0}, [], [], {"answer": [5]}
slider, was = El("AXSlider"), {k: getattr(M, k) for k in ("_film_slider", "children", "get", "_runs", "_SPOTTER", "frame", "pause_film")}
M._film_slider = lambda *a: (slider, (100.0, 400.0, 320.0, 16.0), 60.0); M.children = lambda e: []; M.get = lambda e, name: place["at"]; M._runs = lambda *a: False; M.frame = lambda e: (100.0, 400.0, 320.0, 16.0); paused = []; M.pause_film = lambda *a: paused.append(len(clicks))
def seek(x, y): place["at"] = (x - 100) / 320 * 60; clicks.append(round(place["at"], 1))
sd.D.__class__.actuator = property(lambda self: types.SimpleNamespace(click=seek, press_keys=lambda k: None, move=lambda *a: None))
image_was, sd.window_image = sd.window_image, lambda box: Image.new("RGB", (320, 180), (int(place["at"] * 4), 40, 90))
class Judge:
    proc = types.SimpleNamespace(poll=lambda: None)
    def pick(self, picture, words): stills.append(words); return shown["answer"].pop(0)
M._SPOTTER = [Judge()]
M.find_scene("a man with sunglasses"); check("sixteen looks through the whole film, then the one that was picked", len(clicks) == 17 and clicks[0] < 3 and clicks[15] > 57 and clicks[-1] == clicks[4] and stills == ["a man with sunglasses"], clicks); check("... paused before that, so that it does not run on meanwhile", paused == [0], paused)
clicks.clear(); shown["answer"] = [0, 3]; M.find_scene("x"); check("in none of them: the places in between are looked at", len(clicks) == 33 and clicks[16] < clicks[0] and clicks[-1] == clicks[18], clicks)
clicks.clear(); place["at"] = 30.0; shown["answer"] = [0, 0, 0, 0]
try: M.find_scene("a whale"); told = ""
except M.Told as t: told = str(t)
check("not there: it says so, and the film stands where it stood", "did not find" in told and abs(clicks[-1] - 30) < 0.5, (told, clicks[-1:]))
def seeking(answer):
    clicks.clear(); place["at"] = 30.0; shown["answer"] = answer
    try: M.find_scene("a whale"); return ""
    except LookupError as exc: return str(exc)
told = seeking([None, 1]); check("no answer about the pictures is not “not found”: back to where it stood, and said so", "no answer" in told and len(clicks) == 17 and abs(clicks[-1] - 30) < 0.5, (told, len(clicks)))
picture, sd.window_image = sd.window_image, lambda box: None; told = seeking([1]); check("no picture: nothing is clicked", "no picture" in told and not clicks, (told, clicks)); sd.window_image = picture
other = types.SimpleNamespace(**(vars(film) | {"id": 2, "title": "Mail"})); sd.D.target = lambda: film if len(clicks) < 5 else other
told = seeking([1]); check("another window or tab came to the front: no more clicks", "came to the front" in told and len(clicks) == 5, (told, len(clicks))); sd.D.target = lambda: film
M.frame = lambda e: (100.0, 400.0 - 300 * (len(clicks) >= 5), 320.0, 16.0); told = seeking([1]); check("... nor when the page was scrolled", len(clicks) == 5 and told, (told, len(clicks)))
page = types.SimpleNamespace(app="Google Chrome", title="Street food in Delhi - YouTube", box=(0, 0, 900, 500), pid=7, id=1, focused=True); sd.D.target = lambda: page
for said, film_search in (("show me the part where the cook tastes it", True), ("find the moment when he falls", True), ("find a place in the video where they eat", True), ("find a place with good food", False), ("show me the part where I subscribe", False),
                          ("show me the place where I can turn on subtitles", False), ("go to the section with the comments", False), ("show me the time of the video", False), ("find a time when Luke is free", False), ("look for a place with good food", False)):
    got = sd.split_plan(said); check(f"on YouTube {said!r} " + ("looks through the film" if film_search else "is not about a moment of the film"), any("in the film" in s.label for s in got[0]) == film_search, got)
for said, n in (("find the part where he scores and like the video", 2), ("find the part where he scores and scroll down to the comments", 2), ("find the part where they unlock the gate and open the door", 1)):
    got = [p for p in sd._pieces(said)]; check(f"{said!r}: {n}", len(got) == n, got)
for said in ("find the part where the players go back to the dressing room", "find the part where they wake up and go back to sleep", "go to the part where users click the export button", "find the part where he says like and subscribe", "find the part where people watch the sunset", "find the scene where the dogs play the piano", "find the moment where the kids open the presents", "find the part where they sit down and play chess"):
    check(f"in one piece: {said!r}", sd.split_clauses(said) == [said], sd.split_clauses(said))
check("... but what is to be done then is cut off", sd.split_clauses("Find the part where he falls and pause it there")[1:] == ["pause it there"], sd.split_clauses("Find the part where he falls and pause it there"))
sd.D.target = lambda: None; check("no window in front: no film, and no crash", M.film_in_front() is False)
for k, v in was.items(): setattr(M, k, v)
sd.window_image, sd.D.target = image_was, target_was; sd.D.__class__.actuator = sd.D.__class__.actuator_was

# a game goes on by itself until you say stop
rounds = []
class Mind(types.SimpleNamespace):
    acted = stalled = False
    def interrupt(self): pass
    def renew(self): pass
mind = Mind(trace={})
def play(text, out, note):
    rounds.append((text, note)); time.sleep(0.03)
    mind.trace = {"steps": ["act press left → press down"], "ok": True, "tools": 1, "reply": ""} if "scroll" not in text else mind.trace
quiet = types.SimpleNamespace(line=lambda *a: None)
live = sd.Live(play, mind, quiet)
live.submit("Now play it yourself"); until(lambda: len(rounds) >= 3)
check("Haiku ended its turn: it is asked to go on", len(rounds) >= 3 and "without a word in between" in rounds[0][1] and rounds[1][1] == sd.ON_AND_ON, rounds[:3])
live.submit("open safari"); until(lambda: any(t == "open safari" for t, _ in rounds)); time.sleep(0.2); n = len(rounds)
check("... something else ends it", rounds[-1][0] == "open safari" and len(rounds) == n, rounds[-2:])
rounds.clear(); live.submit("Now play it yourself"); until(lambda: len(rounds) >= 2); live.submit("stop"); time.sleep(0.1); n = len(rounds); time.sleep(0.2)
check("... and stop does", len(rounds) == n, (n, len(rounds)))
rounds.clear(); live.submit("keep scrolling"); time.sleep(0.25)
check("what a quick command did is done once", len(rounds) == 1, rounds)

# Claude did not answer: what waited meanwhile is not done out of nowhere later on
heard, asked = [], []
def silent(text, out, note):
    asked.append(text); time.sleep(0.15); mind.trace = {"steps": [], "ok": False, "tools": 0, "reply": "", **({"silent": True} if "poem" in text else {})}
live = sd.Live(silent, mind, types.SimpleNamespace(line=heard.append))
live.submit("write a poem"); time.sleep(0.05); live.submit("then send it"); live.submit("and close the window"); until(lambda: any("Not done" in l for l in heard))
check("Claude is silent: what waited is dropped, and named", asked == ["write a poem"] and "then send it" in heard[-1] and not live.busy(), (asked, heard))
live.submit("open safari"); until(lambda: len(asked) > 1); check("... what you say next is done", asked[-1] == "open safari", asked)

print(f"\n{ok} ok, {fail} wrong")
sys.stdout.flush(); os._exit(bool(fail))
