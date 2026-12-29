"""Which microphone is listened to, and what is said when it hears nothing (2026-12-28: headphones were plugged in, macOS had chosen their
microphone, that was muted, and blackbird asked for a permission it had). The microphone is not opened, nothing is recorded."""
import importlib.util, json, subprocess, sys, time, types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.argv = ["blackbird.py"]
spec = importlib.util.spec_from_file_location("blackbird", str(ROOT / "blackbird.py"))
sd = importlib.util.module_from_spec(spec); spec.loader.exec_module(sd)
W = sd.WINDOW
ok = fail = 0


def check(name, cond, more=""):
    global ok, fail
    ok += bool(cond); fail += (not cond)
    print(("✓ " if cond else "✗ ") + name + (f"   {more}" if more != "" and not cond else ""))


binary = str(sd.listen_binary())
MAC, JACK, PODS, MUTED = {"name": "Mac", "own": True}, {"name": "Jack"}, {"name": "Pods"}, {"name": "Jack", "muted": True}
def pick(mics, chosen, *deaf):
    out = subprocess.run([binary, "--pick", json.dumps({"mics": mics, "chosen": chosen, "deaf": deaf})], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30).stdout
    got = json.loads(out); return got["using"], got["instead"]
for name, args, want in [
        ("the one chosen in macOS", ([MAC, JACK], "Jack"), ("Jack", "")),
        ("the Mac's own, when that is chosen", ([MAC, JACK], "Mac"), ("Mac", "")),
        ("the headphones' one is muted: the Mac's own", ([MAC, MUTED], "Jack"), ("Mac", "Jack")),
        ("the headphones' one sent only silence: the Mac's own", ([MAC, JACK], "Jack", "Jack"), ("Mac", "Jack")),
        ("the Mac's own is muted, too: the chosen one, so that you are told", ([MAC | {"muted": True}, MUTED], "Jack"), ("Jack", "")),
        ("both sent only silence: the chosen one", ([MAC, JACK], "Jack", "Jack", "Mac"), ("Jack", "")),
        ("the Mac's own is muted and another is there: not that one unasked", ([MAC | {"muted": True}, PODS], "Mac"), ("Mac", "")),
        ("the chosen one is gone: the Mac's own", ([PODS, MAC], "Jack"), ("Mac", "")),
        ("a Mac without one of its own", ([PODS], "Jack"), ("Pods", "")),
        ("none at all", ([], "Jack"), ("", ""))]:
    got = pick(*args); check(name, got == want, got)
which = subprocess.run([binary, "--which"], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30).stdout
check("it can say which one it would take on this Mac", '"using"' in which or "no microphone" in which, which)

lines = []
v = sd.Voice.__new__(sd.Voice); v.printer = types.SimpleNamespace(line=lines.append); v.warned, v.loudest, v.opened, v.ears, v.microphone = False, 0.0, time.monotonic() - 60, None, ("", "")
v.ears = ears = sd.AppleEars(v._heard)
def says(**event):
    lines.clear(); ears.result("microphone", {"type": "microphone", **event}); return " ".join(lines)
kind = lambda line: (W.meaning(line) or {}).get("kind")
told = says(using="Mac", instead="Jack", why="muted")
check("another one taken: said once", "Jack is muted" in told and "listening with the Mac" in told, told)
check("... as a note, not as a problem", kind(told) == "note", W.meaning(told))
check("... and not again each time you talk", says(using="Mac", instead="Jack", why="muted") == "")
check("... but another change is", "Pods is silent" in says(using="Mac", instead="Pods", why="silent"))
told = says(silent="Jack", allowed=True)
check("silence with the permission: what is wrong, and nothing of a permission", "Jack" in told and "Sound → Input" in told and "Privacy" not in told and "Allow" not in told, told)
check("... that is a problem for you to see", kind(told) == "problem", W.meaning(told))
told = says(silent="Jack", allowed=False)
check("silence without it: the permission", "Allow" in told and "Privacy & Security → Microphone" in told and kind(told) == "problem", told)
told = says(hears="Jack"); check("there is sound now: the notice goes", "microphone back" in told and told.strip()[2:] in W._HEARS, told)
lines.clear(); v.warned = False; ears.result("level", {"type": "level", "rms": 0.0}); check("silent pieces alone say nothing: blackbird-listen knows more", lines == [], lines)
v.ears = None; v._heard("level", 0.0); check("without it (Moonshine) they do", len(lines) == 1 and "only silence" in lines[0], lines)
whisper = sd.WhisperEars.__new__(sd.WhisperEars); got = []; whisper.lock = ears.lock; whisper.on_event = lambda k, value: got.append((k, value)); whisper.closed = True
whisper.result("microphone", {"type": "microphone", "using": "Mac", "instead": "Jack"}); check("with Whisper or Cohere it is the same", got and got[0][0] == "which", got)
print(f"\n{ok} ok, {fail} wrong")
sys.exit(bool(fail))
