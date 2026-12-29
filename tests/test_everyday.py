"""What went to Haiku without need, or wrong, for a while: "No" to an offer, a button heard nearly right, a chat by its name,
words nobody could make out. No microphone, no Haiku, nothing on your screen."""
import importlib.util, os, sys, tempfile, time, types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ["BLACKBIRD_PEN"] = "off"
sys.argv = ["blackbird.py"]
spec = importlib.util.spec_from_file_location("blackbird", str(ROOT / "blackbird.py"))
sd = importlib.util.module_from_spec(spec); spec.loader.exec_module(sd)
sd.LIVE_DIR = Path(tempfile.mkdtemp(prefix="ske", dir="/tmp"))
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


class E:
    def __init__(self, role, name, x=10, y=10, visible=True, enabled=True):
        self.role, self.name, self.visible, self.enabled, self.box, self.center = role, name, visible, enabled, (x, y, 100, 20), (x + 50, y + 10)


clicks, screen, front = [], [], types.SimpleNamespace(app="Claude", title="Claude", pid=7, id=1, bundle="", box=(0, 0, 900, 900), focused=True)
real = sd.D
class Desk:
    actuator = types.SimpleNamespace(click=lambda x, y, *more: clicks.append((x, y)), press_keys=lambda keys: None)
    def __getattr__(self, name): return getattr(real, name)
    def target(self): return front
    def snapshot(self): return types.SimpleNamespace(elements=screen)
sd.D = Desk()
sd.in_front = lambda: (front.app, front.title)
sd.read_spot = lambda *words: None
sd.MAC.close_panel = lambda: False
labels = lambda text: [s.label for s in sd.plan(text) or []]

# ---- a button heard nearly right
def near(said, *names, role="button"):
    screen[:] = [E(role, n) for n in names]
    got = sd.sounds_like(said, screen)
    return got.name if got else None
check("“Fix body” is “Fix both”", near("Fix body", "Fix both", "Cancel") == "Fix both")
for said, names in [("Fix body", ("Fix both", "Fix bolt")), ("Sign in", ("Sign up",)), ("Log in", ("Log out",)), ("Step 1001", ("Step 1002",)), ("Send male", ("Send mail",)), ("Delete fine", ("Delete file",)),
                    ("Turn on", ("Turn off",)), ("body", ("both",)), ("Close account", ("Close accounts",)), ("Fix body", ("Fix that",)), ("Buy shoes", ("Buy shows",)), ("Confirm orders", ("Confirm order",))]:
    check(f"no guess: {said} / {', '.join(names)}", near(said, *names) is None, near(said, *names))
check("a text on the page is no button", near("Fix body", "Fix both", role="text") is None)
screen[:] = [E("button", "Fix both", 200, 300)]
t = time.monotonic(); spot = sd.find_spot("Fix body", wait=0.0); check("found by a click", spot.name == "Fix both", spot)
screen[:] = [E("button", "Fix both"), E("button", "Fix body")]; check("the very name comes first", sd.find_spot("Fix body", wait=0.0).name == "Fix body")
sd.MCP_MODE = True; screen[:] = [E("button", "Fix both")]; sd._locate_by_picture = lambda *a: {"ok": False}
try: sd.find_spot("Fix body", wait=0.0); check("Haiku's own clicks are never guessed", False)
except LookupError: check("Haiku's own clicks are never guessed", True)
sd.MCP_MODE = False

