"""Typing finds the text box itself when there is just one, the "that" of "type that I'm late" is not typed, "delete what you have written" takes out only
that, and talk that asks for nothing gets no answer (2026-12-31). A pretend window, keyboard and Claude: nothing here touches the screen."""
import importlib.util, os, sys, time, types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ["BLACKBIRD_PEN"] = "off"
sys.argv = ["blackbird.py"]
spec = importlib.util.spec_from_file_location("blackbird", str(ROOT / "blackbird.py"))
sd = importlib.util.module_from_spec(spec); spec.loader.exec_module(sd)
right = wrong = 0


def check(name, ok, more=""):
    global right, wrong
    right += bool(ok); wrong += not ok
    print(("✓ " if ok else "✗ ") + name + ("" if ok else f"   {more}"), flush=True)


def box(name, x=100, y=700, w=600, h=40, role="textbox", **more):
    return types.SimpleNamespace(name=name, role=role, box=(x, y, w, h), center=(x + w // 2, y + h // 2), **{"visible": True, "enabled": True, **more})


class Window:
    """What is in front, where the keyboard is, and what stands in the field."""
    def __init__(self): self.set([])
    def set(self, elements, app="Parley", title="Parley", at=None, text="", takes=True, late=None):
        self.elements, self.app, self.title, self.at, self.text, self.takes, self.late = elements, app, title, at, text, takes, late
        self.clicks, self.keys, self.began = [], [], time.monotonic()
        sd.LAST_KIND.update(kind="", at=0.0, new_tab=False); sd.TYPED["text"] = ""
        return self
    def in_text(self):
        if self.late is not None and time.monotonic() - self.began > self.late: self.at = self.at or "late"
        return self.at is not None
    def press_keys(self, keys):
        self.keys.append("+".join(keys))
        if keys == ["backspace"]: self.text = ""
    def type_text(self, text): self.text += text


w = Window()
target = lambda: types.SimpleNamespace(app=w.app, title=w.title, pid=7, id=1, bundle="", focused=True)
sd.D.target = target; sd.D.focus_target = lambda: None; sd.D.snapshot = lambda *a, **k: types.SimpleNamespace(elements=w.elements)
type(sd.D).actuator = property(lambda self: w)
sd.in_front = lambda: (w.app, w.title); sd.may_control = lambda: True; sd.before_input = lambda step: None; sd.clear_spot = lambda spot: None
sd.front_browser = lambda: "Google Chrome" if w.app == "Google Chrome" else None
sd.MAC.in_text_field = lambda: w.in_text(); sd.MAC.holds = lambda: w.text if w.at else None; sd.MAC.keys_arrived = lambda *a: None
sd.MAC.select_all = lambda: w.keys.append("all"); sd.MAC.stands_there = lambda text: w.text.endswith(text)
def _click(name):
    def run(spot=None): w.clicks.append(name); w.at = name if w.takes else None
    return types.SimpleNamespace(run=run)
sd._click = _click

# ---- the only box
prompt, search, address = box("Prompt"), box("Search chats", y=60, w=200, h=28), box("Address and search bar", y=40)
def finds(*elements, **k): w.set(list(elements), **k); spot = sd.into_the_box(); return spot and spot.name, w.clicks, w.keys
check("one box: it is clicked", finds(prompt) == ("Prompt", ["Prompt"], []), finds(prompt))
check("a search field and the address beside it do not count", finds(search, prompt, address)[0] == "Prompt", finds(search, prompt, address))
check("text stands there already: to its end", finds(prompt, text="Hello Sam") == ("Prompt", ["Prompt"], ["cmd+down"]), finds(prompt, text="Hello Sam"))
check("two boxes: Claude has to look", finds(box("Subject", y=200), box("Message body", y=300, h=300)) == (None, [], []))
check("a box within a box is one", finds(box("", y=690, h=80), prompt)[0] is not None)
check("only a search on the page: that one", finds(search, address)[0] == "Search chats")
check("only the address: none", finds(address)[0] is None and finds()[0] is None)
check("hidden, switched off or tiny ones do not count", finds(box("A", visible=False), box("B", enabled=False), box("C", w=60), prompt)[0] == "Prompt")
check("a table: none is clicked", finds(search, app="Numbers", title="Budget")[1] == [] and finds(search, app="Google Chrome", title="Budget - Google Sheets")[1] == [])
check("the click did not bring the keyboard there: none", finds(prompt, takes=False)[0] is None)
def covered(spot): raise LookupError("covered by a sheet")
keep, sd.clear_spot = sd.clear_spot, covered; check("something lies over it: not clicked", finds(prompt) == (None, [], [])); sd.clear_spot = keep

# ---- typing by the rules
def does(said, *elements, just=False, **k):
    w.set(list(elements), **k)
    if just: sd.LAST_KIND.update(kind="click", at=time.monotonic())
    return sd.run_fast(sd.plan(said), lambda line: None)
check("“type …” with the keyboard elsewhere: the box is clicked first", does("type hello there", prompt) is None and w.clicks == ["Prompt"] and w.text == "hello there", (w.clicks, w.text))
check("the keyboard is in a text: no click", does("type hello there", prompt, at="Note") is None and w.clicks == [] and w.text == "hello there", (w.clicks, w.text))
check("just clicked, and the keyboard comes a little later: no click", does("type hello there", prompt, just=True, late=0.15) is None and w.clicks == [] and w.text == "hello there", (w.clicks, w.text))
error = does("type hello there", box("Name", y=200), box("City", y=300), app="Google Chrome"); check("a page with several: nothing is typed, Claude gets it", bool(error) and w.text == "", (error, w.text))
check("a key of a game is pressed as ever", does("type w", app="Google Chrome") is None and w.text == "w", w.text)

# ---- "type that ..."
def words(said): return sd.typed_words(said)[0]
for said, text in {"type that I'll be ten minutes late": "I'll be ten minutes late", "type that it looks better now": "it looks better now", "type that everything is ready": "everything is ready",
                   "type that the picture is too dark": "the picture is too dark", "type that yes we can do that": "yes we can do that", "type that make the title bigger": "make the title bigger",
                   "type that will the shop be open": "will the shop be open", "type that, we meet at nine": "we meet at nine",
                   "type that last photo was the best": "that last photo was the best", "type that's it for today": "that's it for today", "type that is not true": "that is not true", "type hello Sam": "hello Sam"}.items():
    check(f"“{said}”", words(said) == text, words(said))
for said in ("type that", "type that again", "type that in the box", "type that please", "type that the same way", "write that we meet at nine"):
    check(f"“{said}” is for Claude, as before", not sd.plan(said), sd.plan(said))
for said in ("type that I'll be ten minutes late", "type that make the title bigger"):
    check(f"“{said}” is done at once", [s.kind for s in sd.plan(said) or []] == ["type"], sd.plan(said))

# ---- what is said next goes on with the text for an assistant, as long as it stands there unsent
def goes_on(said, ago=5.0, there=True, app="Claude", typed="The lake is too dark in this picture."):
    w.set([], app=app, title=app, at="Prompt", text=typed if there else ""); sd.TYPED.update(text=typed, at=time.monotonic() - ago, app=app, left="")
    got = sd.dictation(said); sd.TYPED["text"] = ""; return got
for said in ("make the water a bit brighter and keep the trees", "like the one we did last week", "who is it for", "what about the boat in the corner"):
    check(f"“{said}” goes on with it", goes_on(said) == f" {said}", goes_on(said))
    check("... not when it has been sent, nor in another app", goes_on(said, there=False) is None and goes_on(said, app="Notes") is None, (said, goes_on(said, there=False), goes_on(said, app="Notes")))
check("“do the same for the second picture” too", goes_on("do the same for the second picture") is not None)
check("a whole sentence after 40 s too", goes_on("The trees on the left are fine now", ago=40) is not None and goes_on("The trees on the left are fine now", ago=40, there=False) is None)
check("... but no scrap, and not after two minutes", goes_on("the trees", ago=40) is None and goes_on("The trees on the left are fine now", ago=120) is None)
for said in ("why have you closed it", "what time is it", "make the window bigger", "click on the blue one", "close the sidebar", "what does this page say", "open another tab", "how did you find it", "turn the volume down", "play some music"):
    check(f"“{said}” is for blackbird", goes_on(said) is None, goes_on(said))

# ---- "delete what you have written"
def deletes(there, *wrote, app="Parley", sent=False, ago=0.0):
    w.set([prompt], at="Prompt", text=there); sd.WROTE.update(text="", at=0.0, app="", sent=False, all="")
    for text in wrote: sd.wrote(text, sent)
    sd.WROTE["app"] = app; sd.WROTE["at"] -= ago
    return sd.run_fast(sd.plan("delete what you have written"), lambda line: None), w.text
check("only what was typed stands there: gone", deletes("The lake was cold.", "The lake was cold.") == (None, "") and w.keys == ["all", "backspace"], (w.text, w.keys))
check("after an older text that has gone since: only this one counts", deletes("We swam anyway, all of us.", "The lake was cold.", "We swam anyway, all of us.") == (None, ""), w.text)
check("the app has put a word right: still only that", deletes("the lake was very cold and we all swam anyways yesterday", "the lake was very cold and we all swam anyway yesterday") == (None, ""), w.text)
check("typed in two goes: both", deletes("The lake was cold. We swam anyway.", "The lake was cold.", "We swam anyway.") == (None, ""), w.text)
for name, args, more in (("there is more of theirs", ("Dear Anna, thank you for the long letter. The lake was cold.", "The lake was cold."), {}), ("something else", ("Dear Anna", "The lake was cold."), {}), ("their own words, the same ones in another order", ("Cold was the lake.", "The lake was cold."), {}), ("two words of theirs before a long one", ("Hi Anna, " + "the lake was cold and we swam anyway " * 4, "A walk in the woods.", "the lake was cold and we swam anyway " * 4), {}), ("two words of theirs before it", ("Hi Anna! The lake was cold.", "The lake was cold."), {}),
                         ("another app", ("The lake was cold.", "The lake was cold."), {"app": "Notes"}), ("sent already", ("The lake was cold.", "The lake was cold."), {"sent": True}),
                         ("an hour ago", ("The lake was cold.", "The lake was cold."), {"ago": 3600}), ("nothing was typed", ("The lake was cold.",), {})):
    error, left = deletes(*args, **more); check(f"{name}: nothing is deleted, Claude looks", bool(error) and left == args[0], (error, left))
for said in ("delete whatever you wrote", "delete everything that you typed", "please delete what you have written", "remove the text you typed", "delete what I just typed", "take back what you wrote"):
    check(f"“{said}”", [s.label for s in sd.plan(said) or []] == ["delete what was typed"], sd.plan(said))
for said in ("delete everything", "clear the text", "delete all of it"):
    check(f"“{said}”: the same, when only that stands there", [s.label for s in sd.plan(said) or []] == ["delete what was typed"], sd.plan(said))
w.set([prompt]); sd.WROTE.update(text="", at=0.0, app="", sent=False, all=""); error = sd.run_fast(sd.plan("delete everything"), lambda line: None)
check("... nothing was typed before: not even a click, Claude looks", bool(error) and w.clicks == w.keys == [], (error, w.clicks, w.keys))
for said in ("delete everything in the folder", "delete all the files", "delete you typed", "delete what is written there", "delete the message you sent"):
    check(f"“{said}” is something else", [s.label for s in sd.plan(said) or []] != ["delete what was typed"], sd.plan(said))

# ---- talk that asks for nothing
def note(said, acted=-1e9, answer=False, dictates=False, standing=None):
    w.set([], app="Google Chrome", title="Why cats purr"); v = object.__new__(sd.Voice); v.told_at = -1e9
    v.live = types.SimpleNamespace(standing=standing, taking=None, acted_at=acted, expects_answer=lambda: answer, dictates=lambda text: dictates)
    return v._small_talk(said)
for said in ("He went to the market with his brother", "Look at this, it has real wood inside", "How cool is that", "Check this out everyone", "Next up is the soup", "Sorry about last night", "What a lovely thing to say", "Extra cheese"):
    check(f"“{said}”: Claude may stay silent", note(said) == sd.Voice.TALK, note(said))
for said in ("Open YouTube", "Look at this page and tell me what it says", "Check this file for mistakes", "What a haiku is?", "Can you make the text bigger", "Search for a red bicycle", "Hello", "Watch this video for me", "Scroll down", "Hey Blackbird, he went home"):
    check(f"“{said}”: as ever", note(said) == "", note(said))
talk = "He went to the market with his brother"
check("just after something was done, it may be about that", note(talk, acted=time.monotonic() - 5) == "")
check("an answer, a dictation, a standing instruction: as ever", note(talk, answer=True) == note(talk, dictates=True) == note(talk, standing={"text": "x"}) == "")
check("the note leaves a request, an answer and a text possible", all(word in sd.Voice.TALK for word in ("request", "answer", "text", "single dot")))


class Quiet:
    lines = []
    def line(self, text): self.lines.append(str(text))
    def __getattr__(self, name): return lambda *a, **k: None
class NoClaude:
    acted = stalled = False; proc = None; trace = {}
    def __getattr__(self, name): return lambda *a, **k: None
def alone(said, since=1000.0, reply="", asked=False):
    got = []
    def handle(text, out, note=""): got.append(text)
    handle.ask = lambda text, out, note="": got.append(text); handle.compose = lambda text, extra="": text
    live = sd.Live(handle, NoClaude(), Quiet()); now = time.monotonic()
    live.acted_at = now - since; sd.LAST_KIND.update(kind="", at=now - since); sd.LAST.update(reply=reply, at=now - since)
    if asked: live.asked_at = now
    live.submit(said, heard=True); end = time.monotonic() + 1.0
    while (live.busy() or time.monotonic() < end - 0.9) and time.monotonic() < end: time.sleep(0.005)
    return got
check("“Yeah” when nothing was asked: nothing happens", alone("Yeah.") == [] and alone("No no.") == [], (alone("Yeah."), alone("No no.")))
check("... but it counts as the answer to a question", alone("Yeah.", asked=True) != [] and alone("Yes.", since=200, reply="Send it?") != [])
check("... and soon after something was done", alone("No.", since=10) != [])
check("“Next” and “Open Notes” are done", alone("Open Notes.") != [])

print(f"{right} right, {wrong} wrong")
sys.stdout.flush(); os._exit(1 if wrong else 0)
