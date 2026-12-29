import importlib.util, sys, time, threading, tempfile
from pathlib import Path
sys.argv = ["blackbird.py", "--voice"]
spec = importlib.util.spec_from_file_location("blackbird", str(Path(__file__).resolve().parent.parent / "blackbird.py"))
sd = importlib.util.module_from_spec(spec); spec.loader.exec_module(sd)
sd.chime = lambda name: None

ok = fail = 0
def check(name, cond):
    global ok, fail
    ok += bool(cond); fail += (not cond)
    print(("✓ " if cond else "✗ ") + name)

class P:
    def __init__(s): s.lines = []
    def line(s, t): s.lines.append(t)
    def live(s, t): pass
    def clear(s): pass

class FakeHaiku:
    acted = False; proc = None
    def stop(s): pass
    def warm(s, prime=False): pass

handled = []
printer = P()
live = sd.Live(lambda text, out, note: handled.append(text), FakeHaiku(), printer)
voice = sd.Voice.__new__(sd.Voice)
# minimal init of the fields the handlers use
sd.Voice.__init__.__wrapped__ if hasattr(sd.Voice.__init__, "__wrapped__") else None
voice.live, voice.printer = live, printer
voice.speaking = False; voice.quiet_since = 0.0; voice.spoken = ""
voice.listening = False; voice.key = None; voice.pressed_at = 0.0; voice.by_press = False
voice.current = ""; voice.last_heard = ""; voice.skip = ""; voice.partial_at = 0.0
voice.switch = threading.Lock(); voice.closing = False; voice.came_from = None
voice.clauses = sd.Clauses(lambda c, part_of, first: live.submit(c, heard=True, part_of=part_of, first=first))
voice.hush = lambda: None
sd.D.focus_home = lambda: True
sd.D.home_focused = lambda: False
sd.my_window_in_front = lambda: voice.listening
sd.bring_up = lambda: True
sd.go_back = lambda app: None
live.voice = None

def say(text, final=True):
    voice._heard("start", None)
    voice._heard("partial", text)
    if final:
        voice._heard("final", text)
    time.sleep(0.3)

def settled():
    time.sleep(0.5)
    out = list(handled); handled.clear(); return out

# 1. not listening: nothing goes through
say("click on the second video")
check("ignored while not listening", settled() == [])

# 2. tap on: "click on the second video" goes through (was "not for me")
voice.key_down(); voice.key_up()
say("click on the second video")
got = settled()
check(f"heard while listening: {got}", got == ["click on the second video"])
say("i think that one looks good")  # not a command: still for blackbird now
got = settled()
check(f"anything said goes to blackbird: {got}", got == ["i think that one looks good"])
check("still listening after a tap", voice.listening)

# 3. tap off: ignored again
voice.key_down(); voice.key_up()
check("tap again turns it off", not voice.listening)
say("open youtube")
check("ignored after turning off", settled() == [])

# 4. hold to talk: on while held, the sentence goes on release even before Apple's pause
voice.key_down()
voice._heard("start", None)
voice._heard("partial", "open the third video")
time.sleep(0.6)
voice.key_up()
got = settled()
check(f"push-to-talk sends on release: {got}", got == ["open the third video"])
check("off after release", not voice.listening)

# 5. words said before the press are dropped
voice._heard("start", None)
voice._heard("partial", "so anyway")
voice.key_down(); voice.key_up()
voice._heard("partial", "so anyway open safari")
voice._heard("final", "so anyway open safari")
got = settled()
check(f"words before the press are left out: {got}", got == ["open safari"])
voice.key_down(); voice.key_up()

