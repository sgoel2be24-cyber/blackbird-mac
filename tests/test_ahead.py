"""blackbird-ahead.py: what is done before it is sure that you have finished, how it is taken back, and the window read for a click.
Nothing on your screen: the hands, the windows and the apps are made up here."""
import importlib.util, os, sys, tempfile, threading, time, types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ["BLACKBIRD_PEN"] = "off"
sys.argv = ["blackbird.py"]
spec = importlib.util.spec_from_file_location("blackbird", str(ROOT / "blackbird.py"))
sd = importlib.util.module_from_spec(spec); spec.loader.exec_module(sd)
sd.LIVE_DIR = Path(tempfile.mkdtemp(prefix="ska", dir="/tmp")); sd.LOOK_FILE = sd.LIVE_DIR / "look.json"
sd.may_control, sd.screen_locked = (lambda: True), (lambda: False)
A, ok, fail = sd.AHEAD, 0, 0


def check(name, cond, more=""):
    global ok, fail
    ok += bool(cond); fail += (not cond)
    print(("✓ " if cond else "✗ ") + name + (f"   {more}" if more != "" and not cond else ""))


class E:
    def __init__(self, role, name, x=10):
        self.role, self.name, self.visible, self.enabled, self.value, self.box, self.center = role, name, True, True, "", (x, 10, 100, 20), (x + 50, 20)
        self.id, self.description, self.focused, self.selected, self.checked, self.expanded, self.window = x, "", False, None, None, None, ""


win = lambda app, pid, title="One": types.SimpleNamespace(app=app, title=title, pid=pid, id=pid, bundle="", box=(0, 0, 900, 900), focused=True)
chrome, notes, mail = win("Google Chrome", 7), win("Notes", 8), win("Mail", 9)
front, did, looks, screen, desk = [chrome], [], [], [], {"at": 1, "view": ""}


def bring(w): front[0] = w; did.append(f"{w.app} to the front")


class Desk:
    last_input_t = 0.0
    actuator = types.SimpleNamespace(press_keys=lambda keys: did.append("+".join(keys)), click=lambda *a, **k: did.append(f"click {a[0]},{a[1]}"), type_text=lambda t: did.append(f"type {t}"),
                                     scroll=lambda way, n: did.append(f"scroll {way} {n}"))
    windows = types.SimpleNamespace(activate=bring, windows=lambda: [chrome, notes])
    def target(self): return front[0]
    def focus_target(self): pass
    def snapshot(self, *a, **k): looks.append(1); return types.SimpleNamespace(elements=tuple(screen), note="", window=front[0].title, app=front[0].app)


sd.D = Desk()
sd.before_input = lambda step: None
sd.has_windows = lambda name: name in ("Notes", "Google Chrome", "Claude")
sd._open_app = lambda path: bring({"Notes": notes}.get(Path(path).stem, win(Path(path).stem, 20)))
sd.MAC.close_panel = lambda: False
sd.MAC.step_tab = lambda by: did.append(f"tab {by:+d}")
sd.MAC.view, sd.MAC.desktops = (lambda: desk["view"]), (lambda: ([1, 2, 3], desk["at"]))
def to_desktop(n=None, by=0): desk["at"] = desk["at"] + by if n is None else n - 1; did.append(f"desktop {desk['at'] + 1}")
def to_view(v):
    if desk["view"] != v: desk["view"] = v; did.append(f"view {v or 'windows'}")
sd.MAC.to_desktop, sd.MAC.to_view = to_desktop, to_view
sd.APPS.update({"notes": "/System/Applications/Notes.app", "claude": "/Applications/Claude.app", "chess": "/System/Applications/Chess.app"})
touched = [False]
MOD = sys.modules[type(A).__module__] if type(A).__module__ in sys.modules else None
globals_of = type(A).begin.__globals__
globals_of["touched_within"] = lambda seconds: touched[0]
yes, lines = (lambda: True), []
steps = lambda said: sd.plan(said) or []


