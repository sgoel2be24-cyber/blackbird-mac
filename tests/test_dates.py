"""Dates and times in the fields a browser makes for them, and lists that go on beyond the edge of the screen (SkyBench, 2027-01-01: a date stayed
empty in two of four job forms, and "Master" took the "Doctorate" below it). Pretend fields, menus and keys: nothing here touches the screen."""
import importlib.util, os, sys, types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ["BLACKBIRD_PEN"] = "off"
sys.argv = ["blackbird.py"]
spec = importlib.util.spec_from_file_location("blackbird", str(ROOT / "blackbird.py"))
sd = importlib.util.module_from_spec(spec); spec.loader.exec_module(sd)
M = sd.MAC
right = wrong = 0


def check(name, ok, more=""):
    global right, wrong
    right += bool(ok); wrong += not ok
    print(("✓ " if ok else "✗ ") + name + ("" if ok else f"   {more}"), flush=True)


# ---- which date is meant
DAY, BOTH, TIME, ABROAD = ["month", "day", "year"], ["month", "day", "year", "hour", "minute", "half"], ["hour", "minute", "half"], ["day", "month", "year"]
def meant(text, kinds):
    d = M.date_meant(text, kinds)
    return None if d is None else tuple(d[k] for k in ("year", "month", "day", "hour", "minute") if k in d)
for text, kinds, want in (("2027-05-14", DAY, (2027, 5, 14)), ("05/14/2027", DAY, (2027, 5, 14)), ("14/05/2027", DAY, (2027, 5, 14)), ("05/04/2027", DAY, (2027, 5, 4)), ("05/04/2027", ABROAD, (2027, 4, 5)),
                          ("14.05.2027", ABROAD, (2027, 5, 14)), ("14 May 2027", DAY, (2027, 5, 14)), ("Friday, May 14th 2027", DAY, (2027, 5, 14)), ("14th of May, 2027", DAY, (2027, 5, 14)), ("Sept 3 2027", DAY, (2027, 9, 3)),
                          ("05142027", DAY, (2027, 5, 14)), ("20270514", DAY, (2027, 5, 14)), ("14052027", ABROAD, (2027, 5, 14)), ("29 February 2028", DAY, (2028, 2, 29)), ("29 February 2027", DAY, None),
                          ("2027-05-14 17:30", BOTH, (2027, 5, 14, 17, 30)), ("2027-05-14T17:30", BOTH, (2027, 5, 14, 17, 30)), ("May 14 2027 at 5:30 PM", BOTH, (2027, 5, 14, 17, 30)), ("7am", TIME, (7, 0)), ("12 am", TIME, (0, 0)),
                          ("noon", TIME, (12, 0)), ("0730", TIME, (7, 30)), ("25:10", TIME, None), ("13 pm", TIME, None), ("2027-05", ["month", "year"], (2027, 5)), ("May 2027", ["month", "year"], (2027, 5)),
                          ("hello", DAY, None), ("Room 2027-05-14", DAY, None), ("2027", DAY, None), ("10.5", DAY, None), ("", DAY, None)):
    check(f"{text!r} in {'-'.join(k[0] for k in kinds)}: {want}", meant(text, kinds) == want, meant(text, kinds))


# ---- a field of parts, as Safari and Chrome make them
class El:
    def __init__(self, role, *kids, **d):
        self.d = {"AXRole": role, "AXChildren": list(kids), **d}
        for k in kids: k.d["AXParent"] = self


