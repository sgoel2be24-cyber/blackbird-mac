"""Noticing when blackbird got you wrong (blackbird-notice.py): what counts as a sign, what does not, and that it costs nothing.
Works in a copy of the folder, so your history and what was noticed stay as they are. All sentences are made up."""
import importlib.util, json, shutil, sys, tempfile, threading, time, types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEMP = tempfile.mkdtemp(prefix="skn", dir="/tmp")
HOME = Path(TEMP) / "s"
shutil.copytree(ROOT, HOME, ignore=shutil.ignore_patterns("live", "whisper", "cohere", ".git", "*.log", "settings.json", "__pycache__", "*.bak-*"))
sys.argv = ["blackbird.py"]
spec = importlib.util.spec_from_file_location("blackbird", str(HOME / "blackbird.py"))
sd = importlib.util.module_from_spec(spec); spec.loader.exec_module(sd)
W, N = sd.WINDOW, sd.WINDOW.NOTICE
ok = fail = 0


def check(name, cond, more=""):
    global ok, fail
    ok += bool(cond); fail += (not cond)
    print(("✓ " if cond else "✗ ") + name + (f"   {more}" if more and not cond else ""))


# ---- said again
for one, two in [("open YouTube", "open you tube"), ("open clod", "open Claude"), ("click the blue button", "click on the blue button please"), ("open Claude", "open the Claude desktop app"),
                 ("play lofi music", "play lo-fi music"), ("Mark this page.", "mark this page"), ("could you open the calender", "open the calendar"), ("send it", "send it now")]:
    check(f"“{one}”, “{two}”: said again", N.said_again(one, two))
for one, two in [("click the second video", "click the third video"), ("scroll down", "scroll down"), ("close tab", "close this tab"), ("open YouTube", "open Gmail"), ("volume 40", "volume 50"),
                 ("draw a circle", "draw another circle"), ("turn on wifi", "turn off wifi"), ("open Notes", "open Notes and write a list"), ("open Safari", "close Safari"), ("next song", "next song"),
                 ("go to desktop 2", "go to desktop 3"), ("make it red", "make it blue"), ("open Notes", "what is in Notes about the garden and the house and the car"), ("", "open Notes"), ("the", "the")]:
    check(f"“{one}”, “{two}”: something else", not N.said_again(one, two))

# ---- corrected
for text in ("no the other one", "No, not that", "I said open Notes", "that's wrong", "That was not what I wanted.", "undo that", "wrong one", "not that one", "No I meant the left one", "I didn't ask for that"):
    check(f"“{text}” corrects", N.corrects(text))
for text in ("no", "no problem", "no thanks", "notes", "open the wrong turn video", "undo", "nobody", "not now", "no more", "that is right", "no that's fine", "open YouTube", ""):
    check(f"“{text}” does not", not N.corrects(text))

# ---- in a row of requests
LIVE = HOME / "live"; LIVE.mkdir(exist_ok=True)
def fresh(name="noticed.json"):
    (LIVE / name).unlink(missing_ok=True)
    seen = N.Noticed(LIVE / name, sd.asks_you, lambda text: text.startswith(sd.PIECE)); seen.look_back([])
    return seen
def did(t, text, **more): return {"t": t, "text": text, "seconds": 0.4, "ok": True, "who": "instant", "reply": "", **more}
def row(*requests):
    seen = fresh()
    return [seen.after(did(*r[:2], **(r[2] if len(r) > 2 else {}))) for r in requests][-1]
