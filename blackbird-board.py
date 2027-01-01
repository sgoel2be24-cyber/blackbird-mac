"""A chess board on the screen: where its squares are, what stands on them, and which piece a spoken move means.

"Knight to f6" was done by Claude from the picture, in 1.3 to 2.7 s a move (2027-01-01). Here it takes the picture, two clicks and no thinking.
What the pieces look like is learnt from a game's first moves, when it is known what stands where, and kept in live/board.json.
What is not certain is left to Claude: LookupError."""
import json, re, time

S: dict = {}  # the names of blackbird.py
SIDE = 32  # a square is looked at in this many dots
NOW: dict = {"bottom": "", "at": -1e9}  # whose pieces were at the bottom of the board seen last

# ---- what was said

_PIECE = {"p": "pawns?|pond|pon|prawn|porn", "n": "knights?|night|nite|horse", "b": "bishops?", "r": "rooks?|rock|brook", "q": "queens?", "k": "kings?"}
_PIECES = "|".join(f"(?P<{name}>{words})" for name, words in _PIECE.items())
_FILE = {"a": "a|ay", "b": "b|be|bee", "c": "c|see|sea", "d": "d|dee", "e": "e", "f": "f|eff", "g": "g|gee|jee", "h": "h|age|aitch|each"}
_RANK = {"1": "1|one|won", "2": "2|two|to|too", "3": "3|three", "4": "4|four|for", "5": "5|five", "6": "6|six", "7": "7|seven", "8": "8|eight|ate"}
_ANY_FILE, _ANY_RANK = "|".join(_FILE.values()), "|".join(_RANK.values())
_SQUARE = rf"(?:[a-h][1-8]|(?:{_ANY_FILE})[ -](?:{_ANY_RANK}))"  # (with a space: "done" and "height" are no squares)
_PLAIN = r"(?:[a-h][1-8]|[a-h][ -](?:[1-8]|one|two|three|four|five|six|seven|eight))"
_TAKES = r"(?:takes?|captures?|x|eats?)"
_MOVE = re.compile(rf"(?:(?:now |then |and |ok(?:ay)? |please )*(?:play|move|push|put|bring|take) )?(?:(?:the|my|a) )?(?:{_PIECES})"
                   rf"(?: (?:on |from )?(?P<from>(?:{_ANY_FILE})(?= )|(?:[1-8]|one|three|five|six|seven|eight)(?= )|{_SQUARE}))??"
                   rf"(?: (?P<takes>{_TAKES})(?: on)?| to| two| 2| on| onto| into)?(?: (?:the )?(?P<to>{_SQUARE}|before))")
_TAKE = re.compile(rf"(?:(?:play|move) )?(?:(?:the|my) )?(?:{_PIECES}) {_TAKES} (?:the |his |her |their )?(?P<what>{'|'.join(_PIECE.values())})")
_FROM_TO = re.compile(rf"(?:(?:play|move|push) )?(?P<from>{_PLAIN})(?: to| two| 2)? (?P<to>{_SQUARE})")
_PAWN = re.compile(rf"(?:play|move to|push(?: to)?) (?P<to>{_SQUARE})|(?P<only>{_PLAIN})")
_CASTLE = re.compile(r"(?:(?:play|do|now|please) )*(?:(?:castles?|castling)(?: (?:on )?(?:the )?)?(?P<side>king|queen|short|long)?(?:['’]?s)?(?: ?side)?|(?P<way>short|long|king ?side|queen ?side) (?:castles?|castling))")


def _name(word: str, table: dict) -> str:
    return next((name for name, words in table.items() if re.fullmatch(words, word)), "")


def _square(words: str) -> str:
    """"e five", "E5", "see-4" -> "e5", "c4"; "e" -> "e", "five" -> "5"."""
    words = words.strip().replace("-", " ")
    if words == "before":
        return "b4"
    for name, said in _FILE.items():
        if m := re.fullmatch(rf"(?:{said}) ?({_ANY_RANK})", words):
            return name + _name(m.group(1), _RANK)
    return _name(words, _FILE) or _name(words, _RANK)


