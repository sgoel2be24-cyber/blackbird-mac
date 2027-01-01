"""Hear a recording exactly as voice mode hears the microphone, and show what would be done and when.

  python tests/try_ears.py recording.wav [--no-whisper]     (nothing is clicked or typed)

The recording is played into blackbird-listen at its real speed; Voice, Clauses and Live are the real
ones, only the hands are missing. Times count from the moment the voice in the recording stops."""
import importlib.util, sys, threading, time, wave
from pathlib import Path
file, seconds = Path(sys.argv[1]).resolve(), None
sys.argv = ["blackbird.py", "--voice", *[a for a in sys.argv[2:] if a.startswith("--")]]
spec = importlib.util.spec_from_file_location("blackbird", str(Path(__file__).resolve().parent.parent / "blackbird.py"))
sd = importlib.util.module_from_spec(spec); spec.loader.exec_module(sd)
with wave.open(str(file)) as w:
    seconds = w.getnframes() / w.getframerate()
begun = [0.0]


class Lines:
    def line(self, text): print(f"{time.monotonic() - begun[0]:6.2f}  {text}", flush=True)
    def only_log(self, text): self.line(text)
    def live(self, text): pass
    def clear(self): pass


class NoHaiku:
    acted = stalled = False; proc = None; trace = {}
    def prefetch(self, request, message, still=None): lines.line(f"      (Haiku starts thinking about {request!r})"); return True
    def drop_prefetch(self): lines.line("      (… thrown away: you went on)")
    def stop(self): pass
    def interrupt(self): pass


lines = Lines()
def handle(text, out, note=""):
    steps, _, rest = sd.split_plan(text)
    time.sleep(1.5 if rest or not steps else 0.15)  # about what they take
    lines.line(f"DO {text!r}  {'⚡ ' + ', '.join(s.label for s in steps) if steps else ''}{'  🧠 ' + ' then '.join(rest) if rest or not steps else ''}{'  ' + note if note else ''}")
handle.compose = lambda text, extra="": text
live = sd.Live(handle, NoHaiku(), lines)
voice = sd.Voice.__new__(sd.Voice)
voice.told_at = -1e9
voice.live, voice.printer, voice.speaker, voice.talker = live, lines, None, None
voice.speaking, voice.quiet_since, voice.spoken, voice.listening = False, 0.0, "", True
voice.loudest, voice.warned, voice.opened, voice.closing = 1.0, True, time.monotonic(), False
voice.current = voice.last_heard = voice.skip = ""; voice.partial_at = 0.0
voice.clauses = sd.Clauses(voice._hand_on, note=lines.line, typing=live.begin_typing, telling=lambda: live.standing is not None)
sd.sound_playing = lambda: False


class Hands:  # a text field that only exists here
    text = ""
    def type_text(self, words): self.text += words; lines.line(f"      ⌨︎ {words!r}"); time.sleep(0.004 * len(words))
    def press_keys(self, keys): self.text = self.text[:-1] if keys == ["backspace"] else self.text; lines.line(f"      ⌨︎ [{'+'.join(keys)}]") if keys != ["backspace"] else None
    def _tap(self, key): self.text = self.text[:-1]
    def __getattr__(self, name): return lambda *a, **k: None


from types import SimpleNamespace
hands = Hands(); window = SimpleNamespace(pid=1, app="Notes", title="Notes", id=1, box=(0, 0, 900, 700))
sd.D = SimpleNamespace(actuator=hands, target=lambda: window, focus_target=lambda: None, last_input_t=0.0)
sd.may_control, sd.before_input, sd.MAC.in_text_field = lambda: True, lambda step: None, lambda: True
sd.run_fast = lambda steps, out: [lines.line(f"DO ⚡ {step.label}") for step in steps] and None
live.voice = voice
ears = voice.ears = voice._new_ears()
ears.extra = [*ears.extra, "--file", str(file), "--stay"]
begun[0] = time.monotonic()
heard = ears.result
def result(kind, event):
    if kind == "voice": lines.line("  \033[2m· voice " + ("quiet" if event.get("perhaps") else "on" if event["on"] else "off") + "\033[0m")
    if kind == "whisper" and "text" in event: lines.line(f"  \033[2m· read {event['text']!r}\033[0m")
    heard(kind, event)
ears.result = result
ears.start()
print(f"        {type(ears).__name__}, ready after {time.monotonic() - begun[0]:.2f} s"); begun[0] = time.monotonic()
time.sleep(seconds + 1.5)
ears.close()
if hands.text: print("        typed:", hands.text)
sys.stdout.flush()
import os; os._exit(0)
