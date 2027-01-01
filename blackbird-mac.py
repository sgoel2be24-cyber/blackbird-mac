"""What a person does on a Mac besides clicking and typing, without a model and mostly without the mouse:
desktops, windows, tabs, menus, apps, sound, brightness, screenshots, dragging and drawing.

blackbird.py loads this file and hands it its own names (Step, D, ...). parse() turns one spoken or typed
command into steps, or None. The same commands work in Haiku's `act`.
"""

import base64
import ctypes
import datetime
import difflib
import io
import math
import os
import re
import subprocess
import threading
import time
import unicodedata
from pathlib import Path
from typing import Any
from urllib.parse import quote, quote_plus, unquote

import objc
import Quartz
from AppKit import NSEvent, NSPasteboard, NSPasteboardTypeString, NSRunningApplication, NSScreen
from ApplicationServices import (
    AXUIElementCopyActionNames,
    AXUIElementCopyAttributeValue,
    AXUIElementCopyElementAtPosition,
    AXUIElementCopyMultipleAttributeValues,
    AXUIElementCopyParameterizedAttributeValue,
    AXUIElementCreateApplication,
    AXUIElementPerformAction,
    AXUIElementSetAttributeValue,
    AXUIElementSetMessagingTimeout,
    AXValueCreate,
    AXValueGetValue,
    kAXValueCFRangeType,
    kAXValueCGPointType,
    kAXValueCGRectType,
    kAXValueCGSizeType,
)
from Foundation import NSURL, NSBundle

S: dict[str, Any] = {}  # blackbird.py's own names, filled in by it


def _private() -> dict[str, Any]:
    """Calls Apple does not document. Each is optional: what is missing only takes its command away."""
    found: dict[str, Any] = {}
    for where, calls in {
        "/System/Library/PrivateFrameworks/SkyLight.framework": [
            ("CGSMainConnectionID", b"i"), ("CGSCopyManagedDisplaySpaces", b"@i"),
            ("SLSGetAppearanceThemeLegacy", b"Z"), ("SLSSetAppearanceThemeLegacy", b"vZ")],
        "/System/Library/Frameworks/ApplicationServices.framework/Frameworks/HIServices.framework": [
            ("CoreDockSendNotification", b"v@i")],
    }.items():
        try:
            objc.loadBundleFunctions(NSBundle.bundleWithPath_(where), found, calls)
        except Exception:
            continue
    return found


P = _private()

# ---------------------------------------------------------------- accessibility, in short


def get(element, name: str) -> Any:
    error, value = AXUIElementCopyAttributeValue(element, name, None)
    return value if error == 0 else None


def children(element) -> list[Any]:
    return list(get(element, "AXChildren") or [])


def many(element, names: list[str]) -> list[Any]:
    error, values = AXUIElementCopyMultipleAttributeValues(element, names, 0, None)
    if error != 0 or values is None:
        return [None] * len(names)
    return [None if type(v).__name__ == "AXValueRef" else v for v in values]  # (a missing one comes as an error value)


def press(element) -> bool:
    return AXUIElementPerformAction(element, "AXPress") == 0


def app_element(pid: int):
    element = AXUIElementCreateApplication(pid)
    AXUIElementSetMessagingTimeout(element, 1.5)
    return element


def _pair(value, kind) -> tuple[float, float] | None:
    if value is None:
        return None
    ok, got = AXValueGetValue(value, kind, None)
    if not ok:
        return None
    return (got.x, got.y) if kind == kAXValueCGPointType else (got.width, got.height)


def frame(window) -> tuple[float, float, float, float] | None:
    at, size = _pair(get(window, "AXPosition"), kAXValueCGPointType), _pair(get(window, "AXSize"), kAXValueCGSizeType)
    return (*at, *size) if at and size else None


# ---------------------------------------------------------------- what lies on top
#
# A click goes to whatever is on top at that spot. On 2026-12-22 blackbird clicked an Apply button under a
# banner, reported "1 done", and Haiku told the person it was pressed. So before a click macOS is asked what
# is there, and after one whether a dialog came up. A few milliseconds each: only the elements at one point.

_DIALOGS = {"AXApplicationDialog", "AXApplicationAlertDialog", "AXSystemDialog", "AXDialog"}
_BUTTONS = {"AXButton", "AXPopUpButton", "AXMenuButton"}
_FIELDS = {"AXTextField", "AXTextArea", "AXComboBox", "AXSearchField"}


def at_point(pid: int, x: float, y: float):
    app = AXUIElementCreateApplication(pid)
    AXUIElementSetMessagingTimeout(app, 0.4)  # an app too busy to answer is no reason to wait
    error, element = AXUIElementCopyElementAtPosition(app, x, y, None)
    return element if error == 0 else None


def _same(a, b) -> bool:
    return a is not None and b is not None and all(abs(p - q) <= 3 for p, q in zip(a, b))


def _holds(node, box, x: float, y: float, end: float) -> bool:
    """Is the control with this box somewhere inside node? Looks only at what lies at the point."""
    todo = [node]
    while todo and time.monotonic() < end:
        e = todo.pop()
        f = frame(e)
        if _same(f, box):
            return True
        if f is None or f[2] <= 0 or f[3] <= 0 or (f[0] <= x <= f[0] + f[2] and f[1] <= y <= f[1] + f[3]):
            todo += children(e)
    return False


def _contents(node, most: int = 80) -> tuple[str, list[str]]:
    """(its words, the names of its buttons), in reading order."""
    words, buttons, todo = [], [], [node]
    while todo and most:
        most -= 1
        e = todo.pop()
        role, title, value, about, inside = many(e, ["AXRole", "AXTitle", "AXValue", "AXDescription", "AXChildren"])
        name = " ".join(str(title or about or (value if role == "AXStaticText" else "") or "").split())
        if role in _BUTTONS:
            buttons.append(name)
            continue
        if role == "AXStaticText" and name:
            words.append(name)
        todo += reversed(inside or [])
    return " ".join(words), buttons


def _is_dialog(e) -> bool:
    role, sub, modal = many(e, ["AXRole", "AXSubrole", "AXModal"])
    return role == "AXSheet" or (role != "AXWindow" and sub in _DIALOGS) or (role != "AXWindow" and modal is True)


def in_search_field() -> bool:
    """Does the keyboard go to an address or search field (Return searches there, and sends nothing)?"""
    try:
        focus = get(app_element(S["focused_pid"]()), "AXFocusedUIElement")
        if focus is None or get(focus, "AXRole") not in _FIELDS - {"AXTextArea"}:
            return False
        return get(focus, "AXSubrole") == "AXSearchField" or bool(re.search(
            r"\b(?:search|address)\b", " ".join(str(get(focus, a) or "") for a in ("AXDescription", "AXTitle", "AXPlaceholderValue")), re.I))
    except Exception:
        return False


def in_message_body() -> bool:
    """Is the keyboard in the text of a mail, where Return makes a new line and sends nothing?"""
    try:
        focus = get(app_element(S["focused_pid"]()), "AXFocusedUIElement")
        if focus is None or get(focus, "AXRole") in {"AXTextField", "AXComboBox"}:
            return False
        named = " ".join(str(get(focus, a) or "") for a in ("AXDescription", "AXTitle", "AXPlaceholderValue"))
        return bool(re.search(r"\b(?:message|mail|e-?mail) (?:body|text)\b|^body$", named.strip(), re.I)) or S["in_front"]()[0] == "Mail"
    except Exception:
        return False


def writing_place(pid: int | None = None) -> str | None:
    """The name of the text of several lines the keyboard is in ("" without a name): what is written on request goes there. None: it is in none."""
    area = _writing_in(pid)
    return None if area is None else next((" ".join(str(v).split())[:60] for a in ("AXDescription", "AXTitle") if (v := get(area, a))), "")


def _writing_in(pid: int | None = None):
    """The text of several lines the keyboard is in, of this app."""
    try:
        focus = get(app_element(pid or S["focused_pid"]()), "AXFocusedUIElement")
        for _ in range(6):  # (a paragraph inside an editor on a page)
            if focus is None or get(focus, "AXRole") in ("AXWindow", "AXWebArea"):
                return None
            if get(focus, "AXRole") == "AXTextArea":
                return focus
            focus = get(focus, "AXEditableAncestor") or get(focus, "AXParent")
    except Exception:
        pass
    return None


def number_there(typed: str = "") -> bool:
    """Does the field the keyboard is in hold a number, and nothing else? A country code ("+91") stays when a telephone number is typed after it."""
    try:
        focus = get(app_element(S["focused_pid"]()), "AXFocusedUIElement")
        if focus is None or get(focus, "AXRole") not in _FIELDS | {"AXIncrementor"} or get(focus, "AXRole") == "AXTextArea" or date_at_keyboard() is not None:
            return False
        value = get(focus, "AXValue")
        if re.fullmatch(r"\s*\+\d{1,3}\s*", str(value or "")) and len(re.findall(r"\d", typed)) >= 6 and not typed.strip().startswith("+"):
            return False
        return _figures(value)
    except Exception:
        return False


_FIELD_AT: dict[str, tuple[float, Any]] = {}  # name → (when, the field): a sentence is read several times while it is spoken


def number_field(name: str, told: bool = False):
    """The field with this name in the window in front that holds a number ("Exposure", "Scale"), or None. In a browser only a real number field:
    elsewhere it cannot be known what makes a page take the number. told: Claude has looked at the page and says "set" (a time in a plain field:
    'set "Playhead time" to 15:50' was refused, and cost 1.8 s, 2026-12-29)."""
    window, name = S["D"].target(), plain(name)
    if window is None or not name:
        return None
    key = f"{window.id} {name}{' told' * told}"
    if key in _FIELD_AT and time.monotonic() - _FIELD_AT[key][0] < (3 if _FIELD_AT[key][1] is not None else 0.3):  # (a page may still be loading)
        return _FIELD_AT[key][1]
    found = [(called != name, len(called), e) for called, e in number_fields(told) if set(name.split()) <= set(called.split())]
    pick = min(found, key=lambda f: f[:2])[2] if found and (not found[0][0] or len(found) == 1 or any(not f[0] for f in found)) else None
    _FIELD_AT.clear()
    _FIELD_AT[key] = (time.monotonic(), pick)
    return pick


def number_fields(told: bool = False) -> list[tuple[str, Any]]:
    """All such fields in the window in front, with their names."""
    window = S["D"].target()
    if window is None:
        return []
    web, elements = window.app.lower() in S["BROWSER_APPS"], S["D"].snapshot(window=window).elements
    real = getattr(S["D"].seen, "numbers", ())  # (those that are made for a number, by name and place)
    return [(called, e) for e in elements if e.role == "textbox" and e.visible and e.enabled and (called := plain(re.sub(r"\(.*?\)|[:*]", " ", e.name or "")))
            and ((e.name, e.box) in real or (told or not web) and _figures(e.value))]


_MEANT: dict[str, Any] = {}  # (a sentence is read several times while it is spoken)


def number_meant() -> str | None:
    """The field that "it" is in "put it at 130". "": the one the keyboard is in. When Haiku has just asked for a value, the one its question names: it had not
    clicked that field, and the 130 for the saturation went into the scale, set just before (2026-12-24). None: it cannot be told, so Haiku does it."""
    reply, at, window = S["LAST"]["reply"], S["LAST"]["at"], S["D"].target()
    if not reply or time.monotonic() - at > 30 or window is None or not S["asks_you"](reply):
        return ""
    if _MEANT.get("of") != (at, window.id) or time.monotonic() - _MEANT["at"] > 3:
        _MEANT.update(of=(at, window.id), field=_asked_for(reply), at=time.monotonic())
    return _MEANT["field"]


def _asked_for(reply: str) -> str | None:
    question = " ".join(re.findall(r"(?:[^.!?]|\.(?=\d))*\?", re.sub(r"\b(?:e\.g|i\.e|vs)\.", "", reply)))
    bare = lambda text: {w.removesuffix("s") for w in plain(re.sub(r"['’]s\b", "", text)).split()}  # "the shadows": Shadow opacity
    words = bare(question) - {"value", "number", "amount"}
    named = [called for called, _ in number_fields() if bare(called) <= words]
    named = [n for n in named if not any(bare(n) < bare(other) for other in named)]
    if not re.search(r"\b(?:what(?! else| next)|which|how (?!do|does|is|are|about)\w+)\b", question, re.I):  # "Shall I raise the contrast too?", "Anything else?"
        return None if named or re.search(r"\d|\b(?:high|low|loud|quiet|bright|dark|bigg|small)er\b", question, re.I) else ""  # ("Do you want it at 130 or 150?")
    if not named and re.search(r"\b(?:do|what(?:['’]?s| is)) next\s*\?|\bwhat now\b", question, re.I):
        return ""
    return named[0] if len(named) == 1 else None


def before_cursor() -> str | None:
    """The letter just before the cursor. None when something is selected, or the app does not tell."""
    try:
        e = get(app_element(S["focused_pid"]()), "AXFocusedUIElement")
        (at, long), _ = _selected(e)
        if long or at < 1:
            return None
        error, letter = AXUIElementCopyParameterizedAttributeValue(e, "AXStringForRange", AXValueCreate(kAXValueCFRangeType, (at - 1, 1)), None)
        return str(letter) if not error and letter else None
    except Exception:
        return None


def stands_there(text: str) -> bool:
    """Is it exactly this that stands before the cursor? Asked before much of it is taken away."""
    try:
        e, n = get(app_element(S["focused_pid"]()), "AXFocusedUIElement"), _units(text)
        (at, long), _ = _selected(e)
        if long or at < n:
            return False
        error, there = AXUIElementCopyParameterizedAttributeValue(e, "AXStringForRange", AXValueCreate(kAXValueCFRangeType, (at - n, n)), None)
        return not error and str(there or "").replace("\u00a0", " ") == text
    except Exception:
        return False


def soon(check, seconds: float) -> bool | None:
    """Like _until, for what takes a few hundredths of a second: it looks every few thousandths. None when it never was."""
    end = time.monotonic() + seconds
    while True:
        try:
            if check():
                return True
        except Exception:
            pass
        if time.monotonic() > end:
            return None
        time.sleep(0.006)


SENT: dict[str, Any] = {"text": "", "at": -1e9}  # typed just now: its keys may still be on their way when the next step begins
SET: dict[str, Any] = {}  # the number a field had before it was set at once: "no, go back" puts it there again


def keys_arrived(limit: float = 0.8) -> None:
    """Wait until what was typed just now stands in the text. Something else selected before that got the rest of the keys: a whole line of a poem was
    typed over (2026-12-24)."""
    text, SENT["text"] = SENT["text"], ""
    bare = lambda t: re.sub(r"\W+", "", str(t)).lower()
    tail, began = bare(text)[-40:], time.monotonic()
    if not tail or began - SENT["at"] > 2.0:
        return
    before, since = None, began
    try:
        while time.monotonic() - began < limit:
            e, value = get(app_element(S["focused_pid"]()), "AXFocusedUIElement"), None
            for _ in range(8):
                if e is None or isinstance(value := get(e, "AXValue") if get(e, "AXRole") in _FIELDS else None, str) and value:
                    break
                e = get(e, "AXEditableAncestor") or get(e, "AXParent")
            if not value and time.monotonic() - began > 0.1:  # (this app does not tell its text)
                return
            if value != before:
                before, since = value, time.monotonic()
            elif value and (tail in bare(value) or time.monotonic() - since > 0.25):  # (nothing more comes: autocorrected, or the keyboard is in another field)
                return
            time.sleep(0.02)
    except Exception:
        pass


def holds() -> str | None:
    """What stands in the field that has the keyboard. None when the app does not tell."""
    try:
        value = get(get(app_element(S["focused_pid"]()), "AXFocusedUIElement"), "AXValue")
        return value.strip("\n\u200b") if isinstance(value, str) else None
    except Exception:
        return None


def begins_there(text: str) -> bool:
    """Does the line that has the keyboard hold the beginning of this already, or all of it?"""
    try:
        e = get(app_element(S["focused_pid"]()), "AXFocusedUIElement")
        there = get(e, "AXValue") if get(e, "AXRole") in ("AXTextField", "AXComboBox", "AXSearchField") else None
        there = " ".join(there.split()).lower() if isinstance(there, str) else ""
        return len(there) > 2 and " ".join(text.split()).lower().startswith(there) and not _all_marked(e)  # (marked already: it is typed over anyway)
    except Exception:
        return False


def select_all() -> None:
    """cmd+a, and wait until it has happened: a browser asks its page first, and the first figure typed meanwhile was lost ("130" became "30", 2026-12-24)."""
    before = marked()
    S["D"].actuator.press_keys(["cmd", "a"])
    all_selected(before)


def marked() -> tuple:
    """What is selected now."""
    try:
        e = get(app_element(S["focused_pid"]()), "AXFocusedUIElement")
        return _selected(e) if e is not None else (None, "")
    except Exception:
        return None, ""


def _all_marked(e) -> bool:
    """Is all of this field selected already? (So it is when the keyboard came with the tab key.)"""
    words, value = _selected(e)[1], get(e, "AXValue")
    return bool(words) and (words == str(value) or _figures(words) and _figures(value) and _amount(words) == _amount(value))


def all_selected(before: tuple = (None, ""), limit: float = 0.25) -> None:
    """before: what was selected before the keys. That it is still so proves nothing: then it gets the time a browser needs."""
    e, began = get(app_element(S["focused_pid"]()), "AXFocusedUIElement"), time.monotonic()
    if before[1] or before[0] and before[0][1]:
        limit = min(limit, 0.05)
    while time.monotonic() - began < limit:
        spot, words = _selected(e) if e is not None else (None, "")
        if (words or spot and spot[1]) and (spot, words) != before:
            return
        if spot is None and time.monotonic() - began > 0.07 or get(e, "AXValue") == "":  # it does not tell, or there is nothing to select
            return
        time.sleep(0.008)


def set_number(name: str, number: str, by: bool = False, clicked: bool = False, told: bool = False) -> None:
    """Put a field at this number. name "": the one the keyboard is in. by: so much more (or less) than it has. clicked: it has the keyboard only just now."""
    actuator = S["D"].actuator
    keys_arrived()
    if name:
        _FIELD_AT.clear()
        if (field := number_field(name, told)) is None:
            raise LookupError(f"no field {name!r} that holds a number is in the window in front")
        x, y = field.center

        def in_it() -> bool | None:  # (the field set before this one holds a number too, and may still have the keyboard)
            box = frame(get(app_element(S["focused_pid"]()), "AXFocusedUIElement"))
            return number_there() and box is not None and box[0] <= x <= box[0] + box[2] and box[1] <= y <= box[1] + box[3] or None
        if not soon(in_it, 0.0):
            actuator.click(x, y)
            clicked = True
        if soon(in_it, 0.5) is None:
            raise LookupError(f"the keyboard did not go into the field {name!r}")
    if not number_there():
        raise LookupError("the keyboard is in no field that holds a number")
    e = get(app_element(S["focused_pid"]()), "AXFocusedUIElement")
    if by:
        if not isinstance(had := _exactly(get(e, "AXValue")), float):
            raise LookupError("what the field holds is no number to add to")
        number = _written(had + float(number))
    had, box, page = get(e, "AXValue"), frame(e), _page(e)  # (before it changes: some pages draw the field anew then)
    for attempt in range(2):
        if clicked and not attempt or not _all_marked(e):  # (else the browser marks it a second time, after the first figure. Right after a click
            select_all()  # the selection told is still the one from before)
        actuator.type_text(number)
        time.sleep(0.03)
        actuator.press_keys(["tab"])  # (it takes the number when the keyboard leaves it. Enter could send a form)
        if soon(lambda: get(app_element(S["focused_pid"]()), "AXFocusedUIElement") != e, 0.3):
            actuator.press_keys(["shift", "tab"])  # back, for "ten more"
            soon(lambda: get(app_element(S["focused_pid"]()), "AXFocusedUIElement") == e, 0.3)
        there = lambda value: _amount(value) == _amount(number) or ":" in number and _clock(value) == _clock(number)
        soon(lambda: there(get(e, "AXValue")), 0.1)
        now = get(e, "AXValue")
        if not _figures(now) or there(now):
            break
        if attempt or get(app_element(S["focused_pid"]()), "AXFocusedUIElement") != e:
            raise LookupError(f"it is at {now} now, not at {number}")
        time.sleep(0.05)  # keys that crossed: once more
    earlier = dict(SET)
    SET.clear()
    if isinstance(_amount(had), float):
        SET.update(earlier=earlier, focus=e, name=name or re.sub(r"\(.*?\)", "", _called(e)).strip(), field=e, was=_written(_exactly(had)), pid=S["focused_pid"](), at=time.monotonic(),
                   page=page, box=box, now=number)
    _FIELD_AT.clear()  # (it was read before the number changed)


# ---------------------------------------------------------------- dates and times on a page
#
# A browser's own field for a date is made of small ones: month, day, year, and hour, minutes, am/pm. What is typed goes into the one that has the
# keyboard, Safari does not go on to the next by itself, and a date that lacks a part counts as none at all. In two of four job forms the date stayed
# empty, and nobody noticed (SkyBench, 2027-01-01). So each part is given the keyboard, gets its figures, and is read again.

DATE_FIELDS = {"AXDateTimeArea", "AXDateField", "AXTimeField"}  # (Safari's, and Chrome's two)
_DATE_PARTS = ("year", "month", "day", "hour", "minute", "second")
_MONTHS = {name: n for n, name in enumerate("january february march april may june july august september october november december".split(), 1)}
_MONTH = "|".join(f"{name[:3]}(?:{name[3:]})?" if name != "september" else "sept?(?:ember)?" for name in _MONTHS)


def date_parts(field) -> list[tuple[str, Any, int | str | None, bool]]:
    """The parts of a date field as they stand there: (what it is, the part, what it holds, has it the keyboard)."""
    found, todo, safari = [], [(field, 0)], get(field, "AXRole") == "AXDateTimeArea"
    while todo:
        e, deep = todo.pop()
        role, title, value, told, focused = many(e, ["AXRole", "AXTitle", "AXValue", "AXValueDescription", "AXFocused"])
        if role != "AXIncrementor":
            todo += [(k, deep + 1) for k in reversed(children(e))] if deep < 7 and role != "AXPopUpButton" else []
            continue
        called, told = str(title or "").lower(), str(told or "").strip().lower()
        kind = next((k for k in _DATE_PARTS if called.startswith(k)), "half")
        if kind == "half":  # (Safari says PM of an empty one, too, and -1)
            holds = told[0] if told in ("am", "pm") and not (isinstance(value, (int, float)) and value < 0) else None
        else:
            holds = int(value) if isinstance(value, (int, float)) and (value > 0 or value == 0 and (safari and kind in ("minute", "second") or told == "00")) else None  # (Safari's empty minutes say 0 like its full hour)
        found.append((kind, e, holds, bool(focused)))
    return found


def date_shown(field, parts: list | None = None) -> str:
    """What a date field holds: "2027-05-14", "17:30", "2027-05-14 17:30". "": nothing."""
    # (Its own value is not to be trusted: Safari gives today's date for an empty one, Chrome the one from before, 2027-01-01)
    there = {kind: holds for kind, _, holds, _ in (date_parts(field) if parts is None else parts)}
    if all(holds is None or kind in ("minute", "second") and not holds for kind, holds in there.items()):
        return ""
    if missing := [{"half": "am or pm"}.get(kind, kind) for kind, holds in there.items() if holds is None]:
        return f"not complete: no {', no '.join(missing)}"
    hour = there.get("hour")
    if there.get("half") and hour is not None:
        hour = hour % 12 + 12 * (there["half"] == "p")
    day = "-".join(f"{there[k]:0{4 if k == 'year' else 2}d}" for k in ("year", "month", "day") if k in there)
    return " ".join(x for x in (day, f"{hour:02d}:{there.get('minute') or 0:02d}" if hour is not None else "") if x)


def date_meant(text: str, kinds: list[str]) -> dict[str, int] | None:
    """The year, month, day, hour and minute these words name, for a field with these parts. None: they are no date and no time.
    With strokes ("05/14/2027") the day and the month come in the field's own order."""
    said, found = f" {' '.join(re.sub(r'(?<=[0-9])t(?=[0-9])', ' ', text.strip().lower()).replace(',', ' ').split())} ", {}

    def take(pattern: str) -> re.Match | None:
        nonlocal said
        if m := re.search(rf"(?<![\w/:.-])(?:{pattern})(?![\w/:-])", said):
            said = said[:m.start()] + " " + said[m.end():]
        return m
    if m := take(r"(\d{1,2})[:.](\d\d)(?::(\d\d)(?:\.\d+)?)? ?([ap])\.?m\.?") or take(r"(\d{1,2}):(\d\d)(?::(\d\d)(?:\.\d+)?)?()") or take(r"(\d{1,2})()() ?([ap])\.?m\.?"):
        hour, half = int(m[1]), m[4]
        if half and not 1 <= hour <= 12:
            return None
        found.update(hour=hour % 12 + 12 * (half == "p") if half else hour, minute=int(m[2] or 0), second=int(m[3] or 0))
    elif m := take("noon|midday|midnight"):
        found.update(hour=0 if m[0] == "midnight" else 12, minute=0, second=0)
    elif "day" not in kinds and "hour" in kinds and (m := take(r"([01]\d|2[0-3])([0-5]\d)")):
        found.update(hour=int(m[1]), minute=int(m[2]), second=0)
    first, second = sorted(("day", "month"), key=lambda k: kinds.index(k) if k in kinds else 9)
    if m := take(r"(\d{4})[-/.](\d{1,2})(?:[-/.](\d{1,2}))?"):
        found.update(year=int(m[1]), month=int(m[2]), **({"day": int(m[3])} if m[3] else {}))
    elif m := take(r"(\d{1,2})[-/. ](\d{1,2})[-/. ](\d{4})"):
        a, b = int(m[1]), int(m[2])
        found.update({first: a, second: b, "year": int(m[3])})
        if found["month"] > 12 >= found["day"]:  # (it can only be meant the other way round)
            found.update(day=found["month"], month=found["day"])
    elif m := take(rf"(\d{{1,2}})(?:st|nd|rd|th)?(?: of)?[ -]({_MONTH})\.?(?:[ -](\d{{4}}))?"):
        found.update(day=int(m[1]), month=_month(m[2]), **({"year": int(m[3])} if m[3] else {}))
    elif m := take(rf"({_MONTH})\.? (\d{{1,2}})(?:st|nd|rd|th)?(?: (\d{{4}}))?") :
        found.update(day=int(m[2]), month=_month(m[1]), **({"year": int(m[3])} if m[3] else {}))
    elif m := take(rf"({_MONTH})\.? (\d{{4}})"):
        found.update(month=_month(m[1]), year=int(m[2]))
    elif "day" in kinds and (m := take(r"\d{8}")):
        figures, at, read = m[0], 0, {}
        for kind in [k for k in kinds if k in ("year", "month", "day")]:
            read[kind], at = int(figures[at:at + (4 if kind == "year" else 2)]), at + (4 if kind == "year" else 2)
        if not _a_day(read):
            read = {"year": int(figures[:4]), "month": int(figures[4:6]), "day": int(figures[6:])}
        found.update(read)
    if not found or re.sub(r"\b(?:at|on|the|of|o'clock|mon|tues?|wed(?:nes)?|thu(?:rs)?|fri|satur|sat|sun)(?:day)?\b", " ", said).strip(" .") \
            or not _a_day(found) or found.get("hour", 0) > 23 or found.get("minute", 0) > 59 or found.get("second", 0) > 59:
        return None
    return found


def _month(word: str) -> int:
    return next(n for name, n in _MONTHS.items() if name[:3] == word[:3])


def _a_day(read: dict[str, int]) -> bool:
    try:
        return bool(datetime.date(read.get("year", 2000), read.get("month", 1), read.get("day", 1)))
    except ValueError:
        return False