def fresh():
    A.forget(); did.clear(); looks.clear(); lines.clear(); front[0] = chrome; desk.update(at=1, view=""); touched[0] = False; sd.Desk = None; Desk.last_input_t = 0.0


def ahead(said, **more): A.begin(steps(said), [], more.pop("still", yes), more.pop("pause", sd.voice_pause(said)), **more)
def then(said): shown = []; err = sd.run_fast(steps(said), out=lambda x: shown.append(str(x))); return err, shown


# ---------------------------------------------------------------- what can be taken back is done while you pause, once
for said, act in [("scroll down", "scroll down 5"), ("scroll up a little", "scroll up 2"), ("next tab", "tab +1"), ("previous tab", "tab -1"), ("open Notes", "Notes to the front"),
                  ("switch to Notes", "Notes to the front")]:
    fresh(); ahead(said)
    check(f"“{said}” is done while you pause", did == [act], did)
    err, shown = then(said)
    check("... and not again when it is sure", err is None and did == [act] and len(shown) == 1 and "⚡" in shown[0], (did, shown))
    err, _ = then(said)
    check("... but again when you say it again", err is None and len(did) == 2, did)
fresh(); ahead("next desktop"); check("the next desktop too", did == ["desktop 3"], did); then("next desktop"); check("... once", did == ["desktop 3"], did)
fresh(); ahead("show the desktop"); then("show the desktop"); check("“show the desktop” is not undone by its own second half", did == ["view desktop"], did)

# ---------------------------------------------------------------- you went on with something else
for said, other, want in [("scroll down", "scroll down a little", ["scroll down 5", "scroll up 3"]), ("scroll down", "scroll up", ["scroll down 5", "scroll up 10"]), ("next tab", "previous tab", ["tab +1", "tab -1", "tab -1"]),
                          ("open Notes", "scroll up", ["Notes to the front", "Google Chrome to the front", "scroll up 5"]),
                          ("next desktop", "scroll up", ["desktop 3", "desktop 2", "scroll up 5"])]:
    fresh(); ahead(said); then(other)
    check(f"“{said}” … it became “{other}”: taken back first", did == want, did)
fresh(); ahead("scroll down"); A.settle([], lines.append)
check("Claude gets the sentence after all: taken back before it looks", did == ["scroll down 5", "scroll up 5"] and len(lines) == 1, (did, lines))
A.settle([]); check("... once", len(did) == 2, did)
fresh(); ahead("open Notes"); front[0] = mail; A.settle([]); check("you have gone to another app yourself: nobody takes you back", did == ["Notes to the front"], did)
fresh(); front[0] = notes; ahead("open Notes"); A.settle([]); check("it was in front already: there is nothing to take back", did == ["Notes to the front"], did)
fresh(); ahead("scroll down"); A.did.at -= 20; then("scroll up"); check("what was done long ago stays", did == ["scroll down 5", "scroll up 5"] and A.did is None, did)
fresh(); ahead("scroll down a little"); then("scroll down a lot"); then("scroll down"); check("“a little” … “a lot”: the rest of the way, and only once", did == ["scroll down 2", "scroll down 13", "scroll down 5"], did)
fresh(); ahead("scroll down"); then("scroll right"); check("another line: back first", did == ["scroll down 5", "scroll up 5", "scroll right 5"], did)
fresh(); sd.SCROLLED[0] = "up"; ahead("scroll down"); A.settle([]); check("“keep scrolling” goes the way it went before", sd.SCROLLED[0] == "up", sd.SCROLLED)
fresh(); ahead("scroll down"); A.forget(); then("scroll down"); check("a cough came after it: what is said next is new", did == ["scroll down 5"] * 2, did)

