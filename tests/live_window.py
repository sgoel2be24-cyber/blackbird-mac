"""Blackbird.app on the real screen, from a Terminal that has the permissions: the panel must never take blackbird's keys or clicks.
Works in a text file of its own in TextEdit. python tests/live_window.py <Blackbird.app> <folder for pictures> [mic]
Hands off the Mac meanwhile (about a minute)."""
import importlib.util, json, os, signal, socket, subprocess, sys, time
from pathlib import Path

ROOT, APP, OUT, MIC = Path(__file__).resolve().parent.parent, Path(sys.argv[1]), Path(sys.argv[2]), "mic" in sys.argv
sys.argv = ["blackbird.py"]
spec = importlib.util.spec_from_file_location("blackbird", str(ROOT / "blackbird.py"))
sd = importlib.util.module_from_spec(spec); sys.modules["blackbird"] = sd; spec.loader.exec_module(sd)
import ApplicationServices as AX, Quartz
LIVE, FILE = ROOT / "live", OUT / "blackbird window test.txt"
ok = fail = 0


def check(name, cond, more=""):
    global ok, fail
    ok += bool(cond); fail += (not cond)
    print(("✓ " if cond else "✗ ") + name + (f"   {more}" if more != "" and not cond else ""), flush=True)


def until(test, seconds=5.0):
    t = time.monotonic()
    while time.monotonic() - t < seconds:
        if test(): return time.monotonic() - t
        time.sleep(0.005)
    return None


def panel():
    try: return json.loads((LIVE / "window.json").read_text())
    except (OSError, ValueError): return {}


def attr(element, name):
    return AX.AXUIElementCopyAttributeValue(element, name, None)[1] if element is not None else None


def editor():
    """The text area of our file in TextEdit."""
    app = AX.AXUIElementCreateApplication(textedit)
    for window in attr(app, "AXWindows") or []:
        if "blackbird window test" in str(attr(window, "AXTitle")):
            for area in attr(window, "AXChildren") or []:
                if attr(area, "AXRole") == "AXScrollArea":
                    return window, next(c for c in attr(area, "AXChildren") if attr(c, "AXRole") == "AXTextArea")
    return None, None


text = lambda: str(attr(editor()[1], "AXValue") or "")
front = lambda: sd.front_owner()[0]


def key(code, flags=0, char=None):
    """A real key press, as from the keyboard."""
    if front() != "TextEdit": raise SystemExit(f"{front()} is in front, not the test's text file: no key was pressed")
    for down in (True, False):
        event = Quartz.CGEventCreateKeyboardEvent(None, code, down)
        Quartz.CGEventSetFlags(event, flags)
        if char is not None: Quartz.CGEventKeyboardSetUnicodeString(event, len(char), char)
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)
        time.sleep(0.004)


def write(words):
    for c in words: key(49 if c == " " else 0, char=c)


def talk(word):
    socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM).sendto(word.encode(), str(LIVE / "talk.sock"))


def history():
    try: return [json.loads(l) for l in (LIVE / "history.jsonl").read_text().splitlines()]
    except OSError: return []


def ask(words, seconds=40):
    """Type it into the panel, press Return, wait for its end."""
    if not panel().get("key"): return {}
    n = len(history()); write(words); time.sleep(0.15); key(36, char="\r")
    until(lambda: len(history()) > n, seconds)
    return history()[-1] if len(history()) > n else {}


def picture(name):
    """The panel as you see it, over the test's text window (which is made to lie behind it)."""
    x, y, w, h = panel().get("box", (0, 0, 0, 0))
    if w and front() == "TextEdit": subprocess.run(["screencapture", "-x", f"-R{x - 12},{y - 12},{w + 24},{h + 24}", str(OUT / name)])


