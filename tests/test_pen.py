"""The pen and "sketch" (2026-12-24, after a review): names, moving and growing what is drawn, erasing one thing and not all of it, line breaks,
and a page that is still loading. Nothing on your screen, no browser: stand-ins for the window, the mouse and the clipboard."""
import importlib.util, json, math, os, re, shutil, sys, tempfile, time, types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEMP = Path(tempfile.mkdtemp(prefix="skp", dir="/tmp"))
os.environ["BLACKBIRD_PEN"] = "off"
sys.argv = ["blackbird.py"]
spec = importlib.util.spec_from_file_location("blackbird", str(ROOT / "blackbird.py"))
sd = importlib.util.module_from_spec(spec); spec.loader.exec_module(sd)
sd.LIVE_DIR = TEMP
P = sd.PEN
WIDE, HIGH = 1470.0, 956.0
P._screen = lambda: (WIDE, HIGH)
sd.may_control = lambda: True
sd.D.last_shot = None
def nowhere(what, **k): raise LookupError(f"no {what!r} on the screen")
sd.find_spot = nowhere
K = 1470 / 1024  # a place as in a usual screenshot -> on the screen
RED, BLUE = P.COLORS["red"], P.COLORS["blue"]
ok = fail = 0


def check(name, cond, more=""):
    global ok, fail
    ok += bool(cond); fail += (not cond)
    print(("✓ " if cond else "✗ ") + name + (f"   {more}" if more != "" and not cond else ""))


def pen(*commands):
    P.clear()
    for command in commands: P.do(command)
    return P.items()


by = lambda name: next(i for i in P.items() if i["id"].lower() == name.lower())
near = lambda a, b, most=1.5: abs(a - b) < most
def on_screen(item):
    x, y, w, h = P._extent(item)
    return x >= 0 and y >= 0 and x + w <= WIDE and y + h <= HIGH
def middle(item):
    x, y, w, h = P._extent(item)
    return x + w / 2, y + h / 2

# ---- a circle with a label
check("circle: the label before the radius", near(pen('circle "Start" 300,200 60')[0]["r"], 60 * K) and P.items()[0]["text"] == "Start", P.items())
check("... after it", near(pen('circle 300,200 60 "Start"')[0]["r"], 60 * K), P.items())
check("... and without one, the usual size", pen('circle 300,200 "Start"')[0]["r"] == 40, P.items())
pen('hand "N" 300,300 50 90 as east'); e = by("east")["points"]; check("a hand's angle is not taken from its label", e[1][0] > e[0][0] + 60 and near(e[1][1], e[0][1]), e)
check("ticks with a label, or none at all, are no crash", len(pen('ticks "x" 300,300 50 12')) == 12 and len(pen("ticks 300,300 50 0")) == 1, P.items())

# ---- a ring
ring = pen('ring 700,400 90 "•" "•" "•" "•"')
check("a ring with the same word four times has all four", len(ring) == 4 and len({(round(i["x"]), round(i["y"])) for i in ring}) == 4, ring)
check("... two empty places too", len(pen('ring 700,400 90 "N" "" "S" ""')) == 4, P.items())
P.do("erase ring"); check("... and it goes in one", P.items() == [], P.items())

# ---- names
pen('write "A" at 300,300 as left', 'write "B" at 600,300 as right', "change left color red")
check("change left color red: the one called left, where it is", by("left").get("color") == RED and "color" not in by("right") and near(by("right")["x"], 600 * K), P.items())
pen('write "A" at 300,300 as red', 'write "B" at 600,300 as blue', "change red size 40")
check("change red size 40", by("red")["size"] == 40 and by("blue")["size"] == 24 and "color" not in by("blue"), P.items())
pen('write "Top scores" at 300,300', 'write "B" at 600,300', "change Top scores color red")
check("change Top scores color red: it stays there", by("Top scores").get("color") == RED and near(by("Top scores")["y"], 300 * K) and "color" not in by("B"), P.items())
pen('write "Luke" at 300,300 as luke', 'write "B" at 600,300', 'change luke words "Luke at top"', "change luke at top")
check("a name that begins another one", by("luke")["text"] == "Luke at top" and by("luke")["y"] < 150, P.items())
pen('write "A" at 300,300 as left', 'write "B" at 600,300', "change it at left"); check("“it” is still the last one, and “at left” a place", near(by("B")["x"], .03 * WIDE) and near(by("left")["x"], 300 * K), P.items())
pen('box "This" 100,100 200,150', 'box "That" 400,100 500,150', 'arrow "This" to "That"'); a = by("arrow")["points"]
check("boxes called This and That can be joined", a[0][0] > 200 * K and a[1][0] < 400 * K and a[1][0] - a[0][0] > 150, a)
P.do("erase it"); check("... and “it” is the arrow", [i["id"] for i in P.items()] == ["This", "That"], P.items())

# ---- bigger
pen('list "Ideas" "a" "b"', "change it a bit smaller"); check("a list a bit smaller is smaller", by("Ideas")["size"] < 16, by("Ideas"))
P.do("change it bigger"); check("... and bigger is bigger", by("Ideas")["size"] > 16, by("Ideas"))
r = pen("circle 300,200 60")[0]["r"]; P.do("change it bigger"); c = by("circle"); check("a circle grows about its middle", near(c["r"], r * 1.7) and near(c["x"], 300 * K) and near(c["y"], 200 * K), c)
was = pen("arrow 300,300 400,350")[0]; P.do("change it much bigger"); a = by("arrow")
check("an arrow gets longer about its middle", near(P._extent(a)[2], 3.6 * P._extent(was)[2]) and near(middle(a)[0], middle(was)[0]), (was, a))
was = pen('box "Speed" 100,100 300,200')[0]; P.do("change it bigger"); b = by("Speed")
check("a box grows with its words", near(b["w"], 1.7 * was["w"]) and near(b["h"], 1.7 * was["h"]) and b["size"] > 18 and near(middle(b)[0], middle(was)[0]), b)
ring = pen('ring 500,300 60 "12" "3" "6" "9"'); P.do("change it bigger"); now = P.items()
check("a ring grows as one", near(now[1]["x"] - now[3]["x"], 1.7 * (ring[1]["x"] - ring[3]["x"])) and {round(i["size"]) for i in now} == {41}, now)
P.do('change "3" color red'); check("... and one word of it can still be changed", [i.get("color") for i in P.items()] == ["", RED, "", ""], P.items())
size = pen('write "Hi" at 300,300')[0]["size"]; P.do("change it bigger"); check("a text as before", near(by("Hi")["size"], size * 1.7) and near(by("Hi")["x"], 300 * K), by("Hi"))

b = pen('box "A" 20,60 200,160', "change it much bigger")[0]; check("much bigger: moved back onto the screen, not over its edge", on_screen(b) and b["y"] >= 40 and near(b["w"], 3.6 * 180 * K), b)
c = pen("circle 900,100 60", "change it bigger")[0]; check("... nor under the menu bar", P._extent(c)[1] >= 39 and near(c["r"], 1.7 * 60 * K), c)
c = pen("circle 300,300 50", "change it much bigger", "change it much bigger")[0]; check("... and no bigger than the screen", on_screen(c) and c["r"] > 400, c)
pen('box "A"', 'box "B" below "A"', 'arrow "A" to "B" "needs"', "change everything bigger"); a, b, line = by("A"), by("B"), by("arrow")["points"]
check("a drawing grows as one: its arrow still ends at the boxes", near(a["y"] + a["h"], line[0][1], 8) and near(b["y"], line[1][1], 8) and a["w"] > 200 and by("needs")["size"] > 25 and all(map(on_screen, (a, b))), P.items())
pen('write "Hi" at top', 'write "Ho" at bottom', "change all bigger"); check("... words on their own each stay where they are", by("Hi")["y"] < 100 and by("Ho")["y"] > 850 and by("Ho")["size"] > 40, P.items())
pen('write "Title" at top', 'box "A" 400,400 500,450', 'box "B" 600,400 700,450', "change all bigger"); check("... so does a title at the top", near(by("Title")["y"], .1 * HIGH) and by("Title")["size"] > 40 and near(by("B")["x"] - by("A")["x"], 1.7 * 200 * K), P.items())

# ---- to another place
pen('box "Speed" 100,100 300,200'); w = by("Speed")["w"]
for place, test in {"right": lambda x, y: x > 1000, "center": lambda x, y: near(x, 735) and near(y, 478), "left": lambda x, y: x < 300, "bottom": lambda x, y: near(x, 735) and y > 700, "bottom right": lambda x, y: x > 1000 and y > 700}.items():
    P.do(f"change it at {place}"); b = by("Speed"); check(f"a box at {place}: all of it, on the screen", on_screen(b) and test(*middle(b)) and near(b["w"], w) and "place" not in b, b)
P.do("change it at 500,300"); check("... at a point", near(middle(by("Speed"))[0], 500 * K) and near(middle(by("Speed"))[1], 300 * K), by("Speed"))
was = pen("arrow 100,100 200,200")[0]; P.do("change it at bottom"); a = by("arrow")
check("an arrow goes there with both ends", on_screen(a) and middle(a)[1] > 700 and near(a["points"][1][0] - a["points"][0][0], 100 * K), a)
pen("circle 300,300 60", "change it at right"); check("a circle at the edge is all on the screen", on_screen(by("circle")) and by("circle")["x"] > 1000, by("circle"))
pen('box "A" 300,300 400,350', 'box "B" 600,300 700,350', 'change B below "A"'); check("below another one", near(middle(by("B"))[0], middle(by("A"))[0]) and by("B")["y"] > by("A")["y"] + by("A")["h"], P.items())

# ---- “remove the arrow”
def last(pen, reply="", ago=0.0): sd.LAST.update(pen=pen, reply=reply, at=time.monotonic() - ago)
does = lambda said: (P.quick(said) or ("", None))[1]
def left(said):
    pen('write "Yes" at 300,300', "circle 300,200 60", "arrow 100,100 200,200"); last(True)
    for command in does(said) or []: P.do(command)
    return [i["id"] for i in P.items()]
check("“remove the arrow”: only the arrow", left("remove the arrow") == ["Yes", "circle"], P.items())
check("“delete the label”: only the words", left("delete the label") == ["circle", "arrow"], P.items())
check("“remove the arrows”: the arrows", left("remove the arrows") == ["Yes", "circle"], P.items())
for said in ("clear the drawings", "erase the drawing", "clear what you wrote", "clear the screen", "remove the annotations", "delete them"): check(f"“{said}”: all of it", left(said) == [], P.items())
pen("arrow 100,100 200,200", "arrow 100,300 200,300", 'write "x" at 500,500'); last(True); check("two arrows, and neither was the last: Haiku finds out which", does("remove the arrow") is None, does("remove the arrow"))
P.do("erase x"); check("... else the last one", does("remove the arrow") == ['erase "arrow 2"'], does("remove the arrow"))
pen('write "say "', "arrow 100,100 200,200", 'write "a \\"b\\" c"'); last(True); [P.do(c) for c in does("remove the labels")]; check("a text with quotes in it can go too", [i["id"] for i in P.items()] == ["arrow"], P.items())
pen('write "Yes" at 300,300', "circle 300,200 60", "arrow 100,100 200,200")
for why, args in {"after something else": (False,), "long after": (True, "", 400)}.items():
    last(*args)
    for said in ("remove the arrow", "delete the label", "delete the drawing", "remove labels", "hide the labels", "erase the writing", "remove the arrows"): check(f"“{said}”, {why}: a request like any other", P.quick(said) is None, P.quick(said))
    for said in ("clear the drawings", "clear what you wrote", "clear the screen", "remove the notes from the screen"): check(f"“{said}”, {why}: always", does(said) == ["clear"], P.quick(said))