# ---------------------------------------------------------------- what waits until you have finished
for said in ("close this tab", "new tab", "go back", "send it", "open youtube", "search for tents", "type hello", "quit Notes", "open chess", "undo", "press enter", "full screen", "minimize the window",
             "click on save", "save", "delete", "reload", "new desktop", "play the second video", "volume up", "mute"):
    fresh(); ahead(said); check(f"“{said}” waits", did == [], did)
fresh(); A.begin(steps("scroll down"), ["draw a cat"], yes); check("a command with more behind it waits", did == [])
fresh(); A.begin(steps("scroll down") + steps("next tab"), [], yes); check("two commands wait", did == [])
fresh(); ahead("scroll down", still=lambda: False); check("you go on already: nothing is done", did == [])
fresh(); ahead("scroll down"); ahead("scroll down"); check("a second pause in the same sentence does not do it twice", did == ["scroll down 5"], did)
fresh(); sd.may_control = lambda: False; ahead("scroll down"); sd.may_control = lambda: True; check("nothing without the permission", did == [])
fresh(); sd.screen_locked = lambda: True; ahead("scroll down"); sd.screen_locked = lambda: False; check("nothing while the screen is locked", did == [])

# ---------------------------------------------------------------- a name that could go on: "open Claude" … "in Chrome"
quiet = [0.2]
fresh(); t0 = time.monotonic(); check("“open Claude” waits longer than most", sd.voice_pause("open Claude") > 0.5)
A.begin(steps("open Claude"), [], yes, 0.8, lambda: 0.2 + time.monotonic() - t0)
check("it is brought forward after 0.45 s of silence, not at once", did == ["Claude to the front"] and 0.2 < time.monotonic() - t0 < 0.35, (did, time.monotonic() - t0))
fresh(); t0 = time.monotonic(); A.begin(steps("open Claude"), [], lambda: time.monotonic() - t0 < 0.1, 0.8, lambda: 0.2 + time.monotonic() - t0)
check("... and not at all when you go on before that", did == [], did)
fresh(); t0 = time.monotonic(); threading.Timer(0.1, lambda: A.settle([])).start(); A.begin(steps("open Claude"), [], yes, 0.8, lambda: 0.2 + time.monotonic() - t0)
check("... nor when the request has been taken up meanwhile", did == [], did)

# ---------------------------------------------------------------- the request comes while it is just being done
slow = threading.Event(); real = Desk.actuator.scroll
def slowly(way, n): slow.set(); time.sleep(0.2); real(way, n)
Desk.actuator.scroll = slowly
fresh(); threading.Thread(target=ahead, args=("scroll down",)).start(); slow.wait(2); then("scroll down"); Desk.actuator.scroll = real
check("the request waits for it, and it is done once", did == ["scroll down 5"], did)
def broken(way, n): raise RuntimeError("no")
Desk.actuator.scroll = broken; fresh(); ahead("scroll down"); Desk.actuator.scroll = real; then("scroll down")
check("it did not work ahead: the request does it itself", did == ["scroll down 5"], did)
fresh(); ahead("open Notes"); sd.come_up, was = (lambda path: did.append("waited") or ""), sd.come_up
err = sd.run_fast(steps("open Notes") + steps("scroll down"), out=lambda x: None); sd.come_up = was
check("more follows: it waits until the app is in front", err is None and did == ["Notes to the front", "waited", "scroll down 5"], (err, did))
fresh(); ahead("next tab"); sd.TABBED["at"] = -1e9; then("next tab"); check("a tab changed ahead is noted like any other", time.monotonic() - sd.TABBED["at"] < 1)

# ---------------------------------------------------------------- the window read for a click
save, send = E("button", "Save", 200), E("button", "Send", 400)
screen[:] = [E("button", "Cancel"), save, send]
lies = {"AXTitle": "Save"}
class Node: pass
node, sd.MAC.get, sd.MAC.frame = Node(), (lambda n, a: lies.get(a)), (lambda n: lies.get("box"))
sd.MAC.at_point = lambda pid, x, y: node if lies.get("box") else None
def lay(e, name=None): lies.clear(); lies.update(AXTitle=name or e.name, box=e.box)


