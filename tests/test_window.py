"""blackbird's own window, without the app: the lines of JSON, making way, saved commands, history, and the build of Blackbird.app.
Works in a copy of the folder, so your settings and history stay as they are."""
import importlib.util, json, os, plistlib, queue, shutil, socket, subprocess, sys, tempfile, threading, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEMP = tempfile.mkdtemp(prefix="skw", dir="/tmp")  # (a socket's path must be short)
HOME = Path(TEMP) / "s"
shutil.copytree(ROOT, HOME, ignore=shutil.ignore_patterns("live", "whisper", "cohere", ".git", "*.log", "settings.json", "__pycache__", "*.bak-*"))
sys.argv = ["blackbird.py"]
spec = importlib.util.spec_from_file_location("blackbird", str(HOME / "blackbird.py"))
sd = importlib.util.module_from_spec(spec); spec.loader.exec_module(sd)
W = sd.WINDOW
ok = fail = 0


def check(name, cond, more=""):
    global ok, fail
    ok += bool(cond); fail += (not cond)
    print(("✓ " if cond else "✗ ") + name + (f"   {more}" if more and not cond else ""))


# ---- what a printed line is
for line, kind in [("  \033[2m 0.02s\033[0m  ⚡ open YouTube", "step"), ("  \033[2m 1.40s\033[0m  🧠 done", "says"), ("  0.61s  👁 33 lines", "screen"),
                   ("  ⏹ stopped", "stopped"), ("  ✗ no such app", "error"), ("  💬 It is 5.", "answer"), ("  🔑 signed out", "signed_out"), ("  ↻ again", "note")]:
    found = W.meaning(line)
    check(f"{kind}: {line.strip()[-14:]}", found and found["kind"] == kind and "\033" not in found["text"], found)
check("the time of a step is a number", W.meaning("   0.02s  ⚡ open YouTube") == {"kind": "step", "at": 0.02, "text": "open YouTube", "who": "instant"})
check("what the panel shows another way is left out", not any(W.meaning(x) for x in ("› open youtube", "🎙 open", "  🎙 listening", "🔈 hello", "", "   ")))
line = sd.Said("  x", kind="step", who="Haiku", text="click a")
check("a line that says what it is stays a line of text", line == "  x" and isinstance(line, str) and line.what["who"] == "Haiku")

# ---- saved commands
SAVED = W.clean_saved([{"name": "Movie night", "text": "open youtube\n\n volume 40 "}, {"name": "", "text": "open gmail"}, {"name": "empty", "text": " "}])
check("a command without text is not kept, one without a name gets one", [s["name"] for s in SAVED] == ["Movie night", "open gmail"])
for said in ("Movie night", "movie night.", "run movie night", "Start my movie night!", "please run movie night"):
    check(f"“{said}” is the saved command", W.saved_lines(said, SAVED) == ["open youtube", "volume 40"])
for said in ("play movie night on netflix", "what is movie night", "movie", "open movies"):
    check(f"“{said}” is not", W.saved_lines(said, SAVED) is None)

# ---- history
past = W.History(HOME / "live" / "history.jsonl")
check("no history yet", past.all() == [])
for i in range(W.HISTORY_MOST + 20): past.add({"text": f"request {i}", "reply": "ünïcode"})
check("the newest are kept", len(past.all()) == W.HISTORY_MOST and past.all()[-1]["text"] == f"request {W.HISTORY_MOST + 19}")
check("only you can read it", oct(past.path.stat().st_mode & 0o777) == "0o600")
with past.path.open("a") as f: f.write('{"text": "half a li')
check("half a line does no harm", len(past.all()) == W.HISTORY_MOST - 1 or past.all()[-1]["text"].startswith("request"))
past.clear()
check("cleared", past.all() == [] and not past.path.exists())


# ---- making way: a stand-in for the app
class App:
    def __init__(self, folder, obeys=True):
        self.folder, self.obeys, self.heard = folder, obeys, []
        self.state = {"pid": os.getpid(), "shown": True, "key": True, "pass": False, "box": [100, 200, 440, 120]}
        folder.mkdir(exist_ok=True)
        path = folder / "window.sock"; path.unlink(missing_ok=True)
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM); self.sock.bind(str(path))
        self.write(); threading.Thread(target=self.run, daemon=True).start()

    def write(self):
        new = self.folder / "w.new"; new.write_text(json.dumps(self.state)); new.replace(self.folder / "window.json")

    def run(self):
        while True:
            word = self.sock.recv(64).decode(); self.heard.append(word)
            if self.obeys:
                time.sleep(0.004); self.state["key" if word == "yield" else "pass"] = word == "pass"; self.write()