check("“remove the arrows from the screen” too", does("remove the arrows from the screen") == ['erase "arrow"'], P.quick("remove the arrows from the screen"))

pen('write "Yes" at 300,300', 'write "No" at 600,300', "circle 300,200 60")
for said in ("delete all the text", "remove all text from the screen", "delete all of the text"):
    last(True); check(f"“{said}”: every text, not only the last", does(said) == ['erase "Yes"', 'erase "No"'], does(said))
pen("arrow 100,100 200,200", "arrow 100,300 200,300", 'write "x" at 500,500'); last(True); check("“delete every arrow” too", does("delete every arrow") == ['erase "arrow"', 'erase "arrow 2"'], does("delete every arrow"))

# ---- arrows go round what is in between
line = lambda: [i for i in P.items() if i["kind"] == "arrow"][-1]["points"]
def crosses(points, *names): return [n for n in names for a, b in zip(points, points[1:]) if P._through(a, b, P._extent(by(n)))]
def touches(p, name):
    x, y, w, h = P._extent(by(name)); return x - 6 <= p[0] <= x + w + 6 and y - 6 <= p[1] <= y + h + 6
stack = ['box "Speed" at top', 'box "Model" below "Speed"', 'box "Network" below "Model"', 'box "Client" below "Network"']
pen(*stack, 'arrow "Speed" to "Model"'); check("nothing in between: one straight line, from the middle of the lower edge", len(line()) == 2 and near(line()[0][0], middle(by("Speed"))[0]) and near(line()[1][0], middle(by("Model"))[0]), line())
P.do('arrow "Model" to "Client" "asks"'); asks = line(); side = by("Model")
check("a box in between: the arrow goes round it", len(asks) == 4 and not crosses(asks, "Model", "Network", "Client") and touches(asks[0], "Model") and touches(asks[-1], "Client"), asks)
check("... from side to side, a small distance beside it", near(asks[0][1], middle(side)[1]) and near(asks[-1][1], middle(by("Client"))[1]) and near(asks[1][0], asks[2][0]) and 10 < min(abs(asks[1][0] - x) for x in (side["x"], side["x"] + side["w"])) < 40, (asks, side))
x, y, w, h = P._extent(by("asks")); check("... and its words are beside the line, not on the box", x > max(p[0] for p in asks) or x + w < min(p[0] for p in asks), (by("asks"), asks))
P.do('arrow "Client" to "Model"'); back = line(); check("the way back is another way", not crosses(back, "Model", "Network", "Client") and all(abs(p[0] - q[0]) > 20 or abs(p[1] - q[1]) > 20 for p in back[1:-1] for q in asks[1:-1]), (asks, back))
pen(*stack, 'arrow "Model" to "Network"'); there = line(); P.do('arrow "Network" to "Model"'); back = line()
check("straight there and back: next to each other", len(back) == 2 and near(there[0][0], there[1][0]) and near(abs(back[0][0] - there[0][0]), 18) and back[0][1] > back[1][1], (there, back))
P.do('arrow "Model" to "Network"'); check("... a third one too", len(line()) == 2 and all(abs(line()[0][0] - o[0][0]) > 15 for o in (there, back)), (there, back, line()))
pen('box "A" 100,300 220,360', 'box "B" 300,300 420,360', 'box "C" 500,300 620,360', 'arrow "A" to "B"'); one_way = line(); P.do('arrow "B" to "A"')
check("side by side as well", len(line()) == 2 and near(one_way[0][1], one_way[1][1]) and near(abs(line()[0][1] - one_way[0][1]), 18), (one_way, line()))
P.do('arrow "C" to "A"'); check("... and over or under the one in the middle", len(line()) > 2 and not crosses(line(), "A", "B", "C"), line())
pen('box "Top" at top', *[f'box "C{n}" below "Top"' for n in range(4)], *[f'arrow "Top" to "C{n}"' for n in range(4)]); lines = [i["points"] for i in P.items() if i["kind"] == "arrow"]
check("from one box to four below it: all from the middle of its lower edge", len({(round(p[0][0]), round(p[0][1])) for p in lines}) == 1 and all(len(p) == 2 for p in lines) and near(lines[0][0][1], by("Top")["y"] + by("Top")["h"] + 4), lines)
pen(*[f'box "{r}{c}" {60 + 170 * c},{60 + 120 * r} {180 + 170 * c},{130 + 120 * r}' for r in range(3) for c in range(3)]); names = [f"{r}{c}" for r in range(3) for c in range(3)]
bad = [(a, b, line()) for a in names for b in names if a != b and (P.do(f'arrow "{a}" to "{b}"') and crosses(line(), *names) or not (touches(line()[0], a) and touches(line()[-1], b)))]
check("nine boxes, every one joined to every other: 72 arrows, none through a box", not bad and len(P.items()) == 81, bad[:3])
pen(*[f'box "B{n}" {20 + 100 * (n % 10)},{40 + 70 * (n // 10)} {90 + 100 * (n % 10)},{80 + 70 * (n // 10)}' for n in range(60)]); t = time.monotonic(); P.do('arrow "B0" to "B59"'); seconds = time.monotonic() - t
check(f"sixty boxes: found at once ({seconds * 1000:.0f} ms)", seconds < 0.15 and len(line()) > 2 and not crosses(line(), *[f"B{n}" for n in range(60)]), line())
pen('box "All" 90,90 420,420', 'box "A" 100,100 200,150', 'box "B" 100,300 200,350', 'arrow "A" to "B"'); check("a frame round both is nothing to go round", len(line()) == 2, line())
if (ROOT / "blackbird-pen").exists():  # as it looks: blackbird-pen itself draws every bend
    import subprocess
    pen(*stack, 'arrow "Model" to "Client"'); subprocess.run([str(ROOT / "blackbird-pen"), "--picture", str(TEMP / "a.png"), "1470", "956"], input=json.dumps(P.items()).encode(), timeout=20)
    from PIL import Image
    seen, points = Image.open(TEMP / "a.png").convert("RGBA"), line(); zoom = seen.width / WIDE
    halves = [((a[0] + b[0]) / 2, (a[1] + b[1]) / 2) for a, b in zip(points, points[1:])]; inks = [seen.getpixel((round(x * zoom), round(y * zoom))) for x, y in halves]
    check("... and the program that shows it draws all of its bits", len(points) == 4 and all(p[3] > 200 and p[0] > 200 for p in inks), (points, inks))

# ---- “put it in red”
P.clear(); last(False, "Typed the title.")
for said in ("put it in red", "show it in white", "put it in black", "show them in grey"): check(f"“{said}” is not about the words of the answer", P.quick(said) is None, P.quick(said))
check("“write that in blue” is", does("write that in blue") == ['write "Typed the title." color blue size 30 at top'], P.quick("write that in blue"))
pen('write "Yes" at 300,300'); last(True); check("... and of what is drawn, “put it in blue” too", does("put it in blue") == ["change it color blue"], P.quick("put it in blue"))

# ---- into the page: line breaks
sent, pointer, reads, log = [], [], [], []
front = types.SimpleNamespace(app="Google Chrome", title="Excalidraw Whiteboard", pid=77, bundle="", box=(0.0, 33.0, 1470.0, 923.0))
sd.D.target = lambda: front
sd.paste_text = lambda text: (sent.append(json.loads(text)["elements"]), log.append((time.monotonic(), sd.D.target().title)))
sd.MAC.mouse = lambda what, x, y, *a, **k: pointer.append((x, y))
class Act:
    def press_keys(self, keys): pass
type(sd.D).actuator = property(lambda self: Act())
tools = {"on": lambda: True}
def snapshot(**k): reads.append(time.monotonic()); return types.SimpleNamespace(elements=[])
sd.D.snapshot = snapshot
type(sd.D).reader = property(lambda self: types.SimpleNamespace(on_page=20 if tools["on"]() else 1))
sd.stopped_since = lambda t: False
sd.RECENT["at"] = -1e9
kinds = lambda: [e["type"] for e in sent[-1]]
one = P.merge(['sketch box "A"', 'sketch box "Two\nlines" below "A"', 'sketch arrow "A" to "Two\nlines"'])
P.sketch(one[0]); words = [e["text"] for e in sent[-1] if e["type"] == "text"]
check("a label of two lines stays one label", len(one) == 1 and kinds() == ["rectangle", "text", "rectangle", "text", "arrow"] and words == ["A", "Two\nlines"], (kinds(), words))
label, box = sent[-1][3], sent[-1][2]; check("... with room for both", label["height"] >= 2 * 18 * 1.2 and box["y"] < label["y"] and label["y"] + label["height"] < box["y"] + box["height"], (label, box))
P.sketch('sketch box "One"\nbox "Two"'); check("a new line outside the quotes is a new command, as before", kinds() == ["rectangle", "text"] * 2, kinds())
P.sketch('sketch box "A\nsketch box "B"'); check("a quote left open does not swallow the next command", len(sent[-1]) >= 2)
got = P._LINES.findall('sketch box “A" 1,1 2,2\nsketch box “B”'); check("... nor does an open curly one", got == ['sketch box “A" 1,1 2,2', "sketch box “B”"] and len(P._LINES.findall("sketch write “half open\nsketch box “B”")) == 2 and len(P._LINES.findall("sketch box “two\nlines”")) == 1, got)
P.sketch('sketch new\nsketch box "Speed"\nsketch box "Model" below "Speed"\nsketch box "Client" below "Model"\nsketch arrow "Speed" to "Client"'); a = next(e for e in sent[-1] if e["type"] == "arrow"); m = [e for e in sent[-1] if e["type"] == "rectangle"][1]
at = [(a["x"] + x, a["y"] + y) for x, y in a["points"]]; check("an arrow in the page goes round the box in between, with bends", len(at) == 4 and a["points"][0] == [0, 0] and not any(P._through(p, q, (m["x"], m["y"], m["width"], m["height"])) for p, q in zip(at, at[1:])), (at, m))
check("... and its size is that of all its points", near(a["width"], max(p[0] for p in at) - min(p[0] for p in at)) and near(a["height"], max(p[1] for p in at) - min(p[1] for p in at)), a)
P.sketch('sketch arrow "Client" to "Speed"'); b = sent[-1][0]; check("... and the way back, in the next paste, is on the other side", len(b["points"]) == 4 and abs((P.drawn()[-1]["points"][1][0]) - at[1][0]) > 100, (at, b))
P.sketch('sketch new\nsketch ring 500,300 60 "•" "•" "•" ""'); check("a ring in the page: every word, nothing for an empty place", kinds() == ["text"] * 3, kinds())
P.sketch('sketch circle "Start" 300,300 60'); check("a circle in the page has its label and its size", near(sent[-1][0]["width"], 120 * K) and sent[-1][1]["width"] > 100, sent[-1])

