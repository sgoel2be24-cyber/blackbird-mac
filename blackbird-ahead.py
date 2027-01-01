"""What is done before it is sure that you have finished speaking.

Your words are read about 0.2 s after your voice stops. Whether you go on is only known 0.35 to 0.45 s after it ("open Notes" ... "on the
other desktop"), and until 2027-01-01 a command simply waited for that. Two things need not wait:

* What is taken back without a trace is done at once: scrolling, the next tab, another desktop, an app that is open already. Should you go on
  with something else, it is taken back first, and then the whole sentence counts.
* For a click and for "send it" the window is read in that time, so that the button is found when the time is up. Before the click macOS is
  asked whether the button is still there (under a millisecond); if not, the window is read again, as before.

Only for one command alone, heard without doubt, while nothing else runs. Nothing is opened, sent, closed or typed ahead.
"""

from __future__ import annotations

import re
import threading
import time
from pathlib import Path
from typing import Any, Callable

S: dict[str, Any] = {}  # blackbird's own names
SURE = 0.5    # a command that waits no longer than this is whole as said; a longer one may be the beginning of a name ("open Claude" ... "in Chrome")
QUIET = 0.45  # ... and is done ahead after so much silence
KEEP = 12.0   # so long after it was done it can be taken back
LOOK_FOR = 1.5  # a window read so long ago is read again
_DESKTOP = re.compile(r"desktop (?:to the (?:right|left)|\d+|last)|Mission Control|show the desktop")
_SCROLL = re.compile(r"scroll (up|down|left|right) (\d+)")
_OTHER_WAY = {"up": "down", "down": "up", "left": "right", "right": "left"}


def way_back(step) -> Callable[[], None] | None:
    """How to take this step back, or None: then it is not done ahead. Asked before it is done."""
    actuator = lambda: S["D"].actuator
    if step.kind == "scroll" and (m := _SCROLL.fullmatch(step.label)):
        was = S["SCROLLED"][0]

        def scroll_back() -> None:
            actuator().scroll(_OTHER_WAY[m[1]], int(m[2]))
            S["SCROLLED"][0] = was
        return scroll_back
    if step.kind == "tab" and step.label in ("next tab", "previous tab"):
        return lambda: S["MAC"].step_tab(-1 if step.label == "next tab" else 1)
    if step.kind == "desktop" and _DESKTOP.fullmatch(step.label):
        view, (ids, at) = S["MAC"].view(), S["MAC"].desktops()

        def desktop_back() -> None:
            S["MAC"].to_view(view)
            if (now := S["MAC"].desktops())[1] != at and len(now[0]) == len(ids):
                S["MAC"].to_desktop(at + 1)
        return desktop_back
    if step.kind == "open" and step.opens_app and (name := Path(step.opens_app).stem) != "Blender" and S["has_windows"](name):
        before = S["D"].target()
        if before is None:
            return None

        def app_back() -> None:
            now = S["D"].target()
            if now is not None and now.pid != before.pid and now.app.lower() == name.lower():  # (you have not gone elsewhere yourself)
                S["D"].windows.activate(before)
        return app_back
    return None


def further(done, wanted) -> tuple[str, int] | None:
    """From one scrolling to another along the same line: (which way, how much) is still to go."""
    a, b = (_SCROLL.fullmatch(step.label) if step.kind == "scroll" else None for step in (done, wanted))
    if a is None or b is None or b[1] not in (a[1], _OTHER_WAY[a[1]]):
        return None
    left = (int(b[2]) if b[1] == a[1] else -int(b[2])) - int(a[2])
    return (a[1] if left > 0 else _OTHER_WAY[a[1]]), abs(left)


class Did:
    def __init__(self, step, back) -> None:
        self.step, self.back, self.at = step, back, time.monotonic()


