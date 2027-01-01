"""blackbird-page.py: what a web page holds beyond its visible part, and how it is reached. The page is made up here, once the way Safari tells it
(every place is real) and once the way Chrome does (cut off at the edge of the view). Nothing on your screen."""
import importlib.util, json, os, re, sys, tempfile, threading, time, types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ["BLACKBIRD_PEN"] = "off"
sys.argv = ["blackbird.py"]
spec = importlib.util.spec_from_file_location("blackbird", str(ROOT / "blackbird.py"))
sd = importlib.util.module_from_spec(spec); spec.loader.exec_module(sd)
from localdive.a11y.types import Element

sd.LIVE_DIR = Path(tempfile.mkdtemp(prefix="skp", dir="/tmp")); sd.LOOK_FILE = sd.LIVE_DIR / "look.json"
sd.may_control = lambda: True
P, ok, fail = sd.PAGE, 0, 0


def check(name, cond, more=""):
    global ok, fail
    ok += bool(cond); fail += (not cond)
    print(("✓ " if cond else "✗ ") + name + (f"   {more}" if more != "" and not cond else ""))


# ---------------------------------------------------------------- a page of 600 points, 400 of them in view at a time
ROLES = {"AXTextField": "textbox", "AXTextArea": "textbox", "AXRadioButton": "radio", "AXCheckBox": "checkbox", "AXPopUpButton": "combobox", "AXButton": "button", "AXLink": "link", "AXStaticText": "text",
         "AXDateField": "textbox", "AXHeading": "text"}
VIEW = (0, 100, 800, 400)


class Node:
    def __init__(self, role, name, y, x=20, w=200, h=30, value=None, kind="", url="", stuck=False):
        self.role, self.name, self.y, self.x, self.w, self.h, self.value, self.kind, self.url, self.stuck, self.parent = role, name, y, x, w, h, value, kind, url, stuck, None


class Page:
    role, name, parent, kind = "AXWebArea", "", None, ""
    def __init__(self, nodes, chrome): self.nodes, self.chrome, self.down, self.moves = nodes, chrome, 0, 0
    def place(self, n):
        if n is self: return VIEW
        y, h = VIEW[1] + n.y - self.down, n.h
        if self.chrome:
            top, end = min(max(y, VIEW[1]), VIEW[1] + VIEW[3]), min(max(y + h, VIEW[1]), VIEW[1] + VIEW[3])
            y, h = top, end - top
        return (n.x, y, n.w, h)


page = None
def attribute(n, name, _):
    return 0, {"AXRole": n.role, "AXTitle": n.name, "AXValue": n.name if n.role in ("AXStaticText",) else n.value if n is not page else None, "AXURL": getattr(n, "url", ""), "AXParent": n.parent,
               "AXPosition": page.place(n), "AXSize": page.place(n)}.get(name)
def several(n, names, *_): return 0, [attribute(n, x, None)[1] if x != "AXSubrole" else n.kind for x in names]
asked = []
def find(p, _, q, __):
    asked.append(q); key, text = q["AXSearchKey"], q.get("AXSearchText", "").lower()
    fits = {"AXControlSearchKey": lambda n: n.role not in ("AXStaticText", "AXLink", "AXHeading"), "AXStaticTextSearchKey": lambda n: n.role == "AXStaticText", "AXHeadingSearchKey": lambda n: n.role == "AXHeading",
            "AXAnyTypeSearchKey": lambda n: True}[key]
    nodes = [n for n in p.nodes if fits(n) and text in n.name.lower()]
    if (start := q.get("AXStartElement")) is not None:
        at = p.nodes.index(start); nodes = [n for n in nodes if p.nodes.index(n) < at][::-1] if q["AXDirection"] == "AXDirectionPrevious" else [n for n in nodes if p.nodes.index(n) > at]
    return 0, nodes[:q["AXResultsLimit"]]
def perform(n, what):
    if what == "AXScrollToVisible" and not n.stuck:
        page.moves += 1; page.down = max(0, n.y - 200)
    return 0
P.AXUIElementCopyAttributeValue, P.AXUIElementCopyMultipleAttributeValues, P.AXUIElementCopyParameterizedAttributeValue, P.AXUIElementPerformAction = attribute, several, find, perform
P._box = lambda at, size: at


def element(n, number, box, view):
    seen = min(box[1] + box[3], view[1] + view[3]) - max(box[1], view[1])
    return Element(id=number, role=ROLES[n.role], name=n.name, value=n.value if n.role != "AXStaticText" else None, box=box, visible=seen >= 4)


