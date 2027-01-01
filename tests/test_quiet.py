"""What blackbird should leave alone, and how it does not keep you waiting: talk in the room that only one recognizer heard, an app that
does not come up, a session that slept with the Mac, a Send button without a name, the shop of your country. Nothing here touches the screen or Claude."""
import faulthandler, importlib.util, os, plistlib, sys, tempfile, time, types
from pathlib import Path

faulthandler.dump_traceback_later(40, exit=True)
here = Path(__file__).resolve().parent
tmp = Path(tempfile.mkdtemp())
os.environ.update(BLACKBIRD_CLAUDE=str(here / "fake_claude.py"), FAKE_LOG=str(tmp / "log"), FAKE_HOLD=str(tmp / "hold"), BLACKBIRD_BLENDER_SOCKET=str(tmp / "no.sock"))
os.chmod(here / "fake_claude.py", 0o755)
sys.argv = ["blackbird.py", "--voice"]
spec = importlib.util.spec_from_file_location("blackbird", str(here.parent / "blackbird.py"))
sd = importlib.util.module_from_spec(spec); spec.loader.exec_module(sd)
sd.may_control = lambda: True
sd.HOLD_FILE, sd.STOP_FILE = tmp / "hold", tmp / "stop"
right = wrong = 0


def check(name, ok, more=""):
    global right, wrong
    right += bool(ok); wrong += not ok
    print(("✓ " if ok else "✗ ") + name + ("" if ok else f"   {more}"), flush=True)


