"""Save questions on the real screen (~40 s; run it in Terminal, hands off): "don't save", "cancel" and "quit
without saving", in TextEdit (buttons macOS can name) and Blender (buttons only a picture shows).
Does nothing if either is already open: it only ever closes what it opened itself."""
import importlib.util, subprocess, sys, time
from pathlib import Path

sys.argv = ["blackbird.py"]
spec = importlib.util.spec_from_file_location("blackbird", str(Path(__file__).resolve().parent.parent / "blackbird.py"))
sd = importlib.util.module_from_spec(spec); spec.loader.exec_module(sd)
mac, D, count = sd.MAC, sd.D, [0, 0]
if mac.running("TextEdit") or mac.running("Blender"):
    sys.exit("TextEdit or Blender is open: not touching them")


def check(name, ok, detail=""):
    count[not ok] += 1
    print(("  ✓ " if ok else "  ✗ ") + name + ("" if ok else f"   {str(detail)[:300]}"), flush=True)


def say(q, test=lambda: True, wait=4.0, fails=False):
    t0 = time.monotonic()
    error = sd.run_fast(sd.plan(q) or [], lambda line: None) if sd.plan(q) else "not instant"
    took, ok = time.monotonic() - t0, sd._until(lambda: test() or None, wait) is not None
    check(f"{q!r} ({took:.2f} s)", ok and bool(error) == fails and not sd.ANSWER, (error, sd.ANSWER, sd.front_text()))
    sd.ANSWER.clear()


home = sd.front_app()
subprocess.run(["open", "-a", "TextEdit"], check=True); sd.wait_front("TextEdit", 8); time.sleep(1)
windows = lambda: [w for w in D.windows.windows() if w.app == "TextEdit"]
D.actuator.press_keys(["cmd", "n"]); time.sleep(1.0); had = len(windows())
D.actuator.type_text("blackbird test"); time.sleep(0.5)
say("close window"); time.sleep(0.8)
check("TextEdit asks about saving", len(windows()) >= had, windows())
say("don't save", lambda: len(windows()) < had)
if (app := mac.running("TextEdit")) is not None: app.terminate()  # (macOS may have done so by itself)

say("open blender"); sd.BLENDER.ready(); sd.wait_front("Blender", 10)
print("   ", sd.BLENDER.ask(op="run", code='add("cube", (0, 0, 1), 2, "red")').get("ok"))
time.sleep(1); gone = lambda: mac.running("Blender") is None
say("close blender"); time.sleep(1.2)
check("Blender asks about saving", not gone())
say("cancel"); time.sleep(1.0)
check("... 'cancel' keeps it open", not gone())
say("don't save", fails=True, wait=0.1)
check("... and 'don't save' does nothing when nothing asks", not gone())
say("close blender"); time.sleep(1.0)
say("click on don't save", gone, 6)
sd.go_back(home)
print(f"{count[0]} passed, {count[1]} failed", flush=True)
