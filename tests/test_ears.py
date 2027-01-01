"""Whisper's ears: when a sentence begins and ends, what is done with noise, pauses, late answers and the
talk key. Offline, no microphone, no sound. The last part needs Whisper installed: it plays recordings made
with macOS's own voices into the real helper."""
import importlib.util, json, re, subprocess, sys, tempfile, threading, time, wave
from pathlib import Path

if len(sys.argv) < 2:  # both halves side by side
    runs = [subprocess.Popen([sys.executable, "-I", __file__, half], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) for half in ("pretend", "real")]
    said = [r.communicate(timeout=110)[0] for r in runs]
    print("\n".join(s.strip().rsplit("\n", 1)[0] for s in said))
    sums = [re.search(r"(\d+) passed, (\d+) failed\s*$", s) for s in said]
    good, bad = sum(int(m.group(1)) for m in sums if m), sum(int(m.group(2)) if m else 1 for m in sums)
    print(f"{good} passed, {bad} failed")
    sys.exit(bool(bad))
HALF = sys.argv[1]
sys.argv = ["blackbird.py", "--voice"]
HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("blackbird", str(HERE.parent / "blackbird.py"))
sd = importlib.util.module_from_spec(spec); spec.loader.exec_module(sd)
count = [0, 0]


def check(name, ok, detail=""):
    count[not ok] += 1
    print(("✓ " if ok else "✗ ") + name + ("" if ok else f"   {str(detail)[:400]}"), flush=True)


class Pretend:
    """blackbird-listen as WhisperEars sees it: events in, questions out, answers after a while."""
    def __init__(self, answers=(), after=0.25, sure=-0.1, more=lambda t: False):
        self.got, self.asked, self.answers, self.after, self.sure = [], [], list(answers), after, sure
        self.ears = sd.WhisperEars(lambda kind, value: self.got.append((round(time.monotonic() - self.t0, 2), kind, value)),
                                   pause_for=sd.voice_pause, more=more)
        self.ears.ready, self.ears.proc, self.t0 = True, self, time.monotonic()
        self.stdin = self
        threading.Thread(target=self.ears._watch, daemon=True).start()
    def write(self, line):
        ask = json.loads(line); self.asked.append(ask); self.asked_when = [*getattr(self, "asked_when", []), self.now()]
        if self.answers:
            text = self.answers.pop(0)
            threading.Timer(self.after, lambda: self.ears.result("whisper", {"id": ask["id"], "text": text, "sure": self.sure, "seconds": 2.0})).start()
    def flush(self): pass
    def now(self): return time.monotonic() - self.t0
    def voice(self, on): n = self.now(); self.ears.result("voice", {"on": on, "at": n - (0.06 if on else 0.16), "now": n})
    def perhaps(self): n = self.now(); self.ears.result("voice", {"perhaps": True, "at": n - 0.064, "now": n}); return n - 0.064
    def off(self, at): self.ears.result("voice", {"on": False, "at": at, "now": self.now()})
    def apple(self, text):
        with self.ears.lock: self.ears.draft, self.ears.draft_all, self.ears.draft_end = text.split(), text.split(), self.now(); self.ears._update()
    def finals(self): return [v for _, k, v in self.got if k == "final"]
    def when(self, kind): return next((t for t, k, _ in self.got if k == kind), None)
    def end(self): self.ears.closed = True


def talk(p, *spans):
    """(seconds of voice, seconds of silence, Apple's words so far)"""
    for voice, silence, words in spans:
        p.voice(True); time.sleep(voice)
        if words: p.apple(words)
        p.voice(False); time.sleep(silence)