class Field:
    """Keys go to the part that has the keyboard. Chrome goes on to the next one when a part is full, Safari stays; both begin a part anew when it is given the keyboard."""
    NAMES = {"safari": {"month": "month", "day": "day", "year": "year", "hour": "hour", "minute": "minutes", "half": ""},
             "chrome": {"month": "Month Start", "day": "Day Start", "year": "Year Start", "hour": "Hours Start", "minute": "Minutes Start", "half": "AM/PM Start"}}
    def __init__(self, browser, kinds, name="Start", deaf=(), half_by_letter=True, **holds):
        self.browser, self.kinds, self.deaf, self.letter, self.typed, self.keys, self.fresh = browser, kinds, deaf, half_by_letter, "", [], True
        self.parts = [El("AXIncrementor", AXTitle=self.NAMES[browser][k], AXFocused=False) for k in kinds]
        for k, p in zip(kinds, self.parts): self.put(p, k, holds.get(k))
        role = "AXDateTimeArea" if browser == "safari" else "AXDateField" if "day" in kinds else "AXTimeField"
        self.el = El(role, El("AXGroup", *self.parts), El("AXPopUpButton", AXTitle="Show date picker"), AXTitle=name, AXValue="1999-01-01" if browser == "chrome" else 5.0)
    def put(self, p, kind, v):
        if kind == "half":
            p.d.update(AXValue={None: -1.0, "a": 0.0, "p": 1.0}[v] if self.browser == "safari" else {None: 0.0, "a": 1.0, "p": 2.0}[v],
                       AXValueDescription={None: "PM" if self.browser == "safari" else "0", "a": "AM", "p": "PM"}[v])
        else:
            p.d.update(AXValue=float(v or 0), AXValueDescription="0" if v is None or self.browser == "safari" and not v else f"{v:02d}")
    def focus(self, part):
        for p in self.parts: p.d["AXFocused"] = p is part
        self.typed = ""
    def press(self, keys):
        self.keys.append("+".join(keys)); key = keys[-1]
        n = next((n for n, p in enumerate(self.parts) if p.d["AXFocused"]), None)
        if n is None or len(keys) > 1: return
        p, kind = self.parts[n], self.kinds[n]
        if kind in self.deaf: return
        if kind == "half":
            if key == "up": self.put(p, kind, "a" if p.d["AXValueDescription"] == "PM" and p.d["AXValue"] > 0 else "p")
            elif key in "ap" and self.letter: self.put(p, kind, key)
        elif key.isdigit():
            self.typed += key; self.put(p, kind, int(self.typed) or None if kind in ("month", "day", "year") else int(self.typed))
            if self.browser == "chrome" and len(self.typed) == (4 if kind == "year" else 2) and n + 1 < len(self.parts): self.focus(self.parts[n + 1])


now, clicks = {}, []
def get(e, name): return (next((p for p in now["field"].parts if p.d["AXFocused"]), now["field"].el) if now.get("field") else now.get("focus")) if e == "app" and name == "AXFocusedUIElement" else None if e is None or e == "app" else e.d.get(name)
def told(e, name, value):
    if name == "AXFocused" and now.get("field"): now["field"].focus(e)
    return 0
M.get, M.many, M.children, M.frame = get, lambda e, names: [get(e, n) for n in names], lambda e: e.d.get("AXChildren", []), lambda e: e.d.get("box", (0, 0, 20, 20))
M.app_element, M.AXUIElementSetAttributeValue, M.keys_arrived = lambda pid: "app", told, lambda *a: None
typed = []
hands = types.SimpleNamespace(press_keys=lambda k: now["field"].press(k) if now.get("field") else typed.append("+".join(k)), click=lambda *a: clicks.append(a), type_text=lambda t: typed.append(t))
type(sd.D).actuator = property(lambda self: hands)


def fill(field, text):
    now["field"] = field; typed.clear(); clicks.clear()
    try: M.fill_date(field.el, text); told = ""
    except LookupError as exc: told = str(exc)
    return M.date_shown(field.el), told


for browser in ("safari", "chrome"):
    got = fill(Field(browser, DAY), "2027-05-14"); check(f"{browser}: an empty date is filled, without a click", got == ("2027-05-14", "") and not clicks, (got, clicks))
    got = fill(Field(browser, ABROAD), "14 May 2027"); check("... with the day first", got == ("2027-05-14", ""), got)
    f = Field(browser, DAY, month=5, day=4, year=2027); got = fill(f, "2027-05-14"); check("... what stands there already is not typed again", got == ("2027-05-14", "") and f.keys == ["1", "4"], (got, f.keys))
    got = fill(Field(browser, BOTH), "2027-06-01 17:45"); check("... a date with its time", got == ("2027-06-01 17:45", ""), got)
    got = fill(Field(browser, TIME), "12:30 am"); check("... half past midnight", got == ("00:30", ""), got)
    got = fill(Field(browser, TIME, hour=7, minute=30, half="p"), "7:00 am"); check("... from the evening to the morning, on the hour", got == ("07:00", ""), got)
    got = fill(Field(browser, TIME, hour=7, minute=30, half="p", half_by_letter=False), "7:30 am"); check("... a page that does not take the letter: with the arrow", got == ("07:30", ""), got)
    got = fill(Field(browser, ["hour", "minute"]), "00:05"); check("... a clock of 24 hours, just after midnight", not got[1], got)
    got = fill(Field(browser, DAY, deaf=("day",)), "2027-05-14"); check("... a part that takes nothing: it is said, and what is missing", "did not take" in got[1] and "no day" in got[1], got)
    got = fill(Field(browser, BOTH), "2027-06-01"); check("... the time is still missing: it is said", got[0].startswith("not complete") and "Give all of it at once: 2027-05-14 17:30" in got[1], got)
    f = Field(browser, DAY); got = fill(f, "soon"); check("... no date at all: nothing is typed", got[0] == "" and not f.keys and "nothing was typed" in got[1], (got, f.keys))
    got = fill(Field(browser, ["month", "year"]), "May 2027"); check("... a month", got == ("2027-05", ""), got)