# ---- the hands of a clock, and its marks (2026-12-24: "much thicker" made two black blocks of them, and the marks of the hours went)
Act.click = lambda self, *at: None
P.sketch('sketch new\nsketch clock 500,400 radius 180'); P.sketch('sketch change "hour hand" much thicker'); hand = next(e for e in sent[-1] if e["type"] == "line" and len(e["points"]) == 5)
wide = math.dist(hand["points"][0], hand["points"][3]); check("a thick hand is a filled shape, that nothing cuts off", hand["points"][0] == hand["points"][-1] == [0, 0] and hand["backgroundColor"] == hand["strokeColor"] and hand["strokeWidth"] == 1 and wide > 20, hand)
check("... and still a hand, not a block", wide < .3 * math.dist(*next(i for i in P.drawn() if i["id"] == "hour hand")["points"]), wide)
P.sketch('sketch change "hour hand" width 45'); check("... unless a width is named", next(i for i in P.drawn() if i["id"] == "hour hand")["width"] == 45)
P.sketch('sketch hand 500,400 length 80 hour tapered'); check("a hand can be drawn tapered at once", next(i for i in P.drawn() if i["id"] == "hour hand").get("tapered"))
P.sketch('sketch change "minute hand" tapered'); hand = [e for e in sent[-1] if e["type"] == "line" and len(e["points"]) == 5][-1]; q = hand["points"]
check("“tapered”: narrow at its tip", math.dist(q[1], q[2]) < .6 * math.dist(q[0], q[3]) and hand["width"] == max(p[0] for p in q) - min(p[0] for p in q), q)
now = next(i for i in P.drawn() if i["id"] == "minute hand"); check("... and it still shows the time from the middle", math.dist(now["points"][0], (500 * K, 400 * K)) < 1 and now["tapered"] and now["kind"] == "hand", now)
real_now, at_three = P.time.localtime, P.time.struct_time((2026, 12, 24, 15, 0, 0, 3, 358, 0)); P.time.localtime = lambda *a: at_three
P.sketch('sketch new\nsketch clock 500,400 radius 180'); P.sketch('sketch change "hour hand" tapered\nsketch change "minute hand" tapered'); P.time.localtime = real_now
P_ = [(e["x"] + x, e["y"] + y) for e in sent[-1] for x, y in e.get("points") or [(0, 0), (e["width"], e["height"])]]; aim = [(min(p[k] for p in P_) + max(p[k] for p in P_)) / 2 for k in (0, 1)]
check("both hands tapered at once: Excalidraw puts their middle under the pointer, so that is what the pointer aims at", len([e for e in sent[-1] if e.get("polygon")]) == 2 and math.dist(aim, pointer[-1]) < 1, (aim, pointer[-1]))
P.sketch('sketch erase "ticks"\nsketch ticks 500,400 radius 180 60 long 8 width 2'); marks = [e for e in sent[-1] if e["type"] == "line"]
check("sixty marks: every fifth is bolder and longer", len(marks) == 60 and [e["strokeWidth"] > 3 for e in marks] == [n % 5 == 0 for n in range(60)], [e["strokeWidth"] for e in marks][:12])
P.sketch('sketch new\nsketch ticks 500,400 radius 180 60 alike'); check("... or all alike, when that is wanted", len({e["strokeWidth"] for e in sent[-1]}) == 1)
P.sketch('sketch new\nsketch ticks 500,400 radius 180 12 long 20 width 5'); check("... and twelve are twelve", len(sent[-1]) == 12 and len({e["strokeWidth"] for e in sent[-1]}) == 1)

