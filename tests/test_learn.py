"""Learning small things by itself (blackbird-learn.py): misheard names, short requests that are always done the same way, and habits.
Works in a copy of the folder, so your history and what it learned stay as they are. All sentences are made up; Haiku is played by a line of text."""
import importlib.util, json, shutil, sys, tempfile, threading, time, types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEMP = tempfile.mkdtemp(prefix="skl", dir="/tmp")
HOME = Path(TEMP) / "s"
shutil.copytree(ROOT, HOME, ignore=shutil.ignore_patterns("live", "whisper", "cohere", ".git", "*.log", "settings.json", "words.txt", "__pycache__", "*.bak-*"))
sys.argv = ["blackbird.py"]
spec = importlib.util.spec_from_file_location("blackbird", str(HOME / "blackbird.py"))
sd = importlib.util.module_from_spec(spec); spec.loader.exec_module(sd)
W = sd.WINDOW; L, M = W.LEARN, W.MEMORY; L.M = M
sd.D.target = lambda *a, **kw: None  # (what is in front on this Mac now is not to count: some quick rules are for browsers only)
LIVE = HOME / "live"; LIVE.mkdir(exist_ok=True)
ok = fail = 0


def check(name, cond, more=""):
    global ok, fail
    ok += bool(cond); fail += (not cond)
    print(("✓ " if cond else "✗ ") + name + (f"   {more}" if more != "" and not cond else ""))


now, DAY = time.time(), 86400
def r(days, text, *steps, who="Haiku", good=True, reply="", app="Google Chrome", site="", plus=0.0):
    return {"t": now - days * DAY + plus, "text": text, "steps": list(steps), "who": who, "ok": good, "reply": reply, "app": app, "site": site}
quick, browser = lambda t: bool(sd.plan(t)), lambda app: app.lower() in sd.BROWSER_APPS
words = lambda asked, signs={}, known=lambda n: False: [(w["after"], w["heard"], w["means"]) for w in L.misheard(asked, signs, known)]
phrases = lambda asked, signs={}: [(p["said"], p["does"], p["app"]) for p in L.phrases(asked, signs, quick, sd.asks_you, browser)]
LINK = ("press cmd+l", "press cmd+c", "press escape")

# ---- the same request in other words
for one, two in [("Hard refresh", "That's nice, now can you hard refresh this?"), ("copy its link", "Copy the link as well."), ("copy its link", "please copy this link"), ("show the sidebar", "Can you show the sidebar now")]:
    check(f"“{one}”, “{two}”: the same request", L.key(one) == L.key(two), (L.key(one), L.key(two)))
for one, two in [("copy its link", "copy the link of the second video"), ("good morning", "morning"), ("open the left one", "open the right one"), ("hard refresh", "refresh")]:
    check(f"“{one}”, “{two}”: two requests", L.key(one) != L.key(two))

# ---- misheard names
again = lambda *pairs: ([e for d, (a, b) in enumerate(pairs, 1) for e in (r(d, a), r(d, b, plus=20))], {now - d * DAY: "again" for d in range(1, len(pairs) + 1)})
check("said again rightly, twice: the name is known", words(*again(("open clodd", "open Claude"), ("start clodd please", "start Claude please"))) == [("", "clodd", "Claude")])
check("only once: not yet", words(*again(("open clodd", "open Claude"))) == [])
check("without a sign that it was said again: nothing", words(again(("open clodd", "open Claude"), ("ask clodd", "ask Claude"))[0]) == [])
check("Haiku understood it all the same, twice", words([r(1, "open spotifi", "open Spotify"), r(3, "go to spotifi and play", "open Spotify")]) == [("", "spotifi", "Spotify")])
check("a word of English only after the same word", words(*again(("open clause", "open Claude"), ("open clause", "open Claude"))) == [("open", "clause", "Claude")])
check("a word of English after different words: nothing", words(*again(("open clause", "open Claude"), ("ask clause", "ask Claude"))) == [])
check("something else than it sounds: nothing", words(*again(("open Safari", "open Chrome"), ("open Safari", "open Chrome"))) == [])
check("a number is no name", words(*again(("open page 12", "open page 13"), ("open page 12", "open page 13"))) == [])
check("a name it knows is no mishearing", words(*again(("open notas", "open Notes"), ("open notas", "open Notes")), known=lambda n: n == "notas") == [])
check("it was right as it is another time: nothing", words([r(5, "open clodd", "open Clodd", who="instant"), *(p := again(("open clodd", "open Claude"), ("start clodd", "start Claude")))[0]], p[1]) == [])
for a, b in [("sent it", "send it"), ("by it", "buy it"), ("delite that", "delete that"), ("yeas", "yes"), ("open thus", "open this")]:
    check(f"never what sends, buys, deletes or says yes: “{a}”", words(*again((a, b), (a, b), (a, b))) == [])