P = sd.PANEL
(HOME / "live" / "window.json").unlink(missing_ok=True)
t = time.perf_counter()
for _ in range(1000): P.give_way(); P.let_through(1, 1)
each = (time.perf_counter() - t) / 2000 * 1e6
check(f"without the app it costs next to nothing ({each:.0f} millionths of a second)", each < 100)
app = App(HOME / "live")
t = time.perf_counter(); gave = P.give_way(); took = (time.perf_counter() - t) * 1000
check(f"the panel gives the keyboard back ({took:.0f} ms)", gave and app.heard == ["yield"] and took < 80)
P.give_way()
check("asked only when it has the keyboard", app.heard == ["yield"])
P.let_through(50, 50); P.let_through(300, 500)
check("a click beside the panel asks nothing", app.heard == ["yield"])
P.let_through(300, 250)
check("a click on its place goes through", app.heard == ["yield", "pass"] and P.state()["pass"])
P.let_through(301, 251)
check("a second click right after it does not ask again", app.heard == ["yield", "pass"])
app.state.update(shown=False, key=True); app.write()
check("a hidden panel is not in the way", P.give_way() and P.state() == {} and len(app.heard) == 2)
app.state.update(shown=True, key=True, pid=999999); app.write()
check("nor is one of an app that has ended", P.state() == {} and P.give_way())
app.state.update(pid=os.getpid()); app.write(); app.obeys = False
try: P.give_way(); kept = False
except RuntimeError: kept = True
check("if it keeps the keyboard, nothing is typed", kept)
app.obeys = True; app.state.update(key=False); app.write()


class Hand:
    def __init__(self): self.did = []
    def move(self, x, y): self.did.append(("move", x, y))
    def click(self, x, y): self.move(x, y); self.did.append(("click", x, y))
    def drag(self, a, b, duration=0): self.did.append(("drag", a, b))
    def scroll(self, amount): self.did.append(("scroll", amount))


hand = Hand(); app.heard.clear(); app.state["pass"] = False; app.write(); P.passed = -1e9
polite = W.polite(W.polite(hand, P), P)
polite.click(300, 250)
check("the ordinary mouse asks first, once", polite is hand and hand.did == [("move", 300, 250), ("click", 300, 250)] and app.heard == ["pass"], app.heard)
app.heard.clear(); app.state["pass"] = False; app.write(); P.passed = -1e9
polite.drag((10, 10), (300, 250), duration=1); polite.scroll(3)
check("also at the end of a drag", app.heard[:1] == ["pass"] and hand.did[-2:] == [("drag", (10, 10), (300, 250)), ("scroll", 3)])
(HOME / "live" / "window.json").unlink()