def said(text: str) -> dict | None:
    """What move these words name: piece, to, from (a square, a file or a rank), what (the piece taken), castle. None: they are no move."""
    low = re.sub(r"[.,!?]+(?= |$)", "", " ".join(text.lower().split()))
    low = re.sub(r" (?:(?:and )?(?:check ?mate|check|mate)|please|now)$", "", low)
    if m := _CASTLE.fullmatch(low):
        side = m.group("side") or m.group("way") or ""
        return {"castle": "q" if re.match("queen|long", side) else "k" if side else "?"}
    if m := _MOVE.fullmatch(low):
        return {"piece": next(p for p in _PIECE if m.group(p)), "to": _square(m.group("to")), "from": _square(m.group("from") or ""),
                "takes": bool(m.group("takes"))}
    if m := _TAKE.fullmatch(low):
        return {"piece": next(p for p in _PIECE if m.group(p)), "what": _name(m.group("what"), _PIECE)}
    if m := _FROM_TO.fullmatch(low):
        return {"from": _square(m.group("from")), "to": _square(m.group("to"))}
    if m := _PAWN.fullmatch(low):
        return {"piece": "p", "to": _square(m.group("to") or m.group("only")), "from": ""}
    return None


# ---- where the board is

def find(image) -> tuple[float, float, float] | None:
    """(left, top, side of a square) of a board in this picture. The corners between its squares are looked for: light and dark meet there crosswise,
    and no piece reaches them."""
    import numpy as np

    grey = np.asarray(image.convert("L"), np.float32)
    high, wide = grey.shape
    d = 5
    if high < 250 or wide < 250:
        return None
    whole = np.zeros((high + 1, wide + 1), np.float64)
    whole[1:, 1:] = grey.cumsum(0).cumsum(1)
    mean = (whole[d:, d:] - whole[:-d, d:] - whole[d:, :-d] + whole[:-d, :-d]) / d / d  # [y, x]: of the d dots from there on
    g = 1  # (the line between two squares is a mixture of both)
    ys, xs = mean.shape[0] - d - 2 * g, mean.shape[1] - d - 2 * g
    a, b = mean[:ys, :xs], mean[:ys, d + 2 * g:d + 2 * g + xs]
    c, e = mean[d + 2 * g:d + 2 * g + ys, :xs], mean[d + 2 * g:d + 2 * g + ys, d + 2 * g:d + 2 * g + xs]
    cross = (a + e - b - c) / 2
    strong = np.abs(cross) - 0.5 * (np.abs(a - e) + np.abs(b - c))
    n = 8  # the best place in every patch of 8 by 8
    ph, pw = strong.shape[0] // n, strong.shape[1] // n
    patches = strong[:ph * n, :pw * n].reshape(ph, n, pw, n).transpose(0, 2, 1, 3).reshape(ph, pw, n * n)
    best = patches.argmax(2)
    value = np.take_along_axis(patches, best[..., None], 2)[..., 0]
    rows, cols = np.nonzero(value > 9)
    if len(rows) < 25:
        return None
    order = np.argsort(-value[rows, cols])[:900]
    rows, cols = rows[order], cols[order]
    y, x = rows * n + best[rows, cols] // n, cols * n + best[rows, cols] % n
    sign = np.sign(cross[y, x])
    x, y = (x + d + g).astype(np.float32), (y + d + g).astype(np.float32)
    dx, dy, other = x[None] - x[:, None], y[None] - y[:, None], sign[None] != sign[:, None]
    beside, below = other & (np.abs(dy) <= 1.5) & (dx > 24) & (dx < 160), other & (np.abs(dx) <= 1.5) & (dy > 24) & (dy < 160)
    sizes = np.bincount(np.rint(dx[beside]).astype(int), minlength=170)[:170] + np.bincount(np.rint(dy[below]).astype(int), minlength=170)[:170]
    near = sizes + np.roll(sizes, 1) + np.roll(sizes, -1)
    found = None
    for size in np.argsort(-near, kind="stable")[:6]:
        if near[size] < 20:
            break
        by = (beside & (np.abs(dx - size) <= 1.5)) | (below & (np.abs(dy - size) <= 1.5))
        for anchor in np.argsort(-(by.sum(0) + by.sum(1)))[:4]:
            side, left, top, mine = float(size), float(x[anchor]), float(y[anchor]), None
            for reach in (1.5, 3.5, 7.5):  # from its neighbours outwards, so that the side is known better and better
                i, j = np.rint((x - left) / side), np.rint((y - top) / side)
                fits = (np.abs(i) <= reach) & (np.abs(j) <= reach) & (np.abs(x - left - i * side) <= 2) & (np.abs(y - top - j * side) <= 2) \
                    & ((sign == sign[anchor]) == ((i + j) % 2 == 0))
                if fits.sum() < 4 or not (np.ptp(i[fits]) and np.ptp(j[fits])):
                    break
                mine = (i[fits], j[fits], fits)
                u, v = np.concatenate([i[fits], j[fits]]), np.concatenate([x[fits], y[fits]])
                first = np.concatenate([np.ones(fits.sum()), np.zeros(fits.sum())])
                (side, left, top), *_ = np.linalg.lstsq(np.stack([u, first, 1 - first], 1), v, rcond=None)
            else:
                i, j, fits = mine
                there = np.zeros((15, 15), int)
                there[j.astype(int) + 7, i.astype(int) + 7] = 1
                for r in range(9):
                    for s in range(9):  # seven by seven corners; the square at the top left of a board is a light one, whoever sits below
                        count = there[r:r + 7, s:s + 7].sum()
                        light = sign[anchor] * (1 if (r + s) % 2 == 0 else -1) > 0
                        x0, y0 = left + (s - 8) * side, top + (r - 8) * side
                        if light and count >= 30 and (found is None or count > found[0]) and x0 > -3 and y0 > -3 and x0 + 8 * side < wide + 3 and y0 + 8 * side < high + 3:
                            found = (count, x0, y0, side)
        if found and found[0] >= 42:
            break
    return tuple(float(v) for v in found[1:]) if found else None