def date_at_keyboard():
    """The date field the keyboard is in, or None."""
    try:
        e = get(app_element(S["focused_pid"]()), "AXFocusedUIElement")
        for _ in range(7 if get(e, "AXRole") in DATE_FIELDS | {"AXIncrementor"} else 0):
            if e is None or get(e, "AXRole") in DATE_FIELDS:
                return e
            e = get(e, "AXParent")
    except Exception:
        pass
    return None


def date_field(name: str, box: tuple | None = None):
    """The date field of this name (or "#12", or at this place) in the window in front, or None."""
    if m := re.fullmatch(r"#(\d+)", name.strip()):
        if (key := S["known_keys"]().get(int(m[1]))) is not None:  # (wherever the page has moved to since)
            if key[0] not in DATE_FIELDS:
                return None
            if (field := S["PAGE"].again(key)) is not None:
                return field.node
        name, box = S["known_look"]().get(int(m[1]), ("", "", None))[1:]
        if box is None:
            return None
    if box is None:
        S["D"].snapshot()
    there, want = list(getattr(S["D"].seen, "dates", ())), set(plain(name).split())
    if box is not None:
        return next((e for _, at, e in there if _same(at, box)), None)
    found = [(plain(called) != plain(name), len(called), n) for n, (called, _, _) in enumerate(there) if want and want <= set(plain(called).split())]
    return there[min(found)[2]][2] if found else None


def fill_date(field, text: str, name: str = "") -> None:
    """Put this date, this time, or both into a date field, part by part. An error says what it holds when something is missing."""
    keys_arrived()
    parts, called = date_parts(field), name or _called(field) or "this field"
    kinds = [kind for kind, *_ in parts]
    if not kinds or (want := date_meant(text, kinds)) is None:
        raise LookupError(f"{called!r} takes a {' and a '.join(w for w, k in (('date (2027-05-14)', 'day'), ('month (2027-05)', 'month'), ('time (17:30)', 'hour')) if k in kinds and not (k == 'month' and 'day' in kinds)) or 'date'}, "
                          f"and {text!r} is none: nothing was typed")
    if "half" in kinds and "hour" in want:
        want["half"], want["hour"] = "p" if want["hour"] > 11 else "a", want["hour"] % 12 or 12
    actuator = S["D"].actuator
    for kind, e, holds, _ in parts:
        if kind not in want or holds == want[kind] and holds:
            continue
        keys = want[kind] if kind == "half" else f"{want[kind]:0{4 if kind == 'year' else 2}d}"
        for attempt in range(3):
            AXUIElementSetAttributeValue(e, "AXFocused", True)
            if soon(lambda: get(e, "AXFocused"), 0.25) is None and (box := frame(e)) is not None:
                actuator.click(round(box[0] + box[2] / 2), round(box[1] + box[3] / 2))
                soon(lambda: get(e, "AXFocused"), 0.25)
            for key in ("up",) if kind == "half" and attempt else keys:
                actuator.press_keys([key])
            if soon(lambda: (next((h for _, p, h, _ in date_parts(field) if p == e), None) or 0) == want[kind], 0.3):
                break
            time.sleep(0.05)
    now = date_parts(field)
    if wrong := [kind for kind, _, holds, _ in now if kind in want and (holds or 0) != want[kind]]:
        raise LookupError(f"{called!r} did not take {text!r}: it shows “{date_shown(field, now) or 'nothing'}” now")
    if missing := [kind for kind, _, holds, _ in now if holds is None and kind not in want]:
        raise LookupError(f"{called!r} is {date_shown(field, now)}. Give all of it at once: " + " ".join(w for w, k in (("2027-05-14", "day"), ("17:30", "hour")) if k in kinds))


def set_field(name: str, value: str) -> None:
    """ 'set "Start date" to 2027-05-14', 'set "Scale" to 120': a date, a time or a number."""
    if (field := date_field(name)) is None and not name.startswith("#") and number_field(name, True) is None and S["further_on"](name) is not None:
        field = date_field(name)  # (it was further down the page)
    if field is not None:
        return fill_date(field, value, name if not name.startswith("#") else "")
    if m := re.fullmatch(r"#(\d+)", name.strip()):
        if len(S["known_keys"]().get(int(m[1]), ())) > 4:
            S["find_spot"](name)  # (into view)
        name = S["known_look"]().get(int(m[1]), ("", ""))[1]
    if not re.fullmatch(_NUMBER_SET, value, re.I):
        raise LookupError(f"{name!r} is no field for a date or a time here: click it, then type")
    set_number(name, value.rstrip(" %"), told=True)


_NUMBER_SET = r"[-+]?\d+(?:\.\d+)?(?: ?%)?|\d{1,3}(?:,\d{3})+|\d{1,3}(?::\d\d){1,3}(?:\.\d+)?"


def _page(e) -> tuple[Any, str, str]:
    """Where you are, e being what has the keyboard: the window in front and, in a browser, its title and the address of the page."""
    window, address = S["D"].target(), ""
    if window is None or window.app.lower() not in S["BROWSER_APPS"]:
        return getattr(window, "id", None), "", ""
    for _ in range(80):
        if e is None:
            break
        if get(e, "AXRole") == "AXWebArea":
            address = re.sub(r"#.*", "", str(get(e, "AXURL") or ""))  # (the outermost: a form may lie in a frame of its own)
        e = get(e, "AXParent")
    return window.id, window.title or "", address


def _same_page(a: tuple[Any, str, str], b: tuple[Any, str, str]) -> bool:
    if a[0] != b[0]:
        return False
    if a[2] and b[2] and (a[2] == b[2] or a[2].split("?")[0] != b[2].split("?")[0]):
        return a[2] == b[2]
    return re.sub(r"\d+", "", a[1]) == re.sub(r"\d+", "", b[1])  # ("Cart (3)")


def _drawn_anew() -> bool:
    """Has the page drawn the field set last anew (a cart does, when a number changes)? One of the same name, at the same place, with the number it was put
    at. (Not the next row, which moved up when the first was put at 0.)"""
    _FIELD_AT.clear()
    if not SET["name"] or SET["box"] is None or (new := number_field(SET["name"])) is None:
        return False
    (x, y), (left, top, wide, high) = new.center, SET["box"]
    return left <= x <= left + wide and top <= y <= top + high and _amount(new.value) == _amount(SET["now"])


def put_back(low: str) -> list | None:
    """ "No, go back", just after a number was set at once: what it was before. (On a page "go back" would leave it.)"""
    if not SET or time.monotonic() - SET["at"] > 60 or SET["pid"] != S["focused_pid"]() or not re.fullmatch(
            r"(?:no|nope|hmm|ah|oh|well|actually|please|and|now|i (?:don['’]?t|do not) (?:like|want) (?:that|it|this)|that(?: is|['’]s) (?:not (?:good|right|it)|worse|bad)|[ ,.!])*"
            r"(?:go back|undo|undo (?:that|it|this)|(?:put|set|change|turn|take) (?:it|that) back|back to (?:what|how) it was|as it was(?: before)?)(?: please)?[ .!]*", low, re.I):
        return None
    name, was, field, earlier = SET["name"], SET["was"], SET["field"], SET["earlier"]
    focus = get(app_element(SET["pid"]), "AXFocusedUIElement")
    if focus != SET["focus"] and ("undo" in low or not _same_page(_page(focus), SET["page"])):  # you have gone on by hand since: it is about that, or this is another page
        return None
    if (anew := focus != field and frame(field) is None) and not _drawn_anew():
        return None
    if was is None:  # put back already, and nothing was set before it. (cmd+z would bring back the number that was not liked)
        def nothing() -> None:
            raise Told(f"{name or 'It'} is as it was before.")
        return [S["Step"]("nothing more to put back", nothing, kind="mac")]

    def back() -> None:  # (the field itself, not one of the same name: every row of a cart has its "Quantity")
        if anew:
            if not _drawn_anew():
                raise LookupError(f"the page has changed since, and it is not certain which {name!r} it was")
            set_number(name, was)
            return stepped()
        has_it = lambda: get(app_element(S["focused_pid"]()), "AXFocusedUIElement") == field
        if moved := not has_it():
            AXUIElementSetAttributeValue(field, "AXFocused", True)
            if soon(has_it, 0.5) is None:
                raise LookupError(f"the field {name!r} is not in front any more" if name else "that field is not in front any more")
        set_number("", was, clicked=moved)
        stepped()

    def stepped() -> None:  # one step back in the chain
        SET.update(earlier if earlier.get("was") is not None and SET["at"] - earlier["at"] < 60 else {"was": None, "earlier": {}}, at=SET["at"], focus=SET["focus"], page=SET["page"])
    return [S["Step"](f"put {name or 'it'} back at {was}", back, kind="mac")]


def _called(e) -> str:
    """The name of a field: its own, or that of the words beside it which belong to it."""
    label = get(e, "AXTitleUIElement")
    return next((str(v).strip() for of, a in ((e, "AXDescription"), (e, "AXTitle"), (label, "AXValue"), (label, "AXTitle")) if of is not None and (v := get(of, a)) and str(v).strip()), "")


def _figures(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) or bool(re.fullmatch(r"\s*[-+]?\d[\d.,:]*\s*(?:%|px|pt|s|db)?\s*", str(value or ""), re.I))


def _exactly(value) -> float | str:
    """The number a field shows: "1,200" and "1,20,000" are thousands, "0,5" is a half. A time ("10:30") is none to count with."""
    bare = re.sub(r"[^\d.,:+-]", "", str(value))
    if re.fullmatch(r"[-+]?[1-9]\d{0,2}(?:,\d{2,3})*,\d{3}(?:\.\d+)?", bare):
        bare = bare.replace(",", "")
    try:
        return float(bare.replace(",", "."))
    except ValueError:
        return str(value)


def _clock(value) -> list[int]:
    """A time, however it is written: "15:50", "00:15:50:00" and "15:50.00" are the same place in a film."""
    parts = [int(n) for n in re.findall(r"\d+", str(value))]
    while parts and not parts[0]:
        parts.pop(0)
    while parts and not parts[-1]:
        parts.pop()
    return parts


def _amount(value) -> float | str:
    return round(exact, 3) if isinstance(exact := _exactly(value), float) else exact


def _written(number: float) -> str:
    return f"{number:.6f}".rstrip("0").rstrip(".")


def _in_percent(name: str = "") -> bool:
    """Does the field (the one the keyboard is in, without a name) show per cent? "By 50 percent" is half of it everywhere else."""
    try:
        if name:
            told = f"{getattr(field, 'name', '')} {field.value}" if (field := number_field(name)) is not None else ""
        else:
            e = get(app_element(S["focused_pid"]()), "AXFocusedUIElement")
            told = f"{_called(e)} {get(e, 'AXValue')}"
        return re.search(r"%|\bper ?cent", told, re.I) is not None  # ("Opacity (%)": a page's field holds the bare number)
    except Exception:
        return False


def in_text_field() -> bool | None:
    """Does the keyboard go into a text now? None when the app does not tell."""
    try:
        app = app_element(S["focused_pid"]())
        focus = get(app, "AXFocusedUIElement")
        if focus is None:
            return None
        role = get(focus, "AXRole")
        if role in _FIELDS or get(focus, "AXEditableAncestor"):  # (a paragraph inside an editor on a page)
            return True
        return False if role in {"AXWebArea", "AXButton", "AXLink", "AXCheckBox", "AXRadioButton", "AXPopUpButton", "AXMenuButton", "AXSlider",
                                 "AXImage", "AXList", "AXOutline", "AXTable", "AXTabGroup", "AXHeading", "AXStaticText"} else None
    except Exception:
        return None


def cover(pid: int, x: float, y: float, box, name: str) -> tuple[str, list[str]] | None:
    """What lies over a control: (its words, its buttons), or None when a click would arrive, and when it cannot tell.

    Only a dialog, or something with buttons of its own, counts: a label drawn over its field, or a link stretched over a
    card, takes the click on purpose."""
    def look():
        node, top, end = at_point(pid, x, y), None, time.monotonic() + 0.25
        for _ in range(30):
            if node is None or time.monotonic() > end or get(node, "AXRole") in ("AXWindow", "AXApplication"):
                return None  # the control is not where it was: nothing to say about it here
            if _same(frame(node), box):
                return None  # the control itself, or something in it
            if _holds(node, box, x, y, end):
                break
            top, node = node, get(node, "AXParent")
        else:
            return None
        if top is None:
            return None
        words, buttons = _contents(top)
        wanted = " ".join((name or "").lower().split())
        if not (buttons or _is_dialog(top)) or (wanted and wanted == words.lower()):
            return None
        return words or "something without words", buttons
    if S["is_chromium"](pid):  # it answers the first question about a spot from what it knows, and looks properly only then
        at_point(pid, x, y)  # (2026-12-22: a banner that had just come was missed)
        time.sleep(0.025)
    return look() and (time.sleep(0.05) or look())


def dialog(window=None):
    """The dialog or sheet in the middle of the window: (the element, to know it again; its words; its buttons)."""
    window = window or S["D"].target()
    if window is None:
        return None
    x, y, w, h = window.box
    for share in (0.5, 0.3):
        node = at_point(window.pid, x + w / 2, y + h * share)
        for _ in range(30):
            if node is None or get(node, "AXRole") in ("AXWindow", "AXApplication"):
                break
            if _is_dialog(node):
                words, buttons = _contents(node)
                words = words or " ".join(str(get(node, "AXTitle") or get(node, "AXDescription") or "").split())
                return node, words, buttons
            node = get(node, "AXParent")
    return None


def menu_open(pid: int) -> bool:
    """Is a menu of this app on screen, or still fading out?"""
    listed = Quartz.CGWindowListCopyWindowInfo(Quartz.kCGWindowListOptionOnScreenOnly, Quartz.kCGNullWindowID) or []
    return any(int(w["kCGWindowLayer"]) == 101 and int(w["kCGWindowOwnerPID"]) == pid for w in listed)


def tooltip(x: float, y: float) -> str:
    """The help text of what is at this point: what its tooltip says."""
    window = S["D"].target()
    node = at_point(window.pid, x, y) if window is not None else None
    for _ in range(3):
        if node is None:
            break
        if told := get(node, "AXHelp"):
            return " ".join(str(told).split())[:300]
        node = get(node, "AXParent")
    return ""


def keyboard_at(x: float, y: float, name: str = "") -> bool | None:
    """Has what was clicked here got the keyboard by now? A click takes the long way, through the window server; keys sent right after it can be there
    first ("Blackbird" became "lackbird", 2026-12-24). With a name also when that field has moved meanwhile: the one above it can grow smaller as it loses the
    keyboard. None when the app does not tell."""
    try:
        focus = get(app_element(S["focused_pid"]()), "AXFocusedUIElement")
        box = frame(focus) if focus is not None else None
        if box is None:
            return None
        called = [n for a in ("AXTitle", "AXDescription", "AXPlaceholderValue") if (n := str(get(focus, a) or "").strip().lower())] if name else []
        if any(n.startswith(name) for n in called):
            return True
        if called and get(focus, "AXRole") == "AXTextArea":  # (the mail itself, which begins where the subject was: never write over it)
            return False
        return box[0] <= x <= box[0] + box[2] and box[1] <= y <= box[1] + box[3]
    except Exception:
        return None


def in_a_field(pid: int) -> bool:
    """Would typing land in a text field? True also when it cannot tell."""
    focus = get(app_element(pid), "AXFocusedUIElement")
    return focus is None or get(focus, "AXRole") in _FIELDS


def target() -> Any:
    window = S["D"].target()
    if window is None:
        raise LookupError("no window is in front")
    return window


def ax_window(window=None):
    """The accessibility element of the window in front."""
    window = window or target()
    app = app_element(window.pid)
    windows = [w for w in get(app, "AXWindows") or []]
    for w in windows:
        box = frame(w)
        if box and all(abs(a - b) <= 3 for a, b in zip(box, window.box)):
            return w
    found = get(app, "AXFocusedWindow") or get(app, "AXMainWindow") or (windows[0] if windows else None)
    if found is None:
        raise LookupError(f"{window.app} shows no window blackbird can move")
    return found


# ---------------------------------------------------------------- windows


def screen_area(box) -> tuple[float, float, float, float]:
    """The usable part (no menu bar, no Dock) of the screen a window is on, from the top left."""
    screens = list(NSScreen.screens())
    top = screens[0].frame().size.height
    middle = (box[0] + box[2] / 2, box[1] + box[3] / 2)
    chosen = screens[0]
    for s in screens:
        f = s.frame()
        if f.origin.x <= middle[0] < f.origin.x + f.size.width and top - f.origin.y - f.size.height <= middle[1] < top - f.origin.y:
            chosen = s
    v = chosen.visibleFrame()
    return v.origin.x, top - v.origin.y - v.size.height, v.size.width, v.size.height


PLACES = {  # x, y, width, height as parts of the screen
    "left": (0, 0, .5, 1), "right": (.5, 0, .5, 1), "top": (0, 0, 1, .5), "bottom": (0, .5, 1, .5), "full": (0, 0, 1, 1),
    "top left": (0, 0, .5, .5), "top right": (.5, 0, .5, .5), "bottom left": (0, .5, .5, .5), "bottom right": (.5, .5, .5, .5),
    "left third": (0, 0, 1 / 3, 1), "middle third": (1 / 3, 0, 1 / 3, 1), "right third": (2 / 3, 0, 1 / 3, 1),
    "left two thirds": (0, 0, 2 / 3, 1), "right two thirds": (1 / 3, 0, 2 / 3, 1)}


def set_frame(window, box) -> None:
    x, y, w, h = box
    where = AXValueCreate(kAXValueCGPointType, Quartz.CGPointMake(x, y))
    size = AXValueCreate(kAXValueCGSizeType, Quartz.CGSizeMake(w, h))
    for name, value in (("AXSize", size), ("AXPosition", where), ("AXSize", size)):  # (a window too wide for its new place is pushed back)
        AXUIElementSetAttributeValue(window, name, value)


def leave_full_screen(window) -> None:
    if get(window, "AXFullScreen"):
        AXUIElementSetAttributeValue(window, "AXFullScreen", False)
        S["_until"](lambda: not get(window, "AXFullScreen"), 2.0)
        time.sleep(0.4)


def place(where: str, window=None) -> None:
    front = window or target()
    w = ax_window(front)
    leave_full_screen(w)
    box = frame(w) or front.box
    ax, ay, aw, ah = screen_area(box)
    if where in PLACES:
        x, y, pw, ph = PLACES[where]
        new = (ax + x * aw, ay + y * ah, pw * aw, ph * ah)
    elif where == "center":
        new = (ax + (aw - box[2]) / 2, ay + (ah - box[3]) / 2, box[2], box[3])
    else:
        by = 1.25 if where == "bigger" else 0.8
        width, height = min(aw, box[2] * by), min(ah, box[3] * by)
        x = min(max(ax, box[0] - (width - box[2]) / 2), ax + aw - width)
        y = min(max(ay, box[1] - (height - box[3]) / 2), ay + ah - height)
        new = (x, y, width, height)
    set_frame(w, new)


def full_screen(on: bool) -> None:
    w = ax_window()
    if bool(get(w, "AXFullScreen")) == on:
        return
    if AXUIElementSetAttributeValue(w, "AXFullScreen", on) != 0:
        S["D"].actuator.press_keys(["cmd", "ctrl", "f"])


_PUT_AWAY: list[Any] = []  # the windows minimized here, newest last


def minimize() -> None:
    w = ax_window()
    if AXUIElementSetAttributeValue(w, "AXMinimized", True) != 0:
        S["D"].actuator.press_keys(["cmd", "m"])
    _PUT_AWAY[:] = _PUT_AWAY[-9:] + [w]


def unminimize() -> None:
    """The window put away last, else one of the app in front."""
    while _PUT_AWAY:
        w = _PUT_AWAY.pop()
        if get(w, "AXMinimized"):
            break
    else:
        front = S["_front_running_app"]()  # (NSWorkspace's own answer goes stale here)
        windows = get(app_element(front.processIdentifier()), "AXWindows") if front is not None else None
        w = next((w for w in windows or [] if get(w, "AXMinimized")), None)
        if w is None:
            raise Told("No window of this app is minimized.")
    AXUIElementSetAttributeValue(w, "AXMinimized", False)
    AXUIElementPerformAction(w, "AXRaise")


def running(name: str):
    """A running app by the name you say. Not from NSWorkspace's list: without an event loop that stays
    as it was when blackbird started ("close blender": "Blender is not running", 2026-12-22)."""
    path = S["find_app"](name)
    stem = (Path(path).stem if path else name).lower()
    bundle = NSBundle.bundleWithPath_(path) if path else None
    if bundle is not None and bundle.bundleIdentifier():
        found = NSRunningApplication.runningApplicationsWithBundleIdentifier_(bundle.bundleIdentifier())
        live = [app for app in found if not app.isTerminated() and app.activationPolicy() == 0]
        if live:
            return max(live, key=lambda app: app.isActive())
    pids = {w["kCGWindowOwnerPID"] for w in Quartz.CGWindowListCopyWindowInfo(Quartz.kCGWindowListOptionAll, 0) or []}
    for pid in pids:
        app = NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
        if app is not None and not app.isTerminated() and app.activationPolicy() == 0 \
                and (app.localizedName() or "").lower() in {stem, name.lower()}:
            return app
    return None


def side_by_side(left: str, right: str) -> None:
    for name, where in ((left, "left"), (right, "right")):
        path = S["find_app"](name)
        if path is None:
            raise LookupError(f"there is no app called {name!r}")
        S["_open_app"](path)
        if not S["wait_front"](Path(path).stem, 8.0):
            raise RuntimeError(f"{name} did not come to the front")
        S["_until"](lambda: (w := S["D"].target()) is not None and w.app.lower() == Path(path).stem.lower(), 2.0)
        place(where)


# ---------------------------------------------------------------- desktops


def desktops() -> tuple[list[int], int]:
    """(the ids of the desktops and full-screen apps, left to right; the position of the one showing)."""
    for display in P["CGSCopyManagedDisplaySpaces"](P["CGSMainConnectionID"]()):
        ids = [int(s["id64"]) for s in display["Spaces"]]
        now = int(display["Current Space"]["id64"])
        if now in ids:
            return ids, ids.index(now)
    raise RuntimeError("cannot tell which desktop this is")


def held_keys() -> int:
    """The modifier keys macOS believes are down, as event flags."""
    return Quartz.CGEventSourceFlagsState(Quartz.kCGEventSourceStateCombinedSessionState) & (
        Quartz.kCGEventFlagMaskControl | Quartz.kCGEventFlagMaskCommand | Quartz.kCGEventFlagMaskShift | Quartz.kCGEventFlagMaskAlternate)


def ctrl_arrow(right: bool) -> None:
    """As the real keyboard sends it. Without the fn and keypad flags macOS ignores ctrl+arrow; and without ctrl
    itself going down and up, macOS went on believing it was held: the next click was a right click and cmd+l did
    nothing (2026-12-22)."""
    S["D"].actuator  # refuses while the screen is locked
    ctrl = Quartz.kCGEventFlagMaskControl
    arrow, both = 124 if right else 123, ctrl | Quartz.kCGEventFlagMaskSecondaryFn | Quartz.kCGEventFlagMaskNumericPad
    for key, down, flags in ((59, True, ctrl), (arrow, True, both), (arrow, False, both), (59, False, 0)):
        event = Quartz.CGEventCreateKeyboardEvent(None, key, down)
        Quartz.CGEventSetFlags(event, flags)
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)
        time.sleep(0.01)


def to_desktop(n: int | None = None, by: int = 0) -> None:
    """Go to desktop n (from 1), or some desktops to the right (by > 0) or left."""
    ids, now = desktops()
    goal = now + by if n is None else n - 1
    if not 0 <= goal < len(ids):
        raise Told(f"There are only {len(ids)} desktops." if n else "This is the last desktop on that side.")
    for _ in range(abs(goal - now)):
        before = desktops()[1]
        for _ in range(2):  # (a press during the slide of the one before can be lost)
            ctrl_arrow(goal > now)
            if S["_until"](lambda: desktops()[1] != before, 0.9) is not None:
                break
    if desktops()[1] != goal:
        raise RuntimeError("the desktop did not change; are the ctrl+arrow shortcuts on in System Settings, Keyboard, Mission Control?")


def _dock(what: str) -> None:
    P["CoreDockSendNotification"](what, 0)


_VIEWS = {"mc": "com.apple.expose.awake", "appexpose": "com.apple.expose.front.awake", "desktop": "com.apple.showdesktop.awake"}


def view() -> str:
    """What covers the screen: "mc" (Mission Control), "appexpose" (one app's windows), "desktop" (the windows moved
    aside), or "". ~1 ms."""
    names = [get(c, "AXIdentifier") for c in children(_dock_app())]
    for name in ("mc", "appexpose"):
        if name in names:
            return name
    for w in Quartz.CGWindowListCopyWindowInfo(Quartz.kCGWindowListOptionOnScreenOnly, 0) or []:
        if w.get("kCGWindowName") == "ShowDesktopOverlay":
            return "desktop"
    return ""


def to_view(wanted: str) -> None:
    """Show one of those views, or "" for the windows as they were. The Dock's calls only switch a view on or off,
    so look first: a second "show the desktop" brought the windows back, and tests drew into Mission Control."""
    for _ in range(3):
        now = view()
        if now == wanted:
            return
        _dock(_VIEWS[now or wanted])
        S["_until"](lambda: view() != now, 1.0)
        if not wanted:
            time.sleep(0.35)  # the windows glide back; a click meant for them would miss


def mission_control() -> None:
    to_view("mc")


def app_windows() -> None:
    to_view("appexpose")


def show_desktop() -> None:
    to_view("desktop")


_DOCK: list[Any] = []


def _dock_app():
    if not _DOCK or get(_DOCK[0], "AXRole") is None:  # (the Dock was restarted)
        dock = NSRunningApplication.runningApplicationsWithBundleIdentifier_("com.apple.dock")[0]
        _DOCK[:] = [app_element(dock.processIdentifier())]
    return _DOCK[0]


def _find(element, test, depth: int):
    for child in children(element):
        if test(child):
            return child
        if depth and (found := _find(child, test, depth - 1)) is not None:
            return found
    return None


def new_desktop() -> None:
    before = len(desktops()[0])
    dock = _dock_app()
    mission_control()
    button = None
    try:
        def seen():
            nonlocal button
            button = _find(dock, lambda e: get(e, "AXIdentifier") == "mc.spaces.add", 5)
            return button is not None
        S["_until"](seen, 2.0)
        if button is None or not press(button):
            raise RuntimeError("Mission Control shows no button for a new desktop")
        S["_until"](lambda: len(desktops()[0]) > before, 2.0)
    finally:
        to_view("")
    to_desktop(n=len(desktops()[0]))


def move_to_desktop(by: int) -> None:
    """Take the window in front along to the next desktop: hold it by its title bar while the desktop changes."""
    ids, now = desktops()
    if not 0 <= now + by < len(ids):
        raise Told("There is no desktop on that side.")
    w = ax_window()
    button = next((b for name in ("AXZoomButton", "AXMinimizeButton", "AXCloseButton") if (b := get(w, name)) is not None), None)
    at, size = (_pair(get(button, "AXPosition"), kAXValueCGPointType), _pair(get(button, "AXSize"), kAXValueCGSizeType)) if button else (None, None)
    box = frame(w)
    x, y = (at[0] + size[0] + 5, at[1] + size[1] / 2) if at and size else (box[0] + box[2] / 2, box[1] + 5)
    was = Quartz.CGEventGetLocation(Quartz.CGEventCreate(None))
    mouse("move", x, y)
    mouse("down", x, y)
    try:
        time.sleep(0.05)
        mouse("drag", x + 4, y)
        time.sleep(0.05)
        ctrl_arrow(by > 0)
        S["_until"](lambda: desktops()[1] != now, 1.5)
        time.sleep(0.15)
    finally:
        mouse("up", x + 4, y)
        mouse("move", was.x, was.y)
    if desktops()[1] == now:
        raise RuntimeError("the desktop did not change")


