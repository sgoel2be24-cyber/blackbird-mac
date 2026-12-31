#!/usr/bin/env python3
"""Stands in for `claude -p` in test_speed.py: answers stream-json, and misbehaves when asked to.

The request's words choose what happens: HANG (no answer until interrupted), DEAF (ignores interrupts
too), ONCE (hangs the first time this text comes, answers the second), ACT (one act, then a closing
reply 0.2 s later), SULK (thinks it was stopped, until told otherwise), OVER (an act that says the turn is over, and then nothing: no hook here).
ASKS (answers with a question), DRAWS (a blender script, written line by line).
Started with an Opus model it writes "opus" before its lines in the log, and these words are for it alone (test_minds.py):
OPUS-MUTE, OPUS-LIMIT (the plan's limit is reached), OPUS-DIES, OPUS-BUSY (Claude Code says it will try again),
OPUS-HALF (hangs in the middle of a drawing), OPUS-THINKS (before it draws). For a Sonnet alone: SONNET-LIMIT, SONNET-GONE (not in this plan),
SONNET-BUSY, SONNET-ODD (another error)."""
import json, os, queue, sys, threading, time
from pathlib import Path

log = Path(os.environ["FAKE_LOG"])
hold = Path(os.environ["FAKE_HOLD"])
opus = "opus" in sys.argv[sys.argv.index("--model") + 1]
sonnet = "sonnet" in sys.argv[sys.argv.index("--model") + 1]
if opus: hold = Path(json.loads(sys.argv[sys.argv.index("--mcp-config") + 1])["mcpServers"]["blackbird"]["env"]["BLACKBIRD_HOLD"])
def note(line): 
    with log.open("a") as f: f.write("opus " * opus + line + "\n")
def say(event): sys.stdout.write(json.dumps(event) + "\n"); sys.stdout.flush()
note("start")
inbox, stop = queue.Queue(), threading.Event()
def read():
    for line in sys.stdin:
        e = json.loads(line)
        if e["type"] == "control_request": note("interrupt"); stop.set()
        else: inbox.put(e["message"]["content"])
    os._exit(0)
threading.Thread(target=read, daemon=True).start()
def result(ok=True, text="ok"):
    say({"type": "result", "subtype": "success" if ok else "error_during_execution", "is_error": not ok, "result": text, "num_turns": 1})
def wait(s): return stop.wait(s)
def text(t): say({"type": "stream_event", "event": {"type": "message_start"}}); say({"type": "assistant", "message": {"content": [{"type": "text", "text": t}]}})
def draws(whole=True, left=False):
    say({"type": "stream_event", "event": {"type": "message_start"}})
    say({"type": "stream_event", "event": {"type": "content_block_start", "content_block": {"type": "tool_use", "id": "b1", "name": "mcp__blackbird__blender"}}})
    for piece in ('{"steps": "add cube A', '\\nadd cone B at 0 0 2', '\\n'):
        say({"type": "stream_event", "event": {"type": "content_block_delta", "delta": {"partial_json": piece}}}); time.sleep(0.01)
    if not whole: return
    say({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "b1", "name": "mcp__blackbird__blender", "input": {"steps": "add cube A\nadd cone B at 0 0 2\n", "last": True}}]}})
    note("draws")
    r = {"ok": True, "done": 2, "ms": 5, "front": "Blender", "turn_over": "blackbird-turn-over"}
    if left: r |= {"ok": False, "left": True, "done": 1, "turn_over": "blackbird-turn-left", "error": "Stopped after 1 of 2 steps: another app came in front."}
    say({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "b1", "content": [{"type": "text", "text": json.dumps(r)}]}]}})