# ---- a chat by its name
chats = ["New session", "Trip to Kerala", "Trip budget", "The things that I'm saying. The.", "Garden plan open-source alternatives", "Old bicycle repair", "Budget"]
def chat(said):
    clicks.clear(); screen[:] = [E("link", n, 11, 40 * i) for i, n in enumerate(chats)] + [E("combobox", f"More options for {n}", 240, 40 * i) for i, n in enumerate(chats)] + [E("button", "Garden plan open-source alternatives", 500, 5)]
    steps = sd.plan(said)
    if not steps or steps[0].data != "chat": return "haiku"
    try: steps[0].run()
    except LookupError as exc: return "haiku after a look"
    return chats[(clicks[0][1] - 10) // 40]
for said, want in [("Open the Trip to Kerala chat", "Trip to Kerala"), ("Open Garden plan open-source chart", "Garden plan open-source alternatives"), ("Open the things that I am saying, Chad", "The things that I'm saying. The."),
                   ("switch to the budget chat", "Budget"), ("go to my old bicycle conversation", "Old bicycle repair"), ("open the trip chat", "haiku after a look"), ("open the zebra chat", "haiku after a look"),
                   ("open the kerala trip chat", "Trip to Kerala"), ("open the last pinned chat", "haiku"), ("open the first chat", "haiku"), ("open Claude chat", "haiku"), ("open my new chat", "haiku"), ("open the other chat", "haiku"),
                   ("open a chat", "haiku"), ("open the previous conversation", "haiku")]:
    got = chat(said); check(f"chat: {said}", got == want, got)
screen[:] = [E("link", "Trip to Kerala", 700, 80)]; clicks.clear()
try: sd.plan("open the Trip to Kerala chat")[0].run(); check("a link in the conversation is not the list", False, clicks)
except LookupError: check("a link in the conversation is not the list", clicks == [])
check("“new chat” is still a new chat", [s.data for s in sd.plan("open a new chat") or []] == [["cmd", "n"]], labels("open a new chat"))
front.app = "Google Chrome"; check("in a browser Haiku looks", chat("open the Budget chart") == "haiku")

# ---- other everyday words
for said, want in [("scroll up in the chat", "scroll up 5"), ("scroll down on the page", "scroll down 5"), ("scroll down a little in the list", "scroll down 2"), ("scroll up", "scroll up 5")]:
    check(f"instant: {said}", labels(said) == [want], labels(said))
check("“scroll up on Finder” with another app in front: Haiku", not sd.plan("scroll up on Finder"))
check("another Chrome window", [s.kind for s in sd.plan("Open another Google Chrome window") or []] == ["open", "keys"] and sd.plan("Open another Google Chrome window")[1].data == ["cmd", "n"], labels("Open another Google Chrome window"))
check("hard refresh", [s.data for s in sd.plan("Hard refresh") or []] == [["cmd", "shift", "r"]])
front.app = "TextEdit"; check("... only in a browser", not sd.plan("Hard refresh")); front.app = "Google Chrome"
check("YouTube Studio", [s.data for s in sd.plan("Go to YouTube Studio") or []] == ["https://studio.youtube.com"], labels("Go to YouTube Studio"))
check("“Upload a video” is a button", [s.data[0].lower() for s in sd.plan("Click on Upload a video") or []] == ["upload a video"], labels("Click on Upload a video"))
for said in ["click on the video", "click on that link", "click the first video", "click add this video"]:
    check(f"which one? Haiku looks: {said}", not [s for s in sd.plan(said) or [] if s.kind == "click"], labels(said))

# ---- a name with full stops in it, clicked by Haiku
sd.known_look = lambda: {4: ("link", "The things that I'm saying. The.", (0, 0, 1, 1))}
got = sd.act_steps("click The things that I'm saying. The."); check("one name, one click", got and len(got) == 1 and got[0].kind == "click" and got[0].data[0].startswith("The things that I'm saying"), got)
got = sd.act_steps("click Save, then press enter"); check("two commands stay two", got and [s.kind for s in got] == ["click", "keys"], got)

# ---- Whisper had only the end
for whisper, apple, sure, want in [("Pinned chat.", "open the last pin chat", -0.87, "open the last Pinned chat."), ("Pinned chat.", "open the last pin chat", -0.2, "Pinned chat."), ("Next tab.", "go to the next tab", -0.9, "go to the next tab"),
                                   ("Close tab.", "open the clothes tab", -0.9, "Close tab."), ("The mail.", "send the mail", -0.9, "The mail."), ("Red car.", "open the garden bar", -0.9, "Red car.")]:
    got = sd.likelier(whisper, apple, sure); check(f"heard: {whisper} / {apple} ({sure})", sd.same_words(got, want), got)

# ---- "No", and words nobody could make out
lines, spoken, asked, since, dropped = [], [], [], [], []
class Mind:
    acted, trace = False, {}
    def interrupt(self): pass
    def renew(self): pass
    def drop_prefetch(self): dropped.append(1)
def handle(text, out=print, extra="", fast=True): asked.append(text); return None
handle.since = since; handle.ask = lambda text, out=print, extra="": handle(text, out, extra)
live = sd.Live(handle, Mind(), types.SimpleNamespace(line=lines.append, live=lambda t: None, only_log=lambda t: None, clear=lambda: None))
ears = types.SimpleNamespace(sure=-0.1)
live.voice = types.SimpleNamespace(say=spoken.append, hush=lambda: None, ears=ears, listening=True, current="")
def answer(question, said, heard=True):
    asked.clear(); since.clear(); lines.clear(); live.offer = ""; live.heard_twice = (said, said)
    sd.LAST.update(reply=question, at=time.monotonic()); live.asked_at = time.monotonic()
    live.submit(said, heard=heard); until(lambda: asked or since, 0.3); until(lambda: not live.busy())
    return "over" if since and not asked else "haiku" if asked else "nothing"
for question, said, want in [("Should I post this as an answer?", "No.", "over"), ("Which tab should I project, and where?", "No", "over"), ("Do you want me to fix this recipe, or add it to the book?", "No thanks.", "over"),
                             ("Understood. What would you like me to do?", "No", "over"), ("Should I open that folder?", "No, the other one", "haiku"), ("Should I include the date?", "No", "haiku"), ("Is the red one right?", "No", "haiku"),
                             ("Should I keep the old title?", "No", "haiku"), ("Should I open that folder?", "Yes", "haiku"), ("Did you mean 40?", "No", "haiku"), ("Should I delete the old line first?", "No", "haiku")]:
    got = answer(question, said); check(f"{question} — {said}", got == want, got)
check("typed as well as said", answer("Should I open that folder?", "no", heard=False) == "over")
answer("Should I open that folder?", "No"); check("Haiku is told with the next request", len(since) == 1 and "open that folder" in since[0], since)
check("after 20 s “No” is no answer", (lambda: (asked.clear(), since.clear(), setattr(live, "asked_at", time.monotonic() - 30), live.submit("No", heard=True), until(lambda: asked, 0.5), not since)[-1])())
until(lambda: not live.busy())
def heard(whisper, apple, sure):
    asked.clear(); spoken.clear(); live.asked_at = 0.0; live.last_command = ("", 0.0); ears.sure = sure; live.heard_twice = (whisper, apple)
    live.submit(whisper.strip(".?"), heard=True, part_of=whisper); until(lambda: asked or spoken, 0.5)  # (as Voice hands it over); until(lambda: not live.busy())
    return "again?" if spoken else "done" if asked else "nothing"
for whisper, apple, sure, want in [("How to project the next tab.", "Project", -1.27, "again?"), ("How to project the next tab.", "Project", -0.8, "done"), ("which year are you?", "which year are you?", -1.30, "done"),
                                   ("Open Lilac and Vera card.", "open Linden and wake up", -1.30, "done"), ("Go to the next tab.", "Project", -1.4, "done"), ("fireball", "fire", -1.75, "done")]:
    got = heard(whisper, apple, sure); check(f"heard {whisper!r} / {apple!r} ({sure})", got == want, got)
check("what was sent ahead for it is dropped", bool(dropped))
print(f"\n{ok} right, {fail} wrong"); sys.exit(1 if fail else 0)