# ---- what stands on it

def look(image, board: tuple[float, float, float]):
    """The 64 squares from the top left, each as (is something there, its shape, its greys, the colour of the square)."""
    import numpy as np
    from PIL import Image

    left, top, side = board
    dots = np.asarray(image.convert("RGB").resize((8 * SIDE, 8 * SIDE), Image.Resampling.BOX if side > 2 * SIDE else Image.Resampling.BILINEAR,
                                                  box=(max(0, left), max(0, top), min(image.width, left + 8 * side), min(image.height, top + 8 * side))), np.float32)
    dots = dots.reshape(8, SIDE, 8, SIDE, 3).transpose(0, 2, 1, 3, 4).reshape(64, SIDE, SIDE, 3)
    corners = np.stack([np.median(dots[:, r, :, :][:, :, c, :].reshape(64, -1, 3), 1) for r in (slice(1, 5), slice(-5, -1)) for c in (slice(1, 5), slice(-5, -1))], 1)
    ground = np.median(corners, 1)  # (one or two of them may hold a letter or a number)
    shape = np.abs(dots - ground[:, None, None]).max(3) > 30
    shape[:, :2], shape[:, -2:], shape[:, :, :2], shape[:, :, -2:] = False, False, False, False
    there = shape[:, 5:-5, 5:-5].mean((1, 2)) > 0.14
    outside = ~shape  # a white piece on a light square is only an outline: what lies within it belongs to it
    outside[:, 1:-1, 1:-1] = False
    for _ in range(2 * SIDE):
        more = outside.copy()
        more[:, 1:] |= outside[:, :-1]; more[:, :-1] |= outside[:, 1:]; more[:, :, 1:] |= outside[:, :, :-1]; more[:, :, :-1] |= outside[:, :, 1:]
        more &= ~shape
        if (more == outside).all():
            break
        outside = more
    shape = ~outside
    return there, shape, dots @ np.array([0.299, 0.587, 0.114], np.float32), ground