OUT.mkdir(parents=True, exist_ok=True); LIVE.mkdir(exist_ok=True)
for old in ("window.json", "history.jsonl"): (LIVE / old).unlink(missing_ok=True)
LOG = ROOT / "blackbird-voice.log"; LOG.unlink(missing_ok=True)
(ROOT / "settings.json").write_text(json.dumps({"voice": MIC, "speak": False, "autohide": False, "popup": True}))
helper = (LIVE / "hotkey-agent.pid"); helper.write_text(str(os.getpid()))  # (so the test's copy leaves the real talk key alone)
had_textedit = subprocess.run(["pgrep", "-x", "TextEdit"], capture_output=True).returncode == 0
FILE.write_text("one two three four five six seven eight nine ten eleven twelve\n" * 70)
subprocess.run(["open", "-a", "TextEdit", str(FILE)])
until(lambda: subprocess.run(["pgrep", "-x", "TextEdit"], capture_output=True).returncode == 0)
textedit = int(subprocess.run(["pgrep", "-x", "TextEdit"], capture_output=True, text=True).stdout.split()[0])
until(lambda: editor()[1] is not None and front() == "TextEdit")
room = Quartz.CGDisplayBounds(Quartz.CGMainDisplayID()).size
for name, kind, value in (("AXPosition", AX.kAXValueCGPointType, (0, 40)), ("AXSize", AX.kAXValueCGSizeType, (room.width, room.height - 60))):
    AX.AXUIElementSetAttributeValue(editor()[0], name, AX.AXValueCreate(kind, value))