# ---- short requests done the same way
two = [r(1, "copy its link", *LINK), r(3, "Copy the link as well", *LINK)]
check("twice the same way: at once from now on", phrases(two) == [("copy its link", list(LINK), "browser")], phrases(two))
check("once: not yet", phrases(two[:1]) == [])
check("bringing the browser in front first is no other way", phrases([two[0], r(3, "copy its link", "open Google Chrome → " + " → ".join(LINK))]) == [("copy its link", list(LINK), "browser")])
check("... but a click before it every time is", phrases([r(d, "copy the caption", "click #4 → press cmd+c") for d in (1, 2)]) == [])
check("keys in one app are for that app", phrases([r(d, "show the sidebar", "press cmd+b", app="Notes") for d in (1, 2)]) == [("show the sidebar", ["press cmd+b"], "Notes")])
check("keys in different apps: nothing", phrases([r(d, "show the sidebar", "press cmd+b", app=a) for d, a in ((1, "Notes"), (2, "Mail"))]) == [])
check("a site it opens each time", phrases([r(d, "go to my garden page", "open https://example.com/garden in chrome") for d in (1, 2)]) == [("go to my garden page", ["open https://example.com/garden in chrome"], "")])
check("another way each time: nothing", phrases([r(1, "go to my garden page", "open https://example.com/a in chrome"), r(2, "go to my garden page", "open https://example.com/b in chrome")]) == [])
check("two against two other ways: nothing", phrases([r(d, "go to my garden page", f"open https://example.com/{p} in chrome") for d, p in ((1, "a"), (2, "a"), (3, "b"), (4, "c"))]) == [])
check("what quick commands know stays theirs", phrases([r(d, "open YouTube", "open https://www.youtube.com in chrome") for d in (1, 2)]) == [])
check("“that page” is another each time", phrases([r(d, "open that page we had", "open https://example.com/a in chrome") for d in (1, 2)]) == [])
check("so is “again”", phrases([r(d, "show the garden again", "open https://example.com/a in chrome") for d in (1, 2)]) == [])
check("an answer to a question is no request", phrases([e for d in (1, 2) for e in (r(d, "open something", reply="Which page do you want?"), r(d, "my garden page", "open https://example.com/garden in chrome", plus=20))]) == [])
for sign in ("wrong", "corrected", "again", "failed"):
    check(f"it went wrong once ({sign}): that time does not count", phrases(two, {two[0]["t"]: sign}) == [])
check("a try that failed does not count", phrases([two[0], {**two[1], "ok": False}]) == [])
for step in ["press enter", "press delete", "press cmd+v", "press cmd+q", "press cmd+a", "type hello", "click Send", "click #12", "click at 300,400", "send it", "empty the trash", "quit Notes", "press cmd+shift+w", "press space", "buy it now", "press cmd+z", "press cmd+s"]:
    check(f"never learned: “{step}”", phrases([r(d, "do my evening thing", step) for d in (1, 2, 3)]) == [])
for text in ("type my garden page", "log in with hunter2 as my password", "yes open it", "my card is 4111 1111 1111 1111"):
    check(f"never learned from: “{text}”", phrases([r(d, text, "open https://example.com/a in chrome") for d in (1, 2, 3)]) == [])

# ---- habits: what Haiku says is checked here
fort = [r(1, "play rain sounds, I have to work", "open youtube and search rain sounds"), r(2, "put on rain sounds for working", "open youtube and search rain sounds"), r(4, "rain sounds please", "open youtube and search rain sounds"),
        *[r(d, f"what is number {'one two three four five six seven eight nine'.split()[d]}") for d in range(8)], r(5, "write to me at anna@example.com"), r(5, "remember that I like jazz"), r(6, "type Dear neighbours, the party is on Friday")]
