#!/usr/bin/env python
"""blackbird-board.py: moves on a chess board, without a screen. The boards are drawn here, with plain pieces of their own."""
import importlib.util, json, random, sys, tempfile, types
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("blackbird_board", ROOT / "blackbird-board.py")
b = importlib.util.module_from_spec(spec); spec.loader.exec_module(b)
passed = failed = 0


def check(name, ok, more=""):
    global passed, failed
    passed, failed = passed + bool(ok), failed + (not ok)
    print(("✓ " if ok else "✗ ") + name + (f"   {more}" if not ok else ""))


# ---- what is a move

def say(text): return b.said(text)
for text, want in (
        ("Play pawn to d five.", ("p", "d5", "")), ("Knight to c six", ("n", "c6", "")), ("play night to f six", ("n", "f6", "")), ("Bishop takes f7", ("b", "f7", "")), ("queen h5, check", ("q", "h5", "")),
        ("Rook a to d one", ("r", "d1", "a")), ("knight b to d two", ("n", "d2", "b")), ("rook one to e one", ("r", "e1", "1")), ("knight b1 to d2", ("n", "d2", "b1")), ("move the pawn to before", ("p", "b4", "")),
        ("king g eight", ("k", "g8", "")), ("the horse to see four", ("n", "c4", "")), ("play e four", ("p", "e4", "")), ("e4", ("p", "e4", "")), ("Queen to h5, checkmate!", ("q", "h5", ""))):
    got = say(text)
    check(f"a move: {text}", got and (got["piece"], got["to"], got["from"]) == want, got)
check("from square to square", say("e2 to e4") == {"from": "e2", "to": "e4"} == say("move e two to e four"), say("e2 to e4"))
check("a piece takes a piece", say("queen takes the knight") == {"piece": "q", "what": "n"}, say("queen takes the knight"))
for text, want in (("castle", "?"), ("castle kingside", "k"), ("long castle", "q"), ("castle on the queen side", "q"), ("short castling", "k")):
    check(f"castling: {text}", say(text) == {"castle": want}, say(text))
for text in ("Done", "done.", "gone", "height", "cone", "play a song", "play the next one", "play two to five", "to be or", "see two", "see you at five", "king of the hill", "play queen", "open a one to one", "rock on", "play rook",
             "search for a knight", "go to b", "the queen is here", "add a two", "be there at eight", "type e4", "castle in the sky", "play bishop to", "move it to d", "take a knight to dinner", "play c", "close tab three", "before"):
    check(f"no move: {text}", say(text) is None, say(text))


# ---- drawn boards

START = {**{n: "b" + b._ROW[n] for n in range(8)}, **{8 + n: "bp" for n in range(8)}, **{48 + n: "wp" for n in range(8)}, **{56 + n: "w" + b._ROW[n] for n in range(8)}}
SHAPES = {"p": [("e", 38, 30, 62, 54), ("r", 32, 62, 68, 82)], "r": [("r", 22, 20, 78, 36), ("r", 32, 36, 68, 82)], "n": [("p", 28, 82, 74, 82, 74, 40, 48, 16, 22, 50, 50, 50)], "b": [("e", 34, 14, 66, 62), ("r", 22, 72, 78, 82)],
          "q": [("p", 14, 22, 36, 50, 50, 14, 64, 50, 86, 22, 72, 84, 28, 84)], "k": [("r", 44, 10, 56, 40), ("r", 32, 18, 68, 28), ("e", 18, 38, 82, 86)]}


