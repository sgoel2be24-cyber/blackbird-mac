"""What a web page holds beyond its visible part.

look lists what can be seen. A form goes on below that, and until 2027-01-01 Claude filled what it saw, scrolled, looked
again and filled the rest: one or two rounds more, 1.5 to 3 s each. The browsers (Safari and Chrome alike) tell every field
of a page within a few milliseconds, and bring one into view themselves. So look says what else is there, and click, type,
choose and set reach it, by its number or its name, without anybody scrolling.
"""

from __future__ import annotations

import dataclasses
import re
import time
from typing import Any

from ApplicationServices import (
    AXUIElementCopyAttributeValue,
    AXUIElementCopyMultipleAttributeValues,
    AXUIElementCopyParameterizedAttributeValue,
    AXUIElementPerformAction,
    AXValueGetValue,
    kAXValueCGPointType,
    kAXValueCGSizeType,
)

S: dict[str, Any] = {}  # blackbird's own names
MOST = 250  # controls of a page that are looked at
_KEYS = {"control": "AXControlSearchKey", "text": "AXStaticTextSearchKey", "any": "AXAnyTypeSearchKey", "heading": "AXHeadingSearchKey"}
_FACTS = ["AXRole", "AXTitle", "AXDescription", "AXPosition", "AXSize", "AXSubrole"]
_FIELDS = {"AXTextField", "AXTextArea", "AXComboBox", "AXPopUpButton", "AXCheckBox", "AXRadioButton", "AXSlider", "AXIncrementor", "AXSwitch",
           "AXDateTimeArea", "AXDateField", "AXTimeField"}
_TICKS = {"AXRadioButton", "AXCheckBox"}
_NAMED = _FIELDS | {"AXButton", "AXLink", "AXMenuButton", "AXTabButton", "AXDisclosureTriangle"}
HEADING = "Not in view (click, type, choose and set reach these by #id too: do not scroll for them):"


class Seen(dict):
    """The numbers of a look: number -> element. which: which control of its page each one is, so that it is found again wherever the page has moved to."""

    def __init__(self, *args) -> None:
        super().__init__(*args)
        self.which: dict[int, list] = {}
        self.beyond: list[str] = []  # the texts of the page that were not in view: no news when they come into it


@dataclasses.dataclass
class Control:
    node: Any
    role: str
    name: str
    box: tuple[int, int, int, int] | None
    kind: str = ""


def _get(node, name: str) -> Any:
    error, value = AXUIElementCopyAttributeValue(node, name, None)
    return value if error == 0 else None


def _box(at, size) -> tuple[int, int, int, int] | None:
    try:
        (ok, p), (fine, s) = AXValueGetValue(at, kAXValueCGPointType, None), AXValueGetValue(size, kAXValueCGSizeType, None)
        return (round(p.x), round(p.y), round(s.width), round(s.height)) if ok and fine else None
    except (TypeError, ValueError, AttributeError):
        return None


def place(node) -> tuple[int, int, int, int] | None:
    return _box(_get(node, "AXPosition"), _get(node, "AXSize"))


def search(page, key, most: int, text: str = "", start=None, back: bool = False) -> list[Any]:
    """The browser's own search of its page, in the order of the page."""
    wanted = {"AXSearchKey": _KEYS[key], "AXDirection": "AXDirectionPrevious" if back else "AXDirectionNext", "AXResultsLimit": most,
              "AXImmediateDescendantsOnly": False, "AXVisibleOnly": False}
    if text:
        wanted["AXSearchText"] = text
    if start is not None:
        wanted["AXStartElement"] = start
    error, found = AXUIElementCopyParameterizedAttributeValue(page, "AXUIElementsForSearchPredicate", wanted, None)
    return list(found or []) if error == 0 else []


def facts(node) -> Control:
    error, values = AXUIElementCopyMultipleAttributeValues(node, _FACTS, 0, None)
    if error != 0 or values is None:
        return Control(node, "", "", None)
    words = [v if isinstance(v, str) else "" for v in values]
    return Control(node, words[0], " ".join((words[1] or words[2]).split()), _box(values[3], values[4]), words[5])


def controls(page) -> list[Control]:
    """Every control of a page, seen or not. Those a date field is made of are no controls of their own."""
    found, end = [], time.monotonic() + 0.15
    for node in search(page, "control", MOST):
        c = facts(node)
        if c.role in ("AXGroup", "AXMenuItem", "") or c.role in ("AXIncrementor", "AXPopUpButton") and _in_a_date(node):
            continue
        found.append(c)
        if time.monotonic() > end:
            break
    return found


def _in_a_date(node) -> bool:
    for _ in range(3):
        node = _get(node, "AXParent")
        if node is None:
            return False
        if _get(node, "AXRole") in S["MAC"].DATE_FIELDS:
            return True
    return False


def shows(box, view) -> bool:
    """Is enough of it in view to be clicked? (Chrome cuts a box off at the edge of the view, Safari does not.)"""
    if box is None:
        return False
    wide = min(box[0] + box[2], view[0] + view[2]) - max(box[0], view[0])
    high = min(box[1] + box[3], view[1] + view[3]) - max(box[1], view[1])
    return wide >= 4 and high >= 10