if HALF == "pretend":
    def complete():
        p = Pretend(["Click on don't save."]); talk(p, (0.8, 1.0, "click on don save")); p.end()
        check("a known command goes ~0.35 s after your voice, with Whisper's words", p.finals() == ["Click on don't save."] and p.when("final") < 0.8 + 0.6, p.got)
    def breath():
        p = Pretend(["I don't", "I don't like the black hat. Make it red."])
        talk(p, (0.5, 0.7, "I don't"), (1.0, 1.7, "I don't like the black hat make it red")); p.end()
        check("a breath after \"I don't\" does not cut the sentence", p.finals() == ["I don't like the black hat. Make it red."], p.got)
        check("... and Whisper reads all of it from the start", len(p.asked) == 2 and p.asked[1]["from"] == p.asked[0]["from"], p.asked)
    def ahead():
        p = Pretend(["Go to my cart."], after=0.04); p.voice(True); time.sleep(0.8); at = p.perhaps(); time.sleep(0.2); sure = p.now(); p.off(at); time.sleep(1.4); p.end()
        check("it is read before it is sure that the voice has stopped, and only once", len(p.asked) == 1 and p.finals() == ["Go to my cart."] and p.asked_when[0] < sure - 0.1 and p.when("pausing") - sure < 0.15, (sure, p.asked_when, p.asked, p.got))
        p = Pretend(["Go to my cart."], after=0.2); p.voice(True); time.sleep(0.8); at = p.perhaps(); time.sleep(0.1); p.off(at); time.sleep(1.4); p.end()
        check("... also when the words come after that", len(p.asked) == 1 and p.finals() == ["Go to my cart."], (p.asked, p.got))
    def ahead_not():
        p = Pretend(["Go to my", "Go to my cart."], after=0.05); p.voice(True); time.sleep(0.8); p.perhaps(); time.sleep(0.4); p.apple("go to my cart"); p.voice(False); time.sleep(1.4); p.end()
        check("you only drew breath: what was read then does not count", len(p.asked) == 2 and p.finals() == ["Go to my cart."] and [v for _, k, v in p.got if k == "reading"] == ["Go to my cart."], (p.asked, p.got))
    def noise():
        p = Pretend(["Thank you."]); talk(p, (0.3, 1.0, "")); p.end()
        check("a cough is not \"Thank you\"", p.finals() == [] and p.when("nothing"), p.got)
    def unsure():
        p = Pretend(["Close the window."], sure=-0.9); talk(p, (0.4, 1.0, "")); p.end()
        check("a wild guess that Apple did not hear is not done", p.finals() == [], p.got)
    def late():
        p = Pretend([]); talk(p, (0.8, 2.6, "open YouTube")); p.end()
        check("Whisper does not answer: Apple's words are done instead", p.finals() == ["open YouTube"], p.got)
    def loading():
        p = Pretend(["Left."]); p.ears.ready = False; talk(p, (0.3, 0.5, "")); p.ears.result("whisper", {"ready": True}); time.sleep(0.8); p.end()
        check("said while Whisper still loads: read as soon as it is ready", p.finals() == ["Left."], p.got)
        p = Pretend(["Left."]); p.ears.ready = False; talk(p, (0.3, 2.2, "")); p.ears.result("whisper", {"ready": True}); time.sleep(0.8); p.end()
        check("... also when that takes 2 s", p.finals() == ["Left."], p.got)
    def twice():
        p = Pretend(["Scroll down."]); time.sleep(0.5); talk(p, (0.3, 0.8, "")); p.apple("scroll down"); time.sleep(1.3); p.end()
        check("Apple's words for it that come late are not a second command", p.finals() == ["Scroll down."], p.got)
    def two():
        p = Pretend(["Scroll down.", "Click on the Send button."]); talk(p, (0.5, 0.9, "scroll down"), (0.8, 0.9, "click button")); p.end()
        check("two commands in a row are two", p.finals() == ["Scroll down.", "Click on the Send button."], p.got)
    def let_go():
        p = Pretend(["Open my Gmail."]); p.voice(True); time.sleep(0.8); t = p.now(); p.ears.turn_off(); took = p.now() - t; p.end()
        check(f"letting go of the key mid-word does it at once ({took:.2f} s)", p.finals() == ["Open my Gmail."] and took < 0.7 and not p.ears.on, p.got)
    def before_key():
        p = Pretend(["Open Safari."]); p.ears.on = False; p.voice(True); time.sleep(1.0); at = p.now(); p.ears.turn_on(); time.sleep(0.6); p.voice(False); time.sleep(0.9); p.end()
        check("what was said before the key is left out", p.asked and p.asked[-1]["from"] >= at - 0.6 and p.finals() == ["Open Safari."], (at, p.asked, p.got))
    def off():
        p = Pretend(["Something private."]); p.ears.on = False; talk(p, (0.8, 0.8, "")); p.end()
        check("nothing is read while listening is off", p.asked == [], p.asked)
    def video():
        p = Pretend(["Pause the video."]); p.voice(True); time.sleep(0.4); p.apple("pause the video"); time.sleep(2.9); p.end()
        check("a voice that never stops (a video) does not hold your command for ever", p.finals() == ["Pause the video."], p.got)
    def quiet():
        p = Pretend(["Go back."]); p.ears.heard = -1; p.apple("go back"); time.sleep(1.9); p.end()
        check("too quiet for the voice detector, but both heard it: done", p.finals() == ["Go back."], p.got)
    def quiet_noise():
        p = Pretend(["Thanks for watching."]); p.ears.heard = -1; p.apple("goat"); time.sleep(1.9); p.end()
        check("... and not when they heard different things", p.finals() == [], p.got)


    jobs = [threading.Thread(target=f) for f in (complete, breath, ahead, ahead_not, noise, unsure, late, loading, twice, two, let_go, before_key, off, video, quiet, quiet_noise)]
    [j.start() for j in jobs]; [j.join() for j in jobs]

    tidy = sd.tidy_reading
    check("notes on sounds are dropped", tidy("(music) Open Safari. [BLANK_AUDIO] ♪") == "Open Safari.", tidy("(music) Open Safari. [BLANK_AUDIO] ♪"))
    check("a phrase it got stuck on counts once", tidy("make it red " * 12, 1.5) == "make it red", tidy("make it red " * 12, 1.5))
    for heard, voice, apple, want in (("No, I don't like that go back. No, I don't like that go back. No, I don", 2.6, "No, I don't like that. Go back.", "No, I don't like that go back."),
                                      ("Ray Steve's Audio by 2. Ray Steve's Audio by 2. Ray Steve's Audio by 2. Ray Steve", 1.9, "Ray Steve's audio by two", "Ray Steve's Audio by 2.")):
        check("... also when it breaks off in the middle of a word", tidy(heard, voice, apple) == want, tidy(heard, voice, apple))
    check("... but a sentence that begins like the one before stays whole", tidy("Open the first door. Open the first dog", 6.0, "open the first door open the first dog").endswith("dog"))
    check("... but what you repeat yourself stays", tidy("go back back", 1.5) == "go back back")

    sent = []
    c = sd.Clauses(lambda clause, part_of, first: sent.append(clause)); c.begin()
    c.partial("Open Safari. Draw a", other="open Safari draw a"); check("the first command goes while you speak, once both heard it", sent == ["Open Safari"], sent)
    c.final("Open Safari. Draw a snowman with a red hat. Make it big."); check("each sentence is a step of its own", sent[1:] == ["Draw a snowman with a red hat", "Make it big"], sent)
    sent.clear(); c.begin(); c.partial("Open Safari and then draw a", other="open Sahara and then draw a"); check("... but not when they heard different words", sent == [], sent)
    c.partial("Open Safari and then draw a", other="open Sahara and then draw a"); check("... until it read the same twice", sent == ["Open Safari"], sent); c = sd.Clauses(lambda clause, part_of, first: sent.append(clause)); sent.clear(); c.begin(); c.partial("Open Safari and scroll down", other="open Safari and scroll down"); c.final("Open Safari, scroll down a bit.")
    check("a last reading that words it differently repeats nothing", sent[0] == "Open Safari" and len(sent) == 2 and "Safari" not in sent[1], sent)

    live = sd.Live.__new__(sd.Live); live.heard_twice = ("Draw a snowman with a red heart.", "draw a snowman with a red hat")
    check("Haiku gets both hearings when they differ", "red hat" in live.other_hearing("Draw a snowman with a red heart"), live.other_hearing("Draw a snowman with a red heart"))
    live.heard_twice = ("Open the file.", "open the file"); check("... and only then", live.other_hearing("Open the file") == "")
    for said, want in [("open a new cloud chat", "open a new Claude chat"), ("open cloud desktop app", "open Claude desktop app"), ("open plot code", "open Claude Code"),
                       ("upload it to the cloud", "upload it to the cloud"), ("search cloud storage", "search cloud storage"), ("Click on Donut. Safe", "Click on don't save"), ("click on don't sail", "click on don't save"),
                       ("don't say that", "don't say that"), ("search YouTube for Gotham Chase", "search YouTube for Gotham Chess" if "Gotham Chess" in sd._own_words() else "search YouTube for Gotham Chase")]:
        check(f"{said!r} → {want!r}", sd.fix_heard(said) == want, sd.fix_heard(said))
    for text in ("Draft an email to", "Send a message to", "Write it to", "call it the"): check(f"{text!r}: a name comes, it waits {sd.voice_pause(text)} s", sd.voice_pause(text) == 2.0)
    for text in ("what are you looking for", "scroll down and", "go back to the page I came from"): check(f"{text!r} waits no longer than before", sd.voice_pause(text) <= 1.1, sd.voice_pause(text))
    check("a “to” before a pause is no “too”", sd.likelier("Write it too.", "Write it to") == "Write it to" and sd.likelier("I want that too.", "I want that too") == "I want that too." and sd.likelier("Write it too.", "") == "Write it too.")
    for heard, apple, want in (("Raise Steve's audio bye to", "Raise Steve's audio by two", "Raise Steve's audio by two"), ("Turn it down by for", "turn it down by four", "Turn it down by four"), ("Go to", "go to", "Go to"),
                               ("Send it to", "send it to", "Send it to"), ("Raise it by two.", "raise it by two", "Raise it by two."), ("What is it for?", "what is it four", "What is it for?")):
        check(f"{heard!r} / {apple!r}: a number at the end is one", sd.likelier(heard, apple) == want, sd.likelier(heard, apple))
    for heard, want in (("Press Enter. Twice.", "Press Enter twice"), ("Scroll down. A little.", "Scroll down a little"), ("Zoom in, three times.", "Zoom in three times"), ("I told him. Twice.", "I told him. Twice."), ("Open Safari. A little.", "Open Safari. A little."), ("Scroll down.", "Scroll down.")):
        for app in ("google chrome", "blender"):
            was, sd._front_app = sd._front_app, lambda app=app: app
            try: check(f"{heard!r} → {want!r} ({app} in front)", sd.how_much(heard) == want, sd.how_much(heard))
            finally: sd._front_app = was
    for text in ("new tab", "close this tab", "Close the window.", "clear it", "underline that", "pause the video", "skip the ad", "full screen"): check(f"{text!r}: whatever follows, it stays right, so {sd.voice_pause(text)} s", sd.voice_pause(text) <= 0.27, sd.voice_pause(text))
    for text in ("mute", "go back", "open safari", "scroll down", "press enter", "zoom in", "play the video", "volume up"): check(f"{text!r} can still turn into something else ({text} ... the tab, twice, a little): {sd.voice_pause(text)} s", 0.35 <= sd.voice_pause(text) <= 0.45, sd.voice_pause(text))
    for text, least in (("close", 0.8), ("open google", 0.8), ("search for cats", 0.7)): check(f"{text!r} could go on: {sd.voice_pause(text)} s", sd.voice_pause(text) >= least, sd.voice_pause(text))
    for heard, apple, want in (("Then right, hello Andrew, it has been", "", "Then write, hello Andrew, it has been"), ("Then, right, hello Andrew, it has", "", "Then, write, hello Andrew, it has"), ("Right, hello Andrew, how are you", "", "Write, hello Andrew, how are you"),
                               ("Make the subject black. Then right, hello Andrew, it has", "", "Make the subject black. Then write, hello Andrew, it has"), ("Right that in red", "Write that in red", "Write that in red"), ("Right, thanks for the photos", "Write thanks for the photos", "Write, thanks for the photos"),
                               *((same, other, same) for same, other in (("Right. Hello.", ""), ("Right, hello there", ""), ("Go left, then right", ""), ("Right click on the file", "Write click on the file"), ("Left, right, up", ""), ("Turn right. Hello Andrew, how are you", ""),
                                                                         ("Right that in red", "right that in red"), ("Right, open Safari", "right open Safari"), ("The right hello page is this", ""), ("Move it to the right half", "")))):
        check(f"{heard!r} / {apple!r} → {want!r}", sd.meant_write(heard, apple) == want, sd.meant_write(heard, apple))
    for text in ("stop", "yes", "no"): check(f"{text!r} waits {sd.voice_pause(text)} s", sd.voice_pause(text) <= 0.2)
    for whisper, apple, want in [("Choose Blender.", "close blender", "close blender"), ("Know that.", "undo that", "undo that"), ("Draw a cat.", "scroll down", "Draw a cat."),
                                 ("Scroll down.", "scroll town", "Scroll down."), ("Sand it.", "send it", "Sand it."), ("Close the foot tab.", "", "Close the foot tab.")]:
        check(f"{whisper!r} / {apple!r} → {want!r}", sd.likelier(whisper, apple) == want, sd.likelier(whisper, apple))
    for whisper, apple, sure, want in [("it.", "yes close it", -0.65, "yes close it"), ("Open the new throne.", "open Google Chrome", -1.94, "open Google Chrome"),
                                       ("Open Google Chrome and open YouTube minute and", "Open Google Chrome and open YouTube and", -0.66, "Open Google Chrome and open YouTube and"),
                                       ("Close this window.", "close this window", -0.05, "Close this window."), ("yes", "yes send it", -0.1, "yes"),
                                       ("Tell me a joke.", "open mail", -1.2, "Tell me a joke."), ("Sand it.", "send it", -1.5, "Sand it."), ("Hello there.", "type hello there", -1.5, "Hello there."), ("it.", "send it", -0.8, "it.")]:
        check(f"as sure as {sure}: {whisper!r} / {apple!r} → {want!r}", sd.likelier(whisper, apple, sure) == want, sd.likelier(whisper, apple, sure))
    check("a command written twice counts once", tidy("Close Blender. Close Blender. Close Blender. Close", 0.9, "close blender") == "Close Blender.", tidy("Close Blender. Close Blender. Close Blender. Close", 0.9, "close blender"))
    check("... unless you said it twice", tidy("Undo that. Undo that.", 1.6, "undo that undo that") == "Undo that. Undo that.")
    prompt = sd.expected_words(); check("Whisper's hints hold nothing that would lose work", not any(w in prompt.lower() for w in ("delete", "send", "close", "quit", "buy")), prompt)

    # ---------------------------------------------------------------- the talk key and the ears together
    class Lines:
        def __init__(self): self.lines = []
        def line(self, text): self.lines.append(text)
        def only_log(self, text): pass
        def live(self, text): pass
        def clear(self): pass
    class NoHaiku:
        acted = stalled = False; proc = None; trace = {}
        def __getattr__(self, name): return lambda *a, **k: None
    sd.chime = lambda name: None; sd.bring_up = lambda: True; sd.go_back = lambda app: None; sd.front_app = lambda: None; sd.dictation = lambda text: None
    def keyed(answers, after=0.25):
        """Voice mode as live_main sets it up, with a pretend microphone."""
        done, p, lines = [], Pretend(answers, after), Lines()
        def handle(text, out, note=""): done.append((round(p.now(), 2), text))
        handle.compose = lambda text, extra="": text
        v = sd.Voice.__new__(sd.Voice); v.live = sd.Live(handle, NoHaiku(), lines); v.printer = lines; v.speaker = v.talker = None; v.told_at = -1e9
        v.speaking, v.quiet_since, v.spoken, v.listening, v.key, v.pressed_at, v.by_press = False, 0.0, "", False, None, 0.0, False
        v.loudest, v.warned, v.opened, v.closing, v.came_from, v.switch = 1.0, True, time.monotonic(), False, None, threading.Lock()
        v.current = v.last_heard = v.skip = ""; v.partial_at = 0.0
        v.clauses = sd.Clauses(lambda c, part_of, first: v.live.submit(c, heard=True, part_of=part_of, first=first), note=lines.line)
        v.live.voice = v; v.ears, p.ears.on, p.ears.on_event = p.ears, False, v._heard
        return v, p, done
    def held(front=False):
        v, p, done = keyed(["Open YouTube."]); sd.my_window_in_front = lambda: v.listening
        p.voice(True); time.sleep(0.6); p.voice(False); time.sleep(0.4)
        check("said before the key: nothing happens", done == [] and p.asked == [], (done, p.asked))
        v.key_down(); time.sleep(0.2); p.voice(True); time.sleep(0.7); p.apple("open you"); t = p.now(); v.key_up(); time.sleep(0.3); p.end()
        check("hold, talk, let go: done once, with all its words", [x for _, x in done] == ["Open YouTube"] and not v.listening, (done, v.printer.lines))
        check(f"... {done[0][0] - t if done else 9:.2f} s after letting go", done and done[0][0] - t < 0.7, done)
    def tapped():
        v, p, done = keyed(["Scroll down.", "Go back."]); sd.my_window_in_front = lambda: v.listening
        v.key_down(); v.key_up(); time.sleep(0.1); talk(p, (0.6, 0.9, "scroll down"))
        p.voice(True); time.sleep(0.5); p.apple("go back"); v.key_down(); v.key_up(); time.sleep(0.3)
        check("tap, two commands, tap in the middle of the second: both done once", [x for _, x in done] == ["Scroll down", "Go back"] and not v.listening, (done, v.printer.lines))
        p.voice(False); time.sleep(0.2); n = len(p.asked); talk(p, (0.5, 0.8, "open mail")); p.end()
        check("... and after that nothing is read or done", len(p.asked) == n and len(done) == 2, (p.asked, done))
    def slow():
        v, p, done = keyed(["Open YouTube."], after=5); sd.my_window_in_front = lambda: v.listening
        v.key_down(); p.voice(True); time.sleep(0.7); p.apple("open YouTube"); v.key_up(); time.sleep(0.2); p.end()
        check("letting go while Whisper hangs: Apple's words are done", [x for _, x in done] == ["open YouTube"], done)
    held(); tapped(); slow()
    for said_so, want in [("Type are the new updates, uh, working in this?", "Type are the new updates working in this?"), ("Um, open the Claude desktop app.", "Open the Claude desktop app."),
                          ("Type can you check the, uh, second test again?", "Type can you check the second test again?"), ("Go to my um repositories", "Go to my repositories"), ("Buy eggs, milk, uh, bread.", "Buy eggs, milk, bread."),
                          ("Close it. Uh, open Notes.", "Close it. Open Notes."), ("Close this, um.", "Close this."), ("Type we should uh", "Type we should"), ("Uh, um, so open it", "So open it"), ("Type I am late, uhh...", "Type I am late..."),
                          ("UM open the Claude app.", "Open the Claude app.")]:
        check(f"“uh” and “um” stay out: {said_so}", sd.tidy_reading(said_so) == want, sd.tidy_reading(said_so))
    for said_so in ["Uh-huh.", "Uh huh.", "Type uh-oh, that broke.", "Go to the UM website", "Type you know, I mean, it is like a game", "Open the album", "Type no, no, no, that is wrong", "Type the drum hums", "Search for uhd monitors", "Type he said hmm"]:
        check(f"... and everything else stays: {said_so}", sd.tidy_reading(said_so) == said_so, sd.tidy_reading(said_so))
    p = Pretend(["Um."]); talk(p, (0.5, 1.4, "")); p.end()
    check("a lone “um” is nothing", p.finals() == [] and not any(e[0] == "failed" for e in p.got), p.got)
    p = Pretend(["Type are the new updates, uh, working in this?"]); talk(p, (2.0, 1.4, "type are the new updates working in this")); p.end()
    check("what is handed on has no “uh”", p.finals() == ["Type are the new updates working in this?"], p.finals())
    def cohere():
        p = Pretend(["Open YouTube."], sure=-0.2); p.ears.result("whisper", {"ready": True, "by": "cohere"}); talk(p, (1.6, 1.0, "open YouTube")); p.end()
        names = p.asked[0].get("names", "").split("\n")
        check("Cohere's model is told the names, and a sentence of 1.6 s no short commands", "YouTube" in names and "Undo" not in names, names)
        check("... its certainty is put on Whisper's scale", p.ears.sure == -0.4 and p.finals() == ["Open YouTube."], (p.ears.sure, p.finals()))
        p = Pretend(["Undo."]); p.ears.by = "cohere"; talk(p, (0.5, 0.8, "")); p.end()
        check("a voice of half a second may be a short command", "Undo" in p.asked[0].get("names", "").split("\n"), p.asked)
        p = Pretend(["Undo."]); talk(p, (0.5, 0.8, "")); p.end()
        check("Whisper gets its prompt and no names", "names" not in p.asked[0] and "prompt" in p.asked[0] and p.ears.sure == -0.1, p.asked)
        seen, sd._names_on_screen = sd._names_on_screen, lambda: ["Send", "Delete forever", "Send later", "Yes", "Anna Berg", "Post"]
        names = sd.expected_names(0.5); sd._names_on_screen = seen
        check("nothing that sends, deletes or says yes is ever expected", "Anna Berg" in names and not {"Send", "Delete forever", "Send later", "Yes", "Post", "Do it"} & set(names), names)
        game, sd._game_on = sd._game_on, lambda: True
        names = sd.expected_names(0.5); sd._game_on = game
        check("in a game the moves are expected, and nothing else", "Left" in names and "YouTube" not in names, names)
    cohere()

