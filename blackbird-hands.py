"""blackbird's hands in Blender: they build the way a person does, with Blender's own keys, menus and buttons.

Opus writes short steps ("add cube Body size 4 2 1", "face top extrude .4 scale .8 .9 1"). Each one becomes key presses,
clicks and drags in Blender's window: shift+A and the name of a shape, S and three numbers, tab and a click on a face, E,
the colour field of the material panel. No script draws anything. The helper inside Blender (blackbird-blender.py) is only
asked where things are on the screen and whether a step did its work; a step that did not is tried once more.
"""

from __future__ import annotations

import re
import threading
import time
from typing import Any, Callable

SHAPES = {"cube": "cube", "box": "cube", "sphere": "uv sphere", "ball": "uv sphere", "uv sphere": "uv sphere", "icosphere": "ico sphere", "ico sphere": "ico sphere",
          "cylinder": "cylinder", "cone": "cone", "torus": "torus", "ring": "torus", "plane": "plane", "circle": "circle", "disc": "circle",
          "grid": "grid", "monkey": "monkey", "text": "text"}
WIDE = {"cube": (2, 2, 2), "box": (2, 2, 2), "sphere": (2, 2, 2), "ball": (2, 2, 2), "uv sphere": (2, 2, 2), "cylinder": (2, 2, 2), "cone": (2, 2, 2),
        "torus": (2.5, 2.5, 0.5), "ring": (2.5, 2.5, 0.5), "plane": (2, 2, 0), "circle": (2, 2, 0), "disc": (2, 2, 0), "grid": (2, 2, 0)}  # as they come
ROUND = {"sphere", "ball", "uv sphere", "icosphere", "ico sphere", "cylinder", "cone", "torus", "ring", "monkey"}
SIDES = ("top", "bottom", "front", "back", "left", "right")
VIEWS = {"front": ("num1", {}), "back": ("num1", {"ctrl": True}), "right": ("num3", {}), "left": ("num3", {"ctrl": True}),
         "top": ("num7", {}), "bottom": ("num7", {"ctrl": True})}
LOOKS = ("color", "metal", "rough", "glow", "alpha", "glass")
SELECTS = {"face", "edge", "corner", "row", "loop", "all"}
SHAPING = SELECTS | {"extrude", "inset", "bevel", "cut", "fill", "drop"}
VERBS = SHAPING | set(LOOKS) | {"clear", "add", "pick", "name", "at", "move", "size", "scale", "turn", "copy", "mirror", "as", "delete", "join", "smooth",
                               "flat", "soft", "round", "edit", "done", "view", "undo", "make", "render", "save", "grow", "more"}
AGAIN = {"color": "color", "colour": "color", "rotate": "turn", "duplicate": "copy", "remove": "delete", "select": "pick", "subdivide": "soft",
         "loopcut": "cut", "roughness": "rough", "metallic": "metal", "opacity": "alpha", "faces": "face", "edges": "edge", "corners": "corner",
         "vertex": "corner", "point": "corner", "location": "at", "position": "at", "resize": "size", "exit": "done"}
NUMBER = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)")


class Trouble(Exception):
    """A step did not work; the text says what to do instead."""


class Halt(Exception):
    """The person said stop, or went to another app: nothing more is pressed."""


class Quoted(str):
    """Words that stood in quotes: never a step."""


def number(word: str) -> float | None:
    return float(word) if NUMBER.fullmatch(word) else None


def typed(value: float) -> str:
    """How a person types it: .5 alone makes Blender grumble, and the minus works at the end too."""
    text = f"{abs(value):.4f}".rstrip("0").rstrip(".") or "0"
    return text + ("-" if value < 0 and text != "0" else "")


def clauses(line: str) -> list[tuple[str, list[str]]]:
    """"add cube Body size 4 2 1 color red" → [("add", ["cube", "Body"]), ("size", ["4", "2", "1"]), ("color", ["red"])]"""
    words = [Quoted(m.group(1)) if m.group(1) is not None else m.group(0) for m in re.finditer(r'"([^"]*)"|,|[^\s,"]+', line)]
    found: list[tuple[str, list[str]]] = []
    for word in words:
        was_quoted = isinstance(word, Quoted)
        verb = AGAIN.get(word, word)
        after = found[-1] if found else None
        named = after is not None and ((after[0] == "add" and len(after[1]) == 1) or (after[0] in {"pick", "name", "as", "make"} and not after[1]))
        if after and after[0] == "cut" and word == "at" and not any(number(a) is not None for a in after[1]):
            after[1].append(word)  # "cut x at .5 1.2", not the place of a thing
        elif after and after[0] == "make" and not named and verb not in {"color", "at"}:
            after[1].append(word)
        elif verb in VERBS and not was_quoted and not (named and word not in {"size", "at", "scale", "turn", "color", "as", "metal", "rough"}):
            found.append((verb, []))
        elif after is None:
            raise Trouble(f"{word!r} is not a step")
        else:
            after[1].append(word)
    return found


def lines_of(text: str, whole: bool) -> list[str]:
    """The steps written so far; of an unfinished text the last line is still being written."""
    lines = re.split(r"\n| / |;", text)
    if not whole:
        lines = lines[:-1]
    lines = [re.sub(r"(?:^|\s)(?:#(?![0-9a-fA-F]{6}\b)|//).*$", "", line).strip().strip("`") for line in lines]
    return [line for line in lines if line and not re.fullmatch(r"last(?:\s*=?\s*true)?", line, re.I)]