import ast
tree = ast.parse((ROOT / "blackbird.py").read_text()); fn = {n.name: n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
sizes = [ast.unparse(c.args[2 if ast.unparse(c.func) != "shoot" else 0]) for c in ast.walk(fn["serve"] if "serve" in fn else tree) if isinstance(c, ast.Call) and (ast.unparse(c.func) == "shoot" or [ast.unparse(a) for a in c.args[:2]] == ["locked", "shoot"])]
check("every picture Haiku gets has the size that the pen tells its places in", not fn["screenshot"].args.args and sizes == [str(round(P.FRAME))] * 2, (sizes, P.FRAME))

# ---- ... into the page's window
def inside(e): return front.box[0] <= e["x"] and e["x"] + e["width"] <= front.box[0] + front.box[2] and front.box[1] + 100 <= e["y"] and e["y"] + e["height"] <= front.box[1] + front.box[3]
def canvas(p): return front.box[0] < p[0] < front.box[0] + front.box[2] and front.box[1] + 130 < p[1] < front.box[1] + front.box[3] - 30
front.box = (735.0, 33.0, 735.0, 923.0)  # the right half
P.sketch('sketch new\nsketch box "A"'); check("a window on the right half: drawn there, the pointer too", all(map(inside, sent[-1])) and canvas(pointer[-1]), (pointer[-1], sent[-1][0]))
P.sketch("sketch new\n" + "\n".join(f'sketch box "N{n}"' for n in range(14))); spots = {(round(e["x"]), round(e["y"])) for e in sent[-1] if e["type"] == "rectangle"}
check("fourteen boxes: each has its own place in the window", len(spots) == 14 and all(map(inside, sent[-1])) and canvas(pointer[-1]), spots)
P.sketch('sketch new\nsketch box "Top"\n' + "\n".join(f'sketch box "C{n}" below "Top"' for n in range(7))); spots = {(round(e["x"]), round(e["y"])) for e in sent[-1] if e["type"] == "rectangle"}
check("seven below one: two rows, none outside", len(spots) == 8 and all(map(inside, sent[-1])), spots)
P.sketch('sketch new\nsketch write "Blackbird" at top'); check("a title at the top is below the browser's bars", inside(sent[-1][0]) and canvas(pointer[-1]) and pointer[-1][0] > 735, pointer[-1])
P.sketch('sketch new\nsketch box "Far" 10,10 100,60'); far = P.drawn()[-1]; mid = middle(far)
check("a place outside it: the pointer stays on the page", canvas(pointer[-1]) and near(mid[0], pointer[-1][0]) and near(mid[1], pointer[-1][1]), (pointer[-1], far))
P.sketch('sketch box "Next" below "Far"'); check("... and what comes next finds it where it went", inside(sent[-1][0]) and sent[-1][0]["y"] > far["y"] + far["h"], (sent[-1][0], far))
front.box = (0.0, 33.0, 1470.0, 923.0); P.sketch('sketch new\nsketch write "Blackbird" at top'); check("the same in a window over the whole screen", canvas(pointer[-1]) and near(pointer[-1][0], 735), pointer[-1])
pen('write "x" at top'); check("the pen itself still has the whole screen", P.items()[0]["y"] < 100, P.items())

# ---- ... that is still loading
def took(commands='sketch box "A"'):
    t = time.monotonic()
    try: P.sketch(commands); return time.monotonic() - t, ""
    except (LookupError, sd.Stopped) as exc: return time.monotonic() - t, f"{type(exc).__name__} {exc}"
reads.clear(); seconds, error = took(); check(f"a page that is there: at once ({seconds * 1000:.0f} ms)", seconds < 0.4 and not error and len(reads) <= 1, (seconds, error, len(reads)))
class Loading:  # its title comes after a while, its tools a little later
    app, pid, bundle, box = "Google Chrome", 77, "", (0.0, 33.0, 1470.0, 923.0)
    began, there, ready = 0.0, 0.4, 0.8
    title = property(lambda self: "New Tab" if (s := time.monotonic() - self.began) < 0.1 else "excalidraw.com" if s < self.there else "Excalidraw Whiteboard")
page, plain = Loading(), front
def opens(there=0.4, ready=0.8): page.began, page.there, page.ready = time.monotonic(), there, ready; sd.RECENT["at"] = time.monotonic(); log.clear(); reads.clear()
sd.D.target = lambda: page
tools["on"] = lambda: time.monotonic() - page.began > page.ready
opens(); seconds, error = took(); check(f"a page that loads: pasted when its tools are there ({seconds:.1f} s)", not error and log and log[0][0] - page.began >= 0.8 and log[0][1] == "Excalidraw Whiteboard" and seconds < 1.5, (seconds, error, log))
def unread(**k): raise RuntimeError("not allowed")
sd.D.snapshot = unread
opens(0.3); seconds, error = took(); check(f"... one that cannot be read: a moment after its title ({seconds:.1f} s)", not error and log and 0.9 < log[0][0] - page.began < 1.5, (seconds, error, log)); sd.D.snapshot = snapshot
for there, ready, later in ((-1, 0.9, 5), (-1, 2.4, 0)):  # (the tools take longer than its title; it was opened a while ago)
    opens(there, ready); sd.RECENT["at"] -= later; seconds, error = took(); check(f"the tools come {ready} s later, {later} s after it was opened: it waits for them", not error and len(log) == 1 and log[0][0] - page.began >= ready and seconds < ready + 0.5, (seconds, error, log))
seconds, error = took(); check("... and the next one at once, without looking again", seconds < 0.4 and not error and len(log) == 2, (seconds, error, log))
quick_, sd._until = sd._until, lambda test, seconds: quick_(test, min(seconds, 0.3)); opens(-1, 99); seconds, error = took(); check("the tools never come: a failure, nothing pasted", "still loading" in error and not log, (error, log))
seconds, error = took(); check("... the second time it goes in all the same", not error and len(log) == 1, (error, log)); sd._until = quick_
opens(-1, 0.6); sd.RECENT["at"] = -1e9; (TEMP / "sketch.json").unlink(); P._SEEN.clear(); time.sleep(0.15); seconds, error = took(); check("the first drawing into a page that somebody else opened: its tools are looked for too", not error and log and log[0][0] - page.began >= 0.6 and seconds < 1.1, (seconds, error, log))
opens(-1, 0.0); seconds, error = took(); check("just opened and all there: no waiting either", seconds < 0.4 and not error, (seconds, error))
sd.stopped_since = lambda t: time.monotonic() - page.began > 0.3
opens(9); seconds, error = took(); check("“stop” while it loads: nothing is drawn", seconds < 0.7 and error.startswith("Stopped") and not log, (seconds, error, log)); sd.stopped_since = lambda t: False
real = sd._until; sd._until = lambda test, seconds: real(test, min(seconds, 0.4)); opens(9)
seconds, error = took(); check("one that never loads: a failure, nothing pasted, nothing remembered as drawn", "still loading" in error and not log, (error, log)); sd._until = real
front.title = "Inbox"; sd.D.target = lambda: front; sd.RECENT["at"] = -1e9
seconds, error = took(); check("another page in front: it says so at once", "Excalidraw" in error and seconds < 0.1, (seconds, error)); front.title = "New Tab"
seconds, error = took(); check("... also an empty tab nobody is opening anything in", "Excalidraw" in error and seconds < 0.1, (seconds, error))

# ---- the whole of it: open it and draw, in one act
sd.D.target = lambda: page
sd._open = lambda url, app=None, *a, **k: opens(0.5, 0.7)
sd.tab_for = lambda *a, **k: None
sd.front_browser = sd.default_browser = lambda: "Google Chrome"
type(sd.D).windows = property(lambda self: types.SimpleNamespace(windows=lambda *a, **k: [page]))
sd.MAC.dialog = lambda *a, **k: None; sd.MAC.menu_open = lambda *a: False; sd.D.focus_target = lambda: None
sd.before_input = lambda step: None; sd.judge = lambda *a, **k: None; sd.news = lambda *a, **k: ""
page.began, page.there = time.monotonic(), 9  # (a new tab)
out = sd.act(["open excalidraw", 'sketch box "A"', 'sketch box "B" below "A"'], last=True)
check("act: open excalidraw, then two boxes: pasted once, after the page has loaded", out["ok"] and len(log) == 1 and log[0][0] - page.began >= 0.7 and log[0][1] == "Excalidraw Whiteboard", ({k: out.get(k) for k in ("ok", "done", "error")}, log))

# ---- what is drawn already: changed, erased, never drawn a second time (2026-12-24)
P._SEEN.clear(); did = []; zoomed = {"at": 100}
class Hand:
    def press_keys(self, keys): did.append("+".join(keys))
    def click(self, x, y, *a): did.append((x, y))
type(sd.D).actuator = property(lambda self: Hand())
sd.D.snapshot = lambda **k: types.SimpleNamespace(elements=[types.SimpleNamespace(name=f"Zoom: {zoomed['at']}%", value=None), types.SimpleNamespace(name=f"{zoomed['at']}%", value=None), types.SimpleNamespace(name="Live collaboration...", value=None)])
ids = lambda: [i["id"] for i in P.drawn()]
P.sketch('sketch new\nsketch box "Part 1" 300,300 420,360\nsketch box "Other" 600,300 720,360'); did.clear()
P.sketch('sketch change "Part 1" words "Speed"')
check("a box gets other words: clicked on its line, deleted, drawn anew", did.count("backspace") == 1 and len([d for d in did if isinstance(d, tuple)]) == 1 and [e["text"] for e in sent[-1] if e["type"] == "text"] == ["Speed"] and [i.get("text") for i in P.drawn()].count("Speed") == 1 and len(P.drawn()) == 2, (did, P.drawn()))
n = len(sent); did.clear(); said = P.sketch('sketch box "Other" 600,300 720,360'); check("the same thing again: nothing is drawn, nothing deleted", len(sent) == n and "backspace" not in did and "already" in said, (said, did))
P.sketch('sketch erase "Other"'); check("erased: only that one", len(P.drawn()) == 1 and len(sent) == n, P.drawn())
now_, P.time.localtime = P.time.localtime, lambda *a: types.SimpleNamespace(tm_hour=10, tm_min=8, tm_sec=30)  # (at 23:50 the hand by 300 degrees is the minute hand)
P.sketch('sketch new\nsketch circle 512,350 150\nsketch ring 512,350 radius 120 "12" "3" "6" "9"\nsketch ticks 512,350 radius 140 60 long 8\nsketch hand 512,350 length 60 hour width 6\nsketch hand 512,350 length 100 minute')
check("a clock in all its words, and every ring is one thing in the page", len(sent[-1]) == 67 and len({g for e in sent[-1] for g in e["groupIds"]}) == 2, len(sent[-1]))
did.clear(); P.sketch('sketch erase numbers\nsketch ring 512,350 radius 120 "XII" "III" "VI" "IX"'); check("other numbers: one click takes the old ring", did.count("backspace") == 1 and [e["text"] for e in sent[-1]] == ["XII", "III", "VI", "IX"], (did, [e["text"] for e in sent[-1]]))
did.clear(); P.sketch('sketch hand 512,350 length 100 300 degrees'); check("a hand by degrees is one more line", [e["type"] for e in sent[-1]] == ["line"] and "backspace" not in did, did)
did.clear(); P.sketch("sketch erase hands"); check("“erase hands” takes all of them", did.count("backspace") == 3 and not [i for i in P.drawn() if i["kind"] == "hand" or "hand" in i["id"]], (did, ids()))
P.time.localtime = now_
P.sketch('sketch new\nsketch box "A" 300,300 420,360'); a = P.drawn(1.0)[0]; b = P.drawn(1.1)[0]; check("the page was zoomed in: it is bigger, about the middle", abs(b["w"] / a["w"] - 1.1) < .01 and abs(b["x"] - a["x"]) > 1, (a, b))
zoomed["at"] = 110; P.sketch('sketch box "B" 600,300 720,360'); e = sent[-1][0]; check("... and what is drawn next has the size it was asked for on the screen", abs(e["width"] * 1.1 - P.drawn(1.1)[-1]["w"]) < .5, (e["width"], P.drawn(1.1)[-1]["w"])); zoomed["at"] = 100
check("the Share button of the page does not make it an empty one", P._zoom() == 1.0, P._zoom())
snap_was = sd.D.snapshot; sd.D.snapshot = lambda **k: types.SimpleNamespace(elements=[types.SimpleNamespace(name="Zoom: 110%", value=None)]); check("a window that only says “Zoom: 110%” is zoomed in", P._zoom() == 1.1, P._zoom()); sd.D.snapshot = snap_was  # (2026-12-24)
sd.D.snapshot = lambda **k: types.SimpleNamespace(elements=[types.SimpleNamespace(name="Pick a tool & Start drawing!", value=None), types.SimpleNamespace(name="100%", value=None)])
check("its welcome does", P._zoom() == 0 and P.drawn(0) == [], P._zoom())
did.clear(); P.sketch('sketch box "First" 300,300 420,360'); check("... which goes before anything is pasted", did[:2] == ["esc", "h"], did)

sd.D.snapshot = lambda **k: types.SimpleNamespace(elements=[types.SimpleNamespace(name="100%", value=None)])
P.sketch("sketch new\nsketch clock 512,350 radius 170"); now = P.drawn(); named = lambda n: next(i for i in P.drawn() if i["id"] == n)
check("a whole clock in one command: rim, 60 marks, 12 numbers, two hands, middle", len(sent[-1]) == 76 and [i["text"] for i in now if i["kind"] == "text"] == ["12", *map(str, range(1, 12))] and named("hour hand") and named("minute hand"), len(sent[-1]))
rim, mark = named("rim"), [P._extent(i) for i in now if i["id"].startswith("ticks")]; check("... the marks inside the rim, the numbers clear of the marks", all(math.hypot(x + w / 2 - rim["x"], y + h / 2 - rim["y"]) < rim["r"] for x, y, w, h in mark) and all(math.hypot(i["x"] - rim["x"], i["y"] - rim["y"]) + i["size"] * .6 < rim["r"] * .87 for i in now if i["kind"] == "text"))
front.title = "Excalidraw Whiteboard"; told = P.there(); check("Haiku is told its parts by name", all(w in told for w in ("'rim'", "'ticks' (60; one alone: 'tick 12')", "'numbers' (12 1 2", "'hour hand'")), told)
long = lambda n: math.dist(*named(n)["points"]); before = long("minute hand"); did.clear(); P.sketch('sketch change "minute hand" width 10 longer'); check("“thicker”, “longer”: a hand can be refined", did.count("backspace") == 1 and named("minute hand")["width"] == 10 and abs(long("minute hand") / before - 1.3) < .01 and len(sent[-1]) == 1, (did, sent[-1]))
P.sketch("sketch new\nsketch clock 512,350 radius 150 without numbers with a second hand"); check("... without numbers, with a second hand", not [i for i in P.drawn() if i["kind"] == "text"] and named("second hand")["color"] == P.COLORS["red"])
P.do("clear"); P.do("clock 512,350 radius 100"); wide = lambda n: P._extent(next(i for i in P.items() if i["id"] == n))[2]; before = [wide("rim"), wide("middle")]; sd.LAST["pen"] = True if hasattr(sd, "LAST") else None
P.do("change it bigger"); check("“make it bigger” after a clock: all of it, not the dot in the middle", wide("rim") > before[0] * 1.2 and wide("middle") > before[1] * 1.2, (before, wide("rim"), wide("middle")))
P.do("change numbers color blue"); check("“the numbers in blue” over the screen", all(i["color"] == P.COLORS["blue"] for i in P.items() if i["kind"] == "text"))
P.do("erase the clock"); check("“remove the clock”: nothing is left", P.items() == [], P.items()[:3])
P.do("clock 250,350 radius 90"); P.do("clock 750,350 radius 90"); check("two clocks have two rims and four hands", len([i for i in P.items() if i["kind"] == "circle" and not i.get("fill")]) == 2 and len([i for i in P.items() if i["kind"] == "hand"]) == 4)
for words in ("clock radius 80 at 512,350", "clock at 512,350 with a radius of 80"):
    P.do("clear"); P.do(words); check(f"“{words}”: that size", abs(P.items()[0]["r"] - P._long(80)) < 1, P.items()[0])
P.do("clear"); P.do("clock 512,350 radius 80 without a second hand"); check("“without a second hand” has none", not [i for i in P.items() if i.get("text") == "second"])
P.do("clear"); P.do("line 300,300 500,300 as edge"); P.do("change it thicker"); check("“thicker” is thicker over the screen too", P.items()[0]["width"] > 4, P.items()[0])
P.do("clear"); P.do("clock 512,350 radius 120"); P.do("erase hands"); P.do("hand 585,400 length 50 hour"); mid = P.items()[0]; hour = next(i for i in P.items() if i["kind"] == "hand")
check("a hand that is aimed beside the middle of a clock still turns about it, and belongs to it", math.dist(hour["points"][0], (mid["x"], mid["y"])) < 1 and hour.get("whole") == mid["whole"] and len(P.items()) == 75, (hour, len(P.items())))
sent.clear(); P.sketch("sketch new\nsketch clock 512,350 radius 120"); P.sketch('sketch erase "hour hand"\nsketch erase "minute hand"\nsketch hand 585,400 length 50 hour\nsketch hand 585,400 length 80 minute'); check("... in the page too, and the rest of the clock stays", len(P.drawn()) == 76 and math.dist(named("minute hand")["points"][0], (named("rim")["x"], named("rim")["y"])) < 1, len(P.drawn()))
sent.clear(); P.sketch("sketch new\nsketch clock 512,350 radius 150 filled color yellow"); P.sketch("sketch change it much bigger"); x, y, w, h = P._extent(named("rim")); box = front.box
check("“much bigger” in the page: as big as fits, not past its edge", h > 440 and y + h <= box[1] + box[3] and y >= box[1], ((x, y, w, h), box))
check("... and what is on a yellow face stays dark", named("rim")["color"] == P.COLORS["yellow"] and not named("hour hand").get("color"), named("hour hand"))
sent.clear(); P.sketch('sketch new\nsketch box "Low" 420,640 620,720\nsketch write "a note" below "Low"'); low, note = P._extent(P.drawn()[0]), P._extent(P.drawn()[1]); check("a note below a box near the bottom does not lie on it", note[1] >= low[1] + low[3] + 4, (low, note))
P.do("clear"); P.do("clock 512,350 radius 100"); check("the same over the screen", len(P.items()) == 76 and P.items()[-2]["kind"] == "hand", len(P.items()))
P.do("clear"); [P.do(c) for c in ('box "A" 200,200 320,260', 'box "B" 200,460 320,520', 'arrow "A" to "B" "needs"')]
word = P.items()[-1]; line = P.items()[-2]; (x, _, w, _) = P._extent(word); check("the words of an upright arrow stand beside it", x > max(p[0] for p in line["points"]) or x + w < min(p[0] for p in line["points"]), (word, line))
P.do("change it color red"); check("“make it red”: the arrow and its words", {i.get("color") for i in P.items()[-2:]} == {P.COLORS["red"]}, P.items()[-2:])
P.do("erase it"); check("“delete that”: the arrow goes with its words", [i["id"] for i in P.items()] == ["A", "B"], P.items())
P.do('arrow "A" to "B" "needs"'); P.do('erase "needs"'); check("... the words alone when they are named", [i["kind"] for i in P.items()] == ["box", "box", "arrow"], P.items())
P.do("clear"); [P.do(c) for c in ('box "A" 200,300 320,360', 'box "B" 360,300 480,360', 'arrow "A" to "B" "sends all the words"')]
(x, y, w, h) = P._extent(P.items()[-1]); check("words longer than their arrow stand above the boxes", y + h <= min(P._extent(i)[1] for i in P.items()[:2]) + 1, P.items()[-1])
P.do("clear"); [P.do(c) for c in ('box "A" 100,200 220,260', 'box "B" 800,200 920,260', 'arrow "A" to "B" "out"', 'arrow "B" to "A" "back"', 'box "C" 100,500 220,560', 'box "D" 800,500 920,560', 'arrow "A" to "D" "down"', 'arrow "C" to "B" "up"')]
spots = [P._extent(i) for i in P.items() if i["kind"] == "text"]; check("no words of an arrow lie on those of another", len(spots) == 4 and not [1 for n, a in enumerate(spots) for b in spots[:n] if a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]], spots)
P.do("clear"); [P.do(c) for c in ('write "Water cycle" at top size 30', 'box "Sea" at center', 'box "Cloud" above "Sea"', 'box "Rain" above "Cloud"', "change everything bigger")]
title = next(i for i in P.items() if i["id"] == "Water cycle"); low = P._extent(title)[1] + P._extent(title)[3]; check("all of it bigger: still below the title", all(P._extent(i)[1] >= low for i in P.items() if i["kind"] == "box"), (low, [P._extent(i) for i in P.items()]))
# hands worked out in degrees for the time it is, and wrongly (at 11:06 the long one on the 6, 2026-12-24)
now = time.localtime(); hour, minute = (now.tm_hour % 12 + now.tm_min / 60) * 30, now.tm_min * 6
angle = lambda i: math.degrees(math.atan2(i["points"][1][0] - i["points"][0][0], i["points"][0][1] - i["points"][1][1])) % 360; off = lambda a, b: abs((a - b + 180) % 360 - 180)
hands = lambda: {i["id"]: round(angle(i)) for i in P.drawn() if "hand" in i["id"]}
P.sketch(f'sketch new\nsketch circle 512,350 150\nsketch hand 512,350 length 70 {hour:.0f} degrees\nsketch hand 512,350 length 110 {(minute + 150) % 360:.0f} degrees'); got = hands()
check("the wrong hand of the two is put right, and they have their names", off(got.get("minute hand", 999), minute) < 8 and off(got.get("hour hand", 999), hour) < 3, (got, hour, minute))
away = (hour + 60) % 360; P.sketch(f'sketch new\nsketch circle 512,350 150\nsketch hand 512,350 length 70 {away:.0f} degrees\nsketch hand 512,350 length 110 200 degrees')
check("... another time stays as it was asked for", {round(angle(i)) for i in P.drawn() if "hand" in i["id"]} & {200}, hands())
P.sketch('sketch new\nsketch clock 512,350 radius 150'); whole = {i["id"]: i.get("width") for i in P.drawn() if "hand" in i["id"]}
P.sketch('sketch new\nsketch clock 512,350 radius 150 without hands\nsketch hand 512,350 length 70 hour\nsketch hand 512,350 length 110 minute')
check("... and a hand is as thick as those of a whole clock", {i["id"]: i.get("width") for i in P.drawn() if "hand" in i["id"]} == whole, [(i["id"], i.get("width")) for i in P.drawn() if "hand" in i["id"]])
P.do("clear"); P.do('list "Ideas" "red dot" "thick rim" "no numbers"'); check("a list nobody has begun: nothing is left open", P.still_open() == [])
P.do("tick 2"); check("what is still open on the list, once some of it is done", P.still_open() == [(1, "red dot"), (3, "no numbers")], P.still_open()); P.do("tick all"); check("... and nothing when all is", P.still_open() == [])
P.do("clear"); check("... or when there is no list", P.still_open() == [])