# ---------------------------------------------------------------- the mouse: dragging and drawing

_MOUSE = {("move", 0): Quartz.kCGEventMouseMoved, ("down", 0): Quartz.kCGEventLeftMouseDown, ("up", 0): Quartz.kCGEventLeftMouseUp,
          ("drag", 0): Quartz.kCGEventLeftMouseDragged, ("down", 1): Quartz.kCGEventRightMouseDown, ("up", 1): Quartz.kCGEventRightMouseUp}


def mouse(what: str, x: float, y: float, clicks: int = 1, right: bool = False, flags: int = 0) -> None:
    if what != "up":
        S["D"].actuator  # refuses while the screen is locked
    S["PANEL"].let_through(x, y)
    event = Quartz.CGEventCreateMouseEvent(None, _MOUSE[(what, int(right))], (x, y),
                                           Quartz.kCGMouseButtonRight if right else Quartz.kCGMouseButtonLeft)
    if what in ("down", "up"):
        Quartz.CGEventSetIntegerValueField(event, Quartz.kCGMouseEventClickState, clicks)
    Quartz.CGEventSetFlags(event, flags)  # always: else a ctrl from the shortcut before makes this a right click
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)


FLAGS = {"cmd": Quartz.kCGEventFlagMaskCommand, "command": Quartz.kCGEventFlagMaskCommand, "shift": Quartz.kCGEventFlagMaskShift,
         "alt": Quartz.kCGEventFlagMaskAlternate, "option": Quartz.kCGEventFlagMaskAlternate, "ctrl": Quartz.kCGEventFlagMaskControl,
         "control": Quartz.kCGEventFlagMaskControl}


def click_with(spot, keys: list[str]) -> None:
    flags = 0
    for key in keys:
        flags |= FLAGS[key]
    mouse("move", spot.x, spot.y)
    time.sleep(0.03)
    mouse("down", spot.x, spot.y, flags=flags)
    time.sleep(0.03)
    mouse("up", spot.x, spot.y, flags=flags)


def click_here(right: bool = False, double: bool = False) -> None:
    at = Quartz.CGEventGetLocation(Quartz.CGEventCreate(None))
    for n in (1, 2) if double else (1,):
        mouse("down", at.x, at.y, n, right)
        time.sleep(0.02)
        mouse("up", at.x, at.y, n, right)
        time.sleep(0.02)


def stroke(points: list[tuple[float, float]], speed: float = 2400.0) -> None:
    """Draw with the mouse held down through these points (screen units), as a hand would, fast."""
    if len(points) < 2 or sum(math.dist(a, b) for a, b in zip(points, points[1:])) < 4:
        raise ValueError("a stroke needs at least two different points")
    mouse("move", *points[0])
    time.sleep(0.02)
    mouse("down", *points[0])
    try:
        time.sleep(0.02)
        for a, b in zip(points, points[1:]):
            pieces = max(1, round(math.dist(a, b) / 9))
            for i in range(1, pieces + 1):
                if S["D"].actuator.stop.stopped or S["stopped_since"](STROKE_BEGAN[0]):
                    raise S["Stopped"]
                mouse("drag", a[0] + (b[0] - a[0]) * i / pieces, a[1] + (b[1] - a[1]) * i / pieces)
                time.sleep(9 / speed)
        time.sleep(0.02)
    finally:
        mouse("up", *points[-1])


STROKE_BEGAN = [0.0]
_NO_ROW = re.compile(r"(?:it|this|that|them|these|those|me|us|everything|up|down|back|right|left|on|forward|straight|all the way|(?:text )?cursor|(?:the )?(?:first|last|next|second|third) (?:one|item|row|entry))\b", re.I)  # no name of a row


def _beside_it(b, above: bool, by: float = 0.45):
    """The place near the upper or the lower edge of this row: a list puts what is dropped there before it, or after it."""
    if not b.box:
        raise LookupError(f"where {b.name or 'that'} begins and ends cannot be seen")
    return S["Spot"](b.x, round(b.box[1] + b.box[3] / 2 + (-by if above else by) * b.box[3]), b.name, b.role, b.box)


def drop_place(a, b, side: str = ""):
    """Where to let go. On the very middle of the first row of a list, what was to be the first became the second (2026-12-24)."""
    if side == "on":
        return b
    if side:
        if side in ("before", "after") and a.box and b.box and min(a.box[1] + a.box[3], b.box[1] + b.box[3]) - max(a.box[1], b.box[1]) > .5 * min(a.box[3], b.box[3]) and (a.box[0] + a.box[2] <= b.box[0] + 3 or b.box[0] + b.box[2] <= a.box[0] + 3):
            return S["Spot"](round(b.box[0] + b.box[2] * (.05 if side == "before" else .95)), b.y, b.name, b.role, b.box)  # tabs, columns: side by side
        return _beside_it(b, side in ("above", "before"))
    if a.box and b.box and S["front_browser"]():  # (in the Finder a folder is to take it in)
        (ax, ay, aw, ah), (bx, by, bw, bh) = a.box, b.box
        if min(ax + aw, bx + bw) > max(ax, bx) and max(ah, bh) <= 1.6 * min(ah, bh) and abs(ay - by) >= .8 * min(ah, bh):  # both are rows of one list
            return _beside_it(b, by < ay, 0.3)
    return b


_HEADERS = {"name", "title", "date", "owner", "size", "status", "type", "kind", "price", "time", "id", "no.", "#", "artist", "album", "modified", "last modified", "date modified", "date added", "location", "from", "subject"}


def end_of_list(a, top: bool):
    """The first or the last row of the list this one is in: rows of the same height, one below the other at the same distance."""
    if not a.box:
        raise LookupError("which list that is in cannot be seen")
    x, y, w, h = a.box
    rows = sorted({(e.box[1], e.box[3]): e for e in S["D"].snapshot().elements if e.name and abs(e.box[0] - x) <= 6 and abs(e.box[3] - h) <= 3 and e.role == a.role}.values(), key=lambda e: e.box[1])
    at = next((n for n, e in enumerate(rows) if abs(e.box[1] - y) <= 3), None)
    gaps = [q.box[1] - p.box[1] for p, q in zip(rows, rows[1:])]
    if at is None or not gaps:
        raise LookupError("which list that is in cannot be seen")
    step, way = min(gaps[max(0, at - 1):at + 1]), -1 if top else 1
    end = at
    while 0 <= end + way < len(rows) and abs(abs(rows[end + way].box[1] - rows[end].box[1]) - step) <= max(3, .2 * step):
        end += way
    if 0 <= end + way < len(rows) and abs(rows[end + way].box[1] - rows[end].box[1]) < 3 * step:
        raise LookupError("the rows are not all alike")  # (a chat has a name and a line below it; a long entry takes two lines)
    if not rows[end].visible:
        raise LookupError("the list goes on out of sight")
    if rows[end].name.strip().lower() in _HEADERS:
        raise LookupError("the first row is the head of a table")
    if end == at:
        raise Told(f"{a.name} is {'at the top' if top else 'at the bottom'} already.") if len(rows) > 1 else LookupError("which list that is in cannot be seen")
    e = rows[end]
    return S["Spot"](*e.center, e.name, e.role, e.box)


def drag(a, b) -> None:
    """Press on one thing, take it to another, let go. Slower than a stroke: apps must notice the hover."""
    mouse("move", a.x, a.y)
    time.sleep(0.05)
    mouse("down", a.x, a.y)
    try:
        time.sleep(0.15)
        far = math.dist((a.x, a.y), (b.x, b.y))
        steps = max(8, min(40, round(far / 20)))
        for i in range(1, steps + 1):
            t = i / steps
            t = t * t * (3 - 2 * t)
            mouse("drag", a.x + (b.x - a.x) * t, a.y + (b.y - a.y) * t)
            time.sleep(0.010)
        time.sleep(0.25)  # (the place to drop on lights up only when the pointer rests)
        mouse("drag", b.x, b.y)
    finally:
        mouse("up", b.x, b.y)


def outline(kind: str, numbers: list[float]) -> list[tuple[float, float]]:
    """The points of a circle (x y r), ellipse (x y rx ry), rectangle, line, triangle or star, in picture pixels."""
    n = numbers
    if kind == "circle":
        n = [n[0], n[1], n[2], n[2]]
    if kind in ("circle", "ellipse", "oval"):
        return [(n[0] + n[2] * math.cos(a), n[1] + n[3] * math.sin(a)) for a in (2 * math.pi * i / 48 for i in range(50))]
    if kind in ("rectangle", "square", "box"):
        return [(n[0], n[1]), (n[2], n[1]), (n[2], n[3]), (n[0], n[3]), (n[0], n[1])]
    if kind == "line":
        return [(n[0], n[1]), (n[2], n[3])]
    if kind == "triangle":
        return [(n[0], n[1] - n[2]), (n[0] + n[2] * .87, n[1] + n[2] / 2), (n[0] - n[2] * .87, n[1] + n[2] / 2), (n[0], n[1] - n[2])]
    if kind == "star":
        points = [(n[0] + n[2] * math.sin(4 * math.pi * i / 5), n[1] - n[2] * math.cos(4 * math.pi * i / 5)) for i in range(6)]
        return points
    raise ValueError(kind)


# ---------------------------------------------------------------- menus: every command of every app

_MENUS: dict[int, tuple[float, list[tuple[tuple[str, ...], Any]]]] = {}  # pid -> (when, [(path, element)])
_MENU_LOCK = threading.Lock()
_SKIP_MENUS = {"Apple", "Services", "Open Recent", "History", "Bookmarks", "Recent Items"}
_SMALL = {"the", "a", "an", "this", "that", "my", "current", "please", "it", "on", "to", "menu", "option", "command", "item", "of", "for", "me"}


def plain(text: str) -> str:
    text = re.sub(r"[…:]|\.\.\.", " ", text.lower().replace("’", "'"))
    return " ".join(w for w in re.findall(r"[\w'&+/-]+", text) if w not in _SMALL)


def menus(pid: int, limit: float = 1.5, fresh: float = 120.0) -> list[tuple[tuple[str, ...], Any]]:
    """Every menu command of an app: [(("File", "Export", "PDF…"), element), ...], remembered for a while."""
    with _MENU_LOCK:
        at, known = _MENUS.get(pid, (0.0, []))
        if known and time.monotonic() - at < fresh:
            return known
        bar = get(app_element(pid), "AXMenuBar")
        found: list[tuple[tuple[str, ...], Any]] = []
        end = time.monotonic() + limit

        def walk(menu, path: tuple[str, ...]) -> None:
            for item in children(menu):
                if time.monotonic() > end or len(found) > 1500:
                    return
                title, inside = many(item, ["AXTitle", "AXChildren"])
                if not title or title in _SKIP_MENUS:
                    continue
                here = (*path, str(title))
                if inside and len(here) < 4:
                    walk(inside[0], here)
                else:
                    found.append((here, item))
        for top in children(bar)[1:] if bar is not None else []:
            title = get(top, "AXTitle")
            inner = get(top, "AXChildren")
            if title and title not in _SKIP_MENUS and inner:
                walk(inner[0], (str(title),))
        _MENUS[pid] = (time.monotonic(), found)
        for old in [p for p, (t, _) in _MENUS.items() if time.monotonic() - t > 900]:
            _MENUS.pop(old, None)
        return found


def known_menus(pid: int):
    return _MENUS.get(pid, (0.0, []))[1]


_MENU_WORDS = {"mute tab": "mute site", "unmute tab": "unmute site", "make new folder": "new folder", "create new folder": "new folder",
               "create folder": "new folder", "make folder": "new folder", "group tabs": "add tab new group", "clear formatting": "clear formatting"}


def menu_match(words: str, items) -> tuple[tuple[str, ...], Any] | None:
    """The one menu command that says exactly this ("duplicate this tab" → Duplicate Tab), or a path "File > Print"."""
    if ">" in words:
        want = [plain(p) for p in words.split(">")]
        for path, item in items:
            have = [plain(p) for p in path]
            if have[-1] == want[-1] and all(any(w == h for h in have) for w in want[:-1]):
                return path, item
        for path, item in items:
            have = [plain(p) for p in path]
            if have[-1].startswith(want[-1]) and have[0] == want[0]:
                return path, item
        return None
    want = plain(words)
    want = _MENU_WORDS.get(want, want)
    if not want:
        return None
    exact = [(p, i) for p, i in items if plain(p[-1]) == want]
    return exact[0] if exact else None


def press_menu(words: str) -> None:
    window = target()
    found = menu_match(words, menus(window.pid)) or menu_match(words, menus(window.pid, fresh=0.0))
    if found is None:
        raise LookupError(f"{window.app} has no menu command {words!r}")
    path, item = found
    if get(item, "AXEnabled") is False:
        raise LookupError(f"{' > '.join(path)} is greyed out right now")
    if AXUIElementPerformAction(item, "AXPress") not in (0, -25204):  # (a menu that opens a dialog answers late)
        _MENUS.pop(window.pid, None)
        raise RuntimeError(f"{' > '.join(path)} did not react")


def menu_risk(words: str) -> str:
    from localdive.safety.policy import press_risk
    last = words.split(">")[-1].strip()
    return press_risk(last) or ("This can lose work." if re.search(r"\b(?:quit|revert|log ?out|erase|reset|sign out|force)\b", last, re.I) else "")


# ---------------------------------------------------------------- tabs, in browsers and other apps


def browser_panel():
    """Safari's window behind its address-bar panel, if that is open, else None. With the cursor in the address
    bar (after cmd+n, or on an empty tab) the favourites drop down as an untitled window of their own over the
    page. It can stay there when another tab is showing, and took cmd+w, clicks and drags meant for the page
    (live test, 2026-12-22)."""
    window = S["D"].target()
    if window is None or window.app != "Safari":
        return None
    for w, _ in S["D"].windows._marked():  # front to back
        if w.pid == window.pid and S["_sizable"](w.box) and not S["_hint"](w):
            return None if w.title else get(app_element(w.pid), "AXFocusedWindow")
    return None


def close_panel() -> bool:
    """Close that panel and put the cursor back in the page. True when one was open and has gone."""
    was_open = False
    for _ in range(3):
        behind = browser_panel()
        if behind is None:
            break
        was_open = True
        S["D"].actuator.press_keys(["esc"])  # closes it in ~25 ms, but leaves the cursor in the address bar
        S["_until"](lambda: browser_panel() is None, 0.3)
        page = _find(behind, lambda e: get(e, "AXRole") == "AXWebArea", 8)
        if page is not None:
            AXUIElementSetAttributeValue(page, "AXFocused", True)
            S["_until"](lambda: browser_panel() is None, 0.3)
    return was_open and browser_panel() is None


def tabs(window=None) -> list[tuple[str, Any, bool]]:
    """[(title, element, is it showing)] of the window in front, in order."""
    window = window or target()
    found: list[tuple[str, Any, bool]] = []
    end = time.monotonic() + 1.0

    def walk(element, depth: int) -> None:
        if depth > 14 or time.monotonic() > end or len(found) > 200:
            return
        for child in children(element):
            role, sub, title, value, about = many(child, ["AXRole", "AXSubrole", "AXTitle", "AXValue", "AXDescription"])
            if role in ("AXWebArea", "AXMenuBar", "AXTable", "AXOutline"):
                continue
            if role == "AXRadioButton" and (sub == "AXTabButton" or get(element, "AXRole") == "AXTabGroup"):
                found.append((str(title or about or ""), child, bool(value)))
                continue
            walk(child, depth + 1)
    walk(ax_window(window), 0)
    return found


def step_tab(by: int) -> None:
    """The next or previous tab, by pressing the tab itself: Safari answered ctrl+tab by jumping to its address bar."""
    found = tabs()
    now = next((i for i, t in enumerate(found) if t[2]), None)
    if now is None or len(found) < 2 or not press(found[(now + by) % len(found)][1]):
        S["D"].actuator.press_keys(["ctrl", "tab"] if by > 0 else ["ctrl", "shift", "tab"])


def close_one(element) -> bool:
    """Close a tab by its own action (Safari) or its own button (Chrome), without going to it."""
    error, actions = AXUIElementCopyActionNames(element, None)
    own = next((a for a in actions or [] if str(a).lower().startswith("name:close tab")), None) if error == 0 else None
    if own is not None and AXUIElementPerformAction(element, own) == 0:
        return True
    button = _find(element, lambda e: get(e, "AXRole") == "AXButton", 1)
    return button is not None and press(button)


def pick_tab(name: str, all_tabs) -> int | None:
    want = [w for w in re.findall(r"\w+", name.lower()) if w not in _SMALL]
    fits = [i for i, (title, _, _) in enumerate(all_tabs) if want and set(want) <= set(re.findall(r"\w+", title.lower()))] \
        or [i for i, (title, _, _) in enumerate(all_tabs) if want and all(len(w) > 2 and w in title.lower() for w in want)]  # ("the X tab" is none of the inboX)
    if not fits and want:  # misheard, or spelled another way ("the get hub tab", "Wikipeda"): only when a single one comes that close
        whole = "".join(want)
        near = [i for i, (title, _, _) in enumerate(all_tabs) if len(whole) > 4 and any(difflib.SequenceMatcher(None, whole, word).ratio() > 0.83 for word in _joined(title))]
        fits = near if len(near) == 1 else []
    other = [i for i in fits if not all_tabs[i][2]]
    return (other or fits or [None])[0]


def _joined(title: str) -> list[str]:
    """Its words, and each two together: "Git Hub" is "GitHub"."""
    words = re.findall(r"\w+", title.lower())
    return words + [a + b for a, b in zip(words, words[1:])]


def to_tab(name: str) -> None:
    """The tab with this name: in the window in front, else in the browser windows behind it ("go back to the YouTube tab", said in another app).
    A well-known site that is open nowhere is opened: a person beside you would do that too."""
    now, seen = target(), []
    try:
        found = tabs() if now is not None else []
    except LookupError:
        found = []
    i = pick_tab(name, found)
    if i is not None:
        if not found[i][2]:
            press(found[i][1])
        return
    seen += [title for title, _, _ in found]
    for window in S["D"].windows.windows():
        if (window.app or "").lower() not in S["BROWSER_APPS"] or now is not None and window.id == now.id or min(window.box[2:]) < 200:
            continue
        try:
            found = tabs(window)
        except LookupError:
            continue
        if (i := pick_tab(name, found)) is not None:
            S["D"].windows.activate(window)
            if not found[i][2]:
                press(found[i][1])
            return
        seen += [title for title, _, _ in found]
    if (address := S["SITES"].get(" ".join(name.lower().split()))) is not None:
        S["_open"](address, now.app if now is not None and (now.app or "").lower() in S["BROWSER_APPS"] else None)
        return
    raise LookupError(f"no tab here is called {name!r}" + (f"; there are: {', '.join(repr(title[:40]) for title in seen[:12] if title)}" if seen else ""))


def close_tabs(name: str = "", number: int = 0, others: bool = False) -> None:
    found = tabs()
    if not found:
        raise LookupError("this window has no tabs")
    if others:
        doomed = [t for t in found if not t[2]]
    elif number:
        if not -len(found) <= (number - 1 if number > 0 else number) < len(found):
            raise Told(f"There are only {len(found)} tabs.")
        doomed = [found[number - 1 if number > 0 else number]]
    else:
        i = pick_tab(name, found)
        if i is None:
            raise LookupError(f"no tab here is called {name!r}")
        doomed = [next((t for t in found if t[2] and t[0] == found[i][0]), found[i])]
    _close(doomed, found)


def _close(doomed: list[tuple[str, Any, bool]], found: list[tuple[str, Any, bool]]) -> None:
    keep = next((t for t in found if t[2]), None)
    for title, element, _ in sorted(doomed, key=lambda t: t[2]):  # the one in front last
        if close_one(element):
            time.sleep(0.03)
            continue
        # Narrow tabs hide their button. cmd+w closes what is in front: only when that is this one. (When the one in front was closed, its neighbour is.)
        if not get(element, "AXValue") and not (press(element) and soon(lambda: bool(get(element, "AXValue")), 0.6)):
            raise LookupError(f"the tab {title!r} could not be closed")
        S["D"].actuator.press_keys(["cmd", "w"])
        time.sleep(0.08)
    if keep is not None and keep not in doomed:
        press(keep[1])


# ---------------------------------------------------------------- the system


class Told(Exception):
    """Not a failure to hand to Haiku: just say it."""


def dark_mode(on: bool | None) -> None:
    now = bool(P["SLSGetAppearanceThemeLegacy"]())
    P["SLSSetAppearanceThemeLegacy"](not now if on is None else on)


def brightness(level: float | None = None, by: float = 0.0) -> None:
    lib = ctypes.CDLL("/System/Library/PrivateFrameworks/DisplayServices.framework/DisplayServices")
    display, now = Quartz.CGMainDisplayID(), ctypes.c_float()
    if lib.DisplayServicesGetBrightness(display, ctypes.byref(now)) != 0:
        raise Told("This display's brightness cannot be changed from here.")
    lib.DisplayServicesSetBrightness.argtypes = [ctypes.c_uint32, ctypes.c_float]
    lib.DisplayServicesSetBrightness(display, max(0.02, min(1.0, level if level is not None else now.value + by)))


def media_key(code: int) -> None:
    """play/pause 16, next 17, previous 18: whatever is playing gets it."""
    for down in (True, False):
        state = 0xA if down else 0xB
        event = NSEvent.otherEventWithType_location_modifierFlags_timestamp_windowNumber_context_subtype_data1_data2_(
            14, (0, 0), state << 8, 0, 0, None, 8, (code << 16) | (state << 8), -1)
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, event.CGEvent())


SWITCHED: dict[str, float] = {}  # what a quick step switched off, and when, the last one last: "turn it back on" is that (and without wifi there is no Haiku to ask)


def remember_switch(label: str) -> None:
    """After every quick step, by its name ("wifi off"). "": Haiku has done something since."""
    m = re.fullmatch(r"(light|dark) mode|([\w ]{2,30}) (on|off)", label)
    if m is None:  # something else was done since: "it" may be that. Only the wifi is still worth a look
        for what in [w for w in SWITCHED if w != "wifi"]:
            del SWITCHED[what]
    else:
        what, on = ("dark mode", m.group(1) == "dark") if m.group(1) else (m.group(2), m.group(3) == "on")
        SWITCHED.pop(what, None)
        if not on:
            SWITCHED[what] = time.monotonic()


def _wifi_device() -> str:
    ports = subprocess.run(["networksetup", "-listallhardwareports"], capture_output=True, text=True).stdout
    device = re.search(r"Wi-Fi\nDevice: (\w+)", ports)
    return device.group(1) if device else "en0"


def wifi(on: bool) -> None:
    subprocess.run(["networksetup", "-setairportpower", _wifi_device(), "on" if on else "off"], check=True)


def wifi_is_off() -> bool:
    return "off" in subprocess.run(["networksetup", "-getairportpower", _wifi_device()], capture_output=True, text=True).stdout.lower().rsplit(":", 1)[-1]


def bluetooth(on: bool) -> None:
    """In a process of its own: macOS ends any program that touches Bluetooth without its permission."""
    script = ("import ctypes, sys; b = ctypes.CDLL('/System/Library/Frameworks/IOBluetooth.framework/IOBluetooth'); "
              f"b.IOBluetoothPreferenceSetControllerPowerState({int(on)}); import time; time.sleep(1); "
              f"sys.exit(int(b.IOBluetoothPreferenceGetControllerPowerState() != {int(on)}))")
    import sys
    if subprocess.run([sys.executable, "-I", "-c", script], capture_output=True).returncode != 0:
        _settings("bluetooth")
        raise Told("macOS does not let me switch Bluetooth. I opened its settings.")


def screenshot(what: str = "screen", copy: bool = False) -> None:
    path = Path.home() / "Desktop" / datetime.datetime.now().strftime("Screenshot %Y-%m-%d at %H.%M.%S.png")
    args = ["screencapture", "-x"]
    if what == "window":
        info = Quartz.CGWindowListCopyWindowInfo(Quartz.kCGWindowListOptionOnScreenOnly, 0)
        w = target()
        number = next((i["kCGWindowNumber"] for i in info if i["kCGWindowOwnerPID"] == w.pid and i.get("kCGWindowLayer") == 0
                       and i["kCGWindowBounds"]["Width"] > 200), None)
        if number is None:
            raise LookupError("cannot find this window's picture")
        args += ["-o", "-l", str(number)]
    elif what == "area":
        args += ["-i"]
    subprocess.Popen(args + (["-c"] if copy else [str(path)]))
    S["ANSWER"].append("Copied a screenshot." if copy else "Choose the area; it goes to your Desktop." if what == "area"
                       else "Saved a screenshot on your Desktop.")


def battery() -> str:
    text = subprocess.run(["pmset", "-g", "batt"], capture_output=True, text=True).stdout
    level = re.search(r"(\d+)%", text)
    if not level:
        return "This Mac shows no battery."
    left = re.search(r"(\d+):(\d+) remaining", text)
    state = "charging" if "; charging" in text else "plugged in" if "AC Power" in text else "on battery"
    more = f", about {int(left.group(1))} hours {int(left.group(2))} minutes left" if left and state == "on battery" and left.group(0)[0] != "0:00" else ""
    return f"{level.group(1)} percent, {state}{more}."


FOLDERS = {"downloads": "Downloads", "documents": "Documents", "desktop": "Desktop", "pictures": "Pictures", "movies": "Movies",
           "music": "Music", "home": "", "applications": "/Applications", "trash": ".Trash", "bin": ".Trash"}
PANES = {
    "wifi": "wifi-settings-extension", "wi-fi": "wifi-settings-extension", "wi fi": "wifi-settings-extension", "network": "Network-Settings.extension",
    "bluetooth": "BluetoothSettings", "sound": "Sound-Settings.extension", "display": "Displays-Settings.extension",
    "displays": "Displays-Settings.extension", "battery": "Battery-Settings.extension", "keyboard": "Keyboard-Settings.extension",
    "trackpad": "Trackpad-Settings.extension", "mouse": "Mouse-Settings.extension", "notification": "Notifications-Settings.extension",
    "notifications": "Notifications-Settings.extension", "appearance": "Appearance-Settings.extension", "wallpaper": "Wallpaper-Settings.extension",
    "privacy": "settings.PrivacySecurity.extension", "security": "settings.PrivacySecurity.extension",
    "accessibility": "Accessibility-Settings.extension", "general": "systempreferences.GeneralSettings", "storage": "settings.Storage",
    "focus": "Focus-Settings.extension", "dock": "Desktop-Settings.extension", "software update": "Software-Update-Settings.extension"}


def _settings(name: str) -> None:
    subprocess.run(["open", f"x-apple.systempreferences:com.apple.{PANES[name]}"], check=True)


def _folder(name: str) -> None:
    where = FOLDERS[name]
    subprocess.run(["open", where if where.startswith("/") else str(Path.home() / where)], check=True)


def close_finder(one: bool = False) -> None:
    """The Finder never quits; its windows close (nothing in them can be lost)."""
    finder = running("Finder")
    windows = [w for w in get(app_element(finder.processIdentifier()), "AXWindows") or [] if get(w, "AXCloseButton") is not None] if finder else []
    if not windows:
        raise Told("No Finder window is open here.")
    for w in windows[:1] if one else windows:
        press(get(w, "AXCloseButton"))


def quit_app(name: str | None) -> None:
    if name is None:
        app = NSRunningApplication.runningApplicationWithProcessIdentifier_(target().pid)
    else:
        app = running(name)
        if app is None:
            raise Told(f"{name} is not running.")
    home = next((w.pid for w, _ in S["D"].windows._marked() if w.launcher), None)
    if app.processIdentifier() == home:
        raise Told("That would close blackbird itself. Say exit to stop blackbird.")
    _QUIT.update(pid=app.processIdentifier(), at=time.monotonic())
    app.terminate()  # as Quit in its menu: it asks about unsaved work itself