# 6. labels
check(f"label {sd.talk_key_label('ctrl+alt+space')}", sd.talk_key_label("ctrl+alt+space") == "⌃⌥Space")
check(f"label {sd.talk_key_label('cmd+shift+k')}", sd.talk_key_label("cmd+shift+k") == "⌘⇧K")
check(f"label {sd.talk_key_label('twice+fn')}", sd.talk_key_label("twice+fn") == "fn twice")
check(f"label {sd.talk_key_label('twice+right-shift')}", sd.talk_key_label("twice+right-shift") == "right Shift twice")
check(f"without a choice of your own it is fn twice: {sd.TALK_KEY}", sd.TALK_KEY == "twice+fn" or "BLACKBIRD_TALK_KEY" in sd.os.environ)
check("the helper is started with it", sd.talk_key_args("twice+fn") == ["--twice", "fn"])
check("... and with the window's key, right Shift", sd.window_key_args() == ["--window", "right-shift"] and sd.window_key_args("off") == [])
check("... which is no second meaning of the talk key", sd.window_key_args("fn") == [])
check("... and with a usual shortcut", sd.talk_key_args("Ctrl + Alt + V") == ["--key", "v", "--mods", "ctrl,alt"])
check("how to hold it: the second tap, or a usual shortcut itself", (sd.talk_key_hold("twice+fn"), sd.talk_key_hold("ctrl+alt+v")) == ("hold the second tap", "hold it"))
check("no key at all", sd.talk_key_args(" + ") == [] and "no key" in (sd.TalkKey(None, None).start("+") or ""))

# 7. the real helper registers and closes
k = sd.TalkKey(lambda: None, lambda: None)
why = k.start(sd.TALK_KEY)
check(f"blackbird-keys registers the default key: {why}", why is None)
k.close()
why = k.start("ctrl+alt+nosuchkey")
check(f"unknown key is refused: {why}", why and "unknown key" in why)
why = k.start("twice+hyper")
check(f"a key that can't be tapped twice is refused: {why}", why and "unknown key" in why)
why = k.start("ctrl+alt+shift+f19")
check(f"a usual shortcut still works: {why}", why is None)
k.close()

# 7b. what counts as tapped twice: (from, to) for each press, typed: when another key or click came, with: other modifiers held
import subprocess
def taps(*presses, typed=(), other=(), step=0.016, start=0.0):
    looks, now, end = [], start, max(b for a, b in presses) + 0.6
    while now < end:
        held = any(a <= now < b for a, b in presses)
        mods = sum(1 << i for i, (a, b) in enumerate(other) if a <= now < b)
        looks.append(f"{now:.3f} {int(held)} {100 + sum(x <= now for x in typed)} {mods}")
        now += step
    out = subprocess.run([str(sd.KEYS_BIN), "--twice", "fn", "--replay"], input="\n".join(looks), capture_output=True, text=True, timeout=10).stdout
    return [(line.split()[0], float(line.split()[1])) for line in out.splitlines()]
def words(got): return " ".join(w for w, _ in got)