# starting up is no reason to take the keyboard: you may be typing already
app.heard.clear(); app.state.update(shown=True, key=True); app.write()
server = subprocess.Popen([sys.executable, "-I", str(HOME / "blackbird.py"), "--mcp"], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
time.sleep(2.5); alive = server.poll() is None; server.stdin.close()
try: server.wait(3)
except subprocess.TimeoutExpired: server.kill()
check("starting up leaves the keyboard with the panel", alive and app.heard == [], (alive, app.heard))
(HOME / "live" / "window.json").unlink()


# ---- blackbird.py --app: JSON in, JSON out
class Talk:
    def __init__(self):
        self.proc = subprocess.Popen([sys.executable, "-I", str(HOME / "blackbird.py"), "--app", "--dry-run"], stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, bufsize=1)
        self.lines, self.bad = queue.Queue(), []
        threading.Thread(target=self.read, daemon=True).start()

    def read(self):
        for line in self.proc.stdout:
            try: self.lines.put(json.loads(line))
            except ValueError: self.bad.append(line)

    def say(self, **what): self.proc.stdin.write(json.dumps(what) + "\n")

    def until(self, test, seconds=8):
        got, end = [], time.monotonic() + seconds
        while time.monotonic() < end:
            try: got.append(self.lines.get(timeout=0.2))
            except queue.Empty: continue
            if test(got[-1]): return got
        return got + [{"kind": "never"}]


talk = Talk()
got = talk.until(lambda e: e["kind"] == "words")
check("it says it is ready, with settings and history", {"ready", "settings", "history", "words"} <= {e["kind"] for e in got})
check("names without the file's comments", "#" not in got[-1]["text"])
talk.say(do="ask", text="open youtube")
got = [e for e in talk.until(lambda e: e["kind"] == "end") if e["kind"] in ("begin", "note", "step", "end")]
check("a request begins and ends", [e["kind"] for e in got] == ["begin", "note", "end"] and got[0]["id"] == got[-1]["id"] == got[1]["turn"], got)
talk.say(do="preview", n=7, text="open safari and tell me what is on the page")
got = talk.until(lambda e: e["kind"] == "preview")[-1]
check("before you send: what happens at once, and who does the rest", got["n"] == 7 and got["steps"] and got["rest"] and got["who"] == "Sonnet", got)
talk.say(do="preview", n=8, text="build a snowman in blender")
got = talk.until(lambda e: e["kind"] == "preview")[-1]
check("Blender is for Opus", got.get("who") == "Opus", got)
talk.say(do="saved", list=[{"name": "Movie night", "text": "open youtube\nvolume 40"}])
got = talk.until(lambda e: e["kind"] == "settings")[-1]
check("a command is saved", got["saved"] == [{"name": "Movie night", "text": "open youtube\nvolume 40"}], got)
talk.say(do="ask", text="run movie night")
got = talk.until(lambda e: e["kind"] == "end") + talk.until(lambda e: e["kind"] == "end")
check("its name runs each request in order", [e["text"] for e in got if e["kind"] == "begin"] == ["open youtube", "volume 40"], got)
talk.say(do="set", name="speak", value=False)
check("a setting is kept", talk.until(lambda e: e["kind"] == "settings")[-1]["speak"] is False and json.loads((HOME / "settings.json").read_text())["speak"] is False)
talk.say(do="set", name="saved", value=True); talk.say(do="set", name="nonsense", value=True); talk.say(do="set", name="voice", value="yes")
talk.proc.stdin.write("not json\n[1,2]\n"); talk.say(do="unheard of"); talk.say(do="preview", n="x", text="y")
got = talk.until(lambda e: e["kind"] == "problem")
check("nonsense changes nothing and stops nothing", got[-1]["kind"] == "problem" and not any(e["kind"] == "settings" for e in got) and talk.proc.poll() is None)
talk.say(do="new")
got = talk.until(lambda e: e["kind"] == "renewed")
check("a new conversation empties the chat", got[-1]["kind"] == "renewed" and not any(e["kind"] == "end" for e in got), got)
talk.say(do="words", text="GothamChess\n\n  Magnus ")
got = talk.until(lambda e: e["kind"] == "words")[-1]
check("names are saved, the file's comments stay", got["text"] == "GothamChess\nMagnus" and (HOME / "words.txt").read_text().startswith("#"))
talk.say(do="hello")
got = [e for e in talk.until(lambda e: e["kind"] == "history") if e["kind"] == "history"][-1]["list"]
check("the history has what you asked, not “start over”", [e["text"] for e in got] == ["open youtube", "open youtube", "volume 40"], got)
talk.say(do="forget")
check("and can be cleared", talk.until(lambda e: e["kind"] == "history")[-1]["list"] == [])
t = time.monotonic(); talk.proc.stdin.close()
try: talk.proc.wait(5)
except subprocess.TimeoutExpired: talk.proc.kill()
check(f"it ends when the app does ({time.monotonic() - t:.1f} s)", talk.proc.returncode == 0, talk.proc.returncode)
check("every line was JSON", talk.bad == [], talk.bad[:2])

# ---- a microphone that is still starting
import types
voice = types.SimpleNamespace(listening=True, ears=None, listener=None, speaking=False, engine="")
state = W.Bridge.state(types.SimpleNamespace(live=None, voice=voice, quiet=lambda: True))
check("the page is told that the window does not come up by itself", state["quiet"] is True)
check("the key counts while the microphone is still starting", state["listening"] and not state["voice"], state)

# ---- macOS has not allowed clicks and keys (2026-12-23: Opus "built" a snowman, no key arrived, and blackbird said you had left)
asked, tried, printed = [], [], []
sent, real_may = [], sd.may_control
sd.may_control = lambda: False
real_locked, sd.screen_locked = sd.screen_locked, lambda: False
sd.Desktop.runtime = property(lambda s: types.SimpleNamespace(get_actuator=lambda: tried.append("hands")))
def refused(do):
    try: do()
    except sd.NotAllowed as exc: return str(exc)
check("no key or click is even tried", "Accessibility" in (refused(lambda: sd.D.actuator) or "") and not tried, tried)
check("building in Blender is not begun", "Accessibility" in (refused(sd.BUILD.ready) or ""))
check("an instant command says why it did nothing", sd.run_fast([sd._type("hello")], printed.append) == sd.BLOCKED and not printed, printed)
check("... and opening something still works", sd.run_fast([sd.Step("open x", lambda: tried.append("opened"), kind="say")], lambda l: None) is None and tried == ["opened"], tried)
minds = sd.Minds()
check("nobody thinks ahead about a drawing", minds.prefetch("draw a snowman in blender", "x") is False)
real_front, sd.in_front = sd.in_front, lambda: ("Blender", "")
check("a plain question goes to Haiku, also with Blender in front", minds.route("what is 12 times 12?") is minds.haiku)
sd.in_front = real_front
t = time.monotonic(); sd.run_fast([sd._type("hello")], printed.append)
check("it says so at once", time.monotonic() - t < 0.2, time.monotonic() - t)
runs, real_run, real_which = [], W.subprocess.run, W.S
W.subprocess = types.SimpleNamespace(run=lambda what, **k: (runs.append(what), types.SimpleNamespace(returncode=0))[1], SubprocessError=subprocess.SubprocessError)
check("Fix clears Blackbird's own old answer", W.clear_old_answer("accessibility") and runs == [["/usr/bin/tccutil", "reset", "Accessibility", W.APP_ID]], runs)
runs.clear(); W.clear_old_answer("microphone"); W.clear_old_answer("anything else")
check("... and nothing but that", runs == [], runs)
sd.may_control = lambda: True
check("a permission you gave is never cleared", W.clear_old_answer("accessibility") is False and runs == [], runs)
W.subprocess = subprocess
check("with the permission the hands are there", sd.BLOCKED != sd.run_fast([sd.Step("x", lambda: sd.D.runtime.get_actuator(), kind="say")], lambda l: None) and "hands" in tried)
sd.may_control, sd.screen_locked = real_may, real_locked
check("the voice says the words in quotation marks too", sd.speakable('Say "go on" when **you** want') == "Say go on when you want", sd.speakable('Say "go on"'))

# ---- the page
page, script = (ROOT / "window" / "index.html").read_text(), (ROOT / "window" / "app.js").read_text()
import re
ids = set(re.findall(r'id="([\w-]+)"', page))
used = set(re.findall(r'\$\("([\w-]+)"\)', script))
check("every part the script asks for is in the page", used <= ids, used - ids)
icons = set(re.findall(r'icon\("(\w+)"\)', script)) | set(re.findall(r'#i-(\w+)', page))
check("every icon is there", {f"i-{name}" for name in icons} <= ids, icons)
check("names from the screen are never put in as HTML", not re.search(r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|eval\(", script))
check("the page may load nothing from elsewhere", "default-src 'none'" in page and "http" not in script.replace("http://www.w3.org/2000/svg", ""))
dots, bar = (ROOT / "window" / "glow.js").read_text(), (ROOT / "blackbird-bar.swift").read_text()
offered = {name: tuple(re.findall(rf'name="{name}" value="(\w+)"', page)) for name in W.CHOICES}
check("the settings offer every choice of the animation, and no other", offered == W.CHOICES, offered)
number = lambda text: [[int(c, 16) for c in re.findall(r"(?:0x|#)([0-9a-fA-F]{6})", tones)] for tones in re.findall(r'\w+"?: \[((?:"?(?:0x|#)[0-9a-fA-F]{6}"?,? ?){4})\]', text)]
check("the same colors in the settings and on the screen", len(number(dots)) == 6 and number(dots) == number(bar), (number(dots), number(bar)))
strong = lambda text: re.findall(r'"?(gentle|lively|strong)"?: [\[(]([\d.]+), ([\d.]+), ([\d.]+)[\])]', text)
check("the same strengths in the window and on the screen", len(strong(dots)) == 3 and [[name, *map(float, by)] for name, *by in strong(dots)] == [[name, *map(float, by)] for name, *by in strong(bar)], (strong(dots), strong(bar)))
sums = lambda text: re.sub(r"\s|float|vec|u\.|look\.", "", text)
same = ["*(.09*(.5+.5*L)+.08*L*sn(p*1.15+T*.9))", ".4*V+.75*mix(P[i],P[i+1]", "wave*(.06*(.5+.5*L)+.09*L*sn(p*1.1+T*.9))", ".655+.045*more+.01*V", ".65+.03*more+.075*v*(1.+.7*wave)", ".755+.045*more"]
check("the shape in the window is moved as the one on the screen is", all(part in sums(dots) for part in same), [part for part in same if part not in sums(dots)])
check("the picture part keeps to the rules as well", not re.search(r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|eval\(|https?:", dots))
if node := shutil.which("node", path=f"{Path.home()}/.local/bin:{os.environ.get('PATH', '')}"):
    done = subprocess.run([node, "--check", "--input-type=module"], input=script, capture_output=True, text=True)
    check("the script has no mistakes in its form", done.returncode == 0, done.stderr[-200:])
    done = subprocess.run([node, "--check", "--input-type=module"], input=dots, capture_output=True, text=True)
    check("nor has the one with the animation", done.returncode == 0, done.stderr[-200:])

# ---- the page at work, in Safari's engine but without a window
if shutil.which("swiftc"):
    app, source = (ROOT / "blackbird-app.swift").read_text(), (ROOT / "tests" / "page.swift").read_text()
    files = app[app.index("final class Files"):app.index("/// Datagrams on a Unix socket")]
    (Path(TEMP) / "page.swift").write_text(source.replace("// FILES:", files + "\n//"))
    done = subprocess.run(["swiftc", "-O", "-swift-version", "5", "-parse-as-library", "-o", f"{TEMP}/page", f"{TEMP}/page.swift"], capture_output=True, text=True)
    check("the page's stand-in for the app builds", done.returncode == 0, done.stderr[-400:])

    def page_says(*lines):
        """What the page sends when these events come in, and what the scripts among them answer."""
        lines = [line if isinstance(line, str) else json.dumps(line) for line in lines]
        proc = subprocess.Popen([f"{TEMP}/page", str(ROOT)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
        proc.stdin.write("\n".join([*lines, "js await new Promise(done => later(done, 250)); return JSON.stringify({wrong})"]) + "\n"); proc.stdin.flush()
        said = []
        for line in proc.stdout:
            said.append(json.loads(line))
            if str(said[-1].get("result", "")).startswith('{"wrong"'):
                break
        proc.stdin.close(); proc.wait(5)
        return said

    small, key = {"kind": "mode", "full": False}, {"kind": "shown", "on": True, "keys": True}
    chosen = {"kind": "settings", **W.DEFAULTS}
    hears = lambda on, quiet: {"kind": "state", "listening": on, "busy": False, "speaking": False, "quiet": quiet}
    hides = {"app": "hide"}
    said = page_says(small, chosen, hears(True, True), key, hears(False, True), "js return waits.includes(8000)")
    check("the window you opened stays, though listening went on and off again", hides not in said, said)
    check("... for as long as you like", {"result": False} in said or {"result": 0} in said, said)
    check("... and nothing in the page went wrong", json.loads(said[-1]["result"]) == {"wrong": []}, said[-1])
    said = page_says(small, chosen | {"popup": True}, hears(True, False), key, hears(False, False))
    check("the window that comes up with fn twice goes with it, if you said nothing", hides in said, said)
    said = page_says({"kind": "mode", "full": True}, chosen, "js document.querySelector('nav [data-view=settings]').click(); document.querySelector('#glow [value=dune]').click(); document.querySelector('#glow [value=sage]').click(); document.querySelector('#glow [value=strong]').click(); return document.querySelectorAll('#glow [type=radio]:checked').length")
    check("a shape, a color and how strongly it moves, chosen in the settings, come to blackbird", [x for x in said if x.get("do") == "set"] == [{"do": "set", "name": "glow_shape", "value": "dune"}, {"do": "set", "name": "glow_color", "value": "sage"}, {"do": "set", "name": "glow_motion", "value": "strong"}] and {"result": 4} in said, said)

    full, see = {"kind": "mode", "full": True}, "js const see = id => { const e = document.querySelector(id); return !!e && e.checkVisibility(); }; return JSON.stringify(%s)"
    answer = lambda said, at=0: [json.loads(x["result"]) for x in said if isinstance(x.get("result"), str) and x["result"][:1] in "[{" and not x["result"].startswith('{"wrong"')][at]
    turn = lambda n, text, reply: [{"kind": "begin", "id": n, "text": text}, {"kind": "step", "turn": n, "at": .3, "who": "Haiku", "tool": "look", "text": "x"}, {"kind": "end", "id": n, "reply": reply, "seconds": 1.4, "ok": True, "stopped": False}]
    said = page_says(full, chosen, *turn(1, "First thing", "Done."), *turn(2, "Second thing", "Done too."), see % "[...document.querySelectorAll('.asked')].map(e => e.checkVisibility())",
                     see % "[see('.turn:last-child .steps')]", "js document.querySelector('.turn:last-child .took').click()", see % "[see('.turn:last-child .steps'), document.querySelector('.turn:last-child .took').getAttribute('aria-expanded')]")
    check("only what you asked last is in the window", answer(said) == [False, True], said)
    check("the steps are there when you want them", answer(said, 1) == [False] and answer(said, 2) == [True, "true"], said)
    said = page_says(full, chosen, *turn(1, "Empty the trash", "Delete all 3 for good?"), "js document.querySelector('.answers .main').click()")
    check("a question has its Yes", any(x.get("do") == "ask" and x.get("text") == "Yes" for x in said), said)
    long = "The sky is blue because air molecules scatter the short blue waves of sunlight far more than the long red ones."
    cut = turn(1, "Why is the sky blue", long); cut[-1]["short"] = "Air molecules scatter the short blue waves…"
    text = see % "[document.querySelector('.reply').textContent]"
    said = page_says(full, chosen, *cut, text, "js document.querySelector('.reply').click()", text, "js document.querySelector('.reply').click()", text)
    check("an answer is a few words; a click shows all of it, another one the few again", [answer(said, n)[0] for n in range(3)] == [cut[-1]["short"], long, cut[-1]["short"]], said)
    rights = {"kind": "permissions", "accessibility": True, "screen": True, "microphone": True, "login": False}
    said = page_says(full, chosen, rights, "js document.querySelector('nav [data-view=settings]').click()", see % "[document.querySelectorAll('#permissions li').length, see('#composer'), see('#mic')]",
                     rights | {"microphone": False}, see % "[document.querySelectorAll('#permissions li').length, see('#setup-count')]")
    check("the settings say nothing of what macOS already allows", answer(said) == [0, False, True], said)
    check("... only what is missing", answer(said, 1) == [1, True], said)
    said = page_says(full, chosen, see % "[see('nav [data-view=watching]')]", {"kind": "watches", "list": [{"id": 1, "text": "tell me when it is done", "until": 1800000000, "timer": False}]}, see % "[see('nav [data-view=watching]')]")
    check("Watching is there only while something is watched", answer(said) == [False] and answer(said, 1) == [True], said)
    said = page_says(full, chosen, "js document.querySelector('#words').value = 'Figma'; document.querySelector('#words').dispatchEvent(new Event('change'))")
    check("the names are kept without a button", any(x.get("do") == "words" and x.get("text") == "Figma" for x in said), said)
    said = page_says(full, chosen | {"glow_color": "sage"}, see % "[getComputedStyle(document.documentElement).getPropertyValue('--tone').trim()]")
    check("the one color in the window is the one you chose for the shape", answer(said)[0].lower().count("#") == 2 and answer(said)[0] != "light-dark(#2f4a63, #cfe0ee)", said)
    wide = see % "[...document.querySelectorAll('footer, #composer')].map(e => Math.round(e.getBoundingClientRect().width))"
    said = page_says(small, chosen, wide, full, *turn(1, "First thing", "Done."), wide)
    check("from small to large, the text field is as wide as its place", all(a == b > 200 for a, b in (answer(said), answer(said, 1))), said)
    past = {"kind": "history", "list": [{"t": 1700000000.123456, "text": "open clod", "reply": "", "seconds": .4, "ok": True, "sign": "again"}, {"t": 1700000005.5, "text": "open Claude", "reply": "", "seconds": .4, "ok": True},
                                        {"t": 1700000009.25, "text": "open Notes", "reply": "", "seconds": .4, "ok": True, "sign": "fine"}]}
    rows = see % "[[...document.querySelectorAll('#past li')].map(e => e.querySelector('strong').textContent + '|' + (e.querySelector('.sign')?.textContent ?? '') + '|' + e.querySelector('.wrong').getAttribute('aria-pressed')), see('#only'), document.querySelector('#only').textContent]"
    history, only = "js document.querySelector('nav [data-view=history]').click()", "js document.querySelector('#only').click()"
    said = page_says(full, chosen, past, history, rows, only, rows, "js document.querySelector('#past .wrong').click()", {"kind": "noticed", "t": 1700000000.123456, "sign": ""}, rows, {"kind": "noticed", "t": 1700000005.5, "sign": "corrected"}, rows)
    check("the history says what went wrong, and why", answer(said) == [["open Notes||false", "open Claude||false", "open clod|You said it again|true"], True, "What went wrong 1"], said)
    check("... only that, if you want", answer(said, 1)[0] == ["open clod|You said it again|true"], said)
    check("... and you can say that it was not wrong", {"do": "wrong", "t": 1700000000.123456, "on": False} in said and answer(said, 2) == [["open Notes||false", "open Claude||false", "open clod||false"], False, "What went wrong 0"], said)
    check("... something noticed later comes in", answer(said, 3)[1:] == [True, "What went wrong 1"] and answer(said, 3)[0][1] == "open Claude|You corrected it|true", said)
    # what it repairs in itself
    base = {"kind": "repair", "doing": "", "note": "", "ready": None, "faults": 0, "done": [], "week": "", "worse": ""}
    line = {"id": "7", "what": "“Close the window” closes the whole window", "tests": 5486, "requests": 586}
    rows = see % "[...document.querySelectorAll('#repairs li')].map(e => [...e.querySelectorAll('strong,small,button')].map(x => x.textContent).join('|'))"
    push, alerts = (lambda words: f"js [...document.querySelectorAll('#repairs button')].find(b => b.textContent === '{words}').click()"), see % "[...document.querySelectorAll('#alerts p:first-child')].map(e => e.textContent)"
    said = page_says(full, chosen, past, base | {"ready": line}, alerts, history, rows, alerts, push("Not now"), base | {"faults": 3}, rows, only, rows, push("Repair"), base | {"doing": "Testing 3 of 34"}, rows, push("Stop"),
                     base | {"ready": line}, rows, push("Install"), base | {"done": [{"id": "7", "what": line["what"], "t": 1700000000}], "week": "This week 4 of 80 went wrong", "worse": "7"}, rows, alerts, push("Take back"))
    check("a repair is ready: said once above, with Install", answer(said) == ["Repaired: “Close the window” closes the whole window"], said)
    check("... in the history it stands in the list, and only there", answer(said, 1) == ["“Close the window” closes the whole window|Passed 5,486 tests and your last 586 requests|Install|Not now"] and answer(said, 2) == [], said)
    check("... Not now, and it is gone; faults are offered only under What went wrong", {"do": "repair_drop"} in said and answer(said, 3) == [] and len(answer(said, 4)) == 1 and answer(said, 4)[0].startswith("Repair what went wrong|") and answer(said, 4)[0].endswith("|Repair"), said)
    check("Repair, how it goes, and Stop", {"do": "repair"} in said and answer(said, 5) == ["Repairing|Testing 3 of 34|Stop"] and {"do": "repair_stop"} in said, said)
    check("Install, then it can be taken back", {"do": "repair_install", "id": "7"} in said and answer(said, 7)[0].startswith("“Close the window” closes the whole window|Repaired on ") and answer(said, 7)[0].endswith("|Take back") and answer(said, 7)[1] == "This week 4 of 80 went wrong" and {"do": "repair_back", "id": "7"} in said, said)
    check("more goes wrong since then: it says so", answer(said, 8) == ["More goes wrong since this repair: “Close the window” closes the whole window"], said)
    known = {"kind": "notes", "list": [{"t": 5.25, "text": "I like jazz", "place": ""}, {"t": 6.5, "text": "This is my usual playlist", "place": "Rain and <b>Thunder</b>"}]}
    saved, listed = "js document.querySelector('nav [data-view=saved]').click()", see % "[[...document.querySelectorAll('#notes li')].map(e => e.innerText.replace(/\\s*\\n\\s*/g, '|')), document.activeElement.textContent, document.querySelector('#l-notes').checkVisibility()]"
    said = page_says(full, chosen, saved, listed, known, listed, "js document.querySelector('#notes button').focus(); document.querySelector('#notes button').click()", {"kind": "notes", "list": known["list"][:1]}, listed, {"kind": "notes", "list": []}, listed)
    check("what it knows about you: nothing yet, and how to change that", answer(said)[0] == ["Say “remember that …” and I keep it here. What I learn by myself comes here, too."] and answer(said)[2], said)
    check("... the newest first, with its page, as text only", [x.split("|Forget")[0] for x in answer(said, 1)[0]] == ["This is my usual playlist|Rain and <b>Thunder</b>", "I like jazz"], said)
    check("... Forget forgets that one, and the keyboard goes on with the next", {"do": "unnote", "t": 6.5} in said and len(answer(said, 2)[0]) == 1 and answer(said, 2)[1] == "Forget" and answer(said, 3)[1] == "What I know about you", said)
    shown = see % "[...document.querySelectorAll('#past h2, #past .sum, #past strong')].map(e => e.textContent)"
    field = "js document.querySelector('#find').value = 'TENT'; document.querySelector('#find').dispatchEvent(new Event('input'))"
    old = {"t": 1600000000.5, "text": "open the tents page", "reply": "", "seconds": .4, "ok": True}
    said = page_says(full, chosen, past, history, {"kind": "days", "days": {time.strftime("%Y-%m-%d", time.localtime(1700000000)): "Opened Claude and Notes."}}, shown, field, {"kind": "found", "text": "TENT", "list": [old]}, shown,
                     "js document.querySelector('#find').value = ''; document.querySelector('#find').dispatchEvent(new Event('input'))", shown)
    check("a day has its sentence, once", answer(said)[1:] == ["Opened Claude and Notes.", "open Notes", "open Claude", "open clod"], said)
    check("the search field asks for older ones", {"do": "find", "text": "TENT"} in page_says(full, chosen, past, history, field))
    check("... and shows them", answer(said, 1)[1:] == ["open the tents page"], said)
    check("... only as long as you search", len(answer(said, 2)) == 5 and "null" not in answer(said, 2), said)
    over = [{"kind": "begin", "id": 1, "text": "open clod"}, {"kind": "end", "id": 1, "t": 1700000001.75, "reply": "Done.", "seconds": 1.4, "ok": True, "stopped": False}]
    pressed = see % "[document.querySelector('.turn .wrong').getAttribute('aria-pressed'), document.querySelector('.turn .wrong').textContent]"
    said = page_says(full, chosen, *over, pressed, "js document.querySelector('.turn .wrong').click()", {"kind": "noticed", "t": 1700000001.75, "sign": "wrong"}, pressed, "js document.querySelector('.turn .wrong').click()", "js document.querySelector('.turn .acts button').click()")
    check("Wrong is next to the answer", answer(said) == ["false", "Wrong: open clod"] and {"do": "wrong", "t": 1700000001.75, "on": True} in said and answer(said, 1)[0] == "true", said)
    check("... a second click takes it back", {"do": "wrong", "t": 1700000001.75, "on": False} in said, said)
    check("Again says that you wanted it again", {"do": "ask", "text": "open clod", "again": True} in said, said)
    said = page_says(small, chosen, *turn(1, "First thing", "Done."), "js await new Promise(done => later(done, 300))")
    check("the small window says how high it is", [x for x in said if x.get("app") == "height" and 88 <= x["value"] < 260], said)

# ---- building the app
if shutil.which("swiftc"):
    built, said = Path(TEMP) / "Blackbird.app", []
    check("the app builds", W.build_app(built, said.append) == 0 and (built / "Contents" / "MacOS" / "Blackbird").exists(), said)
    check("its signature holds", subprocess.run(["codesign", "--verify", "--strict", str(built)], capture_output=True).returncode == 0)
    facts = plistlib.loads((built / "Contents" / "Info.plist").read_bytes())
    check("it says why it wants the microphone, and has an icon", facts["NSMicrophoneUsageDescription"] and facts["LSUIElement"] and (built / "Contents" / "Resources" / "Blackbird.icns").stat().st_size > 10000)
    before = (built / "Contents" / "MacOS" / "Blackbird").stat().st_ino
    check("unchanged, it is not built again: macOS keeps its permissions", W.build_app(built, said.append) == 0 and "up to date" in said[-1]
          and (built / "Contents" / "MacOS" / "Blackbird").stat().st_ino == before)
shutil.rmtree(TEMP, ignore_errors=True)
print(f"\n{ok} ok, {fail} wrong")
sys.exit(bool(fail))