front = types.SimpleNamespace(app="Safari", title="Form", pid=7, id=1, bundle="", box=(0, 0, 800, 500), focused=True)
real, looks, hands = sd.D, [], []
class Desk:
    def __init__(self):
        self.seen, self.page, self.last_look, self.last_look_t, self.last_look_pid, self.last_input_t, self.last_shot, self._read_lock = threading.local(), None, {}, 0.0, 0, 0.0, None, threading.Lock()
        self.reader = types.SimpleNamespace(_element=element)
    actuator = types.SimpleNamespace(press_keys=lambda keys: None, click=lambda *a: hands.append(a), type_text=lambda t: None, scroll=lambda *a: None)
    def __getattr__(self, name): return getattr(real, name)
    def target(self): return front
    def snapshot(self, *a, **k):
        looks.append(1); out = []
        if page is not None:
            for i, n in enumerate(page.nodes):
                e = element(n, i, page.place(n), VIEW)
                if e.visible: out.append(e)
            self.seen.page = self.page = ((front.id, front.box), page, VIEW)
        else: self.seen.page = self.page = None
        return types.SimpleNamespace(elements=out, note="", window=front.title, app=front.app)
waited = []
sd.MAC.close_panel, sd.MAC.keys_arrived, sd.read_spot = lambda: False, lambda *a: waited.append(1), lambda *a, **k: None
sd.LIVE.quiet, sd.LIVE.changed_since = lambda *a: True, lambda pid, t: sd.D.last_input_t > t


def form(chrome):
    T = lambda s, y: Node("AXStaticText", s, y)
    F = lambda s, y, **k: Node("AXTextField", s, y, **k)
    R = lambda s, y, x: Node("AXRadioButton", s, y, x=x, w=14, h=14)
    return Page([Node("AXHeading", "Trip request", 0), F("Search", 30, kind="AXSearchField"), T("First name", 60), F("First name", 80, value="Nora"), T("Do you need a visa?", 120), R("Yes", 140, 20), T("Yes", 140), R("No", 140, 90), T("No", 140),
                 Node("AXLink", "Read more", 180, url="a"), F("Hotel", 220), Node("AXLink", "Read more", 260, url="b"), T("Do you eat meat?", 500), R("Yes", 520, 20), T("Yes", 520), R("No", 520, 90), T("No", 520),
                 Node("AXCheckBox", "Send me the plan", 560, w=14, h=14), Node("AXPopUpButton", "Seat", 600, value="Choose"), T("A long text about nothing", 700), Node("AXButton", "Save trip", 900), Node("AXButton", "Cancel trip", 900, x=300),
                 Node("AXButton", "Share", 1200), Node("AXButton", "Like", 1240), Node("AXButton", "Follow", 1280), Node("AXButton", "Report", 1300),
                 Node("AXHeading", "Reviews", 1400), T("What guests say", 1440), F("", 1500, x=-900), Node("AXButton", "", 1520, w=1), Node("AXLink", "Privacy policy", 1600, url="p"), Node("AXLink", "Contact", 1600, x=300, url="c"), Node("AXLink", "Contact", 1700, url="c")], chrome)


def told(): text, ids = sd._look(sd.D.snapshot(), far=True); sd.publish_look(ids); return text, ids
def number(ids, name, k=0, role=None): return [n for n, e in ids.items() if e.name == name and e.role != "text" and role in (None, e.role)][k]
def at(spot): return next((n for n in page.nodes if n.role not in ("AXStaticText", "AXHeading") and (b := page.place(n))[3] >= 10 and b[0] <= spot.x <= b[0] + b[2] and b[1] <= spot.y <= b[1] + b[3]), None)
def reach(what, **k):
    try: return at(sd.find_spot(what, **k))
    except LookupError as exc: return str(exc)


