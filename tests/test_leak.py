"""Does what runs all day leave anything behind? A window of this very program, which nobody sees, is read again and again, the way blackbird reads the
one in front, in a thread that never ends."""
import ctypes
import importlib.util
import os
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.argv = [sys.argv[0], "--dry-run"]
spec = importlib.util.spec_from_file_location("blackbird", ROOT / "blackbird.py")
bb = importlib.util.module_from_spec(spec)
sys.modules["blackbird"] = bb
spec.loader.exec_module(bb)
right = wrong = 0


def check(name: str, ok: bool, more: str = "") -> None:
    global right, wrong
    right, wrong = right + ok, wrong + (not ok)
    print(f"  {'✓' if ok else '✗'} {name}{' · ' + more if more else ''}", flush=True)


def footprint() -> int:
    room = (ctypes.c_uint64 * 64)()
    ctypes.CDLL("/usr/lib/libSystem.dylib").proc_pid_rusage(os.getpid(), 4, ctypes.byref(room))
    return room[9]


def left(fn, rounds: int) -> float:
    """KB that each round leaves."""
    for _ in range(max(5, rounds // 5)):
        fn()
    before = footprint()
    for _ in range(rounds):
        fn()
    return (footprint() - before) / rounds / 1024


def tests() -> None:
    import ApplicationServices as ax
    me = ax.AXUIElementCreateApplication(os.getpid())
    error, windows = ax.AXUIElementCopyAttributeValue(me, "AXWindows", None)
    children = ax.AXUIElementCopyAttributeValue(windows[0], "AXChildren", None)[1] if windows else []
    check("the test window can be read", not error and len(children) > 200, f"{len(children)} things in it")

    def walk() -> None:
        for _ in range(100):
            list(children)

    def swept() -> None:
        with bb.swept():
            walk()
    bare = next((each for each in (left(walk, 60) for _ in range(5)) if each > 0), 0.0)  # (below zero: macOS took memory back meanwhile, see least)
    clean = left(swept, 60)
    check("macOS leaves something each time a list is gone through", bare > 5, f"{bare:.1f} KB in 100")
    check("swept away it leaves nothing", clean < bare / 20, f"{clean:.2f} KB in 100")

    import types

    class Allowed:  # (a program may always read its own windows, but localdive asks for the permission first)
        AXIsProcessTrusted = staticmethod(lambda: True)

        def __getattr__(self, name: str):
            return getattr(ax, name)
    reader = bb._pruning_reader()(bb.D.windows)
    reader._services = Allowed()
    reader._root = lambda window: windows[0]
    target = types.SimpleNamespace(id=1, pid=os.getpid(), app="test", title="test", box=(-4000, -4000, 9000, 9000), focused=True, own=False, launcher=False)
    bb.D._reader = reader
    read = bb.D._read(target)
    check("blackbird reads it", len(read.elements) > 100, f"{len(read.elements)} things, {read.note or 'no note'}")

    def least() -> float:
        """The smallest of three (the window's own side works in between, more or less of it). Below zero macOS took memory back meanwhile, which says
        nothing about a reading: measured again (with all tests at once it was "-34.7 before", 2026-12-31)."""
        got: list[float] = []
        for _ in range(9):
            if (each := left(lambda: bb.D._read(target), 30)) > 0:
                got.append(each)
            if len(got) == 3:
                break
        return min(got, default=0.0)
    each = least()
    keep, bb.swept = bb.swept, __import__("contextlib").nullcontext
    before = least()
    bb.swept = keep
    check("and a reading leaves much less than it did", each < 0.6 * before, f"{each:.1f} KB each, {before:.1f} before")  # (what is left comes from the window's own side, which is this program too)

    import inspect
    loops = {"the screen watcher's events": bb.Eyes._events, "the readings of the window in front": bb.Eyes._refresher, "the watches": bb.Watches._loop, "your requests": bb.Live._work,
             "the menus of the app in front": bb.MAC.read_ahead, "the end of a sentence": bb.WhisperEars._watch, "the same with Apple": bb.AppleEars._watch, "what is heard": bb.AppleEars.start,
             "the window's state": bb.WINDOW.Bridge.watch_state, "its messages": bb.WINDOW.Bridge.read, "its check": bb.WINDOW.Bridge.keep_checking, "the tools Claude uses": bb.serve}
    for name, loop in loops.items():
        check(f"swept in each round: {name}", "swept" in inspect.getsource(loop))

    # read only when it is wanted
    eyes, reads = bb.Eyes(), []
    eyes.proc, eyes.QUIET, eyes.GAP = object(), 0.0, 0.0
    eyes.status["ax"] = True
    eyes.fresh = lambda: None
    eyes.read = lambda: reads.append(time.monotonic())
    eyes.needed = lambda: False
    eyes.stirred = -1e9
    threading.Thread(target=eyes._refresher, daemon=True).start()
    for _ in range(5):
        eyes.wake.set()
        time.sleep(0.03)
    check("nobody speaks: a page that moves is not read", not reads, f"{len(reads)} times")
    said = time.monotonic()
    eyes.stir()
    time.sleep(0.15)
    check("you begin to speak: it is read at once", len(reads) == 1 and reads[0] - said < 0.1, f"after {1000 * (reads[0] - said):.0f} ms" if reads else "never")
    eyes.wake.set()
    time.sleep(0.1)
    check("and kept read while you are at it", len(reads) == 2)
    eyes.stirred = -1e9
    eyes.needed = lambda: True
    eyes.wake.set()
    time.sleep(0.1)
    check("with its window open too", len(reads) == 3)
    eyes.proc = None
    eyes.wake.set()
    check("in Terminal always, as before", bb.Eyes().needed())


def run() -> None:
    try:
        time.sleep(0.3)
        try:
            tests()
        except Exception as error:
            check(f"{type(error).__name__}: {error}", False)
        print(f"\n{right} right, {wrong} wrong", flush=True)
    finally:
        os._exit(1 if wrong else 0)


from AppKit import NSApplication, NSBackingStoreBuffered, NSButton, NSTextField, NSWindow, NSWindowStyleMaskTitled  # noqa: E402

app = NSApplication.sharedApplication()
app.setActivationPolicy_(1)  # no icon in the Dock, never in front
window = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(((0, 0), (900, 700)), NSWindowStyleMaskTitled, NSBackingStoreBuffered, False)
window.setTitle_("blackbird leak test")
for i in range(240):
    thing = NSButton.buttonWithTitle_target_action_(f"Button {i}", None, None) if i % 3 == 0 else NSTextField.labelWithString_(f"Some words, number {i}")
    thing.setFrame_(((10 + (i % 6) * 145, 10 + (i // 6) * 17), (140, 16)))
    window.contentView().addSubview_(thing)
window.setAlphaValue_(0.0)
window.setIgnoresMouseEvents_(True)
window.orderBack_(None)
threading.Thread(target=run, daemon=True).start()
app.run()