got = taps((0, .1), (.22, .32))
check(f"two taps: down and up as you let go: {got}", words(got) == "down up" and got[0][1] < .35)
check("one tap: nothing", taps((0, .1)) == [])
check("two slow taps: nothing", taps((0, .1), (.6, .7)) == [])
check("quick taps (50 ms)", words(taps((0, .05), (.12, .17))) == "down up")
check("leisurely taps (0.25 s each)", words(taps((0, .25), (.38, .6))) == "down up")
check("a long press, then a tap: nothing", taps((0, .5), (.6, .7)) == [])
got = taps((0, .1), (.22, 1.5))
check(f"the second one held: down after 0.2 s, up at the end: {got}", words(got) == "down up" and .4 < got[0][1] < .46 and got[1][1] >= 1.5)
check("... whatever is typed meanwhile", words(taps((0, .1), (.22, 1.5), typed=(.8, .9))) == "down up")
check("three taps: the third does nothing (you meant two)", words(taps((0, .1), (.22, .32), (.44, .54))) == "down up")
check("... nor does it when it is held", words(taps((0, .1), (.22, .32), (.44, 1.6))) == "down up")
check("four taps: on and off", words(taps((0, .1), (.2, .3), (.4, .5), (.6, .7))) == "down up down up")
got = taps((0, .1), (.22, .32), (1.2, 1.3), (1.42, 1.52))
check(f"two taps, and two more later: on and off: {got}", words(got) == "down up down up" and got[2][1] - got[0][1] > 1)
check("a pause of half a second: twice as well", (lambda g: words(g) == "down up down up" and g[2][1] - g[0][1] > .5)(taps((0, .1), (.22, .32), (.8, .9), (1.02, 1.12))))
# typing with the key held is not tapping
check("two capitals / fn with an arrow twice: nothing", taps((0, .15), (.25, .4), typed=(.07, .32)) == [])
check("a tap, then the key with another: nothing", taps((0, .1), (.22, .4), typed=(.3,)) == [])
check("the key with another, then a tap: nothing", taps((0, .1), (.22, .32), typed=(.05,)) == [])
check("a letter between the taps: nothing", taps((0, .1), (.22, .32), typed=(.16,)) == [])
check("fn and an arrow in the same instant, twice: nothing", all(taps((s + 0, s + .19), (s + .252, s + .544), typed=(s + .004, s + .516), step=.024) == [] for s in (0, .005, .01, .015, .02)))
check("held a while before the letter comes: nothing", taps((0, .1), (.22, .6), typed=(.4,)) == [])
check("typing ends, then two taps: heard", words(taps((0, .1), (.5, .6), (.7, .8), typed=(.05, .3, .4))) == "down up")
check("two taps right after the key with another", words(taps((0, .1), (.2, .3), (.4, .5), typed=(.05,))) == "down up")
check("⌃ held according to macOS, since a program pressed ⌃←: heard all the same", words(taps((0, .1), (.22, .32), other=((-1, 9),))) == "down up")
check("⌘ comes between the taps: nothing", taps((0, .1), (.22, .32), other=((.15, .5),)) == [])
check("... and when macOS notices only between the taps that it is not", words(taps((0, .1), (.22, .32), other=((-1, .15),))) == "down up")
check("⌘ comes during the second: nothing", taps((0, .1), (.22, .32), other=((.26, .5),)) == [])
check("a slow Mac that looks only every 40 ms", words(taps((0, .1), (.22, .32), step=.04)) == "down up")
check("days after the start", words(taps((900000, 900000.1), (900000.22, 900000.32), start=899999.9)) == "down up")

# 7c. watching costs next to nothing
k = sd.TalkKey(lambda: None, lambda: None)
why = k.start("twice+fn")
def used(pid):
    h, _, s = subprocess.run(["ps", "-o", "time=", "-p", str(pid)], capture_output=True, text=True).stdout.strip().rpartition(":")
    return float(h or 0) * 60 + float(s or 0)
before = used(k.proc.pid); time.sleep(3); after = used(k.proc.pid)
check(f"looking for the taps takes under 2 % of one processor core: {after - before:.2f} s in 3 s", why is None and after - before <= .06)
k.close()
FN, SHIFT, LEFT, CMD = 63, 60, 56, 55
import Quartz
if (Quartz.CGSessionCopyCurrentDictionary() or {}).get("CGSSessionScreenIsLocked"):  # (two taps do nothing on the lock screen, and the helper asks for that here too)
    print("  the screen is locked: five of the next checks fail for that reason; unlock it and run this again")
def hands(*presses, typed=(), clicks=()):
    """What comes of these presses, (key, from, to), with both keys looked at."""
    end = max(b for _, _, b in presses) + .6
    looks = [f"{t:.3f} {100 + sum(x <= t for x in typed)} {7 + sum(x <= t for x in clicks)} " + " ".join(str(k) for k, a, b in presses if a <= t < b) for t in (i * .024 for i in range(int(end / .024)))]
    return subprocess.run([str(sd.KEYS_BIN), "--twice", "fn", "--window", "right-shift", "--replay"], input="\n".join(looks), capture_output=True, text=True, timeout=10).stdout.split()
