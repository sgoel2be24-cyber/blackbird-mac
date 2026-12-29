"""blackbird's pen: words, lists with ticks, arrows and circles on top of the screen, over whatever app is there; and the same shapes
drawn into an Excalidraw page ("sketch …"), all at once.

Nothing in the apps changes, clicks go through it, and it stays until it is cleared. Haiku uses it through act ("pen write "Luke" above #12");
the common follow-ups ("make it bigger", "in red", "clear the drawings") need no model. The drawing is live/pen/items.json, which
blackbird.py and its tool server both change; blackbird-pen (Swift) only shows it.
"""

from __future__ import annotations

import bisect
import fcntl
import heapq
import copy
import json
import math
import os
import random
import re
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

S: dict[str, Any] = {}  # blackbird.py's names, filled in by it
HERE = Path(__file__).resolve().parent
SOURCE = HERE / "blackbird-pen.swift"

COLORS = {"red": "#ff3b30", "orange": "#ff9500", "yellow": "#ffd60a", "green": "#34c759", "mint": "#4cd9b0", "teal": "#30b0c7", "cyan": "#32ade6",
          "blue": "#0a84ff", "navy": "#1c3f94", "indigo": "#5e5ce6", "purple": "#bf5af2", "violet": "#bf5af2", "pink": "#ff5fa2", "brown": "#a2845e",
          "white": "#ffffff", "black": "#111111", "grey": "#98989d", "gray": "#98989d", "gold": "#e8b923", "silver": "#c7c7cc", "lime": "#a6e22e"}
PLACES = {"top": (.5, .1, "top"), "center": (.5, .5, "center"), "middle": (.5, .5, "center"), "centre": (.5, .5, "center"), "bottom": (.5, .9, "above"),
          "left": (.03, .45, "left"), "right": (.97, .45, "right"), "top left": (.03, .1, "corner"), "top right": (.97, .13, "right"),
          "bottom left": (.03, .88, "left"), "bottom right": (.97, .88, "right")}
MAIN = int(os.environ.get("BLACKBIRD_MAIN") or os.getpid())  # blackbird itself: the drawing goes when it does

GRAMMAR = """pen write "<words>" [at <place>] [color red] [size 24] [as <name>]     on top of the screen, over any app; it stays until cleared.
                                          <place>: top, center, bottom, left, right, top left ..., x,y (last screenshot), above|below|on #12 or "<name>"
pen list "<title>" "<item>" "<item>" ... [at <place>]      then: pen tick 2      as each is done
pen circle #12 | arrow to #12 | circle x,y radius | arrow x,y x,y | arrow "<name>" to "<name>" | line x,y x,y ...
pen box "<label>" [x,y x,y | below "<name>" | nothing: a free place] [filled] [color ..]
pen clock x,y radius 150 [without numbers] [without hands]      a whole clock at the time it is: rim, minute marks, numbers, hands (first choice for any clock)
pen ring x,y radius 95 "12" "1" "2" ... [size 24]  (words round a clock face, the first at the top) | ticks x,y radius 110 [60] [long 8] [width 2]   (of 60, every fifth is longer and bolder by itself, for the hours; "alike" at the end only if they ask for no difference; drawn once more, bold hours stay bold: finer ones with change "ticks" thinner)
pen hand x,y length 60 hour|minute|second [width 6]      a clock's hand. It knows the time it is, so never work out degrees for that; on the screen it moves on (into a clock drawn in the page: sketch hand, unless it is to move) | hand x,y length 60 300 degrees  (another time)
pen change <name | it> [words "<new>"] [color ..] [size 40 | bigger | much bigger | smaller] [width 8 | thicker | thinner] [length 90] [filled] [at <place>]
pen erase <name | it> | pen clear
sketch box|square|circle|arrow|line|write|clock|ring|ticks|hand|change|erase ...      the same words, drawn into the Excalidraw page in front. Many in one act: they appear together.
                                          Quotes only for words that are to be read there: a square is  sketch square 512,350 400   (its middle and its side); an empty rectangle  sketch box 312,150 812,450
                                          A sign is one letter, never a box with its name:  sketch write "✚" at 512,290 size 26 color red   (a Swiss cross; ★ ♥ ✓ too)
                                          To correct or refine: sketch change "<name>" ... or sketch erase "<name>" (hands, numbers, ticks); never draw a thing a second time.
                                          The shape of a clock's hands ("refine the hands"): sketch change "hour hand" tapered   (narrow at the tip; for each hand; not just thicker)
                                          A clock there is black on white already, with bold marks for the hours and plain sans-serif numbers.
                                          A face in a color: sketch circle x,y 148 color yellow filled   (it goes under what is there). One end in another color, a red tip: sketch line x,y x,y color red width 6
                                          Ideas for a drawing that you list: only such ones as these commands can draw. What is so already when you come to it: tick it off.
                                          A clock's hand in the page stands still. "Make the second hand move", a clock that runs: that works, do it: pen hand x,y length 90 second color red   (it lies over the page and moves by itself; the one that stood there goes)"""


def folder() -> Path:
    return S["LIVE_DIR"] / "pen"


def items() -> list[dict[str, Any]]:
    try:
        found = json.loads((folder() / "items.json").read_text())
        return found if isinstance(found, list) else []
    except (OSError, ValueError):
        return []


def _change(how) -> list[dict[str, Any]]:
    """Change the drawing (blackbird and its tool server both do), and see that it is shown."""
    place = folder()
    place.mkdir(parents=True, exist_ok=True)
    with (S["LIVE_DIR"] / "pen.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        now = how(items())
        new = place / "items.new"
        new.write_text(json.dumps(now, ensure_ascii=False))
        new.replace(place / "items.json")
        if now:
            _show()
    return now


def _show() -> None:
    """Start the program that shows it, unless it runs."""
    note = S["LIVE_DIR"] / "pen.pid"
    try:
        pid, owner = map(int, note.read_text().split())
        if owner == MAIN and "blackbird-pen" in subprocess.run(["ps", "-o", "comm=", "-p", str(pid)], capture_output=True, text=True, timeout=2).stdout:
            return
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    choice = os.environ.get("BLACKBIRD_PEN", "")  # off, or another program (the tests)
    if choice.lower() in {"off", "0", "no"}:
        return
    binary = Path(choice) if choice else S["swift_binary"](SOURCE, SOURCE.with_suffix(""))
    if binary is None:
        raise RuntimeError("blackbird-pen could not be built (it needs Xcode's command line tools)")
    proc = subprocess.Popen([str(binary), str(folder()), str(MAIN)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            start_new_session=True)
    note.write_text(f"{proc.pid} {MAIN}")


def get_ready() -> None:
    """When blackbird starts: the drawings of last time are gone, and the program that shows new ones is built."""
    for old in (folder() / "items.json", S["LIVE_DIR"] / "sketch.json"):
        old.unlink(missing_ok=True)
    if not S["DRY"] and not os.environ.get("BLACKBIRD_PEN"):
        S["swift_binary"](SOURCE, SOURCE.with_suffix(""))


def clear() -> None:
    if items():
        _change(lambda now: [])


# ---------------------------------------------------------------- one command


def _screen() -> tuple[float, float]:
    try:
        import Quartz
        box = Quartz.CGDisplayBounds(Quartz.CGMainDisplayID())
        return float(box.size.width), float(box.size.height)
    except Exception:
        return 1470.0, 956.0


_PAGE = threading.local()  # .box while something is sketched: the part of the page's window that is canvas


def _area() -> tuple[float, float, float, float]:
    """Where things may go (x, y, width, height): the screen, or the page while something is sketched into it."""
    return getattr(_PAGE, "box", None) or (0.0, 0.0, *_screen())


FRAME = 1024.0  # without a screenshot, places are as in one of the usual size: the whole screen, 1024 wide


def _scale() -> float:
    return FRAME / max(_screen())


def _point(word: str) -> tuple[float, float]:
    """ "320,240" in the last screenshot, or "50%,20%" of the screen (of the page, for a sketch) -> points on the screen."""
    x, y = (part.strip() for part in word.split(","))
    if "%" in word:
        x0, y0, wide, high = _area()
        return x0 + float(x.rstrip("%")) / 100 * wide, y0 + float(y.rstrip("%")) / 100 * high
    if S["D"].last_shot is None:
        return float(x) / _scale(), float(y) / _scale()
    spot = S["_from_picture"](round(float(x)), round(float(y)))
    return float(spot.x), float(spot.y)


_NUM = r"-?\d+(?:\.\d+)?%?"
_POINT = rf"{_NUM}\s*,\s*{_NUM}"


class _Words:
    """The rest of a command: quoted texts out, then its options one after the other."""

    def __init__(self, text: str) -> None:
        self.quoted: list[str] = []

        def keep(m: re.Match) -> str:
            self.quoted.append(m.group(1) if m.group(1) is not None else m.group(2))
            return f" \0{len(self.quoted) - 1}\0 "
        self.rest = re.sub(r'"((?:[^"\\]|\\.)*)"|“([^”]*)”', keep, text, flags=re.S).strip()
        self.rest = re.sub(r"\s+", " ", self.rest)

    def take(self, pattern: str) -> re.Match | None:
        m = re.search(pattern, self.rest, re.I)
        if m:
            self.rest = re.sub(r"\s+", " ", self.rest[:m.start()] + " " + self.rest[m.end():]).strip()
        return m

    def texts(self) -> list[str]:
        """The quoted texts still there, in order."""
        found = [self.quoted[int(n)] for n in re.findall("\0(\\d+)\0", self.rest)]
        self.rest = re.sub("\0\\d+\0", " ", self.rest)
        return [t.replace('\\"', '"').strip() for t in found]


def _color(words: _Words) -> str | None:
    if m := words.take(r"\bcolou?r (#[0-9a-f]{6})\b|(#[0-9a-f]{6})\b"):
        return (m.group(1) or m.group(2)).lower()
    if m := words.take(rf"\b(?:colou?r |in )?(?:(?:bright|light|dark|deep) )?({'|'.join(COLORS)})\b"):
        return COLORS[m.group(1).lower()]
    words.take(r"\bcolou?r \S+")
    return None


def _target(words: _Words, name: str) -> Any:
    """ "#12", or words on the screen -> where that control is."""
    m = re.match("\0(\\d+)\0", name)
    return S["find_spot"](words.quoted[int(m.group(1))] if m else name.strip())


def _drawn_at(part: dict[str, Any], zoom: float) -> tuple[float, float, float, float]:
    """The same for a filled shape as it goes into the page."""
    xs, ys = [(part["x"] + p[0]) * zoom for p in part["points"]], [(part["y"] + p[1]) * zoom for p in part["points"]]
    return min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)


def _extent(item: dict[str, Any]) -> tuple[float, float, float, float]:
    """About where something drawn is: x, y, width, height."""
    if item["kind"] == "box":
        return item["x"], item["y"], item["w"], item["h"]
    if item["kind"] == "circle":
        high = item.get("h", 2 * item["r"])
        return item["x"] - item["r"], item["y"] - high / 2, 2 * item["r"], high
    if item.get("points"):
        xs, ys = [p[0] for p in item["points"]], [p[1] for p in item["points"]]
        return min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)
    size = item.get("size", 24.0)
    lines = str(item.get("text") or item.get("title") or "").split("\n")
    wide, high = max(map(len, lines)) * size * 0.55 + (size if item.get("bubble") else 0), len(lines) * size * 1.25
    x, y, anchor = item.get("x", 0), item.get("y", 0), item.get("anchor", "center")
    return (x if anchor in ("left", "corner") else x - wide if anchor == "right" else x - wide / 2,
            y if anchor in ("top", "corner") else y - high if anchor == "above" else y - high / 2, wide, high)


def _box_of(words: _Words, name: str, known: list[dict[str, Any]]) -> tuple[float, float, float, float]:
    """Where the thing called that is: something drawn, else a control or words on the screen."""
    m = re.match("\0(\\d+)\0", name)
    if m:
        try:
            return _extent(_named(known, words.quoted[int(m.group(1))]))
        except LookupError:
            pass
    spot = _target(words, name)
    return tuple(map(float, spot.box or (spot.x - 20, spot.y - 12, 40, 24)))


def _place(words: _Words, known: list[dict[str, Any]] = ()) -> dict[str, Any] | None:
    """Where something goes."""
    x0, y0, wide, high = _area()
    if m := words.take(rf"\b(?:at )?(above|over|below|under|beside|next to|on|left of|right of) (#\d+|\0\d+\0|{_POINT})"):
        side = m.group(1).lower()
        if re.fullmatch(_POINT, m.group(2)):
            x, y = _point(m.group(2))
            box = (x, y, 0.0, 0.0)
        else:
            box = _box_of(words, m.group(2), known)
        if side in ("above", "over"):
            return {"x": box[0] + box[2] / 2, "y": box[1] - 8, "anchor": "above"}
        if side in ("below", "under"):
            return {"x": box[0] + box[2] / 2, "y": box[1] + box[3] + 8, "anchor": "top"}
        if side == "on":
            return {"x": box[0] + box[2] / 2, "y": box[1] + box[3] / 2, "anchor": "center"}
        if side == "left of":
            return {"x": box[0] - 10, "y": box[1] + box[3] / 2, "anchor": "right"}
        return {"x": box[0] + box[2] + 10, "y": box[1] + box[3] / 2, "anchor": "left"}
    if m := words.take(rf"\bat ({_POINT})|(?<![\d,%])({_POINT})(?![\d,%])"):
        x, y = _point(m.group(1) or m.group(2))
        return {"x": x, "y": y, "anchor": "center"}
    if m := words.take(r"\b(?:at|in|on|to)? ?(?:the )?(top left|top right|bottom left|bottom right|top|bottom|cent(?:er|re)|middle|left|right)(?: (?:corner|side|edge|of the screen))*\b"):
        name = m.group(1).lower()
        x, y, anchor = PLACES[name]
        return {"x": x0 + x * wide, "y": y0 + y * high, "anchor": anchor, "place": name}
    return None


def _corner(near: dict[str, Any], w: float, h: float) -> tuple[float, float]:
    """The top left corner of something this big at that place (next to another thing: with room for an arrow)."""
    x, y, anchor, gap = near["x"], near["y"], near["anchor"], "place" not in near
    return (x + 50 * gap if anchor == "left" else x if anchor == "corner" else x - w - 50 * gap if anchor == "right" else x - w / 2,
            y + 40 * gap if anchor == "top" else y if anchor == "corner" else y - h - 40 * gap if anchor == "above" else y - h / 2)