for chrome in (False, True):
    by = "Chrome" if chrome else "Safari"
    sd.D = Desk(); page = form(chrome); N = page.nodes
    text, ids = told(); above, _, below = text.partition(P.HEADING)
    check(f"{by}: what is in view is listed as before", '"First name" = "Nora"' in above and '"Hotel"' in above and '"Seat"' not in above, above)
    check(f"{by}: below it the fields further down", all(f'"{w}"' in below for w in ("Send me the plan", "Seat", "Save trip", "Cancel trip", "Share")), below)
    check(f"{by}: with the question before a Yes and a No, once", below.count("(Do you eat meat?)") == 1 and below.index("(Do you eat meat?)") < below.index('radio "Yes"') < below.index('radio "No"'), below)
    check(f"{by}: no question before what names itself", "(No)" not in below and "(Yes)" not in below and "(Send me the plan)" not in below, below)
    check(f"{by}: not the buttons far from any field, nor links, nor what waits beside the page", not any(w in below for w in ("Report", "Follow", "Privacy", "link", "#-")) and below.count("textbox") == 0, below)
    check(f"{by}: what is in view is not said twice", "Hotel" not in below and "First name" not in below and "Search" not in below, below)
    check(f"{by}: every number once", len(re.findall(r"^#(\d+)", text, re.M)) == len(set(re.findall(r"^#(\d+)", text, re.M))) == len(ids), text)

    meat, visa, save = number(ids, "No", 1), number(ids, "No", 0), number(ids, "Save trip")
    check(f"{by}: a No in view is clicked without moving the page", reach(f"#{visa}") is N[7] and page.moves == 0, page.moves)
    check(f"{by}: the No further down is brought into view, and it is that one", reach(f"#{meat}") is N[15] and page.moves == 1, page.moves)
    check(f"{by}: ... and then the first one again", reach(f"#{visa}") is N[7], page.down)
    check(f"{by}: the button at the end", reach(f"#{save}") is N[20], page.down)
    check(f"{by}: what was typed just before arrives first", waited, waited)
    was = {n: (e.role, e.name) for n, e in ids.items() if e.role != "text"}
    page.nodes[2:2] = [Node("AXStaticText", "Please give a date", 870)]; N = page.nodes
    new = sd.news()
    check(f"{by}: after the page has moved only what is new is news", "Please give a date" in new and "long text" not in new and "Save trip" not in new and "eat meat" not in new, new)
    now = sd.known_look()
    check(f"{by}: and every control keeps its number", all(now.get(n, ("", ""))[:2] == v for n, v in was.items() if v[0] != "link"), {n: (v, now.get(n)) for n, v in was.items() if now.get(n, ("", ""))[:2] != v})
    check(f"{by}: also the two No", reach(f"#{visa}") is N[8] and reach(f"#{meat}") is N[16], (reach(f"#{visa}"), reach(f"#{meat}")))
    sd.D.last_look, sd.D.last_look_t = {}, 0.0  # (as in the other process, which has only the file)
    check(f"{by}: another process finds them by the file", reach(f"#{meat}") is N[16] and reach(f"#{save}") is N[21])

    # by its name, for whoever speaks
    page = form(chrome); N = page.nodes; sd.D = Desk()
    check(f"{by}: a link at the foot of the page, by name", reach("privacy policy") is N[30] and page.moves == 1, page.moves)
    check(f"{by}: with a word for what it is", reach("the Save trip button") is N[20])
    check(f"{by}: the only one that begins so", reach("privacy") is N[30])
    check(f"{by}: the same link twice: the first", reach("contact") is N[31], reach("contact"))
    check(f"{by}: one of two with one name is not guessed", "could not find" in str(reach("No")) or reach("No") is not None)
    N[17].name = N[18].name = "Extra"; N[18].role = "AXCheckBox"; page.down = 0
    check(f"{by}: ... nor between two boxes", "could not find" in str(reach("extra")), reach("extra"))
    page.down = 0; moves = page.moves
    check(f"{by}: what is nowhere is said to be nowhere", "could not find" in str(reach("unicorn")) and page.moves == moves)
    N[20].stuck = True; page.down = 0
    t = time.monotonic(); got = reach("save trip"); check(f"{by}: what does not come into view is not clicked", "could not find" in str(got) and time.monotonic() - t < 4.5, got)
    N[20].stuck = False

    # a page that has changed since
    page = form(chrome); sd.D = Desk(); text, ids = told(); sd.D.last_input_t = time.time() + 1
    meat = number(ids, "No", 1); del page.nodes[7]
    check(f"{by}: a question gone since: it asks for a new look instead of guessing", "look again" in str(reach(f"#{meat}")), reach(f"#{meat}"))

    # links of the same name, after the page has moved
    T = lambda s, y: Node("AXLink", s, y)
    page = Page([T("One", 0), T("Read more", 40), T("Two", 200), T("Read more", 240), T("Three", 340), T("Read more", 380), T("Four", 440), T("Read more", 480), T("Five", 600)], chrome); sd.D = Desk()
    text, ids = told(); a, b = number(ids, "Read more", 0), number(ids, "Read more", 1); page.down = 200; sd.D.last_input_t = time.time() + 1
    check(f"{by}: the second “Read more” has moved up: still the second", reach(f"#{b}") is page.nodes[3], reach(f"#{b}"))
    check(f"{by}: the first has left the view: no other one is taken for it", "moved" in str(reach(f"#{a}")), reach(f"#{a}"))

    # an icon without a name is only where it was
    page = Page([Node("AXButton", "", 40, w=30), Node("AXButton", "", 90, w=30), Node("AXButton", "Go", 140)], chrome); sd.D = Desk(); text, ids = told(); icon = [n for n, e in ids.items() if not e.name][1]
    sd.D.last_input_t = time.time() + 1; check(f"{by}: an icon without a name, where it was", reach(f"#{icon}") is page.nodes[1])
    page.nodes[0:1] = []; page.nodes.append(Node("AXButton", "", 300, w=30))
    check(f"{by}: ... and not the one that is the second now", reach(f"#{icon}") is page.nodes[0], reach(f"#{icon}"))

    # no form
    page = Page([Node("AXTextField", "Search", 10, kind="AXSearchField"), Node("AXTextArea", "Add a comment", 900)] + [Node("AXButton", f"Reply {i}", 950 + 40 * i) for i in range(20)], chrome); sd.D = Desk()
    check(f"{by}: a page with one place to write is no form: nothing more is listed", P.HEADING not in told()[0], told()[0])
    page = Page([Node("AXCheckBox", "Select", 40 * i, w=14, h=14) for i in range(60)], chrome); sd.D = Desk()
    check(f"{by}: nor the box before each of sixty mails", P.HEADING not in told()[0], told()[0][-200:])
    page = Page([Node("AXTextField", f"Field {i}", 60 * i) for i in range(70)], chrome); sd.D = Desk(); text, _ = told()
    check(f"{by}: of a very long form the first forty, and that there is more", text.count("textbox") == 47 and text.endswith("… more further down"), (text.count("textbox"), text[-60:]))

    # scroll to
    page = form(chrome); sd.D = Desk(); P.scroll_to("reviews"); check(f"{by}: scroll to a heading", page.down == 1200, page.down)
    P.scroll_to("what guests say"); check(f"{by}: to a text", page.down == 1240, page.down)
    try: P.scroll_to("the moon"); got = ""
    except LookupError as exc: got = str(exc)
    check(f"{by}: to what is not there: said", "nowhere" in got and page.down == 1240, got)