class Hands:
    WAIT = 0.8        # seconds a step may take to show
    SETTLE = 0.012    # after the pointer moved, before a click or key that depends on where it is

    def __init__(self, ask: Callable[..., dict[str, Any]], hand: Any, stopped: Callable[[], bool] = lambda: False,
                 code: Callable[[str], dict[str, Any]] | None = None) -> None:
        self.ask, self.hand, self.stopped, self.code = ask, hand, stopped, code
        if hasattr(hand, "fresh"):
            hand.fresh()
        self.seen: dict[str, Any] = {}
        self.turned = -1e9            # when the view last began to turn: positions on screen are only right once it stands
        self.at_axis = False          # looking straight along an axis (front, side, top), not at an angle
        self.paints: dict[tuple, str] = {}
        self.made: list[str] = []
        self.gone: list[str] = []     # deleted again, but undo can bring them back
        self.fresh = False            # something new came: at the end all of it is shown
        self.picked_ok = True
        self.close = False            # gone close to something: other things may be out of sight
        self.stay = False             # a view was asked for: leave it

    # ---- looking
    def look(self, **what: Any) -> dict[str, Any]:
        if self.stopped():
            raise Halt("stopped")
        self.hand.flush()
        seen = self.ask(op="hands", **what)
        if not seen.get("ok"):
            raise Trouble(seen.get("error") or "Blender does not answer")
        self.seen = seen
        self.hand.window(seen)
        return seen

    def state(self) -> str:
        """In one line, for the log: with it a failure on the real screen can be understood afterwards."""
        s, panel = self.seen, self.seen.get("panel") or {}
        return (f"{s.get('mode')} {s.get('active')} selected {len(s.get('selected') or [])} picked {s.get('picked')} slot {s.get('slot')} of {len(s.get('slots') or [])} "
                f"for {s.get('picked_slots')} material {s.get('material')} panel {panel.get('tab')} {panel.get('box')} pointer {self.hand.at}, last put at {getattr(self.hand, 'put', None)}")

    def rest(self, times: float = 1) -> None:
        self.hand.flush()
        time.sleep(self.SETTLE * times)

    def until(self, good: Callable[[dict], Any], seconds: float | None = None, **what: Any) -> dict | None:
        end = time.monotonic() + (seconds or self.WAIT)
        while True:
            seen = self.look(**what)
            if good(seen):
                return seen
            if time.monotonic() > end:
                return None
            time.sleep(0.002)

    def attempt(self, do: Callable[[], Any], good: Callable[[dict], Any], sorry: str, seconds: float | None = None, tries: int = 2, **what: Any) -> dict:
        """Do it, see that it worked, else let go of everything (escape) and do it once more."""
        for n in range(tries):
            do()
            if (seen := self.until(good, seconds, **what)) is not None:
                return seen
            self.hand.key("esc")
            time.sleep(0.05)
            self.hand.key("esc")
            time.sleep(0.05)
            self.over_view()
        raise Trouble(sorry)

    def over_view(self) -> None:
        """Keys go to what the pointer is over: keep it over the 3D view."""
        x, y = (self.seen or self.look())["middle"]
        if self.hand.at != (round(x), round(y)):
            self.hand.move(x, y)
            self.rest()

    def steady(self, **what: Any) -> dict:
        """The view, once it stands still: Blender turns it in a fifth of a second."""
        seen = self.look(**what)
        while time.monotonic() - self.turned < 0.6:
            was = seen["looks"]
            time.sleep(0.03)
            seen = self.look(**what)
            if seen["looks"] == was and time.monotonic() - self.turned > 0.06:
                break
        return seen

    # ---- keys that take numbers
    def numbers(self, key: str, *values: float, **mod: bool) -> None:
        self.hand.key(key, **mod)
        for n, value in enumerate(values):
            if n:
                self.hand.key("tab")
            self.hand.text(typed(value))
        self.hand.key("enter")

    def search(self, words: str) -> None:
        """F3 finds any command by its name, as in Blender's menus."""
        self.hand.key("f3")
        self.hand.text(words)
        self.hand.key("enter")

    # ---- modes and views
    def mode(self, edit: bool) -> None:
        seen = self.seen or self.look()
        if (seen["mode"] == "EDIT") == edit:
            return
        self.over_view()
        if edit:
            if not seen["active"] or seen.get("type") != "MESH":
                raise Trouble("pick the thing to edit first")
            if any(abs(s - 1) > 1e-4 for s in seen["scale"]):  # else bevels and insets come out squashed
                self.attempt(lambda: (self.hand.key("a", ctrl=True), self.hand.key("s")), lambda s: all(abs(v - 1) < 1e-4 for v in s["scale"]), "its scale could not be applied")
        elif seen["xray"]:
            self.xray(False)
        self.attempt(lambda: self.hand.key("tab"), lambda s: (s["mode"] == "EDIT") == edit, "edit mode did not switch")

    def xray(self, on: bool) -> None:
        if self.seen["xray"] != on:
            self.over_view()
            self.attempt(lambda: self.hand.key("z", alt=True), lambda s: s["xray"] == on, "X-ray did not switch")

    def turn_view(self, name: str) -> None:
        self.over_view()
        was = self.look()["looks"]
        self.turned = time.monotonic()
        if name in VIEWS:
            key, mod = VIEWS[name]
            self.hand.key(key, **mod)
            self.at_axis = True
        else:
            self.hand.key("num1")
            for _ in range(2):
                self.hand.key("num6")
            for _ in range(2):
                self.hand.key("num8")
            self.at_axis = False
            if self.look()["flat"]:
                self.hand.key("num5")
        self.until(lambda s: s["looks"] != was, 0.12)
        self.steady()

    def frame(self) -> None:
        """Home: everything in view."""
        self.over_view()
        self.turned = time.monotonic()
        self.hand.key("home")
        self.close = False

    # ---- picking
    def click_on(self, name: str, extend: bool) -> bool:
        seen = self.steady(object=name)
        if not seen.get("pixel") and self.close:
            self.frame()
            seen = self.steady(object=name)
        if not seen.get("pixel"):
            return False
        self.hand.click(*seen["pixel"], shift=extend)
        return self.until(lambda s: s["active"] == name and name in s["selected"] and (extend or s["selected"] == [name]), 0.4) is not None

    def pick(self, names: list[str]) -> None:
        self.mode(edit=False)
        there = self.look(names=True)["names"]
        real = []
        for name in names:
            plain = lambda s: re.sub(r"[\W_]+", "", s).lower()
            same = [n for n in there if n == name] or [n for n in there if plain(n) == plain(name)] or [n for n in there if plain(re.sub(r"\.\d+$", "", n)) == plain(name)]
            if not same:
                raise Trouble(f"there is no {name!r}. There is: {', '.join(there[:40]) or 'nothing'}")
            real.append(same[-1])
        if self.seen["selected"] == sorted(real) and self.seen["active"] == real[-1]:
            return
        if len(real) > 3 and 2 * len(real) > len(there):  # nearly all: A, and the others off again
            self.over_view()
            self.hand.key("a")
            self.until(lambda s: len(s["selected"]) >= len(real), 0.3)
        else:
            for n, name in enumerate(real):
                self.click_or_turn(name, extend=n > 0)
        for name in real * 2:  # a click beside something small can hit its neighbour: look at the whole selection
            if name not in self.seen["selected"]:
                self.click_or_turn(name, extend=True)
        for name in [n for n in self.seen["selected"] if n not in real] * 2:
            if name in self.seen["selected"]:
                if self.seen["active"] != name:
                    self.click_or_turn(name, extend=True)
                if self.close and not self.steady(object=name).get("pixel"):
                    self.frame()
                if (seen := self.steady(object=name)).get("pixel"):
                    x, y = seen["pixel"]
                    if self.hand.at == (round(x), round(y)):  # a second click on the very same spot takes what is behind it
                        x, y = x + 5, y + 3
                    self.hand.click(x, y, shift=True)
                    self.until(lambda s: name not in s["selected"], 0.3)
        if self.seen["active"] != real[-1] and self.seen["selected"] == sorted(real):
            self.click_or_turn(real[-1], extend=True)
        if self.seen["selected"] != sorted(real):
            raise Trouble(f"these could not all be picked: {', '.join(n for n in real if n not in self.seen['selected']) or 'others came along'}")

    def click_or_turn(self, name: str, extend: bool) -> None:
        if self.click_on(name, extend):
            return
        if self.in_list(name, extend):
            return
        views = self.look(object=name, views=True).get("views") or []
        for view in views[:3]:  # hidden behind something: from where can it be seen?
            self.turn_view(view)
            if self.click_on(name, extend):
                return
            self.frame()
            if self.click_on(name, extend):
                return
        if not extend and self.through(name):
            return
        raise Trouble(f"{name} is hidden inside other things, so it cannot be clicked")

    def in_list(self, name: str, extend: bool) -> bool:
        """Click its name in the list at the top right, where hidden things stand too."""
        off = 0.0
        for _ in range(4):
            row = self.look(line=name, off=off).get("line")
            if not row:
                return False
            x0, y0, x1, y1 = row["box"]
            x, y = row["at"]
            if not y0 < y < y1:
                self.hand.move((x0 + x1) / 2, (y0 + y1) / 2)
                self.rest()
                self.hand.wheel(up=y > y1, times=max(1, min(12, round((abs(y - (y0 + y1) / 2)) / (3 * self.seen["unit"])))))
                self.rest(4)
                continue
            before = self.seen
            self.hand.click(x, y, ctrl=extend)
            if self.until(lambda s: s["active"] == name and name in s["selected"], 0.25) is not None:
                self.over_view()
                return True
            hit = self.seen["active"]
            if hit == before["active"] or hit not in row["order"]:
                return False
            off += row["order"].index(name) - row["order"].index(hit)  # other lines are above it than was thought
        return False

    def through(self, name: str) -> bool:
        """Inside something else: in X-ray, clicking again on the same place goes on to the next thing there."""
        self.xray(True)
        try:
            pixel = self.steady(object=name, middle=True).get("centre")
            for _ in range(8 if pixel else 0):
                self.hand.click(*pixel)
                if self.until(lambda s: s["active"] == name and s["selected"] == [name], 0.12) is not None:
                    return True
            return False
        finally:
            self.xray(False)

    # ---- the steps
    def run(self, line: str) -> None:
        """One line of steps."""
        todo = clauses(line)
        looks = [(verb, args) for verb, args in todo if verb in LOOKS]
        painted = False
        todo = todo[self.burst(todo):]
        for verb, args in todo:
            if verb in SELECTS or verb in {"add", "pick", "copy", "edit", "clear", "delete", "join"}:
                self.picked_ok = True
            elif not self.picked_ok and verb not in {"done", "make", "view", "undo", "render", "save", "grow", "more"}:
                raise Trouble("left out, because the step it belongs to did not work")
            if verb in LOOKS:
                if not painted:
                    self.paint(looks)
                    painted = True
                continue
            if verb in SHAPING:
                self.mode(edit=True)
            try:
                getattr(self, "do_" + verb)(args)
            except Trouble:
                self.picked_ok = verb not in SELECTS and verb not in {"add", "pick", "copy", "edit"}
                raise

    def burst(self, todo: list[tuple[str, list[str]]]) -> int:
        """add or copy with its name, size, turn and place: all keys in one go and one look at the end, like someone who knows
        the keys by heart. Returns how many of the steps that did."""
        verb, args = todo[0]
        words = [a for a in args if a != ","]
        if len(words) > 1 and " ".join(words[:2]).lower() in SHAPES:
            words[:2] = [" ".join(words[:2])]
        new = verb == "add" and bool(words) and words[0].lower() in WIDE and len(words) > 1
        if not new and not (verb == "copy" and args and "," not in args and [v for v, _ in todo[1:3]] in (["as", "at"], ["as", "move"], ["as"])):
            return 0
        try:
            wants, used = {}, 1
            for v, a in todo[1:]:
                if v in wants or v not in ({"size", "turn", "at"} if new else {"as", "at", "move"}) or (v == "size" and "turn" in wants):
                    break
                wants[v] = " ".join(a) if v == "as" else self.three(a, one="all" if v == "size" else "")
                if any(w in {"-", "_", "same"} for w in a) and v != "as":
                    return 0
                used += 1
        except Trouble:
            return 0
        self.mode(edit=False)
        if new:
            self.prepare()
            name, start, scale, where = " ".join(words[1:])[:60], self.seen["cursor"], [1.0] * 3, self.seen["cursor"]
        else:
            self.do_pick(args)
            name, start, scale, where = wants["as"][:60], self.seen["at"], self.seen["scale"], self.seen["at"]
        seen = self.seen
        self.over_view()
        turn = wants.get("turn") or [0.0] * 3
        if "size" in wants:
            scale = [b / a if a and b > 0 else 1.0 for a, b in zip(WIDE[words[0].lower()], wants["size"])]
        if "at" in wants:
            where = wants["at"]
        elif "move" in wants:
            where = [a + b for a, b in zip(start, wants["move"])]
        near = lambda a, b: all(abs(x - y) < 2e-3 * max(1, abs(y)) for x, y in zip(a, b))
        if new:
            self.hand.key("a", shift=True)
            self.hand.text(SHAPES[words[0].lower()])
        else:
            self.hand.key("d", shift=True)
        self.hand.key("enter")
        if not near(scale, [1.0] * 3) and new:
            self.numbers("s", *scale)
        for axis, angle in zip("xyz", turn):
            if abs(angle) > 1e-3:
                self.turn_by(axis, angle)
        if not near(where, start):
            self.numbers("g", *(b - a for a, b in zip(start, where)))
        self.hand.key("f2")
        self.hand.key("a", cmd=True)
        self.hand.text(name)
        self.hand.key("enter")
        there = lambda s: s["count"] == seen["count"] + 1 and s["active"] not in {None, seen["active"]}
        right = lambda s: there(s) and s["active"].startswith(name[:55]) and near(s["scale"], scale) and near(s["at"], where) and (not any(turn) or any(abs(t) > 1e-3 for t in s["turn"]))
        if self.until(right, 1.2) is None:  # something was swallowed: look what is missing, and do that with more care
            self.hand.key("esc")
            self.rest(4)
            self.hand.key("esc")
            self.rest(4)
            if not there(self.look()):
                return 0
            if any(turn) and not any(abs(t) > 1e-3 for t in self.seen["turn"]):
                self.do_turn([str(t) for t in turn])
            self.do_name([name])
            self.factors([b / a for a, b in zip(self.seen["scale"], scale)], own=any(turn))
            self.go_to(where)
        if self.seen["active"] not in self.made:
            self.made.append(self.seen["active"])
            self.fresh = True
        self.picked_ok = True
        if new and words[0].lower() in ROUND:
            self.do_smooth(["auto"])
        return used

    def turn_by(self, axis: str, angle: float) -> None:
        self.hand.key("r")
        self.hand.key(axis)
        self.hand.text(typed(angle))
        self.hand.key("enter")

    def prepare(self) -> None:
        """Before the first thing: Blender's own start cube away, and the view that shows colours."""
        seen = self.look(names=True)
        if seen["start"] and seen["names"] and not self.made:
            self.do_clear([])
        if self.seen["shading"] != "MATERIAL":
            self.over_view()
            self.attempt(lambda: (self.hand.key("z"), self.hand.key("2")), lambda s: s["shading"] == "MATERIAL", "the coloured view did not come on", seconds=3.0)

    def three(self, args: list[str], now: list[float] | None = None, one: str = "") -> list[float]:
        """Three numbers; "-" leaves that one as it is (now)."""
        found = [number(a) if a not in {"-", "_", "same"} else None for a in args if a != ","]
        if len(found) == 1 and one:
            found = found * 3
        if len(found) == 2 and now is not None:
            found.append(None)
        if len(found) != 3 or any(v is None and a not in {"-", "_", "same"} for v, a in zip(found, args)):
            raise Trouble(f"three numbers belong here, not {' '.join(args) or 'nothing'}")
        return [(now[i] if now else 0.0) if v is None else v for i, v in enumerate(found)]

    def do_clear(self, args: list[str]) -> None:
        self.mode(edit=False)
        seen = self.look(names=True, made=self.made)
        if not seen["names"]:
            return
        if not seen["mine"] and not seen["ours"]:
            raise Trouble("there are only things here that blackbird did not make: delete what should go by its name, or build beside them")
        left = 0
        if seen["mine"]:
            self.over_view()
            self.hand.key("a")
        else:  # what you made yourself stays
            left = seen["count"] - len(seen["ours"])
            self.pick(seen["ours"])
            self.over_view()
        self.attempt(lambda: self.hand.key("del"), lambda s: s["count"] == left, "the old things could not be deleted")
        self.made.clear()
        if self.code is not None and seen["moving"]:
            self.code("clear()")  # and nothing plays any more

    def do_add(self, args: list[str]) -> None:
        self.mode(edit=False)
        words = [a for a in args if a != ","]
        if len(words) > 1 and " ".join(words[:2]).lower() in SHAPES:
            words[:2] = [" ".join(words[:2])]
        kind = words[0].lower() if words else ""
        if kind not in SHAPES:
            raise Trouble(f"there is no shape {kind!r}; there is: cube sphere icosphere cylinder cone torus plane circle grid monkey text")
        self.prepare()
        self.over_view()
        count = self.seen["count"]
        self.attempt(lambda: (self.hand.key("a", shift=True), self.hand.text(SHAPES[kind]), self.hand.key("enter")),
                     lambda s: s["count"] == count + 1, f"the {kind} did not come", seconds=1.5)
        if max(map(abs, self.seen["at"])) > 1e-4:
            self.go_to([0.0, 0.0, 0.0])
        if kind == "text" and len(words) > 1:
            said = next((w for w in words[1:] if isinstance(w, Quoted)), " ".join(words[1:]))
            self.attempt(lambda: self.hand.key("tab"), lambda s: s["mode"] != "OBJECT", "the text did not open")
            for _ in range(4):
                self.hand.key("backspace")
            self.hand.text(said)
            self.attempt(lambda: self.hand.key("tab"), lambda s: s["mode"] == "OBJECT", "the text did not close")
            self.do_turn(["90", "0", "0"])  # it comes lying on the ground, held at its corner
            self.over_view()
            was = self.look()["at"]
            self.attempt(lambda: self.search("origin to geometry"), lambda s: s["at"] != was, "the text kept its corner as its middle")
            self.go_to([0.0, 0.0, 0.0])
            if name := [w for w in words[1:] if w != said and not isinstance(w, Quoted)]:
                self.do_name(name)
        elif len(words) > 1:
            self.do_name(words[1:])
        if self.seen["active"] not in self.made:
            self.made.append(self.seen["active"])
            self.fresh = True
        if kind in ROUND:
            self.do_smooth(["auto"])

    def do_name(self, args: list[str]) -> None:
        name = " ".join(args)[:60]
        self.over_view()
        old = self.seen["active"]
        seen = self.attempt(lambda: (self.hand.key("f2"), self.hand.key("a", cmd=True), self.hand.text(name), self.hand.key("enter")),
                            lambda s: s["active"] != old or s["active"] == name, "it could not be renamed")
        self.made = [seen["active"] if n == old else n for n in self.made]

    do_as = do_name

    def do_pick(self, args: list[str]) -> None:
        names = [n.strip() for n in " ".join(args).split(",") if n.strip()]
        if not names:
            raise Trouble("pick what? Give its name")
        self.pick(names)

    def do_edit(self, args: list[str]) -> None:
        if args:
            self.pick([" ".join(args)])
        self.mode(edit=True)

    def do_done(self, args: list[str]) -> None:
        self.mode(edit=False)

    def place(self) -> list[float]:
        where = self.seen.get("middle_of_picked") if self.seen["mode"] == "EDIT" else self.seen.get("at")
        if where is None:
            raise Trouble("nothing is selected")
        return where

    def go_to(self, target: list[float]) -> None:
        self.over_view()
        near = lambda s: all(abs(a - b) < 2e-3 for a, b in zip(self.place(), target))
        if near(None):
            return
        self.attempt(lambda: self.numbers("g", *(b - a for a, b in zip(self.place(), target))), near, "it did not move there")

    def do_at(self, args: list[str]) -> None:
        self.look()
        self.go_to(self.three(args, self.place()))

    def do_move(self, args: list[str]) -> None:
        self.look()
        self.go_to([a + b for a, b in zip(self.place(), self.three(args))])

    def do_size(self, args: list[str]) -> None:
        seen = self.look()
        edit = seen["mode"] == "EDIT"
        if seen.get("type") == "FONT":
            return self.letters(args)
        now = seen.get("span_of_picked") if edit else seen.get("size")
        if now is None:
            raise Trouble("nothing is selected")
        if edit and len([a for a in args if a != ","]) == 1:
            raise Trouble("size of a selection needs three numbers, - for the ones to leave")
        self.factors([b / a if a > 1e-5 and b > 0 else 1.0 for a, b in zip(now, self.three(args, now, one="all"))], own=not edit and any(abs(t) > 0.01 for t in seen["turn"]))

    def letters(self, args: list[str]) -> None:
        """Text: as wide and high as asked; with a depth it becomes a mesh and its faces are pulled out."""
        wide = self.seen["span"]
        want = self.three(args, wide) if len([a for a in args if a != ","]) > 1 else [number(args[0]) or 1.0, 0.0, 0.0]
        by = want[0] / max(wide[0], 1e-5)
        up = want[2] / wide[2] if want[2] > 0 and wide[2] > 1e-5 else by
        self.over_view()
        self.attempt(lambda: self.numbers("s", by, by, up), lambda s: abs(s["span"][0] - wide[0] * by) < 0.01 * max(1, wide[0] * by), "the text did not change its size", tries=1)
        if want[1] > 0.001:
            self.over_view()
            self.attempt(lambda: self.search("convert mesh"), lambda s: s["type"] == "MESH", "the text could not be made solid", seconds=1.5)
            self.mode(edit=True)
            self.kind("face")
            self.do_all([])
            self.do_extrude([str(want[1])])
            self.mode(edit=False)

    def do_scale(self, args: list[str]) -> None:
        self.look()
        self.factors(self.three([a if a not in {"-", "_"} else "1" for a in args], one="all"))

    def factors(self, by: list[float], own: bool = False) -> None:
        if all(abs(f - 1) < 1e-4 for f in by):
            return
        self.over_view()
        seen = self.seen
        if seen["mode"] == "EDIT":
            was, target = seen["sum"], [a * b for a, b in zip(seen["span_of_picked"] or [0, 0, 0], by)]
            good = lambda s: s["sum"] != was or all(abs(a - b) < 2e-3 for a, b in zip(s["span_of_picked"] or target, target))
            sorry = "the selection did not change its size"
        else:
            target = [a * b for a, b in zip(seen["scale"], by)]
            good, sorry = (lambda s: all(abs(a - b) < 2e-3 * max(1, abs(b)) for a, b in zip(s["scale"], target))), "it did not change its size"
        if not own:
            self.attempt(lambda: self.numbers("s", *by), good, sorry, tries=1)
            return
        for axis, factor in zip("xyz", by):  # it is turned: along its own axes, S X X
            if abs(factor - 1) > 1e-4:
                for key in ("s", axis, axis):
                    self.hand.key(key)
                self.hand.text(typed(factor))
                self.hand.key("enter")
        if self.until(good) is None:
            raise Trouble(sorry)

    def do_turn(self, args: list[str]) -> None:
        by = self.three(args)
        self.over_view()
        seen = self.look()
        for axis, angle in zip("xyz", by):
            if abs(angle) > 1e-3:
                self.turn_by(axis, angle)
        if any(abs(a) > 1e-3 for a in by):
            what = "sum" if seen["mode"] == "EDIT" else "turn"
            if self.until(lambda s: s.get(what) != seen.get(what)) is None:
                raise Trouble("it did not turn")

    def do_copy(self, args: list[str]) -> None:
        if args:
            self.do_pick(args)
        self.mode(edit=False)
        self.over_view()
        seen = self.look()
        if not seen["selected"]:
            raise Trouble("copy what? Give its name")
        count = seen["count"] + len(seen["selected"])
        seen = self.attempt(lambda: (self.hand.key("d", shift=True), self.hand.key("enter")), lambda s: s["count"] == count, "it could not be copied")
        self.made += [n for n in seen["selected"] if n not in self.made]
        self.fresh = True

    def do_mirror(self, args: list[str]) -> None:
        """One more on the other side of the middle: the left arm for the right one."""
        axis = next((a.lower() for a in args if a.lower() in {"x", "y", "z"}), None)
        if axis is None:
            raise Trouble("mirror needs x, y or z")
        self.do_copy([])
        n = "xyz".index(axis)
        where = list(self.seen["at"])
        was = self.seen["scale"], self.seen["turn"]
        self.attempt(lambda: (self.hand.key("m", ctrl=True), self.hand.key(axis), self.hand.key("enter")), lambda s: (s["scale"], s["turn"]) != was, "it could not be mirrored")
        where[n] = -where[n]
        self.go_to(where)

    def do_delete(self, args: list[str]) -> None:
        if args:
            self.do_pick(args)
        if self.seen["mode"] == "EDIT":
            return self.do_drop([])
        self.over_view()
        seen = self.look()
        gone = seen["selected"]
        if not gone:
            raise Trouble("delete what? Give its name")
        self.attempt(lambda: self.hand.key("del"), lambda s: s["count"] == seen["count"] - len(gone), "it could not be deleted")
        self.gone += [n for n in self.made if n in gone]
        self.made = [n for n in self.made if n not in gone]

    def do_join(self, args: list[str]) -> None:
        """Several become one, called like the first."""
        if args or len(self.seen["selected"]) < 2:
            names = [n.strip() for n in " ".join(args).split(",") if n.strip()]
            self.do_pick([", ".join(names[1:] + names[:1])])
        self.over_view()
        seen = self.look()
        gone = [n for n in seen["selected"] if n != seen["active"]]
        self.attempt(lambda: self.hand.key("j", ctrl=True), lambda s: s["count"] == seen["count"] - len(gone), "they could not be joined")
        self.made = [n for n in self.made if n not in gone]

    def do_smooth(self, args: list[str]) -> None:
        self.mode(edit=False)
        self.over_view()
        auto = args[:1] == ["auto"]
        if self.look().get("smooth") and not auto:
            return
        self.attempt(lambda: self.search("shade auto smooth" if auto else "shade smooth"), lambda s: s.get("smooth", True), "it did not get smooth", seconds=1.5)

    def do_flat(self, args: list[str]) -> None:
        self.mode(edit=False)
        self.over_view()
        self.attempt(lambda: self.search("shade flat"), lambda s: not s.get("smooth"), "it did not get flat")

    def do_soft(self, args: list[str]) -> None:
        """Subdivision: ctrl+2 turns a blocky shape into a rounded one."""
        self.mode(edit=False)
        level = int(min(4, max(0, number(args[0]) or 0))) if args else 2
        self.over_view()
        self.attempt(lambda: self.hand.key(str(level), ctrl=True), lambda s: "SUBSURF" in s["modifiers"], "it did not get soft")
        self.do_smooth([])

    def do_round(self, args: list[str]) -> None:
        """All sharp edges of a thing a little round: of a cylinder the two rims, not its sides."""
        self.mode(edit=True)
        self.kind("edge")
        self.over_view()
        self.hand.key("a", alt=True)
        self.search("select sharp edges")
        self.rest(2)
        if self.until(lambda s: s["picked"][1], 0.4) is not None:
            self.do_bevel(args or [".05"])
        self.mode(edit=False)
        self.do_smooth(["auto"])

    # ---- shaping: in edit mode
    def kind(self, kind: str) -> None:
        n = ("corner", "edge", "face").index(kind)
        if [bool(v) for v in self.seen["faces"]] != [i == n for i in range(3)]:
            self.over_view()
            self.attempt(lambda: self.hand.key(str(n + 1)), lambda s: [bool(v) for v in s["faces"]] == [i == n for i in range(3)], f"{kind}s could not be chosen")

    def element(self, kind: str, args: list[str], alt: bool = False) -> None:
        self.kind(kind)
        groups: list[list[str]] = [[]]
        for word in args:
            if word == ",":
                groups.append([])
            else:
                groups[-1].append(word)
        for n, group in enumerate(g for g in groups if g):
            side = next((SIDES[SIDES.index(w.lower())] for w in group if w.lower() in SIDES), None)
            where: Any = side or self.three(group)
            if not self.click_element(kind, where, extend=n > 0, alt=alt):
                raise Trouble(f"the {kind} {' '.join(group)} could not be clicked")

    def click_element(self, kind: str, where: Any, extend: bool, alt: bool) -> bool:
        views: list[str | None] = [None]
        while views:
            if view := views.pop(0):
                self.turn_view(view)
            seen = self.steady(element=kind, where=where)
            aim = seen.get("aim") or {}
            if not aim.get("pixel") and not aim.get("error"):  # out of the picture
                self.frame()
                seen = self.steady(element=kind, where=where)
                aim = seen.get("aim") or {}
            if view is None:
                side = aim.get("side")
                views = [v for v in ((side,) if side else ()) + ("three", "front", "right", "top", "back", "left", "bottom")]
                views = list(dict.fromkeys(["three"] + views if side in {"top", "front", "right"} and seen["facing"] else views))
            if aim.get("error"):
                raise Trouble(aim["error"])
            if not aim.get("pixel") or not aim.get("seen") and not seen["xray"]:
                continue
            self.hand.click(*aim["pixel"], shift=extend, alt=alt)
            n = {"corner": 0, "edge": 1, "face": 2}[kind]
            good = lambda s: (s.get("aim") or {}).get("picked") and (extend or alt or s["picked"][n] == 1)
            if self.until(good, 0.4, element=kind, where=aim["at"]) is not None:
                return True
        return False

    def do_face(self, args: list[str]) -> None:
        self.element("face", args or ["top"])

    def do_edge(self, args: list[str]) -> None:
        self.element("edge", args)

    def do_corner(self, args: list[str]) -> None:
        self.element("corner", args)

    def do_loop(self, args: list[str]) -> None:
        """alt+click: the whole ring of edges this one belongs to."""
        self.element("edge", args, alt=True)

    def do_all(self, args: list[str]) -> None:
        self.over_view()
        self.attempt(lambda: self.hand.key("a"), lambda s: s["picked"][0] == s["mesh"][0], "not everything got selected")

    def do_row(self, args: list[str]) -> None:
        """Every corner at these coordinates, "-" for any: seen from the side in X-ray, one small box round them."""
        rows, words = [], [a for a in args if a != ","]
        if words and len(words) % 3 == 0 and all(number(w) is not None for w in words):
            return self.do_corner([w for n in range(0, len(words), 3) for w in (*words[n:n + 3], ",")])  # just that corner
        self.kind("corner")
        for n in range(0, len(words), 3):
            fixed = [None if w in {"-", "_"} else number(w) for w in words[n:n + 3]]
            if len(fixed) != 3 or all(v is None for v in fixed) or any(v is None and w not in {"-", "_"} for v, w in zip(fixed, words[n:n + 3])):
                raise Trouble("row needs x y z, with - for any: row 1.2 - .9")
            rows.append(fixed)
        if not rows:
            raise Trouble("row needs x y z, with - for any: row 1.2 - .9")
        self.over_view()
        self.hand.key("a", alt=True)
        for n, fixed in enumerate(rows):
            self.box(fixed, first=n == 0)

    def box(self, fixed: list[float | None], first: bool) -> None:
        free = [i for i, v in enumerate(fixed) if v is None] or [1]
        look = {0: "right", 1: "front", 2: "top"}[1 if 1 in free else free[0]]
        seen = self.look(row=fixed)
        has, name = seen["row"], " ".join("-" if v is None else f"{v:g}" for v in fixed)
        if not has["count"]:
            raise Trouble(f"no corner is at {name}. Corners are at x {has['x']}, y {has['y']}, z {has['z']}")
        if seen["facing"] != look:
            self.turn_view(look)
        self.xray(True)
        for go in range(3):
            seen = self.steady(row=fixed)
            if not seen["row"].get("box"):
                self.frame()
                seen = self.steady(row=fixed)
            if not seen["row"].get("box"):
                raise Trouble(f"the corners at {name} are not in sight")
            x0, y0, x1, y1 = seen["row"]["box"]
            room = seen["row"]["room"]
            if room < 6 and go < 2:  # others lie right beside them: closer, with the numpad's point
                before = seen["picked"]
                self.around(x0, y0, x1, y1, 9)
                self.until(lambda s: s["picked"] != before, 0.2)
                self.turned = time.monotonic()
                self.hand.key("num.")
                self.close = True
                self.rest(3)
                self.hand.key("a", alt=True)
                first = True
                continue
            want = seen["row"]["count"] + (0 if first else seen["picked"][0] - seen["row"]["picked"])
            self.around(x0, y0, x1, y1, max(2, min(9, room / 2)))
            if self.until(lambda s: s["picked"][0] == want, 0.35) is not None:
                return
            if self.seen["picked"][0] > want:
                self.hand.key("z", cmd=True)
                self.rest(3)
        if self.look(row=fixed)["row"]["picked"] < self.seen["row"]["count"]:
            raise Trouble(f"the corners at {name} could not be selected")

    def around(self, x0: float, y0: float, x1: float, y1: float, grow: float) -> None:
        """B and a box round them."""
        self.hand.move(x0 - grow, y0 - grow)
        self.rest()
        self.hand.key("b")
        self.rest()
        self.hand.drag(x0 - grow, y0 - grow, x1 + grow, y1 + grow)

    def changed(self, do: Callable[[], Any], sorry: str, what: str = "mesh") -> None:
        was = self.look()[what]
        if not self.seen["picked"][0]:
            raise Trouble("nothing is selected")
        self.over_view()
        self.attempt(do, lambda s: s[what] != was, sorry)

    def do_extrude(self, args: list[str]) -> None:
        values = [a for a in args if a != ","]
        if len(values) == 1 and number(values[0]) is not None:
            by = number(values[0])
            self.changed(lambda: self.numbers("e", by), "nothing came out of it")
        else:
            by3 = self.three(args)
            self.changed(lambda: self.numbers("e", 0), "nothing came out of it")
            self.do_move([str(v) for v in by3])

    def do_inset(self, args: list[str]) -> None:
        by = self.one(args, 0.1)
        self.changed(lambda: self.numbers("i", by), "the inset did not come")

    def one(self, args: list[str], default: float) -> float:
        value = number(args[0]) if args else default
        if value is None:
            raise Trouble(f"a number belongs here, not {args[0]!r}")
        return value

    def do_bevel(self, args: list[str]) -> None:
        """ctrl+B, the wheel for more steps in the curve, the width."""
        by, steps = self.one(args, 0.05), int(min(8, max(1, self.one(args[1:], 2))))

        def do() -> None:
            self.hand.key("b", ctrl=True)
            if steps > 1:
                self.rest()
                self.hand.wheel(up=True, times=steps - 1)
                self.rest()
            self.hand.text(typed(by))
            self.hand.key("enter")
        self.changed(do, "the edges did not get round")

    def do_cut(self, args: list[str]) -> None:
        """ctrl+R: a cut across the shape, at a place along x, y or z, or several evenly spaced ("cut x 3")."""
        axis = next((a.lower() for a in args if a.lower() in {"x", "y", "z"}), None)
        if axis is None:
            raise Trouble("cut needs x, y or z: the direction the cuts are spread along")
        rest = [a for a in args if a.lower() not in {"x", "y", "z", ",", "at"}]
        places = "at" in [a.lower() for a in args] or any(a in {"@"} or "." in a or a.startswith("-") for a in rest)
        values = [number(a) for a in rest]
        if None in values:
            raise Trouble("cut x at .8, or cut x 3")
        for at in (values if places else [None]):
            for view in (None, "three", "front", "right", "top", "back", "left", "bottom"):
                if view:
                    self.turn_view(view)
                seen = self.steady(cut=axis, place=at)
                aim = seen.get("aim") or {}
                if aim.get("error") is None and aim.get("pixel") and (aim.get("seen") or seen["xray"]):
                    break
            else:
                raise Trouble(aim.get("error") or "the place of the cut is not in sight")
            was = seen["mesh"]
            self.hand.move(*aim["pixel"])
            self.rest()
            self.hand.key("r", ctrl=True)
            self.rest()
            if at is None and values:
                self.hand.text(str(int(values[0])))
            self.hand.key("enter")
            self.rest()
            self.hand.key("esc")  # leave it in the middle
            if self.until(lambda s: s["mesh"] != was) is None:
                raise Trouble("the cut did not come")
            if at is not None:
                self.over_view()
                here = self.place()
                n = "xyz".index(axis)
                self.go_to([at if i == n else v for i, v in enumerate(here)])

    def do_fill(self, args: list[str]) -> None:
        self.changed(lambda: self.hand.key("f"), "no face came between them")

    def do_undo(self, args: list[str]) -> None:
        self.over_view()
        for _ in range(int(self.one(args, 1))):
            self.hand.key("z", cmd=True)
        self.rest(4)
        there = self.look(names=True)["names"]
        self.made = [n for n in dict.fromkeys(self.made + self.gone) if n in there]
        self.ask(op="made", names=self.made)

    def meant(self, args: list[str]) -> bool:
        """Pick what is spoken of ("it", "the hat"). False: it moves by itself, so it is not a thing for hands."""
        seen = self.look(who=" ".join(args) or "it")
        if seen["who_moves"] and self.code is not None:
            return False
        if not seen["who"]:
            raise Trouble("there is nothing to do that with")
        self.pick(seen["who"])
        return True

    def do_grow(self, args: list[str]) -> None:
        """Bigger or smaller, standing where it stands: grow 1.4 the hat"""
        by = number(args[0]) if args else None
        if not by or by <= 0:
            raise Trouble("grow <times> <what>: grow 1.4 the hat")
        if not self.meant(args[1:]):
            return self.ran(f"resize(figure({' '.join(args[1:]) or 'it'!r}), {by})")
        floor = self.look(room=True)["floor"]
        self.factors([by] * 3)
        if abs(up := floor - self.look(room=True)["floor"]) > 1e-3:
            self.go_to([a + b for a, b in zip(self.place(), (0, 0, up))])

    def do_more(self, args: list[str]) -> None:
        """The same once more, beside it: more 2 the hat"""
        times = int(number(args[0]) or 1) if args else 1
        if not self.meant(args[1:]):
            return self.ran(f"another({' '.join(args[1:]) or 'it'!r}, {times})")
        for _ in range(max(1, min(20, times))):
            by = self.look(room=True)["beside"]
            self.do_copy([])
            self.do_move([str(by), "0", "0"])
            self.ask(op="made", names=self.made)

    def do_view(self, args: list[str]) -> None:
        name = (args or ["three"])[0].lower()
        self.look()
        name = {"side": "right", "above": "top", "behind": "back"}.get(name, name)
        self.turn_view(name)
        self.stay = name in VIEWS
        self.frame()

    def do_make(self, args: list[str]) -> None:
        """Movements are the one thing not done by hand: blackbird's own dance, walk, run ... (blackbird-blender.py)."""
        if self.code is None or len(args) < 2:
            raise Trouble("make <thing> <movement>: make Snowman dance")
        self.mode(edit=False)
        way = next((n for n, a in enumerate(args) if n > 1 and a in {"around", "to", "with"}), len(args))
        extra = f", {'around' if args[way] == 'around' else 'to'}={' '.join(args[way + 1:])!r}" if way < len(args) - 1 else ""
        self.ran(f"do({args[0]!r}, {' '.join(args[1:way])!r}{extra})" if args[1] != "stop" else f"stop({args[0]!r})")

    def ran(self, code: str) -> None:
        self.ask(op="made", names=self.made)
        result = self.code(code)
        if not result.get("ok"):
            raise Trouble(re.sub(r"^line \d+: \w+: | \(the \d+ statements.*$", "", str(result.get("error"))))

    def do_render(self, args: list[str]) -> None:
        self.mode(edit=False)
        self.ran(f"render({' '.join(args)!r})" if args else "render()")

    def do_save(self, args: list[str]) -> None:
        self.mode(edit=False)
        self.ran(f"save({(' '.join(args) or 'drawing')!r})")

    def finish(self) -> None:
        """Leave it as one would show it: out of edit mode, nothing selected, all of it in view at an angle."""
        seen = self.look()
        self.mode(edit=False)
        self.over_view()
        if self.look()["selected"]:
            self.hand.key("a", alt=True)
        turned = seen["facing"] and not self.stay
        if turned:
            self.turn_view("three")
        if turned or self.fresh or self.look(names=True)["far"]:
            self.frame()
            self.hand.key("num-")  # a little air around it
        self.look()
        if self.made:
            self.ask(op="made", names=self.made)

    def begin(self) -> None:
        """After a build that was stopped half-way: a field or menu may still be open."""
        self.over_view()
        self.hand.key("esc")
        self.rest(3)

    def leave(self) -> None:
        """Stopped: no more keys, but what stands there is known as blackbird's."""
        if self.made:
            self.ask(op="made", names=self.made)

    def do_drop(self, args: list[str]) -> None:
        """Delete the selected faces: a hole."""
        self.changed(lambda: (self.hand.key("x"), self.hand.key("f")), "the faces did not go away")

    # ---- colours: the material page of the panel at the right
    # Where its buttons are, in rows from the top. Two rows more with several colours in the list; a bit more in edit mode.
    PLUS, SLOTS, LIST, ASSIGN, SURFACE, COLOR, EMISSION = 2.7, 2.97, 6.95, 8.2, 9.95, 13.25, 28.0
    FIELDS = {"metal": 14.5, "rough": 15.75, "alpha": 18.25}
    PLAIN = {"color": "#e7e7e7", "metal": 0.0, "rough": 0.5, "alpha": 1.0, "glow": 0.0}

    def spot(self, row: float, across: float = 0.65) -> tuple[float, float]:
        """Where this row of the panel is on the screen, scrolled into sight if need be. across: a part of its width, or
        for the small buttons, which keep their size, how many rows' heights from the left (1 and more) or right (below 0)."""
        for _ in range(12):
            seen = self.look()
            x, y, w, h = seen["panel"]["box"]
            here = y + h - row * seen["unit"] + 1.0 - seen["panel"]["top"]
            if y + seen["unit"] < here < y + h - seen["unit"]:
                break
            self.hand.move(x + w * 0.5, y + h * 0.5)
            self.rest()
            self.hand.wheel(up=here > y + h / 2, times=3)
            self.rest(3)
        return x + (across * seen["unit"] if across >= 1 else w + across * seen["unit"] if across < 0 else w * across), here

    def panel(self) -> None:
        seen = self.look()
        if "panel" not in seen:
            raise Trouble("Blender's panel with the colours is not open")
        x, y, w, h = seen["panel"]["box"]
        if seen["panel"]["tab"] == "MATERIAL":
            return
        self.hand.move(x + w / 2, y + h / 2)
        self.rest()
        for _ in range(18):
            was = self.seen["panel"]["tab"]
            self.hand.key("tab", ctrl=True)
            self.until(lambda s: s["panel"]["tab"] != was, 0.4)
            if self.seen["panel"]["tab"] == "MATERIAL":
                self.rest(3)
                return
        raise Trouble("the colour page of the panel did not open")

    def down(self) -> float:
        """How much lower the lower part of the page is now."""
        return (2.0 if len(self.seen["slots"]) > 1 else 0.0) + (1.25 if self.seen["mode"] == "EDIT" else 0.0)

    def press(self, row: float, across: float, good: Callable[[dict], Any], sorry: str, seconds: float = 0.5) -> None:
        def do() -> None:
            self.hand.click(*self.spot(row, across))
        self.attempt(do, good, sorry, seconds=seconds, tries=3)

    def field(self, row: float, value: float, name: str) -> None:
        good = lambda s: abs((s.get("material") or {}).get(name, -9) - value) < 2e-3

        def do() -> None:
            self.hand.move(*self.spot(row + self.down()))
            self.rest(2)
            self.hand.key("enter")
            self.hand.key("a", cmd=True)
            self.hand.text(typed(value))
            self.hand.key("enter")
        self.attempt(do, good, f"{name} could not be set", seconds=0.4)

    def pick_color(self, hexed: str, row: float, name: str = "color") -> None:
        """Click the colour, then type its code into the picker that comes up."""
        def do() -> None:
            nonlocal way
            if way:  # the last clicks may have hit something else: close what is open, and the page back to how it is known
                self.shut()
                self.hand.click(*self.spot(self.SURFACE + self.down(), 0.3), ctrl=True)
                self.rest(6)
            x, y = self.spot(row)
            self.hand.click(x, y)
            self.rest(2 if way == 0 else 5)
            unit = self.seen["unit"]
            above = (y + 18.5 * unit < self.seen["window"][1]) == (way < 2)
            hx, hy = x - 3.65 * unit, y + (1.48 if above else -16.9) * unit  # it opens above the colour, or below when there is no room
            way += 1
            self.hand.click(hx, hy)
            self.hand.click(hx, hy)  # twice: into its text
            self.rest()
            self.hand.key("a", cmd=True)
            self.hand.text(hexed)
            self.hand.key("enter")
            if self.until(lambda s: (s.get("material") or {}).get(name) == hexed, 0.35) is not None:
                self.shut()
        way = 0
        self.attempt(do, lambda s: (s.get("material") or {}).get(name) == hexed, "the colour could not be typed in", seconds=0.1, tries=4)

    def shut(self) -> None:
        """A click beside the picker closes it and keeps the colour (escape would undo it, the next key would go to it).
        On the line at the bottom of the window: if no picker was open, a click in the 3D view would pick or let go of something."""
        x, y = self.seen["window"][0] * 0.6, self.seen["unit"] * 0.5
        self.hand.move(x, y)
        self.rest()
        self.hand.click(x, y)
        self.rest()

    def paint(self, looks: list[tuple[str, list[str]]]) -> None:
        want: dict[str, Any] = {}
        for verb, args in looks:
            if verb == "color":
                want["color"] = self.look(color=" ".join(a for a in args if a != ",") or "gray")["hex"]
            elif verb == "glass":
                want |= {"alpha": 0.35, "rough": 0.05}
            else:
                want[verb] = round(self.one(args, 1.0), 3)
        seen = self.look()
        edit = seen["mode"] == "EDIT"
        if not seen["active"] or (edit and not seen["picked"][2]) or (not edit and not seen["selected"]):
            raise Trouble("color what? Pick a thing or a face first")
        self.panel()
        if edit:
            if not self.seen["slots"]:
                self.press(self.LIST, 0.65, lambda s: s["material"], "the first colour did not come")
            look = self.PLAIN | want
            name = self.known(look)
            if name in self.seen["slots"]:
                n = self.seen["slots"].index(name)
                self.press(self.SLOTS + n, 0.3, lambda s: s["slot"] == n, "the colour could not be chosen")
            else:
                many = len(self.seen["slots"]) + 1
                self.press(self.PLUS, -0.97, lambda s: len(s["slots"]) == many and s["slot"] == many - 1, "no room came for the colour")
                self.rest(3)
                self.assign(self.seen["slot"])  # first of all: whatever is let go of later can be found again by it
                self.mix(look)
            n = self.seen["slot"]
            self.assign(n)
            if self.look()["picked"] != seen["picked"]:  # let go of in between: the button beside it picks what has this colour
                self.over_view()
                self.attempt(lambda: self.hand.key("a", alt=True), lambda s: not s["picked"][2], "the faces could not be let go of")
                self.press(self.ASSIGN + (2.0 if len(self.seen["slots"]) > 1 else 0.0), 0.5, lambda s: s["picked_slots"] == [n], "the faces could not be picked again")
        else:
            if len(self.seen["slots"]) > 1 and self.seen["slot"] != 0:
                self.press(self.SLOTS, 0.3, lambda s: s["slot"] == 0, "the colour could not be chosen")
            self.mix({k: (self.seen["material"] or self.PLAIN).get(k, v) for k, v in self.PLAIN.items()} | want)
            if len(self.seen["selected"]) > 1 and not self.seen["all_same"]:
                self.over_view()
                self.attempt(lambda: (self.hand.key("l", ctrl=True), self.hand.key("m")), lambda s: s["all_same"], "the others did not take the colour")

    def assign(self, n: int) -> None:
        """The picked faces take the colour chosen in the list."""
        if self.seen["picked_slots"] != [n] and self.seen["picked"][2]:
            self.press(self.ASSIGN + (2.0 if len(self.seen["slots"]) > 1 else 0.0), 0.2, lambda s: s["picked_slots"] == [n], "the faces did not take the colour")

    def known(self, look: dict[str, Any]) -> str | None:
        return self.paints.get(tuple(look.items()))

    def mix(self, look: dict[str, Any]) -> None:
        """Give the chosen place in the list this colour; if that goes wrong, tidy the page up and do what is missing."""
        who = self.seen["active"]
        try:
            return self.mix_once(look)
        except Trouble:
            self.hand.key("esc")
            self.shut()
            if self.look()["active"] != who:
                raise
            self.hand.click(*self.spot(self.SURFACE + self.down(), 0.3), ctrl=True)
            self.rest(8)
        self.mix_once(look)

    def mix_once(self, look: dict[str, Any]) -> None:
        """One made before, or a new one."""
        if (now := self.seen["material"]) and all(now.get(k) == v for k, v in look.items()):
            self.paints[tuple(look.items())] = now["name"]
            return
        row = self.LIST + (2.0 if len(self.seen["slots"]) > 1 else 0.0)
        if (name := self.known(look)) and name in self.seen["materials"]:
            def choose() -> None:
                self.hand.click(*self.spot(row, 1.0))
                self.rest(4)
                self.hand.text(name)
                self.rest(2)
                self.hand.key("enter")
            try:
                self.attempt(choose, lambda s: (s["material"] or {}).get("name") == name, "the colour was not in the list", seconds=0.4)
                if all(self.seen["material"].get(k) == v for k, v in look.items()):
                    return
            except Trouble:
                pass
        if self.seen["material"] and self.seen["material"]["users"] > 1:  # others have it too: leave theirs alone
            self.press(row, -2.95, lambda s: not s["material"], "the old colour could not be taken off")
            self.rest(3)
        if not self.seen["material"]:
            self.press(row, 0.65, lambda s: s["material"], "the new colour did not come")
            self.rest(3)
        name = self.seen["material"]["name"]
        self.paints = {k: v for k, v in self.paints.items() if v != name}
        if self.seen["material"]["color"] != look["color"]:
            self.pick_color(look["color"], self.COLOR + self.down())
        wrong = [w for w in self.FIELDS if abs(self.seen["material"][w] - look[w]) > 2e-3]
        if wrong[:2] == ["metal", "rough"]:  # tab goes from one field to the next
            def both() -> None:
                self.hand.move(*self.spot(self.FIELDS["metal"] + self.down()))
                self.rest(2)
                self.hand.key("enter")
                self.hand.key("a", cmd=True)
                self.hand.text(typed(look["metal"]))
                self.hand.key("tab")
                self.hand.key("a", cmd=True)
                self.hand.text(typed(look["rough"]))
                self.hand.key("enter")
            try:
                self.attempt(both, lambda s: all(abs(s["material"][w] - look[w]) < 2e-3 for w in wrong[:2]), "the shine could not be set", seconds=0.3, tries=1)
            except Trouble:
                pass
        for what, row in self.FIELDS.items():
            if abs(self.seen["material"][what] - look[what]) > 2e-3:
                self.field(row, look[what], what)
        if abs(self.seen["material"]["glow"] - look["glow"]) > 2e-3:
            self.glow(look)
        self.paints[tuple(look.items())] = name

    def glow(self, look: dict[str, Any]) -> None:
        """Its own fold of the page: opened once, then it stays open."""
        strength = self.EMISSION + 2.5
        try:
            self.attempt_once(lambda: self.field(strength, look["glow"], "glow"))
        except Trouble:
            self.hand.click(*self.spot(self.EMISSION + self.down(), 0.3))
            self.rest(6)
            self.field(strength, look["glow"], "glow")
        if self.seen["material"]["glows"] != look["color"]:
            self.pick_color(look["color"], self.EMISSION + 1.25 + self.down(), "glows")

    def attempt_once(self, do: Callable[[], Any]) -> None:
        whole, self.attempt = self.attempt, lambda *a, tries=1, **k: whole(*a, tries=1, **k)  # type: ignore[method-assign]
        try:
            do()
        finally:
            del self.attempt