# what the pictures of the video's tasks showed (2026-12-24): two second hands, and a box on the corner of another
front.title = "Excalidraw Whiteboard"
P.sketch('sketch new\nsketch clock 512,350 radius 150\nsketch hand 512,350 length 110 second color red'); before = [i["id"] for i in P.drawn()]
P.do("hand 509,352 length 110 second color red"); now = [i["id"] for i in P.drawn()]; moving = P.items()[-1]; middle = next(i for i in P.drawn() if i["id"] == "rim")
check("the second hand is to move: the one in the drawing goes, the rest stays", "second hand" in before and "second hand" not in now and "hour hand" in now and "minute hand" in now and moving["kind"] == "hand", (before[-4:], now[-4:], moving))
keep_page = [i["id"] for i in P.drawn()]
P.sketch('sketch new\nsketch clock 512,350 radius 150'); P.sketch('sketch line 512,350 512,240'); P.sketch('sketch change "second hand" color red'); one = [i for i in P.drawn() if i["id"] == "second hand"]; check("a line from the middle of a clock is its second hand", len(one) == 1 and one[0].get("color") == P.COLORS["red"], [i["id"] for i in P.drawn()][-4:])
P.do("clear"); P.do("hand 512,347 length 110 second color red"); check("... which goes when it is to move", not any(i["id"] == "second hand" for i in P.drawn()) and P.items()[-1]["kind"] == "hand", [i["id"] for i in P.drawn()][-4:])
P.sketch('sketch new\nsketch clock 512,350 radius 150'); P.sketch('sketch line 300,350 512,240\nsketch line 512,350 900,350'); check("... another line is not", not any(i["id"] == "second hand" for i in P.drawn()), [i["id"] for i in P.drawn()][-4:])
P.sketch('sketch new\nsketch clock 512,350 radius 150 without hands'); P.sketch('sketch line 512,350 512,240'); check("... nor the first line on a face without hands", not any(i["id"] == "second hand" for i in P.drawn()), [i["id"] for i in P.drawn()][-4:])
P.sketch('sketch new\nsketch clock 512,350 radius 150'); all_marks = len(P.drawn()); P.sketch('sketch change "tick 12" color red'); red = [i for i in P.drawn() if i.get("color") == P.COLORS["red"]]
check("the mark at 12 alone is made red", len(red) == 1 and red[0]["points"][0][1] < 350 and red[0]["points"][0][0] == red[0]["points"][1][0] and len(P.drawn()) == all_marks, red)
P.sketch('sketch change "3 mark" thicker color blue'); blue = [i for i in P.drawn() if i.get("color") == P.COLORS["blue"]]; check("... and the one at 3", len(blue) == 1 and abs(blue[0]["points"][0][1] - blue[0]["points"][1][1]) < 0.01 and blue[0]["points"][0][0] > blue[0]["points"][1][0], blue)
P.sketch('sketch change "ticks" thicker'); check("... all of them stay one ring", len([i for i in P.drawn() if str(i.get("group", "")).startswith("ticks")]) == 60 and len([i for i in P.drawn() if i.get("color") == P.COLORS["red"]]) == 1)
check("... and Haiku is told that name", "'tick 12'" in P.there(), P.there()[-300:])
P.sketch('sketch new\nsketch clock 512,350 radius 150'); before = [i["id"] for i in P.drawn()]; P.sketch('sketch circle 512,350 148 color yellow filled'); after = P.drawn(); face = next(n for n, i in enumerate(after) if i.get("fill") and i.get("r", 0) > 100)
check("a yellow face goes under the numbers, the marks and the hands", len(after) == len(before) + 1 and all(n > face for n, i in enumerate(after) if i["id"] in ("hour hand", "minute hand", "12", "6") or str(i.get("group", "")).startswith("ticks")), [(n, i["id"]) for n, i in enumerate(after)][:5])
P.sketch('sketch new\nsketch box "A" 200,200 300,260\nsketch line 100,500 700,500'); P.sketch('sketch box 250,150 420,280 color red filled'); after = P.drawn(); check("... what only touches a box stays where it is", after[-1].get("fill") is True and len(after) == 3, [i["id"] for i in after])
P.sketch('sketch new\nsketch clock 512,350 radius 150'); P.sketch('sketch change "hour hand" tapered'); P.sketch('sketch erase "hour hand"\nsketch erase "minute hand"\nsketch hand 512,350 length 91 hour width 8\nsketch hand 512,350 length 120 minute width 6')
shape = {i["id"]: bool(i.get("tapered")) for i in P.drawn() if i["id"].endswith(" hand")}; check("a refined hand that is drawn anew keeps its shape", shape == {"hour hand": True, "minute hand": False}, shape)
asked = ['sketch change "tick 12" color red width 8', 'pen tick 3', 'sketch change "ticks" color black thicker', 'pen tick 4', 'sketch change "rim" color red']
got = P.merge(asked); check("sketches with something else between them stay apart", got == asked, got)
P.sketch('sketch new\nsketch clock 512,350 radius 150')
for line in got:
    if line.startswith("sketch"): P.sketch(line)
ring = [i for i in P.drawn() if str(i.get("group", "")).startswith("ticks")]; check("one mark red and then “the ticks” black, in one request: the red one stays", sum(i.get("color") == P.COLORS["red"] for i in ring) == 1 and len(ring) == 60 and len({i.get("color") for i in ring}) == 2, [i.get("color") for i in ring][:5])
for said in ("sketch square 512,324 352", "sketch square 186,141 838,507", "sketch square 512,324 5000", "sketch square 512,324 side 300 color blue filled"):
    P.sketch("sketch new\n" + said); it = P.drawn()[-1]; x0, y0, wide, high = front.box[0], front.box[1], front.box[2], front.box[3]
    check(f"{said!r}: as wide as it is high, and on the page", it["kind"] == "box" and abs(it["w"] - it["h"]) < 1 and it["w"] > 200 and it["y"] >= y0 and it["y"] + it["h"] <= y0 + high, it)
check("act knows the word", sd.act_steps("sketch square 512,324 352") and sd.act_steps("pen square 512,324 100 color red"))
def drawn_after(*commands):
    for line in P.merge(["sketch new", "sketch clock 512,350 radius 150", *commands]): P.sketch(line)
    return {i["id"]: next((n for n, c in P.COLORS.items() if c == i.get("color")), i.get("color")) for i in P.drawn() if i["id"].endswith(" hand") or str(i.get("group", "")).startswith("ticks")}
got = drawn_after('sketch hand 512,350 length 120 second color red', 'sketch change "hands" color navy'); check("... the second hand as well", got["second hand"] == "red" and got["hour hand"] == got["minute hand"] == "navy", got)
top = next(i["id"] for i in P._mark_at(P.drawn(), "tick 12"))
got = drawn_after('sketch change "tick 12" color red', 'sketch change "ticks" color black', 'sketch change "tick 12" color blue'); check("... the last word about it counts", got[top] == "blue", got[top])
got = drawn_after('sketch change "12 mark" color red', 'sketch change "ticks" color navy'); check("... by its other name too", got[top] == "red" and list(got.values()).count("navy") == 59, got[top])
got = drawn_after('sketch hand 512,350 length 120 second color red', 'sketch erase "second hand"', 'sketch change "hands" color navy thicker'); check("... one that is gone breaks nothing", got["hour hand"] == "navy" and "second hand" not in got, got)
P.merge([]); P.sketch('sketch change "tick 12" color red'); P.merge([]); P.sketch('sketch change "ticks" color navy'); check("... in the next request “the ticks” are all of them", all(i.get("color") == P.COLORS["navy"] for i in P.drawn() if str(i.get("group", "")).startswith("ticks")))
for wide in (150, 148, 140, 120, 100, 60):
    P.sketch("sketch new\nsketch clock 512,350 radius 150"); P.sketch(f"sketch circle 512,350 {wide} color yellow filled"); after = P.drawn(); face = next(n for n, i in enumerate(after) if i["id"] == "face")
    check(f"a face of radius {wide}: the rim stays, and all marks, numbers and hands are on top", len(after) == 77 and named("rim") and all(n > face for n, i in enumerate(after) if i["id"] not in ("rim", "face")), (len(after), face))
