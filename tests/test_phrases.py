"""Everyday phrases: what is done at once, what Claude sees first. Nothing is pressed or opened here."""
import importlib.util, os, shutil, sys, tempfile, types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEMP = Path(tempfile.mkdtemp(prefix="ph", dir="/tmp"))
for f in ROOT.iterdir():
    if f.suffix in (".py", ".txt", ".json") and f.is_file():
        shutil.copy(f, TEMP / f.name)
if (ROOT / "window").is_dir():
    shutil.copytree(ROOT / "window", TEMP / "window")
sys.argv = ["blackbird.py", "--dry-run"]
spec = importlib.util.spec_from_file_location("blackbird", str(TEMP / "blackbird.py"))
sd = importlib.util.module_from_spec(spec)
sys.modules["blackbird"] = sd
spec.loader.exec_module(sd)
ok = fail = 0


def check(name, good, got=""):
    global ok, fail
    ok, fail = ok + bool(good), fail + (not good)
    print(("✓ " if good else "✗ ") + name + ("" if good else f"   got {got!r}"[:300]))


front = types.SimpleNamespace(app="Google Chrome", title="Mars - Wikipedia", pid=1, id=1, box=(0, 0, 1400, 900), focused=True, own=False, launcher=False)
type(sd.D).target = lambda self: front
sd.in_front = lambda: (front.app, front.title)
sd._front_app = lambda: front.app.lower()
in_text = [False]
sd.MAC.in_text_field = lambda: in_text[0]
PLACES = {"page": ("Google Chrome", "Mars - Wikipedia"), "film": ("Google Chrome", "How bridges are built - YouTube"), "files": ("Finder", "Downloads"), "text": ("TextEdit", "Untitled")}
C = None  # Claude sees it first
for place, said in {
    "page": {"open chrome": "open Google Chrome", "close this": "press cmd+w", "new tab": "press cmd+t", "go back": "press cmd+[", "go back one page": "press cmd+[", "take me back": "press cmd+[", "take me back to google": C,
             "a bit quieter": "volume down", "a little louder": "volume up", "turn it a bit louder": "volume up", "louder": "volume up", "make everything smaller": "press cmd+-", "make it all bigger": "press cmd+=",
             "play": "play / pause", "pause": "play / pause", "press play": "play / pause", "hit the pause button": "play / pause", "press space": "press space", "cancel": "press esc",
             "look for my tax file": C, "search for my resume": C, "search for my horoscope": "search 'my horoscope' on the site in front, else Google", "look for red shoes": "search 'red shoes' on the site in front, else Google",
             "move this to the desktop": C, "move this window to the desktop": "take the window one desktop right", "move it to the next desktop": "take the window one desktop right", "center this": "window center",
             "wake me up in ten minutes": "timer 10 minutes", "what's 17 times 23": "answer", "do it again": C, "who won the match yesterday": C, "type hello": "type 'hello'"},
    "film": {"pause": "play / pause", "pause the video": "pause the video", "go to the beginning": "from the beginning", "go to the start of the video": "from the beginning", "skip ahead ten seconds": "10 seconds ahead", "play it faster": "faster"},
    "files": {"move this to the desktop": C, "send it to another desktop": "take the window one desktop right", "make a new folder called photos": "new folder 'photos'", "delete this": C},
    "text": {"bold this": "press cmd+b", "italicize that": "press cmd+i", "underline this": "press cmd+u", "type my name": C, "type my email address": C, "write my address": C, "type my name is Nora": "type 'my name is Nora'",
             "type my address is on the card": "type 'my address is on the card'", "center this": C, "center this window": "window center"}}.items():
    front.app, front.title = PLACES[place]
    in_text[0] = place == "text"
    for words, wanted in said.items():
        steps = sd.plan(words)
        got = " ; ".join(s.label for s in steps) if steps else None
        check(f"{words!r} in {front.app}: {wanted or 'Claude'}", got == wanted, got)

# an alarm at an hour that is near
import datetime
soon = datetime.datetime.now() + datetime.timedelta(hours=2)
at = f"{soon.hour % 12 or 12}:{soon.minute:02d} {'pm' if soon.hour >= 12 else 'am'}"
front.app, front.title = PLACES["page"]
check("an alarm at an hour", [s.label for s in sd.plan(f"set an alarm for {at}") or []] == ["alarm"], at)
check("... said as waking up", [s.label for s in sd.plan(f"wake me up at {at}") or []] == ["alarm"], at)

# play and pause: what is pressed
done = []
button = lambda name: types.SimpleNamespace(role="button", name=name, center=(10, 20), box=(0, 0, 20, 40))
page = []
class Hands:
    def move(self, x, y): pass
    def click(self, x, y): done.append(("click", x, y))
    def press_keys(self, keys): done.append(tuple(keys))
type(sd.D).actuator = Hands()
type(sd.D).snapshot = lambda self, window=None: types.SimpleNamespace(elements=page)
sd.D.focus_target = lambda: None
sd.MAC.media_key = lambda code: done.append(("media", code))
sd.MAC.player = lambda word: done.append(("player", word))
def pressed(app, title, word, text=False, *names):
    front.app, front.title, in_text[0] = app, title, text
    page[:] = [button(n) for n in names]
    done.clear()
    sd.MAC.play_or_pause(word)
    return done[:]
check("pause on a film: its own button", pressed(*PLACES["film"], "pause") == [("player", "pause")], done)
check("pause on another page: what plays elsewhere, not the space bar that scrolls", pressed(*PLACES["page"], "pause") == [("media", 16)], done)
check("... the one Pause button there is", pressed(*PLACES["page"], "pause", False, "Pause", "Play next") == [("click", 10, 20)], done)
check("... not one of many Play buttons", pressed(*PLACES["page"], "play", False, "Play", "Play") == [("media", 16)], done)
check("in a text: no space in the text", pressed(*PLACES["text"], "pause", True) == [("media", 16)], done)
check("in an app that plays itself: the space bar", pressed("Keynote", "Talk", "play") == [("space",)], done)

# Terminal, when blackbird runs as an app
front.app, front.title = PLACES["page"]
check("run in a Terminal: back to that one", [s.label for s in sd.plan("open terminal")] == ["back to the Terminal running blackbird"])
was, sd.BRIDGE = sd.BRIDGE, types.SimpleNamespace(bar=types.SimpleNamespace(pid=0))
check("run as an app: the Terminal is opened", [s.label for s in sd.plan("open terminal")] == ["open Terminal"], [s.label for s in sd.plan("open terminal") or []])
sd.BRIDGE = was
opened = []
sd._open_app, sd.bring_up, sd.D.focus_home = opened.append, lambda: False, lambda: False
sd.plan("open terminal")[0].run()
check("... from Claude's side too", len(opened) == 1 and opened[0].endswith("Terminal.app"), opened)

shutil.rmtree(TEMP, ignore_errors=True)
print(f"\n{ok} right, {fail} wrong")
sys.stdout.flush()
os._exit(1 if fail else 0)