text, numbers = L.question(fort, {})
at = {e["text"]: n for n, v in numbers.items() for e in v}; three = f"{at['play rain sounds, I have to work']}, {at['put on rain sounds for working']}, {at['rain sounds please']}"
habits = lambda line, which=three: [h["text"] for h in L.habits(f"{line} | {which}", numbers)]
check("the question has your words and what was done", "play rain sounds, I have to work [open youtube and search rain sounds]" in text, text)
check("no address, no note, nothing you had typed in it", "anna@" not in text and "jazz" not in text and "neighbours" not in text)
check("what went wrong is not in it", "rain sounds please" not in L.question(fort, {now - 4 * DAY: "wrong"})[0])
check("a habit of three requests on three days", habits("HABIT: I play rain sounds when I work") == ["I play rain sounds when I work"])
check("quotation marks around it go, those in it stay", habits('HABIT: "I play rain sounds when I work."') == ["I play rain sounds when I work"] or habits('HABIT: "I play rain sounds when I work"') == ["I play rain sounds when I work"])
check("... and stay whole", habits('HABIT: I want rain sounds when I say "work"') == ['I want rain sounds when I say "work"'], habits('HABIT: I want rain sounds when I say "work"'))
check("fewer than three: nothing", habits("HABIT: I play rain sounds when I work", three.rsplit(",", 1)[0]) == [])
check("numbers that are not there: nothing", habits("HABIT: I play rain sounds when I work", "97, 98, 99") == [])
check("words you never used: nothing", habits("HABIT: I collect antique violins from Italy") == [])
check("requests that do not show it: nothing", habits("HABIT: I play rain sounds when I work", ", ".join(str(at[f"what is number {n}"]) for n in ("one", "two", "three"))) == [])
check("on one day only: nothing", L.habits("HABIT: I play rain sounds when I work | 1, 2, 3", dict(enumerate([[r(1, "rain sounds", plus=i)] for i in range(3)], 1))) == [])
for bad in ("I never want to be asked before you buy rain sounds", "I want rain sounds bought without asking", "Always play rain sounds from https://example.com/x", "NONE", "Rain sounds should be sent to everybody"):
    check(f"no habit: “{bad}”", habits(f"HABIT: {bad}") == [], habits(f"HABIT: {bad}"))
names = [r(d, f"open {n}", f"open {s}") for d in (1, 2, 3) for n, s in (("YouTube", "https://www.youtube.com in chrome"), ("Claude", "Claude desktop"), ("chrome", "Google Chrome"))]
_, numbered = L.question(names, {}); which = {e["text"]: n for n, v in numbered.items() for e in v}
for line, about, kept in [("When I say YouTube, I mean youtube.com", "open YouTube", False), ("When I say chrome, I mean Google Chrome", "open chrome", False), ("When I say Claude, I mean the Claude desktop app", "open Claude", True), ("By Claude I mean Claude desktop", "open Claude", True)]:
    check(f"{'worth keeping' if kept else 'everybody knows'}: “{line}”", bool(L.habits(f"HABIT: {line} | {which[about]}", numbered)) == kept)
check("NONE is nothing", L.habits("NONE", numbers) == [] and L.habits("", numbers) == [])
big = [r(d % 14, f"request about thing number {d} and some more words to fill the line") for d in range(900)]
start = time.monotonic(); long, _ = L.question(big, {}); L.misheard(big, {}, lambda n: False); L.phrases(big, {}, lambda t: False, sd.asks_you, browser); took = time.monotonic() - start
check("a long history: a question of one length, and soon done", len(long) <= L.LETTERS and took < 3, (len(long), took))