def draw(found, bottom="w", side=63.0, at=(210.0, 90.0), colours=((240, 217, 181), (181, 136, 99)), marked=(), size=(1000, 760), noise=0):
    big = Image.new("RGB", (size[0] * 2, size[1] * 2), (38, 36, 33)); pen = ImageDraw.Draw(big)
    pen.rectangle((1500, 200, 1960, 900), fill=(60, 58, 55)); pen.text((1540, 240), "1. e4 e5", fill=(230, 230, 230))
    for n in range(64):
        x, y = (at[0] + n % 8 * side) * 2, (at[1] + n // 8 * side) * 2
        colour = colours[(n // 8 + n % 8) % 2]
        if b.called(n, bottom) in marked:
            colour = tuple((c + m) // 2 for c, m in zip(colour, (155, 199, 0)))
        pen.rectangle((x, y, x + 2 * side - 1, y + 2 * side - 1), fill=colour)
        if what := found.get(n):
            fill, line = ((250, 250, 250), (30, 30, 30)) if what[0] == "w" else ((40, 38, 36), (10, 10, 10))
            for kind, *points in SHAPES[what[1]]:
                spots = [(x + px / 100 * 2 * side, y + py / 100 * 2 * side) for px, py in zip(points[::2], points[1::2])]
                {"e": pen.ellipse, "r": pen.rectangle}.get(kind, lambda s, **k: pen.polygon(s, **{**k, "width": 4}))(spots, fill=fill, outline=line, width=4)
    return big.resize(size, Image.Resampling.LANCZOS)


def turned(found): return {63 - n: what for n, what in found.items()}


folder = Path(tempfile.mkdtemp(prefix="skr", dir="/tmp"))
b.S.update(LIVE_DIR=folder)
board = b.find(draw(START))
check("the board is found", board and abs(board[0] - 210) < 1.2 and abs(board[1] - 90) < 1.2 and abs(board[2] - 63) < 0.3, board)
for side, at in ((41.5, (30, 20)), (62.75, (188.4, 61.2)), (84, (12, 9)), (90.0, (270, 20))):
    got = b.find(draw(START, side=side, at=at))
    check(f"... with squares of {side}", got and abs(got[2] - side) < 0.3 and abs(got[0] - at[0]) < 1.5, got)
check("... also in pale colours", b.find(draw(START, colours=((255, 242, 214), (252, 221, 232)))) is not None)
table = Image.new("RGB", (1000, 760), "white"); pen = ImageDraw.Draw(table)
for k in range(20): pen.line((0, k * 40, 1000, k * 40), fill="grey"); pen.line((k * 60, 0, k * 60, 760), fill="grey"); pen.text((k * 60 + 5, 50), "12.5", fill="black")
check("a table is no board", b.find(table) is None)
check("nor is an empty page, or a tiny picture", b.find(Image.new("RGB", (900, 700), "white")) is None and b.find(Image.new("RGB", (90, 70), "white")) is None)
half = draw(START).crop((0, 0, 1000, 400))
check("nor half a board", b.find(half) is None, b.find(half))


def refused(image):
    try: return b.position(image) and ""
    except LookupError as why: return str(why)


middle = {n: what for n, what in START.items() if n not in (1, 6, 8, 12, 51, 52, 57, 62)} | {21: "bn", 18: "bn", 28: "bp", 36: "wp", 45: "wn", 42: "wn"}
check("pieces never seen before go to Claude", "new to me" in refused(draw(middle)), refused(draw(middle)))
_, found, bottom, _, _ = b.position(draw(START))
check("the beginning of a game is read", found == START and bottom == "w", found)
check("... and kept for the next start", len(json.loads((folder / "board.json").read_text())) == 1)
b.SETS.clear(); b.NOW.update(bottom="", at=-1e9)
_, found, bottom, _, _ = b.position(draw(middle))
check("so a game in the middle is read too, from the file", found == middle and bottom == "w", found)
_, found, bottom, _, _ = b.position(draw(turned(middle), "b"))
check("... and from Black's side", found == turned(middle) and bottom == "b", (bottom, found))
_, found, bottom, _, _ = b.position(draw(turned(START), "b"))
check("a beginning from Black's side", found == turned(START) and bottom == "b", bottom)
_, found, _, _, _ = b.position(draw(middle, side=84, at=(12, 9)))
check("in another size", found == middle, found)
bare = {4: "bk", 60: "wk", 20: "wq"}
b.NOW.update(bottom="", at=-1e9)
check("whose side is whose is not guessed", "which side" in refused(draw({12: "bk", 20: "wk", 50: "wq"})), refused(draw({12: "bk", 20: "wk", 50: "wq"})))
b.NOW.update(bottom="b", at=b.time.monotonic())
check("... but remembered", refused(draw({12: "bk", 20: "wk", 50: "wq"})) == "")
b.NOW.update(bottom="", at=-1e9)
rnd, right = random.Random(3), 0
for turn in range(12):
    spots = rnd.sample(range(64), 22)
    some = {spots[0]: "wk", spots[1]: "bk"} | {n: rnd.choice("wb") + rnd.choice("qrbnp") for n in spots[2:]}
    got, sure = b.read(b.look(image := draw(some), b.find(image)), b.sets()[0]); right += got == some and sure > 0.8
check("twelve wild positions", right == 12, right)


# ---- which piece

def go(text, found, bottom="w", last=""):
    try: start, end = b.meant(b.said(text), found, bottom, last)
    except LookupError as why: return str(why)
    return f"{b.called(start, bottom)} {b.called(end, bottom)}"


def at(**places): return {b.place(square, "w"): what for square, what in places.items()}


for text, want in (("pawn to e4", "e2 e4"), ("knight to f3", "g1 f3"), ("bishop to c4", "no piece can do that"), ("knight to c6", "b8 c6"), ("castle", "no piece can do that"), ("pawn to e5", "e7 e5"), ("pawn to e6", "e7 e6"), ("e2 to e4", "e2 e4")):
    check(f"at the beginning: {text}", go(text, START) == want, go(text, START))
check("Black's own pieces first, seen from Black's side", go("pawn to e5", turned(START), "b") == "e7 e5" and go("knight to f6", turned(START), "b") == "g8 f6")
both = at(e1="wk", e8="bk", e4="wp", e7="bp")
check("both could go there: the one at the bottom", go("pawn to e5", both) == "e4 e5")
check("... unless it has just moved", go("pawn to e5", both, last="w") == "e7 e5")
two = at(e1="wk", e8="bk", b1="wn", f3="wn")
check("two knights: not guessed", "more than one" in go("knight to d2", two)); check("... but told apart", go("knight b to d2", two) == "b1 d2" and go("knight f to d2", two) == "f3 d2" and go("knight 3 to d2", two) == "f3 d2")
check("one of two would leave the king in check", go("knight to d2", at(e1="wk", e8="br", h8="bk", e4="wn", b1="wn")) == "b1 d2", go("knight to d2", at(e1="wk", e8="br", h8="bk", e4="wn", b1="wn")))
check("a pawn takes", go("pawn takes d5", at(e1="wk", e8="bk", e4="wp", d5="bp")) == "e4 d5"); check("... in passing", go("pawn takes d6", at(e1="wk", e8="bk", e5="wp", d5="bp")) == "e5 d6")
check("a pawn does not take straight ahead", "no piece" in go("pawn to e5", at(e1="wk", h8="bk", e4="wp", e5="br")))
check("nothing is jumped over", "no piece" in go("rook to a8", at(e1="wk", e8="bk", a1="wr", a4="wp")) and "no piece" in go("pawn to e4", at(e1="wk", e8="bk", e2="wp", e3="bn")))
check("queen takes knight", go("queen takes knight", at(e1="wk", e8="bk", d1="wq", d6="bn", a8="br")) == "d1 d6")
castles = at(e1="wk", e8="bk", a1="wr", h1="wr")
check("castling to both sides", go("castle kingside", castles) == "e1 g1" and go("castle queenside", castles) == "e1 c1" and "more than one" in go("castle", castles))
check("... where only one is open", go("castle", castles | at(f1="wb")) == "e1 c1"); check("... and by the king's move", go("king to g1", castles) == "e1 g1")


# ---- doing it

class Told(Exception): pass


class Table:
    """A board that obeys clicks. lose: so many clicks get lost; waits: it is the other side's turn."""
    def __init__(self, found, bottom="w", lose=0, stuck=False, waits=False):
        self.found, self.bottom, self.lose, self.stuck, self.waits, self.held, self.clicks, self.marked = dict(found), bottom, lose, stuck, waits, None, [], ()
        S = b.S; S["D"] = types.SimpleNamespace(target=lambda: types.SimpleNamespace(box=(100, 50, 1000, 760)), actuator=self); S["window_image"] = lambda box: draw(self.found, self.bottom, marked=self.marked)
        S["LIVE"] = types.SimpleNamespace(get=lambda: {"origin": (0, 0)}); S["MAC"] = types.SimpleNamespace(Told=Told)
    def click(self, x, y):
        self.clicks.append((x, y)); n = int((y - 50 - 90) // 63) * 8 + int((x - 100 - 210) // 63)
        if self.lose: self.lose -= 1; return
        if self.stuck: return
        if self.held is None: self.held = n if n in self.found else None
        elif self.waits: self.marked = (b.called(self.held, self.bottom), b.called(n, self.bottom)); self.held = None
        else: self.found[n] = self.found.pop(self.held); self.held = None


b.time.sleep, sleep = lambda s: None, b.time.sleep
t = Table(START); done = b.play(b.said("knight to f3"))
check("two clicks, in the middle of the squares", done == "g1 to f3" and t.found.get(45) == "wn" and len(t.clicks) == 2 and abs(t.clicks[0][0] - (310 + 6.5 * 63)) <= 1 and abs(t.clicks[0][1] - (140 + 7.5 * 63)) <= 1, (done, t.clicks))
t = Table(turned(START), "b"); check("from Black's side", b.play(b.said("knight to f6")) == "g8 to f6" and t.found.get(63 - 21) == "bn", t.clicks)
t = Table(START, waits=True); b.play(b.said("pawn to e4")); check("marked for later: that is enough", len(t.clicks) == 2, t.clicks)
b.time.sleep = sleep
t = Table(START, lose=2); check("lost clicks are done again", b.play(b.said("pawn to e4")) == "e2 to e4" and len(t.clicks) == 4, t.clicks)
t = Table(START, stuck=True)
try: b.play(b.said("pawn to e4")); told = ""
except Told as what: told = str(what)
check("what the board does not take is told, briefly", told == "Not possible" and len(t.clicks) <= 6, (told, len(t.clicks)))
b.S["window_image"] = lambda box: table
try: b.play(b.said("pawn to e4")); why = ""
except LookupError as what: why = str(what)
check("without a board it goes to Claude", "no chess board" in why, why)
b.S["window_image"] = lambda box: None
try: b.play(b.said("pawn to e4")); why = ""
except LookupError as what: why = str(what)
check("... and without a picture", "no picture" in why, why)

print(f"\n{passed} passed, {failed} failed")
sys.exit(bool(failed))