_QUIT = {"pid": 0, "at": -1e9}


def quitting() -> bool:
    """Was the app in front asked to quit just now? Then "save" answers its question."""
    window = target() if time.monotonic() - _QUIT["at"] < 120 else None
    return window is not None and window.pid == _QUIT["pid"]


def hide_app(name: str | None) -> None:
    app = NSRunningApplication.runningApplicationWithProcessIdentifier_(target().pid) if name is None else running(name)
    if app is None:
        raise Told(f"{name} is not running.")
    app.hide()


# ---------------------------------------------------------------- YouTube and other players


def player(button: str) -> None:
    """Press the video's own button in the browser in front ("Pause (k)"), else the play/pause key."""
    window = target()
    if window.app.lower() in S["BROWSER_APPS"]:
        names = {"play": r"Play\b", "pause": r"Pause\b", "mute": r"Mute\b", "unmute": r"Unmute\b", "full": r"Full ?screen\b|Enter full ?screen",
                 "exit full": r"Exit full ?screen", "next": r"Next\b(?! track)"}[button]
        for e in S["D"].snapshot(window=window).elements:
            if e.role == "button" and e.name and re.match(names, e.name, re.I):
                x, y, w, h = e.box
                actuator = S["D"].actuator
                actuator.move(round(x + w / 2), round(y + h / 2))
                actuator.click(round(x + w / 2), round(y + h / 2))
                return
        if button in ("play", "pause") and any(e.name and re.match(r"(?:Play|Pause)\b", e.name) and e.role == "button"
                                               for e in S["D"].snapshot(window=window).elements):
            return  # it is already so
    if button in ("play", "pause"):
        media_key(16)
    elif button == "next":
        media_key(17)
    else:
        raise LookupError("no video player with that button is in front")


def play_or_pause(word: str) -> None:
    """ "Pause", and no more: the film in front, else whatever plays. The space bar is for apps that play something themselves: on a page it scrolls,
    in a text it stands there."""
    window = target()
    if window.app.lower() in S["BROWSER_APPS"] and word != "play pause":
        if film_in_front():
            return player(word)
        there = [e for e in S["D"].snapshot(window=window).elements if e.role == "button" and re.fullmatch(rf"{word}(?: \(.*\))?", e.name or "", re.I)]
        if len(there) != 1:  # (a page of songs has a "Play" for each)
            return media_key(16)
        x, y = there[0].center
        S["D"].actuator.move(round(x), round(y))
        S["D"].actuator.click(round(x), round(y))
    elif word == "play pause" or in_text_field() or window.app.lower() in ("finder", "music", "spotify"):
        media_key(16)
    else:
        S["D"].focus_target()
        S["D"].actuator.press_keys(["space"])


# ---------------------------------------------------------------- a moment in a film
#
# "Find the spot where the man with sunglasses is on stage" (OpenAI's Skydive video: 18-30 s of dragging). Here: click through the timeline, sixteen
# stills on one sheet, and a small Haiku session says which one it is. Setting the slider's value moves only its knob (QuickTime, 2026-12-24), a click moves the film.

_FILM_APPS = {"quicktime player", "vlc", "iina", "tv", "infuse", "movist pro", "elmedia player"}
_FILM_PAGES = re.compile(r"youtube|vimeo|dailymotion|twitch|netflix|prime video|\bvideo\b|\.(?:mp4|mov|webm|m4v)\b", re.I)
_SEEKS = re.compile(r"timeline|seek|scrub|progress|playback|elapsed|time slider|position", re.I)
_SPOTTER: list = []


FILM_SPOT = re.compile(r"(?:find|go to|jump to|skip to|take me to|show me|look for|get to|scrub to) (?:me )?(the |that |a )?(?:exact )?(spot|part|place|point|moment|scene|bit|shot|section|time|frame)"
                       r"( (?:in|of) (?:the |this )?(?:video|film|movie|clip|recording))? (?:where|when|with|in which|of|that shows|showing)", re.I)


def _in_the_film(one: str | None, kind: str, said: str | None, words: str) -> bool:
    """ "Find a place with good food" on YouTube is a search, "show me the part where I subscribe" is about the page: only what clearly
    means a moment of the film starts looking through it. (Haiku gets the rest, and has "find scene" too.)"""
    if said or S["D"].target().app.lower() in _FILM_APPS:
        return True
    return bool(one) and one.strip().lower() != "a" and kind.lower() in {"spot", "part", "moment", "scene", "bit", "shot", "frame"} and not re.match(
        r"(?:i|i'm|you|we|my|your)\b|(?:the |all )?(?:comments?|description|settings?|subtitles?|captions?|videos?|likes?|channels?|sign ?in|log ?in)\b", words, re.I)


def film_in_front() -> bool:
    window = S["D"].target()
    app = window.app.lower() if window is not None else ""
    return app in _FILM_APPS or app in S["BROWSER_APPS"] and bool(_FILM_PAGES.search(window.title or ""))


def _film_slider(seconds: float = 1.6) -> tuple[Any, tuple[float, float, float, float], float]:
    """(the timeline of the film in front, where it is, how long the film is). Its controls show once the mouse moves over it."""
    window, end, turn = target(), time.monotonic() + seconds, 0
    x, y, w, h = window.box
    S["D"].snapshot(window=window)  # (a browser shows its page to us only when asked)
    while True:
        S["D"].actuator.move(round(x + w / 2) + 8 * (turn % 2), round(y + h * 0.6))
        turn, found, todo, stop = turn + 1, [], [ax_window()], time.monotonic() + 0.8
        while todo and time.monotonic() < stop:
            e = todo.pop(0)
            role, about, title, top = many(e, ["AXRole", "AXDescription", "AXTitle", "AXMaxValue"])
            if role != "AXSlider":
                todo += children(e)
                continue
            box, named = frame(e), f"{about or ''} {title or ''}"
            if box and box[2] >= 100 and box[2] > 4 * box[3] and isinstance(top, (int, float)) and top > 0 \
                    and not re.search(r"volume|sound|bright|speed|zoom|satur", named, re.I):
                found.append((bool(_SEEKS.search(named)), box[2], e, box, float(top)))
        found.sort(key=lambda f: f[:2])
        if found and (found[-1][0] or window.app.lower() in _FILM_APPS):
            e, box, top = found[-1][2:]
            if window.app.lower() not in _FILM_APPS:  # a page may be scrolled down to its comments: the timeline is told, but tabs or the address bar are there
                AXUIElementPerformAction(e, "AXScrollToVisible")
                time.sleep(0.15)
                box = frame(e) or box
                cx, cy = box[0] + box[2] / 2, box[1] + box[3] / 2
                over = at_point(window.pid, cx, cy)
                if not (x < cx < x + w and y + 90 < cy < y + h) or over is not None and not _about(over, e, box):
                    raise LookupError("the timeline of the film is not in view")
            return e, box, top
        if time.monotonic() > end:
            raise LookupError("no film with a timeline is in front")
        time.sleep(0.15)


def _about(over, e, box) -> bool:
    """Is what is on top at this place the control itself, a part of it, or something it lies in?"""
    for node, up in ((over, e), (e, over)):
        for _ in range(5):
            if node is None:
                break
            if node == up or (at := frame(node)) and _same(at, box):
                return True
            node = get(node, "AXParent")
    return False


def _runs(slider, seconds: float = 0.3) -> bool:
    was, end = get(slider, "AXValue"), time.monotonic() + seconds
    while isinstance(was, (int, float)) and time.monotonic() < end:
        time.sleep(0.1)
        if isinstance(now := get(slider, "AXValue"), (int, float)) and now > was:
            return True
    return False


def pause_film(slider=None) -> None:
    """Pause it when it runs, and only then."""
    S["D"].focus_target()
    window = target()
    if browser := window.app.lower() in S["BROWSER_APPS"]:  # (its timeline tells whole seconds, so it often says the same 0.3 s later)
        buttons = [e for e in S["D"].snapshot(window=window).elements if e.role == "button" and re.match(r"(?:play|pause)\b", e.name or "", re.I)]
        if pause := next((e for e in buttons if e.name.lower().startswith("pause")), None):
            S["D"].actuator.click(*pause.center)
        if buttons:
            return
    if not _runs(slider if slider is not None else _film_slider()[0], 1.2 if browser else 0.3):
        return
    if browser:
        return media_key(16)
    todo, end = [ax_window()], time.monotonic() + 0.8
    while todo and time.monotonic() < end:
        e = todo.pop(0)
        role, about, title = many(e, ["AXRole", "AXDescription", "AXTitle"])
        if role in ("AXButton", "AXCheckBox") and re.match(r"(?:play/)?pause\b", str(about or title or ""), re.I):
            press(e)
            return
        todo += children(e)
    S["D"].actuator.press_keys(["space"])


