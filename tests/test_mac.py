"""The commands of blackbird-mac.py and the line to Blender, without touching the screen: every action is replaced by a note."""
import importlib.util, json, os, socket, sys, tempfile, threading, time
from pathlib import Path

box = Path(tempfile.mkdtemp(prefix="sky", dir="/tmp"))
os.environ["BLACKBIRD_BLENDER_SOCKET"] = str(box / "b.sock")
sys.argv = ["blackbird.py"]
spec = importlib.util.spec_from_file_location("blackbird", str(Path(__file__).resolve().parent.parent / "blackbird.py"))
sd = importlib.util.module_from_spec(spec); spec.loader.exec_module(sd)
mac = sd.MAC
good = bad = 0


def check(name, ok, detail=""):
    global good, bad
    good, bad = good + bool(ok), bad + (not ok)
    print(("✓ " if ok else "✗ ") + name + ("" if ok else f"   {str(detail)[:300]}"))


class Win:
    app, title, pid, box, focused, own, launcher = "Google Chrome", "x", 1, (0, 0, 900, 700), True, False, False


sd.D.target = lambda: Win


def label(q):
    got = sd.plan(q)
    return " | ".join(s.label for s in got) if got else None


for q, want in {
    "next desktop": "desktop to the right", "go to the previous desktop": "desktop to the left", "switch desktop": "desktop to the right",
    "move one desktop to the left": "desktop to the left", "swipe left": "swipe left", "switch to desktop 2": "desktop 2", "go to the third desktop": "desktop 3",
    "make a new desktop": "new desktop", "show me the desktop": "show the desktop", "show all windows": "Mission Control", "mission control": "Mission Control", "exit mission control": "back to the windows", "app expose": "this app's windows",
    "move this window to the next desktop": "take the window one desktop right", "send the window to the left desktop": "take the window one desktop left",
    "maximize the window": "window over the whole screen", "put the window on the left": "window left", "snap to the right": "window right",
    "move it to the top left corner": "window top left", "center the window": "window center", "exit full screen": "leave full screen",
    "minimize": "press cmd+m", "minimize this window": "minimize the window", "put Safari on the left and Calculator on the right": "safari left, calculator right",
    "switch to the YouTube tab": "the youtube tab", "close the YouTube tab": "close the youtube tab", "close the third tab": "close tab 3",
    "close the other tabs": "close the other tabs", "go to the next tab": "next tab", "next tab": "next tab", "previous tab": "previous tab", "bring the window back": "bring the window back", "reopen the closed tab": "press cmd+shift+t",
    "quit Calculator": "quit Calculator", "hide this app": "hide this app", "open the downloads folder": "open downloads", "open wifi settings": "wifi settings",
    "make the screen brighter": "brightness up", "dim the screen": "brightness down", "set brightness to 40": "brightness 40", "turn off dark mode": "light mode",
    "dark mode": "dark mode", "turn wifi off": "wifi off", "lock the screen": "press cmd+ctrl+q", "take a screenshot of this window": "screenshot of the window",
    "what time is it?": "answer", "battery": "answer", "next song": "next track", "pause the music": "play / pause", "pause the video": "pause the video",
    "delete the last word": "press alt+backspace", "new line": "press shift+enter", "save this": "press cmd+s", "right click here": "right click here",
    "click here": "click here", "drag the file to the folder": "drag 'file' to 'folder'", "shift click the last file": "shift+click 'last file'",
    "double click the file": "double click 'file'", "draw circle 300,200 80": "draw a circle", "stroke 10,10 200,40 300,300": "draw a stroke", "new tab": "press cmd+t", "close tab": "press cmd+w",
    "open Blender": "open Blender",
}.items():
    got = label(q)
    check(f"{q!r} → {want}", got == want, got)

# what must not happen by itself
for q in ("close Chrome", "close all windows", "empty the trash", "force quit Safari", "delete this email", "make it bigger", "draw a circle", "draw a snowman",
          "close the door", "I'll be right back", "the battery died on me yesterday", "help", "hide the evidence", "exit strategy", "what's on my desktop"):
    check(f"left to Haiku: {q!r}", label(q) is None, label(q))
check("typing is never a command", label("type next desktop") == "type 'next desktop'", label("type next desktop"))
steps, did, rest = sd.split_plan("open Blender and draw a red car")
check("Blender opens while Haiku thinks", [s.label for s in steps] == ["open Blender"] and rest == ["draw a red car"], (steps, rest))
check("two commands in one breath", label("open Safari and put the window on the left") == "open Safari | window left", label("open Safari and put the window on the left"))

# menus
items = [(("Tab", "Duplicate Tab"), 1), (("File", "New Folder"), 2), (("File", "Export", "PDF…"), 3), (("File", "Move to Trash"), 4), (("File", "Print…"), 5),
         (("Tab", "Mute Site"), 6), (("Google Chrome", "Quit Google Chrome"), 7), (("Mailbox", "Erase Deleted Items…"), 8), (("Edit", "Speech", "Start Speaking"), 9)]
for words, want in {"duplicate this tab": 1, "New Folder": 2, "File > Export > PDF": 3, "file > pdf": 3, "File > Export > PDF…": 3, "mute this tab": 6, "start speaking": 9, "nothing": None, "duplicate": None}.items():
    got = mac.menu_match(words.lower() if ">" not in words else words, items)
    check(f"menu {words!r}", (got and got[1]) == want, got)