check("an empty one shows nothing, though Safari says it is today", M.date_shown(Field("safari", DAY).el) == "" == M.date_shown(Field("safari", BOTH).el) == M.date_shown(Field("chrome", BOTH).el))
check("one that lacks a part says which", M.date_shown(Field("safari", DAY, month=5, year=2027).el) == "not complete: no day")

# ---- typing into it, and what is no date field
now["field"] = f = Field("safari", DAY); f.focus(f.parts[0])
check("the keyboard is in a date field", M.date_at_keyboard() is f.el and not M.number_there("05142027"))
sd.MAC.in_text_field = lambda: True; sd.MAC.remember_switch = lambda *a: None
run = lambda text: sd.run_step(sd._type(text), sd.Run(), False)
run("05/14/2027"); check("typed into it after a click: every part is filled", M.date_shown(f.el) == "2027-05-14", M.date_shown(f.el))
run("07"); check("... two figures are typed as they are, by somebody who goes through the parts", typed == ["07"] and M.date_shown(f.el) == "2027-05-14", typed)
now["field"] = None; now["focus"] = El("AXTextField", AXValue=""); typed.clear(); run("2027-05-14"); check("a date in a plain field is typed as it is", typed == ["2027-05-14"] and M.date_at_keyboard() is None, typed)

# ---- by its name, its number, or its place
a, b, c = Field("safari", DAY, "Earliest start date"), Field("safari", DAY, "Date of birth"), Field("safari", TIME, "Start")
seen = [("Earliest start date", (10, 10, 200, 40), a.el), ("Date of birth", (10, 60, 200, 40), b.el), ("Start", (10, 110, 200, 40), c.el)]
sd.D.snapshot = lambda *k, **m: types.SimpleNamespace(elements=[]); sd.D.seen.dates = seen
sd.known_look = lambda: {4: ("textbox", "Date of birth", (11, 60, 200, 40)), 5: ("textbox", "Scale", (10, 400, 60, 20))}; M.S["known_look"] = sd.known_look
check("found by name, the same before one that only holds it", [M.date_field(n) for n in ("earliest start date", "Start", "birth", "#4", "Scale", "#5", "#9")] == [a.el, c.el, b.el, b.el, None, None, None])
numbers, was = [], M.set_number; M.set_number = lambda name, number, **k: numbers.append((name, number))
def does(text):
    steps = sd.act_steps(text)
    if not steps: return "unknown"
    try: steps[0].run(); return ""
    except LookupError as exc: return str(exc)
now["field"] = a; check("set … to a date", does('set "Earliest start date" to 2027-05-14') == "" and M.date_shown(a.el) == "2027-05-14", M.date_shown(a.el))
now["field"] = b; check("set #4 to a date in words", does('set #4 to "4 March 1990"') == "" and M.date_shown(b.el) == "1990-03-04", M.date_shown(b.el))
now["field"] = a; told_ = does('set "Earliest start date" to 2027-02-30'); check("30 February: there is none, and the old date stays", "is none" in told_ and M.date_shown(a.el) == "2027-05-14", told_)
check("a number goes where it went before", [does(t) for t in ('set "Scale" to 120', 'set "Opacity" to 50%', 'set "Playhead time" to 15:50', "set #5 to 7")] == [""] * 4 and numbers == [("Scale", "120"), ("Opacity", "50"), ("Playhead time", "15:50"), ("Scale", "7")], numbers)
check("words are no value to set", sd.act_steps('set "Name" to Anna') in (None, []) and "no field for a date" in does('set "Name" to 2027-05-14'))
M.set_number = was
field = lambda **k: types.SimpleNamespace(**{"name": "Start", "role": "textbox", "value": "", "description": "date", "focused": False, "enabled": True, "checked": None, "selected": None, "visible": True, "box": (100, 100, 300, 40), "center": (250, 120), **k})
check("Claude reads that it is a date, and that it is empty", [sd._look_line(3, field()), sd._look_line(3, field(value="17:30", description="time")), sd._look_line(3, field(description=""))] == ['#3 date "Start" (empty)', '#3 time "Start" = "17:30"', '#3 textbox "Start"'],
      sd._look_line(3, field()))

