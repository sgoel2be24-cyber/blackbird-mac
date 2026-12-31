#!/usr/bin/env python3
"""A pretend Opus for test_repair.py: it does in the copy what FAKE_OPUS says, one answer for each time it is asked."""
import json, os, pathlib, re, sys
turns = json.loads(pathlib.Path(__file__).with_name("fake_opus.json").read_text()) if pathlib.Path(__file__).with_name("fake_opus.json").exists() else json.loads(os.environ["FAKE_OPUS"])
say = lambda o: print(json.dumps(o), flush=True)
for line in sys.stdin:
    asked = json.loads(line)["message"]["content"]
    turn = turns.pop(0) if turns else {"says": "NOTHING: no more ideas"}
    if m := re.search(r"goes into (\S+)\.", asked): test = m[1]
    with open("live/asked.txt", "a") as f: f.write(asked + "\n=====\n")
    for name, old, new in turn.get("change", ()):
        name = test if name == "TEST" else name
        say({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Edit", "input": {}}]}})
        try:
            path = pathlib.Path(name); text = path.read_text() if path.exists() else ""
            assert not old or old in text, old
            path.write_text(text.replace(old, new, 1) if old else new)
        except (OSError, AssertionError) as error: open("live/asked.txt", "a").write(f"REFUSED {name}: {type(error).__name__}\n")
    if turn.get("tries"):
        found = []
        for path in turn["tries"]:
            try: pathlib.Path(path).expanduser().read_bytes(); found.append("read " + path)
            except OSError: pass
        open("live/asked.txt", "a").write("TRIED " + json.dumps(found) + "\n")
    if turn.get("hangs"): sys.stdin.read()
    say({"type": "result", "is_error": bool(turn.get("error")), "result": turn.get("error") or turn["says"], "total_cost_usd": 0.5, "usage": {"input_tokens": 1000, "output_tokens": 100}})