def soft(grey):
    """A little out of focus, so that half a dot to the side does not count."""
    import numpy as np

    wide = np.pad(grey, ((0, 0), (1, 1), (1, 1)), mode="edge")
    return sum(wide[:, r:r + SIDE, c:c + SIDE] for r in range(3) for c in range(3)) / 9


def compare(shapes, greys, them):
    """How much each of these pieces looks like each of the known ones, 0 to 1: the outline, and the greys within it. [piece, known one]"""
    import numpy as np

    n, m = len(shapes), len(them)
    shifts = [(down, right) for down in (-1, 0, 1) for right in (-1, 0, 1)]
    known = np.stack([np.roll(shape, by, (0, 1)) for shape, _ in them for by in shifts]).reshape(m * 9, -1).astype(np.float32)
    theirs = soft(np.stack([grey for _, grey in them]))
    theirs = np.stack([np.roll(grey, by, (0, 1)) for grey in theirs for by in shifts]).reshape(m * 9, -1).astype(np.float32)
    ours, own = shapes.reshape(n, -1).astype(np.float32), soft(greys).reshape(n, -1).astype(np.float32)
    both = ours @ known.T
    share = both / np.maximum(1, ours.sum(1)[:, None] + known.sum(1)[None] - both)
    apart = ((ours * own * own) @ known.T - 2 * (ours * own) @ (known * theirs).T + ours @ (known * theirs * theirs).T) / np.maximum(1, both)
    return (0.6 * share + 0.4 * np.clip(1 - np.sqrt(np.maximum(0, apart)) / 90, 0, 1)).reshape(n, m, 9).max(2)


_ROW = "rnbqkbnr"