mac._MENUS[1] = (time.monotonic(), items)
check("a menu command by its name is instant", label("duplicate this tab") == "menu Tab > Duplicate Tab", label("duplicate this tab"))
for q in ("move to trash", "erase deleted items", "quit google chrome now"):
    check(f"a risky menu command is not: {q!r}", "menu" not in str(label(q)), label(q))
mac._MENUS.clear()


def asks(text):
    step = sd.act_steps(text)[0]
    try:
        sd.judge(step, None)
        return False
    except sd.NeedsOK:
        return True


for q, want in {"quit Calculator": True, "menu File > Move to Trash": True, "menu File > Delete": True, "menu App > Log Out": True, "menu File > Export > PDF": False,
                "next desktop": False, "drag #1 to #2": False, "move the window to the left half": False}.items():
    check(f"Haiku {'must ask before' if want else 'may'} {q!r}", asks(q) == want)

# geometry
moved = []
mac.ax_window, mac.frame, mac.get = (lambda w=None: "w"), (lambda w: (100, 100, 800, 600)), (lambda e, n: None)
mac.screen_area, mac.set_frame = (lambda b: (0, 30, 1470, 860)), (lambda w, b: moved.append(tuple(round(v) for v in b)))
for where, want in {"left": (0, 30, 735, 860), "bottom right": (735, 460, 735, 430), "full": (0, 30, 1470, 860), "center": (335, 160, 800, 600), "bigger": (0, 30, 1000, 750),
                    "smaller": (180, 160, 640, 480)}.items():
    mac.place(where)
    check(f"window {where}", moved[-1] == want or where == "bigger" and moved[-1][2:] == want[2:] and min(moved[-1][:2]) >= 0, moved[-1])
trail = mac.outline("circle", [300, 200, 80])
check("a circle closes", len(trail) > 40 and abs(trail[0][0] - 380) < 1 and all(abs(((x - 300) ** 2 + (y - 200) ** 2) ** .5 - 80) < .01 for x, y in trail))

# desktops: arrows until it is there, and a plain answer at the end of the row
where = {"now": 0}
mac.desktops = lambda: ([5, 4, 6], where["now"])
mac.ctrl_arrow = lambda right: where.update(now=where["now"] + (1 if right else -1))
mac.to_desktop(n=3)
check("desktop 3 from desktop 1", where["now"] == 2)
sd.D.focus_target = lambda: None
sd.ANSWER.clear()
out = []
check("past the last desktop is said, not sent to Haiku", sd.run_fast(sd.plan("next desktop"), out.append) is None and "last desktop" in sd.ANSWER[0], sd.ANSWER)
sd.ANSWER.clear()
sd.run_fast(sd.plan("which desktop am I on"), out.append)
check("which desktop", sd.ANSWER == ["Desktop 3 of 3."], sd.ANSWER)
sd.ANSWER.clear()

# the line to Blender
got = []


def fake_blender():
    server = socket.socket(socket.AF_UNIX); server.bind(os.environ["BLACKBIRD_BLENDER_SOCKET"]); server.listen(4)
    while True:
        conn, _ = server.accept()
        line = json.loads(conn.makefile().readline()); got.append(line)
        if line["op"] != "part":
            conn.sendall(b'{"ok": true, "done": 2, "start": false, "objects": ["Roof (mesh) at (0, 0, 2)"]}\n')
        conn.close()


check("no Blender, no waiting", not sd.BLENDER.alive())
for n in range(3):
    sd.BLENDER.keep(f"add cube size={n}" + " " * 40_000 + "# end", {"ok": True, "done": 1} if n else {"ok": False, "error": "line 1: no"})
kept = sd.BLENDER_SOCKET.with_name("blender-scripts.txt")
check("the newest builds are kept, not all of them", "size=2" in kept.read_text() and "size=0" not in kept.read_text() and "1 steps done" in kept.read_text() and "live" not in kept.parts, kept)
threading.Thread(target=fake_blender, daemon=True).start()
time.sleep(0.1)
sd.front_owner = lambda: ("Blender", 1)
check("Blender answers", sd.BLENDER.alive())
steps = 'add cube Größe\nadd text "Hi / you" at 0 0 2\ndone'
raw = json.dumps({"steps": steps, "last": True})
parts = [sd.script_so_far(raw[:cut]) for cut in range(len(raw))]
check("steps can be read while they are still being written", parts[-1] == steps and all(steps.startswith(p) for p in parts) and [len(p) for p in parts] == sorted(len(p) for p in parts), parts)
check("a request about 3D carries the scene", "Roof" in sd.BLENDER.scene("make the roof in blender bigger") and sd.BLENDER.scene("open my mail") == "")
check("running apps are looked up fresh, not in NSWorkspace's frozen list", "NSWorkspace" not in vars(sd.MAC) and sd.MAC.running("Finder") is not None and sd.MAC.running("Nonesuch") is None)
print(f"{good} passed, {bad} failed")
import shutil
shutil.rmtree(box, ignore_errors=True)
sys.stdout.flush()
os._exit(bool(bad))