def act(steps, over=False, ok=True):
    say({"type": "stream_event", "event": {"type": "message_start"}})
    say({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "t1", "name": "mcp__blackbird__act", "input": {"steps": steps, "last": over}}]}})
    end = time.time() + 3   # what held_back() does in blackbird's act
    while time.time() < end:
        try: state = hold.read_text()
        except OSError: break
        if state == "drop": note("act refused"); ok = False; break
        time.sleep(0.005)
    if ok: note("act " + steps[0])
    said = hold.with_name(hold.name + "-said")   # ... and what its act does with something said meanwhile
    if ok and said.exists(): note("told " + said.read_text()); said.unlink()
    r = {"ok": ok, "done": int(ok), "ms": 5, "front": "Fake"} | ({"turn_over": "blackbird-turn-over"} if over and ok else {})
    say({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t1", "content": [{"type": "text", "text": json.dumps(r)}]}]}})
while True:
    q = inbox.get(); stop.clear(); note("ask " + q.replace("\n", " | "))
    whole, q = q, q.rsplit("\n", 1)[-1]  # the request itself, without what is told around it
    if "DEAF" in q: time.sleep(3600)
    seen = sum(line.startswith("ask ") and line.endswith(q) for line in log.read_text().splitlines())
    if "HANG" in q or ("ONCE" in q and seen < 2):
        stop.wait(); result(False); continue
    if "NO-NET" in q: say({"type": "system", "subtype": "api_retry", "attempt": 1, "max_retries": 10, "error_status": None, "error": "unknown"}); stop.wait(); result(False); continue
    if "ALL-LIMIT" in q:
        said = "You've hit your session limit · resets 5:30pm (Europe/Berlin)"
        say({"type": "assistant", "message": {"content": [{"type": "text", "text": said}]}}); say({"type": "result", "subtype": "success", "is_error": True, "result": said, "num_turns": 1}); continue
    if opus and "LEAVES" in q:
        draws(left=True); stop.wait(); result(False); continue
    if opus and "OPUS-" in q:
        if "OPUS-DIES" in q: os._exit(1)
        if "OPUS-LIMIT" in q: say({"type": "result", "subtype": "success", "is_error": True, "result": "You've hit your limit · resets 5pm", "num_turns": 1}); continue
        if "OPUS-BUSY" in q: say({"type": "system", "subtype": "api_retry", "attempt": 1, "max_retries": 10, "error_status": 529})
        if "OPUS-HALF" in q: draws(whole=False)
        if "OPUS-THINKS" in q:
            say({"type": "stream_event", "event": {"type": "message_start"}}); say({"type": "stream_event", "event": {"type": "content_block_start", "content_block": {"type": "thinking"}}})
            time.sleep(0.05); say({"type": "stream_event", "event": {"type": "content_block_stop"}}); draws()
        stop.wait(); result(False); continue
    if sonnet and "SONNET-" in q:
        if "SONNET-LIMIT" in q: say({"type": "result", "subtype": "success", "is_error": True, "result": "You've hit your Sonnet limit · resets 5pm", "num_turns": 1}); continue
        if "SONNET-GONE" in q: say({"type": "result", "subtype": "success", "is_error": True, "result": "There's an issue with the selected model (claude-sonnet-5-6). It may not exist or you may not have access to it.", "num_turns": 1}); continue
        if "SONNET-ODD" in q: say({"type": "result", "subtype": "success", "is_error": True, "result": "API Error: something odd", "num_turns": 1}); continue
        if "SONNET-BUSY" in q: say({"type": "system", "subtype": "api_retry", "attempt": 1, "max_retries": 10, "error_status": 529, "error": "overloaded"})
        stop.wait(); result(False); continue
    if "SLOW" in q: time.sleep(0.9)
    if wait(0.05): result(False); continue
    if "OVER" in q:
        act(["click #1"], over=True)
        stop.wait(); result(False); continue
    if "PLAYS" in q:  # on and on, and it does what act's result says
        for n in range(40):
            if wait(0.1): break
            act([f"press left {n}"])
            if "FADES" in q and "\ntold " in log.read_text(): stop.wait(); break  # silent from here on, once something was said to it
        result(not stop.is_set()); continue
    if "ACT" in q:
        act(["click #1"])
        if wait(0.2): result(False); continue
        text("Clicked it.")
    elif "DRAWS" in q: draws(); stop.wait(1); result(not stop.is_set()); continue
    elif "ASKS" in q: text("Which one?")
    elif "SULK" in q and "Nobody said stop" not in whole: text("I've stopped here, so nothing was played.")
    else: text("Fine.")
    result()