def _sheet(stills: list) -> str:
    """The stills with their numbers, four in a row, as a JPEG in base64."""
    from PIL import Image, ImageDraw, ImageFont
    wide, high = 320, max(im.height * 320 // im.width for im in stills)
    page = Image.new("RGB", (4 * wide, -(-len(stills) // 4) * high))
    draw, font = ImageDraw.Draw(page), ImageFont.load_default(30)
    for n, im in enumerate(stills):
        x, y = n % 4 * wide, n // 4 * high
        page.paste(im.resize((wide, im.height * wide // im.width)), (x, y))
        draw.rectangle((x, y, x + 46, y + 36), fill="black")
        draw.text((x + 23, y + 18), str(n + 1), fill="yellow", font=font, anchor="mm")
        draw.rectangle((x, y, x + wide - 1, y + high - 1), outline="black")
    buffer = io.BytesIO()
    page.save(buffer, "JPEG", quality=85)
    return base64.b64encode(buffer.getvalue()).decode()


def find_scene(words: str, stills: int = 16) -> None:
    """Stop the film in front at the moment that shows this."""
    began, window = time.time(), target()
    S["D"].focus_target()
    if (first := S["window_image"](window.box) or S["window_image"](window.box)) is None:  # (before anything is moved)
        raise LookupError("there is no picture of the film: it must be on the main display, and Screen Recording must be allowed for blackbird")
    judge = _SPOTTER[0] if _SPOTTER else _SPOTTER.append(S["Spotter"]()) or _SPOTTER[0]
    if judge.proc is None or judge.proc.poll() is not None:
        judge.start()  # (it gets ready while the film is looked through)
    slider, (left, top, wide, high), length = _film_slider()
    knob = next((box[2] / 2 for k in children(slider) if get(k, "AXRole") == "AXValueIndicator" and (box := frame(k))), 0.0)
    was, local = get(slider, "AXValue"), window.app.lower() in _FILM_APPS

    def called(title: str) -> str:
        return re.sub(r"^\(\d+\) ", "", S["page_title"](title or ""))  # ("(3) ...": YouTube counts its news in the title)

    def go(part: float) -> None:
        if S["stopped_since"](began):
            raise S["Stopped"]
        now, at = S["D"].target(), frame(slider)  # (QuickTime takes its controls away after a while: at is None then)
        if now is None or (now.id, called(now.title)) != (window.id, called(window.title)) or not _same(now.box, window.box) \
                or at is not None and not _same(at, (left, top, wide, high)):
            raise LookupError(f"the film in {window.app} was moved, or something else came to the front, while it was looked through")
        S["D"].actuator.click(round(left + knob + part * (wide - 2 * knob)), round(top + high / 2))

    def small(image):
        return list(image.convert("L").resize((32, 18)).getdata())


    def back() -> None:
        if isinstance(was, (int, float)):
            go(max(0.0, min(1.0, was / length)))
    pause_film(slider)  # (it would run to its end, or into the next film, while the pictures are looked at)
    before, looked = small(first), 0
    for shift in (0.5, 0.0, 0.25, 0.75):  # none of them: the places in between
        parts, pictures = [(n + shift) / stills for n in range(stills)], []
        for part in parts:
            go(part)
            end = time.monotonic() + (0.12 if local else 0.6)
            time.sleep(0.12)
            while (image := S["window_image"](window.box)) is not None and time.monotonic() < end \
                    and sum(abs(a - b) for a, b in zip(small(image), before)) < 32 * 18 * 2:
                time.sleep(0.05)  # (a film from the net comes a little later)
            if image is None and (image := S["window_image"](window.box)) is None:
                back()
                raise LookupError("there is no picture of the film any more")
            before = small(image)
            pictures.append(image)
        looked += len(pictures)
        if (number := judge.pick(_sheet(pictures), words)) is None:
            back()
            raise LookupError("the pictures of the film could not be looked at: no answer")
        if 0 < number <= len(parts):
            go(parts[number - 1])
            return
        if length / stills / (looked // stills) < 1.5:  # a short clip: there is nothing in between
            break
    back()
    raise Told(f"I looked at {looked} places in the film and did not find that.")


# ---------------------------------------------------------------- commands → steps

_N = {w: i for i, w in enumerate("one two three four five six seven eight nine".split(), 1)} | {
    w: i for i, w in enumerate("first second third fourth fifth sixth seventh eighth ninth".split(), 1)} | {"last": -1}
_NUM = r"(\d+|" + "|".join(_N) + r")(?:st|nd|rd|th)?"
_WIN = r"(?:the |this |that |my |current )*(?:window|it|this|app|screen)"
_SIDES = {"left": "left", "left half": "left", "left side": "left", "right": "right", "right half": "right", "right side": "right",
          "top half": "top", "top": "top", "upper half": "top", "bottom half": "bottom", "bottom": "bottom", "lower half": "bottom",
          "top left": "top left", "top left corner": "top left", "top right": "top right", "top right corner": "top right",
          "bottom left": "bottom left", "bottom left corner": "bottom left", "bottom right": "bottom right", "bottom right corner": "bottom right",
          "center": "center", "centre": "center", "middle": "center", "left third": "left third", "right third": "right third",
          "middle third": "middle third", "left two thirds": "left two thirds", "right two thirds": "right two thirds"}


# ---------------------------------------------------------------- words in a text
#
# "Underline every Blackbird in the email", "a different font for each paragraph" (OpenAI's Skydive video): with the mouse that is a
# double click on each word, found in a picture. macOS can be told what to select, and tells what is selected then.

_STYLES = {"underline": "u", "underlined": "u", "bold": "b", "in bold": "b", "italicize": "i", "italicise": "i", "italic": "i", "italics": "i", "in italics": "i"}
_NTH = {"first": 1, "1st": 1, "second": 2, "2nd": 2, "third": 3, "3rd": 3, "fourth": 4, "4th": 4, "fifth": 5, "5th": 5, "last": -1}


def _places(text: str, words: str) -> list[tuple[int, int]]:
    """Where these words stand in the text ("black bird" also finds Blackbird)."""
    parts = [re.escape(w) for w in words.split()]
    return [m.span() for m in re.finditer(r"(?<!\w)" + r"\s*".join(parts) + r"(?!\w)", text, re.I)] if parts else []


def _paragraphs(text: str, blank_before: set[int] = frozenset()) -> list[tuple[int, int]]:
    """Where the paragraphs are: what stands between blank lines, or every line when there are none. blank_before: the lines (counted
    without the empty ones) before which an app shows a blank line that is not in its text."""
    lines = [m.span() for m in re.finditer(r"[^\n]*\S[^\n]*", text)]
    gaps = {n for n in range(1, len(lines)) if n in blank_before or text.count("\n", lines[n - 1][1], lines[n][0]) > 1}
    if not gaps:
        return lines
    parts: list[tuple[int, int]] = []
    for n, (a, b) in enumerate(lines):
        if n == 0 or n in gaps:
            parts.append((a, b))
        else:
            parts[-1] = (parts[-1][0], b)
    return parts


_BLOCKS = {"AXGroup", "AXList", "AXHeading", "AXTable", "AXRow", "AXCell"}


def _tree_lines(area) -> list[str]:
    """The lines of an editor on a page as its tree has them, the empty ones too: Chrome leaves those out of the text."""
    lines: list[str] = []
    new = [True]  # does what comes next begin a line?

    def add(text: str) -> None:
        first, *more = text.split("\n")
        if new[0]:
            lines.append(first)
        else:
            lines[-1] += first
        lines.extend(more)
        new[0] = False

    def walk(e, deep: int) -> None:
        for k in children(e):
            role = get(k, "AXRole")
            if role == "AXStaticText":
                add(str(get(k, "AXValue") or ""))
            elif role == "AXListMarker" or deep > 12:
                continue
            elif role in _BLOCKS and not str(get(k, "AXSubrole") or "").endswith("StyleGroup"):  # (bold words are a group too, but inside their line)
                had, new[0] = len(lines), True
                walk(k, deep + 1)
                if len(lines) == had:
                    lines.append("")
                elif len(lines) > had + 1 and not lines[-1].strip() and lines[-2].strip() and not new[0]:
                    lines.pop()  # (a line break at the end of a block shows nothing)
                new[0] = True
            else:
                walk(k, deep + 1)
    walk(area, 0)
    return lines


def _blanks(area, text: str) -> tuple[set[int], bool]:
    """(the lines with a blank one before them, does the tree fit the text?)"""
    lines = _tree_lines(area)
    squeezed = lambda t: "".join(re.sub(r"^\s*(?:[•◦▪‣]|\d+[.)])\s*", "", t).split())  # (without the marks of a list)
    if [squeezed(line) for line in lines if line.strip()] != [squeezed(line) for line in text.split("\n") if line.strip()]:
        return set(), False
    found, n = set(), 0
    for i, line in enumerate(lines):
        if line.strip():
            if i and not lines[i - 1].strip():
                found.add(n)
            n += 1
    return found - {0}, True


def text_area(holds=lambda text: True, long: bool = False) -> tuple[Any, str]:
    """The text the keyboard is in, else the biggest one in the window that has what is looked for: (element, its words)."""
    def words_of(e) -> str:
        value = get(e, "AXValue") if get(e, "AXRole") in _FIELDS else None
        return str(value) if isinstance(value, str) else ""
    e = get(app_element(S["focused_pid"]()), "AXFocusedUIElement")
    for _ in range(8):
        if e is None:
            break
        if (text := words_of(e)) and holds(text) and not (long and get(e, "AXRole") != "AXTextArea"):  # (long: not the subject line)
            return e, text
        above = get(e, "AXEditableAncestor")
        e = above if above is not None and above != e else get(e, "AXParent")  # (not _same: that is for boxes. "Underline every Blackbird" failed, 2026-12-24)
    found, todo, end = [], [ax_window()], time.monotonic() + 1.0
    while todo and time.monotonic() < end:
        e = todo.pop(0)
        if (text := words_of(e)) and get(e, "AXRole") == "AXTextArea":
            if holds(text):
                found.append((len(text), e, text))
            continue
        todo += children(e)
    if not found:
        raise LookupError("that is in no text field here")
    _, e, text = max(found, key=lambda f: f[0])
    AXUIElementSetAttributeValue(e, "AXFocused", True)
    return e, text


def _selected(area) -> tuple[tuple[int, int] | None, str]:
    value, text = get(area, "AXSelectedTextRange"), get(area, "AXSelectedText")
    spot = None
    if value is not None:
        ok, spot = AXValueGetValue(value, kAXValueCFRangeType, None)
        spot = (int(spot[0]), int(spot[1])) if ok else None
    return spot, str(text) if isinstance(text, str) else ""


def _units(piece: str) -> int:
    return len(piece.encode("utf-16-le")) // 2  # (macOS counts an emoji as two)


def _told(area, text: str) -> tuple[set[int], bool]:
    """What _blanks says, where it matters: in an editor on a page."""
    if S["front_browser"]() and "\n" in text and get(area, "AXRole") == "AXTextArea" and any(get(k, "AXRole") == "AXGroup" for k in children(area)):
        return _blanks(area, text)
    return set(), False


def _counted(area, text: str, start: int, end: int, told: tuple[set[int], bool] | None = None) -> tuple[int, int]:
    """(where this piece begins, how long it is) as the app counts. In an editor on a page Chrome counts blank lines, but not the break between two lines
    that follow each other (both seen in the real one, 2026-12-24; a plain text field counts every break)."""
    at, stop = _units(text[:start]), _units(text[:end])
    if "\n" in text[:end] and (told := told or _told(area, text))[1]:
        n = 0
        for m in re.finditer(r"[^\n]*\S[^\n]*", text):
            if n and n not in told[0]:
                at, stop = at - (m.start() <= start), stop - (m.start() < end)
            n += 1
    return at, stop - at


def select_range(area, text: str, start: int, end: int, told: tuple[set[int], bool] | None = None) -> None:
    """Select this piece of the text, and make sure that it is selected."""
    squeezed = lambda t: "".join(t.split()).lower()
    want, at, long = squeezed(text[start:end]), _units(text[:start]), _units(text[start:end])
    whole = squeezed(text)
    before = _selected(area)[0]
    breaks = text.count("\n", 0, start)  # some apps do not count the line breaks
    todo, tried, fine = [(at, long)], set(), None
    if breaks or "\n" in text[start:end]:
        todo = [*([_counted(area, text, start, end, told)] if S["front_browser"]() else []), (at, long), (at - breaks, long), (at + breaks, long)]
    while todo and len(tried) < 8:
        place = todo.pop(0)
        if place in tried or place[0] < 0:
            continue
        tried.add(place)
        if AXUIElementSetAttributeValue(area, "AXSelectedTextRange", AXValueCreate(kAXValueCFRangeType, place)) != 0:
            break
        until, now, words = time.monotonic() + 0.25, None, ""
        while time.monotonic() < until:
            now, words = _selected(area)
            if squeezed(words) == want and (now != before or before == place):
                lead, tail = (len(words) - len(t) for t in (words.lstrip(), words.rstrip()))
                closer = (place[0] + lead, place[1] - lead - tail)
                if not (lead or tail) or text[start:end] != text[start:end].strip() or closer in tried or fine:
                    return
                fine, todo = place, [closer]  # with the blank line after it: typed over, the next paragraph would come up to it
                break
            if now == place and words and time.monotonic() > until - 0.17:
                break
            time.sleep(0.005)
        if fine != place and now == place and (got := squeezed(words)):  # it selected something near it: go by how far off that is
            seen, here = [m.start() for m in re.finditer(re.escape(got), whole)], len(squeezed(text[:start]))
            if seen:
                n = min(seen, key=lambda n: abs(n - here))
                late, beyond = n - here, n + len(got) - here - len(want)  # how far the two ends are off (blank lines are in neither count)
                begin, stop = place[0] - late, place[0] + place[1] - late
                if not late:  # it begins there, perhaps with the blank line before it: now the end
                    begin, stop = begin + len(words) - len(words.lstrip()), stop - beyond
                if stop > begin >= 0 and (begin, stop - begin) not in tried:
                    todo.insert(0, (begin, stop - begin))
        before = now
    if fine:
        AXUIElementSetAttributeValue(area, "AXSelectedTextRange", AXValueCreate(kAXValueCFRangeType, fine))
        return
    raise LookupError(f"could not select {text[start:end][:40]!r}: this app does not let itself be told what to select")


def _word_boxes(area, words: str) -> list[tuple[float, float, float, float]]:
    """Where these words are on the screen, from the single pieces of text in there."""
    boxes, todo = [], [area]
    while todo and len(boxes) < 60:
        e = todo.pop(0)
        value = get(e, "AXValue") if get(e, "AXRole") == "AXStaticText" else None
        if isinstance(value, str):
            for a, b in _places(value, words):
                error, box = AXUIElementCopyParameterizedAttributeValue(e, "AXBoundsForRange", AXValueCreate(kAXValueCFRangeType, (len(value[:a].encode("utf-16-le")) // 2, len(value[a:b].encode("utf-16-le")) // 2)), None)
                ok, r = AXValueGetValue(box, kAXValueCGRectType, None) if error == 0 and box is not None else (False, None)
                if ok:
                    boxes.append((r.origin.x, r.origin.y, r.size.width, r.size.height))
        todo = children(e) + todo
    return boxes


def _in_view(area, box: tuple[float, float, float, float]) -> bool:
    (x, y, w, h), (left, top, wide, high) = box, frame(area) or target().box
    a, b, c, d = target().box  # (a long mail goes on beyond its window)
    return max(left, a) <= x + w / 2 <= min(left + wide, a + c) and max(top, b) <= y + h / 2 <= min(top + high, b + d)


def _pick_words(area, text: str, words: str, nth: int, told: tuple[set[int], bool] | None = None) -> None:
    """Select the nth of these words: by telling the app, else with the mouse."""
    places = _places(text, words)
    try:
        select_range(area, text, *places[nth], told)
    except LookupError:
        boxes = _word_boxes(area, words)
        if len(boxes) != len(places):
            raise
        x, y, w, h = boxes[nth]
        if not _in_view(area, boxes[nth]):
            raise LookupError(f"{words!r} number {nth + 1} is not in view: scroll to it first")
        actuator = S["D"].actuator
        if len(text[slice(*places[nth])].split()) == 1:
            actuator.click(int(x + w / 2), int(y + h / 2), "left", True)
        else:
            actuator.click(int(x), int(y + h / 2))
            for what in ("down", "up"):
                mouse(what, x + w, y + h / 2, flags=Quartz.kCGEventFlagMaskShift)
                time.sleep(0.03)
        time.sleep(0.08)


def select_words(words: str, nth: int = 1) -> None:
    S["D"].focus_target()
    keys_arrived()
    area, text = text_area(lambda text: bool(_places(text, words)))
    n = len(_places(text, words))
    if nth > n:
        raise LookupError(f"{words!r} is there only {n} times")
    _pick_words(area, text, words, nth - 1 if nth > 0 else n - 1)
    _to_the_letter(area, text, _places(text, words)[nth - 1 if nth > 0 else n - 1][1])


def select_paragraph(nth: int, lines: bool = False) -> None:
    S["D"].focus_target()
    keys_arrived()
    area, text = text_area(long=True)
    parts = [m.span() for m in re.finditer(r"[^\n]*\S[^\n]*", text)] if lines else _paragraphs(text, _blanks(area, text)[0] if S["front_browser"]() else frozenset())
    if not parts or nth > len(parts):
        raise LookupError(f"this text has {len(parts)} {'lines' if lines else 'paragraphs'}")
    place = parts[nth - 1 if nth > 0 else -1]
    select_range(area, text, *place)
    _to_the_letter(area, text, place[1])


def _to_the_letter(area, text: str, end: int) -> None:
    """In an editor on a page, a line that is selected to its end is selected up to the start of the next one: typed over, the next line came up to it, and
    two lines of a haiku were one (2026-12-24). With its last letter taken by the keyboard the selection ends inside the line."""
    if text[end:end + 1] != "\n" or not S["front_browser"]() or ord(text[end - 1]) > 0x2FFF or not any(get(k, "AXRole") == "AXGroup" for k in children(area)):
        return
    spot, words = _selected(area)
    if not spot or not words.strip():
        return
    long = spot[1] - (len(words) - len(words.rstrip()))
    put = lambda n: AXUIElementSetAttributeValue(area, "AXSelectedTextRange", AXValueCreate(kAXValueCFRangeType, (spot[0], n)))
    if put(long - 1) == 0:
        soon(lambda: _selected(area)[0] == (spot[0], long - 1), 0.15)
        S["D"].actuator.press_keys(["shift", "right"])
        if soon(lambda: _selected(area)[0] == (spot[0], long), 0.25) is None:
            put(spot[1])


def paragraphs_here(pid: int | None = None) -> list[str]:
    """The paragraphs of the text the keyboard is in, as "select paragraph 2" counts them; [] when it is in none, or in an empty one. (It only looks: a
    search for another text would take the keyboard there, away from the empty one they want to write in.)"""
    try:
        area = _writing_in(pid)
        text = get(area, "AXValue") if area is not None else None
        if not isinstance(text, str) or not text.strip():
            return []
        return [text[a:b] for a, b in _paragraphs(text, _blanks(area, text)[0] if S["front_browser"]() else frozenset())]
    except Exception:
        return []


def _gap(text: str, apart: bool = False, lasting: bool = True) -> str:
    """What goes between a text and a line added at its end: nothing in an empty one, an empty line where its paragraphs have them (a mail), else a new line (a list)."""
    if not text.strip():
        return ""
    want = 2 if apart or re.search(r"\n[^\S\n]*\n", text.strip()) else 1
    return "\n" * max(0, want - (len(text) - len(text.rstrip("\n")) if lasting else 0))


def gap_here(pid: int | None = None) -> str:
    try:
        area, page = _writing_in(pid), S["front_browser"]()
        text = get(area, "AXValue") if area is not None else None
        return _gap(text, bool(page and _blanks(area, text)[0]), not page) if isinstance(text, str) else "\n"  # (a page may tell of a line break at the end that is not there)
    except Exception:
        return "\n"


def _all_within_reach(area, text: str, words: str, places: list[tuple[int, int]], told: tuple[set[int], bool] | None = None) -> None:
    """Can each of them be selected? Asked before the first is changed: half done and then done again would undo the first half."""
    try:
        for place in places:
            select_range(area, text, *place, told)
    except LookupError:
        boxes = _word_boxes(area, words)
        if len(boxes) != len(places) or not all(_in_view(area, box) for box in boxes):
            raise LookupError(f"not every {words!r} can be selected from here: scroll so that all of them show, or select them one by one") from None


def _is_styled(area, text: str, place: tuple[int, int], key: str, told: tuple[set[int], bool] | None = None) -> bool:
    """Is it underlined (bold, italic) already? Not every app tells."""
    at, long = _counted(area, text, *place, told) if S["front_browser"]() else (_units(text[:place[0]]), _units(text[slice(*place)]))
    try:
        error, styled = AXUIElementCopyParameterizedAttributeValue(area, "AXAttributedStringForRange", AXValueCreate(kAXValueCFRangeType, (at, long)), None)
        if error != 0 or styled is None or styled.length() != long:
            return False
        for where in {0, long - 1}:
            look = styled.attributesAtIndex_effectiveRange_(where, None)[0]
            font = look.get("AXFont") or {}  # (Chrome gives no name of the font, only "AXFontBold" and "AXFontItalic": a second "bold every ..." took the bold away again, 2026-12-25)
            if not (look.get("AXUnderline") if key == "u" else font.get({"b": "AXFontBold", "i": "AXFontItalic"}.get(key, "")) or
                    re.search({"b": "bold|heavy|black", "i": "italic|oblique"}.get(key, "$^"), str(font.get("AXFontName") or ""), re.I)):
                return False
        return True
    except Exception:
        return False


def style_words(words: str, key: str) -> None:
    """Every one of these words underlined (bold, italic). The cursor goes back to the end, so that what is typed next replaces nothing."""
    S["D"].focus_target()
    keys_arrived()
    began = time.time()
    area, text = text_area(lambda text: bool(_places(text, words)), long=True)
    places, told = _places(text, words), _told(area, text)  # (read once: a long mail takes a while)
    if len(places) > 1:
        _all_within_reach(area, text, words, places, told)
    for n, place in enumerate(places):
        if S["stopped_since"](began):
            raise S["Stopped"]
        if _is_styled(area, text, place, key, told):  # (the key would take it away again)
            continue
        _pick_words(area, text, words, n, told)
        S["D"].actuator.press_keys(["cmd", key])
        time.sleep(0.04)  # (the key and the next selection reach the app on different ways)
    S["D"].actuator.press_keys(["cmd", "down"])


def _menu_windows(pid: int) -> dict[int, tuple[float, float, float, float]]:
    listed = Quartz.CGWindowListCopyWindowInfo(Quartz.kCGWindowListOptionOnScreenOnly, Quartz.kCGNullWindowID) or []
    return {int(w["kCGWindowNumber"]): tuple(float(w["kCGWindowBounds"][k]) for k in ("X", "Y", "Width", "Height"))
            for w in listed if int(w["kCGWindowLayer"]) == 101 and int(w["kCGWindowOwnerPID"]) == pid}


def _items_shown(pid: int, box: tuple[float, float, float, float]) -> list[tuple[str, tuple[float, float, float, float]]]:
    """The items of an open menu that show, and where."""
    x, y, w, h = box
    found, at, end = [], y + 7, time.monotonic() + 0.5
    while at < y + h - 3 and time.monotonic() < end:
        e = at_point(pid, x + w / 2, at)
        place = frame(e) if e is not None and get(e, "AXRole") == "AXMenuItem" else None
        if place is not None and place[1] + place[3] > at:
            if name := str(get(e, "AXTitle") or get(e, "AXValue") or "").strip():
                found.append((name, place))
            at = place[1] + place[3] + 2
        else:
            at += 8
    return found


def _menu_items(pid: int, box: tuple[float, float, float, float]) -> list[tuple[str, Any]]:
    """All the items of an open menu, also those beyond the edge of the screen: (name, element)."""
    x, y, w, h = box
    for down in (18, 30, 46, h / 2):
        e = at_point(pid, x + w / 2, y + min(down, h - 4))
        if e is not None and get(e, "AXRole") == "AXMenuItem" and (menu := get(e, "AXParent")) is not None and get(menu, "AXRole") == "AXMenu":
            return [(name, k) for k in children(menu) if (name := str(get(k, "AXTitle") or get(k, "AXValue") or "").strip())]
    return []


def _of_these(item: str, names: list[str]) -> str | None:
    """The one of these names that is meant: the same, else the first that begins so, else the only one with these words."""
    want = plain(item)
    if exact := [n for n in names if n.strip().lower() == item.strip().lower()]:
        return exact[0]
    if not want:  # ("On", "Me": words that are left out elsewhere)
        return None
    same = [n for n in names if plain(n) == want] or [n for n in names if plain(n).startswith(want)][:1]
    within = [n for n in names if re.search(rf"(?<!\w){re.escape(want)}(?!\w)", plain(n))]
    return same[0] if same else within[0] if len(within) == 1 else None


def choose(item: str, where: str) -> None:
    """Take this one from a list that opens at a click (font, size, country). Its item is pressed by itself, whether it shows or not. A page that does not
    allow that gets a click where it shows. (In a list cut off by the edge of the screen the items move away under the pointer: "Master" took the
    "Doctorate" below it, in every one of four job forms, 2027-01-01.) Its letters are typed only into an open list too long to show it: on 2026-12-24
    "Huge", and later "Large", landed in the mail and took the place of a line."""
    D = S["D"]
    pid, spot = target().pid, S["find_spot"](where)
    if spot.box is not None and (field := date_field(where, tuple(spot.box))) is not None:
        return fill_date(field, item, spot.name)
    alike = lambda a, b: plain(a) == plain(b) if plain(b) else a.strip().lower() == b.strip().lower()  # ("On" is one of the words plain() leaves out)
    was = {(e.name, e.box) for e in D.snapshot().elements if alike(e.name or "", item)}
    soon(lambda: not menu_open(pid), 0.6)  # (one that still fades out is not the one that opens now)
    fading, button = set(_menu_windows(pid)), at_point(pid, spot.x, spot.y)
    above = button
    for _ in range(3):  # (the words on it, or the item it shows, may be a part of their own)
        if above is None or get(above, "AXRole") in ("AXPopUpButton", "AXMenuButton", "AXComboBox"):
            button = above if above is not None else button
            break
        above = get(above, "AXParent")

    def chosen() -> str:
        """What the list shows as chosen. "" when it does not tell (a button that is always called "Font")."""
        now = get(button, "AXValue") if button is not None else None
        return now.strip() if isinstance(now, str) else ""

    def refuse(names: list[str]) -> None:
        D.actuator.press_keys(["esc"])
        soon(lambda: not menu_open(pid), 0.6)
        raise LookupError(f"{where!r} has no {item!r}. It has: {', '.join(names[:30])}")
    if alike(chosen(), item):
        return
    is_it = lambda name: bool(re.search(rf"(?<!\w){re.escape(plain(name))}(?!\w)", plain(chosen()))) if plain(name) else alike(chosen(), name)
    D.actuator.click(spot.x, spot.y)
    end = time.monotonic() + 2.0
    while time.monotonic() < end:
        if menu := next((box for number, box in _menu_windows(pid).items() if number not in fading and box[3] > 12), None):
            if items := _menu_items(pid, menu):
                if (name := _of_these(item, [n for n, _ in items])) is None:
                    refuse([n for n, _ in items])
                e = next(e for n, e in items if n == name)
                if get(e, "AXEnabled") is False:
                    D.actuator.press_keys(["esc"])
                    raise LookupError(f"{name!r} is greyed out in {where!r} right now")
                if press(e) and soon(lambda: not menu_open(pid) or chosen() and is_it(name), 0.8):
                    if chosen() and soon(lambda: is_it(name), 0.6) is None:
                        raise LookupError(f"{item!r} could not be chosen in {where!r}: {chosen()!r} is chosen now")
                    return
            shown = _items_shown(pid, menu)
            names = list(dict.fromkeys([str(get(e, "AXTitle") or get(e, "AXValue") or "").strip() for k in children(button) for e in (children(k) or [k])
                                        if get(e, "AXRole") == "AXMenuItem"] if button is not None else [])) or [n for n, _ in shown]
            if not shown and time.monotonic() < end - 1.6:
                time.sleep(0.02)
                continue
            if (name := _of_these(item, names + [n for n, _ in shown])) is None and shown and len(names) >= len(shown):
                refuse([n for n in names if n])
            place = next((box for n, box in shown if n == name), None) if len(shown) >= len(names) else None  # (one that goes on beyond the screen scrolls away under the pointer)
            if place is not None:
                D.actuator.click(round(place[0] + min(place[2] / 2, 60)), round(place[1] + place[3] / 2))
            elif str(get(get(app_element(pid), "AXFocusedUIElement"), "AXRole") or "").startswith("AXMenu"):  # the keyboard is in the list
                D.actuator.type_text(name or item)  # macOS jumps to the item that begins so
                time.sleep(0.12)
                D.actuator.press_keys(["enter"])
            else:
                refuse([n for n in names if n])
            for _ in range(3):
                soon(lambda: is_it(name or item) or not menu_open(pid), 0.35)
                if place is None or is_it(name or item) or not menu_open(pid):
                    break
                D.actuator.click(round(place[0] + min(place[2] / 2, 60)), round(place[1] + place[3] / 2))  # (a click right after the list opened, near the first one, is taken for the end of that)
            if chosen() and soon(lambda: is_it(name or item), 0.3) is None:
                if menu_open(pid):
                    D.actuator.press_keys(["esc"])
                raise LookupError(f"{item!r} could not be chosen in {where!r}: {chosen()!r} is chosen now")
            return
        fits = [e for e in D.snapshot().elements if e.visible and e.enabled and alike(e.name or "", item) and (e.name, e.box) not in was]
        if fits:
            D.actuator.click(*fits[0].center)
            return
        time.sleep(0.03)
    raise LookupError(f"no list with {item!r} opened at {where!r}")


# ---------------------------------------------------------------- the Finder window in front

_KINDS = r"(?:folder|directory|file|video|movie|film|clip|recording|picture|photo|image|document|pdf|song|presentation|spreadsheet)"


def _file_name(e) -> tuple[str, str]:
    """(the name of the file this element of a Finder window shows, its address), or empty."""
    role, name, url, title, value, about = many(e, ["AXRole", "AXFilename", "AXURL", "AXTitle", "AXValue", "AXDescription"])
    address = str(url) if url is not None else ""
    if address.startswith("file:///.file/id="):  # the Finder gives a file's number, which "open" does not know: its path
        real = NSURL.URLWithString_(address).filePathURL()
        address = str(real.absoluteString()) if real is not None else ""
    if name or address.startswith("file:"):
        return str(name or "") or unquote(address.rstrip("/").rsplit("/", 1)[-1]), address
    words = value if role in ("AXTextField", "AXStaticText") else title or about if role in ("AXImage", "AXCell", "AXIcon") else None
    return (str(words), "") if isinstance(words, str) and 0 < len(words) < 200 else ("", "")


def finder_items(limit: float = 0.8) -> list[tuple[str, str, tuple[float, float, float, float]]]:
    """What the Finder window in front shows: (name, address, where)."""
    found, todo, end = {}, [ax_window()], time.monotonic() + limit
    finder_items.cut = False  # was there more than could be read?
    while todo and time.monotonic() < end and len(found) < 400:
        e = todo.pop(0)
        role = get(e, "AXRole")
        if role in ("AXToolbar", "AXMenuBar", "AXScrollBar", "AXButton", "AXPopUpButton", "AXMenuButton", "AXTabGroup"):
            continue
        if role == "AXOutline" and "sidebar" in str(get(e, "AXDescription") or get(e, "AXIdentifier") or "").lower():
            continue
        name, address = _file_name(e)
        if name and (box := frame(e)) and box[2] > 0 and (name not in found or address and not found[name][0]):
            found[name] = (address, box)
        rows = (get(e, "AXVisibleRows") or get(e, "AXVisibleChildren") or []) if role in ("AXOutline", "AXTable", "AXList", "AXBrowser") else []
        todo = [*rows, *children(e), *todo]  # file by file, and what can be seen first (a folder with 1000 files gave none in time)
    finder_items.cut = bool(todo)
    return [(name, *rest) for name, rest in found.items()]


def fitting(said: str, names: list[str]) -> list[str]:
    """The names meant by "concert": Concert.mp4, or what has all these words in it."""
    def easy(text: str) -> str:  # "My_holiday-video", "Résumé" (in two ways of writing it)
        letters = unicodedata.normalize("NFKD", text)
        return plain(re.sub(r"[_-]+", " ", "".join(c for c in letters if not unicodedata.combining(c))))
    want = easy(said).split()
    bare = {name: easy(re.sub(r"\.\w{1,5}$", "", name)).split() for name in names}
    same = [n for n in names if "".join(bare[n]) == "".join(want) or easy(n) == easy(said)]
    return same or [n for n in names if want and all(any(b == w or len(w) > 3 and b.startswith(w) for b in bare[n]) for w in want)]


def enter(said: str) -> None:
    """Open a folder or a file that the Finder window in front shows."""
    window = target()
    if window.app != "Finder":
        raise LookupError("no Finder window is in front")
    end, items = time.monotonic() + 1.5, []
    while True:  # (a folder opened just before may still be coming)
        items = finder_items()
        if any(address for _, address, _ in items):  # ("PNG image", "Today": the other columns)
            items = [item for item in items if item[1]]
        fits = fitting(said, [name for name, _, _ in items])
        if fits or time.monotonic() > end:
            break
        time.sleep(0.1)
    if not fits:
        shown = [name for name, address, _ in items if address] or [name for name, _, _ in items]
        raise LookupError(f"nothing called {said!r} in this Finder window; it shows: {', '.join(shown[:12]) or 'nothing'}" + (f" (only the first {len(shown)} of a long list were read)" if finder_items.cut else ""))
    if len(fits) > 1 and len({plain(f) for f in fits}) > 1:
        raise LookupError(f"{said!r} fits several here: {', '.join(fits[:6])}. Which one?")
    name, address, (x, y, w, h) = next(item for item in items if item[0] == fits[0])
    left, top, wide, high = window.box
    seen = left <= x + w / 2 <= left + wide and top <= y + h / 2 <= top + high - 8  # (a list has its rows below the edge too)
    if address.startswith("file:") and not (address.endswith("/") and seen):
        did = subprocess.run(["/usr/bin/open", unquote(address.removeprefix("file://").removeprefix("localhost"))], capture_output=True, text=True, timeout=10)
        if did.returncode:
            raise LookupError(f"{name!r} could not be opened: {' '.join(did.stderr.split())[:160]}")
        if address.endswith("/"):
            return
    else:
        S["D"].actuator.click(int(x + w / 2), int(y + h / 2), "left", True)
        if S["_until"](lambda: (now := S["D"].target()) is not None and (now.app != "Finder" or plain(now.title).startswith(plain(name))), 1.5) is None:
            raise LookupError(f"{name!r} did not open")
        if S["D"].target().app == "Finder":
            return
    S["_until"](lambda: (now := S["D"].target()) is not None and now.app != "Finder" and now.box[2] > 0, 6.0)  # its app comes to the front


def in_text(c: str) -> list | None:
    """The commands for a text, a list and the Finder that only Haiku writes, with the words in quotes."""
    Step, full = S["Step"], re.fullmatch
    quoted = r"[\"'“‘]([^\"“”]+)[\"'”’]"

    def one(label: str, run) -> list:
        return [Step(label, run, kind="mac")]
    if m := full(rf"select (?:the )?(?:({'|'.join(_NTH)}) )?{quoted}", c, re.I):
        return one(c, lambda: select_words(m.group(2), _NTH.get((m.group(1) or "first").lower(), 1)))
    if m := full(rf"select (?:the )?(?:paragraph|line) (\d+|last)|select (?:the )?({'|'.join(_NTH)}) (?:paragraph|line)", c, re.I):
        n = (m.group(1) or m.group(2)).lower()
        return one(c, lambda: select_paragraph(int(n) if n.isdigit() else _NTH[n], lines=not re.search("paragraph", c, re.I)))
    if m := full(rf"(underline|bold|italici[sz]e|italic) (?:every|each|all) {quoted}", c, re.I):
        return one(c, lambda: style_words(m.group(2), _STYLES[m.group(1).lower()]))
    if m := full(rf"choose {quoted[:-1]}[\"'”’] (?:in|from|for) (?:the )?[\"'“‘]?([^\"“”]+?)[\"'”’]?(?: (?:list|menu|dropdown|pop-?up))?", c, re.I):
        return one(c, lambda: choose(m.group(1), m.group(2)))
    if (m := full(rf"set (?:the )?(?:{quoted}|(#\d+)) to [\"'“‘]?(.+?)[\"'”’]?( ?%)?", c, re.I)) \
            and (full(_NUMBER_SET, m.group(3), re.I) or date_meant(m.group(3), ["month", "day", "year", "hour", "minute"]) or full(r"\d{1,4}[-/.]\d{1,2}[-/.]\d{1,4}(?:[ T]\d.*)?", m.group(3))):  # (30 February: it is told that there is none)
        return one(c, lambda: set_field(m.group(1) or m.group(2), m.group(3)))
    if m := full(rf"find (?:the )?(?:scene|moment|spot|place)(?: (?:where|with|of))? {quoted}", c, re.I):
        return one(c, lambda: find_scene(m.group(1)))
    if m := full(rf"enter {quoted}|enter (?:the )?(?!return\b|text\b|key\b|full ?screen\b)(.+?)(?: {_KINDS})?", c, re.I):
        if m.group(1) or S["_front_app"]() == "finder":
            return one(c, lambda: enter(m.group(1) or m.group(2)))
    return None


def _number(word: str) -> int:
    return int(word) if word.isdigit() else _N[word]


# ---------------------------------------------------------------- everyday words that had to wait for Haiku
#
# 230 everyday phrases tried on 2026-12-26: 122 waited 1 to 5 s for Haiku, and ten were done wrong ("play at double speed" searched YouTube for
# "at double speed", "open settings in Chrome" opened the Mac's, "close the last three tabs" looked for a tab called "last three").

FILM = {"rate": 1.0}  # the speed last set here: YouTube's own ten seconds are fifteen at 1.5x (tried 2026-12-26)
_COUNT = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split())} | {
    w: 10 * i for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)} | {"a": 1, "an": 1, "couple of": 2, "a couple of": 2, "a few": 3}
_TENS = "twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety"
_HOW_MANY = rf"(?:\d+(?:\.\d+)?|(?:{_TENS})[- ](?:one|two|three|four|five|six|seven|eight|nine)|" + "|".join(sorted(_COUNT, key=len, reverse=True)) + ")"
_LASTS = rf"(?:half an? (?:hour|minute)|(?:an|one|a) (?:hour|minute) and a half|{_HOW_MANY}(?: and a half)?[ -]?(?:hours?|hrs?|h|minutes?|mins?|m|seconds?|secs?|s)\b(?:(?:,? and|,)? {_HOW_MANY}[ -]?(?:hours?|hrs?|minutes?|mins?|seconds?|secs?)\b){{0,2}})"
_VIDEO = r"(?:it|this|that|(?:the |this |that |my )?(?:video|film|movie|clip|song|playback|podcast))"
_NOW = r"(?:,? (?:please|now|right now|again|for me|instead))*"
_RATES = {"half": 0.5, "normal": 1.0, "regular": 1.0, "standard": 1.0, "default": 1.0, "original": 1.0, "double": 2.0, "twice": 2.0, "one and a half": 1.5,
          "one point two five": 1.25, "one point seven five": 1.75, "one point five": 1.5}
_CHROME_ZOOMS = [25, 33, 50, 67, 75, 80, 90, 100, 110, 125, 150, 175, 200, 250, 300, 400, 500]


def how_many(word: str) -> float:
    """ "12", "twelve", "twenty-five", "a couple of" → the number."""
    word = word.strip().lower()
    if re.fullmatch(r"\d+(?:\.\d+)?", word):
        return float(word)
    if word in _COUNT:
        return _COUNT[word]
    return float(sum(_COUNT[w] for w in re.split(r"[- ]", word)))


def lasts(text: str) -> float:
    """ "an hour and a half", "2 minutes 30 seconds" → seconds."""
    text = text.strip().lower()
    if m := re.fullmatch(r"half an? (hour|minute)", text):
        return 1800.0 if m.group(1) == "hour" else 30.0
    if m := re.fullmatch(r"(?:an|one|a) (hour|minute) and a half", text):
        return 5400.0 if m.group(1) == "hour" else 90.0
    whole, units = 0.0, []
    for m in re.finditer(rf"({_HOW_MANY})( and a half)?[ -]?(h|m|s)", text):
        units.append(m.group(3))
        whole += (how_many(m.group(1)) + (0.5 if m.group(2) else 0)) * {"h": 3600, "m": 60, "s": 1}[m.group(3)]
    return whole if len(set(units)) == len(units) else 0.0  # ("5 minutes and 10 minutes" are two times, and no quarter of an hour)


def in_words(seconds: float) -> str:
    """90 → "1 minute 30 seconds"."""
    left, parts = int(round(seconds)), []
    for size, name in ((3600, "hour"), (60, "minute"), (1, "second")):
        n, left = divmod(left, size)
        if n:
            parts.append(f"{n} {name}{'s' if n > 1 else ''}")
    return " ".join(parts) or "0 seconds"


def on_youtube() -> bool:
    window = S["D"].target()
    return window is not None and window.app.lower() in S["BROWSER_APPS"] and S["site_of"](window.title or "") == "youtube"


def to_the_page() -> None:
    """The keyboard goes to the page itself, and not into its search box or the address bar."""
    S["D"].focus_target()
    if in_text_field() is False:
        return
    page = _find(ax_window(), lambda e: get(e, "AXRole") == "AXWebArea", 14)
    if page is not None:
        AXUIElementSetAttributeValue(page, "AXFocused", True)
    if not soon(lambda: in_text_field() is False, 0.5):
        raise LookupError("the keyboard is in a text field of the page")


def film_keys(*keys: list[str]) -> None:
    """Keys that YouTube knows."""
    to_the_page()
    for one in keys:
        S["D"].actuator.press_keys(one)


def film_speed(rate: float | None = None, by: int = 0) -> None:
    """The speed goes in quarters. A new one is counted from the slowest, because what it is now cannot be read."""
    if rate is not None:
        film_keys(*[["shift", ","]] * 15, *[["shift", "."]] * round((rate - 0.25) / 0.25))  # (15: some go up to 4x)
        FILM["rate"] = rate
    else:
        film_keys(*[["shift", "." if by > 0 else ","]] * abs(by))
        FILM["rate"] = max(0.25, min(2.0, FILM["rate"] + 0.25 * by))


def film_by(seconds: float) -> None:
    """Forward or back by so much. YouTube's keys go ten or five seconds of your time, so fifteen of the film at 1.5x."""
    fives = max(1, round(abs(seconds) / 5 / FILM["rate"]))
    if fives > 120:
        raise LookupError("that is a long way for the keys")
    ahead = seconds > 0
    film_keys(*[["l" if ahead else "j"]] * (fives // 2), *[["right" if ahead else "left"]] * (fives % 2))


def play_again() -> None:
    """After a pause it goes on; when it runs, or has ended, it begins anew."""
    if any(e.role == "button" and e.name and re.match(r"Play\b", e.name) for e in S["D"].snapshot(window=target()).elements):
        player("play")
    else:
        film_keys(["0"])


def film_to(seconds: float) -> None:
    """To a time of the film, by a click on its timeline."""
    S["D"].focus_target()
    slider, (left, top, wide, high), length = _film_slider()
    if seconds > length:
        raise Told(f"It is only {in_words(length)} long.")
    knob = next((box[2] / 2 for k in children(slider) if get(k, "AXRole") == "AXValueIndicator" and (box := frame(k))), 0.0) if target().app.lower() in _FILM_APPS else 0.0
    S["D"].actuator.click(round(left + knob + seconds / length * (wide - 2 * knob)), round(top + high / 2))


def _toggle(name: str):
    """The button whose name begins like this. A button that stays pressed is a check box to macOS."""
    pattern = re.compile(name, re.I)
    e = next((e for e in S["D"].snapshot(window=target()).elements if e.visible and e.role in ("button", "checkbox", "switch", "togglebutton") and e.name and pattern.match(e.name)), None)
    if e is None:
        raise LookupError("that button is not in view")
    return e


def captions(on: bool) -> None:
    e = _toggle(r"(?:subtitles|closed captions|captions)\b")
    if re.search("unavailable", e.name, re.I):
        raise Told("This video has no captions.")
    if e.checked is None:
        raise LookupError("the captions button does not say whether they are on")
    if e.checked != on:
        film_keys(["c"])


def like_video() -> None:
    e = _toggle(r"like this (?:video|short)")
    if e.checked:
        raise Told("You already like this video.")
    S["D"].actuator.click(*e.center)


def subscribe() -> None:
    try:
        S["D"].actuator.click(*_toggle(r"subscribe\b").center)
    except LookupError:
        if any(re.search(r"current setting is|\bunsubscribe\b|^subscribed\b", e.name or "", re.I) for e in S["D"].snapshot(window=target()).elements):
            raise Told("You are subscribed already.")
        raise


def close_last(n: int, first: bool = False) -> None:
    """The last n tabs of the window."""
    found = tabs()
    if n > len(found):
        raise Told(f"There are only {len(found)} tabs.")
    _close(found[:n] if first else found[-n:], found)


def close_all(name: str) -> None:
    """Every tab with this name."""
    found = tabs()
    want = [w for w in re.findall(r"\w+", name.lower()) if w not in _SMALL]
    doomed = [t for t in found if want and set(want) <= set(re.findall(r"\w+", t[0].lower()))]  # (whole words: "AI" stands in "Gmail" too)
    if not doomed:
        raise LookupError(f"no tab here is called {name!r}")
    _close(doomed, found)


def close_beside(right: bool) -> None:
    found = tabs()
    now = next((i for i, t in enumerate(found) if t[2]), None)
    if now is None:
        raise LookupError("this window has no tabs")
    doomed = found[now + 1:] if right else found[:now]
    if not doomed:
        raise Told(f"There are no tabs to the {'right' if right else 'left'}.")
    _close(doomed, found)


def zoom_to(percent: int) -> None:
    press_keys = S["D"].actuator.press_keys
    if percent not in _CHROME_ZOOMS or S["front_browser"]() == "Safari" and percent != 100:
        raise LookupError(f"there is no zoom of {percent} percent here")
    press_keys(["cmd", "0"])
    steps = _CHROME_ZOOMS.index(percent) - _CHROME_ZOOMS.index(100)
    for _ in range(abs(steps)):
        press_keys(["cmd", "=" if steps > 0 else "-"])


def copy_address() -> None:
    """The address of the page in front, without a visit to the address bar."""
    S["D"].snapshot(window=target())
    page = _find(ax_window(), lambda e: get(e, "AXRole") == "AXWebArea" and bool(get(e, "AXURL")), 14)
    if page is None:
        raise LookupError("this window does not tell its address")
    board = NSPasteboard.generalPasteboard()
    board.clearContents()
    board.setString_forType_(str(get(page, "AXURL")), NSPasteboardTypeString)


_PRIVATE_WINDOW = re.compile(r"\bprivate browsing\b|\bincognito\b|\binprivate\b", re.I)


def place_now() -> dict[str, str]:
    """Where you are, to come back to: a page's title and address, a document's file. Of any other window only the app, since a chat's
    or a mail's title says who wrote to you. Nothing of a private window."""
    window = target()
    if window is None:
        return {}
    found, browser = {"app": window.app or ""}, (window.app or "").lower() in S["BROWSER_APPS"]
    try:
        top = ax_window(window)
    except LookupError:  # (it tells nothing about itself: a browser's may be a private one)
        return {} if browser else found
    title = f"{window.title or ''} {get(top, 'AXTitle') or ''} {get(top, 'AXDescription') or ''}"
    if not browser:
        file = unquote(str(get(top, "AXDocument") or ""))
        return found | ({"file": re.sub(r"^file://(?:localhost)?", "", file).rstrip("/")} if file.startswith("file://") else {})
    if _PRIVATE_WINDOW.search(title):
        return {}
    if window.pid not in S["D"].web_tree_on:  # (a Chrome opened a moment ago shows its page only when asked to)
        S["D"].snapshot(window=window)
    look, seen = [top], 0
    while look and seen < 1500:  # (never into the page itself: that is what is large. Many tabs are a few hundred.)
        e, seen = look.pop(0), seen + 1
        role, url = many(e, ["AXRole", "AXURL"])
        if role == "AXWebArea":
            if url:
                return found | {"title": window.title or "", "url": str(url)}
        else:
            look += children(e)
    return found


def _no_field_yet() -> None:
    """What was typed into another field before is not the name that is asked for next."""
    if in_text_field() and not soon(lambda: not in_text_field(), 0.6):
        raise LookupError("the keyboard is in a text field")


def new_folder(name: str) -> None:
    S["D"].focus_target()
    _no_field_yet()
    S["D"].actuator.press_keys(["cmd", "shift", "n"])
    if not soon(lambda: in_text_field(), 2.0):
        raise LookupError("the new folder does not ask for its name")
    S["_type"](name, True).run()


def rename_file(name: str) -> None:
    S["D"].focus_target()
    _no_field_yet()
    S["D"].actuator.press_keys(["enter"])
    if not soon(lambda: in_text_field(), 1.0):
        raise LookupError("no file is selected")
    S["_type"](name, True).run()


def folder_with_these(name: str) -> None:
    """A new folder with what is selected in it: the Finder's own "New Folder with Selection". (When nothing is selected, no folder comes.)"""
    S["D"].focus_target()
    _no_field_yet()
    S["D"].actuator.press_keys(["cmd", "ctrl", "n"])
    if not soon(lambda: in_text_field(), 2.5):
        raise LookupError("the new folder does not ask for its name; is a file selected?")
    S["_type"](name, True).run()


_NOT_THE_NAME = re.compile(r"\b(?:but|except|instead|without (?:the|its|any|a|changing|opening|moving|touching)|so (?:that )?(?:i|it|we|you)|(?:keep|leave|keeping|leaving) (?:the|it|its|that)|after that|(?:and|then) (?:also|please|then))\b|"
                           r", (?:it['’]?s|i['’]?m|i|we|they|because|since|that['’]?s|so|which|not (?:in|on|here|the|this|that)|no|actually|sorry|wait)\b|\bno,? (?:actually|wait|sorry)\b|\bbecause\b")
_DESCRIBED = re.compile(r"^(?:something|anything|whatever|what|after|like|the (?:same|name|date|title|word|first|last)|today|tomorrow|my name|by|it|this|that|one)\b|\bdate\b")


def more_than_a_name(words: str) -> bool:
    """Does this say what to do besides ("Trips, then move my photos into it")? "Salt and Pepper" and "print and sign" are names."""
    if _NOT_THE_NAME.search(words) or re.search(r"[.!?;] (?:(?:now|then|and|please|also|just|next|after that)\b|(?:move|put|drag|drop|copy|place|throw|open|close|rename|delete)\b)", words, re.I):
        return True  # ("Taxes. Now move my receipts into it")
    if re.search(r"\band \w+ (?:it|this|that|them|these|those)\b|\b(?:and|then) (?:print|zip|compress|trash|empty|tag|mark|colou?r|sort|eject|restart|give|use|stop) \S|(?:,|\band) (?:the )?(?:next|other|second|rest)\b|\b(?:where|that) i (?:can|could|may)\b|"
                 r"\bwith (?:a )?(?:capital|small|big)\b|\b(?:in|all) (?:capitals?|caps|(?:capital|big|small) letters|upper ?case|lower ?case)\b|\b(?:upper|lower) ?case$|\bdot (?:pdf|docx?|jpe?g|png|xlsx?|pptx?|txt|mp[34]|mov|zip|csv|heic)\b|\b(?:dash|hyphen|underscore)\b", words):
        return True
    m = re.search(rf"(?:,|\band|\bthen),? (?:(?:and|then) )*({S['CLAUSE_VERBS']}|drop|throw|stick|place|one|another|a)(?: (\S.*))?$", words)
    return bool(m and (m.group(2) or m.group(1) in ("move", "put", "drag", "drop", "throw", "stick", "place", "copy") or S["_parse"](m.group(1))))  # ("... and move": you are still talking)


def has_the_words(words: str) -> bool:
    """Do these words stand in the text the keyboard is in?"""
    try:
        e = get(app_element(S["focused_pid"]()), "AXFocusedUIElement")
        for _ in range(4):
            if e is None:
                return False
            if get(e, "AXRole") in _FIELDS and isinstance(value := get(e, "AXValue"), str):
                return bool(_places(value, words))
            e = get(e, "AXEditableAncestor") or get(e, "AXParent")
    except Exception:
        pass
    return False


def swap_words(old: str, new: str, every: bool = False) -> None:
    """Write new where old stands, with a capital letter where the old one has it."""
    _, text = text_area(lambda text: bool(_places(text, old)))
    places = _places(text, old)
    if len(places) > 1 and not every:
        raise LookupError(f"{old!r} is there {len(places)} times")
    for n in range(len(places), 0, -1):  # from the last to the first: the places before it stay where they are
        was = text[slice(*places[n - 1])]
        select_words(old, n)
        S["_type"](new[:1].upper() + new[1:] if was[:1].isupper() and new[:1].islower() else new).run()
        if n > 1:
            time.sleep(0.05)


_SUM_WORDS = [(r"(?:multiplied by|times|into|x|×)", "*"), (r"(?:divided by|over|÷)", "/"), (r"(?:plus|added to)", "+"), (r"(?:minus|−)", "-"), (r"(?:to the power(?: of)?|\^)", "**"),
              (r"(?:percent|per cent|%) of", "/100*"), (r"squared", "**2"), (r"cubed", "**3")]


def work_out(low: str) -> str | None:
    """ "What's 15 percent of 240" → "36". None when it is no sum."""
    c = re.sub(r"^(?:(?:what(?:['’]?s| is)|calculate|compute|work out|how much is|tell me(?: what)?|solve)\b ?)+|\?+$|(?: (?:equals?|is))? ?\?*$", "", low.strip())
    c = re.sub(r"(?<=\d),(?=\d{3}\b)", "", c)
    if re.fullmatch(r"\s*(?:\d+(?:[-/]\d+){2,}|\d{3,}-\d{3,}|9/11|7/11|24/7|50/50)\s*", c):
        return None  # a date, a telephone number, a name
    root = bool(m := re.fullmatch(r"(?:the )?square root of (\d+(?:\.\d+)?)", c))
    c = m.group(1) if root else c
    for said, sign in _SUM_WORDS:
        c = re.sub(rf"(?<![a-z]){said}(?![a-z])", f" {sign} ", c)
    c = re.sub(rf"\b(?:{_TENS})[- ](?:one|two|three|four|five|six|seven|eight|nine)\b|\b(?:{'|'.join(w for w in _COUNT if len(w) > 2 and ' ' not in w)})\b", lambda m: f"{how_many(m.group()):g}", c)
    if not root and not re.fullmatch(r"\s*[-(]*\s*\d+(?:\.\d+)?(?:[\s()]*(?:\*\*|/100\*|[-+*/]|/100\s*\*)[\s(]*-?\d+(?:\.\d+)?[\s)]*)+", c) or len(c) > 80:
        return None
    if re.search(r"(?:/|\*\*)\s*\d+(?:\.\d+)?\s*/100\*", c):
        return None  # ("divided by 10 percent of 50": the percent come first)
    if not root and re.fullmatch(r"\s*\d+(?:[-/]\d+)+\s*", low):
        return None  # a date or a telephone number
    import ast

    def value(node):
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return node.value
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            return -value(node.operand)
        a, b = value(node.left), value(node.right)
        if isinstance(node.op, ast.Pow):
            if abs(b) > 64 or abs(a) > 1e6:
                raise ValueError
            return a ** b
        return {ast.Add: lambda: a + b, ast.Sub: lambda: a - b, ast.Mult: lambda: a * b, ast.Div: lambda: a / b}[type(node.op)]()
    try:
        got = float(c) ** 0.5 if root else value(ast.parse(re.sub(r"\s+", " ", c).strip(), mode="eval").body)
        if isinstance(got, complex) or got != got or abs(got) > 1e15:
            return None
    except ZeroDivisionError:
        return "Nothing can be divided by zero."
    except (ValueError, SyntaxError, KeyError, OverflowError, AttributeError):
        return None
    got = float(f"{got:.12g}")  # (0.1 + 0.2 is 0.3)
    if got == int(got):
        return f"{int(got):,}"
    places = max(4, 3 - math.floor(math.log10(abs(got))))  # (1 divided by 30,000 is not 0.0)
    return ("about " if round(got, places) != got else "") + f"{got:,.{places}f}".rstrip("0")


def clock_time(hour: str, minutes: str | None, half: str | None) -> float | None:
    """ "6", "30", "pm" → seconds from now, to the next time the clock shows it."""
    h, m = int(how_many(hour)), int(minutes or 0)
    half = (half or "").replace(".", "")
    if h > 23 or m > 59 or half and not 1 <= h <= 12:
        return None
    now = datetime.datetime.now()
    hours = [h % 12 + (12 if half == "pm" else 0)] if half else [h] if h > 12 or h == 0 else [h, (h + 12) % 24]
    ahead = [((x - now.hour) * 3600 + (m - now.minute) * 60 - now.second) % 86400 or 86400 for x in hours]
    return min(ahead)


def everyday(low: str, text: str) -> list | None:
    """The first look at a command, in small letters (and as written)."""
    Step, full = S["Step"], re.fullmatch
    low = low.rstrip("? ").strip()

    def one(label: str, run, kind: str = "mac", data: Any = None) -> list:
        return [Step(label, run, kind=kind, data=data)]

    def keys(*groups: list[str]) -> list:
        return [S["_press"](g) for g in groups]

    def site(url: str, label: str = "") -> list:
        return [Step(label or f"open {url}", lambda: S["_open"](url), kind="url", data=url)]

    def answer(words) -> list:
        return one("answer", lambda: S["ANSWER"].append(words() if callable(words) else words), "answer")

    def as_said(m, group: int) -> str:
        """This piece as it was written, with its capital letters."""
        shift = len(text.rstrip("?! .")) - len(low)
        return text.rstrip("?! .")[shift + m.start(group):shift + m.end(group)] if shift >= 0 else m.group(group)

    # -- a video
    if (m := full(rf"(?:(?:play|watch|run|set|put|make|change)(?: {_VIDEO})?(?: (?:at|in|on|to))? |(?:set |change |put |turn |make )?(?:the )?(?:playback |video |play )?speed (?:of {_VIDEO} )?(?:to |at )?)?(?:the )?"
                  rf"(\d(?:\.\d+)?|{'|'.join(_RATES)})(?: ?x\b| times)?(?: (?:the )?(?:normal )?(?:playback )?(?:speed|rate))?(?: (?:on|in|for) {_VIDEO})?{_NOW}", low)) \
            and re.search(r"speed|rate\b|\d ?x\b", low):  # ("play it 2 times" is no speed)
        rate = _RATES.get(m.group(1)) or float(m.group(1))
        if rate * 4 == int(rate * 4) and 0.25 <= rate <= 2 and on_youtube():
            return one(f"speed {rate:g}x", lambda: film_speed(rate), "media")
    if (m := full(rf"(?:play |make |put )?{_VIDEO}? ?(?:a (?:little |tiny )?(?:bit|little) )?(faster|slower)(?: (?:a (?:bit|little)|please))*|(speed|slow) (?:{_VIDEO} )?(?:up|down)(?: {_VIDEO})?(?: a (?:bit|little))?{_NOW}|"
                  rf"(increase|decrease|reduce|raise|lower) (?:the )?(?:playback |video )?speed(?: of {_VIDEO})?{_NOW}", low)) and on_youtube():
        up = (m.group(1) or m.group(2) or m.group(3)) in ("faster", "speed", "increase", "raise")
        return one("faster" if up else "slower", lambda: film_speed(by=1 if up else -1), "media")
    ahead, back = r"(?:ahead|forwards?|further)", r"(?:back(?:wards?)?)"
    if m := full(rf"(?:(?:skip|jump|go|move|seek|scrub)(?: {_VIDEO})?(?: ({ahead}|{back}))?|(fast[- ]?forward|forward|rewind)(?: {_VIDEO})?)(?: by| for)?(?: (?:the )?(?:next |last )?({_LASTS}|a (?:little )?(?:bit|little)(?: more)?))?(?: (?:of|in) {_VIDEO})?(?: ({ahead}|{back}))?{_NOW}", low):
        way, amount = m.group(1) or m.group(4) or m.group(2), m.group(3)
        if (amount or m.group(2) and m.group(2) != "forward" or way and low.startswith("skip")) and (amount or len(low.split()) < 6) and (way or low.startswith("skip")) and on_youtube():
            seconds = (lasts(amount) if amount and not amount.startswith(("a little", "a bit")) else 10.0) * (-1 if way and way.startswith(("back", "rewind")) else 1)
            if seconds:
                return one(f"{in_words(abs(seconds))} {'back' if seconds < 0 else 'ahead'}", lambda: film_by(seconds), "media")
    if (m := full(rf"(?:go|jump|skip|move|seek|take (?:me|it)|play {_VIDEO}|start {_VIDEO}|start|play)(?: back| forward| ahead)? (?:to|at|from) (?:the )?(?:(\d{{1,2}}):(\d\d)(?::(\d\d))?|({_LASTS})(?: mark| in)?|minute ({_HOW_MANY}))(?: (?:of|in) {_VIDEO})?{_NOW}", low)) and film_in_front():
        if m.group(1):
            a, b, c = int(m.group(1)), int(m.group(2)), m.group(3)
            seconds = float(a * 3600 + b * 60 + int(c) if c else a * 60 + b)
        else:
            seconds = lasts(m.group(4)) if m.group(4) else 60.0 * how_many(m.group(5))
        if seconds or not m.group(4):
            return one(f"to {int(seconds) // 60}:{int(seconds) % 60:02d}", lambda: film_to(seconds), "media")
    if m := full(rf"(?:go|jump|skip|move)(?: back| ahead| forward)? to (?:the )?(middle|half|halfway(?: point| mark)?|\d0 ?(?:%|percent))(?: (?:of|in) {_VIDEO})?{_NOW}", low):
        if re.search(r"video|film|movie|clip|percent|%", low) and on_youtube():
            tenth = m.group(1)[0] if m.group(1)[0].isdigit() else "5"
            return one(f"to {tenth}0 percent", lambda: film_keys([tenth]), "media")
    if full(rf"(?:restart|replay) {_VIDEO}|(?:play|start|watch|run) {_VIDEO} (?:over|(?:again )?(?:all over )?(?:from|at) the (?:start|beginning|top|very beginning))(?: again)?|(?:start|begin) (?:from the (?:start|beginning)|over)|"
            rf"(?:go |jump |skip )?(?:back )?to the (?:very )?(?:start|beginning)(?: of {_VIDEO})?", low) and on_youtube():
        return one("from the beginning", lambda: film_keys(["0"]), "media")
    if m := full(r"(?:(?:turn|switch|put) (on|off) |(enable|show|display|disable|hide|remove) |give me )?(?:the |some )?(?:captions?|subtitles?|closed captions?|cc)(?: (on|off))?(?: (?:please|now))?", low):
        word = m.group(1) or m.group(2) or m.group(3) or ("on" if low.startswith("give") else "")
        if word and on_youtube():
            on = word in ("on", "enable", "show", "display")
            return one(f"captions {'on' if on else 'off'}", lambda: captions(on), "media")
    if full(r"(?:(?:turn on|turn off|go to|enter|use|switch to|exit|leave|open|close) )?(?:the )?(?:theat(?:er|re)|cinema) (?:mode|view)", low) and on_youtube():
        return one("theater mode", lambda: film_keys(["t"]), "media")
    if full(rf"(?:(?:open|show|use|go to|turn on|switch to|close|exit) )?(?:the )?mini ?player|(?:minimi[sz]e|shrink) (?:the |this )?video", low) and on_youtube():
        return one("mini player", lambda: film_keys(["i"]), "media")
    if (m := full(r"(?:(?:play|go to|show(?: me)?|open) )?(?:the )?(next|previous|last) (?:short|reel)|(?:swipe|scroll) to the (next|previous) (?:short|reel|one|video)", low)) and S["front_browser"]():
        return keys(["down" if (m.group(1) or m.group(2)) == "next" else "up"])
    if full(r"(?:(?:play|go(?: back)? to|open) )?(?:the )?previous video", low) and on_youtube():
        return keys(["cmd", "["])
    if (m := full(r"(unmute|mute) (?:it|this|that)", low)) and on_youtube():
        return one(f"{m.group(1)} the video", lambda: player(m.group(1)), "media")
    if (m := full(r"(pause|play|resume|unpause) (?:it|this|that)(?: again)?", low)) and on_youtube():
        if m.group(1) == "play" and low.endswith("again"):
            return one("play it again", play_again, "media")
        button = "pause" if m.group(1) == "pause" else "play"
        return one(f"{button} the video", lambda: player(button), "media")
    if full(r"(?:give )?(?:this|the|that) video a (?:like|thumbs up)|like (?:this|the|that) video|(?:give it|leave|drop) a like", low) and on_youtube():
        return one("like the video", like_video, "media")
    if full(r"subscribe(?: to (?:this|the|that|his|her|their)(?: youtube)? channel)?", low) and on_youtube():
        return one("subscribe", subscribe, "media")
    if m := full(r"(?:open|go to|show(?: me)?|take me to)(?: up)? (?:the |my )?(youtube )?(shorts|subscriptions?|watch history|watch later(?: list| playlist)?|liked videos|playlists|home ?page)(?: (?:on|in|of) youtube)?", low):
        place = {"sho": "shorts", "sub": "feed/subscriptions", "wat": "feed/history" if "history" in m.group(2) else "playlist?list=WL", "lik": "playlist?list=LL", "pla": "feed/playlists", "hom": ""}[m.group(2)[:3]]
        if m.group(1) or "youtube" in low or on_youtube():
            return site(f"https://www.youtube.com/{place}")

    # -- tabs and the browser
    if full(r"clos(?:est|es|ed|e the|e this) (?:the |this )?tap|clos(?:est|es) (?:the |this )?tab|clothes (?:the|this) tab", low):  # ("Close this tab", as it is heard now and then)
        return keys(["cmd", "w"])
    if (m := full(rf"(?:close|delete|remove|shut)(?: down)? (?:the |my |these |those )?(last|first|final|leftmost|rightmost)?(?: open)? ?({_HOW_MANY})(?: (last|first))?(?: open)? tabs?", low)) and (m.group(1) or m.group(3)):
        n = int(how_many(m.group(2)))
        if 1 < n < 30:
            first = (m.group(1) or m.group(3)) in ("first", "leftmost")
            return one(f"close the {'first' if first else 'last'} {n} tabs", lambda: close_last(n, first), "tab")
    if full(r"close (?:every|all)(?: (?:of )?(?:the|my))? other (?:tabs?|ones?)|close (?:everything|all(?: (?:of )?(?:the|my))?(?: tabs)?|every(?: tab)?)(?: tabs?)? (?:but|except|besides|other than|apart from)(?: for)? (?:this|the current)(?: one| tab)?", low):
        return one("close the other tabs", lambda: close_tabs(others=True), "tab")
    if m := full(r"close (?:all |every )?(?:the |my )?tabs? (?:to|on) the (right|left)(?: side)?(?: of (?:this|it|this one|this tab))?", low):
        return one(f"close the tabs to the {m.group(1)}", lambda: close_beside(m.group(1) == "right"), "tab")
    if (m := full(r"close (?:all(?: of)?|every(?: single)?|both)(?: the| my| these| those)? (?!(?:open|of|other|the|my|tabs?|but|except|besides|apart|non|not|new|old|empty|blank|unused|inactive|duplicated?|recent|extra|left|right|remaining|background|single|loose|unnecessary|useless|chrome|browser|safari)\b|\d)(.+?) tabs?", low)) \
            and m.group(1) not in _COUNT and not re.search(r"\b(?:and|or|but|except|that|which|not)\b", m.group(1)):
        return one(f"close all {m.group(1)} tabs", lambda: close_all(m.group(1)), "tab")
    if full(r"(?:re-?open|restore|bring back|open|undo closing|get back) (?:the |that |my )?(?:last |recently |previously )*(?:closed )?tabs?(?: (?:that |which )?(?:i|you|we)(?: have|'ve)? (?:just |last |accidentally )*closed(?: just now)?)", low) \
            or full(r"(?:open|get back|show) (?:the |my )?(?:last closed|recently closed|previously closed) tab(?: again)?|undo (?:the )?(?:closed? tab|closing (?:the |that |this )?tab)", low):
        return keys(["cmd", "shift", "t"])
    browser = S["front_browser"]
    if (m := full(r"(?:set |make |change |put )?(?:the )?(?:page )?zoom(?: level)?(?: in| out)? (?:to |at )?(?:the )?(\d{2,3}) ?(?:%|percent)?", low)) and browser():
        return one(f"zoom {m.group(1)}", lambda: zoom_to(int(m.group(1))), "keys", ["cmd", "0"])
    if full(r"(?:reset|undo|clear) (?:the )?(?:page )?zoom(?: level)?|(?:normal|default|actual|original|regular) (?:zoom|page size)|(?:set |put |go back to |back to )(?:the )?(?:zoom )?(?:back )?(?:to )?(?:the )?(?:normal|default|actual|original) (?:zoom|size)|zoom (?:back )?to (?:normal|default)|actual size", low) and browser():
        return keys(["cmd", "0"])
    if full(r"copy (?:the |this )?(?:(?:page|web ?page|site|website|tab|video)(?:'s)? )?(?:url|web address|link|address)(?: (?:of|to|for) (?:the|this|that) (?:page|site|website|tab|video))?", low) and low not in ("copy link", "copy this link", "copy address", "copy the address", "copy this address") and browser():
        return one("copy the address", copy_address)
    if full(r"(?:(?:click|tap)(?: (?:in|on|into|inside))?|go to|select|focus(?: on)?) (?:the )?(?:address|url|browser) ?bar", low) and browser():
        return keys(["cmd", "l"])
    if full(r"(?:open|show)(?: me)?(?: up)? (?:the )?(?:inspect(?: element| elements| mode)?|developer tools|dev ?tools|inspector|(?:javascript )?console)|inspect(?: element| (?:this|the) page)", low) and (browser() or "Safari") != "Safari":
        return keys(["cmd", "alt", "i"])
    if full(r"(?:view|show|open|see)(?: me)? (?:the )?(?:page )?source(?: code)?(?: of (?:this|the) page)?", low) and (browser() or "Safari") != "Safari":
        return keys(["cmd", "alt", "u"])
    if full(r"stop (?:loading|the loading)(?: (?:this|the) page)?", low) and browser():
        return keys(["cmd", "."])
    if (m := full(r"(?:open|show|go to)(?: me)?(?: up)? (?:the |my )?(?:(google chrome|chrome|safari|firefox|brave|edge|browser)(?:['’]?s)? (?:settings|preferences)|(?:settings|preferences) (?:in|of|for|on) (?:the |my )?(google chrome|chrome|safari|firefox|brave|edge|browser))", low)):
        name = m.group(1) or m.group(2)
        first = [] if name == "browser" else S["_parse"](f"open {name}")
        if first is not None and (first or browser()):
            return [*first, *keys(["cmd", ","])]
    if full(r"(?:open|show|go to|manage)(?: me)?(?: up)? (?:the |my )?(?:chrome )?extensions(?: page)?", low) and browser() == "Google Chrome":
        return [*keys(["cmd", "t"]), S["_type"]("chrome://extensions", True)]  # (macOS opens no such address)
    if full(r"(?:clear|delete|erase|wipe) (?:all )?(?:the |my )?(?:browsing |browser |search |chrome |web )?(?:history|browsing data|cookies|cache)(?: and (?:cookies|cache|history))?", low) and (browser() or "Safari") != "Safari":
        return keys(["cmd", "shift", "backspace"])  # (it opens the question what to delete, no more)
    if full(r"(?:go|scroll|take me)(?: back)? all the way (up|down)", low):
        return keys(["cmd", low.rsplit(" ", 1)[1]])
    if (m := full(r"(?:find|search(?: for)?|look for|highlight) (?:the )?(?:words?|text|phrase|term) (.+?) (?:on|in) (?:the |this )?(?:page|document|file|site|text|website|article)|(?:find|look for|highlight) the (?:word|phrase) (.+)", low)) \
            and not re.search(r"^(?:that|which|with|for|of|in|about|from|saying|documents?|files?|games?|box|field)\b| and ", (m := full(r"(.*?\b(?:words?|text|phrase|term) )(.+?)(?: (?:on|in) (?:the |this )?(?:page|document|file|site|text|website|article))?", low)).group(2)):
        return [*keys(["cmd", "f"]), Step("wait", lambda: S["pause"](0.15), kind="wait"), S["_type"](as_said(m, 2).strip("\"'“”"), True)]
    if (m := full(r"(?:find|search(?: for)?|look for|show(?: me)?)(?: me)? (?:the |my |that |those |all (?:the )?)?(?:e-?mails?|mails?) (?:with|containing|mentioning|that has|that says|where it says) (?:(?:the |a )?(?:words?(?! documents?\b)|phrase|keywords?|number(?= \d)) |the |a |an )?([\w'’-]+(?: [\w'’-]+){0,3}?)(?: (?:now|quickly|thanks|real quick|right now))*", low)) \
            and (S["D"].target() is None or S["D"].target().app not in ("Mail", "Microsoft Outlook")) \
            and not re.search(r"\b(?:attach\w*|photos?|pictures?|images?|links?|files?|pdfs?|stars?|labels?|logos?|pages?|it|that|this|them|him|her|me|and|or|from|to|in|on|of|about|who|which|today|yesterday|subject|title|most|many|several|few|biggest|largest|i|he|she|we|they|you|"
                              r"his|their|your|its|my|our|name|sent|need|needs|wants?|wrote|got|no|new|unread|latest|newest|last|oldest|recent|other|same|wrong|right|again|something|anything|someone|somebody|two|three|for|word|words|phrase|priority|importance|important|flag\w*|dots?|tags?|repl(?:y|ies)|questions?|highest|lowest|longest|shortest|more|less|than|only|documents?|docs?|sheets?|spreadsheets?|videos?|screenshots?|excel|powerpoint|emojis?|signature|lines)\b", m.group(1)) \
            and not re.search(r"[a-z] [A-Z][\w'’-]* [a-z]", as_said(m, 1)):  # ("the tickets Anna bought")
        words = as_said(m, 1)  # "the mail with the train tickets": those two words, and not "the mail with"
        return site("https://mail.google.com/mail/#search/" + quote(words, safe=""), f"search the mail for {words!r}")
    if m := full(r"(?:search|look (?:in|through)|search (?:in|through)) (?:my |the )?(?:e-?mails?|mails?|inbox|gmail) (?:for|about) (.+)|(?:find|search(?: for)?|look for|show(?: me)?) (?:all )?(?:the |my |an? |any )?(?:e-?mails?|mails?) (from|about) (.+?)(?: real quick| for me| please| quickly)*", low):
        words = as_said(m, 1) if m.group(1) else (f"from:({as_said(m, 3)})" if m.group(2) == "from" else as_said(m, 3))
        plain = as_said(m, 1 if m.group(1) else 3).lower()
        clear = not (m.group(1) and re.search(r"^(?:the )?(?:ones?\b|something|anything|everything|unread|last|latest|newest|oldest|e-?mails?|mails?|messages?|attachments?)\b", plain)) and not re.search(r"\b(?:with|that|who|which|since|before|after|and|or|then)\b|[!?;]|\w{4,}\. |, (?:leave|keep|only|not|but|i|it)\b", plain) and not (m.group(2) == "from" and (
            len(plain.split()) > 3 or re.search(r"\babout\b|^(?:last|this|the|my|\d+|one|two|three|a|every\w*|some\w*|any\w*|all|both)\b|\b(?:today|yesterday|now|thanks|mon|tues|wednes|thurs|fri|satur|sun)(?:day)?\b|\b(?:january|february|march|april|may|june|july|august|september|october|november|december|christmas|easter|\d{4}|in|on|for)\b", plain)) or m.group(2) == "about" and re.search(r"\bfrom\b", plain))
        if clear and not full(r"(?:it|that|this|them|him|her|me|today|new|unread|anything|something)", plain) and (S["D"].target() is None or S["D"].target().app not in ("Mail", "Microsoft Outlook")):
            return site("https://mail.google.com/mail/#search/" + quote(words, safe=""), f"search the mail for {words!r}")
    this_mail = r"(?:it|this|that|(?:the|this|that) (?:e-?mail|mail|message|thread|conversation))"
    for said, names in ((rf"reply(?: (?:back )?to {this_mail})?", ["Reply"]), (rf"reply(?: to)? (?:all|everyone|everybody)(?: (?:in|on|of) {this_mail})?", ["Reply all", "Reply All"]), (rf"forward {this_mail}", ["Forward"]),
                        (rf"archive {this_mail}", ["Archive"]), (rf"mark {this_mail} (?:as )?unread", ["Mark as unread"]), (r"attach (?:a |some |the )?files?|add an? attachment", ["Attach files", "Attach"])):
        if full(said, low) and _MAILS.search(" ".join(S["in_front"]())):
            def push(names=names) -> None:
                if not S["_press_exact"](*names):
                    raise LookupError(f"no {names[0]} button is here")
            return one(names[0].lower(), push, "press", names[0])
    if browser() and full(r"(?:go to|open|focus(?: on)?|select|use) (?:the )?search ?(?:bar|box|field)", low):
        return S["_parse"]("click on the search box")
    if full(r"(?:clear|empty|erase) (?:the |this )?(?:search ?(?:bar|box|field)?|text ?(?:box|field)|input(?: field| box)?|field|box)", low) and in_search_field():
        return keys(["cmd", "a"], ["backspace"])
    if m := full(r"(?:what(?:['’]?s| is|s)(?: the)?|how(?:['’]?s| is|s)(?: the)?|show(?: me)?(?: the)?|check(?: the)?|tell me(?: the)?)(?: current)? weather(?: like| going to be(?: like)?| forecast)?((?: (?:outside|right now|now|today|tonight|tomorrow|this week|this weekend))*)(?: (?:in|at|for) (.+?))?((?: (?:right now|now|today|tonight|tomorrow|this week|this weekend))*)|"
                 r"(?:will|is) it (?:going to )?(?:rain|raining|be sunny|snow)(?: (?:today|tomorrow|tonight|now|outside))?", low):
        when = " ".join(w for w in re.findall(r"tonight|tomorrow|today|this weekend|this week", low))
        return site("https://www.google.com/search?q=" + quote_plus(f"weather {m.group(2) or ''} {when}".replace("  ", " ").strip()), "google the weather")
    if m := full(r"(?:(?:show|give|get|find)(?: me)? )?(?:the )?directions to (.+)|(?:show|give|get|find)(?: me)? (?:the )?(?:route|way) to (.+)", low):
        where = as_said(m, 1 if m.group(1) else 2)
        if not re.match(r"(?:it|this|that|there|here|them|him|her|do|make|use|go|say|get|install|bake|build|assemble|fix|write|open|find|create|cook|draw|play|learn|become|be)\b", where, re.I) \
                and not re.search(r"\b(?:from|by (?:car|train|bus|bike|bicycle|foot|plane|metro|taxi)|on foot|avoiding|without|via|and|in the (?:mail|e-?mail|message))\b", where, re.I) and (m.group(1) or re.match(r"the |[A-Z\d]", where)):
            return site("https://www.google.com/maps/dir/?api=1&destination=" + quote_plus(where), f"the way to {where}")

    # -- the system
    if full(r"(?:(?:turn|put|set)(?: the| my)? )?(?:volume|sound)(?: all the way)? (?:up )?(?:to )?(?:the )?(?:max|maximum|full|highest)|(?:full|max|maximum) (?:volume|sound)|(?:turn )?(?:the )?volume all the way up", low):
        return [Step("volume 100", lambda: S["_volume"](level=100))]
    if m := full(r"(un)?mute (?:the |my |this )?(?:sound|volume|mac|macbook|computer|laptop|audio|speakers?|system)", low):
        return [Step("unmute" if m.group(1) else "mute", lambda: S["_volume"](mute=not m.group(1)))]
    if m := full(r"(?:(?:turn|put|set|make|increase|decrease|bring)(?: the| my)? )?(?:screen )?brightness(?: all the way)? (?:up |down )?(?:to )?(?:the |its )?(max|maximum|full|highest|min|minimum|lowest)|(full|max|maximum|minimum) brightness", low):
        most = (m.group(1) or m.group(2)) in ("max", "maximum", "full", "highest")
        return one(f"brightness {100 if most else 5}", lambda: brightness(1.0 if most else 0.05), "system")
    if full(r"minimi[sz]e (?:everything|all(?: (?:of )?(?:the|my))?(?: windows| apps)?|every window)", low):
        return one("show the desktop", show_desktop, "desktop")
    if full(r"(?:go |switch )?(?:back )?to (?:the |my )?(?:previous|last) (?:app|application|window i was in)", low):
        return keys(["cmd", "tab"])
    if (m := full(r"(?:(?:make|create|start|add)(?: me)? (?:a |another )?(?:new |quick )?note|new note)(?: (?:in|on) (?:the )?(?:apple )?notes(?: app)?)?(?:(?: (?:that says|saying|with the text|which says)|:) (.+))?", low)) \
            and not (low.startswith("add") and not re.search(r"\bnotes\b", low)) \
            and not re.search(r"^(?:what|how|why|the|today|this|that|from|of|something|everything|all)\b|\bin (?:french|german|spanish|hindi|english|italian|bold|big letters|capitals?)\b|\band (?:remind|tell|then|send|set|also|open|add|make)\b", m.group(1) or ""):
        if first := S["_parse"]("open notes"):  # ("write a note saying …" is typed where they are)
            return [*first, *keys(["cmd", "n"]), *([Step("wait", lambda: S["pause"](0.3), kind="wait"), S["_type"](as_said(m, 1), False)] if m.group(1) else [])]
    if S["_front_app"]() == "finder":
        if full(r"(?:(?:create|make|add)(?: me)? )?(?:a )?new folder(?: here)?", low):
            return keys(["cmd", "shift", "n"])
        this = r"(?:(?:this|that|the selected|the) (?:file|one|document|pdf|picture|photo|folder)|this|it|these|those|them|(?:these|those|the selected) (?:files|ones|documents|pdfs|pictures|photos|folders|\w+ files))"
        makes = r"(?:(?:create|make|add)(?: me)?(?: a| another)?(?: new)?|(?:a )?new) (?:folder|directory)(?: here| please)*(?: (?:called|named|with the name)|(,? (?:and )?(?:call|name) it))"
        there = r"\b(?:in|on|inside|under|next to|with|using)\b"
        if (m := full(rf"{makes} (.+?)(?:,? (?:please|for me))*(?:[.,]|,? (?:and|then|after that))(?:,? (?:then|also|please|after that|just|and))* (?:move|put|drag|drop|place|throw|stick) {this} (?:in|into|inside)(?: (?:it|there|that|this|(?:the|that) (?:new )?(?:folder|one)))?(?:,? (?:please|for me)|, (?:thank you|thanks|okay)|(?<!until)(?<!for)(?<!right) now)*", low)) \
                and not re.search(there, m.group(2)) and not more_than_a_name(m.group(2)) and not (m.group(1) and _DESCRIBED.search(m.group(2))):
            name = as_said(m, 2).strip("\"'“”,")
            return one(f"new folder {name!r} with what is selected", lambda: folder_with_these(name))
        if (m := full(rf"{makes} (.+?)(?:,? (?:please|for me)|, (?:thank you|thanks|okay)|(?<!until)(?<!for)(?<!right) now)*", low)) and not re.search(rf"{there}|\b(?:move|put|drag|drop|copy|place) (?:this|that|it|these|those|them|the)\b", m.group(2)) \
                and not more_than_a_name(m.group(2)) and not (m.group(1) and _DESCRIBED.search(m.group(2))):
            name = as_said(m, 2).strip("\"'“”")
            return one(f"new folder {name!r}", lambda: new_folder(name))
        if (m := full(r"rename (?:(?:the|this|that) (?:file|folder|one)|it|this|that) (?:to|as) (.+?)(?:,? (?:but|and) (?:please )?(?:keep|leave) (?:the |its )?(?:\.?(?:pdf|docx?|jpe?g|png|xlsx?|pptx?|txt|mp[34]|mov|zip|csv|heic)|(?:file )?(?:extension|ending|type))"
                      r"(?: (?:part|bit|ending|extension))?(?: (?:at the end|as it is|the same|on it|there|like it is))*)?(?:,? (?:please|for me)|, (?:thank you|thanks|okay)|(?<!until)(?<!for)(?<!right) now)*", low)) and not more_than_a_name(m.group(1)) \
                and not re.search(r"^(?:something|anything|what|the|match|back|lower|upper|its|a|an|be)\b| to |\b(?:date|shorter|better|name|underscores?|spaces?|and then|and move|and open)\b", m.group(1)):
            name = as_said(m, 1).strip("\"'“”")
            return one(f"rename it {name!r}", lambda: rename_file(name))
        if full(r"(?:show|hide|see|toggle)(?: me)? (?:the |all )*hidden files(?: and folders)?", low):
            return keys(["cmd", "shift", "."])
    if S["_front_app"]() == "photo booth" and full(r"(?:take|click|snap|shoot|capture)(?: me)? (?:a |another |the |one more |my )?(?:photo|picture|pic|snap|selfie|photograph)(?: of (?:me|us))?", low):
        return one("take a photo", lambda: press_menu("take photo"), "menu", "Take Photo")
    if S["_front_app"]() != "calculator" and (sum_ := work_out(low)) is not None:
        return answer(sum_ if sum_.startswith("Nothing") else f"That's {sum_}.")

    # -- timers
    if m := full(rf"(?:(?:can you |please )*(?:set|start|create|make|give me|put|run|begin)(?: up| on| me)*(?: a| an| the| another)? )?(?:timer (?:for|of) ({_LASTS})|({_LASTS})[- ](?:timer|countdown))(?: (?:to|for|called|named) (.+))?", low):
        seconds, about = lasts(m.group(1) or m.group(2)), as_said(m, 3) if m.group(3) else ""
        if 1 <= seconds <= 8 * 3600:
            return one(f"timer {in_words(seconds)}", lambda: S["ANSWER"].append(S["set_timer"](seconds, about)), "answer", about)
    def other_day(words: str, first: bool = False) -> bool:
        """ "call mom tomorrow" at 5, or "stretch, and in 20 minutes …": more than one time from now."""
        return re.search(rf"\band (?:(?:then|also|please) )*(?:{S['CLAUSE_VERBS']})\b|\band (?:again )?(?:in|at) {_HOW_MANY}\b|\bin {_LASTS}(?: and\b|$)|\b(?:every|each|daily|weekly)\b", words, re.I) is not None or not first and _OTHER_DAY.search(words) is not None

    if (m := full(rf"(?:remind|tell|alert|ping|notify) me in ({_LASTS})(?:(?: time)? (?:to|that|about) (.+))?|remind me (?:to|that|about) (.+?) in ({_LASTS})(?: time)?", low)) \
            and not other_day(m.group(2) or m.group(3) or "", bool(m.group(1))) and not (low.startswith("tell") and re.search(r"^tell me in .+? about ", low)):
        seconds = lasts(m.group(1) or m.group(4))
        about = as_said(m, 2) if m.group(2) else as_said(m, 3) if m.group(3) else ""
        if 1 <= seconds <= 8 * 3600:
            return one(f"reminder in {in_words(seconds)}", lambda: S["ANSWER"].append(S["set_timer"](seconds, about, remind=True)), "answer", about)
    if (m := full(rf"wake me(?: up)? in ({_LASTS})(?: time)?", low)) and 1 <= lasts(m.group(1)) <= 8 * 3600:
        return one(f"timer {in_words(lasts(m.group(1)))}", lambda: S["ANSWER"].append(S["set_timer"](lasts(m.group(1)), "wake up")), "answer", "wake up")
    if (m := full(rf"remind me (?:every|each) ({_LASTS}|half (?:an )?hour|hour) (?:to|that|about) (.+)|remind me (?:to|that|about) (.+?) (?:every|each) ({_LASTS}|half (?:an )?hour|hour)", low)) \
            and not other_day(m.group(2) or m.group(3), bool(m.group(1))):
        said, about = m.group(1) or m.group(4), as_said(m, 2 if m.group(2) else 3)
        seconds = {"hour": 3600.0, "half hour": 1800.0, "half an hour": 1800.0}.get(said) or lasts(said)
        if 30 <= seconds <= 4 * 3600:
            return one(f"reminder every {in_words(seconds)}", lambda: S["ANSWER"].append(S["set_timer"](seconds, about, remind=True, every=True)), "answer", about)
    hour = r"(\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)(?:[:.](\d\d))?(?: ?o['’]?clock)? ?([ap]\.?m\.?)?"
    if (m := full(rf"remind me at {hour} (?:to|that|about) (?!(?:\d|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\b)(.+)|remind me (?:to|that|about) (.+?) at {hour}", low)) and not other_day(m.group(4) or m.group(5)):
        seconds = clock_time(m.group(1), m.group(2), m.group(3)) if m.group(1) else clock_time(m.group(6), m.group(7), m.group(8))
        about = as_said(m, 4) if m.group(4) else as_said(m, 5)
        if seconds and seconds <= 8 * 3600:
            return one("reminder", lambda: S["ANSWER"].append(S["set_timer"](seconds, about, remind=True, clock=True)), "answer", about)
    if (m := full(rf"(?:(?:set|make|put)(?: me)? (?:an? |the |my )?alarm (?:for|at)|wake me(?: up)? at) {hour}", low)) and (seconds := clock_time(*m.groups())) and seconds <= 8 * 3600:
        return one("alarm", lambda: S["ANSWER"].append(S["set_timer"](seconds, "wake up" if low.startswith("wake") else "", remind=True, clock=True)), "answer")
    if full(r"(?:how (?:much|long)(?: time)?(?: is| do i have|'s)?(?: left| remaining)?(?: (?:on|in|until|for|of))(?: the| my)? timer(?: (?:left|goes off|ends|is done))?|how much time (?:is )?left|(?:check|show(?: me)?) (?:the |my )?timers?)", low) and S["timers"]():
        return answer(lambda: S["time_left"]())
    if m := full(r"(?:cancel|stop|delete|remove|end|turn off|clear) ((?:the |my |all |that |this |of )*)(?:(timer|countdown)|(timers)|(reminder)|(reminders))", low):
        remind = bool(m.group(4) or m.group(5))
        there = S["timers"](remind)
        if there and (len(there) == 1 or m.group(3) or m.group(5) or "all" in m.group(1)):  # (which of two? is for Haiku)
            return answer(lambda: S["drop_timers"](remind))

    # -- a text
    if full(r"undo (?:the |my )?(?:last|previous) (?:thing|change|step|action|one|edit)|undo what (?:i|you) (?:just )?did", low):
        return keys(["cmd", "z"])
    if m := full(r"(?:go|jump|move|put|take)(?: the)?(?: cursor| caret)?(?: back)? to the (?:very )?(end|start|beginning|top|bottom)(?: of (?:the |this |my )?(?:text|document|doc|note|e-?mail|mail|message|file|page))?", low):
        if in_text_field():
            return keys(["cmd", "down" if m.group(1) in ("end", "bottom") else "up"])
    if (m := full(r"(quit|close) (?:the )?([\w ]{2,24}?)(?: app)?,? (?:and |then |and then )(?:re-?open(?: it| that)?|(?:open|start|launch) (?:it|that (?=again|back)))(?: ?(?:again|up|back up|right after(?:wards)?|afterwards|please))*(?:,? because .*|, it['’]?s .*)?", low)) \
            and (path := S["find_app"](m.group(2))) and (first := S["_parse"](f"{m.group(1)} {m.group(2)}")) and len(first) == 1 and first[0].label.startswith("quit"):
        stem = Path(path).stem

        def leave() -> None:
            if running(stem) is not None:  # (else it only has to be opened)
                first[0].run()

        def closed() -> None:
            if not soon(lambda: running(stem) is None, 8.0):
                raise Told(f"{stem} is still open. Is it asking something?")
        return [Step(first[0].label, leave, kind=first[0].kind, data=first[0].data), Step(f"wait until {stem} is closed", closed, kind="wait"),
                Step(f"open {stem}", lambda: S["_open_app"](path), opens_app=path, kind="open", data=stem)]  # (by its path: "open mail" is Gmail)
    if SWITCHED and (m := full(r"(?:and |then |now |ok |okay )*(?:(?:(?:turn|switch) )?(?:(?:it|that) )?(?:right )?(back on(?: again)?|on again)|(?:turn|switch) (?:it|that) on|(?:turn|switch) (back on|on again) (?:it|that))(?: now| please)*", low)):
        what = next(reversed(SWITCHED))
        if what != "wifi" and time.monotonic() - SWITCHED[what] < (900 if m.group(1) or m.group(2) else 60) and (on := S["_parse"](f"turn on {what}")):
            return on
        if "wifi" in SWITCHED and wifi_is_off():  # (nobody but this rule can do anything about it then)
            return S["_parse"]("turn on wifi")
    # -- off and on again. In one go: without wifi there is no Haiku to work out the second half
    because = r"(?:,? because .*|, (?:it|i|my|the|that)\b.*(?:\b(?:is|isn['’]?t|are|keeps?|does|doesn['’]?t|do|don['’]?t|won['’]?t|can['’]?t|has|hangs?|stuck|slow|lost|dropped|stopped|freezes|seems)\b|['’]s ).*)?"
    if m := full(rf"(?:turn|switch) (?:off (?:the |my )?([\w\- ]{{2,20}}?)|(?:the |my )?([\w\- ]{{2,20}}?) off)(?:,? (?:and then|and|then) |[.,] (?:and then |and |then )?)(?:(?:wait|after)(?: for)? (a (?:few |couple of )?(?:seconds?|moment|bit)|{_LASTS})[.,]? (?:and |then |and then )?)?"
                 rf"(?:(?:turn|switch) (?:it |them |that )?)?(?:(?:right |straight )?(?:back )?on(?: again)?|(?<=n )restart (?:it|them)){because}|(?:restart|power[- ]cycle) (?:the |my )?(wi-?fi|wi fi|bluetooth){because}", low):
        what, wait = m.group(1) or m.group(2) or m.group(4), m.group(3)
        seconds = 2.0 if not wait else 5.0 if wait.startswith("a ") and not re.search(r"\d|minute|hour", wait) else lasts(wait)
        off, on = S["_parse"](f"turn off {what}"), S["_parse"](f"turn on {what}")
        if off and on and len(off) == len(on) == 1 and off[0].label != on[0].label and not re.fullmatch(r"it|this|that|them", what) and 0 < seconds <= 120:
            return [*off, Step(f"wait {seconds:g}s", lambda: S["pause"](seconds), kind="wait"), *on]
    if m := full(r"(?:replace|change) (?:(all|every|each)(?: (?:of )?the)? )?(?:the (?:word|words|name) )?(.+?) (?:with|to|by|into)(?: the word)? (.+?)(?: (?:everywhere|please|in (?:the|this|my) (?:text|e-?mail|mail|message|note|document)))*", low):
        old, new = as_said(m, 2).strip("\"'“”"), as_said(m, 3).strip("\"'“”.,")
        if len(old.split()) <= 4 and len(new.split()) <= 6 and not re.match(r"(?:it|this|that|them|these|those|the|a|an|my|your|every(?:thing)?|all|its|font|colou?r|size|language|volume|brightness|\d+)\b", old, re.I) \
                and not _NO_WORD.search(new) and has_the_words(old):
            every = bool(m.group(1)) or low.endswith("everywhere")
            return one(f"{old!r} becomes {new!r}", lambda: swap_words(old, new, every))
    return None


_MAILS = re.compile(r"\b(?:gmail|mail|outlook|inbox)\b", re.I)
_OTHER_DAY = re.compile(r"\b(?:on the \w+|\d+(?:st|nd|rd|th)|tomorrow|tonight|today|next|morning|afternoon|evening|noon|midnight|weekend|week|month|(?:mon|tues|wednes|thurs|fri|satur|sun)days?|january|february|march|april|may|june|july|august|september|october|november|december)\b", re.I)
# What describes the new word instead of being it: "change Friday to today's date", "change happy to past tense", "replace happy with nothing".
_NO_WORD = re.compile(r"^(?:it|this|that|something|the|an?|his|her|its|my|your|their|our|what|whatever|those|one|another|more|less|be|sound|come|nothing|all|both|\d+ (?:days?|weeks?|times?))\b|"
                      r"\b(?:nothing|blank|bold|italics?|underlined?|date|time|name|tense|plural|singular|opposite|synonyms?|words?|wording|letters?|(?:upper|lower) ?case|capitals?|caps|emojis?|title|heading|first|last|but|below|above|french|german|"
                      r"english|spanish|hindi|italian)\b|\b(?:in|at|on) (?:the|bold|italics?|red|blue|green)\b|\band .+ (?:to|with|into)\b", re.I)


def parse(low: str, text: str) -> list | None:
    """One command, in small letters (and as written) → steps, or None when it is not one of these."""
    Step, full = S["Step"], re.fullmatch

    def one(label: str, run, kind: str = "mac", data: Any = None) -> list:
        return [Step(label, run, kind=kind, data=data)]

    def keys(*groups: list[str]) -> list:
        return [S["_press"](g) for g in groups]

    # -- words in a text, and the Finder's window
    text_name = r"(?:e-?mails?|mails?|text|document|doc|message|note|page|body|letter|draft)"
    if m := full(rf"(underline|bold|italici[sz]e|make|put|set|turn) (?:every|each|all)(?: single)?(?: (?:of )?the)?(?: (?:instance|occurrence|mention)s?(?: of)?)?(?: the)?(?: (?:words?|names?))? "
                 rf"(.+?)(?: (?:in|on|of|inside)(?: the| this| my| that)? {text_name})?(?: (?:to )?(bold|italics?|underlined|in bold|in italics))?(?: (?:in|on|of|inside)(?: the| this| my| that)? {text_name})?", low):
        style = _STYLES.get(m.group(3) or m.group(1))
        words = m.group(2)
        if style and len(words.split()) <= 4 and not re.search(r"\b(?:headings?|titles?|words?|lines?|paragraphs?|sentences?|links?|names?|numbers?|dates?|it|them|that|this|those|text|letters?|"
                                                               r"start|end|starts|begins|ends|with|other|second|first|last|important|key|"
                                                               r"one|verbs?|nouns?|adjectives?|adverbs?|pronouns?|questions?|answers?|mistakes?|typos?|errors?|bullets?|bullet points?|sections?|rows?|columns?|cells?|keywords?|"
                                                               r"caps|capitals?|prices?|cit(?:y|ies)|countr(?:y|ies)|person|people|places?|compan(?:y|ies)|deadlines?|quotes?|urls?|subheadings?|headlines?|and|or|please|again|now|twice|here|there|you)\b", words):
            return one(f"{'underline' if style == 'u' else 'bold' if style == 'b' else 'italic'} every {words!r}", lambda: style_words(words, style))
    if (m := full(rf"(?:go (?:in|in ?to|to|inside)|get into|enter|open(?: up)?|play|show(?: me)?)(?! (?:me )?(?:(?:the|my|that|this) )?(?:the|my|that|this|me|every|each|another|both|all|top|bottom|left|right|\d+(?:st|nd|rd|th)|(?:new|old|bigg|small|lat|long|short)est|selected|highlighted|full ?screen) {_KINDS}\b)(?: the| my| that| this)? (.+?) {_KINDS}(?: (?:there|here|in (?:it|there|here|(?:this|that) folder)))?", low)) \
            and S["_front_app"]() == "finder" and not re.search(r"\b(?:new|first|second|third|fourth|fifth|last|next|previous|other|same|a|an|any|some|downloads?|desktop|documents|applications|"
                                                                r"home|trash|movies|pictures|music|parent|enclosing|on|from|in|and)\b", m.group(1)):
        return one(f"open {m.group(1)!r} from this window", lambda: enter(m.group(1)))

    # -- desktops
    desk = r"(?:desktop|space|workspace)"
    if m := full(rf"(?:(?:go|move|swipe|switch|slide|change|take me)(?: over)?(?: to)?(?: the)? |the )?(next|previous|prev|other|right|left) {desk}|"
                 rf"(?:go |move |switch |swipe )?(?:one |a )?{desk}(?: to the)? (left|right|forward|back)|"
                 rf"(?:go|move|swipe|slide)(?: one| a)? {desk}s?(?: to the| over to the)? (left|right)|"
                 rf"(?:switch|change|swap)(?: the)? {desk}s?|(?:go )?back(?: to)?(?: the)? (?:previous|last|other) {desk}", low):
        word = next((g for g in m.groups() if g), None)
        by = -1 if word in ("previous", "prev", "left", "back") or low.startswith(("back", "go back")) else 1

        def change(by=by, free=word in (None, "other")) -> None:
            ids, now = desktops()
            to_desktop(by=-1 if free and now == len(ids) - 1 else by)  # "switch desktop" on the last one goes back
        return one(f"desktop to the {'right' if by > 0 else 'left'}", change, "desktop")
    if m := full(r"swipe(?: (?:to the|to))? (left|right)", low):  # fingers go left, the desktop on the right comes
        return one(f"swipe {m.group(1)}", lambda by=1 if m.group(1) == "left" else -1: to_desktop(by=by), "desktop")
    if m := full(rf"(?:(?:go|switch|move|change|take me|jump)(?: over)?(?: back)? to |open |show )?(?:the )?{desk} (?:number )?{_NUM}|"
                 rf"(?:(?:go|switch|move|change|take me|jump)(?: over)?(?: back)? to |open |show )(?:the )?{_NUM} {desk}", low):
        n = _number(m.group(1) or m.group(2))
        return one(f"desktop {n if n > 0 else 'last'}", lambda n=n: to_desktop(n=n if n > 0 else len(desktops()[0])), "desktop")
    if full(rf"(?:make|create|add|open|start)(?: me)?(?: up)? (?:a |another |one more )?(?:new |fresh |empty )?{desk}|new {desk}", low):
        return one("new desktop", new_desktop, "desktop")
    if m := full(rf"(?:move|send|take|put|bring) {_WIN} (?:to|on|onto|over to) (?:the |another |an? )?(next|previous|other|new|right|left)?\s*{desk}(?: to the (left|right)|"
                 rf" on the (left|right))?", low):
        word = m.group(1) or m.group(2) or m.group(3)
        if word is None and not re.search(r"\b(?:window|app|screen)\b|\b(?:another|an?) ", low):
            return None  # "move this to the desktop": a file, more likely; Claude sees what is there
        by = -1 if word in ("previous", "left") else 1

        def carry(by=by, free=word in (None, "other")) -> None:
            ids, now = desktops()
            move_to_desktop(-1 if free and now == len(ids) - 1 else by)
        return one(f"take the window one desktop {'right' if by > 0 else 'left'}", carry, "window")
    if full(r"(?:show|go to|reveal|see)(?: me)? (?:the |my )?desktop|hide (?:all|everything)(?: the)?(?: windows)?|clear the screen", low):
        return one("show the desktop", show_desktop, "desktop")
    if full(r"(?:open |show |start )?mission control|show(?: me)? (?:all|every)(?: of)?(?: the| my)?(?: open)? (?:windows|desktops|spaces)|swipe up", low):
        return one("Mission Control", mission_control, "desktop")
    if full(r"(?:close|exit|leave|hide|stop|quit) (?:the )?(?:mission control|overview)|(?:bring|show|get)(?: me)?(?: back)? (?:all )?(?:the |my )?windows(?: back| again)|swipe back", low):
        return one("back to the windows", lambda: to_view(""), "desktop")
    if full(r"(?:show(?: me)? )?(?:all )?(?:the )?windows of this app|app expos[eé]|show(?: me)? this app'?s windows|swipe down", low):
        return one("this app's windows", app_windows, "desktop")

    # -- windows
    if full(rf"minimi[sz]e(?: {_WIN})?", low):
        return one("minimize the window", minimize, "window")
    if full(rf"(?:un-?minimi[sz]e|restore|bring back)(?: {_WIN})?|bring {_WIN} back(?: up)?", low):
        return one("bring the window back", unminimize, "window")
    if full(rf"(?:maximi[sz]e|fill the screen with|expand)(?: {_WIN})?|make {_WIN} (?:as )?(?:big as possible|fill the screen|fill)", low):
        return one("window over the whole screen", lambda: place("full"), "window")
    if m := full(rf"(?:enter |go |make {_WIN} |go to |go into |turn on )?full ?screen(?: mode)?(?: {_WIN})?|(?:put )?{_WIN} (?:in |into )?full ?screen", low):
        return one("full screen", lambda: full_screen(True), "window")
    if full(r"(?:exit|leave|close|stop|end|get out of|quit|turn off)(?: from)?(?: the)? full ?screen(?: mode)?", low):
        return one("leave full screen", lambda: full_screen(False), "window")
    sides = "|".join(sorted(map(re.escape, _SIDES), key=len, reverse=True))
    if m := full(rf"(?:move|put|snap|place|send|tile|dock|push|drag|resize) {_WIN} (?:to |on |in |into |onto |at )*(?:the )?({sides})"
                 rf"(?: (?:half|side|part))?(?: of (?:the |my )?screen)?", low):
        where = _SIDES[m.group(1)]
        return one(f"window {where}", lambda: place(where), "window")
    if m := full(rf"(?:snap|tile)(?: (?:to |on )?(?:the )?)({sides})", low):
        where = _SIDES[m.group(1)]
        return one(f"window {where}", lambda: place(where), "window")
    if full(rf"cent(?:er|re) {_WIN}", low) and (re.search(r"window|app|screen", low) or not in_text_field()):  # ("center this", in a text, is about the text)
        return one("window center", lambda: place("center"), "window")
    if m := full(rf"make (?:the |this |my )?(?:window|it) (?:a (?:little|bit|little bit) )?(bigger|larger|wider|smaller)|(shrink|enlarge) (?:the |this )?window", low):
        if low.startswith("make it"):
            return None  # it may be a text or a drawing
        where = "smaller" if (m.group(1) or m.group(2)) in ("smaller", "shrink") else "bigger"
        return one(f"window {where}", lambda: place(where), "window")
    if m := (full(r"(?:put |move |place |open |show )?(.+?) (?:to |on )?(?:the )?left(?: side| half)? and (.+?) (?:to |on )?(?:the )?right(?: side| half)?", low)
             or full(r"(?:put |move |place |open |show )?(.+?) and (.+?) side by side", low)):
        a, b = m.group(1).strip(), m.group(2).strip()
        if S["find_app"](a) and S["find_app"](b):
            return one(f"{a} left, {b} right", lambda: side_by_side(a, b), "window")
    if full(r"(?:next|other|switch|cycle)(?: the)? windows?|(?:go to|switch to|show) (?:the |my )?(?:next|other) window", low):
        return keys(["cmd", "`"])

    # -- tabs
    if full(r"(?:reopen|restore|bring back|undo close)(?: the| my| that)?(?: last| closed| last closed)?(?: closed)? tab", low):
        return keys(["cmd", "shift", "t"])
    if full(r"close (?:all )?(?:the |my )?(?:other|others|rest of the) tabs|close (?:all|every) tabs? (?:but|except) this(?: one)?|close all other tabs", low):
        return one("close the other tabs", lambda: close_tabs(others=True), "tab")
    if m := full(rf"close (?:the |my )?(?:tab (?:number )?{_NUM}|{_NUM} tab)", low):
        n = _number(m.group(1) or m.group(2))
        return one(f"close tab {n if n > 0 else 'last'}", lambda n=n: close_tabs(number=n), "tab")
    if m := full(r"close (?:the |my )?(.+?) tabs?", low):
        name = m.group(1)
        if re.match(r"(?:all|every|each|both|previous|recent|latest|other|unused|old|duplicate|empty)\b|(?:\d+|two|three|four|five|six|seven|eight|nine|ten)\b", name) or re.search(r"\b(?:and|but|except)\b", name):
            return None  # several, or not one by its name: Haiku looks which
        if name not in {"current", "this", "that", "new"}:
            return one(f"close the {name} tab", lambda: close_tabs(name=name), "tab")
    if m := full(r"(?:(?:go|switch|move|change)(?: back)? to |show |open )?(?:the )?(next|previous|prev|other) tab|(last) tab|(?:switch|change)(?: the)? tabs?", low):
        by = -1 if m.group(1) in ("previous", "prev") or m.group(2) else 1
        return one("next tab" if by > 0 else "previous tab", lambda: step_tab(by), "tab")
    if m := full(r"(?:go(?: back)? to|switch(?: back)? to|show(?: me)?|open|select|back to|find) (?:the |my )?(.+?) tab", low):
        name = m.group(1)
        if name not in {"new", "a new", "next", "previous", "other", "another", "last"} and name not in _N and not re.search(r"[.;!?]|\band (?:then )?(?:close|open|go|switch|show)\b", name):
            return one(f"the {name} tab", lambda: to_tab(name), "tab")
    if m := full(r"(?:go to|switch to|open|show|select) (?:the )?last tab", low):
        return one("the last tab", lambda: press(tabs()[-1][1]), "tab")

    # -- apps
    if full(r"(?:quit|exit|close down) (?:this|the|this one|the current)(?: app| application| program)?", low):
        return one("quit this app", lambda: quit_app(None), "quit")
    if full(r"(?:close|end|stop|kill) (?:this|the|that|the current)(?: whole)? (?:app|application|program)", low) \
            and S["_front_app"]() not in {*S["BROWSER_APPS"], "finder", "terminal", ""}:
        return one("quit this app", lambda: quit_app(None), "quit")
    if m := full(r"(?:quit|exit|close) (?:the |my |all (?:the |my )?)?finder(?: (windows?))?", low):
        return one("close the Finder window" if m.group(1) == "window" else "close the Finder's windows", lambda: close_finder(m.group(1) == "window"), "window")
    if m := full(r"(?:quit|exit|close) (?:the |my )?(.+?)(?: app| application)?", low):
        name = m.group(1)
        if (path := S["find_app"](name)) and (low.startswith(("quit", "exit")) or low.endswith((" app", " application"))
                                              or name not in S["SITES"]) and not name.endswith(("tab", "window")):
            stem = Path(path).stem
            if low.startswith("close") and (stem.lower() in S["BROWSER_APPS"] or stem == "Finder"):
                return None  # all its tabs would go: Haiku asks what you mean
            return one(f"quit {stem}", lambda: quit_app(stem), "quit")
    if full(r"hide (?:this|it|the app|this app|the window|this window|this one)", low):
        return one("hide this app", lambda: hide_app(None), "window")
    if full(r"hide (?:all )?(?:the )?(?:other|others)(?: apps| windows| applications)?|hide everything else", low):
        return keys(["cmd", "alt", "h"])
    if (m := full(r"hide (?:the |my )?(.+?)(?: app| window)?", low)) and S["find_app"](m.group(1)):
        stem = Path(S["find_app"](m.group(1))).stem
        return one(f"hide {stem}", lambda: hide_app(stem), "window")
    if full(r"(?:go |switch )?back to (?:the |my )?(?:last|previous|other) app|(?:last|previous) app|switch(?: the)? apps?", low):
        return keys(["cmd", "tab"])

    # -- folders and settings
    names = "|".join(FOLDERS)
    if m := full(rf"(?:open|show|go to)(?: me)?(?: up)? (?:the |my )?({names})(?: (?:folder|directory))?(?: in (?:the )?finder)?", low):
        if m.group(1) not in {"music", "desktop"} or re.search(r"folder|directory|finder", low):
            return one(f"open {m.group(1)}", lambda n=m.group(1): _folder(n), "place")
    names = "|".join(sorted(map(re.escape, PANES), key=len, reverse=True))
    if m := full(rf"(?:open|show|go to)(?: me)?(?: up)? (?:the |my )?({names}) (?:settings?|preferences|pane|options)|"
                 rf"(?:open|show|go to) (?:the )?settings? (?:for |of )(?:the )?({names})", low):
        name = m.group(1) or m.group(2)
        return one(f"{name} settings", lambda: _settings(name), "place")

    # -- the system
    if m := full(r"(?:(?:set|put|turn|change) )?(?:the |my )?(?:screen )?brightness (?:to |at |up to |down to )?(\d{1,3})(?: ?%| percent)?", low):
        level = int(m.group(1))
        return one(f"brightness {level}", lambda: brightness(level / 100), "system")
    if m := full(r"(?:turn |set |make |increase |raise )?(?:the |my )?(?:screen |display )?(?:brightness |the brightness )?(up|higher|brighter|down|lower|dimmer|darker)"
                 r"(?: (?:the )?(?:screen )?brightness)?|(increase|raise|decrease|reduce|lower|dim)(?: the| my)?(?: screen)?(?: brightness| screen)", low):
        if re.search(r"bright|dim|darker|screen|display", low):
            up = (m.group(1) or m.group(2)) in ("up", "higher", "brighter", "increase", "raise")
            return one(f"brightness {'up' if up else 'down'}", lambda: brightness(by=0.15 if up else -0.15), "system")
    if m := full(r"(?:turn |switch |set |go |change )?(?:to |the |on |off )?(dark|light) (?:mode|theme|appearance)(?: (on|off))?", low):
        off = m.group(2) == "off" or low.startswith(("turn off", "switch off")) or " off " in f" {low} "
        dark = (m.group(1) == "dark") != off
        return one(f"{'dark' if dark else 'light'} mode", lambda: dark_mode(dark), "system")
    if m := full(r"(?:turn|switch) (?:back )?(on|off) (?:the |my )?(wi-?fi|wi fi|bluetooth)(?: (?:back|again|now))*|(?:turn |switch )?(?:the |my )?(wi-?fi|wi fi|bluetooth) (?:right )?(?:back )?(on|off)(?: again| now)*", low):
        on = (m.group(1) or m.group(4)) == "on"
        run = bluetooth if (m.group(2) or m.group(3)) == "bluetooth" else wifi
        return one(f"{run.__name__} {'on' if on else 'off'}", lambda: run(on), "system")
    if full(r"lock (?:the |my |this )?(?:screen|mac|computer|laptop|macbook)|lock it", low):
        return keys(["cmd", "ctrl", "q"])
    if full(r"(?:put )?(?:the |my |this )?(?:mac|computer|laptop|macbook) to sleep|(?:go to )?sleep (?:the |my )?(?:mac|computer|laptop|macbook)", low):
        return one("sleep", lambda: subprocess.run(["pmset", "sleepnow"], capture_output=True), "system")
    if m := full(r"(?:take|make|grab|get|capture)(?: me)? (?:a |another )?(?:screen ?shot|screen ?capture|picture of (?:the |my )?screen)"
                 r"(?: of (?:the |this |my )?(window|app|area|part|selection|screen|whole screen|entire screen|full screen))?(?: (?:and |to )(?:copy(?: it)?|(?:the |my )?clipboard))?|"
                 r"screen ?shot(?: this| this window| the screen)?", low):
        what = "window" if (m.group(1) or "") in ("window", "app") or low.endswith("this window") else "area" if (m.group(1) or "") in ("area", "part", "selection") else "screen"
        copy = bool(re.search(r"copy|clipboard", low))
        return one(f"screenshot of the {what}", lambda: screenshot(what, copy), "system")
    for wanted, answer in (
        (r"(?:what(?:'s| is)?(?: the)? time(?: is it)?(?: now)?|what time is it(?: now)?|tell me the time)", lambda: f"It's {datetime.datetime.now():%-I:%M %p}."),
        (r"(?:what(?:'s| is)?(?: the| today'?s)? date(?: today)?|what day is (?:it|today)(?: today)?|what(?:'s| is) today(?:'s date)?)",
         lambda: f"It's {datetime.datetime.now():%A, %B %-d}."),
        (r"(?:(?:how much|what(?:'s| is)(?: the| my)?|how(?:'s| is)(?: the| my)?|check(?: the| my)?|show(?: me)?(?: the| my)?) )?battery(?: level| percentage| life| status)?"
         r"(?: (?:do i have|is left|have i got|left|do i have left|is there))*", battery),
        (r"(?:which|what) desktop (?:is this|am i on)|how many desktops(?: (?:do i have|are there))?",
         lambda: "Desktop {} of {}.".format(desktops()[1] + 1, len(desktops()[0]))),
    ):
        if full(wanted, low.rstrip("?")):
            return one("answer", lambda answer=answer: S["ANSWER"].append(answer()), "answer")

    # -- what is playing
    if full(r"(?:play |go to )?(?:the )?next (?:song|track)|skip (?:this |the )?(?:song|track)|next (?:one )?song", low):
        return one("next track", lambda: media_key(17), "media")
    if full(r"(?:play |go to )?(?:the )?(?:previous|last) (?:song|track)|go back (?:a|one) (?:song|track)", low):
        return one("previous track", lambda: media_key(18), "media")
    if full(r"play (?:the |this |that )(?:song|video|track|one) again", low) and film_in_front():
        return S["_parse"]("play it again")
    if m := full(r"(play|pause|stop|resume|continue|unpause) (?:the |this |my |that )?(music|song|track|spotify|podcast|audio)(?: again)?", low):
        return one("play / pause", lambda: media_key(16), "media")
    if m := full(r"(play|pause|stop|resume|continue|unpause|mute|unmute) (?:the |this |that )?video(?: again)?", low):
        button = {"stop": "pause", "resume": "play", "continue": "play", "unpause": "play"}.get(m.group(1), m.group(1))
        return one(f"{button} the video", lambda: player(button), "media")
    if full(r"(?:(?:make |put |play )?(?:the |this )?video (?:in |on )?full ?screen|full ?screen (?:the |this )?video)", low):
        return one("video full screen", lambda: player("full"), "media")
    if (m := full(FILM_SPOT.pattern + r" (.+?)(?:,? and (?:then )?(?:pause|stop|freeze|hold)(?: it| the video| the film)?(?: right)?(?: there| here| then)?)?", low)) \
            and film_in_front() and _in_the_film(*m.groups()):
        return one(f"find {m.group(4)!r} in the film", lambda: find_scene(m.group(4)), "media")
    if full(r"(?:pause|stop|freeze|hold)(?: it| this| that| the video| the film)? (?:right )?(?:there|here)", low) and film_in_front():
        return one("pause the film", pause_film, "media")
    if full(r"(?:play |go to |skip to )?(?:the )?next video", low):
        return one("next video", lambda: player("next"), "media")

    # -- text
    table = {
        r"cut(?: that| this| it| out)?": [["cmd", "x"]], r"copy(?: this| it| the selection)": [["cmd", "c"]], r"paste(?: that| this| here| it here)": [["cmd", "v"]],
        r"undo(?: that| this| it)": [["cmd", "z"]], r"redo(?: that| this| it)": [["cmd", "shift", "z"]],
        r"(?:delete|remove|erase) (?:the )?(?:last|previous) word": [["alt", "backspace"]],
        r"(?:delete|remove|erase|clear) (?:this|the|that|the whole|the last) line": [["cmd", "right"], ["cmd", "shift", "left"], ["backspace"]],
        r"(?:delete|clear|erase) (?:everything|all(?: of it| the text| text)?)": None,
        r"(?:new|next) line|line break|go to (?:a |the )?(?:new|next) line": [["shift", "enter"]], r"new paragraph": [["shift", "enter"], ["shift", "enter"]],
        r"(?:go|jump|move) to (?:the )?(?:start|beginning) of (?:the |this )?line": [["cmd", "left"]],
        r"(?:go|jump|move) to (?:the )?end of (?:the |this )?line": [["cmd", "right"]],
        r"select (?:this|the|the whole|that) line": [["cmd", "left"], ["cmd", "shift", "right"]],
        r"select (?:the )?(?:last|previous) word": [["alt", "shift", "left"]], r"select (?:the )?next word": [["alt", "shift", "right"]],
        r"select everything|highlight (?:all|everything)": [["cmd", "a"]],
        r"save (?:this|it|that|the file|the document|this file|my work)": [["cmd", "s"]], r"print(?: this| it| the page| this page| the document)?": [["cmd", "p"]],
        r"make (?:it|this|that) bold": [["cmd", "b"]], r"make (?:it|this|that) italic": [["cmd", "i"]], r"underline (?:it|this|that)": [["cmd", "u"]],
        r"bookmark (?:this|it|this page|the page|this tab)": [["cmd", "d"]], r"zoom (?:in|closer) (?:a bit|a little|a little bit|more)": [["cmd", "="]],
        r"zoom out (?:a bit|a little|a little bit|more)": [["cmd", "-"]], r"(?:close|dismiss|cancel) (?:the |this |that )?(?:popup|pop up|pop-up|dialog|menu)": [["esc"]],
    }
    for wanted, groups in table.items():
        if full(wanted, low):
            return keys(*groups) if groups else None
    if m := full(r"find (.+?) (?:on|in) (?:the |this )(?:page|document|file|site|text)", low):
        what = text[len(text) - len(low):][m.start(1):m.end(1)] if len(text) >= len(low) else m.group(1)
        return [*keys(["cmd", "f"]), Step("wait", lambda: S["pause"](0.15), kind="wait"), S["_type"](what, True)]

    # -- the mouse
    if m := full(r"(?:(right|double|left)[ -])?click(?: (?:right )?(?:here|there|where (?:the|my) (?:mouse|pointer|cursor) is))", low):
        return one(f"{m.group(1) or ''} click here".strip(), lambda: click_here(m.group(1) == "right", m.group(1) == "double"), "click-here")
    if full(r"(?:right|double)[ -]click", low):
        return one(f"{low} here", lambda: click_here(low.startswith("right"), low.startswith("double")), "click-here")
    if m := full(r"(cmd|command|shift|alt|option|ctrl|control)[ +-]click (?:on )?(?:the )?(.+)", low):
        what = m.group(2)
        return one(f"{m.group(1)}+click {what!r}", lambda: click_with(S["find_spot"](what), [m.group(1)]), "press", what)
    at = r"(\d+(?:\.\d+)?)[, ]+(\d+(?:\.\d+)?)"
    if m := full(rf"(?:draw |stroke )(?:a |an )?(circle|ellipse|oval|rectangle|square|box|line|triangle|star)?\s*(?:at |from |through |in )?((?:-?\d+(?:\.\d+)?[\s,;:]*(?:to |radius |r |and )?)+)", low):
        numbers = [float(n) for n in re.findall(r"-?\d+(?:\.\d+)?", m.group(2))]
        kind = m.group(1)
        need = {"circle": 3, "triangle": 3, "star": 3, None: 4}.get(kind, 4)
        if len(numbers) >= need and (kind is not None or len(numbers) % 2 == 0):
            points = outline(kind, numbers) if kind else list(zip(numbers[::2], numbers[1::2]))

            def paint_it() -> None:
                STROKE_BEGAN[0] = time.time()
                spots = [S["_from_picture"](round(x), round(y)) for x, y in points]
                stroke([(s.x, s.y) for s in spots])
            return one(f"draw a {kind or 'stroke'}", paint_it, "stroke")
    def spot(words: str):
        if xy := full(at, words):
            return S["_from_picture"](round(float(xy.group(1))), round(float(xy.group(2))))
        return S["find_spot"](words)

    if m := full(r"(?:drag|move) (?:the )?(.+?) (?:all the way )?to the (?:very )?(top|bottom|end|start|beginning)(?: of (?:the |this |my )?list)?", low):
        a, top = m.group(1).strip("\"“”"), m.group(2) in ("top", "start", "beginning")
        if (low.startswith("drag") or low.endswith("list")) and not _NO_ROW.match(a) and not re.search(r"\bto the (?:very )?(?:top|bottom|end|start|beginning)\b", a):
            def to_the_end() -> None:
                it = spot(a)
                drag(it, _beside_it(end_of_list(it, top), top))
            return one(f"drag {a!r} to the {'top' if top else 'bottom'}", to_the_end, "press", a)
    thing = r'("[^"]+"|“[^”]+”|[^"“”]+?)'  # (a name in quotes is one name: "Life after death")
    m = full(rf"drag (?:the )?{thing} (above|before|below|after|under) (?:the )?{thing}", low)
    if m and (_NO_ROW.match(m.group(1)) or re.search(r" (?:to|onto|into) ", m.group(3)) and m.group(3)[0] not in '"“'):
        m = None
    if m := m or full(rf"drag (?:the )?{thing} (to|onto|into|over to|on to|over) (?:the )?{thing}", low) or full(r"drag (?:the )?(.+?) (to|onto|into|over to|on to) (?:the )?(.+)", low):
        if re.match(r"(?:top|bottom|end|start|beginning)\b.* and ", m.group(3)):
            return None  # "Milk to the top and Bread to the bottom": two things
        a, side, b = m.group(1), {"to": "", "over to": "", "onto": "on", "into": "on", "on to": "on", "over": "on"}.get(m.group(2), m.group(2)), m.group(3)

        def carry() -> None:
            it = spot(a)
            drag(it, drop_place(it, spot(b), side))
        return one(f"drag {a!r} {'to' if side in ('', 'on') else side} {b!r}", carry, "press", b)
    if m := full(r"menu (.+)", low):
        words = m.group(1)
        return one(f"menu {words}", lambda: press_menu(words), "menu", words)
    if m := full(r"(?:(?:please|now|can you|could you|just) )*(?:put|set|make|turn|bring|take|get|change|move) (?:the |its |this |that |my )?(.+?) (?:at|to|up to|down to|back to) (minus |negative |-|\+)?(\d+(?:\.\d+)?)"
                 r"(?: ?(?:%|percent|degrees|px|pixels|points?))?(?: (?:please|now))?", low):
        if re.match(r"(?:an?|another) |(?:volume|sound|brightness|timer|alarm|reminder|meeting|appointment|countdown)\b", m.group(1)):
            return None  # (the Mac's own, or something new: no reason to read the whole window first)
        words, number = m.group(1), ("-" if (m.group(2) or "+") != "+" else "") + m.group(3)
        if words in ("it", "that", "this", "value", "number") or low.startswith(("put that ", "put this ")):
            it = number_meant()
            if it or it == "" and number_there():
                return one(f"put {it or 'it'} at {number}", lambda: set_number(it, number))
        elif len(words.split()) <= 4 and number_field(words) is not None:
            return one(f"put {words} at {number}", lambda: set_number(words, number))
    if (m := full(r"(?:(?:and|now|please|go|do|make it|put it|turn it|set it) )*(?:(up|down) )?(?:by )?(\d+(?:\.\d+)?)(?: ?(?:(%|percent)|degrees|px|pixels|points?))? (more|less|higher|lower|up|down)(?: please)?", low)) and (it := number_meant()) is not None and (it or number_there()):
        if m.group(3) and not _in_percent(it):
            return None
        change = ("-" if m.group(1) == "down" or m.group(4) in ("less", "lower", "down") else "") + m.group(2)
        return one(f"{m.group(2)} {'less' if change.startswith('-') else 'more'}", lambda: set_number(it, change, by=True))
    if m := full(r"(?:(?:please|now|can you|could you|just) )*(raise|increase|lower|decrease|reduce|turn up|turn down|bring up|bring down) (?:the |its |this |that |my )?(.+?) by (\d+(?:\.\d+)?)"
                 r"(?: ?(?:(%|percent)|degrees|px|pixels|points?|db|decibels?))?(?: please)?", low):
        words, change = re.sub(r"['’]s\b", "", m.group(2)), ("-" if m.group(1) in ("lower", "decrease", "reduce", "turn down", "bring down") else "") + m.group(3)
        if words in ("it", "that", "this"):
            words = number_meant()
        if words == "" and number_there() or words and len(words.split()) <= 4 and number_field(words) is not None:
            if m.group(4) and not _in_percent(words):
                return None  # "by 50 percent" of what it has
            return one(low, lambda: set_number(words, change, by=True))
    return None


_VERB = re.compile(r"^(?:(?:click|choose|select|press|use|pick|hit|open|do|show me|go to)\s+)?(?:on\s+)?", re.I)


def from_menu(low: str) -> list | None:
    """A command the app in front has in its menus under exactly these words. Only looks at menus already
    read (read_ahead), so it costs nothing."""
    if len(low.split()) > 7:
        return None
    window = S["D"].target()
    if window is None or not (items := known_menus(window.pid)):
        return None
    bare = _VERB.sub("", low)
    found = menu_match(low, items) or menu_match(bare, items)
    if len(plain(low).split()) < 2 and bare == low:
        return None  # one word ("help", "format") may only be something you say
    if found is None or menu_risk(found[0][-1]):
        return None  # deleting, sending, quitting: Haiku asks first
    words = " > ".join(found[0])
    return [S["Step"](f"menu {words}", lambda: press_menu(words), kind="menu", data=words)]


def read_ahead(arrived=lambda app: None) -> None:
    """Keep the menus of the app in front known, a moment after it comes to the front. arrived: told its name."""
    seen = None
    while True:
        time.sleep(0.4)
        with S["swept"]():
            try:
                window = S["D"].target()
                if window is None or window.pid == seen:
                    continue
                seen = window.pid
                arrived(window.app or "")
                time.sleep(0.6)
                menus(window.pid)
            except Exception:
                continue