def until(test, seconds=3.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if test(): return True
        time.sleep(0.01)
    return bool(test())


# ---- heard by one recognizer only
class Room:
    """blackbird's voice in a room: what reaches Live, with which note."""
    def __init__(self, both=9, acted=-1e9, answer=False, dictates=False, taking=None):
        self.got, self.lines = [], []
        me = self.me = object.__new__(sd.Voice)
        ears = me.ears = object.__new__(sd.WhisperEars); ears.sure = -0.4
        me.both, me.told_at, me.remarks, me.current = both, -1e9, [], ""
        me.printer = types.SimpleNamespace(line=self.lines.append, only_log=self.lines.append)
        me.live = types.SimpleNamespace(standing=None, taking=taking, acted_at=acted, expects_answer=lambda: answer, dictates=lambda text: dictates, heard_twice=("", ""),
                                        submit=lambda c, **k: self.got.append((c, k["aloud"])), think_ahead=lambda c, aloud: self.got.append((c, aloud)))

    def hears(self, text, apple="", sure=-0.4):
        self.got.clear(); self.me.ears.sure = sure; self.me.live.heard_twice = (text, apple)
        self.me._hand_on(text, text, True)
        return self.got[0] if self.got else None


sound, sd.sound_playing = sd.sound_playing, lambda: False
FAINT = sd.Voice.FAINT
for said in ["He went to the market with his brother yesterday", "She told me about the wedding and the food", "Yeah and then we had some rice there"]:
    check(f"talk in the room, heard by one of two: {said[:44]}", Room().hears(said) is None, Room().hears(said))
    check("... heard by both, it reaches Claude, which may stay silent", Room().hears(said, apple="went to the market") == (said, sd.Voice.TALK))
room = Room(); room.hears("He went to the market with his brother yesterday"); check("... and the log says so, quietly", len(room.lines) == 1 and "\033[2m" in room.lines[0], room.lines)
for said in ["Open YouTube", "Close this tab", "Scroll down", "New tab", "Play the second video"]:
    check(f"a command is done, whoever heard it: {said}", Room().hears(said) is not None and "?" not in Room().hears(said)[1], Room().hears(said))
check("... without any note when it is instant", Room().hears("Scroll down") == ("Scroll down", ""), Room().hears("Scroll down"))
said = "Can you tell me what this page is about"
check("it may ask something: Claude decides, and never asks back", Room().hears(said) == (said, FAINT), Room().hears(said))
check("a word or two may be a name on the screen", Room().hears("Dark red") == ("Dark red", FAINT), Room().hears("Dark red"))
said = "The blue one next to the big window"
check("heard well: Claude decides", Room().hears(said, sure=-0.05) == (said, FAINT))
check("right after something was done it is about that", Room(acted=time.monotonic() - 4).hears(said) == (said, FAINT))
check("an answer to a question goes as it is", Room(answer=True).hears(said) == (said, ""))
check("while it types what you say: that is text", Room(dictates=True).hears(said) == (said, "") and Room(taking={"at": 0}).hears(said) == (said, ""))
check("a Mac where Apple's recognizer hears nothing at all: all of it counts", Room(both=0).hears(said) == (said, sd.Voice.TALK))
room = Room()
for _ in range(3): room.hears("Open YouTube and play some jazz", sure=-0.1)
check("it stopped in the middle (three clear requests missed): all of it counts again", room.hears(said) == (said, ""), room.hears(said))
room.hears("Open YouTube", apple="open youtube"); room.me.told_at = -1e9; check("... until it hears again", room.hears(said) is None)
room = Room(); room.me._think_ahead("He went to the market with his brother", "He went to the market with his brother"); check("no head start for it either", room.got == [], room.got)
room.me.current = "he went to the market"; room.me._think_ahead("He went to the market with his brother", ""); check("... but for what both hear", len(room.got) == 1 and room.got[0][1] == sd.Voice.TALK, room.got)
sd.sound_playing = sound
check("Claude is told to type long text, not to ask", 'Never ask "Type that?"' in sd.SYSTEM and "unsent" in sd.SYSTEM)

# ---- an app that does not come up
now, waits, opened = [0.0], [], []


class Clock:
    def __getattr__(self, name): return getattr(time, name)
    def monotonic(self): return now[0]


def comes(at=1e9, runs=None, soon=None):
    """How long come_up takes when the app is in front after `at` seconds, or at once when it is opened a second time (soon)."""
    now[0] = 0.0; opened.clear()
    def front(name, seconds=3.0):
        there = min(at, now[0]) if at <= now[0] else at
        if opened and soon: there = now[0]
        if there <= now[0] + seconds: now[0] = max(now[0], there); return True
        now[0] += seconds; return False
    keep = sd.wait_front, sd.app_runs, sd.subprocess, sd.time
    sd.wait_front, sd.app_runs, sd.time = front, lambda path: runs(now[0]) if callable(runs) else runs, Clock()
    sd.subprocess = types.SimpleNamespace(run=lambda *a, **k: opened.append(a), DEVNULL=None, TimeoutExpired=TimeoutError)
    try: why = sd.come_up("/Applications/Notes.app")
    finally: sd.wait_front, sd.app_runs, sd.subprocess, sd.time = keep
    return why, now[0]


check("an app that comes at once", comes(at=0.3) == ("", 0.3), comes(at=0.3))
check("a big one that needs 7 s to start", comes(at=7, runs=lambda t: (t, False))[0] == "" and comes(at=7, runs=lambda t: (t, False))[1] <= 7, comes(at=7, runs=lambda t: (t, False)))
check("... even when its program is there only after a while", comes(at=8, runs=lambda t: (t - 4, False) if t > 4 else None)[0] == "")
check("one that runs is asked again, and comes", comes(runs=(500, False), soon=True)[0] == "" and comes(runs=(500, False), soon=True)[1] <= 2.1 and len(opened) == 1)
why, took = comes(runs=(500, False)); check("... and when it still does not, that is said after 3.5 s, not 8", "did not come to the front" in why and took <= 3.6, (why, took))
why, took = comes(runs=(500, True)); check("one in the menu bar has no window: said after 2 s", "menu bar" in why and took <= 2.1, (why, took))
why, took = comes(); check("nothing starts: over after 9 s or so", "did not come" in why and took <= 11, (why, took))
finder = sd.app_runs("/System/Library/CoreServices/Finder.app"); check("the Finder runs, in the Dock", finder is not None and finder[0] > 0 and not finder[1], finder)
check("an app that is not there does not", sd.app_runs("/Applications/No Such App.app") is None)

# ---- a session that has slept
log = lambda: (tmp / "log").read_text().splitlines() if (tmp / "log").exists() else []
h = sd.Haiku(); h.start(); until(lambda: log().count("start") == 1)
h.ask("ACT first", out=lambda line: None, request="ACT first"); first = h.proc
check("it is used", not h.fresh and h.past)
check("a new session takes its place", h.reconnect() and h.proc is not first and h.alive() and until(lambda: first.poll() is not None) and until(lambda: log().count("start") == 2), log())
check("... without asking Claude anything", not any("ACT" in line or "OK" in line for line in log()[log().index("start") + 3:] if line != "start"), log())
sent = []; send = h._send; h._send = lambda text: (sent.append(str(text)), send(text))
check("no head start while it has just been started", not h.prefetch("ACT next", "ACT next"))
h.renewed -= 10; check("... then there is one", h.prefetch("ACT next", "ACT next") and len(sent) == 1)
check("... and it hears what was done before", "ACT first" in sent[0] and sent[0].endswith("ACT next"), sent)
check("while a head start is under way it is left alone", not h.reconnect())
trace = h.ask("ACT next", out=lambda line: None, request="ACT next"); check("the request goes on from there", trace["ok"] and trace["tools"] == 1 and trace.get("head_start") is not None and len(sent) == 1, trace)
h.lock.acquire(); check("nor while it works", not h.reconnect()); h.lock.release()
h.stop()

did = []


class Mind:
    early, last_asked, last_primed, renewed = None, 0.0, 0.0, 0.0
    def __init__(self, name): self.name, self.lock = name, sd.threading.Lock()
    def reconnect(self): did.append(self.name + " new"); self.renewed = clock[0]; return True
    def warm(self, prime=False): did.append(self.name + " primed")


clock, sleeps, busy = [1000.0], [0.0], [False]
fake = types.SimpleNamespace(time=lambda: clock[0] + 5e8 + sleeps[0], monotonic=lambda: clock[0], sleep=lambda s: None)
minds = types.SimpleNamespace(haiku=Mind("Sonnet"), last_asked=0.0)
kept, real = [], sd.time
sd.threading, threads = types.SimpleNamespace(Thread=lambda target, daemon: types.SimpleNamespace(start=lambda: kept.append(target)), Lock=sd.threading.Lock), sd.threading
steps = []


def sleep(seconds):
    if not steps: raise SystemExit
    steps.pop(0)()


fake.sleep = sleep; sd.time = fake
sd.stay_warm(minds, types.SimpleNamespace(busy=lambda: busy[0]))


def goes(*what):
    """Let these things happen, 20 s apart; what was done about them."""
    did.clear(); steps[:] = list(what)
    try: kept[0]()
    except SystemExit: pass
    return list(did)


later = lambda seconds: lambda: clock.__setitem__(0, clock[0] + seconds)
check("nothing to do", goes(later(20), later(20)) == [], did)
check("kept warm every four and a half minutes", goes(*[later(20)] * 30) == ["Sonnet primed"] * 2, did)
def nap(): sleeps[0] += 3600; clock[0] += 20
check("the Mac slept: a new session, once", goes(later(20), nap, later(20), later(20)) == ["Sonnet new"], did)
busy[0] = True
def free(): busy[0] = False; clock[0] += 20
check("... when it is free again", goes(nap, later(20), free) == ["Sonnet new"], did)
minds.last_asked = -1e9
check("not used for half an hour: a new one, then every half hour", goes(*[later(60)] * 200).count("Sonnet new") in (5, 6), did)
minds.haiku = Mind("Haiku"); minds.haiku.last_asked = minds.last_asked = clock[0]
check("another model by now: that one is kept warm, not the old one", goes(*[later(60)] * 6) == ["Haiku primed"], did)
sd.time, sd.threading = real, threads

# ---- a Send button without a name
sent = []; keep = sd.run_step, sd._send_it, sd.MAC.in_text_field, sd.before_input
def nothing(step, run, more, spot=None): raise LookupError(f"could not find {step.data[0]!r} on screen")
sd.run_step, sd._send_it, sd.MAC.in_text_field, sd.before_input = nothing, lambda: sent.append(1), lambda: True, lambda step: None
for said in ["click on the send button", "click send", "press the send icon"]:
    sent.clear(); check(f"you say {said!r} in a chat: sent as “send it” does", sd.run_fast(sd.plan(said), lambda line: None) is None and sent == [1], sent)
sent.clear(); check("another button is not", "could not find" in str(sd.run_fast(sd.plan("click on the save button"), lambda line: None)) and sent == [])
sd.MAC.in_text_field = lambda: False; check("nor with no text field", "could not find" in str(sd.run_fast(sd.plan("click send"), lambda line: None)) and sent == [])
sd.run_step, sd._send_it, sd.MAC.in_text_field, sd.before_input = keep
check("for Claude it stays a click, which is checked before it sends", [s.kind for s in sd.parse("click Send")] == ["click"])

# ---- the shop of your country
prefs = tmp / "Library/Preferences"; prefs.mkdir(parents=True)
def lives(locale, zone="America/New_York"):
    with open(prefs / ".GlobalPreferences.plist", "wb") as file: plistlib.dump({"AppleLocale": locale} if locale else {}, file, fmt=plistlib.FMT_BINARY)
    return sd.country(tmp, f"/usr/share/zoneinfo/{zone}")
for locale, zone, want in [("de_DE", "America/New_York", "DE"), ("en_US", "America/New_York", "US"), ("en_US", "Asia/Kolkata", "IN"), ("en_US", "Europe/London", "GB"), ("en_IN", "Europe/Berlin", "IN"),
                           ("en_US@rg=gbzzzz", "America/New_York", "GB"), ("zh-Hans_CN", "Asia/Shanghai", "CN"), ("", "Europe/Paris", "FR"), ("en_US", "Etc/UTC", "US")]:
    check(f"{locale or 'nothing told'}, {zone}: {want}", lives(locale, zone) == want, lives(locale, zone))
check("Amazon opens there, and is searched there", sd.SITES["amazon"] == sd.AMAZON and sd.SEARCH_URLS["amazon"] == sd.AMAZON + "/s?k=" and sd.AMAZON.startswith("https://www.amazon."))
print(f"\n{right} right, {wrong} wrong", flush=True); os._exit(wrong > 0)