def click(said, e, before=lambda: None):
    fresh(); lay(e); ahead(said); n = len(looks); A.settle(steps(said)); before()
    sd.D.last_input_t = time.time()  # (run_step notes its own beginning)
    if said == "send it": sd._send_it(); return n, len(looks) - n, list(did)
    spot = sd.find_spot("save"); return n, len(looks) - n, [spot.x, spot.y]


check("“click on save”: the window is read while you pause, and not again", click("click on save", save) == (1, 0, [250, 20]), click("click on save", save))
check("“send it” too", click("send it", send) == (1, 0, ["click 450,20"]), click("send it", send))
def moved(): lies.clear()
check("something else lies there now: it looks again", click("click on save", save, moved)[1] == 1)
check("... and for “send it”", click("send it", send, moved)[1] == 1)
check("another button has come to that place: it looks again", click("click on save", save, lambda: lies.update(AXTitle="Delete"))[1] == 1)
check("you have scrolled meanwhile: it looks again", click("click on save", save, lambda: touched.__setitem__(0, True))[1] == 1)
def other(): front[0] = win("Google Chrome", 7, "Two")
check("another page is in front: it looks again", click("click on save", save, other)[1] == 1)
def late(): w, e, at = A.seen; A.seen = (w, e, at - 3)
check("it was read too long ago: it looks again", click("click on save", save, late)[1] == 1)
fresh(); lay(save); ahead("click on save"); sd.D.last_input_t = time.time() + 1; A.settle(steps("click on save")); check("blackbird did something since: it is not used", A.seen is None)
fresh(); lay(save); ahead("click on save"); A.settle(steps("scroll down")); check("it is for that click alone", A.seen is None)
fresh(); lay(save); ahead("click on save"); A.settle(steps("click on save")); sd.find_spot("save"); n = len(looks); sd.find_spot("save"); check("... and for its first look", len(looks) == n + 1)
fresh(); ahead("click on save", still=lambda: False); check("you went on: nothing is kept", A.seen is None)
screen[:] = [E("button", "Cancel")]; fresh(); ahead("send it"); A.settle(steps("send it")); n = len(looks); sd._send_it()
check("no button seen for “send it”: it looks once more, then presses Enter", len(looks) == n + 1 and did == ["enter"], (len(looks) - n, did))

# ---------------------------------------------------------------- "wait 3" after an address: until the page is there
page, napped = [0], []
real_pause, sd.pause = sd.pause, lambda s: (napped.append(s), time.sleep(s / 10), page.__setitem__(0, page[0] + 1))
class Seen: on_page = property(lambda self: grows(page[0]))
Desk.seen = Seen()
def waits(how, opened=1.0, app=chrome):
    global grows
    fresh(); front[0] = app; page[0] = 0; napped.clear(); grows = how; sd.OPENED[0] = time.monotonic() - opened
    sd.act_steps("wait 3")[0].run(); return round(sum(napped), 2)
check("a page that fills within a second is not waited for three", waits(lambda n: [0, 0, 5, 30][min(n, 3)]) <= 1.25, napped)
check("one that stays empty gets the whole time", waits(lambda n: 0) >= 2.9, napped)
check("one that keeps growing too", waits(lambda n: 5 + n) >= 2.9, napped)
check("nothing was opened just now: by the clock", waits(lambda n: 30, opened=60) == 3.0 and len(napped) == 1, napped)
check("no browser in front: by the clock", waits(lambda n: 30, app=notes) == 3.0 and len(napped) == 1, napped)
sd.OPENED[0] = -1e9; sd.pause = real_pause