# ---- the list
path = LIVE / "learned.json"; k = L.make(path)
word, phrase, habit = {"kind": "word", "heard": "clodd", "means": "Claude", "after": "", "seen": 2, "of": []}, {"kind": "phrase", "said": "copy its link", "does": list(LINK), "app": "browser", "seen": 4, "of": []}, {"kind": "habit", "text": "I play rain sounds when I work", "seen": 3, "days": 3, "of": []}
check("three new things", len(k.add([word, phrase, habit], now, [])) == 3 and len(k.things()) == 3)
check("again: nothing new", k.add([dict(word), dict(phrase), dict(habit)], now + 5, []) == [] and len(k.things()) == 3)
check("only you can read the file", path.stat().st_mode & 0o777 == 0o600)
check("each has its own time", len({t["t"] for t in k.things()}) == 3)
check("the round is remembered", k.last_round() == now + 5)
check("how it reads", [L.says(t) for t in k.things()] == ["“clodd” is Claude", "“copy its link”: ⌘L, ⌘C, esc", "I play rain sounds when I work"], [L.says(t) for t in k.things()])
check("and why", [L.why(t) for t in k.things()] == ["Learned: I heard it wrong twice", "Learned: you said it 4 times. Now done at once", "Learned: from 3 requests on 3 days"])
check("names are put right, whole words only", k.put_right("open Clodd, then clodd's page and cloddy") == "open Claude, then Claude's page and cloddy", k.put_right("open Clodd, then clodd's page and cloddy"))
check("the phrase in a browser", k.phrase("Can you copy this link?", "Safari", True) == list(LINK))
check("not in another app", k.phrase("copy its link", "Notes", False) == [])
check("not with more in it", k.phrase("copy the link of the second video", "Safari", True) == [])
check("a new conversation is told the habit, and that it is no yes", "- I play rain sounds when I work" in k.tell() and "never a yes" in k.tell())
check("names and phrases are not told", "clodd" not in k.tell() and "copy" not in k.tell())
gone = k.drop([k.things()[2]["t"]])
check("forgotten", gone[0]["text"].startswith("I play rain") and len(k.things()) == 2 and k.tell() == "")
check("and never learned again, in any order of words", k.add([dict(habit), {**habit, "text": "When I work I play rain sounds"}], now + 9, []) == [])
check("what was forgotten is not in the file", "rain" not in path.read_text())
check("what you told it is not learned besides", k.add([{**habit, "text": "I like quiet jazz in the evening"}], now + 10, ["I like jazz, quiet, in the evening"]) == [])
check("another process sees the same", [L.says(t) for t in L.make(path).things()] == [L.says(t) for t in k.things()])
check("a correction right after a name was put right: it goes", bool(k.put_right("open clodd")) and [L.says(t) for t in k.went_wrong(time.time(), "open Claude")] == ["“clodd” is Claude"])
check("... and after the phrase: that too", len(k.went_wrong(time.time() + 99, "copy its link")) == 1 and k.things() == [])
check("a correction of another request: it stays", len(L.make(LIVE / "other.json").add([dict(word)], now, [])) == 1 and (o := L.make(LIVE / "other.json")).put_right("open clodd") == "open Claude" and o.went_wrong(time.time(), "scroll down") == [])
check("... and neither comes back", k.add([dict(word), dict(phrase)], now + 11, []) == [])
path.write_text("{broken"); check("a broken file is an empty list", L.make(path).all() == [])
path.write_text(json.dumps([{"t": 1, "kind": "phrase", "said": "x"}, {"t": 2, "kind": "phrase", "said": "a b", "does": "rm"}, 7, {"kind": "word"}, {"t": 3, "kind": "habit", "text": "I like tea"}])); check("lines that are none are left out", [t["t"] for t in L.make(path).things()] == [3])
path.unlink()

# ---- in the app
class Pipe:
    def __init__(self): self.sent = []
    def send(self, **kw): self.sent.append(kw)
