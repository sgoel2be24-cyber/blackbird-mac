"""Two sessions: Haiku for nearly everything, Opus for building in Blender and for code only (2026-12-23). Who gets what, what each knows
of the other, and Haiku taking over when Opus cannot. Nothing here touches the screen, Blender or Claude."""
import importlib.util, json, os, queue, sys, tempfile, threading, time
from pathlib import Path
from types import SimpleNamespace
here = Path(__file__).resolve().parent
tmp = Path(tempfile.mkdtemp())
os.environ.update(BLACKBIRD_CLAUDE=str(here / "fake_claude.py"), FAKE_LOG=str(tmp / "log"), FAKE_HOLD=str(tmp / "hold"),
                  BLACKBIRD_BLENDER_SOCKET=str(tmp / "no-blender.sock"))
os.chmod(here / "fake_claude.py", 0o755)
sys.argv = ["blackbird.py", "--voice"]
spec = importlib.util.spec_from_file_location("blackbird", str(here.parent / "blackbird.py"))
sd = importlib.util.module_from_spec(spec); spec.loader.exec_module(sd)
sd.may_control = lambda: True  # (whoever runs this may have no Accessibility permission)
sd.HOLD_FILE, sd.STOP_FILE = tmp / "hold", tmp / "stop"
log = tmp / "log"

ok = fail = 0
def check(name, cond, more=""):
    global ok, fail
    ok += bool(cond); fail += (not cond)
    print(("✓ " if cond else "✗ ") + name + ("" if cond else f"   {more}"), flush=True)