elif sd.whisper_ready() and sd.listen_binary():
    import os, signal
    with tempfile.TemporaryDirectory() as folder:
        joined, spans = Path(folder) / "all.wav", []
        said = ["Click on don't save.", "Scroll down a little more.", "Switch to the next tab."]
        with wave.open(str(joined), "wb") as out:
            out.setnchannels(1); out.setsampwidth(2); out.setframerate(16000); out.writeframes(bytes(16000))
            for i, text in enumerate(said):
                clip = Path(folder) / f"{i}.wav"
                subprocess.run(["say", "-v", "Rishi", "-o", str(clip), "--data-format=LEI16@16000", text], check=True)
                with wave.open(str(clip)) as w: out.writeframes(w.readframes(w.getnframes()))
                out.writeframes(bytes(2 * 16000 * 13 // 10))
        with wave.open(str(joined)) as w: seconds = w.getnframes() / 16000
        plain = lambda x: " ".join(sd.plain_words(x))
        levels = []
        def hear(file, seconds, during=lambda ears, got: None):
            got = []
            ears = sd.WhisperEars(lambda kind, value: got.append((kind, value)), pause_for=sd.voice_pause, expect=sd.expected_words)
            ears.extra += ["--file", str(file), "--stay"]; ears.start(); end = time.monotonic() + seconds + 2.0
            during(ears, got); time.sleep(max(0.0, end - time.monotonic())); ears.close(); levels.append(sum(k == "level" for k, _ in got) / (seconds + 2.0))
            return ears.by, [v for k, v in got if k == "final"]
        def right(finals): return list(map(plain, finals)) == list(map(plain, said))
        cohere = sd.cohere_ready() and sd.hear_binary()
        if cohere:
            by, finals = hear(joined, seconds)
            check("the real helper with Cohere's model: three recordings, three commands, word for word", by == "cohere" and right(finals), (by, finals))
            def stop_it(ears, got):  # as if it had crashed, after the first sentence
                until = time.monotonic() + 6
                while not any(k == "final" for k, _ in got) and time.monotonic() < until: time.sleep(0.05)
                for pid in subprocess.run(["pgrep", "-P", str(ears.proc.pid), "blackbird-hear"], capture_output=True, text=True).stdout.split(): os.kill(int(pid), signal.SIGKILL)
            by, finals = hear(joined, seconds, stop_it)
            check("... it stops in the middle: Whisper reads on, and no sentence is lost", by == "whisper" and right(finals), (by, finals))
            left = subprocess.run(["pgrep", "-f", str(sd.HEAR_BIN)], capture_output=True, text=True).stdout.split()
            check("... and nothing of it is left running", not left, left)
            import array, math, random, struct
            random.seed(3); noises = {"a fan": [random.gauss(0, 0.03) for _ in range(24000)], "a hum": [0.1 * math.sin(i / 25) + random.gauss(0, 0.003) for i in range(24000)],
                                      "typing": [random.gauss(0, 0.3) * math.exp(-(i % 2300) / 90) for i in range(24000)], "nothing at all": [0.0] * 24000}
            program = subprocess.Popen([str(sd.hear_binary()), *(str(sd.COHERE_DIR / name) for name in sd.COHERE_MODELS)], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
            program.stdout.readline()
            def read(sound, names):
                names = "\n".join(names).encode()
                program.stdin.write(struct.pack("<II", len(sound), len(names)) + names + array.array("f", sound).tobytes()); program.stdin.flush()
                return json.loads(program.stdout.readline())
            wrote = {what: text for what, sound in noises.items() if (text := read(sound, sd.expected_names(0.6))["text"])}
            check("a fan, a hum, typing and silence are no words, whatever it expects to hear", not wrote, wrote)
            clip = Path(folder) / "name.wav"
            subprocess.run(["say", "-v", "Tara", "-o", str(clip), "--data-format=LEI16@16000", "Open Figma"], check=True)
            with wave.open(str(clip)) as w: sound = [x / 32768 for x in array.array("h", w.readframes(w.getnframes()))]
            check("a name on the screen is spelled as it stands there", "Figma" in (text := read(sound, ["Inbox", "Figma", "Drafts"])["text"]), text)
            game, sd._game_on = sd._game_on, lambda: True; short = sd.expected_names(0.3); heard = {}
            for word in ("up", "left", "down", "oh", "yeah", "okay"):
                subprocess.run(["say", "-v", "Tara", "-o", str(clip), "--data-format=LEI16@16000", word], check=True)
                with wave.open(str(clip)) as w: heard[word] = read([0.0] * 4000 + [x * 0.3 / 32768 for x in array.array("h", w.readframes(w.getnframes()))] + [0.0] * 4000, short)["text"].strip(".!").lower()
            check("in a game “up” said alone is “Up.” (it was “I'll go.”), and “oh”, “yeah” and “okay” stay what they are", {w: [m for m, _, _ in sd.moves_in(text)] for w, text in heard.items()} == {"up": ["up"], "left": ["left"], "down": ["down"], "oh": [], "yeah": [], "okay": []}, heard); sd._game_on = game
            long = [0.0] * 8000
            for _ in range(6):
                with wave.open(str(joined)) as w: long += [x / 32768 for x in array.array("h", w.readframes(w.getnframes()))]
            words = plain(read(long, [])["text"])
            check("more than 30 seconds at once: nothing is left out", len(long) > 16000 * 30 and words.count("tab") == 6 and words.count("save") == 6 and words.count("scroll") == 6, (len(long) / 16000, words))
            program.stdin.close(); program.wait(timeout=5)
        sd.NO_COHERE = True
        by, finals = hear(joined, seconds)
        check("the real helper with Whisper: three recordings, three commands, word for word", by == "whisper" and right(finals), (by, finals))
        check("how loud you are comes often enough for every syllable", levels[-1] > 7, levels)  # (the recording comes in tenths of a second)
else:
    print("(Whisper is not installed: the recordings were skipped)")
print(f"{count[0]} passed, {count[1]} failed"); sys.stdout.flush()
import os; os._exit(count[1] > 0)