def _move(item: dict[str, Any], dx: float, dy: float) -> None:
    for name, by in (("x", dx), ("y", dy)):
        if name in item:
            item[name] += by
    if item.get("aimed"):
        item["aimed"] = [item["aimed"][0] + dx, item["aimed"][1] + dy]
    if item.get("points"):
        item["points"] = [[x + dx, y + dy] for x, y in item["points"]]


def _size(words: _Words) -> float | None:
    m = words.take(r"\bsize (\d+(?:\.\d+)?)\b")
    return min(400.0, max(8.0, float(m.group(1)))) if m else None


def _bare(name: Any) -> str:
    return " ".join(str(name or "").split()).strip("\"'").lower()


def _named(now: list[dict[str, Any]], name: str) -> dict[str, Any]:
    """The item called that: its name or its text, "it" (the last one), or words of its text. A box may be called "This"."""
    name = _bare(name)
    if not now:
        raise LookupError("nothing is written on the screen")
    text = lambda i: _bare(i.get("text") or i.get("title"))
    for test in (lambda i: name and _bare(i["id"]) == name, lambda i: name and text(i) == name,
                 lambda i: name in {"it", "that", "this", "last", "the last one", ""}, lambda i: name in text(i) or name in _bare(i["id"])):
        if found := [i for i in now if test(i)]:
            return found[-1]
    if name.startswith("the "):
        return _named(now, name[4:])
    raise LookupError(f"nothing on the screen is called {name!r}. There is: " + ", ".join(repr(i["id"]) for i in now))


def _mark_at(now: list[dict[str, Any]], name: str) -> list[dict[str, Any]]:
    """One of a clock's marks: "tick 12", "the 12 mark" (2026-12-24: "red 12 mark" was ticked off and left black, as no single mark had a name)."""
    m = re.fullmatch(r"(?:the )?(?:(?:hour |minute )?(?:tick|mark) (?:at |of |for )?(?:the )?(\d{1,2})|(\d{1,2})(?: o.?clock)? (?:hour )?(?:tick|mark))", _bare(name))
    unit = [i for i in now if str(i.get("group", "")).startswith("ticks")]
    unit = [i for i in unit if i["group"] == unit[-1]["group"]]  # (of two clocks the last one)
    if m is None or not 1 <= (hour := int(m.group(1) or m.group(2))) <= 12 or not unit or len(unit) % 12:
        return []
    return [i for i in unit if i["id"].endswith(f" {hour % 12 * (len(unit) // 12)}")]


def _tie(item: dict[str, Any], name: str) -> str | None:
    """What goes with it: the words of an arrow with the arrow, and both when "it" was said. The words alone when they were named."""
    return item.get("tie") if item["kind"] != "text" or _bare(name) in {"it", "that", "this", "last", "the last one", ""} else None


def _whole(now: list[dict[str, Any]], name: str) -> list[dict[str, Any]]:
    """All parts of a clock: called by its name, "the clock", or "it" when it was drawn last."""
    plain = re.sub(r"^(?:the |my |whole )*", "", _bare(name))
    if any(plain == _bare(i["id"]) for i in now):
        return []
    key = (now[-1].get("whole") if now else None) if plain in {"it", "that", "this", "last", "last one", ""} else \
        next((i["whole"] for i in reversed(now) if i.get("whole") and plain in (_bare(i["whole"]), "clock")), None)
    return [i for i in now if key and i.get("whole") == key]


def _put(item: dict[str, Any]) -> None:
    def how(now: list[dict[str, Any]]) -> list[dict[str, Any]]:
        taken = {i["id"] for i in now}
        if not item.get("id"):
            base = re.sub(r"\s+", " ", str(item.get("text") or item.get("title") or item["kind"]))[:30] or item["kind"]
            item["id"] = base if base not in taken else next(f"{base} {n}" for n in range(2, 999) if f"{base} {n}" not in taken)
        at = next((n for n, i in enumerate(now) if i["id"].lower() == item["id"].lower()), None)
        if at is not None:  # the same name: in its place
            if "x" not in item and "x" in now[at]:
                item.update({k: now[at][k] for k in ("x", "y", "anchor", "place") if k in now[at]})
            now.pop(at)
        return [*now, item][-400:]
    _change(how)


def still_open() -> list[tuple[int, str]]:
    """What is not ticked yet on the list, when some of it is: [(number, words)]."""
    entries = next((i["items"] for i in reversed(items()) if i["kind"] == "list"), [])
    return [(n, e["text"]) for n, e in enumerate(entries, 1) if not e.get("done")] if any(e.get("done") for e in entries) else []


def do(command: str) -> str:
    """One pen command (without "pen"); returns what it did, in a few words."""
    verb, _, rest = command.strip().partition(" ")
    verb, words = verb.lower(), _Words(rest)
    if verb == "clear" or verb in ("erase", "remove", "delete") and words.rest.strip().lower() in ("all", "everything"):
        clear()
        return "cleared"
    if verb in ("erase", "remove", "delete"):
        name = (words.texts() or [words.rest])[0]

        def without(now: list[dict[str, Any]]) -> list[dict[str, Any]]:
            gone = _meant(now, name)
            return [i for i in now if not any(i is g for g in gone)]
        _change(without)
        return f"erased {name.strip() or 'it'}"
    if verb in ("tick", "untick", "check"):
        which = (words.texts() or [words.rest])[0].strip().lower()

        def ticked(now: list[dict[str, Any]]) -> list[dict[str, Any]]:
            lists = [i for i in now if i["kind"] == "list"]
            if not lists:
                raise LookupError("there is no list on the screen")
            for entries in (i["items"] for i in reversed(lists)):
                if which.isdigit():
                    found = entries[int(which) - 1:int(which)]
                else:
                    found = entries if which in ("all", "everything") else [e for e in entries if which and which in e["text"].lower()][:1]
                for entry in found:
                    entry["done"] = verb != "untick"
                if found:
                    return now
            raise LookupError(f"the list has no {which!r}")
        _change(ticked)
        return f"ticked {which}"
    if verb == "change":
        return _edit(words)
    made = _made(verb, words, items())
    if whole := verb == "clock" and made[0].get("whole"):  # the same clock again: in its place, all of it
        _change(lambda now: [i for i in now if i.get("whole") != whole])
    if verb in ("ring", "ticks", "clock"):
        _change(lambda now: _instead(made, now))
    first = made[0]
    moves = verb == "hand" and first.get("kind") == "hand"
    still = _standing(first) if moves else []
    if moves:
        _its_name(first)
    for item in made:
        _put(item)
    if still:  # the one in the drawing stands still, and there would be two (2026-12-24)
        try:
            S["D"].focus_target()  # it takes keys and a click
            sketch("\n".join(f'sketch erase "{name}"' for name in still))
        except (LookupError, OSError, RuntimeError):
            pass
    return f"wrote {first['text']!r}" if first["kind"] == "text" and len(made) == 1 else f"wrote the list {first['title']!r}" if first["kind"] == "list" else f"drew a {verb}"


def _standing(hand: dict[str, Any]) -> list[str]:
    """The hands of the same kind that are drawn in the page about the same middle. The new one is put exactly there."""
    window = S["D"].target()
    if window is None or "excalidraw" not in (window.title or "").lower():
        return []
    (x, y), found = hand["points"][0], []
    for item in drawn(_zoom()):
        if _bare(item["id"]).endswith(f"{hand.get('text')} hand") and item.get("points") and math.dist(item["points"][0], (x, y)) < 20:
            found.append(item["id"])
            _move(hand, item["points"][0][0] - hand["points"][0][0], item["points"][0][1] - hand["points"][0][1])
    return found


def _its_name(hand: dict[str, Any]) -> None:
    """Clocks for three cities: each keeps its own hand, and the same one asked for again takes the place of the one there."""
    if hand["id"] != (name := f"{hand.get('text')} hand"):
        return
    others = [i for i in items() if i["kind"] == "hand" and i.get("text") == hand["text"]]
    if same := next((i for i in others if math.dist(i["points"][0], hand["points"][0]) < max(20, math.dist(*i["points"]))), None):  # (two clocks are never as near as a hand is long)
        hand["id"] = same["id"]
    elif any(i["id"] == name for i in others):
        hand["id"] = next(n for k in range(2, 99) if all(i["id"] != (n := f"{name} {k}") for i in others))


