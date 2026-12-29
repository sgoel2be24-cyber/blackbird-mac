"""The Mac commands on the real screen, about a minute: hands off the mouse and keyboard. Run it in Terminal.
Works in its own Safari window with its own pages, puts back what it changes, saves and sends nothing."""
import importlib.util, os, subprocess, sys, tempfile, time
from pathlib import Path

sys.argv = ["blackbird.py"]
spec = importlib.util.spec_from_file_location("blackbird", str(Path(__file__).resolve().parent.parent / "blackbird.py"))
sd = importlib.util.module_from_spec(spec); spec.loader.exec_module(sd)
mac, D = sd.MAC, sd.D
good = bad = 0
PAGE = """<!doctype html><meta charset=utf-8><title>%s</title><body style="font:20px sans-serif;margin:20px">
<h2>%s</h2><button draggable=true id=a ondragstart="event.dataTransfer.setData('text','x')">Apple</button>
<button id=b style="margin-left:300px;padding:30px" ondragover="event.preventDefault()" ondrop="event.preventDefault();say('dropped')">Basket</button>
<button onclick="say(event.shiftKey?'shift':'plain')">Pebble</button><br><canvas id=c width=700 height=330 style="border:1px solid;margin-top:10px"></canvas>
<script>const name=document.title,c=document.getElementById('c'),x=c.getContext('2d');let on=0,n=0;function say(s){document.title=name+' '+s}
c.onmousedown=e=>{on=1;n=0;x.beginPath();x.moveTo(e.offsetX,e.offsetY)};c.onmousemove=e=>{if(on){n++;x.lineTo(e.offsetX,e.offsetY);x.stroke()}};
c.onmouseup=e=>{on=0;say('stroke '+n)};document.addEventListener('contextmenu',e=>{e.preventDefault();say('right')})</script>"""


def check(name, ok, detail="", took=None):
    global good, bad
    good, bad = good + bool(ok), bad + (not ok)
    print(("  ✓ " if ok else "  ✗ ") + name + (f"   {took * 1000:.0f} ms" if took is not None else "") + ("" if ok else f"   {str(detail)[:260]}"), flush=True)


def say(q, test=lambda: True, wait=2.0):
    """One command the way blackbird runs it; how long until its effect shows."""
    steps = sd.plan(q)
    if not steps:
        return check(q, False, "not instant")
    t0 = time.monotonic()
    error = sd.run_fast(steps, lambda line: None)
    ok = error is None and sd._until(test, wait) is not None
    check(q, ok, error or (sd.ANSWER, title(), mac.desktops(), "panel open" if mac.browser_panel() is not None else "no panel", [(w.title[:12] if w.title.startswith("Sky") else len(w.title), tuple(w.box)) for w, _ in D.windows._marked() if w.app == "Safari"]), time.monotonic() - t0)
    sd.ANSWER.clear()
    return ok


def title():
    w = D.target()
    return w.title if w else ""


def mine():
    w = D.target()
    return w is not None and w.app == "Safari" and w.title.startswith("Sky ")


def box():
    return mac.frame(mac.ax_window())


def safari():
    from AppKit import NSWorkspace
    app = next((a for a in NSWorkspace.sharedWorkspace().runningApplications() if a.bundleIdentifier() == "com.apple.Safari"), None)
    return (app.processIdentifier(), mac.get(mac.app_element(app.processIdentifier()), "AXWindows") or []) if app else (0, [])


def clean_up():
    """Close the test pages, and a window they were in once nothing but an empty start page is left there."""
    pid, windows = safari()
    for w in windows:
        view = type("W", (), dict(pid=pid, app="Safari", title="x", box=mac.frame(w)))
        strip = mac.tabs(view)
        ours = [e for t, e, _ in strip if t.startswith("Sky ")]
        if not ours and not str(mac.get(w, "AXTitle") or "").startswith("Sky "):
            continue
        others = [t for t, _, _ in strip if not t.startswith("Sky ") and t != "Start Page"]
        for e in ours if others else []:
            mac.close_one(e); time.sleep(0.1)
        if not others:
            mac.press(mac.get(w, "AXCloseButton"))
        time.sleep(0.4)


def ours_in_front():
    if sd._until(lambda: mine() or mac.browser_panel() is not None, 2) is None:
        raise SystemExit(f"the test window is not in front ({(D.target() or type('W', (), dict(app='nothing'))).app}); stopped")


if sd.screen_locked():
    sys.exit("the screen is locked")
began = mac.desktops()[1]
dark = bool(mac.P["SLSGetAppearanceThemeLegacy"]())
folder = Path(tempfile.mkdtemp(prefix="sky"))
clean_up()  # pages an earlier run left behind
for n in ("One", "Two", "Three"):
    (folder / f"{n}.html").write_text(PAGE % (f"Sky {n}", f"blackbird test page {n}"))