# ---- lists: the item is pressed by itself, also beyond the edge of the screen
def listing(options, shown=None, presses=True, off=()):
    here = {"open": False, "pressed": [], "clicks": 0, "keys": []}
    button = El("AXPopUpButton", AXValue=options[0]); items = [El("AXMenuItem", AXTitle=o, AXEnabled=o not in off, box=(100.0, 805.0 + 27 * n, 300.0, 27.0)) for n, o in enumerate(options)]
    El("AXMenu", *items); high = 27.0 * (shown or len(items)) + 10
    def click(x, y, *a):
        here["clicks"] += 1
        if here["open"]:  # cut off at the edge, it moves on under the pointer: the one below is taken
            n = int((y - 805) // 27); button.d["AXValue"] = options[min(n + (shown is not None and n == shown - 1), len(options) - 1)]
        here["open"] = not here["open"]
    def press(e):
        here["pressed"].append(e.d["AXTitle"])
        if presses: button.d["AXValue"] = e.d["AXTitle"]; here["open"] = False
        return presses
    M._menu_windows = lambda pid: {9: (100.0, 800.0, 300.0, high)} if here["open"] else {}
    M.menu_open, M.press = lambda pid: here["open"], press
    M.at_point = lambda pid, x, y: next((i for i in items[:shown] if i.d["box"][1] <= y < i.d["box"][1] + 27), None) if here["open"] else button
    now.update(field=None, focus=button); hands.click = click; hands.press_keys = lambda k: (here["keys"].append("+".join(k)), here.update(open=False))
    return here, button
sd.D.seen.dates = []; M.target = lambda: types.SimpleNamespace(pid=7, app="Safari", title="Form", box=(0, 0, 900, 950), id=1); sd.find_spot = M.S["find_spot"] = lambda where, *a, **k: sd.Spot(200, 790, where, "combobox", (100, 780, 300, 20))
def choosing(item, *a, **k):
    here, button = listing(*a, **k); typed.clear()
    try: M.choose(item, "Education"); told = ""
    except LookupError as exc: told = str(exc)
    return button.d["AXValue"], told, here
DEGREES = ["Choose one", "High school", "Bachelor's degree", "Master's degree", "Doctorate"]
got = choosing("Master", DEGREES, shown=4); check("cut off by the edge of the screen: the one that is meant, not the one below", got[:2] == ("Master's degree", "") and got[2]["clicks"] == 1 and not typed, got)
got = choosing("Doctorate", DEGREES, shown=4); check("... and one that does not show at all", got[:2] == ("Doctorate", "") and not typed, got)
got = choosing("1985", [str(y) for y in range(2030, 1930, -1)], shown=25); check("a year far down in a long list", got[:2] == ("1985", ""), got)
got = choosing("1885", [str(y) for y in range(2030, 1930, -1)], shown=25); check("... one it does not have: it is closed and said", got[0] == "2030" and "has no '1885'" in got[1] and got[2]["keys"] == ["esc"], got)
got = choosing("Doctorate", DEGREES, off=("Doctorate",)); check("... one that is greyed out", got[0] == "Choose one" and "greyed out" in got[1], got)
got = choosing("High school", DEGREES, presses=False); check("a page that does not let it be pressed: with a click", got[0] == "High school" and not got[1] and got[2]["clicks"] == 2, got)
got = choosing("Male", ["Female", "Male", "Other"]); check("“Male” is not taken for chosen because “Female” is", got[:2] == ("Male", "") and got[2]["pressed"] == ["Male"], got)
now["field"] = d = Field("safari", DAY); sd.D.seen.dates = [("Start", (100, 780, 300, 20), d.el)]; hands.press_keys = lambda k: d.press(k); M.choose("14 May 2027", "Start"); check("choose, in a date field: the date is filled", M.date_shown(d.el) == "2027-05-14", M.date_shown(d.el))

# ---- marks round the name of what is to be clicked
real = importlib.util.spec_from_file_location("blackbird2", str(ROOT / "blackbird.py")); two = importlib.util.module_from_spec(real); real.loader.exec_module(two)
asked = []; two.D.target = lambda: types.SimpleNamespace(app="Safari", title="Form", pid=7, id=1, box=(0, 0, 900, 900)); two.D.snapshot = lambda *a, **k: types.SimpleNamespace(elements=[], note="")
two._best_match = lambda d, e, **k: asked.append(d) or two.Spot(1, 1, d)
for said in ('"Application"', "“Save” button", "'Next'", "Save", "Don't Save", "the 'big' one"): two.find_spot(said)
check("click \"Application\": the marks are not looked for", asked == ["Application", "Save button", "Next", "Save", "Don't Save", "the 'big' one"], asked)

print(f"\n{right} right, {wrong} wrong")
sys.stdout.flush()
os._exit(wrong > 0)