def here(look: bool = True) -> tuple[Any, tuple] | None:
    """The page in the window in front and the part of the screen it shows in, or None. look: read the window when it is not known."""
    D = S["D"]
    window = D.target()
    if window is None:
        return None
    for fresh in (False, True) if look else (False,):
        if fresh:
            D.snapshot(window=window)
        known = getattr(D, "page", None)
        if known is not None and known[0] == (window.id, tuple(window.box)) and _get(known[1], "AXRole") == "AXWebArea":
            return known[1], known[2]
    return None


# ---------------------------------------------------------------- what look says about it

def _listed(every: list[Control], view) -> list[int]:
    """Which of them are worth a line: the fields out of view, and the buttons that go with a field, when the page is one to fill in."""
    fields = [i for i, c in enumerate(every) if c.role in _FIELDS and c.kind != "AXSearchField" and not re.match(r"(?:search|find)\b", c.name, re.I)]
    if len(fields) < 2:
        return []
    alike: dict[tuple[str, str], int] = {}
    for c in every:
        alike[c.role, c.name] = alike.get((c.role, c.name), 0) + 1
    last, out, real = None, [], set(fields)
    for i, c in enumerate(every):
        if i in real:
            last = i
        elif c.role not in ("AXButton", "AXMenuButton") or last is None or i - last > 3:
            continue
        if not c.name and c.role not in ("AXTextField", "AXTextArea") or c.box is None or c.box[2] < 5 or shows(c.box, view):
            continue
        if c.box[0] + c.box[2] <= view[0] or c.box[0] >= view[0] + view[2]:  # (a menu that waits beside the page)
            continue
        if c.role != "AXRadioButton" and alike[c.role, c.name] > 6:  # (the box before each mail of a list)
            continue
        out.append(i)
    return out


def _what_about(c: Control, before: Control | None, page) -> str:
    """The question a "Yes" and a "No" belong to: the text before the first of them."""
    own, last = c.name.lower(), before.name.lower() if before is not None else ""
    for node in search(page, "text", 3, start=c.node, back=True):
        text = " ".join(str(_get(node, "AXValue") or "").split())
        if not text or text.lower() in own:
            continue
        if last and text.lower() in last:
            return ""  # (that one's own words)
        if len(text) > 2:
            return text[:90]
    return ""


def add(snap, lines: list[str], ids: Seen, most: int = 40) -> None:
    """After the lines of a look: what else the page has to fill in, and for every control which one of its page it is."""
    D = S["D"]
    known = getattr(getattr(D, "seen", None), "page", None)  # (this thread's: the snapshot just taken)
    if known is None:
        return
    _, page, view = known
    every = controls(page)
    if not every:
        return
    count: dict[tuple[str, str], int] = {}
    which = []
    for c in every:
        which.append(count.get((c.role, c.name), 0))
        count[c.role, c.name] = which[-1] + 1
    key = lambda i: [every[i].role, every[i].name, which[i], count[every[i].role, every[i].name]]
    at: dict[tuple, list[int]] = {}
    for i, c in enumerate(every):
        if c.box is not None:
            at.setdefault(c.box, []).append(i)
    for n, e in ids.items():
        there = at.get(tuple(e.box), []) if e.role != "text" else []  # (Chrome gives all that is above the view the same place, at its edge)
        name = " ".join((e.name or "").split())
        fits = [i for i in there if every[i].name == name] or [i for i in there if not every[i].name]
        if len(fits) == 1 and every[fits[0]].name:  # (one without a name is known by its place only)
            ids.which[n] = key(fits[0])
    shown = {k[0] + "\n" + k[1] + "\n" + str(k[2]) for k in ids.which.values()}
    far = [i for i in _listed(every, view) if "\n".join((every[i].role, every[i].name, str(which[i]))) not in shown]
    if not far:
        return
    first = n = max([e.id for e in snap.elements] + list(ids), default=-1) + 1
    told, asked = [], 0
    with D._read_lock:
        for i in far[:most]:
            c = every[i]
            box = (c.box[0], c.box[1], c.box[2], max(c.box[3], 10))
            try:
                e = D.reader._element(c.node, n, box, view)
            except Exception:
                continue
            finally:
                D.reader._boxes, D.reader._roles = {}, {}
            if e is None or not e.enabled and e.role == "button" and not e.name:
                continue
            e = dataclasses.replace(e, id=n, visible=False)
            if c.role in _TICKS and asked < 20:
                asked += 1
                if about := _what_about(c, every[i - 1] if i else None, page):
                    told.append(f"({about})")
            ids[n], ids.which[n] = e, [*key(i), True]
            told.append(S["_look_line"](n, dataclasses.replace(e, visible=True)))
            n += 1
    if n > first:
        shown = {" ".join((e.name or "").split()).lower() for e in ids.values() if e.role == "text"}
        texts = {" ".join(str(_get(node, "AXValue") or "").split())[:80].lower() for node in search(page, "text", 200)}
        ids.beyond = sorted(texts - shown - {""})
        lines.append(HEADING)
        lines += told
        if len(far) > most:
            lines.append("… more further down")


