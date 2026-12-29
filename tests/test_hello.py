"""A greeting gets one word back, at once, without Claude, next to the animation; everything that asks for something goes its usual way.
Offline, nothing is drawn on the screen."""
import importlib.util, json, shutil, subprocess, sys, tempfile, threading, time, types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.argv = ["blackbird.py"]
spec = importlib.util.spec_from_file_location("blackbird", str(ROOT / "blackbird.py"))
sd = importlib.util.module_from_spec(spec); spec.loader.exec_module(sd)
W = sd.WINDOW
sd.D.target = lambda *a, **kw: None; sd._front_app = lambda: ""; sd.in_front = lambda: ("", "")
ok = fail = 0


def check(name, cond, more=""):
    global ok, fail
    ok += bool(cond); fail += (not cond)
    print(("✓ " if cond else "✗ ") + name + (f"   {str(more)[:300]}" if more != "" and not cond else ""))


# ---- what is a greeting
for text, want in {"Hello": "Hello", "hello?": "Hello", "Hi there!": "Hello", "Hey": "Hello", "Hey Blackbird": "Hello", "Hello, Blackbird.": "Hello", "hello hello": "Hello", "Hello again": "Hello", "Hi. Hi.": "Hello",
                   "Good morning": "Good morning", "good evening, blackbird": "Good evening"}.items():
    check(f"“{text}” is one", sd.greets(text) == want, sd.greets(text))
for text in ("Hello, open Chrome", "hi, how are you?", "hey, can you hear me", "say hello to Anna", "type hello", "Hello world", "Hello Anna", "good night", "Blackbird", "hey what's up", "write hi", "hello in Spanish", "thanks", "", "high", "good morning everyone", "hello kitty wallpaper"):
    check(f"“{text}” is none", sd.greets(text) == "", sd.greets(text))
check("after it, a breath is enough", sd.end_pause("Hello") == 0.6 and sd.end_pause("hello and") > 0.6, sd.end_pause("Hello"))


# ---- what blackbird does with it
class NoHaiku:
    acted = stalled = False; trace = {}
    def __getattr__(self, name): return lambda *a, **k: None
class Lines:
    def __init__(self): self.out = []
    def line(self, text): self.out.append(str(text))
    clear = live = only_log = lambda self, *a: None