# ---------------------------------------------------------------- the log tells where an answer's time went, without a word of it
sd.NOTE[0] = lines.append; lines.clear()
sd.answer_times({"head_start": 0.9, "reply_start": 0.0, "thinking_s": 0.31, "first_action": 0.42, "written": 0.6, "seconds": 1.4, "idle": 240.0, "sent": 812, "steps": ["act type my secret"], "reply": "secret"})
check("one line of numbers", len(lines) == 1 and all(x in lines[0] for x in ("0.9", "0.31", "0.42", "0.60", "1.4", "812", "4 min")) and "secret" not in lines[0], lines)
lines.clear(); sd.answer_times({"reply_start": None, "first_action": None, "seconds": 2.0}); check("... also when much of it is missing", len(lines) == 1, lines)
sd.NOTE[0] = None; sd.answer_times({}); check("... and none without a log", len(lines) == 1)
sd.NOTE[0] = lines.append

# ---------------------------------------------------------------- with the voice: from the pause to the end of the sentence
said_log = []
class Ears(sd.WhisperEars):
    def __init__(self): self.pause, self.ended_at, self.words, self.sure, self.on, self.ready, self.by = 0.35, time.monotonic(), "x", 0.0, True, True, "cohere"
class Claude:
    acted = stalled = False; trace = None
    def prefetch(self, request, message, still=None): said_log.append(("claude", request)); return True
    def drop_prefetch(self): pass
    def interrupt(self): pass
    def stop(self): pass
handled = []
def handle(text, out, note=""):
    st, _, rest = sd.split_plan(text); A.settle(st); handled.append(text)
    if st: sd.run_fast(st, out)
handle.compose = lambda text, extra="": text
printer = types.SimpleNamespace(line=lambda x: None, only_log=lines.append, live=lambda x: None, clear=lambda: None)
live = sd.Live(handle, Claude(), printer)
live.voice = types.SimpleNamespace(ears=Ears(), current="", hush=lambda: None, say=lambda x: None)
def done(what, limit=2.0):
    end = time.monotonic() + limit
    while time.monotonic() < end and not what(): time.sleep(0.01)
    return what()
fresh(); live.think_ahead("Scroll down."); check("you pause after “Scroll down.”: it scrolls", done(lambda: did == ["scroll down 5"]), did)
live.submit("Scroll down.", heard=True); check("... and the sentence, when it is over, does nothing more", done(lambda: handled == ["Scroll down"] or handled == ["Scroll down."]) and not time.sleep(0.1) and did == ["scroll down 5"], (handled, did))
check("the log says so", any("done as you paused" in l for l in lines), lines)
fresh(); handled.clear(); live.think_ahead("Scroll down."); done(lambda: did); live.went_on(""); live.submit("Scroll down a little.", heard=True)
check("“Scroll down” … “a little.”", done(lambda: did == ["scroll down 5", "scroll up 3"]), did)
fresh(); live.think_ahead("Scroll down."); done(lambda: did); live.submit("stop", heard=True); check("“Scroll down. No, stop.”: back", done(lambda: did == ["scroll down 5", "scroll up 5"]), did)
time.sleep(0.1); fresh(); live.think_ahead("Scroll down.", aloud="(it may be a video)"); time.sleep(0.15); check("while a video talks nothing is done ahead", did == [], did)
live.asked_at = time.monotonic(); live.think_ahead("Scroll down."); time.sleep(0.15); check("... nor while it waits for your answer", did == [], did); live.asked_at = 0.0
live.taking = {"at": time.monotonic()}; live.think_ahead("Scroll down."); time.sleep(0.15); check("... nor while you dictate", did == [], did); live.taking = None
said_log.clear(); live.think_ahead("Draw me a small red house."); check("a request for Claude goes to Claude ahead, as before", done(lambda: bool(said_log)) and did == [], (said_log, did))
fresh(); lay(save); screen[:] = [save]; live.think_ahead("Click on save."); check("“Click on save.”: the window is read, nothing is clicked", done(lambda: A.seen is not None) and did == [], did)