# ---------------------------------------------------------------- to get there

def keep(now: Seen, known: dict[int, tuple], keys: dict[int, list]) -> None:
    """What a look gave a number and has left the view since keeps it: it can be brought back. Not on another page."""
    mine = [n for n in keys if n in known]
    if sum(n in now for n in mine) * 2 < len(mine):
        return
    for n in mine:
        if n not in now:
            role, name, box = known[n]
            now[n] = Gone(n, role, name, tuple(box))
            now.which[n] = [*keys[n][:4], True]


@dataclasses.dataclass
class Gone:
    """A control that was in view before."""
    id: int
    role: str
    name: str
    box: tuple
    value: str | None = None
    enabled: bool = True
    focused: bool = False
    checked: bool | None = None
    selected: bool | None = None
    description: str = ""
    visible: bool = False

    @property
    def center(self) -> tuple[int, int]:
        return self.box[0] + self.box[2] // 2, self.box[1] + self.box[3] // 2


def bring(node, view, what: str = "it") -> tuple[int, int, int, int]:
    """Its place in view. The page moves there by itself when it has to."""
    box = place(node)
    if shows(box, view):
        return _cut(box, view)
    D = S["D"]
    D.last_input_t = time.time()  # (what was read before is no longer where it was)
    AXUIElementPerformAction(node, "AXScrollToVisible")
    end, was = time.monotonic() + 0.8, None
    while time.monotonic() < end:
        box = place(node)
        if shows(box, view) and box == was:  # (some pages glide there)
            D.last_input_t = time.time()
            return _cut(box, view)
        was = box
        time.sleep(0.03)
    raise LookupError(f"{what} does not come into view: something on the page has to be opened first, or is in the way")


def _cut(box, view) -> tuple[int, int, int, int]:
    left, top = max(box[0], view[0]), max(box[1], view[1])
    return left, top, min(box[0] + box[2], view[0] + view[2]) - left, min(box[1] + box[3], view[1] + view[3]) - top


def again(key: list) -> Control | None:
    """The control a look gave a number, wherever it is by now, in view. None: the page is another one, or has changed."""
    S["MAC"].keys_arrived()  # (what was typed just now may still be on its way into the field before this one)
    if (now := here()) is None:
        return None
    same = [c for c in controls(now[0]) if (c.role, c.name) == (key[0], key[1])]
    if len(same) != key[3]:
        return None
    c = same[key[2]]
    c.box = bring(c.node, now[1], repr(c.name[:40]) if c.name else "it")
    return c


_HINT = re.compile(r"(?:^(?:on )?(?:the|a|an|my) )|(?:\s+(?:button|link|field|text field|box|text box|checkbox|check box|tick box|option|list|menu|drop ?-?down|radio button))$", re.I)


def by_name(description: str) -> tuple[Control, tuple] | None:
    """What is called so further down (or up) the page, in view: the one control with these very words, or the only one that begins with them."""
    words = _HINT.sub("", _HINT.sub("", " ".join(description.split()))).strip(" \"'")
    if len(words) < 3 or not re.search(r"[^\W\d_]{2}", words) or (now := here(look=False)) is None:  # (whoever asks has just looked)
        return None
    S["MAC"].keys_arrived()
    page, view = now
    plain = S["plain_words"]
    want = plain(words)
    found = [c for c in map(facts, search(page, "any", 40, text=words)) if c.role in _NAMED and c.box is not None and c.box[2] >= 5]
    exact = [c for c in found if plain(c.name) == want]
    pick = exact or [c for c in found if plain(c.name)[:len(want)] == want and len(plain(c.name)) <= len(want) + 2]
    if len(pick) > 1 and all(c.role == "AXLink" for c in pick) and len({str(_get(c.node, "AXURL")) for c in pick}) == 1:
        pick = pick[:1]  # (the same link above and below)
    if len(pick) != 1:
        return None
    c = pick[0]
    if shows(c.box, view):
        return None  # (it shows, and was not taken: greyed out, or something lies over it)
    c.box = bring(c.node, view, repr(c.name[:40]))
    return c, view


def scroll_to(words: str) -> None:
    """ "Scroll to the reviews": the heading with these words, else the first place where they stand."""
    if (now := here()) is None:
        raise LookupError("no web page is in front")
    page, view = now
    want = " ".join(S["plain_words"](words))
    for kind in ("heading", "any"):
        best = None
        for c in map(facts, search(page, kind, 30, text=words)):
            name = c.name or " ".join(str(_get(c.node, "AXValue") or "").split())
            said = " ".join(S["plain_words"](name))
            if c.role in ("AXWebArea", "AXGroup") or want not in said or c.box is None or c.box[2] < 5:
                continue
            score = (said != want, not said.startswith(want), c.role in _NAMED, len(said) > 80)
            if best is None or score < best[0]:
                best = (score, c)
        if best is not None:
            S["D"].last_input_t = time.time()
            AXUIElementPerformAction(best[1].node, "AXScrollToVisible")
            return
    raise LookupError(f"{words!r} is nowhere on this page")