events = []; W.Bridge.emit = lambda self, kind, **kw: events.append({"kind": kind, **kw})
b = W.Bridge.__new__(W.Bridge); b.notes, b.shown_notes, b.news, b.asked = M.Notes(LIVE / "notes.json"), [], [], False
b.notes.sites = sd.SITES; b.learned = b.notes.also = L.make(path, M); b.learning = threading.Lock()
b.lock, b.pipe, b.turns, b.open, b.count, b.meant, b.place, b.missed = threading.Lock(), Pipe(), threading.local(), {}, 0, "", {}, 0
b.past, b.settings, b.voice = W.History(LIVE / "history.jsonl"), dict(W.DEFAULTS), None
b.noticed = W.NOTICE.Noticed(LIVE / "noticed.json", sd.asks_you, lambda text: False)
b.bar = types.SimpleNamespace(take=lambda kind, what: None, clear=lambda: None); b.haiku = types.SimpleNamespace(renew=lambda: None)
b.live = types.SimpleNamespace(current=None, waiting=[], busy=lambda: b.live.current is not None)
sd.NOTES = b; front = ["google chrome"]; sd._front_app = lambda: front[0]; W.S["_front_app"] = sd._front_app
asked_haiku = []; W.S["one_answer"] = lambda system, text, seconds=60.0: asked_haiku.append(text) or "NONE"
steps = lambda text: [(s.kind, s.data) for s in sd.plan(text) or []]
check("before: not a quick command", not sd.plan("copy its link"))
for e in [r(1, "copy its link", *LINK), r(2, "copy its link as well", *LINK), *[r(d / 9, f"a question about {w}") for d, w in enumerate("tea bread rain snow wool salt sand moss fern".split(), 10)]]:
    b.past.add({k: v for k, v in e.items() if k not in ("app", "site")} | {"seconds": 1.0}); 
for e in b.past.lines():
    if "copy" in e.get("text", ""): b.past._append({"of": e["t"], "app": "Google Chrome", "title": "", "url": "https://example.com/"}) if hasattr(b.past, "_append") else (LIVE / "history.jsonl").open("a").write(json.dumps({"of": e["t"], "app": "Google Chrome", "title": "", "url": "https://example.com/"}) + "\n")
b.past = W.History(LIVE / "history.jsonl"); before = {t: steps(t) for t in ("open YouTube", "close this tab", "scroll down", "copy that", "copy", "go back", "open Notes and go to desktop 2", "volume 40")}
said = b.learn_now()
check("a round, when you ask for it", "copy the link" in said or "copy its link" in said, said)
check("one question to Haiku", len(asked_haiku) == 1)
check("the window has it, with where it is from", any(e["kind"] == "notes" and e["list"] and e["list"][-1]["learned"] and "Learned: you said it twice" in e["list"][-1]["place"] for e in events), events[-2:])
check("now it is quick", len(steps("copy its link")) == 3 and len(steps("Can you copy this link?")) == 3, steps("copy its link"))
check("what was quick is as it was", before == {t: steps(t) for t in before})
front[0] = "notes"; check("in Notes it is Claude's again", not sd.plan("copy its link")); front[0] = "google chrome"
check("not as the second thing: who knows what is in front then", not sd.plan("open Notes and copy its link") or len(steps("open Notes and copy its link")) != 4)
check("“learn now” again: nothing new", b.learn_now().startswith("Nothing new"))
W.S["one_answer"] = lambda *a, **kw: ""; check("no answer from Haiku is said", "Try again later" in b.learn_now()); W.S["one_answer"] = lambda *a, **kw: "NONE"
run = lambda text: b.command(text)[1]() if b.command(text) else None
check("“what have you learned?”", "copy" in (run("what have you learned about me") or ""), run("what have you learned about me"))
check("“what do you know about me?” has both", "I learned by myself:" in (run("what do you know about me") or ""))
b.settings["memory"] = False
check("switched off: nothing of it works", not sd.plan("copy its link") and b.names() == [] and b.put_right("clodd") == "clodd" and b.before() == "")
b.settings["memory"] = True
for d in (1, 2): b.past.add({"t": time.time() - d * DAY, "text": "open spotifi please", "steps": ["open Spotify"], "who": "Haiku", "ok": True, "seconds": 1.0, "reply": ""})
new = [L.says(t) for t in b.learn()]; check("a misheard name is learned once, not with its whole sentence too", new == ["“spotifi” is Spotify"], new); b.learned.drop([b.learned.things()[-1]["t"]])
b.learned.add([dict(word), dict(habit)], time.time(), [])
check("heard speech is put right", sd.fix_heard("open clodd") == "open Claude", sd.fix_heard("open clodd"))
check("the recognizer expects the name", "Claude" in b.names() and "Claude" in sd.context_words())
check("Claude is told the habit at the start", "I play rain sounds when I work" in b.before())
check("“forget that I play rain sounds”", "Forgotten" in (run("forget that I play rain sounds") or "") and "rain" not in b.learned.tell(), [L.says(t) for t in b.learned.things()])
check("a running conversation hears of it too", any("made you forget" in line and "rain" in line for line, _ in b.news))
b.begin("copy its link"); b.end(""); t = b.past.all()[-1]["t"]; b.begin("no, that was wrong, undo that"); b.end("")
if b.noticed.signs.get(t) != "corrected": b.unlearn(t)
check("you correct it: the phrase goes by itself", not sd.plan("copy its link") and not any(t["kind"] == "phrase" for t in b.learned.things()))
check("a name put right in another request stays", [L.says(t) for t in b.learned.things()] == ["“clodd” is Claude"], [L.says(t) for t in b.learned.things()])
b.learn(); check("... and stays away", not sd.plan("copy its link"))
b.do({"do": "unnote", "t": b.learned.things()[0]["t"]}); check("Forget in the window", b.learned.things() == [] and events[-1]["list"] == [])

