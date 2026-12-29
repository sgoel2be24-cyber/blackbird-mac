"""Offline tests: banners over buttons, prompts between two steps, cookie notices that come while typing.
A small pretend page stands in for macOS's accessibility tree; nothing on the real screen is touched."""
import importlib.util, json, sys, tempfile, time
from pathlib import Path
from types import SimpleNamespace as NS

sys.argv = ["blackbird.py"]
spec = importlib.util.spec_from_file_location("blackbird", str(Path(__file__).resolve().parent.parent / "blackbird.py"))
sd = importlib.util.module_from_spec(spec); sys.modules["blackbird"] = sd; spec.loader.exec_module(sd)
sd.may_control = lambda: True  # (whoever runs this may have no Accessibility permission)
mac = sd.MAC
sd.LIVE_DIR = Path(tempfile.mkdtemp()); sd.LOOK_FILE = sd.LIVE_DIR / "look.json"
good = bad = 0


def check(name, ok, detail=""):
    global good, bad
    good, bad = good + bool(ok), bad + (not ok)
    print(("  ✓ " if ok else "  ✗ ") + name + ("" if ok else f"   {str(detail)[:400]}"))


class Node:
    def __init__(self, role, box, title="", *children, sub=None, value=None, on=None, over=False):
        self.role, self.box, self.title, self.children, self.sub, self.value, self.on, self.over = role, box, title, list(children), sub, value, on, over
        self.parent = None
        for c in children: c.parent = self

    def add(self, child): child.parent = self; self.children.append(child)
    def gone(self): self.parent.children.remove(self)
    def all(self): return [self] + [n for c in self.children for n in c.all()]


def inside(b, x, y): return b[0] <= x <= b[0] + b[2] and b[1] <= y <= b[1] + b[3]


def hit(node, x, y):  # what is drawn last lies on top
    for c in reversed(node.children):
        if (found := hit(c, x, y)) is not None: return found
    return node if inside(node.box, x, y) else None


names = {"AXRole": "role", "AXSubrole": "sub", "AXTitle": "title", "AXValue": "value", "AXChildren": "children", "AXParent": "parent"}
mac.get = lambda e, n: PAGE.focus if n == "AXFocusedUIElement" else getattr(e, names.get(n, "none"), None) or None
mac.many = lambda e, ns: [mac.get(e, n) for n in ns]
mac.frame = lambda e: e.box if e.box[2] else None
mac.at_point = lambda pid, x, y: hit(PAGE.window, x, y)
mac.app_element = lambda pid: None
mac.view, mac.close_panel = lambda: None, lambda: False
ROLES = {"AXButton": "button", "AXTextField": "textbox", "AXStaticText": "text", "AXLink": "link", "AXRow": "listitem"}