# ---------------------------------------------------------------- a reading that is not sure, and the second recognizer comes late
import json
class Heard:
    """blackbird-listen as the ears see it: one sentence of so many seconds, read as text with this certainty; Apple's words come so long after the voice."""
    def __init__(self, text, sure, voice=0.6, apple="", after=0.0, rest=1.3, go_on=""):
        self.got, self.answers, self.sure, self.t0 = [], [text, go_on], sure, time.monotonic()
        self.ears = e = sd.WhisperEars(lambda kind, value: self.got.append((kind, value, round(time.monotonic() - self.t0 - voice, 2))), pause_for=sd.voice_pause)
        e.ready, e.by, e.proc, self.stdin = True, "cohere", self, self
        threading.Thread(target=e._watch, daemon=True).start()
        self.voice(True); time.sleep(voice); self.voice(False)
        if go_on: time.sleep(0.25); self.voice(True); time.sleep(0.5); self.voice(False)
        if apple:
            time.sleep(after)
            with e.lock: e.draft, e.draft_all, e.draft_end = apple.split(), apple.split(), self.now(); e._update()
        time.sleep(rest); e.closed = True
        self.finals = [v for k, v, _ in self.got if k == "final"]; self.when = next((w for k, _, w in self.got if k in ("final", "nothing")), None)
    def now(self): return time.monotonic() - self.t0
    def voice(self, on): n = self.now(); self.ears.result("voice", {"on": on, "at": n - (0.06 if on else 0.16), "now": n})
    def write(self, line):
        ask, text = json.loads(line), self.answers.pop(0)
        threading.Timer(0.05, lambda: self.ears.result("whisper", {"id": ask["id"], "text": text, "sure": self.sure, "seconds": 1.0})).start()
    def flush(self): pass


front[0] = chrome
trials = {"open": ("Open Notes.", -0.26), "paste": ("Paste it.", -0.35), "late": ("Make this brighter.", -0.3, 0.7, "make this brighter", 0.3), "never": ("Make this brighter.", -0.3, 0.7),
          "wild": ("Open Notes.", -0.6), "short": ("Open Notes.", -0.3, 0.2), "close": ("Close the window.", -0.3), "send": ("Send it.", -0.3), "cough": ("The.", -0.1, 0.3), "sure": ("Scroll down.", -0.05),
          "on": ("Make this", -0.3, 0.6, "make this brighter", 0.1, 1.6, "Make this brighter.")}
heard = {}
def play(name): heard[name] = Heard(*trials[name])
threads = [threading.Thread(target=play, args=(n,)) for n in trials]; [t.start() for t in threads]; [t.join() for t in threads]
h = heard
check("“Open Notes.” read without certainty, and nobody else heard it yet: done at once", h["open"].finals == ["Open Notes."] and h["open"].when < 0.75, h["open"].got)
check("“Paste it.” too", h["paste"].finals == ["Paste it."], h["paste"].got)
check("a sentence that is no command waits for the second recognizer, and is kept", h["late"].finals == ["Make this brighter."], h["late"].got)
check("... and comes to nothing when it stays silent", h["never"].finals == [] and h["never"].got[-1][0] == "nothing" and h["never"].when < 1.3, h["never"].got)
check("a wild guess is not done", h["wild"].finals == [], h["wild"].got)
check("nor what was too short to be said", h["short"].finals == [], h["short"].got)
check("what closes or sends needs more than that", h["close"].finals == [] and h["send"].finals == [], (h["close"].got, h["send"].got))
check("a lone “The.” is a noise, at once", h["cough"].finals == [] and h["cough"].when < 0.5, h["cough"].got)
check("what was read well goes as before", h["sure"].finals == ["Scroll down."] and h["sure"].when < 0.5, h["sure"].got)
check("you went on while it waited: the whole sentence counts", h["on"].finals == ["Make this brighter."], h["on"].got)

print(f"\nTOTAL {ok} right, {fail} wrong"); sys.stdout.flush(); os._exit(1 if fail else 0)