class Ahead:
    def __init__(self) -> None:
        self.lock = threading.RLock()  # held while something is done ahead: the request itself waits for it
        self.did: Did | None = None
        self.seen: tuple | None = None  # (the window, what was in it, when): for the first look of the next request
        self.pid = 0                   # ... and whose it was
        self.turn = 0                  # goes up when a request is taken up: what has not begun by then does not begin any more

    # while you pause

    def begin(self, steps, rest, still: Callable[[], bool], pause: float = 0.0, silent: Callable[[], float] = lambda: 1.0, note=lambda line: None) -> None:
        """You paused after these steps. still: have you said nothing since, and does nothing else run?"""
        if len(steps) != 1 or rest:
            return
        step, turn = steps[0], self.turn
        if step.kind in ("click", "press"):
            self.look(still)
            return
        while pause > SURE and silent() < QUIET:
            if not still() or self.turn != turn:
                return
            time.sleep(0.02)
        with self.lock:
            if self.turn != turn or self.did is not None or not still() or not S["may_control"]() or S["screen_locked"]():
                return
            try:
                back = way_back(step)
                if back is None or not still():
                    return
                if S["BRIDGE"] is not None:
                    S["BRIDGE"].step_aside()
                with S["INPUT_LOCK"]:
                    S["before_input"](step)
                    S["run_step"](step, S["Run"](), more=False)
            except Exception:  # the request itself does it again, and says what is wrong
                return
            self.did = Did(step, back)
        note(f"  (done as you paused: {step.label})")

    def look(self, still: Callable[[], bool]) -> None:
        window = S["D"].target()
        if window is None or not S["may_control"]():
            return
        at = time.time()
        try:
            snap = S["D"].snapshot(window=window)
        except Exception:
            return
        if still():
            self.seen = (window, snap.elements, at)

    # when the request comes

    def settle(self, steps, note=lambda line: None) -> None:
        """A request begins with these steps (none: Claude gets it). What was done ahead for other words is taken back."""
        with self.lock:
            self.turn += 1
            if self.seen is not None and (not steps or steps[0].kind not in ("click", "press") or S["D"].last_input_t > self.seen[2]):
                self.seen = None
            did = self.did
            if did is None or steps and self._same(did.step, steps[0]) and time.monotonic() - did.at < KEEP:
                return
            self.did = None
            if time.monotonic() - did.at >= KEEP:
                return
            try:
                with S["INPUT_LOCK"]:
                    if steps and (by := further(did.step, steps[0])) is not None:  # "scroll down" ... "a little": one movement to where it should be, not back and there again
                        if by[1]:
                            S["D"].actuator.scroll(*by)
                        S["SCROLLED"][0] = _SCROLL.fullmatch(steps[0].label)[1]
                        self.did = Did(steps[0], lambda: None)
                    else:
                        did.back()
            except Exception:
                return
        note(f"  (taken back, you went on: {did.step.label})")

    def take(self, step) -> bool:
        """Is this step done already? Only once: "next tab" said again is another one."""
        with self.lock:
            did, self.did = self.did, None
            return did is not None and self._same(did.step, step) and time.monotonic() - did.at < KEEP

    def forget(self) -> None:
        """The sentence came to nothing (a cough): what is done stays."""
        with self.lock:
            self.turn += 1
            self.did = self.seen = None

    @staticmethod
    def _same(a, b) -> bool:
        return (a.kind, a.label, a.data) == (b.kind, b.label, b.data)

    # what was read while you paused

    def elements(self):
        """The controls of the window in front as read just now, or None when they may have changed since. Only once: who waits for a button looks anew."""
        seen, self.seen = self.seen, None
        if seen is None:
            return None
        window, elements, at = seen
        now = S["D"].target()
        if now is None or (now.id, now.pid, now.title, tuple(now.box)) != (window.id, window.pid, window.title, tuple(window.box)) \
                or not 0 <= time.time() - at < LOOK_FOR or touched_within(time.time() - at):
            return None
        self.pid = window.pid
        return elements

    def there(self, e) -> bool:
        """Is this control still where it was? macOS is asked what lies at its middle."""
        MAC = S["MAC"]
        if not e.name or e.box is None:
            return False
        try:
            x, y = e.center if hasattr(e, "center") else (e.x, e.y)
            node = MAC.at_point(self.pid, x, y)
            for _ in range(7):
                if node is None:
                    return False
                if MAC._same(MAC.frame(node), e.box):
                    names = [n for a in ("AXTitle", "AXDescription", "AXValue") if isinstance(n := MAC.get(node, a), str) and n.strip()]
                    if any(_alike(n, e.name) for n in names):
                        return True
                node = MAC.get(node, "AXParent")
        except Exception:
            pass
        return False

    def spot(self, words: str):
        """The place of a control by its words, when the window was read while you paused and it is still there."""
        if self.seen is None or S["icon_called"](words) is not None or S["_CROSS"].fullmatch(words) or (elements := self.elements()) is None:
            return None
        spot = S["_best_match"](words, elements)
        return spot if spot is not None and self.there(spot) else None


def _alike(a: str, b: str) -> bool:
    a, b = (" ".join(re.findall(r"\w+", t.lower())) for t in (a, b))
    return bool(a and b) and (a in b or b in a)


def touched_within(seconds: float) -> bool:
    """Has somebody scrolled, clicked or typed in the last seconds?"""
    import Quartz

    since = lambda kind: Quartz.CGEventSourceSecondsSinceLastEventType(Quartz.kCGEventSourceStateHIDSystemState, kind)
    return min(map(since, (Quartz.kCGEventScrollWheel, Quartz.kCGEventLeftMouseDown, Quartz.kCGEventKeyDown))) < seconds


AHEAD = Ahead()