class Page:
    """A window with a tree of nodes, a mouse and a keyboard."""
    def __init__(self, *children):
        self.window = Node("AXWindow", (0, 0, 800, 600), "Test", Node("AXWebArea", (0, 0, 800, 600), "", *children))
        self.area, self.focus, self.clicks, self.typed = self.window.children[0], None, [], []
        self.last_look, self.last_look_t, self.last_input_t, self.last_shot = {}, 0.0, 0.0, None
        self.front = NS(id=1, pid=1, app="Testing", title="Test", box=(0, 0, 800, 600), focused=True, launcher=False)
        self.windows, self.note, self.on_type = NS(windows=lambda: self.order, _marked=lambda: [(w, w.app == "Pill") for w in self.order]), "", None
        self.order = [self.front]
        self.actuator = NS(click=self.click, type_text=self.type_text, press_keys=lambda keys: None, cursor_speed=0)
        sd.LOOK_FILE.unlink(missing_ok=True)

    def target(self): return self.front
    def focus_target(self): pass

    def snapshot(self, **_):
        found = [NS(id=i, role=ROLES[n.role], name=n.title or n.value or "", value=n.value if n.role == "AXTextField" else None, box=n.box,
                    center=(n.box[0] + n.box[2] // 2, n.box[1] + n.box[3] // 2), visible=True, enabled=True, focused=n is self.focus, checked=False, selected=False)
                 for i, n in enumerate(self.window.all()) if n.role in ROLES]
        return NS(app="Testing", window="Test", note=self.note, elements=found)

    def click(self, x, y, button="left", double=False):
        n = hit(self.window, x, y)
        while n is not None and n.on is None and n.role not in ("AXButton", "AXTextField"): n = n.parent
        self.clicks.append(n.title if n is not None else "nothing")
        if n is None: return
        if n.role == "AXTextField": self.focus = n
        if n.on: n.on()

    def type_text(self, text):
        self.typed.append(text)
        if self.focus is not None and self.focus.role == "AXTextField": self.focus.value = (self.focus.value or "") + text
        if self.on_type: self.on_type()


def use(page):
    global PAGE
    PAGE = sd.D = page; mac.S["D"] = page
    return page


def shown(page): sd.publish_look(sd._look(page.snapshot(), 150)[1])


def num(page, name): return next(n for n, (_, k, _) in sd.known_look().items() if k == name)


print("what lies over a control")
button = lambda title, box, on=None: Node("AXButton", box, title, Node("AXStaticText", (box[0] + 5, box[1] + 5, box[2] - 10, box[3] - 10), "", value=title), on=on)
words = lambda text, box: Node("AXStaticText", box, "", value=text)
field = lambda title, box: Node("AXTextField", box, title)
APPLY = (100, 400, 100, 30)
def over(*on_top, target=None, name="Apply"):
    page = use(Page(target or button("Apply", APPLY), *on_top)); box = (target or page.area.children[0]).box
    return mac.cover(1, box[0] + box[2] / 2, box[1] + box[3] / 2, box, name)
banner = lambda: Node("AXGroup", (80, 390, 360, 50), "", words("Backup finished.", (90, 400, 200, 20)), button("Close", (400, 400, 30, 30)))
check("a button in the open", over() is None)
check("a banner with a button over it", over(banner()) == ("Backup finished.", ["Close"]), over(banner()))
check("... in a wrapper without a size", over(Node("AXGroup", (0, 0, 0, 0), "", banner())) is not None)
check("a banner beside it", over(Node("AXGroup", (300, 390, 100, 50), "", button("Close", (310, 400, 30, 30)))) is None)
check("a dialog over everything", over(Node("AXGroup", (0, 0, 800, 600), "Allow?", words("Allow notifications?", (300, 200, 200, 20)), sub="AXApplicationDialog")) == ("Allow notifications?", []))
check("a label drawn over its field", over(words("Email", (105, 405, 60, 20)), target=field("Email", APPLY), name="Email") is None)
check("a link stretched over a card", over(Node("AXLink", (50, 300, 400, 200), "Read more")) is None)
check("a button inside the row that is clicked", over(target=Node("AXRow", APPLY, "Row", button("More", (130, 402, 40, 26))), name="Row") is None)
page = use(Page(banner())); check("a control that is no longer there", mac.cover(1, 150, 415, (100, 400, 111, 38), "Apply") is None)

print("a banner over the button")
applied = []
def settings():
    page = Page(field("Title", (100, 100, 200, 30)), field("Count", (100, 200, 200, 30)), button("Apply", APPLY, lambda: applied.append(1)))
    strip = banner(); strip.children[1].on = strip.gone; page.area.add(strip); shown(use(page)); return page
page = settings()
got = sd.act([f"click #{num(page, 'Title')}", "type Lighthouse", f"click #{num(page, 'Count')}", "type 42", f"click #{num(page, 'Apply')}"], last=True)
check("the click on it is not reported as done", not got["ok"] and got["done"] == 4 and "covered by" in got["error"] and "Backup finished" in got["error"], got)
check("... nothing was clicked there, and the turn goes on", "turn_over" not in got and page.clicks == ["Title", "Count"] and not applied, (page.clicks, got))
check("... it says what the fields hold", '= "Lighthouse"' in got.get("on_screen_now", "") and '= "42"' in got["on_screen_now"], got)
got = sd.act(["click Close", f"click #{num(page, 'Apply')}"], last=True)
check("after closing it the same id works, and the turn ends", got["ok"] and applied == [1] and "turn_over" in got, got)
page = settings()
try: sd._click("Apply").run(); check("the instant path says so too", False)
except LookupError as exc: check("the instant path says so too", "covered by" in str(exc) and page.clicks == [], exc)

print("a prompt between two steps")
def dialog(page, text, *names, then=None):
    d = Node("AXGroup", (0, 0, 800, 600), "", words(text, (300, 250, 200, 20)), sub="AXApplicationDialog")
    for i, n in enumerate(names): d.add(button(n, (300 + 120 * i, 320, 100, 30), lambda n=n: (d.gone(), then and then(n))))
    page.area.add(d); return d
def wizard():
    page = Page(field("Workspace name", (100, 100, 200, 30))); page.area.add(button("Next", (100, 400, 100, 30), lambda: dialog(page, "Allow notifications?", "Don't allow", "Allow")))
    shown(use(page)); return page
page = wizard(); known = {k: num(page, k) for k in ("Workspace name", "Next")}
got = sd.act([f"click #{known['Workspace name']}", "type Harbor", f"click #{known['Next']}"])
check("the prompt is in the answer", got["ok"] and "Allow notifications?" in got.get("came_up", "") and "Don't allow" in got["came_up"], got)
check("... with its buttons to click by id", '"Don\'t allow"' in got.get("new_on_screen", "") and '"Next"' not in got["new_on_screen"], got)
check("... and the old ids stay", all(num(page, k) == n for k, n in known.items()), sd.known_look())
n = num(page, "Don't allow"); got = sd.act([f"click #{n}"])
check("its button works by the new id", got["ok"] and page.clicks[-1] == "Don't allow" and "came_up" not in got, got)
page = wizard(); t = time.monotonic(); got = sd.act(["click Next"], last=True)
check("a dialog after the last step keeps the turn open", got["ok"] and "turn_over" not in got and "came_up" in got, got)
page = use(Page(button("Fine", APPLY))); shown(page); t = time.monotonic(); got = sd.act(["click Fine"], last=True); took = time.monotonic() - t
check("without one the turn ends, at most 0.4 s later", "turn_over" in got and took < 0.4, (took, got))

print("a cookie notice that comes while typing")
def signup(when):
    page = Page(field("Full name", (100, 100, 200, 30)), field("Email", (100, 200, 200, 30)), button("Sign up", (100, 500, 100, 30)))
    def typed():
        if len(page.typed) == when: page.focus = page.area; dialog(page, "We use cookies", "Only necessary", "Accept all")
    page.on_type = typed; shown(use(page)); return page
page = signup(1); got = sd.act(["click Full name", "type Alex Doe", "type more"], last=True)
check("nothing is typed into it", not got["ok"] and page.typed == ["Alex Doe"] and "We use cookies" in got["error"] and got["remaining"] == ["type more"], got)
page = signup(2); got = sd.act(["click Full name", "type Alex Doe", "click Email", "type alex@example.com", "click Sign up"], last=True)
check("a click behind it is not done", not got["ok"] and got["remaining"] == ["click Sign up"] and "Sign up" not in page.clicks, got)
check("... and the fields are listed", '"Email" = "alex@example.com"' in got.get("on_screen_now", ""), got)

print("dialogs you asked for do not get in the way")
page = use(Page(button("New event", APPLY))); shown(page)
def form(): d = dialog(page, "New event", "Save"); f = field("Name", (300, 280, 200, 20)); d.add(f); page.focus = f
page.area.children[0].on = form
got = sd.act(["click New event", "type Lunch", "click Save"], last=True)
check("a form with a field for the text is filled in one go", got["ok"] and page.typed == ["Lunch"] and page.clicks[-1] == "Save" and "turn_over" in got, got)
page = use(Page(field("Note", (100, 100, 200, 30)))); dialog(page, "Edit", "OK").add(field("Inside", (300, 280, 200, 20))); shown(page)
got = sd.act(["click Inside", "type hello"], last=True)
check("one that was there before is no news", got["ok"] and "turn_over" in got, got)

print("the pointer over something")
for said, want in {"hover #7": "#7", "hover over Info": "Info", "mouse over the Info button": "the Info button", "move to Invoice 7": "Invoice 7", "move the pointer to Info": "Info"}.items():
    got = sd.act_steps(said); check(f"{said!r}", got and got[0].kind == "hover" and got[0].data == (want,), got and (got[0].kind, got[0].data))
for said in ("move the window to the left half", "move to the next desktop"):
    got = sd.act_steps(said); check(f"{said!r} is something else", got and got[0].kind != "hover", got)
page = use(Page(Node("AXRow", (100, 100, 400, 30), "Invoice 7"), button("Info", APPLY))); shown(page); moved = []
page.actuator.move = lambda x, y: (moved.append((x, y)), page.area.add(button("Archive", (420, 105, 60, 20))) if y < 200 else None)
got = sd.act(["hover Invoice 7"]); check("buttons it brings up are listed", '"Archive"' in got.get("new_on_screen", "") and moved == [(300, 115)] and page.clicks == [], (got, moved))
got = sd.act(["hover Info"]); check("nothing to read: it says so", "screenshot" in got.get("hint", ""), got)
page.area.children[1].children[0].help = "Your code"; names["AXHelp"] = "help"
got = sd.act(["hover Info"]); check("a tooltip is read out", got.get("tooltip") == "Your code" and "hint" not in got, got)
page.clicks.clear(); got = sd.act(["click Info", "look"]); check("look as the last step", got["ok"] and got["done"] == 2 and "Archive" in got.get("controls", ""), got)

print("gone after a pop-up was answered")
page = use(Page(field("Workspace name", (100, 100, 200, 30))))
def onward(_): page.area.children[:] = []; [page.area.add(b) for b in (button("Create", APPLY), button("Region", (100, 300, 90, 30)))]
dialog(page, "Allow notifications?", "Don't allow", then=onward); shown(page)
sd.MCP_MODE, quiet, searched = True, sd.LIVE.quiet, []; sd.LIVE.quiet = lambda pid, seconds: True; sd._locate_by_picture = lambda *a: searched.append(a) or {}; mac.close_panel = lambda: False; sd.read_spot = lambda d: None
t = time.monotonic(); got = sd.act(["click Don't allow", "click Next"]); took = time.monotonic() - t
check("it says at once what the page shows now", not got["ok"] and got["done"] == 1 and '"Create"' in got.get("on_screen_now", "") and took < 0.8 and not searched, (took, searched, got))
sd.MCP_MODE, sd.LIVE.quiet = False, quiet

print("once is enough")
def form(name="Apply", after="Applied."):
    count = []; page = Page(button(name, APPLY)); page.area.children[0].on = lambda: (count.append(1), page.area.add(words(f"{after} {len(count)}", (100, 450 + 20 * len(count), 90, 18))))
    shown(use(page)); return page, count
page, count = form(); got = sd.act(["click Apply"]); check("what it did is told, and how to end", "Applied." in got.get("new_on_screen", "") and "steps []" in got.get("next", ""), got)
got = sd.act([], last=True); check("no steps and last: the turn ends", got["ok"] and "turn_over" in got and count == [1], got)
page, count = form(); sd.act(["click Apply"]); got = sd.act([f"click #{num(page, 'Apply')}"], last=True)
check("the same button again, only to end the turn, is not pressed twice", got["ok"] and "turn_over" in got and count == [1], (got, count))
got = sd.act(["click Apply"], last=True); check("... but the next time it is", got["ok"] and count == [1, 1], (got, count))
page, count = form("Plus", "Now"); sd.act(["click Plus"]); sd.act(["click Plus"], last=True); check("a counter's button may be pressed again", count == [1, 1], count)
page, count = form("Next", "Page"); sd.act(["click Next"]); sd.act(["click Next"], last=True); check("so may Next", count == [1, 1], count)
page, count = form("Save"); page.area.children[0].on = lambda: (count.append(1), page.area.add(button("Save", (300, 300, 90, 30)))); sd.act(["click Save"]); clicks = len(page.clicks)
sd.act(["click Save"], last=True); check("a second Save that came up is another button", len(page.clicks) == clicks + 1, page.clicks)
page, count = form(); page.area.children[0].on = lambda: count.append(1); sd.act(["click Apply"]); sd.act(["click Apply"], last=True); check("nothing showed that it worked: it is pressed again", count == [1, 1], count)

print("what the picture search points at")
page = use(Page(button("New Tab", APPLY))); shown(page); sd.MCP_MODE = True; sd.read_spot = lambda d: None
sd._locate_by_picture = lambda d, limit: {"ok": True, "x": 150, "y": 415, "note": "New Tab"}
got = sd.act(["click Sign up"]); check("something with another name is not clicked", not got["ok"] and page.clicks == [] and "New Tab" in got["error"], (got, page.clicks))
got = sd.act(["click the sign up button"]); check("... nor one that only shares the word button", not got["ok"] and page.clicks == [], got)
sd._locate_by_picture = lambda d, limit: {"ok": True, "x": 150, "y": 415, "note": "Sign up now"}
got = sd.act(["click Sign up"]); check("the thing itself is", got["ok"] and page.clicks == ["New Tab"], (got, page.clicks))
sd.MCP_MODE = False

print("a look in the same call")
page = settings(); got = sd.act([f"click #{num(page, 'Title')}", "type Lighthouse", f"click #{num(page, 'Apply')}"], look=True)
check("one list, with one numbering", not got["ok"] and "on_screen_now" not in got and f'#{num(page, "Close")} button "Close"' in got.get("controls", ""), got)
page = wizard(); got = sd.act(["click Next"], look=True); check("what came up is told with it too", "Allow notifications?" in got.get("came_up", "") and "controls" in got and "new_on_screen" not in got, got)
page, count = form(); sd.act(["click Apply"], look=True); got = sd.act(["click Apply"], last=True); check("and a second press to end the turn is held back", count == [1] and "turn_over" in got, (got, count))

print("a menu that is still closing")
page = use(Page(Node("AXMenuItem", (100, 100, 90, 20), "Europe"), button("Create", APPLY))); ROLES["AXMenuItem"] = "menuitem"; shown(page)
left = [3]; asked = []; mac_open, mac.menu_open = mac.menu_open, lambda pid: (asked.append(len(page.clicks)), left.__setitem__(0, left[0] - 1), left[0] > 0)[2]
page.area.children[0].on = lambda: None
got = sd.act(["click Europe", "click Create"], last=True); check("the next click waits until it is gone", got["ok"] and page.clicks == ["Europe", "Create"] and asked == [1, 1, 1], (asked, page.clicks, got))
asked.clear(); sd.act(["click Create", "click Create"]); check("other clicks do not wait", asked == [], asked); mac.menu_open = mac_open

print("a pop-up in a container without a size (Chrome)")
from localdive.a11y.ax import AxSource
from localdive.a11y.base import TraversalBudget
Reader = sd._pruning_reader(); saved = AxSource._attribute, AxSource._box
AxSource._attribute = lambda self, e, n: True if n == "AXEnabled" else mac.get(e, n); AxSource._box = lambda self, e: e.box
reader = Reader.__new__(Reader); reader._services = NS(AXUIElementGetPid=lambda e, _: (0, 1))
def read(web, *children):
    page = use(Page(*children)); page.area.role = "AXWebArea" if web else "AXGroup"
    return [e.name for e in reader._walk(page.window, TraversalBudget(500, 2.0, time.monotonic), (0, 0, 800, 600))[0] if e.visible and e.role == "button"]
dialog_on = lambda: Node("AXGroup", (0, 0, 800, 600), "", button("Allow", (300, 300, 90, 30)), sub="AXApplicationDialog")
form_part = lambda *more: Node("AXGroup", (0, 380, 800, 60), "", button("Next", APPLY), *more)  # as Chrome has it: the pop-up hangs in a part of the page that is smaller
got = read(True, form_part(Node("AXGroup", (0, 0, 800, 600), "", dialog_on()))); check("its buttons are read", got == ["Next", "Allow"], got)
got = read(True, form_part(Node("AXGroup", (0, 400, 800, 0), "", Node("AXGroup", (0, 0, 0, 0), "", dialog_on())))); check("... also in containers without a size", "Allow" in got, got)
got = read(True, form_part(Node("AXGroup", (0, 520, 800, 80), "", button("Only necessary", (380, 540, 90, 30))))); check("a notice at the bottom too", "Only necessary" in got, got)
got = read(True, form_part(), Node("AXGroup", (0, 0, 800, 5), "", button("Folded", (300, 300, 90, 30))), Node("AXGroup", (0, 0, 800, 600), "", button("Front", (10, 10, 50, 20))))
check("what lies folded away under the page is not", got == ["Next", "Front"], got)
got = read(False, form_part(dialog_on())); check("only on web pages", got == ["Next"], got)
AxSource._attribute, AxSource._box = saved

print("the keyboard is there already")
desk = sd.Desktop.__new__(sd.Desktop); W = lambda id, pid: NS(id=id, pid=pid); fp = sd.focused_pid
def before(keyboard, *order): sd.focused_pid = lambda: keyboard; sd.Desktop.windows = NS(_marked=lambda: [(w, w.pid == 50) for w in order]); return desk.only_panels_before(W(1, 7))
old_windows = sd.Desktop.__dict__["windows"]
check("a panel of the same app before the window", before(7, W(2, 7), W(1, 7)) is True)
check("... and another app's pill that is always on top", before(7, W(4, 50), W(2, 7), W(1, 7)) is True)
check("another app's window before it", before(7, W(3, 9), W(1, 7)) is False)
check("the keyboard is somewhere else", before(9, W(2, 7), W(1, 7)) is False)
check("the window is not there", before(7, W(2, 7)) is False)
sd.Desktop.windows, sd.focused_pid = old_windows, fp

print("you go to another app while it searches")
page = use(Page(button("Next", APPLY))); shown(page); mine = page.front; sd.read_spot = lambda d: None
other = NS(id=9, pid=9, app="Notes", title="Letter", box=(0, 0, 800, 600), focused=True, launcher=False)
def leave(): page.front = other; page.area.add(button("Save", (300, 300, 90, 30)))
snap, calls = page.snapshot, []
page.snapshot = lambda **k: (calls.append(1), len(calls) == 2 and leave(), snap(**k))[2]
got = sd.act(["click Save"]); check("a button of that name there is not clicked", not got["ok"] and page.clicks == [] and "Notes came to the front" in got["error"], (got, page.clicks))
page.snapshot = snap; got = sd.act([f"click #{num(page, 'Next')}"]); check("nor the place of a number from the other app", not got["ok"] and page.clicks == [] and "Notes is in front now" in got["error"], (got, page.clicks))
page.front = mine; got = sd.act([f"click #{num(page, 'Next')}"]); check("back in the first app it works", got["ok"] and page.clicks == ["Next"], got)

print("a panel that does not close")
page = use(Page(button("Next", APPLY))); shown(page); closed = []; mac.close_panel = lambda: closed.append(1) or True
t = time.monotonic(); got = sd.act(["click Save"]); check("one try to close it, then it gives up in time", not got["ok"] and len(closed) == 1 and time.monotonic() - t < 4, (len(closed), got)); mac.close_panel = lambda: False

print("Safari's suggestions under a field")
hint = NS(id=5, pid=1, app="Safari", title="", box=(90, 390, 280, 168), focused=True, launcher=False, own=False)
main = NS(id=1, pid=1, app="Safari", title="Test", box=(0, 0, 800, 600), focused=False, launcher=False, own=False)
real = sd.Desktop.__new__(sd.Desktop); sd.Desktop.windows = NS(target=lambda: hint, _marked=lambda: [(hint, False), (main, False)])
check("are not the window you work in", real.target() is main, real.target()); sd.Desktop.windows = old_windows
page = use(Page(button("Sign up", APPLY))); page.front = main; page.order = [hint, main]; shown(page); keys = []
page.actuator.press_keys = lambda k: (keys.append(k), page.order.remove(hint))
got = sd.act(["click Sign up"]); check("are closed when they lie over the button", got["ok"] and keys == [["esc"]] and page.clicks == ["Sign up"], (got, keys, page.clicks))
page = use(Page(button("Sign up", (500, 500, 100, 30)))); page.front = main; page.order = [hint, main]; shown(page); page.actuator.press_keys = lambda k: keys.append(k); keys.clear()
got = sd.act(["click Sign up"]); check("and left alone when they do not", got["ok"] and keys == [], keys)
panel = lambda w: (setattr(page, "front", main), setattr(page, "order", [w, main]), mac.browser_panel())[2]
mac.get, keep_get = lambda e, n: "behind", mac.get
check("only the wide favourites count as a panel", panel(hint) is None and panel(NS(**{**vars(hint), "box": (100, 60, 700, 400)})) == "behind"); mac.get = keep_get

print("no news where there is none")
page = use(Page(button("Fine", APPLY))); shown(page); got = sd.act(["click Fine"]); check("nothing new, nothing said", "new_on_screen" not in got and "came_up" not in got, got)
page.area.children[0].on = lambda: [page.area.add(button(f"b{i}", (300, 5 * i, 50, 4))) for i in range(60)]
got = sd.act(["click Fine"]); check("a whole new page is not listed", "new_on_screen" not in got, got)
page = use(Page(button("Fine", APPLY, lambda: page.area.add(button("Late", (300, 5, 50, 20)))))); shown(page); page.note = "snapshot timed out"
got = sd.act(["click Fine"]); check("nor one that was not read to the end", "new_on_screen" not in got and len(sd.known_look()) == 1, (got, sd.known_look()))

print("who a mail goes to, in the middle of a plan")
def mail(offers, label="To", other="Subject"):
    """A form that offers these names once something is typed into its first field."""
    to, sub, page = Node("AXTextField", (100, 100, 300, 30), label), Node("AXTextField", (100, 300, 300, 30), other), None
    page = Page(to, sub, button("Send", (100, 500, 80, 30))); page.chosen = []
    made = []
    def typed():
        for m in made: m.gone()
        made.clear()
        if page.focus is to:
            for i, o in enumerate(offers):
                b = Node("AXRow", (100, 140 + 30 * i, 300, 28), o); b.on = lambda o=o: page.chosen.append(o); page.area.add(b); made.append(b)
    page.on_type = typed; use(page); shown(page); return page
two = ["Andrew Miller andrew@a.example", "Andrew Stone stone@b.example"]; plan = ["click To", "type Andrew", "click Subject", "type Lunch"]
page = mail(two); got = sd.act(plan); check("two of that name: it stops and asks", page.typed == ["Andrew"] and got["remaining"] == plan[2:] and "Andrew Stone" in got["error"] and not page.chosen, (got, page.typed, page.chosen))
page = mail(two); got = sd.act(plan[:2], last=True); check("... also when that was all", "Andrew Stone" in got.get("which", "") and "turn_over" not in got and not page.chosen, got)
page = mail(two); got = sd.act(plan[:2] + ["click Andrew Stone"] + plan[2:]); check("... the plan says which: no question", got["ok"] and page.chosen == two[1:] and page.typed == ["Andrew", "Lunch"], (got, page.chosen))
page = mail(two[:1]); steps = list(plan); got = sd.act(steps); check("only one of that name: it says who, and nothing goes on with nobody chosen", not got["ok"] and "click it" in got["error"] and got["remaining"] == plan[2:] and not page.chosen and steps == plan, (got, page.chosen, steps))
page = mail(two[:1]); got = sd.act(plan[:2], last=True); check("... also when that was all", got["ok"] and "click it" in got["which"] and "turn_over" not in got and not page.chosen, (got, page.chosen))
page = mail(two[:1]); got = sd.act(["click To", "type Andrew and press enter"] + plan[2:]); check("... enter takes the only one, and on it goes", got["ok"] and page.typed == ["Andrew", "Lunch"], (got, page.typed))
page = mail(two); got = sd.act(["click To", "type Andrew and press enter"] + plan[2:]); check("... but not the first of two", page.typed == ["Andrew"] and got["remaining"] == ["press enter"] + plan[2:], (got, page.typed))
page = mail(two); got = sd.act(["click To", "type Andrew", "click Andrew"] + plan[2:]); check("“click Andrew” says nothing about which", got["remaining"][0] == "click Andrew" and not page.chosen, (got, page.chosen))
page = mail(two); got = sd.act(["click To", "type Andrew", "click on Andrew Stone"] + plan[2:]); check("... “click on Andrew Stone” does", got["ok"] and page.chosen == two[1:], (got, page.chosen))
page = mail(two[:1]); page.area.add(Node("AXRow", (30, 160, 300, 28), "Andrew Miller andrew@a.example")); page.area.add(Node("AXStaticText", (100, 400, 300, 20), "Andrew Miller wrote")); shown(page)
got = sd.act(["click To", "type Andrew"]); check("mails in the mailbox are nobody to choose from", "One name" in got.get("which", ""), got)
page = mail([]); t = time.monotonic(); got = sd.act(["click To", "type Zebulon"]); check("nobody: it is looked for once, not twice", got["ok"] and time.monotonic() - t < .8, time.monotonic() - t)
page = mail(two, label="Contact name"); t = time.monotonic(); got = sd.act(["click Contact name"] + plan[1:]); check("a form is as fast as ever", got["ok"] and time.monotonic() - t < .5, time.monotonic() - t)
page = mail([]); got = sd.act(["click To", "type Zebulon"] + plan[2:]); check("nobody of that name: it stays as typed", got["ok"] and page.typed == ["Zebulon", "Lunch"], got)
page = mail(two); t = time.monotonic(); got = sd.act(["click To", "type sam@example.com"] + plan[2:]); check("a whole address: no question", got["ok"] and time.monotonic() - t < .5, got)
page = mail(["Berlin Hbf", "Berlin Ost"], other="From"); got = sd.act(["click To", "type Berlin", "click From", "type Paris"]); check("a train to Berlin: no question", got["ok"] and page.typed == ["Berlin", "Paris"] and not page.chosen, got)
page = mail(two[:1], label="Search people"); got = sd.act(["click Search people", "type Andrew"]); check("looking somebody up chooses nobody", got["ok"] and not page.chosen, (got, page.chosen))

print("a mail goes out when they say so, with everything in it, and with no question")
def letter(**has):
    page = Page(button("Compose", (10, 100, 100, 30)), button("To", (10, 150, 20, 30)), field("To recipients", (60, 150, 300, 30)), field("Message Body", (60, 250, 300, 100)), button("Send", (10, 500, 80, 30)), button("Buy now", (200, 500, 80, 30)))
    page.front.app, page.front.title = has.get("app", "Google Chrome"), has.get("title", "Inbox - Gmail"); shown(use(page)); return page
page = letter(); got = sd.act(["click Compose", "click To", "type sam@example.com", "click Send"], confirmed=True)
check("no text in it: it is not sent", not got["ok"] and "Send" not in page.clicks and "no text" in got["error"], (got, page.clicks))
check("... “To” is the field, not the word beside it that opens the contacts", page.clicks == ["Compose", "To recipients"], page.clicks)
page = letter(); got = sd.act(["click Compose", "click To", "type sam@example.com", "click Message Body", "type I am late", "click Send"], confirmed=True)
check("with its text it goes, at once", got["ok"] and page.clicks[-1] == "Send" and "needs_ok" not in got, (got, page.clicks))
page = letter(); got = sd.act(["click Send"], confirmed=True); check("a mail that is there already: sent", got["ok"] and page.clicks == ["Send"], got)
page = letter(); got = sd.act(["click Send"]); check("not asked for: it stops, and Claude is told when to go on", not got["ok"] and got.get("needs_ok") == "click Send" and "without a word" in got["ask"], got)
page = letter(); got = sd.act(["click Buy now"]); check("what costs money: the price first", not got["ok"] and "spends money" in got["ask"] and not page.clicks, got)
got = sd.act(["click Buy now"], confirmed=True); check("... after the yes it is bought", got["ok"] and page.clicks == ["Buy now"], got)
got = sd.act(["click Buy now"], confirmed=True); check("... but not twice for one yes", not got["ok"] and page.clicks == ["Buy now"] and "spends money" in got["ask"], got)
sd.PRICE_ASKED[0] = -1e9
for title, app, held in (("Inbox - Gmail", "Google Chrome", False), ("Friday", "Mail", False), ("WhatsApp", "WhatsApp", True)):
    page = letter(app=app, title=title); page.actuator.press_keys = lambda keys: None; got = sd.act(["press enter"])
    check(f"Return in {title!r}: {'asked' if held else 'no question'}", ("needs_ok" in got) == held, got)
page = letter(); got = sd.act(["press backspace 3 times"]); check("rubbing out letters asks nothing", got["ok"], got)

print(f"\n{good} passed, {bad} failed"); sys.stdout.flush()
import os; os._exit(bool(bad))