def learn(seen) -> dict | None:
    """In the first moves of a game it is known what stands where: {"wn": [(shape, greys), …], …}."""
    import numpy as np

    there, shape, grey, _ = seen
    rows = there.reshape(8, 8)
    if rows[[0, 1, 6, 7]].sum() < 28 or rows[2:6].sum() > 4:
        return None
    light = np.array([float(grey[n][shape[n]].mean()) if there[n] else np.nan for n in range(64)]).reshape(8, 8)
    above, below = np.nanmedian(light[:2]), np.nanmedian(light[6:])
    if abs(above - below) < 30:
        return None
    bottom = "w" if below > above else "b"
    looks: dict[str, list] = {}
    for colour, back, front in ((("b" if bottom == "w" else "w"), 0, 1), (bottom, 7, 6)):
        row = _ROW if bottom == "w" else _ROW[::-1]
        for n in [back * 8 + c for c in range(8)] + [front * 8 + c for c in range(8)]:
            if there[n] and abs(light[n // 8, n % 8] - (below if colour == bottom else above)) < abs(below - above) / 2:
                looks.setdefault(colour + (row[n % 8] if n // 8 == back else "p"), []).append((shape[n], grey[n]))
    if len(looks) != 12:
        return None
    for name, them in looks.items():  # both rooks are alike, and no rook is a pawn: else this is no game's beginning
        if len(them) > 1 and compare(np.stack([one[0] for one in them[1:]]), np.stack([one[1] for one in them[1:]]), them[:1]).mean() < 0.6:
            return None
    return {"bottom": bottom, "looks": {name: them[:2] for name, them in looks.items()}, "light": {bottom: float(below), ("b" if bottom == "w" else "w"): float(above)}}


def read(seen, known: dict) -> tuple[dict[int, str], float]:
    """What stands on which square by these looks, and how sure that is (0 to 1; 0 when one of them could as well be something else)."""
    import numpy as np

    there, shape, grey, _ = seen
    squares = np.nonzero(there)[0]
    if not 2 <= len(squares) <= 32:
        return {}, 0.0
    names = [name for name, them in known["looks"].items() for _ in them]
    score = compare(shape[squares], grey[squares], [one for them in known["looks"].values() for one in them])
    kinds = list(known["looks"])
    each = np.stack([score[:, [k for k, other in enumerate(names) if other == name]].max(1) for name in kinds], 1)
    kings = {}
    for king in ("wk", "bk"):  # there is just one of each: what looks most like a king and least like anything else (in check it stands on red)
        k = kinds.index(king)
        others = np.where([name[1] == "k" for name in kinds], 0, each).max(1)
        kings[int((each[:, k] - others).argmax())] = king
    if len(kings) < 2:
        return {}, 0.0
    rest = np.where([name[1] == "k" for name in kinds], 0, each)
    order, found, sure, apart = np.sort(rest, 1), {}, [], []
    for row, n in enumerate(squares):
        found[int(n)] = kings.get(row) or kinds[int(rest[row].argmax())]
        sure.append(each[row, kinds.index(found[int(n)])])
        if row not in kings:
            apart.append(order[row, -1] - order[row, -2])
    return found, float(np.mean(sure)) if not apart or min(apart) > 0.03 else 0.0


def whose_bottom(found: dict[int, str]) -> str:
    """Whose pieces are at the bottom: pawns never go back, and kings stay at home for long. "" when that does not tell."""
    white, black = ([n // 8 for n, what in found.items() if what == colour + "p"] for colour in "wb")
    kings = {what[0]: n // 8 for n, what in found.items() if what[1] == "k"}
    lower = (sum(white) / len(white) - sum(black) / len(black) if white and black else 0) + 0.25 * (kings["w"] - kings["b"])
    return "" if abs(lower) < 2 else "w" if lower > 0 else "b"


# ---- which piece is meant

def place(square: str, bottom: str) -> int:
    """"e4" -> 0 to 63 from the top left."""
    column, row = "abcdefgh".index(square[0]), 8 - int(square[1])
    return row * 8 + column if bottom == "w" else (7 - row) * 8 + 7 - column


def called(n: int, bottom: str) -> str:
    row, column = (n // 8, n % 8) if bottom == "w" else (7 - n // 8, 7 - n % 8)
    return "abcdefgh"[column] + str(8 - row)


_STEPS = {"n": [(1, 2), (2, 1), (-1, 2), (-2, 1), (1, -2), (2, -1), (-1, -2), (-2, -1)], "b": [(1, 1), (1, -1), (-1, 1), (-1, -1)], "r": [(1, 0), (-1, 0), (0, 1), (0, -1)]}
_STEPS["q"] = _STEPS["k"] = _STEPS["b"] + _STEPS["r"]


def reaches(found: dict[int, str], start: int, end: int, bottom: str, passing: bool = False) -> bool:
    """Can the piece there go here by the rules (whether its king is safe then is another matter)? passing: take a pawn that has just passed by."""
    colour, kind = found[start]
    row, column, to_row, to_column = start // 8, start % 8, end // 8, end % 8
    if start == end or found.get(end, " ")[0] == colour:
        return False
    if kind == "p":
        ahead = -1 if colour == bottom else 1
        if column == to_column:
            return end not in found and (to_row == row + ahead or to_row == row + 2 * ahead and row == (6 if ahead < 0 else 1) and start + 8 * ahead not in found)
        return to_row == row + ahead and abs(to_column - column) == 1 and (end in found or passing and found.get(row * 8 + to_column, "")[1:] == "p")
    if kind in "nk" and (to_row - row, to_column - column) in _STEPS[kind]:
        return True
    if kind in "nk":
        return kind == "k" and row == to_row and row in (0, 7) and abs(to_column - column) == 2 and end not in found  # (castling)
    for down, right in _STEPS[kind]:
        r, c = row + down, column + right
        while 0 <= r < 8 and 0 <= c < 8:
            if r * 8 + c == end:
                return True
            if r * 8 + c in found:
                break
            r, c = r + down, c + right
    return False


def safe(found: dict[int, str], start: int, end: int, bottom: str) -> bool:
    """Is one's own king out of check after this move?"""
    then = {n: what for n, what in found.items() if n != start}
    then[end] = found[start]
    king = next((n for n, what in then.items() if what == found[start][0] + "k"), None)
    return king is None or not any(reaches(then, n, king, bottom) for n, what in then.items() if what[0] != found[start][0])


def marks(seen):
    """How far the colour of each square is from that of the others of its kind."""
    import numpy as np

    light = np.add.outer(np.arange(8), np.arange(8)).ravel() % 2 == 0
    return np.abs(seen[3] - np.where(light[:, None], np.median(seen[3][light], 0), np.median(seen[3][~light], 0))).max(1)


def moved_last(seen, found: dict[int, str]) -> str:
    """Who made the last move: the squares it went from and to are marked in another colour."""
    import numpy as np

    apart = marks(seen)
    first, second, third = (int(n) for n in np.argsort(-apart)[:3])
    if apart[second] < 25 or apart[third] > apart[second] / 2 or (first in found) == (second in found):
        return ""
    return found[first if first in found else second][0]


def meant(move: dict, found: dict[int, str], bottom: str, last: str = "") -> tuple[int, int]:
    """(from, to), 0 to 63. The pieces at the bottom are yours; those above are only meant when none of yours can do it, or on a board where
    both sides are yours and it is their turn."""
    above = "b" if bottom == "w" else "w"
    for colour in (above, bottom) if last == bottom else (bottom, above):
        mine = [n for n, what in found.items() if what[0] == colour]
        if "castle" in move:
            row = "1" if colour == "w" else "8"
            king = place("e" + row, bottom)
            ways = []
            for side, to, rook, between in (("k", "g", "h", "fg"), ("q", "c", "a", "bcd")):
                if move["castle"] in (side, "?") and found.get(king) == colour + "k" and found.get(place(rook + row, bottom)) == colour + "r" \
                        and not any(place(f + row, bottom) in found for f in between):
                    ways.append((king, place(to + row, bottom)))
        else:
            ends = [place(move["to"], bottom)] if "to" in move else [n for n, what in found.items() if what == ("b" if colour == "w" else "w") + move["what"]]
            start = move.get("from") or ""
            pieces = [n for n in mine if ("piece" not in move or found[n][1] == move["piece"]) and start in (called(n, bottom), called(n, bottom)[0], called(n, bottom)[1], "")]
            ways = [(n, end) for n in pieces for end in ends if reaches(found, n, end, bottom)] \
                or [(n, end) for n in pieces for end in ends if found[n][1] == "p" and reaches(found, n, end, bottom, passing=True)]
            if move.get("takes"):
                ways = [way for way in ways if way[1] in found or found[way[0]][1] == "p"]
            if len(ways) > 1:
                ways = [way for way in ways if safe(found, *way, bottom)]
        if len(ways) == 1:
            return ways[0]
        if ways:
            raise LookupError("more than one piece can do that")
    raise LookupError("no piece can do that")


# ---- doing it

def _file():
    return S["LIVE_DIR"] / "board.json"


def _pack(them) -> list:
    import base64, zlib
    import numpy as np

    return [base64.b64encode(zlib.compress(np.concatenate([shape.astype(np.uint8)[None] * 255, grey.clip(0, 255).astype(np.uint8)[None]]).tobytes())).decode() for shape, grey in them]


def _unpack(them) -> list:
    import base64, zlib
    import numpy as np

    both = [np.frombuffer(zlib.decompress(base64.b64decode(one)), np.uint8).reshape(2, SIDE, SIDE) for one in them]
    return [(one[0] > 0, one[1].astype(np.float32)) for one in both]


SETS: list[dict] = []  # the looks known so far, the newest first


def sets() -> list[dict]:
    if not SETS:
        try:
            SETS.extend({"looks": {name: _unpack(them) for name, them in one.items()}} for one in json.loads(_file().read_text()))
        except (OSError, ValueError, TypeError, AttributeError):
            pass
    return SETS


def keep(known: dict) -> None:
    SETS.insert(0, {"looks": known["looks"]})
    del SETS[6:]
    try:
        _file().write_text(json.dumps([{name: _pack(them) for name, them in one["looks"].items()} for one in SETS]))
    except OSError:
        pass


def position(image) -> tuple[tuple, dict[int, str], str, dict, tuple]:
    """(the board, what stands where, whose pieces are at the bottom, the looks it was read by, the squares)."""
    if (board := find(image)) is None:
        raise LookupError("no chess board in front")
    seen = look(image, board)
    beginning = learn(seen)
    tried = sorted(((read(seen, one), one) for one in sets()), key=lambda t: -t[0][1])
    if tried and tried[0][0][1] >= (0.75 if beginning is None else 0.85):
        (found, _), known = tried[0]
    elif beginning is not None:
        known = {"looks": beginning["looks"]}
        keep(known)
        found, _ = read(seen, known)
    else:
        raise LookupError("these chess pieces are new to me")
    bottom = beginning["bottom"] if beginning else whose_bottom(found) or (NOW["bottom"] if time.monotonic() - NOW["at"] < 3600 else "")
    if not bottom:
        raise LookupError("it is not clear which side of the board is which")
    NOW.update(bottom=bottom, at=time.monotonic())
    return board, found, bottom, known, seen


def picture():
    """(the window in front as a picture, what turns a place in it into one on the screen)."""
    window = S["D"].target()
    if window is None or (image := S["window_image"](window.box)) is None:
        raise LookupError("no picture of the window")
    x, y, w, h = window.box
    live = S["LIVE"].get()
    left, top = max(x, (live.get("origin") or (0, 0))[0]), max(y, (live.get("origin") or (0, 0))[1])
    size = image.width / max(1.0, min(w, x + w - left))
    return image, lambda px, py: (round(left + px / size), round(top + py / size))


def play(move: dict) -> str:
    """Do the move in the board in front; what it was ("g8 to f6")."""
    until = time.monotonic() + 0.6
    while True:
        image, on_screen = picture()
        try:
            board, found, bottom, known, seen = position(image)
            start, end = meant(move, found, bottom, moved_last(seen, found))
            break
        except LookupError:  # a piece of the other side may just be sliding
            if find(image) is None or time.monotonic() > until:
                raise
            time.sleep(0.1)
    left, top, side = board
    hands, done = S["D"].actuator, f"{called(start, bottom)} to {called(end, bottom)}"
    before = now = marks(seen)
    marked = lambda n: now[n] > 25 and before[n] < 15
    for again in range(3):  # (clicks are lost when the other side's move arrives just then. The piece may be picked up already)
        squares = (end,) if again and marked(start) else (start, end)
        for n in squares:
            hands.click(*on_screen(left + (n % 8 + 0.5) * side, top + (n // 8 + 0.5) * side))
            time.sleep(0.05)
        until = time.monotonic() + 0.5
        while time.monotonic() < until:  # has it moved? (they slide for a quarter of a second)
            time.sleep(0.1)
            try:
                there = look(picture()[0], board)
            except LookupError:
                return done
            if there[0][end] and not there[0][start]:
                them = known["looks"][found[start]]
                if len(them) < 4 and compare(there[1][end:end + 1], there[2][end:end + 1], them).max() < 0.85:
                    them.append((there[1][end], there[2][end]))  # (on a square of the other colour it looks a little different)
                    keep(SETS.pop(next((k for k, one in enumerate(SETS) if one["looks"] is known["looks"]), 0)))
                return done
        now = marks(there)
        if marked(end):
            return done  # it is done when it is your turn
    raise S["MAC"].Told("Not possible")