t0 = time.monotonic()
app = subprocess.Popen([str(APP / "Contents/MacOS/Blackbird"), *([] if MIC else ["--talk"])], env=os.environ | {"BLACKBIRD_DIR": str(ROOT)}, stdin=subprocess.DEVNULL, start_new_session=True)
try:
    shown = until(lambda: panel().get("shown"), 10)
    check(f"the window is there ({shown or 0:.2f} s after the start)", shown is not None)
    ready = until(lambda: LOG.exists() and "session" in LOG.read_text(), 20)
    print(f"   blackbird ready {ready or 0:.2f} s later", flush=True); time.sleep(0.8)
    if MIC:  # only this: it listens for about two seconds
        check("the voice is up (not while macOS still asks somebody about the microphone)", until(lambda: "engine:" in LOG.read_text(), 25) is not None)
        print("   heard by:", [l for l in LOG.read_text().splitlines() if "engine:" in l][-1:], flush=True)
        until(lambda: panel().get("key"), 2); key(53, char="\x1b"); until(lambda: not panel().get("shown"), 2)
        check("nothing listens before you press the key", "🎙 listening" not in LOG.read_text())
        talk("down"); took = until(lambda: "🎙 listening" in LOG.read_text(), 3); talk("up")
        check(f"the talk key brings the small window and listens ({(took or 0) * 1000:.0f} ms)", took is not None and panel().get("shown") and panel()["box"][2] == 440, panel())
        time.sleep(1.8); picture("6 listening.png")
        (LIVE / "talk.sock").unlink()  # as when blackbird --voice in Terminal took the talk key and has ended
        check("the app takes the talk key back", until(lambda: (LIVE / "talk.sock").exists(), 3) is not None); time.sleep(0.1)
        talk("down"); talk("up")
        check("again: it stops, and the window goes", until(lambda: "not listening" in LOG.read_text() and not panel().get("shown"), 4) is not None, panel())
        check("your app has the keyboard", front() == "TextEdit" and not panel().get("key"))
        raise SystemExit
    check("the app you were in stays in front", front() == "TextEdit", front())
    check("the panel has the keyboard", panel().get("key"), panel())
    picture("1 small, empty.png")

    before = text()
    done = ask("type zebra")
    until(lambda: "zebra" in text().lower(), 1)
    check("blackbird types into the app, not into its own window", text().lower().count("zebra") == 1 and "type" not in text().lower(), (len(before), len(text()), done))
    check(f"in {done.get('seconds')} s", done.get("seconds", 99) < 1.5)
    check("the panel stays, without the keyboard", panel().get("shown") and not panel().get("key"), panel())
    picture("2 small, done.png")
    key(0, char="q"); time.sleep(0.2)
    check("what you type next goes to your app too", "zebraq" in text().lower(), text()[:60])

    talk("down"); talk("up")
    check("the talk key hides the window when the microphone is off", until(lambda: not panel().get("shown"), 2) is not None)
    talk("down"); took = until(lambda: panel().get("shown") and panel().get("key"), 2); talk("up")
    check(f"and brings it back with the keyboard ({(took or 0) * 1000:.0f} ms)", took is not None)

    # clicks through the panel
    x, y, w, h = panel()["box"]
    place = lambda: attr(editor()[1], "AXSelectedTextRange") and AX.AXValueGetValue(attr(editor()[1], "AXSelectedTextRange"), AX.kAXValueCFRangeType, None)[1]
    was = place()
    t = time.monotonic(); sd.D.actuator.click(x + 30, y + h // 2); took = time.monotonic() - t; time.sleep(0.25)
    check(f"a click on the panel's place reaches the text under it ({took * 1000:.0f} ms)", place() != was, (was, place(), panel()))
    until(lambda: not panel().get("pass"), 2)
    check("a moment later the panel takes clicks again", panel().get("pass") is False)

    time.sleep(0.15)
    # your own click on the panel gives it the keyboard back
    for kind in (Quartz.kCGEventLeftMouseDown, Quartz.kCGEventLeftMouseUp):
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, Quartz.CGEventCreateMouseEvent(None, kind, (x + w / 2, y + h - 32), 0)); time.sleep(0.05)
    check("your click on it reaches it", until(lambda: panel().get("key"), 2) is not None and front() == "TextEdit", (panel(), front()))

    if panel().get("key"): write("wrong words")
    time.sleep(0.1); key(0, Quartz.kCGEventFlagMaskCommand, "a"); time.sleep(0.1)
    done = ask("what is the first line of this text document?", 60)
    check(f"⌘A works in it, and Haiku answers ({done.get('seconds')} s)", done.get("text", "").startswith("what is") and done.get("reply"), done)
    print("   Haiku:", str(done.get("reply"))[:160], flush=True)
    check("it did not look at its own window", "one two" in str(done.get("reply")).lower() or "zebra" in str(done.get("reply")).lower(), done.get("reply"))
    picture("3 small, answer.png")
    if not panel().get("key"): talk("down"); talk("up"); until(lambda: panel().get("key"), 2)
    if not panel().get("shown"): talk("down"); talk("up"); until(lambda: panel().get("key"), 2)

    key(43, Quartz.kCGEventFlagMaskCommand, ","); until(lambda: panel()["box"][2] > 600, 3); time.sleep(0.6)
    check("⌘, opens the settings in the full window", panel()["box"][2] >= 620, panel())
    picture("4 full, settings.png")
    key(53, char="\x1b"); time.sleep(0.5); picture("5 full, chat.png")
    key(53, char="\x1b")
    check("Esc leaves the settings, then hides the window", until(lambda: not panel().get("shown"), 2) is not None, panel())
    time.sleep(0.2); key(0, char="w"); time.sleep(0.2)
    check("and your app has the keyboard again", "w" in text().replace("two", ""), front())

finally:
    kids = [int(p) for p in subprocess.run(["pgrep", "-P", str(app.pid)], capture_output=True, text=True).stdout.split()]
    talk("down") if app.poll() is None else None; talk("up") if app.poll() is None else None
    until(lambda: panel().get("key"), 1); time.sleep(0.15)
    if panel().get("key"): key(12, Quartz.kCGEventFlagMaskCommand, "q")
    ended = until(lambda: app.poll() is not None, 6)
    check("⌘Q ends it", ended is not None)
    if ended is None: app.kill()
    time.sleep(0.5)
    check("and blackbird with it", not any(subprocess.run(["ps", "-p", str(k)], capture_output=True).returncode == 0 for k in kids), kids)
    helper.unlink(missing_ok=True); (ROOT / "settings.json").unlink(missing_ok=True)
    window, _ = editor()
    if window is not None: AX.AXUIElementPerformAction(attr(window, "AXCloseButton"), "AXPress")
    if not had_textedit: time.sleep(0.5); os.kill(textedit, signal.SIGTERM)
print(f"\n{ok} ok, {fail} wrong", flush=True)
sys.exit(bool(fail))