# ---------------------------------------------------------------- the hand itself

class TestHand:
    """Presses keys inside a Blender opened with --enable-event-simulate: for tests, without taking the real mouse."""
    KEYS = {"enter": "RET", "tab": "TAB", "esc": "ESC", "del": "DEL", "backspace": "BACK_SPACE", "home": "HOME", "f2": "F2", "f3": "F3",
            "-": "MINUS", ".": "PERIOD", "num.": "NUMPAD_PERIOD", "num-": "NUMPAD_MINUS", " ": "SPACE", ",": "COMMA", "=": "EQUAL"} \
        | {f"num{n}": f"NUMPAD_{n}" for n in range(10)} | dict(zip("0123456789", ("ZERO", "ONE", "TWO", "THREE", "FOUR", "FIVE", "SIX", "SEVEN", "EIGHT", "NINE")))

    def __init__(self, ask: Callable[..., dict[str, Any]]) -> None:
        self.ask, self.at = ask, (0, 0)
        self.waiting: list[dict] = []

    def window(self, seen: dict) -> None:
        pass

    def send(self, events: list[dict]) -> None:
        for e in events:
            e.setdefault("x", self.at[0])
            e.setdefault("y", self.at[1])
        self.waiting += events

    def flush(self) -> None:
        events, self.waiting = self.waiting, []
        if events:
            self.ask(op="events", list=events)

    def key(self, key: str, shift: bool = False, ctrl: bool = False, alt: bool = False, cmd: bool = False) -> None:
        self.send(self.press(key, key if len(key) == 1 and not (ctrl or alt or cmd or shift) else None, shift=shift, ctrl=ctrl, alt=alt, oskey=cmd))

    def press(self, key: str, char: str | None, **mod: bool) -> list[dict]:
        kind = self.KEYS.get(key) or (key.upper() if key.isascii() and key.isalpha() and len(key) == 1 else "A")
        mod = {k: v for k, v in mod.items() if v}
        return [{"type": kind, "value": "PRESS", **({"unicode": char} if char else {}), **mod}, {"type": kind, "value": "RELEASE", **mod}]

    def text(self, text: str) -> None:
        self.send([e for c in text for e in self.press(c.lower(), c)])

    def move(self, x: float, y: float) -> None:
        self.at = (round(x), round(y))
        self.send([{"type": "MOUSEMOVE", "value": "NOTHING"}])

    def click(self, x: float, y: float, shift: bool = False, alt: bool = False, ctrl: bool = False) -> None:
        self.move(x, y)
        self.flush()
        time.sleep(0.012)
        mod = {k: True for k, v in (("shift", shift), ("alt", alt), ("ctrl", ctrl)) if v}
        self.send([{"type": "LEFTMOUSE", "value": v, **mod} for v in ("PRESS", "RELEASE")])

    def drag(self, x0: float, y0: float, x1: float, y1: float) -> None:
        self.send([{"type": "LEFTMOUSE", "value": "PRESS"}])
        self.flush()
        for part in (0.3, 0.7, 1.0):
            time.sleep(0.012)
            self.move(x0 + (x1 - x0) * part, y0 + (y1 - y0) * part)
            self.flush()
        time.sleep(0.012)
        self.send([{"type": "LEFTMOUSE", "value": "RELEASE"}])

    def wheel(self, up: bool, times: int = 1) -> None:
        self.send([{"type": "WHEELUPMOUSE" if up else "WHEELDOWNMOUSE", "value": "PRESS"} for _ in range(times)])