P.sketch("sketch circle 512,350 148 color blue filled"); check("another color takes its place", len(P.drawn()) == 77 and named("face")["color"] == P.COLORS["blue"], len(P.drawn()))
r = named("face")["r"]; P.sketch('sketch change "clock" bigger'); check("the face grows with its clock", named("face")["r"] > r * 1.1, (r, named("face")["r"])); P.sketch('sketch erase "clock"'); check("... and goes with it", not P.drawn(), P.drawn()[:2])
P.sketch("sketch new\nsketch clock 512,350 radius 150\nsketch circle 512,350 148 color yellow filled"); after = [i["id"] for i in P.drawn()]; check("both in one request: under it as well", after.index("face") < min(n for n, i in enumerate(P.drawn()) if i["kind"] == "text" or i["id"].endswith(" hand") or i.get("group")), after[:4])
P.sketch("sketch circle 512,350 10 color red filled"); check("a cap on the middle is on top", P.drawn()[-1]["r"] < 20 and P.drawn()[-1]["color"] == P.COLORS["red"] and P.drawn()[-1]["id"] != "face", P.drawn()[-1])
P.sketch("sketch new\nsketch circle 200,350 40 color yellow filled"); P.sketch("sketch circle 200,350 60 color grey filled"); check("a cloud in front of the sun covers it", P.drawn()[-1]["r"] > P.drawn()[0]["r"], [i.get("r") for i in P.drawn()])
P.do("clear"); P.sketch('sketch new\nsketch clock 512,350 radius 150'); check("(the clock as it was)", [i["id"] for i in P.drawn()] == keep_page, (keep_page, [i["id"] for i in P.drawn()]))
check("... and the moving one turns about the middle of the clock", math.dist(moving["points"][0], (middle["x"], middle["y"])) < 0.1, (moving["points"][0], middle["x"], middle["y"]))
n = len(sent); P.do("clear"); P.do("hand 512,350 length 110 second color red"); check("... none in the drawing: nothing is touched there", len(P.drawn()) == len(now) and len(sent) == n); P.do("clear")
P.sketch('sketch new\nsketch box "You speak" 300,200 480,270\nsketch box "Model" 140,330 300,380\nsketch box "Network" 140,410 300,460'); P.sketch('sketch box "Microphone" 140,240 300,290')
at = {i["text"]: P._extent(i) for i in P.drawn()}; clear = lambda a, b: a[0] >= b[0] + b[2] + 8 or b[0] >= a[0] + a[2] + 8 or a[1] >= b[1] + b[3] + 8 or b[1] >= a[1] + a[3] + 8
check("a box aimed at the corner of another goes just beside it", all(clear(at["Microphone"], at[k]) for k in at if k != "Microphone") and len(at) == 4, at)
P.sketch('sketch new\nsketch box "All" 200,200 800,600\nsketch box "Part" 300,300 500,360'); at = {i["text"]: P._extent(i) for i in P.drawn()}; check("... one inside the other stays there", at["Part"][0] > at["All"][0] and at["Part"][0] + at["Part"][2] < at["All"][0] + at["All"][2] and at["Part"][2] < 350, at)
week = [(d, r) for r in range(3) for d in range(5)]; P.sketch("sketch new\n" + "\n".join(f'sketch box {150 + d * 120},{200 + r * 60} {270 + d * 120},{260 + r * 60} "{"MTWUF"[d]}{r}"' for d, r in week)); at = {i["text"]: P._extent(i) for i in P.drawn()}
check("the cells of a table stay where they are", all(math.dist(at[f"{'MTWUF'[d]}{r}"][:2], P._point(f"{150 + d * 120},{200 + r * 60}")) < 1 for d, r in week), at)
P.sketch('sketch new\nsketch box 200,200 500,250 "App"\nsketch box 200,250 500,300 "System"\nsketch box 200,300 500,350 "Hardware"\nsketch box 600,200 760,300 "Card one"\nsketch box 620,215 780,315 "Card two"'); at = {i["text"]: P._extent(i)[:2] for i in P.drawn()}
check("... the layers of a stack and the cards on a pile too", all(math.dist(at[k], P._point(v)) < 1 for k, v in {"App": "200,200", "System": "200,250", "Hardware": "200,300", "Card one": "600,200", "Card two": "620,215"}.items()), at)
P.sketch('sketch new\nsketch clock 250,350 radius 100 as "London"\nsketch hand 250,350 length 80 second color red as "London second hand"\nsketch clock 600,350 radius 100 as "Tokyo"\nsketch hand 600,350 length 80 second color red as "Tokyo second hand"'); names = [i["id"] for i in P.drawn()]
P.do("clear"); P.do("hand 250,350 length 80 second color red"); P.do("hand 600,350 length 80 second color red"); hands = [i for i in P.items() if i["kind"] == "hand"]; left = [i["id"] for i in P.drawn()]
check("two clocks: each has one second hand, and it moves", len(hands) == 2 and len({round(i["points"][0][0]) for i in hands}) == 2 and not any("second hand" in n for n in left) and sum("second hand" in n for n in names) == 2, (hands, names, left))
P.do("hand 600,350 length 95 second color blue"); again = [i for i in P.items() if i["kind"] == "hand"]; check("... the same one again, longer and blue: still one each", len(again) == 2 and len({round(i["points"][0][0]) for i in again}) == 2 and sum(i.get("color") == again[-1].get("color") for i in again) == 1, again); P.do("clear")
class Set:  # a time that is set, or two hands lie on each other only when the file happens to run at 22:00
    now, sleep = None, staticmethod(lambda seconds: None)
    def __getattr__(self, name): return getattr(time, name)
    def localtime(self, *a): return time.struct_time((2026, 12, 24, *self.now, 3, 358, 0))
P.time, wrong = Set(), []
for Set.now in ((22, 0, 0), (21, 45, 46), (3, 17, 17), (12, 0, 0), (6, 30, 30)):
    P.sketch('sketch new\nsketch clock 512,350 radius 150\nsketch hand 512,350 length 110 second color red'); had = [i["id"] for i in P.drawn()]
    P.do("clear"); P.do("hand 512,350 length 110 second color red"); now = [i["id"] for i in P.drawn()]
    if "second hand" not in had or "second hand" in now or len(had) - len(now) != 1 or not {"hour hand", "minute hand"} <= set(now): wrong.append((Set.now, had[-4:], now[-4:]))
P.time = time
check("the second hand goes also when it lies right on another hand", not wrong, wrong)
P.sketch('sketch new\nsketch box "Model" 880,200 1000,250\nsketch box "Output" 680,200 800,250\nsketch line 400,225 878,225\nsketch arrow "Model" to "Output"'); P.sketch("sketch erase all"); check("an arrow that lies right on a line goes too", not P.drawn(), P.drawn())
was_time, P.time.localtime, wrong = P.time.localtime, lambda *a: time.struct_time((2026, 12, 24, *now_, 3, 358, 0)), []
for now_ in ((0, 0, 3), (1, 5, 27), (3, 16, 22), (10, 54, 33), (10, 8, 30)):
    P.sketch("sketch new\nsketch clock 500,400 radius 180"); P.sketch('sketch change "hour hand" width 30'); hands_ = [(i["id"], i.get("width")) for i in P.drawn() if "hand" in i["id"]]
    if len(hands_) != 2 or ("hour hand", 30.0) not in hands_: wrong.append((now_, hands_))
P.time.localtime = was_time; check("the hour hand is changed also while the minute hand lies right on it", not wrong, wrong)

# ---- what went wrong in the round of 22:12 (2026-12-24)
figures = lambda items: [i["text"] for i in items if P._MANY["numbers"](i)]
ROUND = '"12" "1" "2" "3" "4" "5" "6" "7" "8" "9" "10" "11"'
P.sketch(f'sketch new\nsketch clock 512,386 radius 150\nsketch ticks 512,386 radius 150 60\nsketch ring 512,386 radius 125 {ROUND}')
check("a clock and a ring of numbers of its own: every number once", len(figures(P.drawn())) == 12, figures(P.drawn()))
P.sketch('sketch new\nsketch clock 512,386 radius 150'); P.sketch('sketch ring 512,386 radius 120 "XII" "III" "VI" "IX"'); check("... also later, and with other numbers", figures(P.drawn()) == ["XII", "III", "VI", "IX"], figures(P.drawn()))
P.sketch('sketch new\nsketch clock 512,386 radius 150'); P.sketch('sketch ring 512,386 radius 70 "MADE" "IN" "BERN"'); check("... but words round it leave them", len(figures(P.drawn())) == 12 and "BERN" in [i.get("text") for i in P.drawn()], figures(P.drawn()))
P.sketch(f'sketch new\nsketch clock 250,350 radius 100 as "London"\nsketch clock 600,350 radius 100 as "Tokyo"\nsketch ring 600,350 radius 80 {ROUND}'); check("... and of two clocks only that one gets others", len(figures(P.drawn())) == 24, len(figures(P.drawn())))
P.do("clear"); P.do("clock 512,386 radius 150"); P.do(f"ring 512,386 radius 125 {ROUND}"); check("... on the screen the same", len(figures(P.items())) == 12, len(figures(P.items()))); P.do("clear")
at = lambda: {i["text"]: tuple(round(v / K) for v in P._extent(i)) for i in P.drawn() if i["kind"] == "box" and i.get("text")}
apart = lambda a, b: a[0] >= b[0] + b[2] or b[0] >= a[0] + a[2] or a[1] >= b[1] + b[3] or b[1] >= a[1] + a[3]
P.sketch('sketch new\nsketch box "Understands video" 680,300 840,370'); P.sketch('sketch box "Clicks and keys" 680,300 840,350'); b = at(); check("a box over the words of another, along three sides of it: beside it", apart(b["Clicks and keys"], b["Understands video"]), b)
P.sketch('sketch new\nsketch box "One slow part" 880,470 1000,520\nsketch box "Microphone" 880,560 1000,610'); P.sketch('sketch box "Video" 880,630 1000,500'); b = at()
check("a corner given the wrong way round: as high as the others, on none of them, and in the window", b["Video"][3] == 50 and all(apart(b["Video"], b[n]) for n in b if n != "Video") and b["Video"][1] + b["Video"][3] <= HIGH / K, b)
P.sketch('sketch new\nsketch box "Browser" 200,200 700,560\nsketch box "Toolbar" 200,200 700,240\nsketch box "Page" 230,280 420,340'); b = at(); check("a window with its toolbar and a part in it stays as it was drawn", b["Toolbar"] == (200, 200, 500, 40) and b["Page"] == (230, 280, 190, 60), b)
P.sketch('sketch new\nsketch box "Speed" 200,200 360,260'); P.sketch('sketch box "Fast" 200,200 360,260'); check("the same box with other words takes its place", at() == {"Fast": (200, 200, 160, 60)}, at())
P.sketch('sketch new\nsketch box "Square" 312,186 712,586'); check("a square is not called Square inside, but can be named", [(i["kind"], i.get("text"), i["id"]) for i in P.drawn()] == [("box", None, "Square")], P.drawn()); P.sketch('sketch change "Square" color red'); check("... for a change", P.drawn()[0].get("color") == RED, P.drawn())
P.sketch('sketch new\nsketch box "Shape" 420,150 600,210\nsketch box "Circle" 200,330 360,390\nsketch box "Square" 430,330 590,390'); check("... among other shapes it is a name, to be read", set(at()) == {"Shape", "Circle", "Square"}, at())
def stays(what, *acts):
    """Everything is where the plan says, however it was said: all at once, or one act after another."""
    [P.sketch("\n".join([*["sketch new"] * (n == 0), *("sketch box " + b for b in act)])) for n, act in enumerate(acts)]; now = at()
    asked = {m[1]: tuple(int(v) for v in m.groups()[1:]) for act in acts for b in act for m in [re.match(r'"(.+?)" (\d+),(\d+) (\d+),(\d+)', b)]}
    asked = {n: (min(x, x2), min(y, y2), abs(x2 - x), abs(y2 - y)) for n, (x, y, x2, y2) in asked.items()}
    check(what, all(max(abs(p - q) for p, q in zip(now.get(n, (999,) * 4), box)) <= 1 for n, box in asked.items()), {n: (box, now.get(n)) for n, box in asked.items() if now.get(n) != box})