def lines(): return log.read_text().splitlines() if log.exists() else []
def until(test, seconds=3.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if test(): return True
        time.sleep(0.01)
    return bool(test())

# ---------------------------------------------------------------- whose work is it
O = sd.for_opus
for q in ["draw a snowman in Blender", "open Blender and make a car", "make a 3D model of a house", "draw a red car", "draw me a funny cat",
          "Can you draw me a rocket?", "sketch a tree", "find a picture of a cat on Google and draw it in Blender", "draw another snowman",
          "make a painting of the sea", "draw a house on a hill"]:
    check(f"Opus, from anywhere: {q!r}", O(q, "Safari", "Mars - Wikipedia"))
for q in ["open Safari and search for cats", "summarise this page", "reply to the last mail", "make a new folder", "make it bigger", "legs",
          "draw a conclusion from this page", "draw a line under the second word", "search for how to draw a cat on YouTube", "close Blender",
          "close Blender and open my notes", "drag the window to the left", "what time is it", "click on the drawing", "make a table with three columns",
          "write a mail to Sam that says the drawing is done", "type draw", "paint the town"]:
    check(f"Haiku, with Safari in front: {q!r}", not O(q, "Safari", "Mars - Wikipedia"))
for q in ["make it look like a Lamborghini", "put a ball on the edge of the table", "it should look real", "make a car on the road", "add a text that says hello",
          "let him hold a photo in his hand", "turn it into a castle", "add two trees next to it", "give him a red hat", "no, a dog", "add legs and a tail", "a dog",
          "make the face more detailed", "build a house", "now add a chimney and some smoke"]:
    check(f"Opus, building with Blender in front: {q!r}", O(q, "Blender", ""))
for q in ["Close this window", "close the render window", "save it", "save it on the desktop", "render it", "zoom in", "what do you see", "make the hat green", "bigger",
          "make it a bit bigger", "make the walls of the house brown", "give me a top view", "make a copy of the file", "undo that", "delete the tree", "yes", "press tab",
          "create a new blender file", "take a screenshot", "scroll down", "make a new folder", "rotate it", "how many objects are there", "what is 12 times 12?", "type hello"]:
    check(f"Haiku, though Blender is in front: {q!r}", not O(q, "Blender", ""))
for q in ["write a python script that renames my photos", "fix the bug in this file", "build me a website for my bakery", "write a function that sorts a list", "debug this code",
          "Can you create a python program for a calculator", "make a todo app", "refactor this function"]:
    check(f"Opus, code: {q!r}", O(q, "Safari", "Mars - Wikipedia") and sd.for_code(q))
    check("... said to an assistant in front, it is only typed there: not Opus", not O(q, "Claude", "Claude") and not O(q, "Google Chrome", "ChatGPT"))
for q in ["write a script for my youtube video", "open the code tab", "search for python code", "copy the code", "run the script", "make the code bigger", "go to the python website",
          "write a mail to Sam that says the script is done", "write a poem about code", "reply that the function works", "click on the website link", "type my verification code",
          "open my website", "close vs code", "what does this code do"]:
    check(f"Haiku, not code to write: {q!r}", not O(q, "Safari", "Mars - Wikipedia"))
for q in ["open Safari and look for a picture of a Ferrari", "search for a Ferrari", "send an email to Sam", "go back to Chrome", "switch to Notes and write this down",
          "close Blender and tidy up", "what time is it", "open youtube.com", "play some music", "what's the weather like"]:
    check(f"Haiku, even with Blender in front: {q!r}", not O(q, "Blender", ""))
for app, title in [("Freeform", ""), ("Google Chrome", "Excalidraw"), ("Notes", "Shopping"), ("Safari", "Untitled – Canva"), ("Figma", "x")]:
    check(f"a drawing app in front ({app} {title}): draw there, with Haiku", not O("draw a circle", app, title))
check("... unless Blender is named", O("draw a circle in Blender", "Freeform", ""))
for q, whose in [("legs", True), ("with a red hat", True), ("a scarf", True), ("no, a dog", True), ("no, bigger", False), ("close it", False), ("yes", False), ("scroll down", False)]:
    check(f"right after something was built: {q!r} is for {'Opus' if whose else 'Haiku'}", O(q, "Terminal", "", drawing=True) == whose)
check("a scrap while Blender is still opening is for Opus", O("with a red hat", "Terminal", "", drawing=True) and not O("open Safari and find cats", "Terminal", "", drawing=True))
t = time.perf_counter(); [O("make the hat of the second snowman a little bigger and green please", "Blender", "") for _ in range(1000)]
check("deciding takes no time", (took := time.perf_counter() - t) < 0.2, f"{took:.3f} ms each")

# ---------------------------------------------------------------- Haiku is what it was
class Popen:
    seen = []
    def __init__(s, args, **k): s.args, s.env, s.stdout = args, k["env"], []; Popen.seen.append(s)
    def poll(s): return None
real, sd.subprocess.Popen = sd.subprocess.Popen, Popen
h, o = sd.Haiku(), sd.Opus(); h.start(); o.start()
sd.subprocess.Popen = real
ha, oa = (p.args for p in Popen.seen)
check("Haiku's command line is unchanged", ha[ha.index("--model") + 1:ha.index("--model") + 4] == ["claude-haiku-5-5", "--effort", "low"] and [env := json.loads(ha[ha.index("--mcp-config") + 1])["mcpServers"]["blackbird"].pop("env"), env.pop("BLACKBIRD_ALONG")] and env == json.loads(sd.MCP_CONFIG)["mcpServers"]["blackbird"]["env"] and list(json.loads(sd.MCP_CONFIG)["mcpServers"]["blackbird"]["env"]) == ["BLACKBIRD_MAIN"]
      and json.loads(sd.MCP_CONFIG)["mcpServers"]["blackbird"]["env"]["BLACKBIRD_MAIN"] == str(os.getpid()), ha[:9])
check("Opus' differs in the model and its hold file only", oa[oa.index("--model") + 1] == "claude-opus-5-6" and [i for i, (a, b) in enumerate(zip(ha, oa)) if a != b] == [3, 9] and len(ha) == len(oa), [i for i, (a, b) in enumerate(zip(ha, oa)) if a != b])
check("each holds back its own acts", h.hold != o.hold and json.loads(oa[oa.index("--mcp-config") + 1])["mcpServers"]["blackbird"]["env"]["BLACKBIRD_HOLD"] == str(o.hold))

# ---------------------------------------------------------------- the pair
for kind in (sd.Haiku, sd.Opus): kind.START, kind.FIRST_START, kind.SILENT = 0.4, 0.8, 0.8
FRONT = ["Safari", "Mars"]
sd.in_front = lambda: tuple(FRONT)
sd._front_app = lambda: ""  # else a Blender that happens to be open takes "make the hat smaller" for an instant command
drawn = []
sd.BUILD.part = lambda key, steps: drawn.append(steps)
def pair():
    log.write_text(""); (tmp / "hold").unlink(missing_ok=True); (tmp / "hold-opus").unlink(missing_ok=True)
    m = sd.Minds(); m.warm(prime=True); return m
def ask(m, text, **k):
    shown = []; t = time.monotonic(); trace = m.ask(k.get("make") or text, shown.append, request=text)
    return trace, shown, time.monotonic() - t
def asked(who=""): return [l[len(who) + 1:] if who else l for l in lines() if l.startswith(f"{who} ask" if who else "ask")]

m = pair()
trace, shown, _ = ask(m, "hello")
check("an everyday request: Haiku, and Opus is not even started", trace["reply"] == "Fine." and not m.opus.alive() and not any(l.startswith("opus") for l in lines()), lines())
m.get_ready()
check("Blender opens: Opus wakes up in the background", until(lambda: "opus start" in lines()), lines())
time.sleep(0.15); check("... and is asked nothing until there is something to build", not asked("opus"), lines())
m.get_ready(); m.get_ready(); time.sleep(0.05)
check("... once", lines().count("opus start") == 1, lines())
FRONT[:] = ["Blender", ""]
trace, shown, took = ask(m, "draw a car, it DRAWS")
check("a drawing goes to Opus, and shows while it is written", "opus draws" in lines() and any("Opus: building in Blender by hand" in x for x in shown) and drawn and drawn[-1] == "add cube A\nadd cone B at 0 0 2\n" and trace["ok"], (shown, lines()))
check("... told what Haiku did before", any("the person asked and was answered: 'hello'" in l for l in asked("opus")), asked("opus"))
trace, shown, _ = ask(m, "give it a roof")
check("the next part too, without hearing the same news again", len(asked("opus")) == 2 and "Meanwhile" not in asked("opus")[-1], asked("opus"))
trace, shown, _ = ask(m, "send an email about it")
check("other work is Haiku's, told what Opus drew", "draw a car, it DRAWS" in asked()[-1] and "give it a roof" in asked()[-1] and asked()[-1].endswith("send an email about it"), asked()[-1])
check("no name before Haiku's own lines", not any("Opus" in x for x in shown), shown)
FRONT[:] = ["Safari", "Mars"]
trace, shown, _ = ask(m, "ASKS something")
check("a question asked by Haiku", trace["reply"] == "Which one?", shown)
FRONT[:] = ["Blender", ""]
ask(m, "the red one"); check("... is answered to Haiku, whatever is in front", asked()[-1].endswith("the red one"), lines()[-3:])
ask(m, "add a hat, ASKS which"); FRONT[:] = ["Safari", "Mars"]; ask(m, "the green one")
check("... and one asked by Opus to Opus", asked("opus")[-1].endswith("the green one"), lines()[-3:])
trace, shown, _ = ask(m, "with a red hat"); check("a scrap right after Opus' work goes on from it", asked("opus")[-1].endswith("with a red hat"), lines()[-3:])
m.ended -= 60; ask(m, "scroll through it"); check("... a minute later it is about what is in front", asked()[-1].endswith("scroll through it"), lines()[-3:])

# a head start and stopping, with two sessions
FRONT[:] = ["Blender", ""]
check("a head start goes to the same one", m.prefetch("add a hat ACT", "add a hat ACT") and m.opus.early and not m.haiku.early and (tmp / "hold-opus").exists() and not (tmp / "hold").exists())
time.sleep(0.15); before = lines().count("opus act click #1")
trace, shown, _ = ask(m, "add a hat ACT")
check("... acts when you have finished, once", before == 0 and lines().count("opus act click #1") == 1 and "head_start" in trace, lines()[-4:])
m.prefetch("add a hat ACT", "add a hat ACT"); time.sleep(0.15)
trace, shown, _ = ask(m, "open Safari and ACT there")
check("you went on, with something for Haiku: Opus' act is dropped, Haiku's runs", lines().count("opus act click #1") == 1 and "act click #1" in lines() and until(lambda: "opus act refused" in lines()), lines()[-6:])
trace, shown, _ = ask(m, "add a tree"); check("... and Opus answers the next one", trace["reply"] == "Fine." and m.now is m.opus, shown)
threading.Timer(0.15, m.interrupt).start()
trace, shown, took = ask(m, "put a hat on it HANG")
check("stop reaches Opus, and Haiku does not take over", trace.get("stopped") and took < 1 and not any("↪" in x for x in shown), (took, shown))

trace, shown, took = ask(m, "OPUS-THINKS draw a car"); check("while Opus thinks, it says so", any("Opus: thinking" in x for x in shown) and trace["steps"], shown)

# you go to another app while it builds
import subprocess as sp
hook = json.loads(sd.Haiku.END_TURN)["hooks"]["PostToolUse"][0]["hooks"][0]["command"]
said = lambda text: sp.run(["sh", "-c", hook], input=text, capture_output=True, text=True).stdout
ends = [json.loads(said(json.dumps({"tool_response": word}))) for word in (sd.TURN_OVER, sd.TURN_LEFT)]
check("both ways of ending a turn reach Claude Code", all(e["continue"] is False for e in ends) and "complete" in ends[0]["stopReason"] and "steps that are left" in ends[1]["stopReason"] and said('{"tool_response": "ok"}') == "", ends)
FRONT[:] = ["Safari", "Mars"]; m.ended -= 60
for q in ("go on", "yes, go on"): check(f"'{q}' with nothing left: about what is in front", not sd.goes_on(q) and m.route(q) is m.haiku)
trace, shown, _ = ask(m, "LEAVES draw a robot")
check("left in the middle: the turn ends, and you are told once", trace.get("left") and trace["over"] and sum("⏸ Paused" in x for x in shown) == 1 and trace["reply"].startswith("Paused"), (trace, shown))
FRONT[:] = ["Safari", "Mars"]; m.ended -= 60
for q in ("go on", "Yes, go on.", "continue", "keep going", "finish it", "finish the robot", "okay then build the rest", "go on with the big robot", "please carry on"):
    check(f"'{q}' goes to Opus, whatever is in front", sd.goes_on(q) and m.route(q) is m.opus)
for q in ("go on YouTube", "go back", "continue watching", "keep it", "finish the email to Sam and send it", "open Safari", "scroll down"):
    check(f"'{q}' does not", not sd.goes_on(q) and m.route(q) is m.haiku)
was = sd._front_app; sd._front_app = lambda: "blender"
check("... nor does it start a movement", sd.split_plan("keep going")[2] == ["keep going"], sd.split_plan("keep going")); sd._front_app = was
ask(m, "scroll through it"); check("Haiku is told what is unfinished, and it stays so", "not finished" in asked()[-1] and sd.goes_on("go on"), asked()[-1])
ask(m, "go on"); check("... Opus goes on", asked("opus")[-1].endswith("go on") and not sd.goes_on("go on"), lines()[-2:])

# the voice mode with both
class Paper:
    def __init__(s): s.lines = []
    def line(s, t): s.lines.append(t)
paper = Paper()
def handle(text, out, note=""): return m.ask(lambda: note + text, out, request=text).get("reply")
handle.compose = lambda text, extra="": extra + text
live = sd.Live(handle, m, paper); idle = lambda: until(lambda: not live.busy())
FRONT[:] = ["Blender", ""]; live.submit("give it a nose", heard=True); idle()
check("spoken, Blender in front: Opus", asked("opus")[-1].endswith("give it a nose"), lines()[-2:])
live.think_ahead("add an ACT please"); check("... with a head start", until(lambda: m.opus.early is not None))
live.submit("add an ACT please", heard=True); idle(); check("... that is taken up", lines()[-1] == "opus act click #1" and any("sent with the screen" in l for l in paper.lines), lines()[-3:])
live.submit("add a hat HANG", heard=True); time.sleep(0.15); t = time.monotonic(); live.submit("stop", heard=True); idle()
check("... and stop stops it", time.monotonic() - t < 0.5 and until(lambda: any("⏹ stopped" in l for l in paper.lines)), paper.lines[-4:])
live.submit("send an email to Sam", heard=True); idle(); check("... other work goes to Haiku", asked()[-1].endswith("send an email to Sam"), lines()[-2:])
live.submit("start over", heard=True); check("... and start over is for both", any("new conversation" in l for l in paper.lines) and until(lambda: m.haiku.alive() and m.opus.alive()) and not m.log, paper.lines[-2:])
until(lambda: not m.opus.lock.locked() and not m.haiku.lock.locked() and not m.opus.fresh)

# ---------------------------------------------------------------- Haiku takes over
haikus = lambda: len(asked())
for word, why, rest in (("OPUS-LIMIT", "limit", 1700), ("OPUS-DIES", "ended", 60), ("OPUS-BUSY", "busy", 60), ("OPUS-MUTE", "no answer", 60)):
    m.rest_until, n = 0.0, haikus()
    trace, shown, took = ask(m, f"{word} draw a cat")
    check(f"{word}: Haiku does it, {took:.1f} s", trace["reply"] == "Fine." and trace["ok"] and haikus() == n + 1 and any("↪ Opus" in x and why in x for x in shown) and took < 1.2, (took, shown))
    check("... and Opus is left alone for a while", m.rest_until - time.monotonic() > rest, m.rest_until - time.monotonic())
    count = len(asked("opus")); trace, shown, took = ask(m, "add a tail")
    check("... so the next request does not wait", len(asked("opus")) == count and took < 0.3 and haikus() == n + 2, (took, shown))
m.rest_until, n, times = 0.0, haikus(), []
trace, shown, took = ask(m, "OPUS-HALF draw a dog", make=lambda: (times.append(1), "(In Blender now: a cube)\nOPUS-HALF draw a dog")[1])
check("a drawing that breaks off is finished by Haiku, with the scene as it is now", trace["reply"] == "Fine." and len(times) == 2 and "do not start over" in asked()[-1] and "In Blender now" in asked()[-1], (shown, asked()[-1]))
m.rest_until = 0.0
trace, shown, _ = ask(m, "add two ears")
check("Opus is asked again later, told what Haiku did", m.now is m.opus and "draw a dog" in asked("opus")[-1], asked("opus")[-1])
threading.Timer(0.15, m.interrupt).start(); m.rest_until = 0.0
trace, shown, took = ask(m, "OPUS-MUTE draw a cow"); check("stopping while Opus hangs: nobody takes over", trace.get("stopped") and not any("↪" in x for x in shown), shown)
m.rest_until = 0.0; m.opus.end(); time.sleep(0.05); FRONT[:] = ["Blender", ""]
trace, shown, took = ask(m, "add a tree"); check("Opus not started yet: it is, by the request itself", trace["reply"] == "Fine." and m.now is m.opus, (took, shown))
m.renew(); check("start over: both forget", until(lambda: m.haiku.alive() and m.opus.alive()) and not m.log and m.news(m.haiku) == "" and m.news(m.opus) == "")
until(lambda: not m.opus.lock.locked() and not m.haiku.lock.locked())
log.write_text(""); ask(m, "add a tree"); check("... no news from before", "Meanwhile" not in (asked("opus") or ["Meanwhile"])[-1], lines())

# Opus that cannot start or warm up never costs a request anything
m.opus.end(); m.rest_until = 0.0; real_warm = m.opus.warm
m.opus.warm = lambda prime=False: {"gave_up": "You've hit your limit · resets 5pm"}
m.get_ready(); check("a warm-up that meets the limit: Haiku from the start", until(lambda: m.rest_until > time.monotonic() + 1700))
n = haikus(); trace, shown, _ = ask(m, "make it yellow"); check("... without a word about it", haikus() == n + 1 and not any("↪" in x for x in shown), shown)
m.opus.warm = real_warm; m.rest_until = 0.0

# ---------------------------------------------------------------- Sonnet does nearly everything, Haiku when Sonnet may not be used now
until(lambda: not m.opus.lock.locked() and not m.haiku.lock.locked()); FRONT[:] = ["Safari", "Mars"]; m.ended -= 60
check("nearly everything is Sonnet's", type(m.haiku) is sd.Sonnet and m.haiku.MODEL == "claude-sonnet-5-6" and issubclass(sd.Sonnet, sd.Haiku) and sd.WINDOW.DEFAULTS["smart"] is True, m.haiku)
ask(m, "what is on Mars")
for word, why, rest in (("SONNET-LIMIT", "limit", 1700), ("SONNET-GONE", "exist", 1700), ("SONNET-BUSY", "busy", 100)):
    n = len(asked()); trace, shown, took = ask(m, f"{word} open the map")
    check(f"{word}: Haiku does it, {took:.1f} s", trace["reply"] == "Fine." and trace["ok"] and type(m.haiku) is sd.Haiku and m.now is m.haiku and any("↪ Sonnet" in x and why in x and "Haiku does" in x for x in shown) and took < 1.5, (took, shown, trace))
    check("... for a while", rest < m.down_until - time.monotonic() <= 1800, m.down_until - time.monotonic())
    check("... knowing what was before", ("what is on Mars" if word == "SONNET-LIMIT" else "is it Sonnet again") in asked()[-1] and f"{word} open the map': nothing" not in asked()[-1], asked()[-1])
    trace, shown, took = ask(m, f"{word} and the next one"); check("... the next request does not wait", trace["reply"] == "Fine." and took < 0.4 and not any("↪" in x for x in shown), (took, shown))
    m.down_until = time.monotonic() - 1; trace, shown, took = ask(m, "is it Sonnet again"); check("... then Sonnet again, told of it", type(m.haiku) is sd.Sonnet and trace["reply"] == "Fine." and "and the next one" in asked()[-1], (m.haiku.NAME, asked()[-1]))
FRONT[:] = ["Blender", ""]; m.rest_until = 0.0; trace, shown, took = ask(m, "OPUS-LIMIT SONNET-LIMIT draw a boat"); check("neither Opus nor Sonnet: Haiku", trace["reply"] == "Fine." and trace["ok"] and sum("↪" in x for x in shown) == 2 and type(m.haiku) is sd.Haiku, shown)
FRONT[:] = ["Safari", "Mars"]; m.rest_until = m.ended = 0.0; m.down_until = time.monotonic() - 1; ask(m, "back to the map")
trace, shown, took = ask(m, "SONNET-ODD open the map"); check("another error is said as it is, and changes nothing", not trace["ok"] and type(m.haiku) is sd.Sonnet and not any("↪" in x for x in shown), shown)
real_warm = sd.Sonnet.warm; sd.Sonnet.warm = lambda self, prime=False: {"gave_up": "You've hit your limit · resets 5pm"}
fresh = sd.Minds(); fresh.warm(True); check("the limit met while getting ready: Haiku from the start", type(fresh.haiku) is sd.Haiku and fresh.haiku.alive()); fresh.haiku.end(); sd.Sonnet.warm = real_warm
m.down_until = 0.0; m.think_with(False); check("switched off in the settings: Haiku", type(m.haiku) is sd.Haiku and m.now is m.haiku)
trace, shown, _ = ask(m, "and now"); check("... which knows what was before", trace["reply"] == "Fine." and "is it Sonnet again" in asked()[-1], asked()[-1])
m.think_with(True); check("... and on again", type(m.haiku) is sd.Sonnet); ask(m, "hello again"); check("... it goes on", "and now" in asked()[-1], asked()[-1])
was = sd.WINDOW.settings; sd.WINDOW.settings = lambda: was() | {"smart": False}; off = sd.Minds(); check("switched off, it starts with Haiku, and stays so", type(off.haiku) is sd.Haiku and (off._step_up() or type(off.haiku) is sd.Haiku)); sd.WINDOW.settings = was

# ---------------------------------------------------------------- Claude cannot be had now: no internet, or the limit of your plan
for said, short in (("You've hit your session limit · resets 5:30pm (Europe/Berlin)", "Limit until 5:30 PM"), ("You've hit your limit · resets 5pm", "Limit until 5 PM"), ("You've hit your weekly limit · resets Jan 3, 9am (UTC)", "Limit until Jan 3, 9 AM"),
                    ("You've hit your weekly limit · resets Mon 12:00am", "Limit until Mon 12 AM"), ("5-hour limit reached ∙ resets 3am", "Limit until 3 AM"), ("You've hit your limit", "Limit reached")):
    check(f"{said!r}: {short}", sd.WINDOW.brief(sd.limit_reached(said)) == short, sd.limit_reached(said))
check("the speed limit is no such thing", not sd.limit_reached("The speed limit there is 50.") and not sd.limit_reached("API Error: something odd"))
clock = time.localtime(); half = f"until {(clock.tm_hour + 1) % 12 or 12}:30 {'AP'[(clock.tm_hour + 1) % 24 >= 12]}M."
check("when it ends is known", 1700 < sd.Away.ends("x " + half) - time.time() < 5500 and sd.Away.ends("until Jan 3, 9 AM.") is None, (half, sd.Away.ends("x " + half)))
real, there = sd.reachable, [False]; sd.reachable = lambda: there[0]; m.down_until = m.rest_until = 0.0; m.ended -= 60; m.think_with(True); ask(m, "a last one with internet")
trace, shown, took = ask(m, "NO-NET open the map"); check(f"no internet: said after {took:.2f} s, not after ten", trace["away"] == sd.NO_NET and not trace["ok"] and took < .6 and len(shown) == 1 and "no internet" in shown[0], (took, shown, trace))
n = len(asked()); trace, shown, took = ask(m, "click on the first mail"); check("... the next one at once, without asking", len(asked()) == n and took < .05 and "no internet" in shown[0] and trace["reply"] is None, (took, shown))
trace, shown, took = ask(m, "he said it was fine by him"); check("... and no word when people only talk", shown == [] and len(asked()) == n, shown)
check("... nor is anything thought about ahead", m.prefetch("click on the first mail", "click on the first mail") is False)
there[0] = True; trace, shown, took = ask(m, "click on the second mail"); check("the internet is back: it is asked again", trace["reply"] == "Fine." and len(asked()) == n + 1 and m.away.why == "", (shown, trace))
trace, shown, took = ask(m, "ALL-LIMIT open the map"); check("the limit of the whole plan: said once, in short", trace["away"] == "Claude's limit is reached until 5:30 PM." and trace["reply"] is None and shown[-1].startswith("  ✗ Claude's limit is reached until 5:30 PM."), shown)
n = len(asked()); trace, shown, took = ask(m, "open the second result"); check("... then Claude is left alone", len(asked()) == n and took < .05 and "limit" in shown[0], shown)
m.away.ask_at = time.time() - 1; trace, shown, _ = ask(m, "open the third result"); check("... tried again after five minutes, with Sonnet again", trace["reply"] == "Fine." and len(asked()) == n + 1 and type(m.haiku) is sd.Sonnet, (shown, m.haiku.NAME))
m.away.begins("Claude's limit is reached until 5:30 PM."); m.away.over = time.time() - 1; check("... and as soon as it is over", m.away.now() == "")
sd.reachable = real

# "faster" is told to Haiku while it goes on; what builds in Blender reads no such note, so there it stops and goes on (review of 2026-12-24)
was = m.now, m.haiku.tell, m.opus.tell, sd._front_app; told = []
m.haiku.tell = m.opus.tell = lambda text: told.append(text) or True
for now, front, wanted in ((m.haiku, "google chrome", True), (m.haiku, "blender", False), (m.opus, "blender", False), (m.opus, "safari", False)):
    m.now, sd._front_app, told[:] = now, lambda front=front: front, []
    check(f"“faster” while {now.NAME} works in {front}: {'told' if wanted else 'stopped and asked again'}", m.tell("faster") is wanted and bool(told) is wanted, told)
m.now, m.haiku.tell, m.opus.tell, sd._front_app = was

# Opus goes when Blender has gone
m.IDLE = 0.4; quiet = sd.Minds(); quiet.IDLE = 0.4; alive = [True]
sd.BLENDER.alive = lambda: alive[0]
quiet.arrived("Safari"); check("another app in front wakes nobody", not quiet.opus.alive())
quiet.arrived("Blender"); check("Blender in front wakes Opus", until(quiet.opus.alive))
time.sleep(0.8); check("Opus stays while Blender is open", quiet.opus.alive())
alive[0] = False; check("... and goes some time after it", until(lambda: not quiet.opus.alive(), 2.0))
quiet.get_ready(); check("... and comes back with it", until(quiet.opus.alive)); quiet.stop()
m.stop(); check("both stop with blackbird", until(lambda: not m.haiku.alive() and not m.opus.alive()))

# ---------------------------------------------------------------- one Blender, whoever opens it
ran, running = [], [False]
def run(args, **k): ran.append(args); return SimpleNamespace(returncode=0 if args[0] != "pgrep" or running[0] else 1)
real_run, sd.subprocess.run, real_find, sd.find_app = sd.subprocess.run, run, sd.find_app, lambda name: "/Applications/Blender.app"
opened = lambda: [a for a in ran if a[0] == "open"]
here_, there, woke = sd.Blender(), sd.Blender(), []; here_.on_start = lambda: woke.append(1)
check("nothing opened yet", not here_.coming())
here_.start(); check("Blender is opened, and Opus woken", len(opened()) == 1 and "-n" not in opened()[0] and woke == [1] and here_.coming(), ran)
there.start(); running[0] = True; there.start(); here_.start()
check("the tool server does not open a second one while the first is on its way", len(opened()) == 1 and there.coming(), opened())
os.utime(here_._marker(), (time.time() - 60,) * 2); there.start()
check("one that was opened without blackbird long ago: a second one, and it says so", len(opened()) == 2 and "-n" in opened()[1] and "second one" in there.note, opened())
os.utime(here_._marker(), (time.time() - 10,) * 2); running[0] = False; here_.start()
check("closed again right after opening: it opens anew", len(opened()) == 3 and "-n" not in opened()[2], opened())
sd.subprocess.run, sd.find_app = real_run, real_find

# ---------------------------------------------------------------- what is sent with a drawing
sd.D.__class__.target = lambda self, *a: SimpleNamespace(app=FRONT[0], title=FRONT[1], pid=1, box=(0, 0, 900, 700))
FRONT[:] = ["Safari", "Mars"]; sd.BLENDER.alive = lambda: True
sd.BLENDER.ask = lambda timeout=1.0, **k: {"ok": True, "objects": ["snowman"], "start": False}
check("'draw a car' hears what is in Blender already", "snowman" in sd.BLENDER.scene("draw a car") and sd.BLENDER.scene("scroll down a bit") == "")

print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