try:
    # desktops
    count = len(mac.desktops()[0])
    if count > 1:
        first = 2 if began == 0 else 1
        say(f"go to desktop {first}", lambda: mac.desktops()[1] == first - 1)
        say("next desktop" if first == 1 else "previous desktop", lambda: mac.desktops()[1] == (1 if first == 1 else 0))
        say(f"desktop {began + 1}", lambda: mac.desktops()[1] == began)
    time.sleep(0.1)
    check("no key stays held after switching desktops", mac.held_keys() == 0, hex(mac.held_keys()))
    say("mission control", lambda: mac.view() == "mc"); time.sleep(0.3)
    say("mission control", lambda: mac.view() == "mc")  # said twice it stays open
    say("exit mission control", lambda: mac.view() == "")
    say("show me the windows of this app", lambda: mac.view() == "appexpose"); time.sleep(0.3)
    say("show the desktop", lambda: mac.view() == "desktop"); time.sleep(0.3)
    say("bring the windows back", lambda: mac.view() == "")
    # a window of our own
    subprocess.run(["open", "-a", "Safari"]); sd.wait_front("Safari", 8)
    time.sleep(0.8)
    before = title()
    D.actuator.press_keys(["cmd", "n"]); time.sleep(1.0)
    for n in ("One", "Two", "Three"):
        subprocess.run(["open", "-a", "Safari", str(folder / f"{n}.html")])
        if sd._until(lambda: title() == f"Sky {n}", 6) is None:
            raise SystemExit(f"the test page did not open (in front: {title()[:40]!r}); stopped")
    names = [t for t, _, _ in mac.tabs()]
    if not mine():
        raise SystemExit("not our window; stopped")
    print("   tabs:", len(names))
    # tabs
    say("switch to the Sky One tab", lambda: title().startswith("Sky One"))
    say("next tab", lambda: title().startswith("Sky Two"))
    say("go to the Sky Three tab", lambda: title().startswith("Sky Three"))
    D.actuator.press_keys(["cmd", "l"]); time.sleep(0.5)
    print("   favourites panel open:", mac.browser_panel() is not None)
    say("next tab", lambda: mac.browser_panel() is None and next((i for i, t in enumerate(mac.tabs()) if t[2]), 0) == 0)
    say("previous tab", lambda: title().startswith("Sky Three"))
    say("close the Sky Two tab", lambda: not any("Sky Two" in t for t, _, _ in mac.tabs()) and title().startswith("Sky Three"))
    mac.menus(D.target().pid)
    if sd.plan("duplicate this tab"):
        say("duplicate this tab", lambda: sum("Sky Three" in t for t, _, _ in mac.tabs()) == 2)
    ours = all(t.startswith(("Sky", "Start", "Fav", "New", "Unti")) for t, _, _ in mac.tabs())
    check("only our own tabs here", ours, [t[:20] for t, _, _ in mac.tabs()])
    if ours:
        say("close the other tabs", lambda: len(mac.tabs()) <= 1 and title().startswith("Sky Three"))
    # windows
    was = box()
    ax, ay, aw, ah = mac.screen_area(was)
    near = lambda a, b: abs(a - b) <= 12
    say("move the window to the left half", lambda: near(box()[0], ax) and near(box()[2], aw / 2) and near(box()[3], ah))
    say("put the window on the right", lambda: near(box()[0], ax + aw / 2))
    say("maximize the window", lambda: near(box()[2], aw) and near(box()[3], ah))
    say("center the window")
    # the mouse: drawing, dragging, choosing
    D.last_shot = (1.0, (0, 0), 1.0)
    ours_in_front()
    mac.close_panel()
    if True:
        x, y, w, h = box()
        cx, cy = round(x + 350), round(y + h - 200 if h < 700 else y + 400)
        D.actuator.press_keys(["cmd", "l"]); time.sleep(0.5)  # draw with the favourites panel in the way
        print("   favourites panel open:", mac.browser_panel() is not None)
        say(f"draw circle {cx},{cy} 60", lambda: "stroke" in title() and int(title().split()[-1]) >= 12)
        say(f"stroke {cx - 200},{cy} {cx - 100},{cy - 60} {cx},{cy}", lambda: "stroke" in title())
        ours_in_front()
        say("shift click Pebble", lambda: title().endswith("shift"))
        say("drag Apple to Basket", lambda: title().endswith("dropped"))
        ours_in_front()
        say("right click here", lambda: title().endswith("right"))
    if count > 1 and mine():
        here = mac.desktops()[1]
        q = "move this window to the " + ("next" if here < count - 1 else "previous") + " desktop"
        say(q, lambda: mac.desktops()[1] != here and mine(), 3)
        time.sleep(0.4)
        say("move this window to the " + ("previous" if here < count - 1 else "next") + " desktop", lambda: mac.desktops()[1] == here and mine(), 3)
    say("minimize this window", lambda: not mine())
    say("bring the window back", mine)
    # the system
    say("turn off dark mode" if dark else "dark mode", lambda: bool(mac.P["SLSGetAppearanceThemeLegacy"]()) != dark)
    say("dark mode" if dark else "light mode", lambda: bool(mac.P["SLSGetAppearanceThemeLegacy"]()) == dark)
    for q in ("what time is it", "battery"):
        t0 = time.monotonic(); sd.run_fast(sd.plan(q), lambda line: None); check(q, sd.ANSWER, "", time.monotonic() - t0); print("     ", sd.ANSWER); sd.ANSWER.clear()
finally:
    clean_up()
    if bool(mac.P["SLSGetAppearanceThemeLegacy"]()) != dark:
        mac.dark_mode(dark)
    try:
        mac.to_desktop(n=began + 1)
    except Exception as exc:
        print("back to your desktop:", exc)
    import shutil
    shutil.rmtree(folder, ignore_errors=True)
print(f"{good} passed, {bad} failed", flush=True)
os._exit(bool(bad))