stays("the parts of a phone, as wide as it is, stay in it", ['"Phone" 400,140 620,640', '"Header" 400,140 620,200', '"Feed" 400,200 620,640'])
stays("... the page of a browser", ['"Browser" 350,150 650,500', '"Address bar" 350,150 650,190'], ['"Web page" 350,190 650,500'])
stays("... and the layers of a stack", ['"Rack" 400,200 600,560'] + [f'"Server {n}" 400,{160 + 80 * n} 600,{240 + 80 * n}' for n in (1, 2, 3, 4)])
stays("a frame that comes after its parts goes round them", ['"Speed" 180,300 340,370', '"Sound" 180,400 340,470', '"Video" 180,500 340,570'], ['"Senses" 180,260 340,570'])
stays("corners the other way round, but the right height: only swapped", ['"A" 100,260 240,200', '"B" 300,260 440,200', '"C" 500,260 640,200'])
stays("a table that ends a little below the window stays one", [f'"r{r}c{c}" {200 + 150 * c},{200 + 52 * r} {350 + 150 * c},{252 + 52 * r}' for r in range(9) for c in range(3)])
stays("... and so does a group with its parts", ['"Storage" 400,520 760,670', '"Files" 430,560 580,600', '"Index" 430,615 580,655'])
stays("cards on a pile, each a little lower", [f'"Page {n}" 300,{170 + 30 * n} 500,{310 + 30 * n}' for n in (1, 2, 3)])
P.sketch('sketch new\nsketch box "Far" 950,300 1110,360\nsketch box "Near" 700,612 860,672'); check("a box half outside the window comes in; one with only its edge outside stays", at()["Far"][0] + 160 <= 1470 / K and at()["Far"][1:] == (300, 160, 60) and at()["Near"] == (700, 612, 160, 60), at())
stays("a frame with two parts along its edges stays whole", ['"Frame" 540,170 740,350', '"Part 1" 540,170 740,210', '"Part 2" 540,210 740,350'])
stays("a box without a height breaks nothing", ['"Flat" 300,300 460,300'])
THINK = 'sketch new\nsketch box "Listen" 120,440 300,510\nsketch box "Think" 412,440 612,510\nsketch box "Act" 724,440 924,510\nsketch write "all at the same time" at 512,520 size 18'
word = lambda t: tuple(round(v / K) for v in P._extent(next(i for i in P.drawn() if i.get("text") == t)))
P.sketch(THINK); P.sketch('sketch write "sound" at 460,450 size 14'); w = word("sound"); check("words in a box, clear of its own: they stay", abs(w[0] + w[2] / 2 - 460) <= 1 and abs(w[1] + w[3] / 2 - 450) <= 1, w)
P.sketch('sketch new\nsketch clock 512,386 radius 150'); P.sketch('sketch write "✚" at 512,300 size 26 color red'); w = word("✚"); check("... and on a clock as well", abs(w[0] + w[2] / 2 - 512) <= 1 and abs(w[1] + w[3] / 2 - 300) <= 1, w)
DOWN = f"{round(HIGH / K)}"  # the lower edge of the window
P.sketch('sketch new\nsketch box "Our assistant" 412,274 612,374\nsketch box "Speed" 162,440 362,520\nsketch box "Sound" 412,440 612,520\nsketch box "Video" 662,440 862,520\nsketch arrow "Our assistant" to "Speed"\nsketch arrow "Our assistant" to "Sound"\nsketch arrow "Our assistant" to "Video"')
P.sketch(f'sketch box "Microphone" 162,{int(DOWN) + 10} 362,{int(DOWN) + 90}\nsketch box "Model" 512,{int(DOWN) + 10} 712,{int(DOWN) + 90}'); b = at()
arrows_ = [bit for i in P.drawn() if i["kind"] == "arrow" for bit in zip(i["points"], i["points"][1:])]
check("boxes meant below the window come in, on no box and no arrow", all(apart(b[n], b[m]) for n in ("Microphone", "Model") for m in b if m != n) and all(b[n][1] + b[n][3] <= HIGH / K for n in b)
      and not any(P._through(p, q, tuple(v * K for v in b[n])) for p, q in arrows_ for n in ("Microphone", "Model")), b)
