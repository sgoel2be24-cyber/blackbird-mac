"""What you say is typed, and what you say about typing is not (2026-12-25): "type and send the things that I'm saying" was typed into a chat
and sent, and "open another tab and type my mail in it and then..." typed "my mail in it and then...". The voice code with pretend ears and a
pretend keyboard: no microphone, no Haiku, nothing on your screen."""
import importlib.util, os, sys, threading, time, types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ["BLACKBIRD_PEN"] = "off"
sys.argv = ["blackbird.py"]
spec = importlib.util.spec_from_file_location("blackbird", str(ROOT / "blackbird.py"))
sd = importlib.util.module_from_spec(spec); spec.loader.exec_module(sd)
ok = fail = 0


def check(name, cond, more=""):
    global ok, fail
    ok += bool(cond); fail += (not cond)
    print(("✓ " if cond else "✗ ") + name + (f"   {more}" if more != "" and not cond else ""))


def until(test, seconds=2.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if test(): return True
        time.sleep(0.005)
    return bool(test())


front = types.SimpleNamespace(app="Claude", title="Claude", pid=77, id=1, bundle="", focused=True)
sd.in_front = lambda: (front.app, front.title)
sd.may_control = lambda: True
sd.sound_playing = lambda: False
sd.chime = lambda name: None
sd.EYES = None

# ---- what asks for dictation, and what only begins like it
for text in ["Type what I say.", "type and send the things that I'm saying", "Type and send what I say.", "Type everything I say from now on.", "write what I say", "Write down what I'm saying.", "Can you type what I am saying?",
             "I want you to type what I'm saying", "I want you to type and send what I say", "Start typing what I say.", "start dictation", "Take dictation, please.", "Start typing.", "Type while I talk.", "type as I speak", "type whatever I tell you",
             "Blackbird, type what I say.", "type exactly what I say", "Okay, now type what I'm going to say.", "type out everything that I say", "keep typing what I say", "type all the things I say", "Type what I say in here.", "type what I say until I tell you to stop", "Type what I’m saying and send it."]:
    check(f"asks for dictation: {text}", sd.takes_dictation(text) and sd.plan(text) is None)
for text in ["type what a nice day", "type what I say to him is private", "type what we need is time", "type the things we need for the trip", "type everything is fine", "type my words are few", "type as I said before", "type what I said", "don't type what I say", "stop typing what I say",
             "type when I speak, people listen", "type hello", "type and send I am late", "type and send where is the file", "open Notes", "what did I say", "type all is well", "start typing hello there", "start a new chat", "draw what we talk about", "take notes while I talk", "type I say what I want",
             "write a poem", "write me what I should say to him", "type the text I need is missing"]:
    check(f"does not: {text}", not sd.takes_dictation(text))
for text, want in [("type what I say to him is private", ("what I say to him is private", "")), ("type and send what I say to Sam", ("what I say to Sam", "send?")), ("type and send I am late", ("I am late", "send")), ("type and send what a nice day", ("what a nice day", "send")),
                   ("type what I say", ("", "")), ("type and send the things that I'm saying", ("", "")), ("type what I say: hello there", ("hello there", "")), ("type hello and then...", ("hello", "")), ("type hello and then", ("hello", "")), ("type hello and…", ("hello", "")),
                   ("type see you then", ("see you then", "")), ("type rock and", ("rock and", "")), ("type and then...", ("and then...", "")), ("type wait and see...", ("wait and see...", ""))]:
    check(f"typed: {text}", sd.typed_words(text) == want, sd.typed_words(text))

# ---- how it is cut
def cut(text, going_on=False): return [(p.kind, p.text) for p in sd.spoken_parts(text, going_on)]
for text, want in [
    ("I want you to open another tab and type YouTube in it and then open another tab and type my mail in it and then...", [("fast", "open another tab"), ("fast", "open YouTube"), ("fast", "open another tab"), ("fast", "open my mail")]),
    ("Open another tab and type YouTube in it and then open another tab and type my mail in it and then...", [("fast", "Open another tab"), ("fast", "open YouTube"), ("fast", "open another tab"), ("fast", "open my mail")]),
    ("Open a new tab. Type my mail in there.", [("fast", "Open a new tab"), ("fast", "open my mail")]),
    ("Open a new tab and type github.com and press enter", [("fast", "Open a new tab"), ("fast", "open github.com")]),
    ("Open a new tab and type cats in it and press enter", [("fast", "Open a new tab"), ("type", "type cats and press enter")]),
    ("Open a new tab and type cats", [("fast", "Open a new tab"), ("type", "type cats")]),
    ("Open a new tab and type my mail is not working", [("fast", "Open a new tab"), ("type", "type my mail is not working")]),
    ("Open YouTube and type Gotham Chess in it and then open my mail and uhh...", [("fast", "Open YouTube"), ("type", "type Gotham Chess"), ("fast", "open my mail")]),
    ("Open Notes and type there's a cat in it", [("fast", "Open Notes"), ("type", "type there's a cat in it")]),
    ("Open Notes and type the box and what is in it", [("fast", "Open Notes"), ("type", "type the box and what is in it")]),
    ("Click on the box. Type milk in it.", None),
    ("type my mail in it", [("type", "type my mail in it")]),
    ("Open Claude and type click the red button and then open a new tab and check whether the page is still there", [("fast", "Open Claude"), ("type", "type click the red button and then open a new tab and check whether the page is still there")]),
    ("Open Claude and type make it faster and then open a new tab and look at the page again", [("fast", "Open Claude"), ("type", "type make it faster and then open a new tab and look at the page again")]),
    ("type first save the file and then open Safari and look at the page for me", [("type", "type first save the file and then open Safari and look at the page for me")]),
    ("Type and send the things that I'm saying. The. The. The. The. The. The.", None),
    ("Type what I say. Hello Sam, how are you?", [("fast", "Type what I say"), ("type", "Hello Sam, how are you?")]),
    ("Type what I say. Open Safari.", [("fast", "Type what I say"), ("fast", "Open Safari")]),
    ("Type hello Sam. Stop typing.", [("type", "Type hello Sam")]),
    ("Type hello Sam. Stop typing. Open Safari.", [("type", "Type hello Sam"), ("fast", "Open Safari")]),
    ("Type hello Sam.", [("type", "Type hello Sam.")]),
    ("I want you to type and send what I say.", [("fast", "I want you to type and send what I say")]),
    ("I want you to open the door", [("model", "I want you to open the door")]),
    ("I want you to scroll down", [("fast", "scroll down")]),
]:
    got = cut(text)
    if want: check(f"parts: {text[:70]}", [(k, t.lower()) for k, t in got] == [(k, t.lower()) for k, t in want], got)
check("“type what I say” stands alone, whatever Whisper adds", cut("Type and send the things that I'm saying. The. The. The.")[0] == ("fast", "Type and send the things that I'm saying"), cut("Type and send the things that I'm saying. The. The. The."))
check("in dictated text “I want you to open a new tab” stays text", cut("I want you to open a new tab and look", True) == [("type", "I want you to open a new tab and look")], cut("I want you to open a new tab and look", True))
labels = lambda text: [st.label for st in sd.plan(text) or []]
check("written: a place typed into a new tab is gone to", labels("open another tab and type my mail in it") == ["press cmd+t", "open https://mail.google.com"], labels("open another tab and type my mail in it"))
check("... twice in one request", [l.split("/")[-1] for l in labels("open another tab and type youtube in it and then open another tab and type my mail in it")] == ["press cmd+t", "www.youtube.com", "press cmd+t", "mail.google.com"], labels("open another tab and type youtube in it and then open another tab and type my mail in it"))
check("... anything else is typed, without “in it”", labels("open a new tab and type cats in it") == ["press cmd+t", "type 'cats'"], labels("open a new tab and type cats in it"))
check("Haiku's own steps are taken as written", [st.label for st in sd.split_plan("open a new tab and type youtube", strict=False)[0]] == ["press cmd+t", "type 'youtube'"], [st.label for st in sd.split_plan("open a new tab and type youtube", strict=False)[0]])
front.app = "Google Chrome"; sd.LAST_KIND.update(kind="keys", at=time.monotonic(), new_tab=True); check("“Open a new tab.” … “Type my mail in it.”", cut("Type my mail in it.") == [("fast", "open my mail")], cut("Type my mail in it."))
front.app = "Notes"; check("... not when you went to another app", cut("Type YouTube.")[0][0] == "type", cut("Type YouTube.")); front.app = "Claude"
sd.LAST_KIND.update(at=time.monotonic() - 60); check("... not a minute later", cut("Type my mail in it.")[0][0] == "type"); sd.LAST_KIND.update(kind="", at=0.0, new_tab=False)

# ---- Whisper, stuck where nothing is said
tidy = sd.tidy_reading
for heard, apple, want in [("Type and send the things that I'm saying. The. The. The. The. The. The.", "type and send the things that I'm saying", "Type and send the things that I'm saying."),
                           ("Open the mail from Sam. Thank you. Thank you. Thank you. Thank", "open the mail from Sam", "Open the mail from Sam."), ("Good evening, Sam. Good evening. Good evening. Good evening. Good evening.", "Good evening Sam good evening", "Good evening, Sam. Good evening."),
                           ("type no no no no", "type no no no no", "type no no no no"), ("type ha ha ha ha", "type haha", "type ha ha ha ha"), ("It is very, very, very good", "it is very very very good", "It is very, very, very good"),
                           ("Voice, Voice, Voice, Voice, Voice, Voice, Voice,", "", ""), ("next next next", "", "next next next"), ("Undo. Undo. Undo.", "and do and do and do", "Undo."), ("Scroll down. Undo. Undo. Undo.", "scroll down and do and do", "Scroll down. Undo."),
                           ("Type 0 0 0 0", "type 0000", "Type 0 0 0 0"), ("Open Safari.", "open Safari", "Open Safari."), ("", "", "")]:
    check(f"stuck: {heard[:44]!r} / {apple[:30]!r}", tidy(heard, 9.0, apple) == want, tidy(heard, 9.0, apple))
check("a lone “The.” that only Whisper heard is a noise", not sd.believable("The.", -0.2, "", 0.6) and sd.believable("The.", -0.2, "the", 0.6) and sd.believable("Close.", -0.2, "", 0.6))
sd.MOVED["at"] = time.monotonic(); check("... but in a game a move may come five times", tidy("Left. Left. Left. Left. Left.", 3.0, "") == "Left. Left. Left. Left. Left."); sd.MOVED["at"] = -1e9

# ---- the two sentences of that morning, and what else you may say, word by word through the voice code
class Printer:
    def __init__(self): self.lines = []
    def line(self, text): self.lines.append(str(text))
    def only_log(self, text): pass
    def live(self, text): pass
    def clear(self): pass
class Screen:
    """A text field: what stands in it, what was sent."""
    text, sent, keys = "", [], []
    def press_keys(self, keys):
        if keys == ["backspace"]: Screen.text = Screen.text[:-1]
        elif keys == ["enter"]: Screen.sent.append(Screen.text); Screen.text = ""
        else: Screen.keys.append("+".join(keys))
    def type_text(self, text): Screen.text += text
type(sd.D).actuator = property(lambda self: Screen()); sd.D.target = lambda: front; sd.D.focus_target = lambda: None
sd.before_input = lambda step: None; sd.MAC.in_text_field = lambda: True; sd.MAC.keys_arrived = lambda *a: None; sd.MAC.stands_there = lambda text: Screen.text.endswith(text)
class NoHaiku:
    acted = stalled = False; proc = None; trace = {}
    def __getattr__(self, name): return lambda *a, **k: None
done = []
def handle(text, out, note=""):
    done.append(text)
    if text.lower().rstrip(".") in ("send it", "press enter"): Screen.sent.append(Screen.text); Screen.text = ""; sd.TYPED["text"] = ""
handle.ask = lambda text, out, note="": done.append(f"Haiku: {text}")
handle.compose = lambda text, extra="": text


def ears():
    """Voice as live_main sets it up, with Whisper that has loaded."""
    v = object.__new__(sd.Voice); v.printer = Printer(); v.live = sd.Live(handle, NoHaiku(), v.printer); v.live.voice = v; v.speaker = v.talker = v.backup = None
    v.speaking, v.quiet_since, v.spoken, v.listening, v.key, v.pressed_at, v.by_press = False, -1e9, "", True, None, 0.0, False
    v.loudest, v.warned, v.opened, v.closing, v.came_from, v.switch = 1.0, True, time.monotonic(), False, None, threading.Lock()
    v.current = v.last_heard = v.skip = ""; v.partial_at = 0.0; v.remarks, v.told_at = 0, -1e9
    e = object.__new__(sd.WhisperEars); e.ready, e.words, e.sure, e.other = True, None, -0.2, ""; e.shorten = lambda words, sure: 0; v.ears = e
    v.clauses = sd.Clauses(v._hand_on, note=v.printer.line, typing=v.live.begin_typing, telling=lambda: v.live.standing is not None, dictating=v.live.dictating)
    return v


def say(v, text, apple=None):
    """Whisper reads it every few words, then the whole."""
    words = text.split(); v._heard("start", 0.0)
    for n in range(2, len(words) + 1, 2):
        v.ears.words = None; v._heard("reading", " ".join(words[:n])); time.sleep(0.004)
    v.ears.words, v.ears.other = text, apple or text; v._heard("reading", text); v._heard("final", text)
    until(lambda: not v.live.busy()); time.sleep(0.02)


def fresh(app="Claude", title="Claude"):
    front.app, front.title = app, title; Screen.text, Screen.sent, Screen.keys = "", [], []; done.clear(); sd.TYPED.update(text="", at=0.0, app="", left=""); sd.LAST_KIND.update(kind="", at=0.0, new_tab=False)
    v = ears(); return v


def read(v, *readings, apple=""):
    """These readings, one after the other, the last one is the whole. (As they came on 2026-12-29: the word it began with changed.)"""
    v._heard("start", 0.0)
    for text in readings: v.ears.words = None; v._heard("reading", text); time.sleep(0.03)
    v.ears.words, v.ears.other = readings[-1], apple or readings[-1]; v._heard("final", readings[-1])
    until(lambda: not v.live.busy()); time.sleep(0.02)
mail = "hello Andrew, it has been a while since we caught up. I would love to show you something new that we are working on. It is really exciting"
def grows(first, then, n=8): words = mail.split(); return [f"{first if k < 14 else then} {' '.join(words[:k])}" for k in range(4, len(words), 5)] + [f"{then} {mail}."]
for first, then in (("Then write,", "Then right,"), ("Then write,", "Then, right,"), ("Type", "Tight,"), ("Please type", "Please ride,"), ("Then write,", "Then write:"), ("Type", "Type")):
    v = fresh(); read(v, *grows(first, then)); check(f"{first!r}, heard as {then!r} later: typed once", Screen.text.rstrip(".").lower() == mail.lower() and done == [], (Screen.text, done))
v = fresh(); read(v, "Make the subject", "Make the subject blackbird. Then write, hello Andrew, it has", "Make the subject blackbird. Then write, hello Andrew, it has been a while", f"Make the subject blackbird. Then, right, {mail}.")
check("... also after a command", Screen.text.rstrip(".").lower() == mail.lower() and len(done) == 1, (Screen.text, done))
v = fresh(); read(v, "Type I am late", "Type I am late today I am late", "Type I am late today I am late again."); check("words said twice stay", Screen.text.rstrip(".") == "I am late today I am late again" and done == [], (Screen.text, done))

v = fresh(); say(v, "Type and send the things that I'm saying. The. The. The. The. The. The.")
check("11:46: nothing is sent", Screen.sent == [] and done == [], (Screen.sent, done)); check("... the words about it are not typed", "saying" not in Screen.text and "things" not in Screen.text, Screen.text)
v = fresh(); say(v, "Type and send the things that I'm saying."); check("... nothing at all stands there", Screen.text == "" and v.live.taking, Screen.text)
say(v, "What should I do now that the date is over?"); check("what you say then is typed, a question too", Screen.text.startswith("What should I do now that the date is over") and done == [], (Screen.text, done))
say(v, "I have joined their group."); check("... and goes on", Screen.text.rstrip(".").endswith("I have joined their group") and Screen.sent == [], Screen.text)
say(v, "Send it."); check("“send it” sends it", len(Screen.sent) == 1 and Screen.sent[0].startswith("What should I do") and done == ["Send it"], (Screen.sent, done))
say(v, "Can you check the numbers for me?"); check("“type and send”: the next message is typed as well", Screen.text.startswith("Can you check the numbers") and len(Screen.sent) == 1, (Screen.text, done))
say(v, "Stop typing."); say(v, "Can you check the numbers for me?"); check("“stop typing” ends it", v.live.taking is None and len(done) == 2 and "check the numbers" in done[-1], done)

v = fresh(); say(v, "Type what I say."); say(v, "Hello Sam I am late."); say(v, "Send it."); check("“type what I say”: over once it is sent", len(Screen.sent) == 1 and v.live.taking is None, (Screen.sent, v.live.taking))
v = fresh(); say(v, "Type what I say."); say(v, "Hello Sam I am late."); say(v, "Open Safari."); check("a command ends it, and is done", done == ["Open Safari"] and v.live.taking is None and Screen.text.startswith("Hello Sam"), (done, Screen.text))
v = fresh(); say(v, "Type what I say."); say(v, "Hello Sam I am late."); say(v, "Delete that."); check("“delete that” is done, and it goes on", len(done) == 1 and v.live.taking, done)
v = fresh(); say(v, "Type what I say."); say(v, "Hello Sam I am late."); say(v, "Um."); check("“um” is not typed and ends nothing", Screen.text.rstrip(".") == "Hello Sam I am late" and v.live.taking and done == [], (Screen.text, done))
v = fresh(); say(v, "Type what I say. Hello Sam, how are you today?"); check("said in one breath", Screen.text.startswith("Hello Sam, how are you today") and v.live.taking and Screen.sent == [], Screen.text)
v = fresh(); say(v, "Type what I say. Hello Sam. Stop typing."); check("... with its end", Screen.text.rstrip(".") == "Hello Sam" and v.live.taking is None, (Screen.text, v.live.taking))
v = fresh(); say(v, "Type what I say."); v.live.stop(); check("“stop” ends it", v.live.taking is None)
v = fresh(); say(v, "Type what I say."); v.live.taking["at"] -= 61; say(v, "What time is it in London?"); check("a minute of silence ends it", v.live.taking is None and Screen.text == "" and len(done) == 1, (Screen.text, done))
v = fresh(); sd.TYPED.update(text="old words", at=time.monotonic(), app="Notes"); say(v, "Type what I say."); say(v, "Hello there my friend."); check("in another app than before: no space first", Screen.text.startswith("Hello there"), Screen.text)
v = fresh(); v.live.submit("type what I say"); check("written while it listens: the same", v.live.taking and done == []); v.listening = False; v.live.taking = None; ended = []; v.live.on_end = ended.append; v.live.submit("type what I say")
check("... while it does not: it says how", v.live.taking is None and ended and "listen" in ended[0] and done == [], ended)
v = fresh(); sd.MAC.in_text_field = lambda: False; say(v, "Write down everything I say."); check("“write down everything I say” with nothing to write in: notes, as before", v.live.taking is None and v.live.standing, (v.live.taking, v.live.standing)); v.live.stop(); sd.MAC.in_text_field = lambda: True

v = fresh("Google Chrome", "New Tab"); say(v, "I want you to open another tab and type YouTube in it and then open another tab and type my mail in it and then...", "I want you to open another tab and type YouTube in it and then open another time and type my mail and then")
check("10:34: four things, one after the other, and nothing typed", [d.lower() for d in done] == ["open another tab", "open youtube", "open another tab", "open my mail"] and Screen.text == "", (done, Screen.text))
v = fresh("Google Chrome", "YouTube"); say(v, "Open YouTube and type lofi beats in it and then open my mail and uhh..."); check("a name typed into what was just opened, and then the next thing", done == ["Open YouTube", "open my mail"] and Screen.text == "lofi beats", (done, Screen.text))
v = fresh(); say(v, "Type hello Sam I went to the lake and then..."); check("“and then ...” waits for the rest", Screen.text == "hello Sam I went to the lake", Screen.text)
say(v, "we had dinner there"); check("... and stands there once that comes", Screen.text == "hello Sam I went to the lake and then we had dinner there", Screen.text)
v = fresh(); say(v, "Type hello Sam I went to the lake and then..."); say(v, "Send it."); check("... or is left out", Screen.sent == ["hello Sam I went to the lake"], Screen.sent)
v = fresh(); say(v, "Type what I say to him is private and nobody else should know it"); check("a text that begins like that is typed", Screen.text == "what I say to him is private and nobody else should know it" and v.live.taking is None, Screen.text)
v = fresh(); say(v, "Type and send I am late by ten minutes"); until(lambda: Screen.sent); check("“type and send I am late” still sends", Screen.sent == ["I am late by ten minutes"], (Screen.sent, Screen.text, done))

# ---- the new tab is the one the place opens in, also when its title comes late
loaded, opened = [], []
sd.load_here = lambda window, url: loaded.append((front.title, url)); sd._open = lambda target, app=None: opened.append(target)
def new_tab(late):
    fresh("Google Chrome", "News of the day"); loaded.clear(); opened.clear()
    press = Screen.press_keys
    def keys(self, pressed):
        press(self, pressed)
        if pressed == ["cmd", "t"]: threading.Timer(late, lambda: setattr(front, "title", "New Tab")).start()
    Screen.press_keys = keys
    try: sd.run_fast(sd.plan("open another tab"), lambda text: None); sd.run_fast(sd.plan("open my mail"), lambda text: None)
    finally: Screen.press_keys = press
new_tab(0.0); check("“open another tab” … “open my mail”: in that tab", loaded == [("New Tab", "https://mail.google.com")] and opened == [], (loaded, opened))
new_tab(0.3); check("... also when it takes a moment to show", loaded == [("New Tab", "https://mail.google.com")] and opened == [], (loaded, opened))
fresh("Google Chrome", "News of the day"); loaded.clear(); opened.clear(); sd.run_fast(sd.plan("open my mail"), lambda text: None); check("without a new tab it opens one of its own, at once", loaded == [] and opened == ["https://mail.google.com"], (loaded, opened))

# ---- what the review of this found (2026-12-25, noon): sent, done or typed though it was not meant
def handle(text, out, note=""):
    done.append(text); bare = text.lower().rstrip(".")
    if bare in ("send it", "press enter"): Screen.sent.append(Screen.text); Screen.text = ""; sd.TYPED["text"] = ""
    elif bare == "new line": Screen.text += "\n"; sd.TYPED.update(text=Screen.text, at=time.monotonic(), app=front.app)
    elif bare == "delete that": Screen.text = ""; sd.TYPED["text"] = ""
handle.ask = lambda text, out, note="": done.append(f"Haiku: {text}")
handle.compose = lambda text, extra="": text
def readings(v, *texts, apple=None):
    """The same sentence, as Whisper reads it one time after the other."""
    v._heard("start", 0.0)
    for text in texts[:-1]: v.ears.words = None; v._heard("reading", text); time.sleep(0.02)
    v.ears.words, v.ears.other = texts[-1], apple or texts[-1]; v._heard("reading", texts[-1]); v._heard("final", texts[-1])
    until(lambda: not v.live.busy()); time.sleep(0.02)
def told(*sentences, app="Claude", title="", text=""):
    v = fresh(app, title or app); Screen.text = text
    for sentence in sentences: say(v, sentence)
    until(lambda: not v.live.busy()); return v
state = lambda v: (Screen.text, Screen.sent, done, v.live.taking and v.live.taking["send"], [l for l in v.printer.lines if "✗" in l])
plain = lambda text: text.rstrip(".").strip()

v = fresh(); readings(v, *map(sd.tidy_reading, ["Type are the", "Type are the new updates,", "Type are the new updates, uh,", "Type are the new updates, uh, working", "Type are the new updates, uh, working in this?"]))
check("an “uh” in the middle: typed as you speak, without it and its commas", Screen.text == "are the new updates working in this?", state(v))
v = fresh(); say(v, "Type what I say."); readings(v, *map(sd.tidy_reading, ["Um, I will", "Um, I will be late,", "Um, I will be late, uh, ten", "Um, I will be late, uh, ten minutes."]))
check("... while you dictate too", plain(Screen.text) == "I will be late ten minutes" and v.live.taking, state(v))

for text in ["I want you to type a message to Sam and send it", "I want you to type an answer to this and send it", "I need you to please type a message to Sam and send it", "I want you to type fix the page and close the tab", "I want you to type make the button bigger and open the settings page and check it",
             "I'd like you to type I will call the bank and close the account", "I want you to type hello Sam. I am late. Can we meet at nine?"]:
    v = told(text, app="WhatsApp"); check(f"for Haiku, whole: {text[:60]}", Screen.sent == [] and Screen.text == "" and len(done) == 1 and done[0].startswith("I"), state(v))
for text, want in [("Type I still smoke now and then.", "I still smoke now and then"), ("Type I see him every now and then.", "I see him every now and then"), ("Type I see him every now and then...", "I see him every now and then..."), ("Type do it now and then...", "do it now")]:
    check(f"typed: {text}", sd.typed_words(text)[0] == want, sd.typed_words(text))
v = told("Type I still smoke now and then.", "Send it."); check("“now and then” is sent whole", Screen.sent == ["I still smoke now and then"], state(v))
v = told("Type and send I miss you every now and then"); check("... “every now and then” too", Screen.sent == ["I miss you every now and then"], state(v))
v = told("Type I miss you every now and then and press enter"); check("... in one breath with the end", Screen.sent == ["I miss you every now and then"], state(v))
check("... two commands with “now and then” between them are still two", [p.text for p in sd.spoken_parts("open Safari now and then open Notes")] == ["open Safari now", "open Notes"], sd.spoken_parts("open Safari now and then open Notes"))
for text, want in [("Open Claude and type fix the bug on the page and press enter", "fix the bug on the page"), ("Open WhatsApp and type meet me in there and press enter", "meet me in there"), ("Open WhatsApp and type cake with nuts in it and press enter", "cake with nuts in it"), ("Open Claude and type keep working on it and press enter", "keep working on it"),
                   ("Open Claude and type fix the typo in it and press enter", "fix the typo in it"), ("Open claude.ai and type fix the typo in it and press enter", "fix the typo in it"), ("Open WhatsApp and type count me in there and press enter", "count me in there")]:
    v = told(text); check(f"said to somebody, whole: {want}", Screen.sent == [want], state(v))
v = told("Open Claude.", "Type fix the bug in it."); check("... after a pause too", Screen.text == "fix the bug in it", state(v))
v = told("Open YouTube and type lofi beats in it and then...", app="Google Chrome"); check("“in it and then...” is no text", Screen.text == "lofi beats", state(v))
v = told("Open YouTube and type lofi beats in it and then...", "Play the first one.", app="Google Chrome"); check("... and what comes next is done", Screen.text == "lofi beats" and done[-1:] == ["Play the first one"], state(v))

for text in ["Type what I say and then send it.", "Type what I say, then send it.", "Type what I say and then press enter.", "Type what I say. Then send it.", "Type what I say. Send it.", "Type what I say and press enter.", "Type everything I say and hit enter.", "Type what I say right now and send it.", "Type and send exactly what I'm saying.",
             "Type and send exactly what I say", "Type and send only what I say", "Type and send every word I say", "Type and send whatever I'm about to say", "Type and send all the stuff I say", "Type exactly what I say and press enter", "Type what I say until I say stop typing."]:
    v = told(text, text="half a draft"); before = (Screen.text, list(Screen.sent), list(done)); say(v, "Hello Sam I am late today.")
    check(f"nothing sent, dictation begins: {text}", before == ("half a draft", [], []) and Screen.sent == [] and plain(Screen.text) == "half a draftHello Sam I am late today" and done == [], (before, state(v)))
for text in ["Type everything I say from now on.", "Type what I say from here on.", "Type and send the things I'm talking about.", "Type what I say from now on until I tell you to stop.", "Type everything I say from now on until I tell you to stop."]:
    v = told(text, "Hello Sam I am late today.", "Send it."); check(f"begins at once, and only your words are sent: {text}", [plain(s) for s in Screen.sent] == ["Hello Sam I am late today"], state(v))
v = told("Type what I say and then when I say send, send it", "Hello Sam I am late today."); check("“… and then when I say send, send it”", Screen.sent == [] and "Hello Sam" in Screen.text, state(v))
for first, rest in [("Type and send the things that", "I'm saying."), ("Type and send the things that I'm", "saying."), ("Type and send what I", "say."), ("Type and send the things that...", "I'm saying."), ("Type and send the things", "that I'm saying."), ("Type and send everything", "I say."), ("Type what I", "say."), ("Type and send.", "The things that I'm saying.")]:
    v = told(first); before = (Screen.text, list(Screen.sent), list(done)); say(v, rest); say(v, "Hello Sam I am late today.")
    check(f"with a pause: {first} … {rest}", before == ("", [], []) and Screen.sent == [] and plain(Screen.text) == "Hello Sam I am late today" and done == [], (before, state(v)))
v = fresh(); v.clauses.HOLD = 0.05; say(v, "Type and send the things that"); time.sleep(0.15); check("... nothing comes after it: nothing is sent", Screen.sent == [] and Screen.text == "" and done == [], state(v))
v = fresh(); v.clauses.HOLD = 0.05; say(v, "Type whatever."); until(lambda: done); check("... “type whatever” is typed then", done == ["Type whatever"], state(v))

for text, want in [("Open Claude and type fix this and then open Safari and check the page", "fix this and then open Safari and check the page"), ("Open Claude and type run the tests and then open GitHub and make a pull request", "run the tests and then open GitHub and make a pull request"),
                   ("Open Claude and type fix the typo in it and then open Safari and check the page", "fix the typo in it and then open Safari and check the page"), ("Open Claude and type explain this and then open a new tab and search for it", "explain this and then open a new tab and search for it")]:
    v = told(text); check(f"said to Claude, whole: {want[:60]}", Screen.text == want and done == ["Open Claude"], state(v))
v = told("Open Claude and type fix this and then open Safari and check the page and press enter"); check("... and sent when you say so", Screen.sent == ["fix this and then open Safari and check the page"], state(v))
for text, want in [("Open another tab and type YouTube in it and open another tab and type my mail in it", ["open another tab", "open youtube", "open another tab", "open my mail"]), ("Open another tab, type YouTube in it, open another tab, type my mail in it.", ["open another tab", "open youtube", "open another tab", "open my mail"])]:
    v = told(text, app="Google Chrome"); check(f"without “then”: {text[:50]}", [d.lower() for d in done] == want and Screen.text == "", state(v))
v = told("Open a new tab and type cats in it and scroll down", app="Google Chrome"); check("... cats, then scroll down", Screen.text == "cats" and done == ["Open a new tab", "scroll down"], state(v))
v = told("Open Claude and type fix the logo in it and open a new tab for every link"); check("... but not in what you tell Claude", Screen.text == "fix the logo in it and open a new tab for every link", state(v))
for name in ["node.js", "index.html", "main.py"]: check(f"typed into a new tab, no address: {name}", cut(f"Open a new tab and type {name}")[1] == ("type", f"type {name}"), cut(f"Open a new tab and type {name}"))
check("... an address is", cut("Open a new tab and type news.ycombinator.com")[1] == ("fast", "open news.ycombinator.com"), cut("Open a new tab and type news.ycombinator.com"))

for text in ["Go through the mails from today, write a reply and send it.", "Look at the numbers, make a table and send it.", "Put in the name of the city and press enter.", "Fix the bug in the login page and submit it."]:
    v = told("Type what I say.", text); check(f"dictated, not sent: {text}", Screen.sent == [] and Screen.text and v.live.offer == "send it", state(v))
v = told("Type what I say.", "Look at the numbers, make a table and send it.", "Yes."); check("... “yes” sends it, once", len(Screen.sent) == 1 and Screen.sent[0].startswith("Look at the numbers, make a table"), state(v))
v = fresh(); readings(v, "Type what I say", "Type what I say. Can you", "Type what I say. Can you check the", "Type what I'm saying. Can you check the numbers and delete the old files?"); check("Whisper rewrites the request: the text is still text", done == [] and Screen.text.startswith("Can you check the numbers and delete the old files") and v.live.taking, state(v))
v = fresh(); readings(v, "Type what I say. Hello", "Type what I say. Hello Sam how", "Type what I say. Hello Sam how are you", "Type what I'm saying. Hello Sam, how are you today?"); check("... typed once", Screen.text.startswith("Hello Sam, how are you today") and Screen.text.count("Hello") == 1 and v.live.taking, state(v))
v = fresh(); readings(v, "Type what I say", "Type what I say. Delete the", "Type what I say. Delete the old", "Type what I say delete the old files and make new ones."); check("... also when it loses the full stop", done == [] and Screen.text.lower().startswith("delete the old files and make new ones"), state(v))
v = fresh(); Screen.text = "half a draft"; readings(v, "Type what I say", "Type what I say. Then", "Type what I say. Then send", "Type what I say. Then send it."); check("... and nothing is sent before you dictated anything", Screen.sent == [] and Screen.text == "half a draft" and v.live.taking, state(v))
v = fresh(); readings(v, "Type what I", "Type what I say until I", "Type what I say until I tell", "Type what I say until I tell you to stop."); check("words about typing do not stay", Screen.text == "" and v.live.taking, state(v))

for first, rest, want in [("Type make the button bigger and then", "close the menu when I click outside of it", "make the button bigger and then close the menu when I click outside of it"), ("Type I will finish the report and then", "make dinner for the kids", "I will finish the report and then make dinner for the kids"), ("Type he asked me and then", "what should I say to him", "he asked me and then what should I say to him"),
                          ("Open Claude and type make the button bigger and then...", "open the settings page and make it blue", "make the button bigger and then open the settings page and make it blue")]:
    v = told(first, rest); check(f"you broke off at “and then”: {rest[:40]}", plain(Screen.text) == want and not [d for d in done if d != "Open Claude"], state(v))

v = told("Type what I say.", "Hello Sam I am late.", "New line.", "I will be there at five.", "What should I do now?"); check("a new line, and it goes on", done == ["New line"] and "\n" in Screen.text and "What should I do now" in Screen.text and v.live.taking, state(v))
v = told("Type what I say.", "Hello Sam I am late. New line. Can you check the numbers for me?"); check("... in one breath", done == ["New line"] and "Can you check the numbers for me" in Screen.text and v.live.taking, state(v))
v = told("Type what I say.", "I am late today. Delete that. Can you check the numbers for me?"); check("“delete that” in one breath with the rest", done == ["Delete that"] and plain(Screen.text) == "Can you check the numbers for me?" and v.live.taking, state(v))
v = told("Type and send what I say.", "I am late today. Send it. Can you check the numbers for me?"); check("“send it” too, when it goes on after that", len(Screen.sent) == 1 and plain(Screen.text) == "Can you check the numbers for me?" and v.live.taking, state(v))
v = told("Type what I say.", "Hello Sam. Open Safari. Can you check the numbers for me?"); check("... another command ends it", "Can you check" not in Screen.text and v.live.taking is None, state(v))
v = fresh(); say(v, "Type what I say."); v.live.taking["at"] -= 50; say(v, "Hello Sam I am late today."); check("the minute of silence counts from the end of what you say", time.monotonic() - v.live.taking["at"] < 5, v.live.taking)
v = told("Type what I say.", "The.", "Can you delete the old files for me?"); check("you say “the” and stop: still dictation", done == [] and Screen.text.lower().startswith("the can you delete the old files") and v.live.taking, state(v))
v = told("Type what I say.", "The.", "Numbers for Monday are missing."); check("... put together", plain(Screen.text) == "The numbers for Monday are missing", state(v))

for text in ["Stop typing now.", "End dictation.", "Stop the dictation.", "Stop typing what I say.", "Finish dictation.", "Okay, stop typing now.", "Can you stop typing?", "You can stop typing now.", "I want you to stop typing."]:
    v = told("Type what I say.", "Hello Sam I am late.", text); check(f"ends dictation, and is not typed: {text}", plain(Screen.text) == "Hello Sam I am late" and v.live.taking is None and done == [], state(v))
v = told("Type what I say.", "Hello Sam I am late.", "Stop typing and open Safari."); check("“stop typing and open Safari”", plain(Screen.text) == "Hello Sam I am late" and v.live.taking is None and done == ["open Safari"], state(v))
v = told("Type what I say.", "Hello Sam. Stop typing now."); check("... in one breath", plain(Screen.text) == "Hello Sam" and v.live.taking is None, state(v))
for text in ["Stop listening.", "Hang up."]:
    v = fresh(); hung = []; v.hang_up = lambda: hung.append(1); say(v, "Type what I say."); say(v, "Hello Sam I am late."); say(v, text); until(lambda: hung); check(f"turns the microphone off, also while dictating: {text}", hung and plain(Screen.text) == "Hello Sam I am late", state(v))
for text in ["Bye.", "Okay.", "Please."]:
    v = fresh(); hung = []; v.hang_up = lambda: hung.append(1); say(v, "Type what I say."); say(v, "Hello Sam I am late."); say(v, text); check(f"typed: {text}", not hung and text.rstrip(".").lower() in Screen.text.lower() and v.live.taking, state(v))
check("numbers said again and again stay", tidy("Type 4 4 4 4", 3.0, "type four four four four") == "Type 4 4 4 4" and tidy("OK, OK, OK", 3.0, "okay okay okay") == "OK, OK, OK", (tidy("Type 4 4 4 4", 3.0, "type four four four four"), tidy("OK, OK, OK", 3.0, "okay okay okay")))

# ---- the second review (2026-12-25, one o'clock)
def paced(v, text, step):
    """say(), with a reading every step words (0: only the end)."""
    words = text.split(); v._heard("start", 0.0)
    for n in range(step, len(words), step) if step else ():
        v.ears.words = None; v._heard("reading", " ".join(words[:n])); time.sleep(0.003)
    v.ears.words, v.ears.other = text, text; v._heard("reading", text); v._heard("final", text); until(lambda: not v.live.busy()); time.sleep(0.01)
def every_pace(*sentences, app="Claude", title=""):
    """What stands there, was sent and was done, however often Whisper reads: one result, or all of them."""
    seen = []
    for step in (0, 1, 2, 3):
        v = fresh(app, title or app)
        for sentence in sentences: paced(v, sentence, step)
        got = (Screen.text, list(Screen.sent), list(done), bool(v.live.taking), v.live.offer)
        if got not in seen: seen.append(got)
    return seen[0] if len(seen) == 1 else seen
W, H = "Type what I say.", "Hello Sam I am late today."
for text, want in [("Look at the numbers, make a table and then send it.", "Look at the numbers, make a table"), ("I will write the report tonight and then send it.", "I will write the report tonight")]:
    got = every_pace(W, text, app="WhatsApp"); check(f"dictated, asks before it sends: {text}", got == (want, [], [], True, "send it"), got)
for sentences in [("Press enter and then check whether the page has changed.",), ("Fix the typo and then close the tab.", "Why is it so slow?"), ("Fix the bug and submit it. Then delete the old files.", "Why is it so slow?"), ("Open Safari and then go to the login page and check the button.", "Why is it so slow?"),
                  ("Open YouTube and look for the video about the login page.", "Why is it so slow?"), ("Go back, scroll up and look at the title again.",), ("Select all and copy the text into the other file.",), ("Hold on, I need to check the numbers.",)]:
    got = every_pace(W, *sentences); check(f"dictated, whole, at every pace: {sentences[0]}", isinstance(got, tuple) and got[1:4] == ([], [], True) and plain(got[0]).lower() == plain(" ".join(sentences)).lower(), got)
got = every_pace(W, H, "Open Safari."); check("a command is still done", got == (plain(H), [], ["Open Safari"], False, ""), got)
got = every_pace(W, "Hello Sam I am late and then stop typing."); check("“… and then stop typing” ends it", isinstance(got, tuple) and not got[3], got)
for app, title in (("Notes", "To do"), ("Google Chrome", "Plan - Google Docs")):
    got = every_pace("Write down what I say.", "Write the report for Monday.", "Then call the bank and pay the bill.", "Why is it so slow?", app=app, title=title); check(f"dictated into {app}: no orders about the text", got[:4] == ("Write the report for Monday. Then call the bank and pay the bill. Why is it so slow?", [], [], True), got)
def rewritten(*texts, first="Type and send what I say.", app="WhatsApp"):
    v = fresh(app); say(v, first); say(v, H); readings(v, *texts); return v
v = rewritten("Send it", "Send it the page should", "Send it the page should scroll down on its", "Send it. The page should scroll down on its own."); check("“send it” that looked like text for a moment", Screen.sent == [plain(H)] and plain(Screen.text) == "The page should scroll down on its own", state(v))
v = rewritten("Open Safari", "Open Safari what is the", "Open Safari what is the weather like", "Open Safari. What is the weather like today?", first=W); check("... “open Safari” too", plain(Screen.text) == plain(H) and done[:1] == ["Open Safari"], state(v))
for text in ["Type and send everything.", "Type and send the text.", "Type and send my words."]:
    v = told(text, H, app="WhatsApp"); check(f"asks: {text}", Screen.sent == [] and (v.live.offer == "send it" or v.live.taking), state(v))
v = told("Type and send.", "I am late today.", app="WhatsApp"); check("... “type and send” … “I am late today” is clear", [plain(x) for x in Screen.sent] == ["I am late today"], state(v))
for text in ["Hold on.", "Never mind.", "Wait.", "Stop now.", "Stop please."]:
    v = told(W, H, text); check(f"stops, and is not typed: {text}", plain(Screen.text) == plain(H) and v.live.taking is None, state(v))
for first, text in [("Hold on", "Hold on to the old version for now."), ("Stop.", "Stop the animation when the user moves the mouse."), ("Wait", "Wait for the build before you go on.")]:
    v = fresh(); say(v, W); v.live.busy = lambda: True; v._heard("start", 0.0); v.ears.words = None; v._heard("reading", first); del v.live.busy; readings(v, " ".join(text.split()[:4]), text)
    check(f"it begins like “stop”, and is typed: {text}", plain(Screen.text) == plain(text) and v.live.taking and done == [], state(v))
for text in ["Not yet.", "Don't send it yet.", "No."]:
    v = told(W, "Look at the numbers, make a table and send it.", text); check(f"“Shall I send it?” … {text}", Screen.sent == [] and Screen.text == "Look at the numbers, make a table", state(v))

for text, want in [("Open Claude and type read the draft in the folder, then finish writing it and press enter", ["read the draft in the folder, then finish writing it"]), ("Open Claude and type read the readme. Finish writing it. Press enter.", ["read the readme. Finish writing it"])]:
    v = told(text); check(f"“finish writing it” is no end: {text[:50]}", [plain(x) for x in Screen.sent] == want, state(v))
v = told("Can you finish writing it for me?"); check("... it is a task for Haiku", len(done) == 1, state(v))
for app, text in [("Messages", "Open Messages and type happy birthday in it and send it"), ("Google Chrome", "Go to Instagram and type nice picture in it and send it"), ("Messages", "Open Messages and type dinner at eight in there and send it"), ("WhatsApp", "I want you to open WhatsApp and type hello to Sam and press enter"), ("WhatsApp", "I want you to open WhatsApp, search for Sam, and type I am late and press enter")]:
    v = told(text, app=app); check(f"whose chat? nothing is sent: {text[:60]}", Screen.sent == [], state(v))
v = told("Open YouTube and type cats in it and search", app="Google Chrome"); check("“... in it and search” is searched", any("search" in d for d in done), state(v))
for text in ["Send Sam a message saying the site is ready. I want you to open Safari and check the page.", "Write a message to Anna saying it is loud here. I need you to turn the volume down."]:
    v = told(text); check(f"part of the message: {text[-50:]}", len(done) == 1, state(v))
for text in ["Delete that.", "Delete everything.", "Remove the last sentence."]:
    v = told("Type I went to the store and then...", text, app="WhatsApp"); check(f"after “and then...”, done and not typed: {text}", Screen.text in ("", "I went to the store") and [plain(d) for d in done] == [plain(text)], state(v))
for text in ["Open Cursor and type debug the script in there and delete the logs", "Open Messages and type party tonight in there and bring some beer"]:
    check(f"said to somebody, whole: {text}", cut(text)[-1] == ("type", text[text.index("type"):]), cut(text))
for text in ["Open another tab and type my mail in it, please.", "Open another tab and type my mail in it for me", "Open another tab and type my mail in it now", "Open another tab and type my mail in it and", "I want you to open another tab and type my mail in it, please."]:
    got = [d.lower() for k, d in cut(text)]; check(f"the mail opens: {text}", got == ["open another tab", "open my mail"], got)
got = cut("Open another tab and type Google Drive in it and then open another tab and type my mail in it"); check("... and Google Drive before it", [d.lower() for k, d in got] == ["open another tab", "open google drive", "open another tab", "open my mail"], got)
got = cut("Open another tab and type my mail in it and send an email to Sam"); check("... and a mail after it", [d.lower() for k, d in got][:2] == ["open another tab", "open my mail"] and len(got) == 3, got)
got = cut("Open Google Chrome and Tubecu and type Gotham Chess in it and then open my mail and uhh..."); check("“open my mail and uhh” opens the mail", got[-1] == ("fast", "open my mail"), got)
got = cut("Type hello. New line. Stop typing. What time is it?"); check("after “stop typing” a question is a question", got[-1][0] != "type", got)
for heard, apple in [("Type two two two", "type 222"), ("bla bla bla", "blah blah blah")]: check(f"really said three times: {heard}", tidy(heard, 3.0, apple) == heard, tidy(heard, 3.0, apple))

# ---- dictated text that is full of commands, read at every pace, with full stops that come and go: all of it is typed, nothing else happens
import random
POOL = ["Hello Sam, how are you today?", "Fix the bug on the settings page and then open the page again to check it.", "Can you check the numbers and tell me what is wrong?", "I want you to open the settings page and make it faster.", "Open Safari and check whether the page loads there.", "Scroll down to the end of the page and tell me what you see.",
        "Close the tab when you have looked at it.", "Send it to Anna when you are finished with it.", "Delete that paragraph about the prices and write a better one.", "Press enter to confirm that you want to delete it.", "Stop typing the same answer again and again.", "Wait for the build before you go on.", "Hold on to the old version for now.",
        "Undo the last change that we made to the database.", "Go back to the version from yesterday.", "New line breaks are missing in the export.", "Take a screenshot of the page and compare it with the old one.", "Then add a test for it.", "Why does it take so long?", "If it fails, try it again with the new file."]
R, wrong = random.Random(5), []
for n in range(60):
    v = fresh(R.choice(["Claude", "WhatsApp", "Google Chrome"])); say(v, R.choice(["Type what I say.", "Type and send what I say.", "Type and send the things that I'm saying."])); told_all = []
    for _ in range(R.randint(1, 3)):
        text = " ".join(R.sample(POOL, R.choice([1, 1, 2, 3]))); told_all.append(text); words, k, reads = text.split(), 0, []
        while k < len(words):
            k = min(len(words), k + R.randint(1, 4)); last = words[k - 1]
            reads.append(" ".join(words[:k]) + ("." if R.random() < .4 and last[-1].isalnum() else ""))
        v._heard("start", 0.0)
        for reading in reads: v.ears.words = None; v._heard("reading", reading); time.sleep(R.choice([0, 0.002]))
        v.ears.words = v.ears.other = text; v._heard("reading", text); v._heard("final", text)
    until(lambda: not v.live.busy()); time.sleep(0.01)
    if sd._bare(Screen.text.split()) != sd._bare(" ".join(told_all).split()) or done or Screen.sent or not v.live.taking: wrong.append((told_all, state(v)))
check("60 random dictations: typed, nothing sent, nothing done", not wrong, wrong[:2])

# ---- the keyboard is in no text (2026-12-31: Claude was asked each time, and the words came 2 to 30 s later)
place, clicks = {"in": False}, []
def field(name, y): return types.SimpleNamespace(name=name, role="textbox", box=(100, y, 600, 40), center=(400, y + 20), visible=True, enabled=True)
def click(name):
    def run(spot=None): clicks.append(name); place["in"] = True
    return types.SimpleNamespace(run=run)
keep = sd.MAC.in_text_field, getattr(sd.MAC, "holds"), sd._click, sd.clear_spot
sd.MAC.in_text_field, sd.MAC.holds, sd._click, sd.clear_spot = lambda: place["in"], lambda: Screen.text, click, lambda spot: None
def elsewhere(*fields, **more): clicks.clear(); place["in"] = False; sd.D.snapshot = lambda *a, **k: types.SimpleNamespace(elements=list(fields)); return fresh(**more)
v = elsewhere(field("Prompt", 700)); say(v, "Type hello Sam I went to the lake"); check("one box in the window: it is clicked, and the words are typed", clicks == ["Prompt"] and Screen.text == "hello Sam I went to the lake" and done == [], (clicks, Screen.text, done))
check("... and the log says so", any("click 'Prompt'" in line for line in v.printer.lines), v.printer.lines)
v = elsewhere(field("Prompt", 700)); say(v, "Type that everything is ready for the trip"); check("... without the “that”", Screen.text == "everything is ready for the trip" and done == [], (Screen.text, done))
v = elsewhere(field("Subject", 200), field("Message body", 300)); say(v, "Type hello Sam I went to the lake"); check("two boxes: Claude finds the right one", clicks == [] and Screen.text == "" and len(done) == 1 and "hello Sam" in done[0], (clicks, Screen.text, done))
v = elsewhere(field("Prompt", 700)); place["in"] = True; say(v, "Type hello Sam I went to the lake"); check("the keyboard is there already: no click", clicks == [] and Screen.text == "hello Sam I went to the lake", (clicks, Screen.text))
sd.MAC.in_text_field, sd.MAC.holds, sd._click, sd.clear_spot = keep

print(f"{ok} right, {fail} wrong")
sys.stdout.flush(); os._exit(1 if fail else 0)