check("you say it again: the first one went wrong", row((100., "open clod"), (105., "open Claude")) == {100.: "again"})
check("... a minute later it is a new request", row((100., "open clod"), (165., "open Claude")) == {})
check("... counted from its end, not from its beginning", row((100., "open clod", {"seconds": 50}), (170., "open Claude")) == {100.: "again"})
check("... not when you had said both before the first was over", row((100., "open clod"), (100.41, "open Claude")) == {})
check("... nor with a click on Again", row((100., "open the calendar"), (105., "open the calendar", {"meant": True})) == {})
check("... nor after “stop”", row((100., "open the calendar", {"stopped": True}), (105., "open the calendar")) == {})
check("you correct it: the first one went wrong", row((100., "open the calendar"), (104., "no the other one")) == {100.: "corrected"})
check("... but “no, the red one” to a question is an answer", row((100., "delete the file", {"reply": "The blue one or the red one?"}), (104., "no the red one")) == {})
check("it says itself that it could not", row((100., "open the calendar", {"ok": False})) == {100.: "failed"})
check("... not when you stopped it", row((100., "open the calendar", {"ok": False, "stopped": True})) == {})
check("a piece of what you are still telling is nothing by itself", row((100., "draw a house"), (103., sd.PIECE + "draw a house", {"ok": False})) == {})
slow = {"who": "Haiku", "seconds": 2.0}
check("slow twice: nothing yet", row((100., "tidy the desk", slow), (900., "tidy the desk", slow)) == {})
check("slow three times: worth being made quick", row((100., "tidy the desk", slow), (900., "Tidy the desk, please", slow), (1700., "tidy the desk", slow)) == {1700.: "slow"})
check("... and it is marked once, the last time", row((100., "tidy the desk", slow), (900., "tidy the desk", slow), (1700., "tidy the desk", slow), (2500., "tidy the desk", slow)) == {1700.: "", 2500.: "slow"})
check("Opus takes its time: that is no sign", row(*[(100. + 800 * i, "build a lamp", {"who": "Opus", "seconds": 60}) for i in range(4)]) == {})
check("broken lines do no harm", fresh().after({"text": "x"}) == {} and fresh().after({"t": "x", "text": None}) == {})

# ---- what you say yourself counts
seen = fresh(); seen.after(did(100., "open clod")); seen.mark(100., False)
check("you said it was fine: that stays", seen.after(did(105., "open Claude")) == {} and seen.signs == {100.: "fine"})
seen.mark(100., True); check("you say it was wrong", seen.on([did(100., "a"), did(101., "b")]) == [did(100., "a", sign="wrong"), did(101., "b")])
stored = json.loads(seen.path.read_text())
check("kept without a word of yours, for your eyes only", stored == {"100.0": "wrong"} and oct(seen.path.stat().st_mode & 0o777) == "0o600", stored)
again = N.Noticed(seen.path, sd.asks_you, lambda text: False); again.look_back([did(100., "open clod"), did(200., "x", ok=False)])
check("the next time it starts it knows them, and looks for no old ones", again.signs == {100.: "wrong"})
check("... but knows what was before", again.after(did(203., "x y")) == {} and again.before["t"] == 203.)
seen.clear(); check("cleared with the history", not seen.path.exists() and seen.signs == {})
first = N.Noticed(LIVE / "first.json", sd.asks_you, lambda text: False); first.look_back([did(100., "open clod"), did(105., "open Claude"), did(200., "open it", ok=False)])
check("the very first time it looks through your history", first.signs == {100.: "again", 200.: "failed"} and first.path.exists())
for text in ("not json", "[]", '{"x": "again"}', '{"5.0": "strange"}'):
    first.path.write_text(text); check(f"a broken file does no harm: {text}", N.Noticed(first.path, sd.asks_you, lambda text: False).signs == {})

# ---- Claude could not be had: no mistake of blackbird's
check("no internet, or your plan's limit: no sign", row((100., "open the chart", {"ok": False, "away": True}), (300., "open the map", {"ok": False, "reply": "You've hit your session limit · resets 5pm"}), (500., "x", {"ok": False, "reply": "Claude cannot be reached: there is no internet connection."})) == {})
check("... another failure still is one", row((100., "open the chart", {"ok": False, "reply": "I found no chart."})) == {100.: "failed"})
marked = fresh("marked.json"); marked.signs = {100.: "failed", 200.: "failed", 300.: "wrong"}; marked._save()
marked.look_back([did(100., "a", ok=False, reply="You've hit your 5-hour limit · resets 5pm"), did(200., "b", ok=False, reply="No such page"), did(300., "c", ok=False, reply="You've hit your 5-hour limit · resets 5pm")])
check("those marked before are taken off; what you marked stays", marked.signs == {200.: "failed", 300.: "wrong"} and json.loads(marked.path.read_text()) == {"200.0": "failed", "300.0": "wrong"}, marked.signs)

# ---- it costs nothing
many = [did(100. + 7 * i, f"open the page about number {'abcdefghij'[i % 10] * 5} in the list of things", **(slow if i % 3 else {})) for i in range(2000)]
old = fresh(); t = time.perf_counter(); old.look_back(many); each = (time.perf_counter() - t) / 2000 * 1e6
check(f"a look takes {each:.0f} millionths of a second", each < 500)
t = time.perf_counter()
for i in range(50): old.after(did(20000. + 5 * i, "open clod" if i % 2 else "open Claude"))
each = (time.perf_counter() - t) / 50 * 1000; check(f"... with writing it down, {each:.1f} thousandths", each < 20)