# ---- words stay where they were put. A rule that moved them off the edges of boxes and off each other was tried on 2026-12-25 and taken out again: two reviews showed
# that it scrambled calendars, formulas, games, floor plans, time lines and charts, however narrow it was made
centre = lambda i: (lambda e: (e[0] + e[2] / 2, e[1] + e[3] / 2))(P._extent(i))
def put(*what, first="sketch new"):
    """Write these; -> those that do not stand where they were meant."""
    P.sketch("\n".join([first, *(f'sketch write "{t}" at {x},{y}{more}' for t, x, y, more in what)]))
    left, off = [i for i in P.drawn() if i["kind"] == "text"], []
    for t, x, y, _ in what:
        it = min((i for i in left if i["text"] == t), key=lambda i: math.dist(centre(i), (x * K, y * K)), default=None)
        if it is None or math.dist(centre(it), (x * K, y * K)) > 2: off.append((t, x, y, it and tuple(round(v / K) for v in centre(it))))
        if it is not None: left = [i for i in left if i is not it]
    return off
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
for name, what in {
    "months along an axis": [(m, 140 + 40 * n, 520, "") for n, m in enumerate(MONTHS)],
    "years on a line": [(str(2018 + n), 120 + 50 * n, 320, "") for n in range(8)],
    "months in a column": [(m, 200, 200 + 18 * n, "") for n, m in enumerate(MONTHS)],
    "a calendar": [(d, 300 + 30 * n, 200, "") for n, d in enumerate("Mo Tu We Th Fr Sa Su".split())] + [(str(d), 300 + 30 * ((d + 1) % 7), 230 + 30 * ((d + 1) // 7), "") for d in range(1, 32)],
    "stars": [("★" if n < 4 else "☆", 400 + 20 * n, 300, " size 30") for n in range(5)],
    "the lines of a word to guess": [("_", 400 + 25 * n, 400, " size 40") for n in range(6)],
    "dates in a row": [(f"1.{n + 1}.2025", 150 + 70 * n, 420, "") for n in range(6)],
    "H2O": [("H", 480, 300, " size 60"), ("2", 502, 318, " size 30"), ("O", 528, 300, " size 60")],
    "E = mc²": [("E = mc", 500, 300, " size 48"), ("2", 565, 280, " size 24")],
    "a name in a heart": [("♥", 512, 300, " size 200 color red"), ("Luke", 512, 300, " size 36 color white")],
}.items():
    off = put(*what); check(f"{name}: all of it where it was put", not off, off)
for name, first, what in (
    ("a move on a board", "\n".join(["sketch new", *(f'sketch box "{n + 1}" {362 + 100 * (n % 3)},{186 + 100 * (n // 3)} {462 + 100 * (n % 3)},{286 + 100 * (n // 3)}' for n in range(9))]), [("O", 412, 236, " size 60"), ("X", 612, 436, " size 60")]),
    ("a tick on a box", 'sketch new\nsketch box "Milk" 300,200 500,240', [("✓", 400, 220, " size 40 color green")]),
    ("a list in a box", 'sketch new\nsketch box "Shopping" 350,200 650,500', [("Milk", 500, 230, ""), ("Bread", 500, 248, ""), ("Butter", 500, 266, ""), ("Eggs", 500, 284, "")]),
    ("doors in a floor plan", 'sketch new\nsketch box "Living room" 200,170 520,390\nsketch box "Kitchen" 520,170 760,390\nsketch box "Bedroom" 200,390 760,580', [("door", 520, 280, " size 14"), ("sliding door", 480, 390, " size 14")]),
    ("lines in the box of a day", 'sketch new\nsketch box "Day 1" 100,200 300,500\nsketch box "Day 2" 320,200 520,500', [("Walk in the old town", 200, 240, ""), ("Tram 28 and the castle", 420, 240, ""), ("Grilled fish for dinner", 420, 280, "")]),
    ("captions between boxes on top of each other", 'sketch new\nsketch box "Speed" 300,200 500,250\nsketch box "Sound" 300,270 500,320\nsketch box "Video" 300,340 500,390', [("answers at once", 400, 259, ""), ("hears you", 400, 329, ""), ("sees the film", 400, 399, "")]),
    ("the seasons under a chart", "sketch new\nsketch line 150,635 900,635\n" + "\n".join(f"sketch box {200 + 140 * n},400 {280 + 140 * n},635 filled color blue" for n in range(4)), [(t, 240 + 140 * n, 655, "") for n, t in enumerate(("Spring", "Summer", "Autumn", "Winter"))]),
    ("months under their bars", "sketch new\n" + "\n".join(f"sketch box {80 + 64 * n},{500 - 20 * n} {120 + 64 * n},620 filled color blue" for n in range(3)), [(t, 100 + 64 * n, 640, " size 18") for n, t in enumerate(("Jan", "Feb", "Mar"))]),
    ("a place on the coast of a map", 'sketch new\nsketch box "California" 100,200 260,560\nsketch box "Nevada" 260,200 420,460', [("San Francisco", 130, 320, " size 14"), ("Pacific", 50, 400, " size 20")]),
    ("a stamp across a card", 'sketch new\nsketch box "Meeting with Bob" 400,300 624,400', [("CANCELLED", 512, 350, " size 36 color red")]),
    ("a word in one of two circles", 'sketch new\nsketch circle "Cats" 430,350 150\nsketch circle "Dogs" 590,350 150', [("Likes climbing", 390, 440, " size 18")])):
    off = put(*what, first=first); check(f"{name}: where it was put", not off, off)
off = put(("fast, local", 381, 240, " size 16"), ("small team", 381, 265, " size 16"), ("cheap", 381, 290, " size 16"), first='sketch new\nsketch box "Strengths" 250,150 512,370')
check("a point that would lie on the box's name stays in the box", all(250 <= word(t)[0] and word(t)[0] + word(t)[2] <= 512 and 150 <= word(t)[1] and word(t)[1] + word(t)[3] <= 370 for t in ("fast, local", "small team", "cheap")), off)
many = lambda t: [i for i in P.drawn() if i.get("text") == t]
P.sketch('sketch new\nsketch box "Think" 412,440 612,510\nsketch write "understands sound" at 600,470 size 18'); P.sketch('sketch write "understands sound" at 600,470 size 18')
check("words written again at the same place: there once", len(many("understands sound")) == 1, many("understands sound"))
P.sketch('sketch write "understands sound" at 600,470 size 18 color red'); check("... and in red: once, and red", len(many("understands sound")) == 1 and many("understands sound")[0]["color"] == RED, many("understands sound"))
P.sketch('sketch new\nsketch box "Milk" 300,180 500,220\nsketch box "Bread" 300,235 500,275\nsketch box "Eggs" 300,290 500,330\nsketch write "done" at 400,230\nsketch write "done" at 400,285\nsketch write "done" at 400,340'); P.sketch('sketch write "done" at 400,340')
check("the same word three times, one of them again: still three", len(many("done")) == 3, many("done"))
P.sketch('sketch new\nsketch box "Model" 400,300 600,360\nsketch write "small and fast" at 500,450 size 18'); P.sketch('sketch change "Model" at 500,450'); P.sketch('sketch write "small and fast" at 500,450 size 18')
check("words that a box was moved onto, written again: there once", len(many("small and fast")) == 1, many("small and fast"))
P.sketch('sketch new\nsketch box "Server" 200,140 600,540\nsketch box "Speed" 220,390 380,450\nsketch box "Screen" 220,170 380,230\nsketch arrow "Speed" to "Screen"'); P.sketch('sketch box "Mouse" 210,214 370,274'); b = at()
check("a box meant in a frame stays in it", b["Mouse"][0] >= 200 and b["Mouse"][0] + b["Mouse"][2] <= 600 and b["Mouse"][1] >= 140 and apart(b["Mouse"], b["Screen"]), b)
rings = lambda: {t: figures(P.drawn()).count(t) for t in set(figures(P.drawn()))}
FIVES = '"60" "5" "10" "15" "20" "25" "30" "35" "40" "45" "50" "55"'; ROMAN = '"XII" "I" "II" "III" "IV" "V" "VI" "VII" "VIII" "IX" "X" "XI"'
P.sketch('sketch new\nsketch clock 512,386 radius 150'); P.sketch(f"sketch ring 512,386 radius 175 {FIVES}"); check("the minutes outside the hours are a second ring", len(figures(P.drawn())) == 24, rings())
P.sketch('sketch new\nsketch clock 512,386 radius 150'); P.sketch('sketch ring 512,386 radius 80 ' + " ".join(f'"{n}"' for n in [24, *range(13, 24)])); check("... and so are 13 to 24 inside", len(figures(P.drawn())) == 24, rings())
P.sketch(f'sketch new\nsketch circle 512,386 radius 150\nsketch ring 512,386 radius 118 {ROUND}'); P.sketch(f"sketch ring 512,386 radius 118 {ROMAN}"); check("Roman numbers at the same radius take the place of the others", len(figures(P.drawn())) == 12 and "XII" in rings() and "12" not in rings(), rings())
P.sketch(f'sketch new\nsketch clock 512,386 radius 150\nsketch ring 512,386 radius 125 {ROUND}'); P.sketch('sketch ring 512,386 radius 125 "12" "3" "6" "9"'); check("... and four the place of twelve", sorted(figures(P.drawn())) == ["12", "3", "6", "9"], rings())
P.sketch(f'sketch new\nsketch ring 512,386 radius 125 {ROUND}'); P.sketch("sketch clock 512,386 radius 150"); check("the ring first, then the whole clock: every number once", len(figures(P.drawn())) == 12, rings())
P.sketch('sketch new\nsketch clock 512,386 radius 150'); P.sketch('sketch ring 512,386 radius 180 ' + " ".join(f'"{n}"' for n in range(0, 360, 30))); P.sketch(f"sketch ring 512,386 radius 120 {ROUND}")
check("a ring goes or stays as a whole", {"0", "90", "120", "330"} <= {i.get("text") for i in P.drawn()} and sum(i.get("text") == "3" for i in P.drawn()) == 1, [i.get("text") for i in P.drawn() if i["kind"] == "text"])
marks = lambda: len([i for i in P.drawn() if P._MANY["ticks"](i)])
P.sketch('sketch new\nsketch clock 512,386 radius 150'); P.sketch("sketch ticks 512,386 radius 145 60"); check("the minute marks once more, a little smaller: only once there", marks() == 60, marks()); P.sketch("sketch ticks 512,386 radius 150 12"); check("... and twelve marks take none of the sixty", marks() == 72, marks())
P.do("clear"); P.do(f"ring 512,386 radius 125 {ROUND}"); P.do("clock 512,386 radius 150"); P.do("ticks 512,386 radius 145 60"); check("... on the screen the same", len(figures(P.items())) == 12 and len([i for i in P.items() if P._MANY["ticks"](i)]) == 60, len(figures(P.items()))); P.do("clear")
def on_the_marks():
    parts, clash = P.drawn(), []
    for t in [i for i in parts if P._MANY["numbers"](i)]:
        x, y, w, h = P._extent(t); clash += [t["text"] for i in parts if P._MANY["ticks"](i) and P._through(*i["points"], (x, y, w, h), 0)]
    return clash
DIAL = " ".join(f'"{n or 12}"' for n in range(12))
P.sketch("sketch new\nsketch clock 512,386 radius 170"); check("a whole clock: its numbers stand inside its marks", on_the_marks() == [], on_the_marks())
P.sketch(f"sketch erase numbers\nsketch ring 512,386 radius 140 {DIAL} size 24"); check("... numbers aimed at the marks do too", on_the_marks() == [] and sum(P._MANY["numbers"](i) for i in P.drawn()) == 12, on_the_marks())
P.sketch("sketch change numbers size 44"); check("... and when they get much bigger", on_the_marks() == [], on_the_marks())
P.sketch('sketch erase ticks\nsketch ticks 512,386 radius 165 60 long 30'); check("... and when the marks get longer", on_the_marks() == [], on_the_marks())
was = [(i["text"], round(i["x"]), round(i["y"])) for i in P.drawn() if P._MANY["numbers"](i)]; P.sketch("sketch change minute hand thicker"); check("... another part is changed: they stay", was == [(i["text"], round(i["x"]), round(i["y"])) for i in P.drawn() if P._MANY["numbers"](i)])
P.sketch(f"sketch new\nsketch clock 512,386 radius 100 without numbers\nsketch ring 512,386 radius 130 {DIAL}"); r = [i for i in P.drawn() if i["id"] == "rim"][0]; out = [math.dist((i["x"], i["y"]), (r["x"], r["y"])) for i in P.drawn() if P._MANY["numbers"](i)]; check("... outside the rim they are meant to be", min(out) > r["r"], (min(out), r["r"]))
P.do("clear"); P.do("hand 250,350 length 80 second color red"); P.do("hand 272,350 length 80 second color red"); hands = [i for i in P.items() if i["kind"] == "hand"]; check("a hand put in the right place takes the place of the one beside the middle", len(hands) == 1 and math.dist(hands[0]["points"][0], P._point("272,350")) < 1, hands)
P.do("hand 600,350 length 80 second color red"); P.do("change hands color blue"); hands = [i for i in P.items() if i["kind"] == "hand"]; check("“the hands” are those of every clock", len(hands) == 2 and {i["color"] for i in hands} == {P.COLORS["blue"]}, hands)
P.do("erase hands"); check("... to erase as well", not [i for i in P.items() if i["kind"] == "hand"], P.items()); P.do("clear")
P.sketch(f"sketch new\nsketch clock 512,386 radius 170 without numbers without ticks\nsketch ticks 512,386 radius 120\nsketch ring 512,386 radius 148 {DIAL} size 14"); r = [i for i in P.drawn() if i["id"] == "rim"][0]; out = [math.dist((i["x"], i["y"]), (r["x"], r["y"])) / r["r"] for i in P.drawn() if P._MANY["numbers"](i)]; check("... between the marks and the rim, all of them: meant so", min(out) > .85 and on_the_marks() == [], (min(out), on_the_marks()))
P.sketch(f"sketch new\nsketch clock 512,330 radius 215 without numbers\nsketch ring 512,330 radius 215 {DIAL} size 14"); r = [i for i in P.drawn() if i["id"] == "rim"][0]; out = [math.dist((i["x"], i["y"]), (r["x"], r["y"])) / r["r"] for i in P.drawn() if P._MANY["numbers"](i)]; check("... numbers aimed at the rim of a large clock go inside the marks", max(out) < .86 and on_the_marks() == [], (max(out), on_the_marks()))
P.sketch('sketch new\nsketch box "Hall" 100,200 500,240\nsketch box "Kitchen" 100,100 230,200\nsketch box "Bath" 230,100 370,200'); at = {i["text"]: P._extent(i) for i in P.drawn() if i["kind"] == "box"}; check("the room in the middle of a plan stays where it is", abs(at["Bath"][1] - at["Kitchen"][1]) < 3 and abs(at["Bath"][0] - at["Kitchen"][0] - at["Kitchen"][2]) < 3, at)
P.sketch('sketch new\nsketch box "A" 400,200 560,260\nsketch box "B" 400,270 560,330\nsketch box "Filter" 400,235 560,295'); at = {i["text"]: P._extent(i) for i in P.drawn() if i["kind"] == "box"}; f = at["Filter"]; check("a box aimed over two neighbours lies on neither", all(f[0] >= o[0] + o[2] or o[0] >= f[0] + f[2] or f[1] >= o[1] + o[3] or o[1] >= f[1] + f[3] for o in (at["A"], at["B"])), at)

# "Add the minute ticks" on a clock with thick bars at the hours: they stay (they came out as thin lines, 2026-12-25)
bars = lambda now: sorted({(round(i["width"], 1), round(math.dist(*i["points"]))) for i in now if P._MANY["ticks"](i)})
P.sketch('sketch new\nsketch circle 512,324 160\nsketch ticks 512,324 radius 150 60 long 8 width 4'); had = bars(P.drawn())
P.sketch('sketch ticks 512,324 radius 150 60 long 4 width 1'); now = bars(P.drawn())
check("thin minute marks leave the bars of the hours thick and long", len(had) == 2 and now[-1] == had[-1] and now[0][0] < had[0][0] and now[0][1] < had[0][1] and len([i for i in P.drawn() if P._MANY["ticks"](i)]) == 60, (had, now))
q = [i["points"] for i in P.drawn() if P._MANY["ticks"](i)]; mid = [sum(p[0][k] for p in q) / 60 for k in (0, 1)]; check("... and they point at the middle", all(abs(math.dist(a, mid) - math.dist(b, mid) - math.dist(a, b)) < .5 for a, b in q), mid)
P.sketch('sketch change "ticks" thinner'); check("... thinner when they are asked for", bars(P.drawn())[-1][0] < had[-1][0], bars(P.drawn()))
P.sketch('sketch ticks 512,324 radius 150 60 long 12 width 6'); check("... bolder ones may come", bars(P.drawn())[-1][0] > had[-1][0], bars(P.drawn()))
P.sketch('sketch ticks 512,324 radius 150 60 alike width 1'); check("... all alike, when that is wanted", len(bars(P.drawn())) == 1, bars(P.drawn()))
P.sketch('sketch ticks 512,324 radius 150 60 long 8 width 4\nsketch erase ticks\nsketch ticks 512,324 radius 150 60 long 4 width 1'); check("... and thin ones after the old were erased", bars(P.drawn())[-1][0] < 3, bars(P.drawn()))
P.do("clear"); P.do("ticks 512,324 radius 150 60 long 8 width 4"); had = bars(P.items()); P.do("ticks 512,324 radius 150 60 long 4 width 1"); check("... with the pen the same", bars(P.items())[-1] == had[-1], (had, bars(P.items()))); P.do("clear")

shutil.rmtree(TEMP, ignore_errors=True)
print(f"\n{ok} ok, {fail} wrong")
sys.stdout.flush(); os._exit(bool(fail))