asked, said, turns, lines = [], [], [], Lines()
gate = threading.Event(); gate.set()
def handle(text, *a, **k): asked.append(text); gate.wait(5); return ""
live = sd.Live(handle, NoHaiku(), lines)
live.on_begin = lambda text, spoken=False: turns.append(["begin", text, spoken]); live.on_end = lambda reply: turns.append(["end", reply])
live.voice = types.SimpleNamespace(say=said.append, hush=lambda: None, listening=True, ears=None, current="", speaking=False)
def until(what, seconds=2.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if what(): return True
        time.sleep(0.005)
    return bool(what())
def new(): asked.clear(); said.clear(); turns.clear(); lines.out.clear(); live.asked_at = 0.0; sd.LAST.update(reply="")
def hears(whole, clauses=None):
    """Word by word, each reading twice, as the recognizer brings it."""
    new(); c = sd.Clauses(lambda clause, part_of, first: live.submit(clause, heard=True, part_of=part_of, first=first)); words = whole.split()
    for n in range(1, len(words) + 1): c.partial(" ".join(words[:n])); c.partial(" ".join(words[:n]))
    c.final(whole); until(lambda: not live.busy(), 1); time.sleep(0.03)
t = time.perf_counter(); new(); live.submit("Hello", heard=True); took = time.perf_counter() - t
check("said: one word back", turns == [["begin", "Hello", True], ["end", "Hello"]] and said == ["Hello"], (turns, said))
check(f"... at once ({took * 1000:.1f} ms)", took < 0.05)
check("... and Claude is not asked", asked == [] and not live.busy(), asked)
new(); live.submit("hello"); check("typed: the same", [x[-1] for x in turns] == [False, "Hello"] and asked == [], (turns, asked))
hears("Hello."); check("heard word by word: once", said == ["Hello"] and asked == [], (said, asked))
hears("Hey Blackbird"); check("“Hey Blackbird” is answered, too", said == ["Hello"] and asked == [], (said, asked))
hears("Blackbird"); check("... its name alone is not", said == [] and asked == [], (said, asked))
hears("Hello. Tell me a story about bees."); check("in front of a request: only the request", said == [] and len(asked) == 1 and "bees" in asked[0], (said, asked))
hears("Hello, tell me a story about bees."); check("... also in one breath", said == [] and len(asked) == 1 and "bees" in asked[0], (said, asked))
hears("Tell me a story about bees. Hello."); check("... and behind one", said == [] and len(asked) >= 1 and not any(sd.greets(a) for a in asked), (said, asked))
hears("Hi, how are you?"); check("a question goes to Claude", said == [] and len(asked) == 1 and "how are you" in asked[0], (said, asked))
new(); live.asked_at = time.monotonic(); sd.LAST.update(reply="What should I write to Anna?"); live.submit("Hello", heard=True); until(lambda: asked, 1)
check("“What should I write?” … “Hello”: that is the text", asked == ["Hello"] and said == [], (asked, said)); until(lambda: not live.busy())
new(); live.asked_at = then = time.monotonic(); sd.LAST.update(reply="This is not saved. Close it?"); live.submit("Hello", heard=True)
check("“Close it?” … “Hello”: the question still waits", said == ["Hello"] and asked == [] and live.asked_at == then, (said, asked))
new(); gate.clear(); live.submit("tell me a story about bees", heard=True); until(lambda: asked, 1); live.submit("Hello", heard=True)
check("while it works: answered, and the work goes on", said == ["Hello"] and live.busy() and len(asked) == 1, (said, asked)); gate.set(); until(lambda: not live.busy())
new(); live.taking = {"at": time.monotonic(), "send": False}; live.submit("Hello", heard=True); time.sleep(0.05)
check("while you dictate it is text", said == [] and [t for t in turns if t == ["end", "Hello"]] == [], (said, turns)); live.taking = None; until(lambda: not live.busy())
ahead = []; live.haiku.prefetch = lambda *a, **k: ahead.append(a); live.compose = lambda text, extra="": text; new(); live._think_ahead("Hello", object()); check("Claude gets no head start for it", ahead == [], ahead)

# ---- where you see it
TEMP = Path(tempfile.mkdtemp(prefix="blackbird-hello-")); sd.LIVE_DIR = TEMP
b = W.Bridge.__new__(W.Bridge); b.notes, b.shown_notes, b.news, b.asked, b.place, b.meant = W.MEMORY.Notes(TEMP / "notes.json"), [], [], False, {}, ""
b.learned = b.notes.also = W.LEARN.make(TEMP / "learned.json", W.MEMORY)
b.lock, b.pipe, b.shown, b.turns, b.open, b.count = threading.Lock(), types.SimpleNamespace(write=lambda text: len(text), flush=lambda: None), False, threading.local(), {}, 0
b.past, b.settings, b.live = W.History(TEMP / "history.jsonl"), dict(W.DEFAULTS), types.SimpleNamespace(busy=lambda: False, waiting=[], parts=[], job=None, current=None)
b.voice = types.SimpleNamespace(listening=True, speaking=False, ears=object(), listener=None); b.haiku = types.SimpleNamespace(now=types.SimpleNamespace(NAME="Haiku"))
b.noticed = W.NOTICE.Noticed(TEMP / "noticed.json", sd.asks_you, lambda text: text.startswith(sd.PIECE)); sd.BRIDGE = b
b.bar = W.Bar(b); told = []; b.bar.tell = lambda **what: told.append(what); b.bar.works = lambda: True
def greeted(text="Hello", reply="Hello"):
    told.clear(); b.begin(text, spoken=True); b.line(f"  💬 {reply}"); b.end(reply); b.bar.draw(); return [x["text"] for x in told if x.get("text") and b.bar.sent["shown"] and b.bar.sent["plain"]]
check("next to the animation", greeted() == ["Hello"], told)
check("... in its color and place, for a moment", b.bar.sent["color"] == b.settings["glow_color"] and b.bar.sent["spot"] == b.settings["glow_spot"] and b.bar.card[3] - time.monotonic() < 1.7, b.bar.sent)
b.begin("open notes", spoken=True); b.bar.draw(); check("gone as soon as you ask for something", not b.bar.sent["shown"], b.bar.sent); b.end("")
b.begin("what is it"); b.end("A page about bees."); b.bar.draw(); check("an answer looks the same", b.bar.sent["shown"] and b.bar.sent["plain"] and b.bar.sent["text"] == "A page about bees", b.bar.sent)
b.bar.clear(); b.begin("close it"); b.end("This is not saved. Close it?"); greeted(); check("a question that waits stays there", b.bar.sent["shown"] and b.bar.sent["buttons"] == ["Yes", "No"], b.bar.sent); b.bar.clear(); b.bar.draw()
b.settings["glow"] = False; check("without the animation: the same word", greeted() == ["Hello"] and b.bar.sent["alone"] is True, b.bar.sent)
b.settings.update(W.DEFAULTS); b.settings["bar"] = True; b.bar.clear(); greeted(); check("with the bar, which shows every step: in there", b.bar.sent["shown"] and b.bar.sent["text"] == "Hello" and not b.bar.sent["plain"], b.bar.sent)
b.settings.update(W.DEFAULTS); b.bar.clear(); b.settings["answers"] = False; check("“Show answers” off: nothing", greeted() == [] and not b.bar.sent["shown"], told); b.settings.update(W.DEFAULTS)
kept = [e for e in b.past.all() if sd.greets(e.get("text", ""))]
check("a greeting is nothing to remember", kept and all(e.get("off") for e in kept) and "Hello" not in W.MEMORY.left_off(b.past.going_on(), time.time(), sd.PIECE), kept[:2])
check("... nor a sign that something went wrong, however often you say it", not b.noticed.signs, b.noticed.signs)

# ---- how it looks
if shutil.which("swiftc") and (binary := sd.swift_binary(ROOT / "blackbird-bar.swift", ROOT / "blackbird-bar")):
    def drawn(**what):
        picture = TEMP / "word.png"; done = subprocess.run([str(binary), "--word", str(picture)], input=json.dumps(what) + "\n", text=True, capture_output=True, timeout=20)
        if done.returncode: return None
        from PIL import Image
        return Image.open(picture).convert("L")
    try:
        def written(**what):
            """Where the words stand (there is nothing else above the shape): their pixels, two to a point, and how wide the picture is."""
            page = drawn(spot="bottom", dark=True, **what)
            return page and [(x, y) for x in range(page.size[0]) for y in range(int(page.size[1] * 0.48)) if page.getpixel((x, y)) > 120], page and page.size[0]
        across = lambda dots: max(x for x, _ in dots) - min(x for x, _ in dots)
        upper = lambda dots: min(y for _, y in dots)
        hello, wide = written(text="Hello")
        if hello is not None:
            check("the word is over the shape, in the middle, and small", hello and upper(hello) > 180 and abs(sum(x for x, _ in hello) / len(hello) - wide / 2) < 12 and across(hello) < 90, (len(hello), wide))
            long, _ = written(text="A page about bees and how they find their way home in the evening")
            check("what is longer stands in lines over it, never wider than the room for it", upper(long) < upper(hello) - 30 and across(long) < 600, (upper(long), across(long)))
            asks, _ = written(text="Send it?", buttons=["Yes", "No"])
            check("a question has its answers below it, as words too", upper(asks) < upper(hello) - 30 and sum(1 for x, y in asks if y > upper(hello) - 4) > 60, upper(asks))
            pale = drawn(text="Hello", dark=False, spot="bottom"); check("on something light it is dark", pale.crop((0, 100, wide, 240)).getextrema()[0] < 110)
    except ImportError:
        print("(no Pillow: the pictures were skipped)")
shutil.rmtree(TEMP, ignore_errors=True)
print(f"\n{ok} ok, {fail} wrong"); sys.stdout.flush()
import os; os._exit(bool(fail))