check("right Shift twice: the window, and nothing else", hands((SHIFT, 0, .1), (SHIFT, .22, .32)) == ["window"])
check("fn twice: only talking", hands((FN, 0, .1), (FN, .22, .32)) == ["down", "up"])
check("one after the other: each does its own", hands((FN, 0, .1), (FN, .22, .32), (SHIFT, .8, .9), (SHIFT, 1.02, 1.12), (FN, 1.6, 1.7), (FN, 1.82, 1.92)) == ["down", "up", "window", "down", "up"])
check("one tap of each is neither", hands((FN, 0, .1), (SHIFT, .22, .32)) == [] and hands((SHIFT, 0, .1), (FN, .22, .32)) == [])
check("left Shift is not the window's key", hands((LEFT, 0, .1), (LEFT, .22, .32)) == [] and hands((LEFT, 0, .1), (SHIFT, .22, .32)) == [])
check("capital letters: nothing", hands((SHIFT, 0, .2), (SHIFT, .3, .5), typed=(.1, .4)) == [] and hands((SHIFT, 0, .2), (SHIFT, .3, .5), typed=(.4,)) == [])
check("choosing files with Shift: nothing", hands((SHIFT, 0, .2), (SHIFT, .3, .5), clicks=(.1, .4)) == [])
check("a shortcut with Shift in it: nothing", hands((CMD, 0, .6), (SHIFT, .1, .2), (SHIFT, .3, .4), typed=(.15, .35)) == [])
check("three taps of right Shift: once", hands((SHIFT, 0, .1), (SHIFT, .22, .32), (SHIFT, .44, .54)) == ["window"])
check("the second tap held: once, and it stays", hands((SHIFT, 0, .1), (SHIFT, .22, 1.4)) == ["window"])
both = subprocess.Popen([str(sd.KEYS_BIN), "--twice", "fn", "--window", "right-shift"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
check("both keys at once: the helper is ready", both.stdout.readline() == "ready\n")
before = used(both.pid); time.sleep(3); after = used(both.pid)
check(f"... for no more work: {after - before:.2f} s in 3 s", after - before <= .06)
both.stdin.close(); check("... and it goes with blackbird", both.wait(3) == 0)
bad = subprocess.run([str(sd.KEYS_BIN), "--twice", "fn", "--window", "banana"], input="", capture_output=True, text=True, timeout=5)
check("... an unknown key for the window is refused", bad.returncode == 2 and "unknown key banana" in bad.stdout)
# 8. presses through the socket, as the login helper sends them
import socket as so
sd.TALK_SOCKET = Path(tempfile.mkdtemp()) / "talk-test.sock"
ts = sd.TalkSocket(voice.key_down, voice.key_up)
c = so.socket(so.AF_UNIX, so.SOCK_DGRAM)
c.sendto(b"down", str(sd.TALK_SOCKET)); c.sendto(b"up", str(sd.TALK_SOCKET)); time.sleep(0.3)
for _ in range(60):  # (longer when the Mac is busy)
    if voice.listening is True: break
    time.sleep(0.05)
time.sleep(0.05)
check("socket press turns listening on", voice.listening)
say("click on the second video")
got = settled()
check(f"heard after a socket press: {got}", got == ["click on the second video"])
c.sendto(b"down", str(sd.TALK_SOCKET)); c.sendto(b"up", str(sd.TALK_SOCKET)); time.sleep(0.3)
for _ in range(60):  # (longer when the Mac is busy)
    if voice.listening is False: break
    time.sleep(0.05)
time.sleep(0.05)
check("socket press turns it off", not voice.listening)
ts.close()
check("socket file removed", not sd.TALK_SOCKET.exists())
print(f"{ok} passed, {fail} failed")
# 9. listening but hidden: a press brings it up and keeps listening
front = {"v": False}
sd.my_window_in_front = lambda: front["v"]
ups = []
sd.bring_up = lambda: ups.append(1) or True
voice.listening = False
voice.key_down(); voice.key_up()
check("hidden + not listening → listens and comes up", voice.listening and len(ups) == 1)
voice.key_down(); voice.key_up()
check("hidden + listening → stays listening, comes up again", voice.listening and len(ups) == 2)
front["v"] = True
voice.key_down(); voice.key_up()
check("in front + listening → stops", not voice.listening)
print(f"{ok} passed, {fail} failed")