def _made(verb: str, words: _Words, known: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """What one command draws, for the pen or for a whiteboard page."""
    name = words.take(r"\bas (?:\0(\d+)\0|([\w'-]+))")
    called = (words.quoted[int(name.group(1))] if name.group(1) else name.group(2)) if name else ""
    size, color, plain, filled = _size(words), _color(words), words.take(r"\bplain\b"), words.take(r"\bfilled\b")
    thick = words.take(r"\b(?:width|thick(?:ness)?) (\d+(?:\.\d+)?)")
    item: dict[str, Any] = {"id": called, "kind": "text"} | ({"color": color} if color else {}) | ({"size": size} if size else {}) \
        | ({"width": float(thick.group(1))} if thick else {}) | ({"fill": True} if filled else {})
    x0, y0, wide, high = _area()
    if verb == "write":
        place = _place(words, known)
        text = " ".join(words.texts()) or words.rest.strip()
        if not text:
            raise LookupError('nothing to write: pen write "words"')
        big = size or 24.0
        item |= {"text": text, "size": big, "bubble": not (color or plain or big > 60)}
        item |= place or {}
        if "x" not in item and not (called and any(i["id"].lower() == called.lower() for i in known)):
            item |= {"x": x0 + wide / 2, "y": y0 + high * .1, "anchor": "top", "place": "top"}
        return [item]
    if verb == "list":
        place = _place(words, known)
        texts = words.texts()
        if len(texts) < 2:
            raise LookupError('pen list "title" "first" "second" …')
        item |= {"kind": "list", "title": texts[0], "items": [{"text": t, "done": False} for t in texts[1:]]}
        item |= place or {"x": wide * .97, "y": high * .4, "anchor": "right", "place": "right"}
        return [item]
    if verb in ("circle", "arrow", "line", "stroke"):
        return _shape(verb, words, item, known)
    if verb == "square":
        return [_square(words, item, known)]
    if verb == "box":
        return [_box(words, item, known)]
    if verb == "clock":
        return _whole_clock(words, item, called, known)
    if verb in ("ring", "ticks", "hand"):
        return _clock(verb, words, item, called, known)
    raise LookupError(f"pen has no {verb!r}. " + GRAMMAR)


def _square(words: _Words, item: dict[str, Any], known: list[dict[str, Any]]) -> dict[str, Any]:
    """As wide as it is high, whatever corners were given: "a big square" was drawn 652 wide and 366 high (2026-12-26)."""
    if m := words.take(rf"({_POINT}) (?:to )?({_POINT})"):
        (x1, y1), (x2, y2) = _point(m.group(1)), _point(m.group(2))
        (x, y), side = ((x1 + x2) / 2, (y1 + y2) / 2), min(abs(x2 - x1), abs(y2 - y1))
    elif m := words.take(rf"(?:\bat )?({_POINT}),? (?:(?:with )?(?:a )?side (?:of )?)?(\d+(?:\.\d+)?)"):
        (x, y), side = _point(m.group(1)), _long(float(m.group(2)))
    else:
        return _box(words, item, known)
    x0, y0, wide, high = _area()
    side = max(4.0, min(side, wide - 20, high - 20))
    x, y = min(max(x, x0 + side / 2 + 5), x0 + wide - side / 2 - 5), min(max(y, y0 + side / 2 + 5), y0 + high - side / 2 - 5)
    return item | {"kind": "box", "x": x - side / 2, "y": y - side / 2, "w": side, "h": side} | _label(words)


def _box(words: _Words, item: dict[str, Any], known: list[dict[str, Any]]) -> dict[str, Any]:
    item["kind"] = "box"
    if m := words.take(rf"({_POINT}) (?:to )?({_POINT})"):
        (x1, y1), (x2, y2) = _point(m.group(1)), _point(m.group(2))
        label, page = _label(words), getattr(_PAGE, "box", None) is not None
        if label.get("text") and page and x2 > x1 and y2 < y1 and (like := [i for i in known if i["kind"] == "box" and i.get("text") and abs(i["w"] - x2 + x1) < 6]) \
                and not any(abs(i["h"] - y1 + y2) < 6 for i in like):
            y2 = y1 + like[-1]["h"]  # a slip ("880,630 1000,500" under a row of boxes 50 high, 2026-12-24): it begins where the first corner is, as high as the others
        item = item | {"x": min(x1, x2), "y": min(y1, y2), "w": abs(x2 - x1), "h": abs(y2 - y1)}
        if label.get("text") and page:
            asked = item["x"], item["y"], item["w"], item["h"]
            there = next((i for i in known if i["kind"] == "box" and i.get("aimed") and _bare(i.get("text")) == _bare(label["text"]) and all(abs(p - q) < 6 for p, q in zip((*i["aimed"], i["w"], i["h"]), asked))), None)
            item["x"], item["y"] = (there["x"], there["y"]) if there else _off_the_others(item, [i for i in known if _bare(i.get("text")) != _bare(label["text"])])  # asked for again: where it went
            if (item["x"], item["y"]) != asked[:2]:
                item["aimed"] = list(asked[:2])
        return item | label
    if m := words.take(r"(?:\b(?:around|round) )?(#\d+)"):
        x, y, w, h = _box_of(words, m.group(1), known)
        return item | {"x": x - 6, "y": y - 6, "w": w + 12, "h": h + 12} | _label(words)
    near = _place(words, known)
    label = _label(words)
    size = item.get("size", 18.0)
    lines = [len(line) * size * 0.58 for line in label.get("text", "").split("\n")]
    w = min(260.0, max(120.0, max(lines) + 36))
    h = max(60.0, sum(1 + line // max(1.0, w - 20) for line in lines) * size * 1.3 + 30)
    (x0, y0, wide, high), page = _area(), getattr(_PAGE, "box", None) is not None
    taken = [_extent(i) for i in known if i["kind"] in ("box", "circle", "text")]

    lines = [bit for i in known if i["kind"] == "arrow" for bit in zip(i["points"], i["points"][1:])]

    def clear_of(x: float, y: float) -> bool:
        return not any(_through(a, b, (x, y, w, h), 6) for a, b in lines)

    def apart(x: float, y: float) -> bool:
        return not any(x < bx + bw + 14 and bx < x + w + 14 and y < by + bh + 14 and by < y + h + 14 for bx, by, bw, bh in taken)

    def free(x: float, y: float) -> bool:
        return x0 + 8 <= x and x + w <= x0 + wide - 8 and (y0 + 8 if page else 40) <= y and y + h <= y0 + high - 8 and apart(x, y)
    if near:
        x, y = _corner(near, w, h)
        if near["anchor"] in ("left", "right"):  # the next one there goes below it, else beside it
            tries = [(x, y)] + sorted([(x, at) for _, by, _, bh in taken for at in (by + bh + 22, by - h - 22)], key=lambda t: abs(t[1] - y))
        else:
            rows = [y + n * (h + 22) * (-1 if near["anchor"] == "above" else 1) for n in range(3)]  # (a full row: the next one)
            tries = [(x, y)] + sorted([(at, row) for row in rows for bx, _, bw, _ in [(x, 0, 0, 0), *taken] for at in ((bx + bw + 28, bx - w - 28) if bw else (x,))],
                                      key=lambda t: (abs(t[1] - y), abs(t[0] - x)))
    else:
        tries = [(x0 + wide * (.2 + .19 * column), y0 + high * (.24 + .16 * row)) for row in range(4) for column in range(4)]
        tries += [(x0 + 12 + (w + 28) * column, y0 + 44 + (h + 28) * row) for row in range(int(high // (h + 28)) + 1) for column in range(int(wide // (w + 28)) + 1)]
    x, y = next((at for at in tries if free(*at) and clear_of(*at)), None) or next((at for at in tries if free(*at)), None) or next((at for at in tries if page and apart(*at)), tries[0])  # (a page goes on beyond its window)
    return item | {"x": x, "y": y, "w": w, "h": h} | label


def _off_the_others(item: dict[str, Any], known: list[dict[str, Any]]) -> tuple[float, float]:
    """Where a box with words goes that was aimed partly at another one: as near as there is room. One inside the other is meant so. (2026-12-24: the
    seventh box of a diagram lay on the corner of the first.)"""
    x, y, w, h = _extent(item)
    boxes = [_extent(i) for i in known if i["kind"] in ("box", "circle") and i.get("text")]
    if any(all(abs(p - q) < 6 for p, q in zip(b, (x, y, w, h))) for b in boxes):  # the same box with other words: in its place
        return x, y

    room = lambda a, b: min(b[0] - a[0], b[1] - a[1], a[0] + a[2] - b[0] - b[2], a[1] + a[3] - b[1] - b[3])

    def holds(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> bool:
        """b is a part of a: with room around it, or a is a frame with more in it, or their words stand clear of each other. ("Clicks and keys" lay along three
        sides of "Understands video" and over its words: neither could be read, 2026-12-24.)"""
        return room(a, b) >= 6 or room(a, b) > -1 and (sum(room(a, c) > -1 for c in [*boxes, (x, y, w, h)] if c != a) > 1
                                                       or not (b[0] < a[0] + a[2] / 2 < b[0] + b[2] and abs(b[1] + b[3] / 2 - a[1] - a[3] / 2) < 18))
    frames = [b for b in boxes if holds(b, (x, y, w, h))]
    boxes = [b for b in boxes if b not in frames and not holds((x, y, w, h), b)]
    level = lambda a, b, n: any(abs(p - q) <= 3 for p in (a[n], a[n] + a[n + 2]) for q in (b[n], b[n] + b[n + 2]))
    touched = lambda at, gap: [b for b in boxes if at[0] < b[0] + b[2] + gap and b[0] < at[0] + w + gap and at[1] < b[1] + b[3] + gap and b[1] < at[1] + h + gap]

    def meant(b: tuple[float, float, float, float]) -> bool:
        """The cells of a table, the rooms of a plan, the layers of a stack touch along a line; cards on a pile cover each other for the most part."""
        across, down = min(x + w, b[0] + b[2]) - max(x, b[0]), min(y + h, b[1] + b[3]) - max(y, b[1])
        if across <= 8 or down <= 8:
            n, a = 1 if across <= down else 0, (x, y, w, h)
            within = lambda a, b: a[n] >= b[n] - 3 and a[n] + a[n + 2] <= b[n] + b[n + 2] + 3
            return level(a, b, n) or min(across, down) <= 3 and (within(a, b) or within(b, a))  # (the cells in the middle, under a header over all of them)
        alike = abs(w - b[2]) < 6 and abs(h - b[3]) < 6
        return across * down > min(w * h, b[2] * b[3]) / 2 and (alike or abs(x - b[0]) > 3 and abs(y - b[1]) > 3)
    x0, y0, wide, high = _area()
    near, outside = touched((x, y), 4), max((x0 - x) / max(w, 1), (x + w - x0 - wide) / max(w, 1), (y + h - y0 - high) / max(h, 1))  # (0.1: a tenth of it cannot be seen)
    if all(meant(b) for b in near) and (near or outside < .25 or w > wide or h > high):
        return x, y
    tries = [(min(max(x, x0 + 8), x0 + wide - w - 8), min(max(y, y0 + 8), y0 + high - h - 8))] + [at for bx, by, bw, bh in boxes for at in ((bx - w - 18, y), (bx + bw + 18, y), (x, by - h - 18), (x, by + bh + 18))]
    tries = [at for at in tries if not touched(at, 10) and x0 + 8 <= at[0] <= x0 + wide - w - 8 and y0 + 8 <= at[1] <= y0 + high - h - 8 and math.dist(at, (x, y)) < 240]
    lines = [bit for i in known if i["kind"] == "arrow" for bit in zip(i["points"], i["points"][1:])]
    remarks = [_extent(i) for i in known if i["kind"] == "text" and not i.get("group")]

    def crossed(at: tuple[float, float]) -> bool:
        return any(_through(p, q, (*at, w, h), 4) for p, q in lines) or any(at[0] < r[0] + r[2] + 4 and r[0] < at[0] + w + 4 and at[1] < r[1] + r[3] + 4 and r[1] < at[1] + h + 4 for r in remarks)
    leaves = lambda at: sum(room(b, (*at, w, h)) <= -1 for b in frames)  # how many of the frames it was aimed into
    cut = lambda at: any(room(b, (*at, w, h)) <= -1 and at[0] < b[0] + b[2] and b[0] < at[0] + w and at[1] < b[1] + b[3] and b[1] < at[1] + h for b in frames)
    if all(leaves(at) or crossed(at) for at in tries):  # no good room beside the others: anywhere on the page
        tries += [at for column in range(24) for row in range(24) if x0 + 8 <= (at := (x0 + 8 + column * wide / 24, y0 + 8 + row * high / 24))[0] <= x0 + wide - w - 8
                  and at[1] <= y0 + high - h - 8 and not touched(at, 10)]
    return min(tries, key=lambda at: (leaves(at), cut(at), crossed(at), math.dist(at, (x, y))), default=(x, y))


def _label(words: _Words) -> dict[str, Any]:
    texts = words.texts()
    return {"text": texts[0]} if texts else {}


def _edge(box: tuple[float, float, float, float], to: tuple[float, float], gap: float = 5.0) -> list[float]:
    """The point on this box's border on the way to that point."""
    x, y, w, h = box
    cx, cy = x + w / 2, y + h / 2
    dx, dy = to[0] - cx, to[1] - cy
    if not dx and not dy:
        return [cx, cy]
    part = min((w / 2 + gap) / abs(dx) if dx else 9e9, (h / 2 + gap) / abs(dy) if dy else 9e9)
    return [cx + dx * part, cy + dy * part]


def _through(a: Any, b: Any, box: tuple[float, float, float, float], more: float = 0.0) -> bool:
    """Does the line from a to b cross this box (or come nearer than that)?"""
    x, y, w, h = box
    begins, ends = 0.0, 1.0
    for at, to, low, high in ((a[0], b[0], x - more, x + w + more), (a[1], b[1], y - more, y + h + more)):
        if abs(to - at) < 1e-6:
            if not low < at < high:
                return False
            continue
        first, last = sorted(((low - at) / (to - at), (high - at) / (to - at)))
        begins, ends = max(begins, first), min(ends, last)
    return ends - begins > 1e-6


def _covers(a: Any, b: Any, line: list[Any]) -> bool:
    """Does the straight line from a to b lie on this other one, for most of its length?"""
    def far(p: tuple[float, float], c: Any, d: Any) -> float:
        dx, dy = d[0] - c[0], d[1] - c[1]
        part = max(0.0, min(1.0, ((p[0] - c[0]) * dx + (p[1] - c[1]) * dy) / ((dx * dx + dy * dy) or 1)))
        return math.hypot(p[0] - c[0] - part * dx, p[1] - c[1] - part * dy)
    spots = [(a[0] + (b[0] - a[0]) * n / 10, a[1] + (b[1] - a[1]) * n / 10) for n in range(11)]
    return sum(any(far(p, c, d) < 9 for c, d in zip(line, line[1:])) for p in spots) > 5


def _way(one: tuple[float, float, float, float], other: tuple[float, float, float, float], known: list[dict[str, Any]]) -> list[list[float]]:
    """From one box to another: straight; beside an arrow that is there between the two already; round the boxes in between."""
    middle = [(b[0] + b[2] / 2, b[1] + b[3] / 2) for b in (one, other)]
    down, up = other[1] - one[1] - one[3] > 12, one[1] - other[1] - other[3] > 12
    if down:  # one above the other: from its lower side to the other's upper side
        points = [[middle[0][0], one[1] + one[3] + 4], [middle[1][0], other[1] - 4]]
    elif up:
        points = [[middle[0][0], one[1] - 4], [middle[1][0], other[1] + other[3] + 4]]
    else:
        points = [_edge(one, middle[1]), _edge(other, middle[0])]
    apart = lambda a, b: a[0] >= b[0] + b[2] or b[0] >= a[0] + a[2] or a[1] >= b[1] + b[3] or b[1] >= a[1] + a[3]
    boxes = [(_extent(i), i["kind"]) for i in known if i["kind"] in ("box", "circle")]
    boxes = [(b, kind) for b, kind in boxes if apart(b, one) and apart(b, other)]  # (one round them, or on them, cannot be gone round)
    lines = [i["points"] for i in known if i["kind"] in ("arrow", "path") and not i.get("group") and len(i.get("points") or ()) > 1]
    between = [line for line in lines if {n for p in (line[0], line[-1]) for n, (x, y, w, h) in enumerate((one, other)) if x - 10 < p[0] < x + w + 10 and y - 10 < p[1] < y + h + 10} == {0, 1}]
    side = 0 if down or up else 1  # it moves along the sides where it begins and ends
    room = min(one[2 + side], other[2 + side]) / 2 - 8
    for by in (0, 18, -18, 36, -36):
        moved = [[p[0] + by * (side == 0), p[1] + by * (side == 1)] for p in points]
        if abs(by) <= max(0, room) and not any(_covers(*moved, line) for line in between) and not any(_through(*moved, b, 7 if by else -.15 * b[2] if kind == "circle" else 2) for b, kind in boxes):
            return moved
    return _round(one, other, [b for b, _ in boxes], lines, [_extent(i) for i in known if i["kind"] == "text"]) or points


def _round(one: tuple[float, float, float, float], other: tuple[float, float, float, float], boxes: list[tuple[float, float, float, float]], lines: list[Any],
           texts: list[tuple[float, float, float, float]]) -> list[list[float]] | None:
    """The best way from a side of one box to a side of another, in upright and level bits: short, with few bends, a little beside the boxes
    it passes, and not on or across another arrow or words when that can be helped. None when there is none."""
    gap, bend, none = 14.0, 40.0, float("inf")
    (x0, y0, wide, high), page = _area(), getattr(_PAGE, "box", None) is not None
    low, most = (x0 + 8, y0 + 8 if page else 40.0), (x0 + wide - 8, y0 + high - 8)
    grid: list[list[float]] = []  # where it may run: x of the upright bits, y of the level ones
    for n in (0, 1):
        at = [b[n] + b[n + 2] / 2 for b in (one, other)] + [v for b in (one, other) for far in (gap, 2 * gap) for v in (b[n] - far, b[n] + b[n + 2] + far)]
        at += [v for b in boxes for v in (b[n] - gap, b[n] + b[n + 2] + gap)]
        beside = {p[n] + far for line in lines for a, b in zip(line, line[1:]) if abs(a[n] - b[n]) < 9 for p in (a, b) for far in (-12, 12)}
        at += [v for v in beside if all(not b[n] - 2 * gap < v < b[n] + b[n + 2] + 2 * gap for b in (one, other))]
        grid.append([])
        for v in sorted(at):
            if (page or low[n] <= v <= most[n]) and (not grid[n] or v - grid[n][-1] > 1):  # (a page goes on beyond its window)
                grid[n].append(v)
    xs, ys = grid
    if not xs or not ys:
        return None
    more: dict[tuple[int, int, int], float] = {}  # what the bit right of a point (0) or below it (1) costs beyond its length
    for box, near, cost in [(b, 0, bend) for b in texts] + [(b, gap / 2, none) for b in boxes] + [(b, gap - 4, none) for b in (one, other)]:
        (i, i2), (j, j2) = ((bisect.bisect_right(grid[n], box[n] - near), bisect.bisect_left(grid[n], box[n] + box[n + 2] + near)) for n in (0, 1))
        more.update({(a, b, 0): cost for a in range(max(0, i - 1), i2) for b in range(j, j2)})
        more.update({(a, b, 1): cost for a in range(i, i2) for b in range(max(0, j - 1), j2)})
    for a, b in ((a, b) for line in lines for a, b in zip(line, line[1:])):
        for n in (0, 1):  # n 0: level bits on each y; 1: upright ones on each x
            runs, across = grid[n], grid[1 - n]
            for row, at in enumerate(across):
                costs = []
                if abs(a[1 - n] - b[1 - n]) < 9:
                    if abs(at - (a[1 - n] + b[1 - n]) / 2) < 9:  # on top of it
                        begins, ends = sorted((a[n], b[n]))
                        costs = [(k, 8 * (min(ends, runs[k + 1]) - max(begins, runs[k]))) for k in range(len(runs) - 1) if runs[k] < ends and runs[k + 1] > begins]
                elif min(a[1 - n], b[1 - n]) < at < max(a[1 - n], b[1 - n]):  # across it
                    costs = [(bisect.bisect(runs, a[n] + (b[n] - a[n]) * (at - a[1 - n]) / (b[1 - n] - a[1 - n])) - 1, 30.0)]
                for k, cost in costs:
                    key = (k, row, 0) if n == 0 else (row, k, 1)
                    more[key] = more.get(key, 0.0) + cost

    def doors(box: tuple[float, float, float, float]) -> dict[tuple[int, int], tuple[tuple[int, int], list[float]]]:
        """A point before each side: which way is out there, and where the arrow touches."""
        x, y, w, h = box
        found = {}
        for out in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            before, touches = ([x + w / 2 + out[0] * (w / 2 + far), y + h / 2 + out[1] * (h / 2 + far)] for far in (gap, 4))
            i, j = (min(range(len(grid[n])), key=lambda k: abs(grid[n][k] - before[n])) for n in (0, 1))
            if abs(xs[i] - before[0]) <= 1 and abs(ys[j] - before[1]) <= 1 and not any(_through(touches, before, b, gap / 2) for b in boxes):
                found[i, j] = out, [touches[0], ys[j]] if out[0] else [xs[i], touches[1]]
        return found
    starts, goals = doors(one), doors(other)
    left = lambda i, j: max(other[0] - gap - xs[i], xs[i] - other[0] - other[2] - gap, 0) + max(other[1] - gap - ys[j], ys[j] - other[1] - other[3] - gap, 0)
    line = [(left(*at), 0.0, (*at, *out), None) for at, (out, _) in starts.items()]
    heapq.heapify(line)
    came: dict[Any, Any] = {}
    while line:
        _, cost, now, before = heapq.heappop(line)
        if now in came:
            continue
        came[now] = before
        i, j, dx, dy = now
        if not dx and not dy:  # there
            way = [goals[i, j][1]]
            while before:
                way.append([xs[before[0]], ys[before[1]]])
                last, before = before, came[before]
            way.append(starts[last[:2]][1])
            way.reverse()
            return [p for n, p in enumerate(way) if n in (0, len(way) - 1) or not any(way[n - 1][k] == p[k] == way[n + 1][k] for k in (0, 1))]
        first = before is None
        if (i, j) in goals and (dx, dy) != (out := goals[i, j][0]):
            straight = (dx, dy) == (-out[0], -out[1])
            cost_there = cost + (0 if straight else 4 * bend)  # (a bend right before the tip leaves no room for its head)
            heapq.heappush(line, (cost_there, cost_there, (i, j, 0, 0), now))
        for ax, ay in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            to = i + ax, j + ay
            if (ax, ay) == (-dx, -dy) or not (0 <= to[0] < len(xs) and 0 <= to[1] < len(ys)) or (*to, ax, ay) in came:
                continue
            extra = more.get((min(i, to[0]), min(j, to[1]), 0 if ax else 1), 0.0)
            if extra == none:
                continue
            long = abs(xs[to[0]] - xs[i]) + abs(ys[to[1]] - ys[j])
            outside = not (low[0] <= xs[to[0]] <= most[0] and low[1] <= ys[to[1]] <= most[1])
            so_far = cost + long * (3 if outside else 1) + extra + (0 if (ax, ay) == (dx, dy) else bend * (1.5 if first else 1))
            heapq.heappush(line, (so_far + left(*to), so_far, (*to, ax, ay), now))
    return None


def _beside(points: list[list[float]], one: tuple[float, float, float, float], other: tuple[float, float, float, float], label: str = "", along: float = .5) -> dict[str, Any]:
    """Where the words of an arrow go: at the middle of its longest bit, clear of the line, on the outer side when it is not just the line between the two."""
    a, b = max(zip(points, points[1:]), key=lambda bit: math.dist(*bit))
    x, y, dx, dy = a[0] + (b[0] - a[0]) * along, a[1] + (b[1] - a[1]) * along, abs(a[0] - b[0]), abs(a[1] - b[1])
    off = [at - (one[n] + one[n + 2] / 2 + other[n] + other[n + 2] / 2) / 2 for n, at in enumerate((x, y))]
    if dx < dy:  # steep: next to it
        side = -1 if off[0] < -9 else 1
        return {"x": x + side * (9 + 10 * dx / dy), "y": y, "anchor": "left" if side > 0 else "right"}
    if len(points) == 2 and max(map(len, label.split("\n"))) * 8.3 > dx - 8 and dy < 30:  # no room between the two: above them
        return {"x": x, "y": min(one[1], other[1]) - 12, "anchor": "center"}
    away = min(34.0, dy / max(dx, 1.0) * len(label) * 15 * .55 / 2)  # a sloping line runs through words that are only just above it
    return {"x": x, "y": y + (13 + away if off[1] > 9 else -12 - away), "anchor": "center"}


def _shape(verb: str, words: _Words, item: dict[str, Any], known: list[dict[str, Any]]) -> list[dict[str, Any]]:
    item["kind"] = {"stroke": "path", "line": "path"}.get(verb, verb)
    if verb != "circle" and (m := words.take(r"(?:\bfrom )?(#\d+|\0\d+\0) (?:to|and) (#\d+|\0\d+\0)")):  # from one thing to another
        one, other = (_box_of(words, m.group(n), known) for n in (1, 2))
        item["points"], texts = _way(one, other, known), words.texts()
        words_at: dict[str, Any] = {}
        if texts:
            lie = [_extent(i) for i in known if i["kind"] in ("text", "box", "circle")]
            lines = [bit for i in known if i.get("points") and not i.get("group") for bit in zip(i["points"], i["points"][1:])]

            def in_the_way(at: dict[str, Any]) -> int:
                x, y, w, h = _extent({"kind": "text", "text": texts[0], "size": 15.0} | at)
                return 2 * sum(x < bx + bw and bx < x + w and y < by + bh and by < y + h for bx, by, bw, bh in lie) + sum(_through(a, b, (x, y, w, h), 0) for a, b in lines)
            words_at = min((_beside(item["points"], one, other, texts[0], along) for along in (.5, .35, .65, .22, .78)), key=in_the_way)  # not on the words of another arrow
            item["tie"] = f"tie{random.getrandbits(40):x}"
        return [item] + ([{"id": "", "kind": "text", "tie": item["tie"], "text": texts[0], "size": 15.0, "bubble": False} | words_at
                          | ({"color": item["color"]} if "color" in item else {})] if texts else [])
    around = words.take(r"(?:\b(?:around|round|to|at) )?(#\d+)")
    points = [_point(p) for p in re.findall(_POINT, words.rest)]
    after = re.sub("\0\\d+\0", " ", re.sub(_POINT, " ", words.rest))  # (without the marks of the quoted texts: they are numbers too)
    around = around.group(1) if around else None
    if around is None and not points and (m := words.take("(\0\\d+\0)")):  # words on the screen
        around = m.group(1)
    texts = words.texts()
    if texts:
        item["text"] = texts[0]
    if around is not None:
        x, y, w, h = _box_of(words, around, known)
        if verb == "circle":
            return [item | {"x": x + w / 2, "y": y + h / 2, "r": w / 2 + 14, "h": h + 24}]
        # an arrow to it, from the side with more room
        x0, y0, wide, high = _area()
        left, up = x + w / 2 > x0 + wide / 2, y + h / 2 > y0 + high / 2
        tip = (x + w * (.25 if left else .75), y - 4 if up else y + h + 4)
        return [item | {"points": [[tip[0] + (-90 if left else 90), tip[1] + (-80 if up else 80)], list(tip)]}]
    if verb == "circle":
        if not points:
            raise LookupError("circle x,y radius")
        m = re.search(r"\b(\d+(?:\.\d+)?)\b", after)
        return [item | {"x": points[0][0], "y": points[0][1], "r": max(4.0, _long(float(m.group(1)))) if m else 40.0}]
    if len(points) < 2:
        raise LookupError(f"{verb} x1,y1 x2,y2")
    return [item | {"points": [list(p) for p in points]}]


def _long(pixels: float) -> float:
    """A length in the last screenshot -> on the screen."""
    shot = S["D"].last_shot
    return pixels / _scale() if shot is None else pixels / (shot[0] * shot[2])


def _clock(verb: str, words: _Words, item: dict[str, Any], called: str, known: list[dict[str, Any]] = ()) -> list[dict[str, Any]]:
    """What goes round a middle: words, marks, a hand."""
    far = r"(?:radius|r|reach|length)" if verb == "hand" else r"(?:radius|r)"  # Haiku writes "radius 120", as anybody would (2026-12-24: each such clock was refused)
    m = words.take(rf"(?:\bat )?({_POINT}),?(?: (?:with |of )*{far}\b[ =:]*| )(\d+(?:\.\d+)?)")
    if m is None and (at := words.take(rf"(?:\bat )?({_POINT})")) and (long := words.take(rf"\b{far}\b[ =:]*(\d+(?:\.\d+)?)") or words.take(r"(?<![\w\"“])(\d+(?:\.\d+)?)(?! ?(?:degrees|°))")):
        middle, reach = at.group(1), long.group(1)
    elif m is not None:
        middle, reach = m.groups()
    else:
        raise LookupError({"ring": 'ring x,y radius 95 "12" "1" "2" …', "ticks": "ticks x,y radius 110 [60] [long 8]", "hand": "hand x,y length 60 hour"}[verb])
    (cx, cy), r = _point(middle), _long(float(reach))
    rims = [i for i in known if i.get("whole") and i["kind"] == "circle" and not i["id"].endswith(("middle", "face")) and math.dist((i["x"], i["y"]), (cx, cy)) < i["r"] * (1 if verb == "hand" else .3)]
    if rims:  # what belongs to a clock that is there turns about its middle, however well that was aimed at
        rim = min(rims, key=lambda i: math.dist((i["x"], i["y"]), (cx, cy)))
        cx, cy, item = rim["x"], rim["y"], item | {"whole": rim["whole"]}
    part = "" if item.get("whole", "clock") == "clock" else item["whole"] + " "
    group = called or f"{verb} {round(cx)},{round(cy)},{round(r)}"
    if verb != "ring":
        words.texts()  # (their marks are numbers too)

    def at(turn: float, far: float) -> list[float]:
        return [cx + math.sin(turn) * far, cy - math.cos(turn) * far]
    if verb == "hand":
        if words.take(r"\b(?:tapered|pointed)\b"):
            item = item | {"tapered": True}
        unit = words.take(r"\b(hour|minute|second)s?\b")
        if rims and unit and "width" not in item:  # as thick as those of a whole clock
            item = item | {"width": max(2.0, round(rim["r"] / {"hour": 18, "minute": 28, "second": 80}[unit.group(1).lower()], 1))}
        angle = words.take(r"(-?\d+(?:\.\d+)?)(?: degrees)?")
        now = time.localtime()
        turn = math.radians(float(angle.group(1))) if angle else 2 * math.pi * {
            "hour": (now.tm_hour % 12 + now.tm_min / 60) / 12, "minute": (now.tm_min + now.tm_sec / 60) / 60, "second": now.tm_sec / 60}[unit.group(1).lower() if unit else "hour"]
        return [item | {"id": called or (f"{part}{unit.group(1).lower()} hand" if unit else "hand"), "kind": "hand" if unit and not angle else "path", "points": [[cx, cy], at(turn, r)]}
                | ({"text": unit.group(1).lower()} if unit and not angle else {})]
    if verb == "ring":
        texts = words.texts()
        if not texts:
            raise LookupError('ring x,y radius "12" "1" "2" …')
        ring = [item | {"id": f"{group} {n} {t}", "group": group, "text": t, "size": item.get("size", 24.0), "bubble": False, "color": item.get("color", ""), "anchor": "center"}
                | dict(zip("xy", at(2 * math.pi * n / len(texts), r))) for n, t in enumerate(texts)]
        if rims:
            _off_the_marks([*known, *ring], rim)
        return ring
    long = words.take(r"\blong (\d+(?:\.\d+)?)")
    alike = words.take(r"\b(?:all )?(?:alike|equal|the same)\b")
    count = words.take(r"\b(\d{1,3})\b")
    count, long = min(120, max(1, int(count.group(1)))) if count else 60, _long(float(long.group(1))) if long else 8.0
    group += f" {count}" if count != 60 and not called else ""  # (12 marks took the places of the first 12 minutes)
    hour = lambda n: count == 60 and n % 5 == 0 and not alike  # the marks of the hours stay bold among the minutes (they went when "the minute ticks" came, 2026-12-24)
    return [item | {"id": f"{group} {n}", "group": group, "kind": "path", "width": item.get("width", 2.0) * (2.2 if hour(n) else 1),
                    "points": [at(2 * math.pi * n / count, r), at(2 * math.pi * n / count, r - long * (1.7 if hour(n) else 1))]} for n in range(count)]


def _as_hand(item: dict[str, Any], known: list[dict[str, Any]]) -> None:
    """A line from the middle of a clock that has its hour and minute hands is the second hand, and is called so. Without its name
    "make the second hand move" found none, and drew another beside it (2026-12-24)."""
    if item["id"] or len(item.get("points") or ()) != 2:
        return
    for rim in (i for i in known if i.get("whole") == "clock" and i["kind"] == "circle" and _bare(i["id"]).endswith("rim")):
        near = [n for n, p in enumerate(item["points"]) if math.dist(p, (rim["x"], rim["y"])) < rim["r"] * .1]
        names = {_bare(i["id"]) for i in known if i.get("points") and math.dist(i["points"][0], (rim["x"], rim["y"])) < rim["r"] * .1}
        if len(near) == 1 and rim["r"] * .4 < math.dist(*item["points"]) < rim["r"] * 1.05 and {"hour hand", "minute hand"} <= names and "second hand" not in names:
            item["id"], item["points"] = "second hand", item["points"][::-1] if near[0] else item["points"]
            return


def _tell_time(hands: list[dict[str, Any]]) -> None:
    """Two hands in degrees, the short one where the hour hand stands now and the long one where it cannot stand with that: they wanted the time it is, and
    it was worked out wrongly (at 11:06 the minute hand on the 6, 2026-12-24)."""
    if len(hands) < 2:
        return
    long = lambda i: math.dist(*i["points"])
    turn = lambda i: math.degrees(math.atan2(i["points"][1][0] - i["points"][0][0], i["points"][0][1] - i["points"][1][1])) % 360
    off = lambda a, b: abs((a - b + 180) % 360 - 180)
    short, other = sorted(hands, key=long)[:2]
    now = time.localtime()
    hour, minute = (now.tm_hour % 12 + now.tm_min / 60) * 30, (now.tm_min + now.tm_sec / 60) * 6
    if off(turn(short), hour) > 4 or off(turn(other), turn(short) % 30 * 12) <= 15 or off(turn(other), minute) <= 9:
        return
    for item, degrees, unit in ((short, hour, "hour"), (other, minute, "minute")):
        (x, y), far = item["points"][0], long(item)
        item["points"][1] = [x + math.sin(math.radians(degrees)) * far, y - math.cos(math.radians(degrees)) * far]
        item["id"] = f"{unit} hand" if item["id"] == "hand" else item["id"]


def _whole_clock(words: _Words, item: dict[str, Any], called: str, known: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Rim, minute marks (every fifth one bolder), numbers, hands and the middle, in measures that go together. Each part has its name, so that it can
    be changed by itself: rim, ticks, numbers, hour hand, minute hand, middle."""
    off = ""
    while m := words.take(r"\b(?:without|no)\b(?:[ ,]*\b(?:and|or|the|any|a|without|no|second|seconds|minute|hour|numbers?|numerals|digits|hands?|ticks?|marks?)\b)+"):
        off += " " + m.group(0).lower()
    bare = {"number": re.search(r"number|numeral|digit", off), "tick": re.search(r"tick|mark", off), "hand": re.search(r"(?<!second )(?<!minute )(?<!hour )hand", off)}
    seconds = words.take(r"\b(?:with )?(?:a |the )?seconds?(?: hand)?\b") and "second" not in off
    far = words.take(r"\b(?:(?:with|of|a) )*(radius|r|diameter)\b(?: of)?[ =:]*(\d+(?:\.\d+)?)")
    x0, y0, wide, high = _area()
    r = _long(float(far.group(2))) / (2 if far.group(1).lower() == "diameter" else 1) if far else min(wide, high) * .36
    if m := words.take(rf"({_POINT}),? (?:to )?({_POINT})"):  # from corner to corner
        (x1, y1), (x2, y2) = _point(m.group(1)), _point(m.group(2))
        cx, cy, r = (x1 + x2) / 2, (y1 + y2) / 2, r if far else min(abs(x2 - x1), abs(y2 - y1)) / 2
    elif m := words.take(rf"(?:\bat )?\(?({_POINT})\)?"):
        cx, cy = _point(m.group(1))
        if not far and (m := words.take(r"(?<![\w.])(\d+(?:\.\d+)?)(?![\w.])")):
            r = _long(float(m.group(1)))
    elif place := _place(words, known):
        cx, cy = (at + r for at in _corner(place, 2 * r, 2 * r))
        cx, cy = max(x0 + r + 8, min(cx, x0 + wide - r - 8)), max(max(y0, 32) + r + 8, min(cy, y0 + high - r - 8))
    else:
        cx, cy = x0 + wide / 2, y0 + high / 2
    here, look = f"{round(cx)},{round(cy)},{round(r)}", {k: v for k, v in item.items() if k == "color"}

    face = look
    if item.get("fill") and not getattr(_PAGE, "box", None):  # over the screen the fill is the whole color: its parts in black or white
        red, green, blue = (int((item.get("color") or COLORS["red"])[n:n + 2], 16) for n in (1, 3, 5))
        look = {"color": COLORS["black" if .3 * red + .59 * green + .11 * blue > 150 else "white"]}
    elif item.get("fill"):  # (in the page the fill is pale: they stay dark)
        look = {}

    def spot(turn: float, far: float) -> list[float]:
        return [cx + math.sin(turn) * far, cy - math.cos(turn) * far]
    names = {i["whole"]: i for i in known if i.get("whole") and i["kind"] == "circle" and not i.get("fill")}
    whole = called or next((n for n, i in names.items() if math.dist((i["x"], i["y"]), (cx, cy)) < 14), "") or next(n for n in ("clock", *(f"clock {k}" for k in range(2, 99))) if n not in names)
    part = "" if whole == "clock" else f"{whole} "  # (two clocks: each has its own hands)
    out: list[dict[str, Any]] = [face | {"id": f"{part}rim", "kind": "circle", "x": cx, "y": cy, "r": r, "width": max(2.0, round(r / 45))} | ({"fill": True} if item.get("fill") else {})]
    if not bare["tick"]:
        for n in range(60):
            turn, fifth = math.pi * n / 30, n % 5 == 0
            out.append(look | {"id": f"ticks {here} {n}", "group": f"ticks {here}", "kind": "path", "width": max(1.5, round(r / (40 if fifth else 90), 1)),
                               "points": [spot(turn, r * .95), spot(turn, r * (.86 if fifth else .91))]})
    if not bare["number"]:
        out += [look | {"id": f"ring {here} {n} {n or 12}", "group": f"ring {here}", "kind": "text", "text": str(n or 12), "size": item.get("size", max(9.0, r * .17)), "bubble": False,
                        "anchor": "center"} | {"color": look.get("color", "")} | dict(zip("xy", spot(math.pi * n / 6, r * .72))) for n in range(12)]
    if not bare["hand"]:
        now = time.localtime()
        for unit, turn, far, thick in (("hour", (now.tm_hour % 12 + now.tm_min / 60) / 12, .46, 18), ("minute", (now.tm_min + now.tm_sec / 60) / 60, .78, 28), ("second", now.tm_sec / 60, .84, 80))[:3 if seconds else 2]:
            out.append(look | {"id": f"{part}{unit} hand", "kind": "hand", "text": unit, "width": max(2.0, round(r / thick, 1)), "points": [[cx, cy], spot(2 * math.pi * turn, r * far)]}
                       | ({"color": COLORS["red"]} if unit == "second" else {}))
        out.append(look | {"id": f"{part}middle", "kind": "circle", "x": cx, "y": cy, "r": max(3.0, r * .035), "fill": True})
    return [i | {"whole": whole} for i in out]


def _off_the_marks(known: list[dict[str, Any]], rim: dict[str, Any], touched: Any = None) -> None:
    """The numbers of a clock stand inside its minute marks and its rim (2026-12-24: Haiku put them right onto the marks). Outside the rim they are meant so.
    touched: only when one of these parts was."""
    middle, whole = (rim["x"], rim["y"]), rim.get("whole")
    marks = [i for i in known if i.get("whole") == whole and _MANY["ticks"](i) and i.get("points")]
    numbers = [i for i in known if i.get("whole") == whole and _MANY["numbers"](i)]
    if not numbers or touched is not None and not any(touched(i) for i in numbers + marks):
        return
    far = [math.dist(middle, (i["x"], i["y"])) for i in numbers]
    half = max(max(_extent(i)[2] * abs(i["x"] - middle[0]), _extent(i)[3] * abs(i["y"] - middle[1])) / (2 * f) for i, f in zip(numbers, far) if f > 1) if max(far) > 1 else 0
    room = min([math.dist(middle, p) for i in marks for p in i["points"]] or [rim["r"]]) - half - 5
    if marks and min(far) - half > max(math.dist(middle, p) for i in marks for p in i["points"]) and (max(far) + half <= rim["r"] or min(far) - half >= rim["r"]):
        return  # outside the marks, all of them, and not on the rim: meant so
    if room > rim["r"] * .3 and room < max(far) < rim["r"] + half * .5:
        for i in numbers:
            i["x"], i["y"] = (m + (i[k] - m) * room / max(far) for m, k in zip(middle, "xy"))


# ---------------------------------------------------------------- into an Excalidraw page


_OWN: dict[tuple[Any, str], str] = {}  # what got a color by itself in this request: "the 12 mark red", and then "the ticks black" means the others (2026-12-25)
_GROUPS = ("ticks", "numbers", "hands")


def _own_color(line: str, called: str | None, chosen: list[dict[str, Any]] | None, known: list[dict[str, Any]]) -> None:
    """After a change: a single mark, number or hand keeps the color it was given in this request when all of them get another."""
    if not chosen or not re.search(rf"\b(?:{'|'.join(COLORS)})\b|#[0-9a-f]{{6}}\b", re.sub(r'"[^"]*"', " ", line), re.I):
        return
    key = lambda i: (i.get("whole"), i["id"])
    group = next((g for g in _GROUPS if re.fullmatch(rf"(?:all )?(?:the )?{g}", _bare(called))), None)
    if group:
        many = [i for i in known if _MANY[group](i)]
        had = [i for i in many if key(i) in _OWN]
        for i in had if len(had) < len(many) else ():
            i["color"] = _OWN[key(i)]
    elif len(chosen) == 1 and chosen[0].get("color") and any(_MANY[g](chosen[0]) for g in _GROUPS):
        _OWN[key(chosen[0])] = chosen[0]["color"]


def _as_face(item: dict[str, Any], known: list[dict[str, Any]]) -> None:
    """A filled circle about the middle of a clock that is there is its face: a part of it, under its marks, its numbers and its hands."""
    if item["kind"] != "circle" or not item.get("fill") or item.get("whole") or item.get("text"):
        return
    for rim in known:
        if rim.get("whole") and rim["kind"] == "circle" and _bare(rim["id"]).endswith("rim") and math.dist((rim["x"], rim["y"]), (item["x"], item["y"])) < rim["r"] * .1 and rim["r"] * .25 <= item["r"] <= rim["r"] * 1.05:
            item |= {"id": rim["id"][:-3] + "face", "whole": rim["whole"], "x": rim["x"], "y": rim["y"]}
            return


def merge(commands: list[str]) -> list[str]:
    """Sketch commands in a row go in as one paste."""
    out: list[str] = []
    _OWN.clear()
    for command in commands:
        if re.match(r"\s*sketch\s", command, re.I) and out and re.match(r"\s*sketch\s", out[-1], re.I):
            out[-1] += "\n" + command.strip()
        else:
            out.append(command)
    return out


def _zoom(text: str = "") -> float | None:
    """How far the page is zoomed in: its button says "110%"; 0 when nothing is on it. text: the listing of the window, when it was read already."""
    try:
        if not text:
            text = " ".join(f'"{e.name or ""}" "{e.value or ""}"' for e in S["D"].snapshot(timeout_s=0.4).elements)
        if re.search(r"Pick a tool|Your drawings are saved in your browser", text):
            return 0.0
        found = re.findall(r'"\s*(?:\w+\s?: ?)?(\d{2,4})\s?%\s*"', text)  # ("Zoom: 110%" is all that the real window tells: taken for 100 %, the numbers of a clock were deleted instead of its ticks, 2026-12-24)
        return min(30.0, max(0.1, int(found[-1]) / 100)) if found else None
    except Exception:
        return None


def _stretch(item: dict[str, Any], by: float, mx: float, my: float) -> None:
    """The page was zoomed: the same thing is elsewhere on the screen now, and bigger."""
    for name, middle in (("x", mx), ("y", my)):
        if name in item:
            item[name] = middle + (item[name] - middle) * by
    for name in ("w", "h", "r"):
        if name in item:
            item[name] *= by
    if item["kind"] in SIZES:
        item["size"] = item.get("size", SIZES[item["kind"]]) * by
    if item.get("aimed"):
        item["aimed"] = [mx + (item["aimed"][0] - mx) * by, my + (item["aimed"][1] - my) * by]
    if item.get("points"):
        item["points"] = [[mx + (x - mx) * by, my + (y - my) * by] for x, y in item["points"]]


def drawn(zoom: float | None = None) -> list[dict[str, Any]]:
    """What blackbird has sketched into the page in front, so that "the Whisper box" can be found. zoom: as it is now."""
    try:
        kept = json.loads((S["LIVE_DIR"] / "sketch.json").read_text())
    except (OSError, ValueError):
        return []
    window = S["D"].target()
    if window is None or zoom == 0 or kept.get("pid") != window.pid or time.time() - kept.get("at", 0) > 3600:
        return []
    by = (zoom or kept.get("zoom") or 1.0) / (kept.get("zoom") or 1.0)
    if abs(by - 1) > 0.004 and (box := getattr(window, "box", None)):
        bars = 90 if box[1] > 10 else 0  # of the browser; it zooms about the middle of the page
        for item in kept["items"]:
            _stretch(item, by, box[0] + box[2] / 2, box[1] + (box[3] + bars) / 2)
    return kept["items"]


def _pale(color: str) -> str:
    return "#" + "".join(f"{round(255 - (255 - int(color[i:i + 2], 16)) * .28):02x}" for i in (1, 3, 5))


def elements(made: list[dict[str, Any]], zoom: float = 1.0) -> list[dict[str, Any]]:
    """The same things as Excalidraw keeps them."""
    out: list[dict[str, Any]] = []
    groups: dict[str, str] = {}  # a ring of numbers is one thing there too

    def one(kind: str, x: float, y: float, w: float, h: float, **more: Any) -> dict[str, Any]:
        out.append({"id": f"sky{random.getrandbits(48):x}", "type": kind, "x": x, "y": y, "width": w, "height": h, "angle": 0, "strokeColor": "#1e1e1e",
                    "backgroundColor": "transparent", "fillStyle": "solid", "strokeWidth": 2, "strokeStyle": "solid", "roughness": 0, "opacity": 100, "groupIds": [],
                    "frameId": None, "roundness": None, "seed": random.getrandbits(30), "version": 1, "versionNonce": random.getrandbits(30), "isDeleted": False,
                    "boundElements": [], "updated": 1, "link": None, "locked": False} | more)
        return out[-1]

    def text(words: str, x: float, y: float, w: float, h: float, size: float, color: str, inside: dict[str, Any] | None = None) -> None:
        made = one("text", x, y, w, h, text=words, originalText=words, fontSize=size, fontFamily=2, textAlign="center", verticalAlign="middle" if inside else "top",
                   containerId=inside["id"] if inside else None, lineHeight=1.25, autoResize=True, strokeColor=color)
        if inside:
            inside["boundElements"] = [{"type": "text", "id": made["id"]}]

    def bar(a: list[float], b: list[float], wide: float, tapered: bool, **more: Any) -> None:
        """A thick line as a filled shape. Excalidraw cuts a line that is much thicker than its frame is large: the hands of a clock, made "much thicker", became
        two black blocks (2026-12-24). Tapered: a clock's hand, wide at the back, narrow at its tip, a little beyond the middle."""
        far = math.dist(a, b) or 1.0
        ux, uy = (b[0] - a[0]) / far, (b[1] - a[1]) / far
        back, tail, tip = (min(far * .18, wide * 1.6), wide / 2, wide * .27) if tapered else (0.0, wide / 2, wide / 2)
        x0, y0 = a[0] - ux * back, a[1] - uy * back
        corners = [(x0 - uy * tail, y0 + ux * tail), (b[0] - uy * tip, b[1] + ux * tip), (b[0] + uy * tip, b[1] - ux * tip), (x0 + uy * tail, y0 - ux * tail)]
        (sx, sy), xs, ys = corners[0], [p[0] for p in corners], [p[1] for p in corners]
        one("line", sx, sy, max(xs) - min(xs), max(ys) - min(ys), points=[[x - sx, y - sy] for x, y in [*corners, corners[0]]], strokeWidth=1, polygon=True, startBinding=None, endBinding=None,
            lastCommittedPoint=None, startArrowhead=None, endArrowhead=None, **more)
    for item in made:
        color, kind, first = item.get("color") or "#1e1e1e", item["kind"], len(out)
        x, y, w, h = _extent(item)
        if kind in ("box", "circle"):
            shape = one("rectangle" if kind == "box" else "ellipse", x, y, w, h, strokeColor=color, strokeWidth=item.get("width", 2),
                        backgroundColor=(color if kind == "circle" and w < 60 and not item.get("text") else _pale(color)) if item.get("fill") else "transparent", roundness={"type": 3} if kind == "box" else None)
            if item.get("text"):
                size, lines = item.get("size", 18.0), 1 + item["text"].count("\n")
                text(item["text"], x + 5, y + h / 2 - size * .62 * lines, w - 10, size * 1.25 * lines, size, "#1e1e1e", shape)
        elif kind == "text" and not item["text"]:
            continue  # an empty place in a ring
        elif kind == "text":
            text(item["text"], x, y, w, h, item.get("size", 24.0), color)
        elif kind != "arrow" and len(item.get("points") or []) == 2 and (item.get("tapered") or item.get("width", 2) > 14):
            bar(*item["points"], item.get("width", 2), bool(item.get("tapered")), strokeColor=color, backgroundColor=color)
        elif item.get("points"):
            x0, y0 = item["points"][0]
            one("arrow" if kind == "arrow" else "line", x0, y0, w, h, points=[[px - x0, py - y0] for px, py in item["points"]], strokeColor=color,
                strokeWidth=item.get("width", 2), startBinding=None, endBinding=None, lastCommittedPoint=None, startArrowhead=None,
                endArrowhead="arrow" if kind == "arrow" else None)
        else:
            raise LookupError("a list is only for the pen")
        if item.get("group"):
            for part in out[first:]:
                part["groupIds"] = [groups.setdefault(item["group"], f"sky{random.getrandbits(48):x}")]
    if zoom != 1.0:
        for part in out:
            for name in ("x", "y", "width", "height", "fontSize"):
                if name in part:
                    part[name] /= zoom
            if "points" in part:
                part["points"] = [[x / zoom, y / zoom] for x, y in part["points"]]
    return out


def _outline(item: dict[str, Any]) -> list[tuple[float, float]]:
    """Points of it that can be clicked."""
    x, y, w, h = _extent(item)
    if item["kind"] == "box":
        return [(x + w * a, y + h * b) for a, b in ((.25, 0), (.75, 0), (0, .5), (1, .5), (.25, 1), (.75, 1), (.4, 0), (.6, 1), (0, .3), (1, .7), (.12, 0), (.88, 1))]
    if item["kind"] == "circle":
        return [(x + w / 2 + math.cos(turn) * (w / 2 + out), y + h / 2 + math.sin(turn) * (h / 2 + out)) for out in (0, 4) for turn in ((n * 24 + 3) * math.pi / 180 for n in range(15))]  # between the marks of a clock, or just outside
    if points := item.get("points"):
        return [(a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t) for t in (.5, .7, .35, .85, .2, .95, .05) for a, b in zip(points, points[1:])]
    return [(x + w * a, y + h * b) for a, b in ((.5, .5), (.3, .5), (.7, .5), (.15, .5), (.85, .5), (.5, .3))]


def _hits(at: tuple[float, float], item: dict[str, Any], more: float = 7.0) -> bool:
    """Would a click there take this one?"""
    (px, py), (x, y, w, h) = at, _extent(item)
    if not (x - more <= px <= x + w + more and y - more <= py <= y + h + more):
        return False
    if item["kind"] == "box":
        return bool(item.get("fill")) or min(abs(px - x), abs(px - x - w), abs(py - y), abs(py - y - h)) < more or bool(item.get("text")) and abs(py - y - h / 2) < 16
    if item["kind"] == "circle":
        far = math.hypot((px - x - w / 2) / max(w / 2, 1), (py - y - h / 2) / max(h / 2, 1))
        return far < 1 and bool(item.get("fill")) or abs(far - 1) * min(w, h) / 2 < more
    if points := item.get("points"):
        def away(a: Any, b: Any) -> float:
            dx, dy = b[0] - a[0], b[1] - a[1]
            t = max(0.0, min(1.0, ((px - a[0]) * dx + (py - a[1]) * dy) / ((dx * dx + dy * dy) or 1)))
            return math.hypot(px - a[0] - t * dx, py - a[1] - t * dy)
        return any(away(a, b) < more for a, b in zip(points, points[1:]))
    return bool(item.get("text"))


_LINE = ("path", "hand", "arrow")


def _take_off(gone: list[dict[str, Any]], rest: list[dict[str, Any]], depth: dict[int, int]) -> list[dict[str, Any]]:
    """Click each on a spot where nothing else lies, and delete it, as you would. Returns those that could not be got at."""
    x0, y0, wide, high = _area()
    hands, left, seen = S["D"].actuator, [], set()
    hands.press_keys(["esc"])
    hands.press_keys(["v"])  # the tool that selects
    for item in reversed(gone):  # (the uppermost first: at twelve one hand hides the other)
        if item.get("group"):  # one click takes all of it
            if item["group"] in seen:
                continue
            seen.add(item["group"])
        unit = [i for i in gone if i is item or item.get("group") and i.get("group") == item["group"]]
        top = max(depth.get(id(i), 0) for i in unit)  # (the face of something filled catches the click only when it lies above)
        others = [i if depth.get(id(i), 0) > top or not i.get("fill") else i | {"fill": False} for i in [*rest, *gone] if not any(i is u for u in unit)]
        spots = [at for i in unit for at in _outline(i) if i["kind"] != "text" or i.get("text")]
        on = [at for at in spots if x0 < at[0] < x0 + wide and y0 - 60 < at[1] < y0 + high]
        spot = None
        if item.get("fill") and item["kind"] in ("box", "circle"):  # its face takes the click, whatever lies under it (the dot in the middle of a clock)
            (x, y, w, h), above = _extent(item), [i for i in others if depth.get(id(i), 0) > top]
            face = [(x + w * a, y + h * b) for a, b in ((.5, .5), (.35, .35), (.65, .65), (.35, .65), (.65, .35), (.5, .25), (.5, .75), (.25, .5), (.75, .5))]
            spot = next((at for at in face if x0 < at[0] < x0 + wide and y0 - 60 < at[1] < y0 + high and not any(_hits(at, i, 7.0) for i in above)), None)
        spot = spot or next((at for more in (9.0, 7.0, 5.0, 2.5) for at in on if not any(_hits(at, i, more) for i in others)), None)
        if spot is None and item["kind"] in _LINE:  # nowhere alone, but on top: a click right on a line takes the uppermost (the second hand on the minute hand, 2026-12-24 at 22:00)
            above = [i for i in others if depth.get(id(i), 0) > top]
            spot = next((at for more in (9.0, 7.0, 5.0, 2.5) for at in on if not any(_hits(at, i, more) for i in above)), None)
        if spot is None:
            left += unit
            continue
        hands.click(round(spot[0]), round(spot[1]))
        time.sleep(0.05)
        hands.press_keys(["backspace"])
        time.sleep(0.03)
        gone = [i for i in gone if not any(i is u for u in unit)]
    return left


def _keep_the_hours(new: list[dict[str, Any]], old: list[dict[str, Any]]) -> None:
    """Sixty marks where sixty are: the bars of the hours stay as thick and as long as they were. ("Add the minute ticks" came as "ticks ... 60 long 4 width 1",
    and the thick bars Haiku had just made for a railway clock were thin lines, 2026-12-25.) Not when all were alike, or are wanted alike."""
    def in_order(ring: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return sorted(ring, key=lambda i: int(i["id"].rsplit(" ", 1)[1]))
    try:
        new, old = in_order(new), in_order(old)
    except (IndexError, ValueError):
        return
    thick, long = lambda i: float(i.get("width", 2.0)), lambda i: math.dist(*i["points"][:2])
    if thick(old[0]) < 1.5 * thick(old[1]) or thick(new[0]) < 1.5 * thick(new[1]):
        return
    for was, now in zip(old[::5], new[::5]):
        now["width"] = max(thick(now), thick(was))
        if 0 < long(now) < long(was):
            (x, y), (x2, y2) = now["points"][:2]
            now["points"] = [[x, y], [x + (x2 - x) * long(was) / long(now), y + (y2 - y) * long(was) / long(now)]]


def _instead(made: list[dict[str, Any]], known: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """What stays when this comes: the hours stand once round a clock, and so do its marks. (2026-12-24: Haiku drew the whole clock and then a ring of its own,
    a little larger, and every number stood there twice.) The minutes outside the hours, or 13 to 24 inside, are a second ring and stay."""
    def rings(items: list[dict[str, Any]]) -> list[tuple[str, list[dict[str, Any]], list[str], tuple[float, float], float]]:
        """The rings among them: (numbers or marks, its parts, what they say, its middle, how far they are from it)."""
        groups: dict[str, list[dict[str, Any]]] = {}
        for i in items:
            if i.get("group") and (i["kind"] == "text" or _MANY["ticks"](i) and i.get("points")):
                groups.setdefault(i["group"], []).append(i)
        found = []
        for ring in groups.values():
            said = [i["text"] for i in ring if _MANY["numbers"](i)]
            if len(ring) < 3 or ring[0]["kind"] == "text" and len(said) < 3:  # (words round a clock are none)
                continue
            at = [(i["x"], i["y"]) if i["kind"] == "text" else i["points"][0] for i in ring]
            middle = sum(p[0] for p in at) / len(at), sum(p[1] for p in at) / len(at)
            found.append(("numbers" if ring[0]["kind"] == "text" else "marks", ring, said, middle, sum(math.dist(p, middle) for p in at) / len(at)))
        return found
    if len(made) < 3 or not (new := rings(made)):
        return known
    for kind, ring, _, middle, _ in rings(known):
        for kind2, ring2, _, middle2, _ in new:
            if kind == kind2 == "marks" and len(ring) == len(ring2) == 60 and math.dist(middle, middle2) < 14:
                _keep_the_hours(ring2, ring)
    hours = lambda said: all(re.fullmatch(r"1[0-2]|[1-9]|[IVX]{1,4}", t) for t in said)
    gone = {id(i) for kind, ring, said, middle, far in rings(known) for kind2, ring2, said2, middle2, far2 in new if kind == kind2 and math.dist(middle, middle2) < 14
            and (abs(far - far2) < 18 and (kind == "numbers" or len(ring) == len(ring2)) or kind == "numbers" and hours(said) and hours(said2)) for i in ring}
    return [i for i in known if id(i) not in gone]


def _same(new: dict[str, Any], old: dict[str, Any]) -> bool:
    """Is this drawn there already? What is asked for again takes its place instead of lying on top of it."""
    if new["kind"] != old["kind"] and not {new["kind"], old["kind"]} <= {"hand", "path"}:
        return False
    if new.get("group") or old.get("group"):
        return new.get("group") == old.get("group") and new["id"] == old["id"]
    if new.get("fill") and old.get("whole") and _bare(old["id"]).endswith("rim") and not _bare(new["id"]).endswith("rim"):
        return False  # a face in a color, for a clock that is there: its rim stays
    a, b = _extent(new), _extent(old)
    if new["kind"] == "text":
        return _bare(new["text"]) == _bare(old["text"]) and math.hypot(a[0] + a[2] / 2 - b[0] - b[2] / 2, a[1] + a[3] / 2 - b[1] - b[3] / 2) < max(16.0, a[3] * .7)
    if new.get("points") and old.get("points"):
        if new["id"].endswith(" hand"):
            return new["id"] == old["id"] and math.dist(new["points"][0], old["points"][0]) < 14
        return len(new["points"]) == len(old["points"]) and all(math.dist(p, q) < 6 for p, q in zip(new["points"], old["points"]))
    return all(abs(p - q) < 6 for p, q in zip(a, b))


_MANY = {"hands": lambda i: i["kind"] == "hand" or re.search(r"\bhand(?: \d+)?$", i["id"]) is not None, "numbers": lambda i: i["kind"] == "text" and re.fullmatch(r"\d{1,2}|[IVX]{1,4}", i.get("text") or "") is not None,
         "ticks": lambda i: str(i.get("group", "")).startswith("ticks"), "arrows": lambda i: i["kind"] == "arrow", "boxes": lambda i: i["kind"] == "box", "lines": lambda i: i["kind"] == "path" and not i.get("group"),
         "circles": lambda i: i["kind"] == "circle", "labels": lambda i: i["kind"] == "text", "all": lambda i: True, "everything": lambda i: True}


def _meant(known: list[dict[str, Any]], name: str) -> list[dict[str, Any]]:
    """What "the hands", "the numbers", "Part 1" or "it" are in the page."""
    plain = re.sub(r"^(?:all |every(?: one of)? |both )?(?:of )?(?:the |my |its )?", "", _bare(name))
    exact = [i for i in known if plain and plain in (_bare(i["id"]), _bare(i.get("text")))]
    if not exact and (test := _MANY.get(plain) or _MANY.get(plain + "s" if plain in ("tick", "number") else "")) and (found := [i for i in known if test(i)]):
        return [i for i in known if any(i is f or i.get("tie") and i["tie"] == _tie(f, name) for f in found)]
    if not exact and (found := _mark_at(known, name) or _whole(known, name)):
        return found
    one = _named(known, name if any(_bare(name) in (_bare(i["id"]), _bare(i.get("text"))) for i in known) else plain)
    return [i for i in known if i is one or one.get("group") and i.get("group") == one["group"] or i.get("tie") and i["tie"] == _tie(one, name)]


def _tools_there(window: Any) -> bool | None:
    """Has the page its tools yet? Its title comes before them, and what is pasted in between is lost. None: the page cannot be read."""
    try:
        S["D"].snapshot(window=window)
        return S["D"].reader.on_page >= 5
    except Exception:
        return None


_SEEN: dict[str, Any] = {}  # the page whose tools have been there, and the one that was given up once


def _page() -> Any:
    """The window with Excalidraw in front. Only one that was opened a moment ago, or that nothing was drawn into yet, is looked at first."""
    desk, began, at = S["D"], time.time(), S["RECENT"]["at"]
    try:  # opened by blackbird itself, while this is its tool server
        at = max(at, time.monotonic() - time.time() + float((S["LIVE_DIR"] / "page.at").read_text()))
    except (OSError, ValueError):
        pass
    opened = time.monotonic() - at
    loading = "the Excalidraw page is still loading, so nothing was drawn. Try the same again in a moment"

    def loads(now: Any) -> bool:
        return now is None or S["still_loading"](now.title)

    def wait(test, seconds: float) -> None:
        S["_until"](lambda: S["stopped_since"](began) or test(), seconds)
        if S["stopped_since"](began):
            raise S["Stopped"]
    window, waited = desk.target(), False
    if loads(window) and (opened < 10 or window is not None and "excalidraw" in window.title.lower()):  # (Chrome names a tab by its address until the page has a title)
        wait(lambda: not loads(desk.target()), 6.0)
        window, waited = desk.target(), True
    if window is None or "excalidraw" not in window.title.lower():
        raise LookupError("sketch draws into Excalidraw, and that is not in front (open excalidraw.com, or use pen)")
    if loads(window):
        raise LookupError(loading)
    page, new = (window.pid, round(at)), waited or opened < 10
    if waited or _SEEN.get("page") != page and (new or not drawn()):
        t0, last = time.monotonic(), [False]

        def ready() -> bool:
            last[0] = _tools_there(window)
            return last[0] or last[0] is None and time.monotonic() - t0 > 0.7
        wait(ready, 5.0 if new else 1.5)
        if new and last[0] is False and _SEEN.get("gave_up") != page:  # (the second time it goes in all the same: not every page can be counted)
            _SEEN["gave_up"] = page
            raise LookupError(loading)
        _SEEN["page"] = page
    return window


# one command per line; a line break inside a quoted label belongs to the label
_LINES = re.compile(r'''(?:"(?:(?!\n\s*sketch\s)(?:[^"\\]|\\.))*"|“(?:(?!\n\s*sketch\s)[^”])*”|[^\n])+''', re.I | re.S)


def sketch(commands: str) -> str:
    """Draw these into the Excalidraw page in front, in one go."""
    window = _page()
    if box := getattr(window, "box", None):  # below the browser's bars and Excalidraw's own tools
        bars = min(150.0, box[3] / 3)
        _PAGE.box = (float(box[0]), box[1] + bars, float(box[2]), box[3] - bars)
    try:
        return _sketch(commands, window)
    finally:
        _PAGE.box = None


def _sketch(commands: str, window: Any) -> str:
    zoom = _zoom()
    known = drawn(zoom)
    zoom, empty = zoom or 1.0, zoom == 0 or not known  # (the address bar tells Chrome's own zoom, "Zoom: 110%", even when nothing of the page was read)
    page = {id(i): (i, copy.deepcopy(i)) for i in known}  # as it is there now
    hands: list[dict[str, Any]] = []
    for line in filter(None, (re.sub(r"^\s*sketch\s+", "", part, flags=re.I).strip() for part in _LINES.findall(commands))):
        verb, _, rest = line.partition(" ")
        if verb.lower() == "new":
            known, page = [], {}
            continue
        if verb.lower() in ("erase", "remove", "delete", "clear"):
            words = _Words(rest)
            for name in words.texts() or [words.rest or ("all" if verb.lower() == "clear" else "it")]:
                gone = _meant(known, name)
                known = [i for i in known if not any(i is g for g in gone)]
            continue
        if verb.lower() == "change":
            words = _Words(rest)
            called = _begins_with(words, known) or next(iter(re.findall(r"^(?:the |all the )?(?:%s)\b" % "|".join(_MANY), words.rest, re.I)), "")
            if called and words.rest.lower().startswith(called.lower()):
                words.rest = words.rest[len(called):].strip()
            chosen = _meant(known, called) if called else None
            name, how = _changer(words, known, called, chosen)
            known = how(known)
            _own_color(rest, name, chosen if chosen is not None else _meant(known, name) if name else None, known)
            continue
        made = _made(verb.lower(), _Words(rest), known)
        for item in made if verb.lower() == "hand" else ():  # erased and drawn anew: it keeps its shape (refined hands were plain bars again when the second hand was to move, 2026-12-26)
            if item.get("points") and any(was["id"] == item["id"] and was.get("tapered") and math.dist(was["points"][0], item["points"][0]) < 14 for _, was in page.values() if was.get("points")):
                item["tapered"] = True
        for item in made if verb.lower() == "hand" else ():
            if item.get("color") and item["color"] != COLORS["black"]:
                _OWN[item.get("whole"), item["id"]] = item["color"]
        if verb.lower() == "circle" and len(made) == 1:
            _as_face(made[0], known)
            known = [i for i in known if not (made[0].get("whole") and i.get("whole") == made[0]["whole"] and i["id"] == made[0]["id"])]  # another color: in its place
        if verb.lower() in ("line", "stroke") and len(made) == 1:
            _as_hand(made[0], known)
        known = [i for i in known if verb.lower() != "clock" or i.get("whole") != made[0]["whole"]]  # the same clock again: in its place, all of it
        known = _instead(made, known)
        hands += [i for i in made if verb.lower() == "hand" and i["kind"] == "path"]
        for item in made:
            item["id"] = item["id"] or str(item.get("text") or item["kind"])[:40]
            if item["kind"] == "text" and not item.get("group"):  # a remark that would run off the page: a little to the side
                (x, _, w, _), (x0, _, wide, _) = _extent(item), _area()
                _move(item, max(0.0, x0 + 12 - x) - max(0.0, x + w - x0 - wide + 12) if w < wide - 24 else 0.0, 0.0)
            known = [*(i for i in known if not _same(item, i)), item]
    named = [i for i in known if i["kind"] in ("box", "circle") and i.get("text")]
    if len(named) == 1 and id(named[0]) not in page and named[0]["kind"] == "box" and re.fullmatch(r"(?:(?:big|large|small|empty|plain) )*(?:square|rectangle)", _bare(named[0]["text"])):
        del named[0]["text"]  # what it is, not what is to be read in it (among others with names it is a name: Shape, Circle, Square)
    clocks: dict[tuple[int, int], list[dict[str, Any]]] = {}
    for item in hands:  # (clocks for three cities: each has its own)
        clocks.setdefault(tuple(round(v) for v in item["points"][0]), []).append(item)
    for one in clocks.values():
        _tell_time(one)
    for rim in [i for i in known if i.get("whole") and i["kind"] == "circle" and _bare(i["id"]).endswith("rim")]:
        _off_the_marks(known, rim, lambda i: id(i) not in page or i != page[id(i)][1])
    now = {id(i): i for i in known}
    changed = {k for k, (item, was) in page.items() if k not in now or item != was}
    for k in [k for k in page if k in changed and k in now and now[k].get("fill")]:  # it is pasted on top: what lies on it goes in anew, after it
        x, y, w, h = _extent(now[k])
        on = [i for i in known if i is not now[k] and id(i) in page and (e := _extent(i))[2] * e[3] < w * h and x < e[0] + e[2] and e[0] < x + w and y < e[1] + e[3] and e[1] < y + h]
        changed |= {id(i) for i in on}
        first = min([n for n, i in enumerate(known) if i is now[k] or any(i is o for o in on)])
        known = [*known[:first], now[k], *(i for i in known[first:] if i is not now[k])]
    for face in [i for i in known if id(i) not in page and i.get("whole") and i["kind"] == "circle" and _bare(i["id"]).endswith("face")]:  # under all that is on the clock, whatever of it sticks out
        x, y, w, h = _extent(face)
        on = [i for i in known if i is not face and (i.get("whole") == face["whole"] and not (_bare(i["id"]).endswith("rim") and i["r"] > face["r"] + 1)
                                                     or (e := _extent(i))[2] * e[3] < w * h and x <= e[0] and e[0] + e[2] <= x + w and y <= e[1] and e[1] + e[3] <= y + h)]
        changed |= {id(i) for i in on if id(i) in page}
        first = min([n for n, i in enumerate(known) if i is face or any(i is o for o in on)])
        known = [*known[:first], face, *(i for i in known[first:] if i is not face)]
    again = {was["group"] for k, (_, was) in page.items() if k in changed and was.get("group")}  # one click takes the whole ring: all of it is drawn anew
    changed |= {k for k, (_, was) in page.items() if was.get("group") in again and was.get("group")}
    order = list(page)
    for k in [k for k in order if k in changed and page[k][1]["kind"] in _LINE and not page[k][1].get("group")]:
        line, over = _outline(page[k][1]), [o for o in order[order.index(k) + 1:] if o not in changed and page[o][1]["kind"] in _LINE and not page[o][1].get("group")]
        on = {o: {n for n, at in enumerate(line) if _hits(at, page[o][1], 2.5)} for o in over}
        if line and len(set().union(*on.values())) == len(line):  # another covers all of it (the minute hand, once an hour): no click reaches it before that one is
            changed |= {o for o in over if len(on[o]) * 2 > len(line)}  # off as well. (The old hour hand stayed under it at midnight, 2026-12-24.)
    gone, made = [was for k, (_, was) in page.items() if k in changed], [i for i in known if id(i) not in page or id(i) in changed]
    for new in [i for i in made if id(i) not in page]:  # exactly what was there: leave it
        twin = next((g for g in gone if not g.get("group") and {k: v for k, v in g.items() if k not in ("id", "tie", "aimed")} == {k: v for k, v in new.items() if k not in ("id", "tie", "aimed")}), None)
        if twin is not None:
            gone, made = [g for g in gone if g is not twin], [i for i in made if i is not new]
    if not made and not gone:
        return "nothing to sketch" if not page else "it is like that already"
    depth = {id(i): n for n, pair in enumerate(page.values()) for i in pair}
    stuck = _take_off(gone, [i for i in known if not any(i is m for m in made)], depth) if gone else []
    known = [i for i in known if not any(i is m for m in made)] + stuck + made  # as they lie in the page: what is pasted is on top
    said = f"erased {len(gone) - len(stuck)}" + (f", {len(stuck)} could not be got at" if stuck else "") if gone and not made else f"sketched {len(made)}"

    def keep() -> str:
        (S["LIVE_DIR"] / "sketch.json").write_text(json.dumps({"pid": window.pid, "at": time.time(), "zoom": zoom, "items": known[-1500:]}, ensure_ascii=False))
        return said
    if not made:
        return keep()
    parts = elements(made, zoom)
    boxes = [_extent(i) for i in made] + [_drawn_at(e, zoom) for e in parts if e.get("polygon")]  # (a tapered hand goes a little beyond the middle)
    left, top = min(b[0] for b in boxes), min(b[1] for b in boxes)
    right, bottom = max(b[0] + b[2] for b in boxes), max(b[1] + b[3] for b in boxes)
    x0, y0, wide, high = _area()
    x, y = (left + right) / 2, (top + bottom) / 2
    corner = x < x0 + 230 or x > x0 + wide - 110  # (its buttons at the bottom left and right)
    to = min(max(x, x0 + 20), x0 + wide - 20), min(max(y, y0 + 10), y0 + high - (60 if corner else 12))  # on the canvas: elsewhere the paste is lost
    if to != (x, y):
        for item in made:
            _move(item, to[0] - x, to[1] - y)
    if empty:  # its welcome lies in the middle of an empty page, and what is pasted over that is lost (2026-12-24); with another tool it goes
        S["D"].actuator.press_keys(["esc"])
        S["D"].actuator.press_keys(["h"])
        time.sleep(0.06)
    S["MAC"].mouse("move", to[0] - 3, to[1] - 3)
    S["MAC"].mouse("move", *to)  # Excalidraw puts the middle of what is pasted under the pointer
    time.sleep(0.05)
    S["paste_text"](json.dumps({"type": "excalidraw/clipboard", "elements": parts, "files": {}}))
    time.sleep(0.18)
    S["D"].actuator.press_keys(["esc"])  # nothing stays selected
    return keep()


def there() -> str:
    """For Haiku: what is drawn already, by name, with places as in a screenshot of the usual size."""
    out, k = [], _scale()
    eyes, window = S.get("EYES"), S["D"].target()
    board = window is not None and "excalidraw" in (window.title or "").lower()
    if board and (box := getattr(window, "box", None)):
        bars = min(150.0, box[3] / 3)
        x0, y0, x1, y1 = (round(v * k) for v in (box[0], box[1] + bars, box[0] + box[2], box[1] + box[3] - 20))
        out.append(f"(The free part of the Excalidraw page: {x0},{y0} to {x1},{y1}, its middle {(x0 + x1) // 2},{(y0 + y1) // 2}. Use it: one thing alone, a square or a clock, is "
                   f"{round((y1 - y0) * .8)} across, unless they say small, and what goes into another thing fills most of it.)")
    for where, now in (("On the screen, by the pen", items()), ("Sketched in Excalidraw", drawn(_zoom(str((getattr(eyes, "cache", None) or {}).get("text") or " "))) if board else [])):
        names, groups = [], set()
        for item in now:
            if (whole := item.get("whole")) and whole not in groups:
                groups.add(whole)
                x, y, w, h = _around([i for i in now if i.get("whole") == whole])
                names.append(f"{whole!r} (all of it: rim, ticks, numbers, hands) {round(x * k)},{round(y * k)} to {round((x + w) * k)},{round((y + h) * k)}")
            if item.get("group"):
                if item["group"] in groups:
                    continue
                groups.add(item["group"])
                unit = [i for i in now if i.get("group") == item["group"]]
                (x, y, w, h), said = _around(unit), " ".join(str(i.get("text") or "") for i in unit).strip()
                called = f"'numbers' ({said})" if said and all(map(_MANY["numbers"], unit)) else f"'ticks' ({len(unit)}; one alone: 'tick 12')" if item["group"].startswith("ticks") else repr(item["group"]) + (f" ({said[:60]})" if said else "")
                names.append(f"{called} {round(x * k)},{round(y * k)} to {round((x + w) * k)},{round((y + h) * k)}")
                continue
            x, y, w, h = _extent(item) if item["kind"] != "list" else (item.get("x", 0), item.get("y", 0), 0, 0)
            names.append(repr(item.get("group") or item["id"]) + f" {item['kind']} {round(x * k)},{round(y * k)} to {round((x + w) * k)},{round((y + h) * k)}")
        if names:
            out.append(f"({where}: " + "; ".join(names[-40:]) + ".)")
    return "\n".join(out)


def _begins_with(words: _Words, known: list[dict[str, Any]]) -> str:
    """The name of something drawn at the start of a command, taken out first: it may hold a place or a color ("Top scores", "red")."""
    names = {" ".join(str(i[k]).split()) for i in known for k in ("id", "group", "text", "title", "whole") if i.get(k)}
    found = [(m.group(), words.rest[m.end():].strip()) for name in sorted(names, key=len, reverse=True) if name and (m := re.match(re.escape(name) + r"(?=\s|$)", words.rest, re.I))]
    if not found:
        return ""
    name, words.rest = next((f for f in found if f[1]), found[0])  # the longest that leaves something to do
    return name


SIZES = {"text": 24.0, "list": 16.0, "box": 18.0, "circle": 18.0}  # of the words, as blackbird-pen draws them when none is given


def _around(unit: list[dict[str, Any]]) -> tuple[float, float, float, float]:
    boxes = [_extent(i) for i in unit]
    x, y = min(b[0] for b in boxes), min(b[1] for b in boxes)
    return x, y, max(b[0] + b[2] for b in boxes) - x, max(b[1] + b[3] for b in boxes) - y


def _settle(unit: list[dict[str, Any]], left: float, top: float, roof: float = 40.0) -> None:
    """All of it to there, or as near as it is on the screen (or the page)."""
    (x, y, w, h), (x0, y0, wide, high) = _around(unit), _area()
    left, top = max(x0 + 8, min(left, x0 + wide - w - 8)), max(roof, y0 + 8 * (y0 > 0), min(top, y0 + high - h - 8))
    for item in unit:
        _move(item, left - x, top - y)


def _grow(unit: list[dict[str, Any]], by: float, roof: float = 40.0) -> None:
    """Bigger or smaller about the middle, as far as the screen goes; a text stays where it is, and a clock's hand turns where it did."""
    x, y, w, h = _around(unit)
    if unit[0].get("whole") and unit[0].get("group") and all(i.get("group") == unit[0]["group"] for i in unit):  # the numbers or marks of a clock: they stay in its rim
        for item in unit:
            if item["kind"] == "text":
                item["size"] = min(400.0, max(9.0, item.get("size", 24.0) * by))
            else:
                a, b = item["points"]
                item["points"], item["width"] = [a, [a[0] + (b[0] - a[0]) * by, a[1] + (b[1] - a[1]) * by]], round(item.get("width", 2.0) * by, 1)
        return
    turns = all(i["kind"] == "hand" for i in unit)
    mx, my = unit[0]["points"][0] if turns else (x + w / 2, y + h / 2)
    fits = by > 1 and not turns and not (len(unit) == 1 and unit[0]["kind"] in ("text", "list"))
    if fits:
        _, y0, wide, high = _area()
        by = max(1.0, min(by, (wide - 16) / max(w, 1), (y0 + high - max(roof, y0 + 8 * (y0 > 0)) - 8) / max(h, 1)))
    for item in unit:
        kind = item["kind"]
        if kind in ("text", "list") or kind in SIZES and item.get("text"):
            item["size"] = min(400.0, max(9.0, item.get("size", SIZES[kind]) * by))
        if kind in ("text", "list") and len(unit) == 1:
            continue
        for name, middle in (("x", mx), ("y", my)):
            if name in item:
                item[name] = middle + (item[name] - middle) * by
        for name in ("w", "h", "r"):
            if name in item:
                item[name] *= by
        if item.get("points"):
            item["points"] = [[mx + (px - mx) * by, my + (py - my) * by] for px, py in item["points"]]
    if fits:
        _settle(unit, *_around(unit)[:2], roof)


def _carry(unit: list[dict[str, Any]], place: dict[str, Any]) -> None:
    """All of it to that place, and on the screen."""
    if len(unit) == 1 and unit[0]["kind"] in ("text", "list"):
        unit[0].pop("place", None)
        unit[0].pop("aimed", None)
        unit[0].update(place)
        return
    _settle(unit, *_corner(place, *_around(unit)[2:]))


def _edit(words: _Words) -> str:
    known = items()
    name, how = _changer(words, known, _begins_with(words, known))
    _change(how)
    return f"changed {name or 'it'}"


def _changer(words: _Words, known: list[dict[str, Any]], called: str, these: list[dict[str, Any]] | None = None) -> tuple[str, Any]:
    """(what is to be changed, the change). these: when it is known already which."""
    text = words.take(r"\b(?:words|text|to) \0(\d+)\0")
    size, color, filled = _size(words), _color(words), words.take(r"\bfilled\b")
    thick, long = words.take(r"\b(?:width|thick(?:ness)?) (\d+(?:\.\d+)?)"), words.take(r"\blength (\d+(?:\.\d+)?)")
    bold = words.take(r"\b(?:(?:much|way|a lot|even|a bit|a little) )*(thicker|bolder|thinner|finer)\b")
    stretch = words.take(r"\b(?:(?:much|way|a lot|even|a bit|a little) )*(longer|shorter)\b")
    narrow = words.take(r"\b(?:tapered|pointed|slimmer at the (?:tip|end))\b")
    grow = words.take(r"\b(?:(much|way|a lot|far|even|a bit|a little) )*(bigger|larger|smaller|huge)\b")
    place = _place(words, known)
    names = words.texts()
    name = called or (names[0] if names else words.rest.strip())
    everything = name.lower() in ("all", "everything", "them") and (not called if these is None else len(these) == len(known))

    def how(now: list[dict[str, Any]]) -> list[dict[str, Any]]:
        plain = re.sub(r"^(?:the |all )*", "", _bare(name))
        many = [i for i in now if plain in _MANY and not everything and _MANY[plain](i)] if not any(plain in (_bare(i["id"]), _bare(i.get("text"))) for i in now) else []
        mark = _mark_at(now, name) if these is None else []
        chosen = these if these is not None else now if everything else mark or many or _whole(now, name) or [_named(now, name)]
        one = chosen[0].get("whole") and len(chosen) > 1 and [id(i) for i in chosen] == [id(i) for i in now if i.get("whole") == chosen[0]["whole"]]
        if these is None and not everything and not many and not mark and not one and (group := chosen[0].get("group")) and _bare(name) not in (_bare(chosen[0]["id"]), _bare(chosen[0].get("text"))):
            chosen = [i for i in now if i.get("group") == group]  # a ring, not only its last word
        units: dict[Any, list[dict[str, Any]]] = {}
        for item in chosen:
            whole = everything and "place" not in item and any(i["kind"] not in ("text", "list") for i in now)  # a drawing is one thing; a title at the top stays there
            units.setdefault("whole" if whole else "clock" if one else item.get("group") or id(item), []).append(item)
        for key, unit in sorted(units.items(), key=lambda one: one[0] == "whole"):  # (the title first: the drawing has to stay below it)
            if grow:
                titles = [_extent(i) for i in now if key == "whole" and i["kind"] == "text" and str(i.get("place", "")).startswith("top")]
                _grow(unit, factor(grow.group(0)), max([40.0, *(y + h + 10 for _, y, _, h in titles)]))
            if place:
                _carry(unit, place)
        for item in [i for i in now if color and i.get("tie") and any(i is not c and i["tie"] == _tie(c, name) for c in chosen)]:
            item["color"] = color
        for item in chosen:
            if item["kind"] not in ("text", "list"):
                if thick or bold:
                    by = factor(bold.group(0)) if bold else 1.0
                    item["width"] = float(thick.group(1)) if thick else round(min(60.0, max(item.get("width", 2.0), .28 * math.dist(*item["points"])) if item["kind"] == "hand" else 60.0, max(1.0, item.get("width", 2.0 if getattr(_PAGE, "box", None) else 4.0) * (1 / by if bold.group(1).lower() in ("thinner", "finer") else by))), 1)
                if filled:
                    item["fill"] = True
                if narrow and len(item.get("points") or []) == 2:
                    item["tapered"] = True
                if (long or stretch) and len(item.get("points") or []) == 2:
                    a, b = item["points"]
                    far = math.dist(a, b) or 1.0
                    by = _long(float(long.group(1))) / far if long else 1.3 if stretch.group(1).lower() == "longer" else 1 / 1.3
                    item["points"] = [a, [a[0] + (b[0] - a[0]) * by, a[1] + (b[1] - a[1]) * by]]
            if text:
                item["text"] = words.quoted[int(text.group(1))]
            if color:
                item["color"] = color
                if item["kind"] == "text" and COLORS["black"] != color:
                    item["bubble"] = False
            if size:
                item["size"] = size
            if item["kind"] == "text" and item.get("size", 24) > 60:
                item["bubble"] = False
        return now
    return name, how


def factor(words: str) -> float:
    """How much bigger "way bigger" is."""
    much = 3.6 if re.search(r"\b(?:way|much|a lot|far|huge|really)\b", words, re.I) else 1.25 if re.search(r"\b(?:bit|little)\b", words, re.I) else 1.7
    return 1 / much if "smaller" in words.lower() else much


# ---------------------------------------------------------------- without a model

_IT = r"(?:it|that|this|them|the text|that text|this text|the same text|that same text|the words|those words|the writing|that same thing|the same thing|what you wrote)"
_BIGGER = re.compile(rf"make {_IT}((?: (?:way|much|even|a lot|a bit|a little|far|really|lots))* (?:bigger|larger|smaller|huge))", re.I)
_COLOR = re.compile(rf"(?:(?:now |can you )?(?:write|make|put|show|colou?r|turn|do|paint) {_IT}(?: again)?(?: in)?|in) (?:(?:bright|light|dark) )?({'|'.join(COLORS)})(?: colou?r)?(?: (?:text|letters))?", re.I)
_OFF = r"(?:clear|remove|erase|delete|hide|get rid of|take away|wipe)(?: off)?"
_WHICH = r"(?:all |every(?:thing|one)? )?(?:of )?(?:the |your |those |these |that |my |this )?"
_SCREEN = r"(?: (?:on|from|off) (?:the |my )?screen)"
# all of it, whatever was done last: only words that can mean nothing else
_CLEAR = re.compile(rf"{_OFF} {_WHICH}(?:(?:drawings|scribbles|(?:what |that |everything )?you(?:'ve| have)? (?:wrote|written|drew|drawn)){_SCREEN}?"
                    rf"|(?:drawing|writing|annotations|notes){_SCREEN})|clear (?:the |my )?screen", re.I)
# "the arrow", "labels": also things in Keynote or on a page, so only right after the pen was used ("the arrows" also "from the screen")
_ALL = re.compile(rf"{_OFF} {_WHICH}(?:drawing|writing|annotations)", re.I)
_KIND = {"arrow": ("arrow",), "circle": ("circle",), "box": ("box",), "line": ("path",), "list": ("list",), "label": ("text",), "annotation": ("text",), "text": ("text",),
         "note": ("text", "list"), "scribble": ("path", "arrow")}
_ONE = re.compile(rf"{_OFF} {_WHICH}({'|'.join(_KIND)})((?:e?s)?)({_SCREEN}?)", re.I)
_CLEAR_IT = re.compile(rf"{_OFF} {_IT}(?: (?:from|off) (?:the |my )?screen)?", re.I)


def _erase(now: list[dict[str, Any]], of: list[dict[str, Any]], several: bool) -> list[str]:
    """The commands that take away these arrows, or the arrow: the last thing drawn, or the only one. None at all: it is not clear which."""
    if several and len(of) == len(now):
        return ["clear"]
    if not several and len(of) > 1:
        last = now[-1]
        of = [i for i in of if i is last or last.get("tie") and i.get("tie") == last["tie"]]
    names = dict.fromkeys(i.get("whole") or i.get("group") or i["id"] for i in of)
    return ['erase "' + name.replace('"', '\\"') + '"' for name in names]


def quick(low: str) -> tuple[str, list[str]] | None:
    """What a short follow-up means for the drawing: (what it is called, the commands), or None when it is about something else."""
    now, last = items(), S["LAST"]
    fresh = time.monotonic() - last["at"] < 180
    if now and (_CLEAR.fullmatch(low) or last["pen"] and fresh and _ALL.fullmatch(low)):
        return "clear what is written on the screen", ["clear"]
    if now and (m := _ONE.fullmatch(low)) and (last["pen"] and fresh or m.group(2) and m.group(3)):
        if of := [i for i in now if i["kind"] in _KIND[m.group(1).lower()]]:
            gone = _erase(now, of, bool(m.group(2) or re.search(r"\b(?:all|every)\b", low)))
            return (f"erase the {m.group(1)}{m.group(2)}", gone) if gone else None
    if now and last["pen"] and fresh:  # the last thing done was a drawing: "it" is that
        if _CLEAR_IT.fullmatch(low):
            return "clear what is written on the screen", ["clear"] if len(now) == 1 or re.search(r"\b(?:them|you wrote)\b", low) else ["erase it"]
        if m := _BIGGER.fullmatch(low):
            return "make it" + m.group(1).lower(), ["change it" + m.group(1).lower()]
        if m := _COLOR.fullmatch(low):
            return f"make it {m.group(1).lower()}", [f"change it color {m.group(1).lower()}"]
    elif last["reply"] and fresh and (m := _COLOR.fullmatch(low)) and re.match(r"(?:now |can you )?write\b", low):  # the answer just given ("put it in red" is about something else)
        words = last["reply"].replace('"', "'")
        return f"write it in {m.group(1).lower()}", [f'write "{words}" color {m.group(1).lower()} size 30 at top']
    return None