class MacHand:
    """The real keyboard and mouse. Keys go to Blender itself, clicks to the screen, as if you did it."""
    MOVE, DOWN, UP, DRAG = 5, 1, 2, 6                      # kCGEventMouseMoved, LeftMouseDown, LeftMouseUp, LeftMouseDragged
    HELD = {"shift": (56, 1 << 17), "ctrl": (59, 1 << 18), "alt": (58, 1 << 19), "cmd": (55, 1 << 20)}
    CODES = {"enter": 36, "tab": 48, "esc": 53, "del": 117, "backspace": 51, "home": 115, "f2": 120, "f3": 99, " ": 49,
             "num0": 82, "num1": 83, "num2": 84, "num3": 85, "num4": 86, "num5": 87, "num6": 88, "num7": 89, "num8": 91, "num9": 92, "num.": 65, "num-": 78}
    FN = {115, 117, 119, 120, 99, 116, 121, 123, 124, 125, 126}  # keys with fn in themselves; others must not take over one that is held
    US = dict(zip("asdfhgzxcv", range(10))) | dict(zip("bqweryt123465=97-80]ou[ip", range(11, 36))) | dict(zip("lj'k;\\,/nm.", range(37, 48)))

    def __init__(self, front: Callable[[], int], layout: Callable[[], dict[str, tuple[int, int]]] | None = None, panel: Any = None) -> None:
        import Quartz
        self.panel = panel  # blackbird's own window, which makes way
        self.q, self.front, self.layout = Quartz, front, layout or (lambda: {})
        self.source = Quartz.CGEventSourceCreate(Quartz.kCGEventSourceStateHIDSystemState)
        Quartz.CGEventSourceSetLocalEventsSuppressionInterval(self.source, 0)
        self.pid, self.box, self.scale, self.read, self.flags = 0, (0.0, 0.0, 1.0, 1.0), 2.0, -1e9, 0
        self.away, self.used, self.working = False, -1e9, threading.Event()
        threading.Thread(target=self.watch, daemon=True).start()

    def fresh(self) -> None:
        """A new list of steps, with Blender just brought to the front."""
        self.pid, self.away, self.read = 0, False, -1e9
        if self.panel is not None:
            self.panel.give_way()

    def watch(self) -> None:
        """Look 150 times a second whether another app came in front, while the hands work. A click that was on its way just then
        brings Blender back, and a look only now and then never saw that you had left (2026-12-22: 60 more steps were done)."""
        while True:
            self.working.wait()
            if time.monotonic() - self.used > 0.5:
                self.working.clear()
            elif self.pid and (now := self.front()) and now != self.pid:
                self.away = True
            time.sleep(0.0065)

    def still(self) -> None:
        """Right before a click: is Blender in front? The click goes to whatever is there."""
        if not self.away and (now := self.front()) and now != self.pid:
            self.away = True
        if self.away:
            raise Halt(AWAY)

    @property
    def at(self) -> tuple[int, int]:
        """Where the pointer is now, in Blender's pixels: you may have moved it."""
        p = self.q.CGEventGetLocation(self.q.CGEventCreate(None))
        x, y, _, h = self.box
        return round((p.x - x) * self.scale), round((y + h - p.y) * self.scale)

    def window(self, seen: dict) -> None:
        """Blender's window on the screen. Another app in front means you took over: then nothing more is pressed."""
        self.used = time.monotonic()
        self.working.set()
        if self.away:
            raise Halt(AWAY)
        if time.monotonic() - self.read < 0.05:
            return
        self.pid = seen["pid"]
        self.still()
        q = self.q
        mine = [w for w in q.CGWindowListCopyWindowInfo(q.kCGWindowListOptionOnScreenOnly | q.kCGWindowListExcludeDesktopElements, q.kCGNullWindowID) or []
                if w.get("kCGWindowOwnerPID") == self.pid and not w.get("kCGWindowLayer")]
        if not mine:
            raise Trouble("Blender's window is not on this desktop")
        b = max((w["kCGWindowBounds"] for w in mine), key=lambda b: b["Width"] * b["Height"])
        self.box, self.scale = (b["X"], b["Y"], b["Width"], b["Height"]), seen["window"][0] / b["Width"]
        self.read = time.monotonic()

    def flush(self) -> None:
        pass

    def key(self, key: str, shift: bool = False, ctrl: bool = False, alt: bool = False, cmd: bool = False) -> None:
        held = [k for k, on in (("shift", shift), ("ctrl", ctrl), ("alt", alt), ("cmd", cmd)) if on]
        self.hold(held)
        self.tap(key)
        self.let_go(held)

    def hold(self, held: list[str]) -> None:
        for name in held:
            self.flags |= self.HELD[name][1]
            self.post(self.HELD[name][0], True)

    def let_go(self, held: list[str]) -> None:
        for name in reversed(held):
            self.flags &= ~self.HELD[name][1]
            self.post(self.HELD[name][0], False)

    def tap(self, key: str, char: str = "") -> None:
        code, flags = self.CODES.get(key), 0
        if code is None:
            code, flags = self.layout().get(key) or (self.US.get(key.lower(), 0), 0)
        for down in (True, False):
            self.post(code, down, flags, char)

    def post(self, code: int, down: bool, flags: int = 0, char: str = "") -> None:
        q = self.q
        event = q.CGEventCreateKeyboardEvent(self.source, code, down)
        own = q.CGEventGetFlags(event) & (q.kCGEventFlagMaskNumericPad | (q.kCGEventFlagMaskSecondaryFn if code in self.FN else 0))
        q.CGEventSetFlags(event, own | self.flags | flags)
        if char:
            q.CGEventKeyboardSetUnicodeString(event, len(char.encode("utf-16-le")) // 2, char)
        q.CGEventPostToPid(self.pid, event)

    def text(self, text: str) -> None:
        for c in text:
            self.tap(c, c)

    def mouse(self, kind: int, x: float, y: float, clicks: int = 0) -> None:
        q, (left, top, _, h) = self.q, self.box
        self.put = (round(x), round(y))
        place = (left + x / self.scale, top + h - y / self.scale)
        if self.panel is not None:
            self.panel.let_through(*place)
        event = q.CGEventCreateMouseEvent(self.source, kind, place, q.kCGMouseButtonLeft)
        if clicks:
            q.CGEventSetIntegerValueField(event, q.kCGMouseEventClickState, clicks)
        q.CGEventSetFlags(event, self.flags)
        q.CGEventPost(q.kCGHIDEventTap, event)

    def move(self, x: float, y: float) -> None:
        self.mouse(self.MOVE, x, y)

    def click(self, x: float, y: float, shift: bool = False, alt: bool = False, ctrl: bool = False) -> None:
        held = [k for k, on in (("shift", shift), ("alt", alt), ("ctrl", ctrl)) if on]
        self.still()
        self.move(x, y)
        time.sleep(0.02)
        self.still()
        self.hold(held)
        if held:
            time.sleep(0.01)  # these go to Blender itself, the click by way of the screen
        self.mouse(self.DOWN, x, y, 1)
        self.mouse(self.UP, x, y, 1)
        if held:
            time.sleep(0.02)
        self.let_go(held)

    def drag(self, x0: float, y0: float, x1: float, y1: float) -> None:
        self.still()
        self.mouse(self.DOWN, x0, y0, 1)
        for part in (0.3, 0.7, 1.0):
            time.sleep(0.016)
            self.mouse(self.DRAG, x0 + (x1 - x0) * part, y0 + (y1 - y0) * part)
        time.sleep(0.016)
        self.mouse(self.UP, x1, y1, 1)

    def wheel(self, up: bool, times: int = 1) -> None:
        q = self.q
        self.still()
        for _ in range(times):
            q.CGEventPost(q.kCGHIDEventTap, q.CGEventCreateScrollWheelEvent(self.source, q.kCGScrollEventUnitLine, 1, 1 if up else -1))
            time.sleep(0.008)


# ---------------------------------------------------------------- building while the steps are still being written

AWAY = "another app came in front"


class Job:
    def __init__(self, key: str) -> None:
        self.key, self.lines, self.done, self.whole = key, [], 0, False
        self.wrong: list[str] = []
        self.how: list[str] = []  # what things looked like when a step went wrong, for the log
        self.halted = ""
        self.at, self.began, self.finished = time.monotonic(), time.time(), threading.Event()
        self.first_s = 0.0
        self.busy = 0.0


class Builder:
    """Takes lists of steps, also one that is still being written, and does them one after another."""

    def __init__(self, hands: Callable[[Callable[[], bool]], Hands], ready: Callable[[], None], stopped_since: Callable[[float], bool] = lambda t: False,
                 told: Callable[[str], None] = lambda line: None) -> None:
        self.make, self.ready, self.stopped_since, self.told = hands, ready, stopped_since, told
        self.hands: Hands | None = None
        self.job: Job | None = None
        self.change = threading.Condition()
        threading.Thread(target=self._work, daemon=True).start()

    def part(self, key: str, text: str) -> bool:
        """The steps written so far. Never waits. True: the person went to another app, so nothing more is built."""
        lines = lines_of(text, whole=False)
        with self.change:
            job = self.job
            if job is None or job.key != key:
                if job is not None and not job.finished.is_set() and job.whole:
                    return False  # the one before is still being built
                if not lines:
                    return False
                job = self.job = Job(key)
            if lines[:len(job.lines)] == job.lines and not job.whole:
                job.lines, job.at = lines, time.monotonic()
                self.change.notify_all()
            return job.halted == AWAY

    def run(self, text: str, seconds: float = 280.0) -> dict[str, Any]:
        """All the steps are there: do what is left of them, and say how it went."""
        lines = lines_of(text, whole=True)
        with self.change:
            job = self.job
            if self.cut_off():
                pass  # you left while it was being written: whatever the rest is, it is not begun
            elif job is None or job.whole or lines[:len(job.lines)] != job.lines or time.monotonic() - job.at > 120:
                job = self.job = Job("")
            job.lines, job.whole, job.at = lines, True, time.monotonic()
            self.change.notify_all()
        if not job.finished.wait(seconds):
            job.halted = "it took too long"
        reply: dict[str, Any] = {"ok": not job.wrong and not job.halted, "done": job.done - len(job.wrong), "ms": round(job.busy * 1000), "front": "Blender"}
        if job.halted == "stopped":
            reply |= {"stopped": True, "error": "The person said stop: do nothing more and wait."}
        elif job.halted == AWAY:
            reply |= {"left": True, "error": f"Stopped after {job.done} of {len(job.lines)} steps: {AWAY}. What is built stays. The person is busy "
                      "there: do nothing more now. When they say go on, do the steps that are left."}
        elif job.halted:
            reply["error"] = f"Stopped after {job.done} of {len(job.lines)} steps: {job.halted}. What is built so far stays."
        if job.how:
            reply["how"] = job.how[:12]
        if job.wrong and not job.halted:
            reply["error"] = f"{len(job.wrong)} of {len(job.lines)} steps did not work, all others did: " + "; ".join(job.wrong)[:900]
        return reply

    def cut_off(self) -> bool:
        """You went to another app, and the list of steps is still being written."""
        return self.job is not None and self.job.halted == AWAY and not self.job.whole

    def forget(self) -> None:
        """Another request begins: a list that was cut off is not waited for."""
        with self.change:
            if self.cut_off():
                self.job = None

    def _next(self) -> tuple[Job, str | None]:
        with self.change:
            while True:
                job = self.job
                if job is not None and not job.finished.is_set():
                    if job.done < len(job.lines) and not job.halted:
                        return job, job.lines[job.done]
                    if job.whole:
                        return job, None
                self.change.wait()

    def _work(self) -> None:
        begun: Job | None = None
        broken = False
        while True:
            job, line = self._next()
            t0 = time.monotonic()
            try:
                if begun is not job:
                    begun = job
                    self.ready()
                    self.hands = self.make(lambda: self.stopped_since(self.job.began if self.job else 0.0))
                    if broken:
                        self.hands.begin()
                        broken = False
                if line is None:
                    if not job.halted and job.done:
                        self.hands.finish()
                else:
                    self.hands.run(line)
            except Halt as exc:
                job.halted = str(exc)
            except Trouble as exc:
                if line is not None:
                    job.wrong.append(f"`{line[:60]}`: {exc}")
                    try:
                        job.how.append(f"{line[:60]}: {exc} | {self.hands.state()}")
                    except Exception:  # only for the log
                        pass
            except Exception as exc:  # Blender was closed, or a mistake of ours: say so instead of hanging
                job.halted = f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__
            if job.halted and not broken:
                broken = True
                try:
                    if self.hands is not None:
                        self.hands.leave()
                except Exception:  # Blender is closed
                    pass
            job.busy += time.monotonic() - t0
            if line is None:
                job.finished.set()
            elif not job.halted:
                self.told(line)
                job.done += 1