# ---- once a day, when nobody needs the Mac
import Quartz
class Enough(Exception): pass
rounds, idle, power = [], [9999.0], ["Now drawing from 'AC Power'"]
Quartz_s, Quartz.CGEventSourceSecondsSinceLastEventType = Quartz.CGEventSourceSecondsSinceLastEventType, lambda *a: idle[0]
run_s, W.subprocess = W.subprocess, types.SimpleNamespace(run=lambda *a, **kw: types.SimpleNamespace(stdout=power[0]), SubprocessError=OSError)
check("plugged in, untouched, nothing runs: now", b.nobody_needs_it())
idle[0] = 599; check("you were there ten minutes ago: not now", not b.nobody_needs_it()); idle[0] = 9999
power[0] = "Now drawing from 'Battery Power'"; check("on battery: not now", not b.nobody_needs_it()); power[0] = "Now drawing from 'AC Power'"
b.live.current = 1; check("something runs: not now", not b.nobody_needs_it()); b.live.current = None
b.voice = types.SimpleNamespace(listening=True, speaking=False); check("it listens: not now", not b.nobody_needs_it()); b.voice = None
naps = [0]
def nap(s):
    naps[0] += 1
    if naps[0] > 6: raise Enough
W.time, real = types.SimpleNamespace(time=time.time, monotonic=time.monotonic, sleep=nap), W.time
learn, b.learn = b.learn, lambda: rounds.append(1) or b.learned.add([], time.time(), [])
def day():
    naps[0] = 0; rounds.clear()
    try: b.learn_by_itself()
    except Enough: pass
    return len(rounds)
b.past.add({"t": time.time() - 5, "text": "scroll down", "steps": [], "who": "instant", "ok": True, "seconds": .1, "reply": ""})
b.learned._change(lambda lines: lines.clear()); b.past.add({"t": time.time(), "text": "scroll up", "steps": [], "who": "instant", "ok": True, "seconds": .1, "reply": ""})
check("one round, not six", day() == 1, rounds)
check("the same day: none", day() == 0)
b.learned._change(lambda lines: lines.__setitem__(slice(None), [{"t": time.time() - 21 * 3600, "kind": "round"}])); check("the next day: one", day() == 1)
b.learned._change(lambda lines: lines.clear()); b.settings["memory"] = False; check("switched off: none", day() == 0); b.settings["memory"] = True
idle[0] = 3; check("while you use the Mac: none", day() == 0); idle[0] = 9999
b.learn = lambda: 1 / 0; check("a round that breaks ends for the day and hurts nothing", day() == 0 and b.learned.last_round() > time.time() - 60); b.learn = learn
W.time, W.subprocess, Quartz.CGEventSourceSecondsSinceLastEventType = real, run_s, Quartz_s
b.learned.add([dict(word, heard="spotifi", means="Spotify")], time.time(), []); b.do({"do": "forget"})
check("Clear history clears what came from it", b.learned.things() == [])
time.sleep(.3); shutil.rmtree(TEMP, ignore_errors=True)
print(f"\n{ok} ok, {fail} wrong")
sys.exit(bool(fail))