# ---- in the window's Python side
class Pipe:
    def write(self, text): events.extend(json.loads(line) for line in text.splitlines())
    def flush(self): pass
events = []
b = W.Bridge.__new__(W.Bridge); b.notes, b.shown_notes, b.news, b.asked = W.MEMORY.Notes(Path(TEMP) / "notes.json"), [], [], False
b.learned = b.notes.also = W.LEARN.make(Path(TEMP) / "learned.json", W.MEMORY)
b.lock, b.pipe, b.turns, b.open, b.count, b.meant, b.place = threading.Lock(), Pipe(), threading.local(), {}, 0, "", {}
b.past, b.settings, b.noticed, b.voice = W.History(LIVE / "history.jsonl"), dict(W.DEFAULTS), fresh("window.json"), None
b.bar = types.SimpleNamespace(take=lambda kind, what: None, clear=lambda: None); sd.MAC.place_now = lambda: {}
b.live = types.SimpleNamespace(submit=lambda text: ask(text), current=None, waiting=[], busy=lambda: False)
def ask(text, reply="", wrong=False):
    b.begin(text)
    if wrong: b.line("  ✗ no such app")
    b.end(reply)
def later(seconds):
    b.noticed.before["t"] -= seconds
kinds = lambda: [e["kind"] for e in events if e["kind"] in ("end", "noticed")]
ask("open clod"); first = events[-1]["t"]
check("the window learns when a request was", b.past.all()[-1]["t"] == first and "meant" not in b.past.all()[-1], events)
b.noticed.before["t"] = first; shown = dict(b.noticed.before); b.noticed.before["t"] -= 5; ask("open Claude")
check("you say it again: the window is told, after the answer", kinds() == ["end", "end", "noticed"] and events[-1]["sign"] == "again", events)
events.clear(); ask("open the thing", wrong=True); check("what it could not do", events[-1]["kind"] == "noticed" and events[-1]["sign"] == "failed" and events[-1]["t"] == b.past.all()[-1]["t"], events)
check("... and why is kept, for repairing it", b.past.all()[-1]["why"] == "no such app", b.past.all()[-1])
events.clear(); b.begin("open the chart"); b.line(sd.Said("  ✗ Claude cannot be reached", kind="error", text=sd.NO_NET, away=True)); b.end(None)
check("no internet: shown, and no sign", kinds() == ["end"] and events[-1]["short"] == "" and b.past.all()[-1].get("away") is True and "why" not in b.past.all()[-1] and any(e["kind"] == "error" and e["text"] == sd.NO_NET for e in events), (events, b.past.all()[-1]))
events.clear(); b.do({"do": "wrong", "t": first, "on": True}); check("the button Wrong", events == [{"kind": "noticed", "t": first, "sign": "wrong"}] and b.noticed.signs[first] == "wrong", events)
events.clear(); b.do({"do": "wrong", "t": first, "on": False}); check("... and once more: not wrong", events == [{"kind": "noticed", "t": first, "sign": ""}] and b.noticed.signs[first] == "fine", events)
ask("open the calendar"); later(5); events.clear(); b.do({"do": "ask", "text": "open the calendar", "again": True}); check("a click on Again is no sign", kinds() == ["end"] and "meant" not in b.past.all()[-1], events)
later(5); events.clear(); b.do({"do": "ask", "text": "open the calendar"}); check("... the same words typed are one", kinds() == ["end", "noticed"], events)
b.settings["better"] = False; later(5); events.clear(); ask("open the calendar", wrong=True); check("switched off: it notices nothing", kinds() == ["end"], events)
b.watches = None; b.words = lambda new=None: ""; b.state = lambda: {}; events.clear(); b.hello()
listed = next(e["list"] for e in events if e["kind"] == "history")
check("the window gets the history with its signs", [e.get("sign") for e in listed][:3] == ["fine", None, "failed"], listed)
b.book = W.REPAIR.Book(LIVE / "repair"); b.book.change(tried={"wrong open chart": 1.0}, note="x", last=5.0)
b.do({"do": "forget"}); check("Clear history clears this too", not b.noticed.path.exists() and b.past.all() == [] and b.book.read() == {"tried": {}, "note": "", "last": 5.0}, b.book.read())
shutil.rmtree(TEMP, ignore_errors=True)
print(f"\n{ok} ok, {fail} wrong")
sys.exit(bool(fail))
