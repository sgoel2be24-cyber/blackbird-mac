import importlib.util, sys, time, threading
from pathlib import Path
sys.argv = ["blackbird.py", "--voice"]
spec = importlib.util.spec_from_file_location("blackbird", str(Path.home() / ".local/share/blackbird/blackbird.py"))
sd = importlib.util.module_from_spec(spec); spec.loader.exec_module(sd)
got = []
def submit(clause, part_of, first):
    st = None
    try: st = sd.plan(clause)
    except Exception as e: st = f"ERR {e}"
    got.append((clause, [x.label for x in st] if isinstance(st, list) else (st or "→ Haiku")))
c = sd.Clauses(submit)
phrases = [
    "Type hello how are you",
    "type hello, how are you doing today",
    "Can you type hello in the message box",
    "write hello and send it",
    "type what is the capital of France and press enter",
    "Type I am testing blackbird then press enter",
    "In Claude, type hello",
    "type hi Claude, can you help me with something",
    "Type tell me a joke.",
    "Can you write a message saying hi",
]
for ph in phrases:
    got.clear()
    c.final(ph); time.sleep(0.05)
    if c.held: c._flush() if hasattr(c, "_flush") else None
    print(f"\n🎙 {ph!r}")
    for clause, res in got: print(f"   {clause!r:45} {res}")
print()
for r in ["In Claude, type hello", "type hello in WhatsApp", "type 12+3", "type hello", "type the quick brown fox",
          "write a note saying buy milk", "type I live in India", "type meet me on Monday", "type hello and press enter"]:
    st, done, rest = sd.split_plan(r)
    print(f"split_plan {r!r:36} fast={[x.label for x in st] if st else None} rest={rest}")