# a date further down
page = Page([Node("AXTextField", "Name", 20), Node("AXTextField", "Town", 60), Node("AXDateField", "Day of travel", 900), Node("AXDateField", "Day of return", 960)], False); sd.D = Desk(); text, ids = told()
check("a date field further down is found by its number", getattr(sd.MAC.date_field(f"#{number(ids, 'Day of return')}"), "name", "") == "Day of return" and page.moves == 1)
check("and no other field is taken for a date", sd.MAC.date_field(f"#{number(ids, 'Town')}") is None)

# no page at all, or one that cannot be read
page = None; sd.D = Desk(); text, ids = told(); check("an app without a page: the list as ever", P.HEADING not in text and ids == {}, text)
n = len(looks); check("... and nothing is looked up a second time for it", P.by_name("images") is None and len(looks) == n)
page = form(False); sd.D = Desk(); keep = P.controls; P.controls = lambda *_: 1 / 0; err, sys.stderr = sys.stderr, open(os.devnull, "w")
text, ids = told(); P.controls, sys.stderr = keep, err
check("a page that cannot be searched: what shows is told all the same", '"First name"' in text and P.HEADING not in text, text)
old = {"t": time.time() + 5, "pid": 7, "title": "Form", "ids": {"3": ["button", "Go", [10, 10, 50, 20]]}}; sd.LOOK_FILE.write_text(json.dumps(old))
check("a list written by an older version is read", sd.known_look()[3][1] == "Go" and sd.known_keys() == {})

# the words for it
does = lambda said: " + ".join(s.label for s in sd.plan(sd.fix_heard(said)) or [])
for said, want in (("scroll to the reviews", "scroll to 'reviews'"), ("Scroll down to the comments section.", "scroll to 'comments'"), ('scroll to "Opening hours"', "scroll to 'opening hours'"), ("scroll down until you see the price", "scroll to 'price'")):
    check(f"“{said}” does: {want}", does(said) == want, does(said))
for said in ("scroll to the top", "scroll to the bottom", "scroll down to the end", "scroll to the next page", "scroll down", "scroll down a little"):
    check(f"“{said}” stays what it was", "scroll to" not in does(said), does(said))
front.app = "Notes"; check("outside a browser it goes to Claude", not does("scroll to the reviews"), does("scroll to the reviews")); front.app = "Safari"

print(f"\n{ok} right, {fail} wrong")
sys.exit(bool(fail))
