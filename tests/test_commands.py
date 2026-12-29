"""Everyday words that had to wait for Haiku, or were done wrong, up to 2026-12-26: tabs, a video, the browser, timers, sums, a text.
Nothing on your screen, no Haiku."""
import datetime, importlib.util, os, sys, tempfile, time, types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ["BLACKBIRD_PEN"] = "off"
sys.argv = ["blackbird.py"]
spec = importlib.util.spec_from_file_location("blackbird", str(ROOT / "blackbird.py"))
sd = importlib.util.module_from_spec(spec); spec.loader.exec_module(sd)
mac = sd.MAC
sd.LIVE_DIR = Path(tempfile.mkdtemp(prefix="skc", dir="/tmp")); sd.WATCHES_DIR = sd.LIVE_DIR / "watches"
sd.may_control = lambda: True
ok = fail = 0


def check(name, cond, more=""):
    global ok, fail
    ok += bool(cond); fail += (not cond)
    print(("✓ " if cond else "✗ ") + name + (f"   {more}" if more != "" and not cond else ""))


front = types.SimpleNamespace(app="Google Chrome", title="A song - YouTube", pid=7, id=1, bundle="", box=(0, 0, 900, 900), focused=True)
pressed, clicks, typed, screen = [], [], [], []
real = sd.D
class Desk:
    actuator = types.SimpleNamespace(click=lambda x, y, *more: clicks.append((x, y)), press_keys=lambda keys: pressed.append("+".join(keys)), type_text=lambda t: typed.append(t))
    def __getattr__(self, name): return getattr(real, name)
    def target(self): return front
    def focus_target(self): pass
    def snapshot(self, window=None): return types.SimpleNamespace(elements=screen)
sd.D = Desk()
sd.in_front = lambda: (front.app, front.title)
sd.front_browser = lambda: front.app if front.app in ("Google Chrome", "Safari") else None
sd._front_app = lambda: front.app.lower()
mac.in_text_field = lambda: False
mac.film_in_front = lambda: "youtube" in front.title.lower()
def label(text): return " → ".join(s.label for s in sd.plan(text) or [])
def at(app, title): front.app, front.title = app, title
def run(text):
    pressed.clear(); clicks.clear(); typed.clear(); sd.ANSWER.clear()
    for s in sd.plan(text): s.run()
    return pressed[:]
def fails(text, kind):
    try: run(text)
    except kind as exc: return str(exc) or True
    return None

# ---- a video on YouTube
for said, want in {"Play it at 1.5x speed.": "speed 1.5x", "play at double speed": "speed 2x", "2x speed": "speed 2x", "set the speed to 1.25": "speed 1.25x", "normal speed": "speed 1x", "change the playback speed to 0.75": "speed 0.75x",
                   "speed it up": "faster", "slow it down a little": "slower", "make the video faster": "faster", "skip 10 seconds": "10 seconds ahead", "skip forward 30 seconds": "30 seconds ahead", "skip ahead": "10 seconds ahead",
                   "go back 10 seconds": "10 seconds back", "go back a minute": "1 minute back", "rewind a bit": "10 seconds back", "rewind thirty seconds": "30 seconds back", "fast forward two minutes": "2 minutes ahead",
                   "go to two minutes": "to 2:00", "jump to 1:30": "to 1:30", "go to the middle of the video": "to 50 percent", "play it from the beginning": "from the beginning", "restart the video": "from the beginning",
                   "turn on captions": "captions on", "turn off subtitles": "captions off", "theater mode": "theater mode", "like this video": "like the video", "previous video": "press cmd+[", "next short": "press down",
                   "unmute it": "unmute the video", "open my subscriptions": "open https://www.youtube.com/feed/subscriptions"}.items():
    check(f"{said!r} → {want}", label(said) == want, label(said))
for said in ("skip the intro", "go back", "play some music", "make it better", "slow down", "play it at 3x speed", "normal", "go to the middle"):
    check(f"no guess on YouTube: {said!r}", not any(w in label(said) for w in ("speed", "seconds", "percent")) or said == "slow down", label(said))
run("play it at 1.5x speed"); check("the speed is counted from the slowest", pressed == ["shift+,"] * 15 + ["shift+."] * 5, pressed)
run("skip 30 seconds"); check("30 seconds at 1.5x are two of YouTube's tens", pressed == ["l", "l"], pressed)
run("normal speed"); check("normal speed", pressed.count("shift+.") == 3, pressed)
check("30 seconds at 1x are three", run("skip 30 seconds") == ["l"] * 3, pressed)
check("15 seconds back", run("go back 15 seconds") == ["j", "left"], pressed)
run("faster"); check("one step", pressed == ["shift+."] and mac.FILM["rate"] == 1.25, pressed); mac.FILM["rate"] = 1.0
mac.in_text_field = lambda: True; mac.ax_window = lambda: None; mac._find = lambda *a, **k: None
check("no letters into the search box", fails("skip 10 seconds", LookupError) and not pressed, pressed); mac.in_text_field = lambda: False
def button(role, name, checked): screen[:] = [types.SimpleNamespace(role=role, name=name, checked=checked, visible=True, center=(5, 6))]
button("checkbox", "Subtitles/closed captions (c)", False); check("captions on", run("turn on captions") == ["c"], pressed); check("off already", run("turn off captions") == [], pressed)
button("checkbox", "Subtitles/closed captions unavailable", False); check("a video without captions says so", "no captions" in str(fails("turn on captions", mac.Told)))
button("checkbox", "like this video along with 12 other people", False); run("like this video"); check("the like is clicked", clicks == [(5, 6)], clicks)
button("checkbox", "like this video along with 12 other people", True); check("a like is not taken back", "already" in str(fails("like this video", mac.Told)) and not clicks, clicks)
button("button", "Subscribe to Some Channel.", None); run("subscribe to this channel"); check("subscribe", clicks == [(5, 6)], clicks)
button("button", "Current setting is all notifications for Some Channel", None); check("subscribed already", "already" in str(fails("subscribe to this channel", mac.Told)) and not clicks, clicks)
mac._film_slider = lambda: (None, (100, 500, 800, 10), 400.0); mac.children = lambda e: []; mac.target = lambda: front
run("go to 1:40"); check("to a time by the timeline", clicks == [(300, 505)], clicks)
check("a time after the end", "only 6 minutes 40 seconds" in str(fails("go to ten minutes", mac.Told)))
at("Google Chrome", "News")
for said in ("speed it up", "faster", "skip 10 seconds", "2x speed", "like this video", "start over", "restart the video", "mute it"):
    check(f"only on YouTube: {said!r}", not any(w in label(said) for w in ("speed", "faster", "ahead", "like the", "from the beginning", "the video")), label(said))

# ---- tabs
for said, want in {"Close the last three tabs.": "close the last 3 tabs", "close the first two tabs": "close the first 2 tabs", "close my 4 last tabs": "close the last 4 tabs", "Close all YouTube tabs": "close all youtube tabs",
                   "close every other tab": "close the other tabs", "close all tabs except this one": "close the other tabs", "close tabs to the right": "close the tabs to the right", "Closest tab": "press cmd+w",
                   "reopen the tab I just closed": "press cmd+shift+t", "close the YouTube tab": "close the youtube tab", "close this tab": "press cmd+w", "close the third tab": "close tab 3"}.items():
    check(f"{said!r} → {want}", label(said) == want, label(said))
for said in ("close all tabs", "close all my tabs", "close three tabs", "close all open tabs"):
    check(f"not by itself: {said!r}", "close all" not in label(said) and "last" not in label(said), label(said))
found, shut = [(f"{n} - YouTube" if n in (1, 4) else f"Page {n}", n, n == 2) for n in range(6)], []
mac.tabs = lambda window=None: found
was_close, mac._close = mac._close, lambda doomed, all_: shut.append([t[1] for t in doomed])
for said, want in {"close the last three tabs": [3, 4, 5], "close the first two tabs": [0, 1], "close all YouTube tabs": [1, 4], "close tabs to the right": [3, 4, 5], "close the tabs to the left": [0, 1]}.items():
    run(said); check(f"{said!r} closes {want}", shut.pop() == want)
check("more than there are", "only 6 tabs" in str(fails("close the last nine tabs", mac.Told)) and not shut)
check("none of that name", fails("close all Gmail tabs", LookupError) and not shut)
found = [(t, n, n == 6) for n, t in enumerate(["Inbox (3) - Gmail", "Home / X", "Netflix", "AI news", "Daily Mail", "Gold rate today", "Docs"])]
for said, want in {"close all X tabs": [1], "close all AI tabs": [3], "close the X tab": [1], "close the AI tab": [3], "close the gmail tab": [0], "close the netflix tab": [2]}.items():
    run(said); check(f"whole words: {said!r} closes {want}", shut.pop() == want)
for said in ("close all old tabs", "close all new tabs", "close all but the YouTube tabs", "close all tabs but the mail", "close the previous two tabs", "close the 3 latest tabs", "close both tabs"):
    check(f"which ones, is for Haiku: {said!r}", not label(said), label(said))
# as Chrome does it with narrow tabs: only the one in front has a button; when it goes, its right neighbour comes to the front
row, state = ["Song A", "Tax form", "Song B", "Docs"], {"front": "Song B"}
def gone(name): n = row.index(name); row.remove(name); state["front"] = row[min(n, len(row) - 1)] if state["front"] == name else state["front"]
was_get, was_one, was_press, was_actuator = mac.get, mac.close_one, mac.press, Desk.actuator
mac.get = lambda e, name: e == state["front"] if name == "AXValue" else None
mac.close_one = lambda e: False
def go_to(e): state["front"] = e; return True
mac.press = go_to; Desk.actuator = types.SimpleNamespace(press_keys=lambda keys: gone(state["front"]))
every = [(t, t, t == "Song B") for t in row]; was_close([every[0], every[2]], every); check("only the named tabs go, also when they have no button", row == ["Tax form", "Docs"], row)
mac.press = lambda e: False; every = [(t, t, t == state["front"]) for t in row]
try: was_close([t for t in every if not t[2]], every); check("a tab that cannot be reached: nothing else is closed", False)
except LookupError: check("a tab that cannot be reached: nothing else is closed", len(row) == 2, row)
mac.get, mac.close_one, mac.press, Desk.actuator = was_get, was_one, was_press, was_actuator

# ---- the browser
for said, want in {"zoom to 150 percent": "zoom 150", "reset the zoom": "press cmd+0", "find the word privacy on this page": "press cmd+f → wait → type 'privacy' + enter", "click in the address bar": "press cmd+l",
                   "open settings in chrome": "open Google Chrome → press cmd+,", "open developer tools": "press cmd+alt+i", "view page source": "press cmd+alt+u", "go all the way down": "press cmd+down", "copy the url": "copy the address",
                   "search my email for the Berlin trip": "search the mail for 'the Berlin trip'", "clear my browsing history": "press cmd+shift+backspace", "directions to Pune airport": "the way to Pune airport"}.items():
    check(f"{said!r} → {want}", label(said) == want, label(said))
check("150 percent", run("zoom to 150 percent") == ["cmd+0"] + ["cmd+="] * 3, pressed); check("67 percent", run("zoom to 67%") == ["cmd+0"] + ["cmd+-"] * 4, pressed)
check("a capital letter stays", sd.plan("search my email for Rahul's invoice")[0].data.endswith("Rahul%27s%20invoice"), sd.plan("search my email for Rahul's invoice")[0].data)
check("the weather, there and then", "weather+Delhi+tomorrow" in sd.plan("what's the weather in Delhi tomorrow")[0].data or "weather+delhi+tomorrow" in sd.plan("what's the weather in Delhi tomorrow")[0].data)
for said in ("find the way to do it", "show me how to get to the settings page", "open settings", "search for my email", "stop"):
    check(f"as before: {said!r}", not any(w in label(said) for w in ("the way to", "search the mail", "cmd+,", "cmd+.")), label(said))

at("Google Chrome", "Inbox - Gmail")
for said, want in {"reply to this email": "reply", "reply to all": "reply all", "reply to everyone": "reply all", "archive this email": "archive", "mark it as unread": "mark as unread", "forward this": "forward", "attach a file": "attach files", "go to the search bar": "click 'search box'"}.items():
    check(f"in the mail: {said!r} → {want}", label(said) == want, label(said))
for said in ("forward this email to Rahul", "reply to him saying I'll be there at 5", "delete this email", "archive all emails from Rahul"):
    check(f"left to Haiku: {said!r}", not label(said), label(said))
at("Google Chrome", "News"); check("elsewhere there is no mail to archive", not label("archive this email"), label("archive this email"))
mac.app_element, sd.focused_pid = lambda pid: "app", lambda: 7
def keyboard_in(**more): mac.get = lambda e, name: "field" if name == "AXFocusedUIElement" else more.get(name)
keyboard_in(AXRole="AXComboBox", AXTitle="Search mail"); check("clear the search box you are in", label("clear the search box") == "press cmd+a → press backspace", label("clear the search box"))
for more in ({"AXRole": "AXTextArea", "AXDescription": "Message Body"}, {"AXRole": "AXTextField", "AXTitle": "Subject"}, {"AXRole": "AXGroup", "AXDescription": "Message Body"}):
    keyboard_in(**more); check(f"... never the mail you write: {more}", not any(label(said) for said in ("clear the search", "clear the search box", "clear the box", "clear the text box")))
mac.get = lambda e, name: None
check("... never everything on a page", not label("clear the search box"), label("clear the search box"))

at("Google Chrome", "Inbox - Gmail")
for said, want in {"find emails from Anna": "search the mail for 'from:(Anna)'", "find the email about the invoice": "search the mail for 'the invoice'", "find the word hello": "press cmd+f → wait → type 'hello' + enter", "show me the way to the airport": "the way to the airport", "make a note saying buy milk": "open Notes → press cmd+n → wait → type 'buy milk'"}.items():
    check(f"{said!r} → {want}", label(said) == want, label(said))
for said in ("find the email from Anna about the invoice", "show me emails from yesterday", "find emails from last week", "find emails from Anna with attachments", "check my email for spelling mistakes", "check the mail for me", "find the mail from Anna and archive it",
             "find the word hello and replace it with hi", "find words that rhyme with orange", "find the text box", "directions to the airport by train", "get directions to Berlin from Munich", "show me the way to install python", "find the way to say hello in French",
             "give me directions to bake a cake", "make a note that says today's date", "make a note saying what is on this page", "create a note that says hello in French", "make a note saying buy milk and remind me in 10 minutes", "add a note"):
    check(f"left to Haiku: {said!r}", not label(said), label(said))
for said in ("search for text books", "search word of the day", "search for word games"): check(f"a search all the same: {said!r}", label(said).startswith("search '"), label(said))
at("Google Chrome", "A song - YouTube")
for said, want in {"play it again": "play it again", "play it": "play the video", "play it at 2 times speed": "speed 2x"}.items(): check(f"{said!r} → {want}", label(said) == want, label(said))
was_player, mac.player = mac.player, lambda name: clicks.append(name)
button("button", "Play (k)", None); run("play it again"); check("after a pause it goes on", clicks == ["play"] and not pressed, (clicks, pressed))
button("button", "Pause (k)", None); run("play it again"); check("while it runs it begins anew", not clicks and pressed == ["0"], (clicks, pressed)); mac.player = was_player
for said in ("play it 2 times", "watch it 2 times", "go to 5 minutes and 10 minutes"): check(f"left to Haiku: {said!r}", not label(said), label(said))
at("Google Chrome", "News")

# ---- sums
def said_back(text): run(text); return sd.ANSWER[0] if sd.ANSWER else None
for said, want in {"what's 1 divided by 30000": "That's about 0.00003333.", "0.001 times 0.04": "That's 0.00004.", "what's 29 percent of 100": "That's 29.", "what's 19.99 times 100": "That's 1,999.", "0.1 plus 0.2": "That's 0.3.", "what's 10/2": "That's 5.", "20 plus 10 percent of 50": "That's 25."}.items():
    check(f"{said!r} → {want}", said_back(said) == want, sd.ANSWER)
for said in ("what is 9/11", "what's 24/7", "what's 1000 divided by 10 percent of 50"): check(f"no sum: {said!r}", "answer" not in label(said), label(said))
for said, want in {"what is 25 times 4": "That's 100.", "what's 15 percent of 240?": "That's 36.", "calculate 1250 divided by 8": "That's 156.25.", "17*23": "That's 391.", "what is twenty-five plus seven": "That's 32.",
                   "what's 10 divided by 3": "That's about 3.3333.", "square root of 144": "That's 12.", "how much is 1,200 minus 350": "That's 850.", "what's 5 squared": "That's 25.", "7 divided by 0": "Nothing can be divided by zero.",
                   "what is 2 + 3 * 4": "That's 14."}.items():
    check(f"{said!r} → {want}", said_back(said) == want, sd.ANSWER)
for said in ("2026-12-26", "12/25", "call 555-1234", "chapter 3", "one", "25", "what is 5", "10 to 1", "9 to the power of 999", "version 2.1"):
    check(f"no sum: {said!r}", "answer" not in label(said), label(said))
at("Calculator", "Calculator"); check("in Calculator it is pressed there", "answer" not in label("25 times 4"), label("25 times 4")); at("Google Chrome", "News")

# ---- how long, and when
for said, want in {"5 minutes": 300, "an hour": 3600, "half an hour": 1800, "an hour and a half": 5400, "90 seconds": 90, "2 minutes 30 seconds": 150, "one and a half minutes": 90, "ten min": 600, "1 hour and 20 minutes": 4800, "a couple of minutes": 120}.items():
    check(f"{said} are {want} s", mac.lasts(said) == want, mac.lasts(said))
class Clock(datetime.datetime):
    @classmethod
    def now(cls, tz=None): return cls(2026, 12, 26, 15, 30, 0)
was, mac.datetime = mac.datetime, types.SimpleNamespace(datetime=Clock)
for said, want in {("6", None, None): 9000, ("6", None, "pm"): 9000, ("6", None, "a.m."): 52200, ("3", None, None): 41400, ("16", "45", None): 4500, ("25", None, None): None, ("14", None, "pm"): None}.items():
    check(f"at {said}: {want}", mac.clock_time(*said) == want, mac.clock_time(*said))

# ---- timers
sd.LIVE = types.SimpleNamespace(alive=lambda: True)
told = []
eyes = types.SimpleNamespace(listeners=[], wanted=set(), observe=lambda pid: None, needs_frames=lambda pid: False, last_frame=lambda box: 0, last_change=lambda pid, box: 0)
sd.chime = lambda name: None
watches = sd.Watches(eyes, told.append)
check("a timer", said_back("set a timer for 5 minutes") == "Timer set for 5 minutes." and len(sd.timers()) == 1, sd.ANSWER)
said_back("set a 5 minute timer for the eggs"); said_back("remind me in 5 minutes to call my brother")
check("three of the same length stand side by side", len(sd.timers()) == 3, sd.timers())
check("how long still", said_back("how much time is left on the timer").startswith("4 minutes 5") or "5 minutes" in sd.ANSWER[0], sd.ANSWER)
check("the timers go, the reminder stays", said_back("cancel the timers") == "2 timers are off." and [w["say"] for w in sd.timers()] == ["Reminder: call your brother."], sd.ANSWER)
check("the timer is none of the reminders", not label("cancel the timer"), label("cancel the timer")); check("the reminder", said_back("cancel my reminder") == "The reminder is off." and not sd.timers(), sd.ANSWER)
said_back("set a timer for 5 minutes"); said_back("set a timer for 9 minutes"); check("which of two? is for Haiku", not label("cancel the timer") and said_back("cancel all timers") == "2 timers are off.", label("cancel the timer"))
check("a reminder that comes again", said_back("remind me every 20 minutes to drink water") == "I'll remind you every 20 minutes, for the next 8 hours." and sd.timers()[0]["repeat"] and sd.watch_card(sd.timers()[0])["text"] == "Reminder: drink water (every 20 minutes)", (sd.ANSWER, sd.timers()))
w = sd.timers()[0]; watches._load(); told.clear(); watches._check(watches.active[w["id"]], w["at"] + 1); check("... it says so and goes on", told == ["Reminder: drink water."] and sd.timers()[0]["at"] > w["at"] + 1100, (told, sd.timers()))
watches._check(watches.active[w["id"]], w["until"] - 5); check("... for eight hours", len(told) == 2 and not sd.timers(), (told, sd.timers()))
said_back("remind me in 10 minutes to call the doctor"); w = sd.timers()[0]; watches._load(); told.clear(); watches._check(watches.active[w["id"]], w["at"] + 9000); check("the Mac slept through it: it still says what for", told == ["Reminder: call the doctor."] and not sd.timers(), told)
said_back("set a 5 minute timer for the eggs"); card = sd.watch_card(sd.timers()[0]); time.sleep(0.02); check("in the window: the same words all the time, and its real end", card == sd.watch_card(sd.timers()[0]) and card["text"] == "Timer for 5 minutes: the eggs" and abs(card["until"] - time.time() - 300) < 2, card); sd.drop_timers()
for said in ("remind me to call mom tomorrow at 5", "remind me to pay the rent on Monday at 9", "remind me to take my pills every day at 9", "remind me to call mom tonight at 8", "remind me to pay the rent on the 5th at 9", "remind me to go to the gym tomorrow in 10 minutes", "remind me at 5 to 6 to leave", "remind me at five to six to leave",
             "set a timer for 5 minutes and 10 minutes", "set a timer for 5 minutes, 10 minutes and 15 minutes", "remind me to stretch in 10 minutes and in 20 minutes", "remind me at 5 to eat and at 8 to sleep", "tell me in 30 seconds about the history of Rome",
             "remind me in 10 minutes to save my work and close the window", "remind me in 5 minutes to lock the door and turn off the wifi", "remind me in 5 minutes to send it and press enter"):
    check(f"left to Haiku: {said!r}", not label(said), label(said))
for said in ("Remind me in 10 minutes to save my work and close the window.", "Remind me at 6 to call mom, and turn off the wifi."):
    check(f"spoken, it is one: {said!r}", len(parts := sd.spoken_parts(said)) == 1 and parts[0].kind == "model", [(p.kind, p.text) for p in parts])
check("a new sentence is a new command", [p.text for p in sd.spoken_parts("Remind me in 10 minutes to call mom. Close this tab.")] == ["Remind me in 10 minutes to call mom", "Close this tab"], sd.spoken_parts("Remind me in 10 minutes to call mom. Close this tab."))
check("milk and bread are one reminder", label("remind me in 10 minutes to buy milk and bread") == "reminder in 10 minutes", label("remind me in 10 minutes to buy milk and bread"))
check("two things to do, and none in a reminder", label("set a timer for 5 minutes and close this tab") == "timer 5 minutes → press cmd+w", label("set a timer for 5 minutes and close this tab"))
check("a reminder at a time", said_back("remind me to call mom at 6").startswith("I'll remind you at ") and 8990 < sd.timers()[0]["at"] - time.time() < 9001, (sd.ANSWER, sd.timers())); sd.drop_timers()
check("... with its minutes", said_back("remind me at 5.30 to call mom") and 7190 < sd.timers()[0]["at"] - time.time() < 7201, sd.timers()); sd.drop_timers(); mac.datetime = was
check("a reminder for tomorrow goes to Haiku", not label("remind me tomorrow at 6 to call mom") and not label("remind me every day to stretch") and not label("remind me every day at 9 to take my pills"), label("remind me tomorrow at 6 to call mom"))
check("no timer, no answer about it", not label("cancel the timer"), label("cancel the timer"))
told.clear(); run("remind me in 1 second to stretch my legs"); check("it says so", sd.ANSWER == ["I'll remind you in 1 second."], sd.ANSWER)
end = time.monotonic() + 4
while not told and time.monotonic() < end: time.sleep(0.02)
check("and it does", told == ["Reminder: stretch your legs."] and not sd.timers(), told)
check("Haiku can set one too", sd.add_watch("timer", "2")["ok"] and not sd.add_watch("timer", "900")["ok"] and "2 minutes" in sd.describe_watch(sd.timers()[0]) or "1 minute 59" in sd.describe_watch(sd.timers()[0])); sd.drop_timers()

# ---- the Mac
for said, want in {"full volume": "volume 100", "mute the sound": "mute", "brightness to maximum": "brightness 100", "minimize everything": "show the desktop", "Open Camera": "open Photo Booth", "switch to the previous app": "press cmd+tab",
                   "undo the last thing": "press cmd+z", "make a new note": "open Notes → press cmd+n", "create a note that says Buy milk": "open Notes → press cmd+n → wait → type 'Buy milk'"}.items():
    check(f"{said!r} → {want}", label(said) == want, label(said))
at("Photo Booth", "Photo Booth"); check("a picture in Photo Booth", label("Click a picture") == label("take a selfie") == "take a photo", label("Click a picture"))
at("Finder", "Desktop"); check("a new folder with its name", label("create a folder called Home Work") == "new folder 'Home Work'", label("create a folder called Home Work")); check("rename", label("rename this file to Final Report") == "rename it 'Final Report'", label("rename this file to Final Report"))
for said in ("rename the file report to summary", "rename it to something shorter", "rename this file please", "rename it back to what it was", "create a folder called Invoices on the desktop", "create a folder called Invoices 2026 in Documents", "create a folder called Work and one called Private"):
    check(f"left to Haiku: {said!r}", not label(said), label(said))
check("... without the please", label("rename this file to Final Report please") == "rename it 'Final Report'" and label("make a folder called Taxes please") == "new folder 'Taxes'")
log, field = [], {"open": 0}  # the field of the folder before is still closing, and the new one takes a moment
class Slow:
    press_keys = staticmethod(lambda keys: (log.append("+".join(keys)), field.update(open=time.monotonic() + .15)))
mac.in_text_field = lambda: time.monotonic() < field.get("closing", 0) or field["open"] and time.monotonic() > field["open"]
field["closing"], Desk.actuator, was_actuator, was_type = time.monotonic() + .1, Slow, Desk.actuator, sd._type
sd._type = lambda words, enter=False: types.SimpleNamespace(run=lambda: log.append((words, time.monotonic() > field["open"] > 0)))
mac.new_folder("Taxes"); check("the name goes into the new field, not into the one before", log == ["cmd+shift+n", ("Taxes", True)], log)
log.clear(); mac.in_text_field = lambda: True
for work in (lambda: mac.new_folder("Taxes"), lambda: mac.rename_file("report.pdf")):
    try: work(); check("nothing is typed over a search", False, log)
    except LookupError: check("nothing is typed over a search", not log, log)
mac.in_text_field, Desk.actuator, sd._type = lambda: False, was_actuator, was_type
check("a new folder", label("make a new folder") == "press cmd+shift+n", label("make a new folder"))
check("hidden files", label("show hidden files") == "press cmd+shift+.", label("show hidden files"))
at("Google Chrome", "News"); check("elsewhere these are no Finder commands", not label("rename this file to report"), label("rename this file to report"))

# ---- called by its name
parts = lambda text: [p.text for p in sd.spoken_parts(text)]
for said, want in {"Hey, Blackbird, open YouTube.": ["open YouTube"], "Hey Blackbird, close this tab.": ["close this tab"], "Hey Blackbird open YouTube": ["open YouTube"], "Blackbird, close this tab": ["close this tab"], "Blackbird. Go back.": ["Go back"],
                   "Okay Blackbird, close this tab and open YouTube.": ["close this tab", "open YouTube"], "Close this tab, Blackbird.": ["Close this tab"], "Hey Blackbird, what is on my screen?": ["what is on my screen"], "Open Blackbird.": ["Open Blackbird"],
                   "Blackbird works because it is fast.": ["Blackbird works because it is fast"], "Search for Blackbird": ["Search for Blackbird"]}.items():
    check(f"typed and spoken: {said!r} → {want}", sd.split_clauses(said) == want == parts(said), (sd.split_clauses(said), parts(said)))
for said in ("play Blackbird", "Play Blackbird by the Beatles", "search for Blackbird", "open YouTube and play Blackbird", "Blackbird by the Beatles", "type Blackbird singing in the dead of night", "what is a blackbird"):
    check(f"it is a song and a bird, too: {said}", "blackbird" in " ".join(sd.split_clauses(said)).lower(), sd.split_clauses(said))
check("heard as two words", sd.split_clauses("Hey black bird, open Notes") == ["open Notes"] and bool(sd.WAKE.match("black bird, stop")))
check("its window is not opened by that", label("Hey Blackbird, close this tab") == "press cmd+w" == label("Close this tab, Blackbird.") and label("Hey Blackbird, what is 12 times 12?") == "answer", label("Hey Blackbird, close this tab"))
where = sd.spoken_parts("Blackbird, close this tab."); check("each part knows where it stands", "Blackbird, close this tab."[where[0].start:where[0].end].strip().endswith("close this tab"), where)
# ---- what stands behind the words is an instruction, and no part of a name, a search or a text (six of 180 sentences of two writers, 2026-12-26)
def pieces(text): return [(p.kind, p.text) for p in sd.spoken_parts(text)]
at("Finder", "Downloads")
for said, want in {"rename this to invoice november but keep the pdf at the end": "rename it 'invoice november'", "Rename this file to March Budget and leave the extension as it is.": "rename it 'March Budget'", "rename this to Salt and Pepper": "rename it 'Salt and Pepper'",
                   "make a new folder called taxes and move this one into it": "new folder 'taxes' with what is selected", "Make a folder called Bills and then put these in there.": "new folder 'Bills' with what is selected",
                   "create a folder called Salt and Pepper": "new folder 'Salt and Pepper'"}.items():
    check(f"{said!r} → {want}", label(said) == want, label(said)); check("... spoken too, as one", len(pieces(said)) == 1 and pieces(said)[0][0] == "fast", pieces(said))
for said in ("create a new folder called Old and drag the report into it", "make a folder called Trips and put the two newest files in it", "rename this to report but without the date", "make a folder called Work but not in here"):
    check(f"as a whole for Haiku: {said!r}", pieces(said) == [("model", said)], pieces(said))
check("so far said: no folder yet", all(not any(k == "fast" for k, _ in pieces(t)) for t in ("make a new folder called taxes and move", "make a new folder called taxes and move this one")), pieces("make a new folder called taxes and move"))
fields = iter([False, False, True, True, True]); mac.in_text_field = lambda: next(fields, True); was_type, sd._type = sd._type, lambda words, enter=False: types.SimpleNamespace(run=lambda: typed.append((words, enter)))
run("make a new folder called Taxes and move this one into it"); check("the Finder's own folder with the selection, then its name", pressed == ["cmd+ctrl+n"] and typed == [("Taxes", True)], (pressed, typed))
was_soon, mac.soon = mac.soon, lambda f, *a: f(); mac.in_text_field = lambda: False
check("nothing selected: no name is typed anywhere", "selected" in str(fails("make a new folder called Taxes and move this one into it", LookupError)) and not typed, typed); mac.soon, sd._type = was_soon, was_type
at("Google Chrome", "How bridges are built - YouTube")
new = "press cmd+t → "
for said, want in {"look up how tunnels are built but in a new tab so I don't lose this": new + "search 'how tunnels are built' on the site in front, else Google", "google cheap flights in another tab": new + "google 'cheap flights'",
                   "search youtube for fado in a new tab please": new + "youtube search 'fado'", "open wikipedia in a new tab": new + "open https://www.wikipedia.org", "look for a file manager": "search 'a file manager' on the site in front, else Google"}.items():
    check(f"{said!r} → {want}", label(said) == want, label(said))
for said in ("search for hotels but only cheap ones", "look for the tab with the shoes", "search for a file called budget", "look up train times but don't close this", "google cheap flights in a new window"):
    check(f"for Haiku: {said!r}", label(said) == "", label(said))
for said in ("play nothing but thieves on youtube", "look up nothing but the truth", "google what an email from the bank means"):
    check(f"still at once: {said!r}", label(said) != "", label(said))
at("Notes", "Notes"); check("no new tab where there are none", label("google cheap flights in a new tab") == "google 'cheap flights'", label("google cheap flights in a new tab"))
def search_in(title, said):
    """Which address is loaded, and where, for this request?"""
    at("Google Chrome", title); loaded, real_press = [], sd.D.actuator.press_keys
    was = sd.load_here, sd._open, dict(sd.RECENT); sd.load_here = lambda w, url: loaded.append((w.title, url)); sd._open = lambda url, app=None: loaded.append(("a tab of its own", url)); sd.RECENT.update(site=None, browser=None, at=-1e9)
    def press(keys):
        real_press(keys)
        if keys == ["cmd", "t"]: front.title = "New Tab"
    sd.D.actuator.press_keys = press; run_, steps = sd.Run(), sd.plan(said)
    for i, s in enumerate(steps): sd.run_step(s, run_, False)
    sd.load_here, sd._open = was[:2]; sd.RECENT.update(was[2]); sd.D.actuator.press_keys = real_press
    return loaded
got = search_in("How bridges are built - YouTube", "look up how tunnels are built but in a new tab so I don't lose this")
check("YouTube is searched, in the new tab", got == [("New Tab", "https://www.youtube.com/results?search_query=how+tunnels+are+built")], got)
got = search_in("The news", "look up how tunnels are built in a new tab"); check("... Google from any other page", got == [("New Tab", "https://www.google.com/search?q=how+tunnels+are+built")], got)
got = search_in("How bridges are built - YouTube", "open a new tab and search for tunnels"); check("... and a new tab asked for by itself is a new start", len(got) == 1 and got[0][0] == "New Tab" and "google" in got[0][1], got)
at("Google Chrome", "Inbox - Gmail")
for said, want in {"look for the mail with the train tickets": "search the mail for 'train tickets'", "Show me the emails with the hotel booking.": "search the mail for 'hotel booking'", "search for the mail that says happy birthday": "search the mail for 'happy birthday'"}.items():
    check(f"{said!r} → {want}", label(said) == want, label(said))
for said in ("find the email with the attachment", "look for the mail with the photos from Anna", "show me the mail with the most replies", "find the mail that says it is late"):
    check(f"for Haiku: {said!r}", label(said) == "", label(said))
at("TextEdit", "Letter")
for said in ("write we should do this again in the summer after the bit about the presents", "write thanks again at the end", "write hello Tom before the first paragraph", "write see you soon above the signature"):
    check(f"where it goes is no text: {said!r}", label(said) == "" and [k for k, _ in pieces(said)] == ["model"], pieces(said))
for said, want in {"write I'll be there on Friday": "I'll be there on Friday", "write the best part of the day was the walk": "the best part of the day was the walk", "write see you at the end of March": "see you at the end of March"}.items():
    check(f"... and this is all text: {said!r}", label(said) == f"type {want!r}", label(said))
check("what you type is typed", [k for k, _ in pieces("type put it after the second line")] == ["type"], pieces("type put it after the second line"))
at("Notes", "Notes")
for said, want in {"turn the wifi off and then back on again": "wifi off → wait 2s → wifi on", "turn off the wifi and turn it back on": "wifi off → wait 2s → wifi on", "switch Bluetooth off and on again": "bluetooth off → wait 2s → bluetooth on",
                   "restart the wifi": "wifi off → wait 2s → wifi on"}.items():
    check(f"{said!r} → {want}", label(said) == want and len(pieces(said)) == 1, (label(said), pieces(said)))
check("two things are two", label("turn the wifi off") == "wifi off" and [t for _, t in pieces("turn the wifi off and open Notes")] == ["turn the wifi off", "open Notes"], pieces("turn the wifi off and open Notes"))
check("so far said: the wifi stays on", all(not any(k == "fast" for k, _ in pieces(t)) for t in ("turn the wifi off and then back", "turn the wifi off and turn it", "turn the wifi off and turn")), [pieces(t) for t in ("turn the wifi off and then back", "turn the wifi off and turn it", "turn the wifi off and turn")])
# ... and those of 120 new sentences of the same kinds
at("Finder", "Downloads")
for said, want in {"make a folder named print and sign and drop this file in there": "new folder 'print and sign' with what is selected", "create a folder called print and sign": "new folder 'print and sign'", "add a new folder and call it receipts": "new folder 'receipts'",
                   "make a folder called waiting for Martin to get back and move this into it": "new folder 'waiting for Martin to get back' with what is selected", "rename this file to kitchen before and after": "rename it 'kitchen before and after'"}.items():
    check(f"{said!r} → {want}", label(said) == want and len(pieces(said)) == 1, (label(said), pieces(said)))
for said in ("rename this to cut and paste notes", "make a folder called archive and move all the pdfs in there, just the pdfs"):
    check(f"as a whole for Haiku: {said!r}", pieces(said) == [("model", said)], pieces(said))
check("a second command after a name", [t for _, t in pieces("rename this to budget and open Safari")] == ["rename this to budget", "open Safari"] and [k for k, _ in pieces("create a folder called Taxes and close the window")] == ["fast", "fast"], pieces("rename this to budget and open Safari"))
at("Google Chrome", "How bridges are built - YouTube")
for said, want in {"search for how tunnels are built in a new tab and leave this video running": new + "search 'how tunnels are built' on the site in front, else Google", "look up on YouTube how to bake bread": "youtube search 'how to bake bread'",
                   "search for red, blue and green lamps": "search 'red, blue and green lamps' on the site in front, else Google", "can you look for before and after garden makeovers": "search 'before and after garden makeovers' on the site in front, else Google"}.items():
    check(f"{said!r} → {want}", label(said) == want, label(said))
for said in ("look up Vasco da Gama here on wikipedia, not on google", "search youtube for easy piano songs but only show me the ones from this week", "search for hotels but not hostels", "search my mails for the one about the piano lessons, only the ones with an attachment"):
    check(f"for Haiku: {said!r}", label(said) == "", label(said))
check("words of the mail itself", label("search my mail for sold but not shipped") == "search the mail for 'sold but not shipped'", label("search my mail for sold but not shipped"))
at("TextEdit", "Letter")
for said in ("write we hope to see you again in spring on a new line", "write PS the cake was wonderful at the very bottom, under my name", "write call me when you are home, all in capital letters", "write thank you again for everything in bold", "write with love instead of see you soon, but keep my name below it"):
    check(f"how and where are no text: {said!r}", label(said) == "" and [k for k, _ in pieces(said)] == ["model"], pieces(said))
for said in ("write I wanted to bake a cake but the oven broke", "write please call me before you come", "write I live in France", "write love you all"):
    check(f"... and this is all text: {said!r}", label(said).startswith("type "), label(said))
at("Notes", "Notes"); was_find, sd.find_app = sd.find_app, lambda name: f"/Applications/{name.title()}.app" if name.lower() in ("spotify", "notes", "safari") else None
check("quit it and open it again", label("quit Spotify and open it again right after") == "quit Spotify → wait until Spotify is closed → open Spotify" and len(pieces("close Notes and then reopen it")) == 1, label("quit Spotify and open it again right after"))
check("... and another app is another command", len(pieces("quit Notes and open Safari")) == 2 and pieces("close this window and open it again") == [("model", "close this window and open it again")], pieces("quit Notes and open Safari"))
was_running, was_soon = mac.running, mac.soon; mac.soon = lambda f, *a: f(); mac.running = lambda name: "still there"
steps = sd.plan("quit Spotify and open it again")
try: steps[1].run(); said = ""
except mac.Told as exc: said = str(exc)
check("... not opened while it still asks something", "still open" in said, said); mac.running = lambda name: None; steps[1].run(); mac.running, mac.soon, sd.find_app = was_running, was_soon, was_find
ran, power = [], ["On"]
def networksetup(args):
    """The Mac's own tool, with a wifi that remembers whether it is on."""
    if "-setairportpower" in args: ran.append(args[-1]); power[0] = args[-1].title()
    return types.SimpleNamespace(stdout=f"Wi-Fi Power (en0): {power[0]}" if "-getairportpower" in args else "Wi-Fi\nDevice: en0", returncode=0)
was_run, mac.subprocess = mac.subprocess, types.SimpleNamespace(run=lambda args, **k: networksetup(args)); was_pause, sd.pause = sd.pause, lambda s: ran.append(s)
run("turn the wifi off and then back on again"); check("off, a moment, on", ran == ["off", 2.0, "on"], ran)
check("nothing was switched off: no guess", label("turn it back on") == "" and label("back on again") == "", label("turn it back on"))
def quick(text):
    """As run_fast does it: a step, and what is remembered of it."""
    for st in sd.plan(text): sd.run_step(st, sd.Run(), False)
back = ("turn it back on", "and then back on again", "Turn it on again.", "turn it on", "switch it back on please")
quick("turn the wifi off"); check("said later, and without wifi there is no Haiku", all(label(t) == "wifi on" for t in back), [label(t) for t in back])
check("by its name too, remembered or not", all(label(t) == "wifi on" for t in ("turn the wifi back on", "turn wifi on again", "turn on the wifi again", "turn back on the wifi", "switch the wifi right back on")) and label("turn bluetooth back on") == "bluetooth on", label("turn the wifi back on"))
mac.SWITCHED["wifi"] -= 5000; check("an hour later too, while it is off", label("turn it back on") == "wifi on", label("turn it back on"))
power[0] = "On"; check("... but not when somebody has switched it on by hand", label("turn it back on") == "", label("turn it back on")); power[0] = "Off"
quick("turn it back on"); check("... once", sd.plan("turn it back on") is None and power == ["On"], label("turn it back on"))
quick("turn off bluetooth"); mac.SWITCHED["bluetooth"] -= 100; check("a while later only with 'back' or 'again'", label("turn it on") == "" and label("turn it back on") == "bluetooth on", label("turn it on"))
mac.remember_switch("mute"); check("something else was switched since: no guess", label("turn it back on") == "", label("turn it back on"))
quick("turn off bluetooth"); at("Google Chrome", "A song - YouTube"); was_film, mac.film_captions = getattr(mac, "film_captions", None), lambda *a: None
button("checkbox", "Subtitles/closed captions (c)", True); quick("turn off captions"); check("what was switched off last", label("turn it back on") == "captions on", label("turn it back on"))
quick("turn on captions"); check("... and before that", label("turn it back on") == "bluetooth on", label("turn it back on"))
mac.remember_switch(""); check("Haiku has done something since: no guess", label("turn it back on") == "", label("turn it back on"))
quick("turn the wifi off"); quick("turn on bluetooth"); mac.remember_switch(""); check("... only the wifi is still sure", label("turn it back on") == "wifi on", label("turn it back on")); mac.SWITCHED.clear(); at("Notes", "Notes")
check("toggle is one switch, not two", label("toggle bluetooth") == "" and label("toggle the wifi") == "", label("toggle bluetooth")); mac.subprocess, sd.pause = was_run, was_pause; mac.film_captions = was_film
# ---- what a reviewer found by trying to break these rules (1,221 sentences, 2026-12-26)
import ast, collections
for file in ("blackbird.py", "blackbird-mac.py", "blackbird-window.py", "blackbird-pen.py", "blackbird-notice.py"):
    names = collections.Counter(n for d in ast.parse((ROOT / file).read_text()).body for n in ([d.name] if isinstance(d, (ast.FunctionDef, ast.ClassDef)) else [t.id for t in d.targets if isinstance(t, ast.Name)] if isinstance(d, ast.Assign) else []))
    check(f"no name stands for two things in {file}", not [n for n, k in names.items() if k > 1], [n for n, k in names.items() if k > 1])
at("Google Chrome", "Invoice for November - Gmail")
for said in ("find the mail with the tickets and archive it", "find the mail about the boiler and reply to it", "Find the mail with the tickets. Archive it.", "search my mail for the invoice, then forward it to Anna"):
    check(f"found and seen first: {said!r}", all(k == "model" for k, _ in pieces(said)) and label(said) == "", pieces(said))
for said in ("find the email with the tickets Anna sent", "find the mail with his number", "show me the emails with unread replies", "find the email with the invoice I need"):
    check(f"described, not said: {said!r}", label(said) == "", label(said))
check("an abbreviation in a name", label("find the email from Dr. Lindner") == "search the mail for 'from:(Dr. Lindner)'", label("find the email from Dr. Lindner"))
at("Finder", "Downloads")
for said in ("make a folder called Trips, then move my photos into it", "make a folder called Taxes then rename it to Bills", "make a folder and name it after this file", "make a folder and call it something nice", "make a folder and call it today's date",
             "make a folder called Taxes and copy the file and put it in there", "rename this file to open questions, it's for my study group", "rename this to Report, no wait, Summary"):
    check(f"no such name: {said!r}", not any("new folder" in s.label or "rename" in s.label for k, t in pieces(said) if k == "fast" for s in sd.plan(t)) and label(said) == "", pieces(said))
for said, want in {"rename this to Report and press enter": ["rename this to Report", "press enter"], "make a folder called Taxes and paste": ["make a folder called Taxes", "paste"], "rename this to Report and refresh": ["rename this to Report", "refresh"], "rename this to Report and click Save": ["rename this to Report", "click Save"]}.items():
    check(f"two commands: {said!r}", [t for _, t in pieces(said)] == want, pieces(said))
for said, want in {"make a folder called Taxes and also put this in it": "new folder 'Taxes' with what is selected", "make a folder called Taxes and after that put this in it": "new folder 'Taxes' with what is selected", "new folder, call it football, and stick this file in": "new folder 'football' with what is selected",
                   "New folder named Taxes 2025": "new folder 'Taxes 2025'", "rename this to uh biology report without pictures please": "rename it 'biology report without pictures'", "make a folder called Show and Tell": "new folder 'Show and Tell'", "make a folder called Do Not Open": "new folder 'Do Not Open'"}.items():
    check(f"{said!r} → {want}", label(said) == want and len(pieces(said)) == 1, (label(said), pieces(said)))
at("TextEdit", "Letter"); was_words, mac.has_the_words = mac.has_the_words, lambda w: w.lower() in "dear tom, thank you for coming on monday. the kids were happy with the presents. see you soon, priya"
for said in ("write Happy Birthday, then place it under the picture", "write Total, then put it in the next cell", "write with love instead of see you soon", "write thanks again right before See you soon", "write on a new line please bring the cake tin", "Write PS the cake was lovely on a new line", "write sorry for the late reply, no actually, write sorry for the long silence",
             "write PS call me, and leave an empty line above it"):
    check(f"for Haiku: {said!r}", label(said) == "" and all(k == "model" for k, _ in pieces(said)), (label(said), pieces(said)))
for said in ("write thanks for coming, and don't forget your umbrella", "write we should take the train instead of the car", "write I'll call you right after Christmas", "write the meeting is in English", "write there is a typo in the title", "write I'll explain it at the end", "write at the end of the day we were tired"):
    check(f"only text: {said!r}", label(said) == "type " + repr(said[6:]), label(said))
mac.has_the_words = was_words; at("Google Chrome", "Lisbon - Wikipedia")
for said in ("open Gmail in a new tab and my calendar in another one", "look up flights to Porto in a new tab and the weather there", "google how to open links in a new tab", "look on YouTube instead", "look on Amazon where my order is", "look on Google Maps where this is", "find in Wikipedia where it says 1912",
             "look up Porto in a new tab and then close this one", "find the mail about the parents evening, leave the video open"):
    check(f"for Haiku: {said!r}", label(said) == "" and all(k == "model" for k, _ in pieces(said)), (label(said), pieces(said)))
for said, want in {"google how to say please": "google 'how to say please'", "google when to say thank you and please": "google 'when to say thank you and please'", "google how to lose weight without losing muscle": "google 'how to lose weight without losing muscle'",
                   "google how to make coffee and keep it hot": "google 'how to make coffee and keep it hot'", "google cheap laptops but with a good screen": "google 'cheap laptops but with a good screen'", "google a nice hotel in Porto, not too expensive": "google 'a nice hotel in porto, not too expensive'",
                   "search for photos from the moon landing": "search 'photos from the moon landing' on the site in front, else Google", "look for documents about the JFK murder": "search 'documents about the jfk murder' on the site in front, else Google",
                   "look up how to cook rice so it doesn't stick": "search \"how to cook rice so it doesn't stick\" on the site in front, else Google", "search on youtube for lofi": "youtube search 'lofi'"}.items():
    check(f"at once: {said!r}", label(said) == want, label(said))
check("a song, all of its name", "please please please" in label("play Please Please Please on youtube") or label("play Please Please Please on youtube") == "", label("play Please Please Please on youtube"))
at("Google Chrome", "Lisbon - Wikipedia"); was_recent = dict(sd.RECENT); sd.RECENT.update(site="youtube", browser="Google Chrome", at=time.monotonic()); r = sd.Run(); tab = sd.plan("search for lofi in a new tab")[0]; sd.run_step(tab, r, True)
check("YouTube was opened a moment ago; its title lags behind", r.site == "youtube", r.site); sd.RECENT.update(was_recent)
at("Notes", "Notes"); was_find, sd.find_app = sd.find_app, lambda name: f"/Applications/{name.title()}.app" if name.lower() in ("mail", "notes", "preview", "spotify") else None; was_running, was_quit, was_open, was_soon = mac.running, mac.quit_app, sd._open_app, mac.soon; did = []
mac.quit_app = lambda name: did.append(f"quit {name}"); sd._open_app = lambda path: did.append(f"open {path}"); mac.running = lambda name: object() if "running" in did_run else None; mac.soon = lambda f, *a: True
did_run = ["running"]
for st in sd.plan("quit Mail and reopen it"): st.run()
check("the app itself, not Gmail", len(did) == 2 and did[0].lower().startswith("quit mail") and did[1] == "open /Applications/Mail.app", did)
did_run, did[:] = [], []
for st in sd.plan("quit Notes and open it again"): st.run()
check("not running: it is only opened", did == ["open /Applications/Notes.app"], did)
check("... with a reason behind it", label("quit spotify and open it again, it's stuck").endswith("open Spotify"), label("quit spotify and open it again, it's stuck"))
check("'open that' is something else", len(pieces("close Preview and open that")) == 2, pieces("close Preview and open that")); sd.find_app, mac.running, mac.quit_app, sd._open_app, mac.soon = was_find, was_running, was_quit, was_open, was_soon

check("only called: nothing to do yet", not any(sd.spoken_parts(t) for t in ("Hey Blackbird.", "Blackbird", "Okay, Blackbird,", "hey black bird")) and sd.spoken_parts("Open Blackbird"), parts("Hey Blackbird."))
check("in a text its name stays", sd.split_clauses("type Dear team, Blackbird")[-1].endswith("Blackbird"), sd.split_clauses("type Dear team, Blackbird"))

# ---- what you dictate to somebody stays text
at("Claude", "Claude"); had, mac.has_the_words = mac.has_the_words, lambda words: words.lower() == "haiku"
for said in ("Replace Haiku with Opus.", "Move Settings to the top of the list.", "Copy the address.", "What is 12 times 12?", "Like this video.", "Remind me in five minutes to call mom.", "Check the mail for the invoice.", "Find the email from Anna.", "Undo what you did.", "Find the text that is too long.",
             "Add a note.", "Tell me in 5 minutes about the results.", "Show me the source code.", "Delete the cookies.", "Open the developer tools."):
    check(f"dictated: {said!r}", not sd.leaves_typing(said, dictated=True))
check("... and the cursor goes where you say", all(sd.leaves_typing(t, dictated=True) for t in ("Go to the end.", "Undo that.", "New line.")))
check("a command all the same", sd.leaves_typing("Set a timer for ten minutes.", dictated=True) and sd.leaves_typing("Close all YouTube tabs.", dictated=True)); mac.has_the_words = had
check("“write a note saying” is typed", label("write a note saying buy milk") == "type 'buy milk'", label("write a note saying buy milk"))

# ---- one word for another
at("TextEdit", "Letter"); text = {"it": "Hello Anna, the meeting is on Monday. Bring the notes."}
mac.get = lambda e, name: {"AXRole": "AXTextArea", "AXValue": text["it"], "AXFocusedUIElement": "field"}.get(name)
mac.app_element = lambda pid: "app"; sd.focused_pid = lambda: 7
check("replace a word that stands there", label("replace Monday with Tuesday") == "'Monday' becomes 'Tuesday'" == label("change the word Monday to Tuesday"), label("replace Monday with Tuesday"))
for said in ("change Monday to today's date", "replace Monday with nothing", "change hello to past tense", "change hello to capital letters", "change Anna to her full name", "change Monday to Tuesday and Anna to Tom", "change Monday to Tuesday in the title", "swap Anna with Monday",
             "replace Friday with Tuesday", "change it to Tuesday", "change the font to Arial", "change the color to red", "make Monday bold", "change my mind to something"):
    check(f"left to Haiku: {said!r}", "becomes" not in label(said), label(said))
done = []
mac.text_area = lambda holds=None, long=False: ("field", text["it"]); mac.select_words = lambda words, n=1: done.append((words, n)); was_type, sd._type = sd._type, lambda words, enter=False: types.SimpleNamespace(run=lambda: done.append(words))
mac.swap_words("hello", "hi"); check("the capital letter stays", done == [("hello", 1), "Hi"], done); done.clear()
text["it"] = "one cat, two cat"; mac.swap_words("cat", "dog", True); check("all of them, from the last", done == [("cat", 2), "dog", ("cat", 1), "dog"], done)
try: mac.swap_words("cat", "dog"); check("which one? is for Haiku", False)
except LookupError: check("which one? is for Haiku", True)
sd._type = was_type

# ---- a list put in order: dropped on the very middle of the first row, it became the second
at("Google Chrome", "Herbs")
herbs = ["Basil", "Thyme", "Mint", "Sage", "Sorrel"]
def page_list(names, x=100, top=200, high=40, text=18):
    screen[:] = [types.SimpleNamespace(role="text", name="Herbs", box=(100, 120, 90, 32), center=(145, 136), visible=True)]
    screen.extend(types.SimpleNamespace(role="text", name=n, box=(x, top + i * high + (high - text) // 2, 60, text), center=(x + 30, top + i * high + high // 2), visible=True) for i, n in enumerate(names))
    screen.append(types.SimpleNamespace(role="text", name="Saved", box=(100, 560, 60, 18), center=(130, 569), visible=True))
def dropped(name, y, top=200, high=40):  # as a page does it: before the first row whose middle is below the pointer
    left = [n for n in now if n != name]
    for i, n in enumerate(left):
        if y < top + now.index(n) * high + high / 2: return left[:i] + [name] + left[i:]
    return left + [name]
def find(words, **more):
    e = next(e for e in screen if e.name.lower() == words.strip('"').lower()); return sd.Spot(*e.center, e.name, e.role, e.box)
sd.find_spot = find
def dragged(a, b): global now; now = dropped(a.name, b.y)
mac.drag = dragged
for said, want in {"Drag Sorrel to the top of the list.": ["Sorrel", "Basil", "Thyme", "Mint", "Sage"], "drag Sorrel to Basil": ["Sorrel", "Basil", "Thyme", "Mint", "Sage"], "drag Basil to the bottom": ["Thyme", "Mint", "Sage", "Sorrel", "Basil"],
                   'drag "Sage" above "Thyme"': ["Basil", "Sage", "Thyme", "Mint", "Sorrel"], 'drag "Basil" below "Mint"': ["Thyme", "Mint", "Basil", "Sage", "Sorrel"], "move Mint to the top of the list": ["Mint", "Basil", "Thyme", "Sage", "Sorrel"]}.items():
    now = list(herbs); page_list(now); run(said); check(f"{said!r}", now == want, now)
now = list(herbs); page_list(now); check("at the top already", "already" in str(fails("drag Basil to the top", mac.Told)))
at("Finder", "Desktop"); a, b = find("Sorrel"), find("Basil"); check("a folder in the Finder takes it in: on its middle", mac.drop_place(a, b) is b); at("Google Chrome", "Herbs")
b = sd.Spot(500, 400, "Basket", "button", (400, 300, 200, 200)); check("a basket is no row: on its middle", mac.drop_place(a, b) is b)
check("no box, no guess", mac.drop_place(sd.Spot(1, 2), sd.Spot(3, 4)).y == 4)
try: mac.drop_place(sd.Spot(1, 2), sd.Spot(3, 4), "before"); check("before what cannot be measured", False)
except LookupError: check("before what cannot be measured", True)
for said in ("move it to the top of the list", "move me to the top of the list", "move this to the top of the list", "move down to the bottom of the list", "move up to the top of the list", "move the first one to the bottom of the list", "drag it above Basil",
             "drag Milk to the top and Bread to the bottom", "move Bread to the top and Milk to the bottom of the list"):
    check(f"no name of a row: {said!r}", not label(said), label(said))
for said, want in {'drag "Life after death" to "Favourites"': """drag '"life after death"' to '"favourites"'""", "drag Life after death to Favourites": "drag 'life after death' to 'favourites'", 'drag "Night over Day" above "Dune"': """drag '"night over day"' above '"dune"'""", "drag Report over Archive": "drag 'report' to 'archive'"}.items():
    check(f"{said!r} → {want}", label(said) == want, label(said))
gmail, tube = sd.Spot(200, 62, "Gmail", "tab", (100, 45, 200, 34)), sd.Spot(600, 62, "YouTube", "tab", (500, 45, 200, 34))
check("before and after a tab are left and right of it", [(p.x, p.y) for p in (mac.drop_place(gmail, tube, "before"), mac.drop_place(gmail, tube, "after"))] == [(510, 62), (690, 62)], (mac.drop_place(gmail, tube, "before"), mac.drop_place(gmail, tube, "after")))
file, folder = sd.Spot(200, 114, "Report", "text", (100, 100, 200, 28)), sd.Spot(200, 214, "Archive", "text", (100, 200, 200, 28)); check("into a folder: on its middle", mac.drop_place(file, folder, "on") is folder)
def rows(*those, role="text"): screen[:] = [types.SimpleNamespace(role=role, name=n, box=(100, y, 200, h), center=(200, y + h // 2), visible=seen) for n, y, h, seen in those]
def ends(name, top):
    try: return mac.end_of_list(find(name), top).name
    except mac.Told as exc: return str(exc)
    except LookupError as exc: return "Haiku"
rows(*[(n, 100 + 64 * i, 18, True) for i, n in enumerate(["Anna", "Luke", "Mia", "Tom", "Zoe"])], *[(f"last words {i}", 122 + 64 * i, 17, True) for i in range(5)])
check("a chat list with a line below each name is for Haiku", ends("Mia", True) == ends("Mia", False) == "Haiku", (ends("Mia", True), ends("Mia", False)))
rows(*[(n, y, h, True) for n, y, h in (("Milk", 100, 40), ("Bread", 140, 40), ("A long one", 180, 64), ("Eggs", 244, 40), ("Butter", 284, 40), ("Salt", 324, 40))])
check("a list with a taller row too", ends("Eggs", True) == ends("Salt", True) == "Haiku" and ends("Eggs", False) == "Salt", (ends("Eggs", True), ends("Salt", True), ends("Eggs", False)))
rows(*[(n, 100 + 48 * i, 48, True) for i, n in enumerate(["Name", "Agenda", "Budget", "Slides"])]); check("the head of a table is no row", ends("Slides", True) == ends("Agenda", True) == "Haiku" and ends("Agenda", False) == "Slides", ends("Slides", True))
rows(*[(f"Row {i}", 100 + 48 * i, 48, i > 0) for i in range(5)]); check("a row out of sight", ends("Row 3", True) == "Haiku" and ends("Row 3", False) == "Row 4", ends("Row 3", True))
at("Google Chrome", "Herbs")
check("“move this window to the top” is about the window", "drag" not in label("move this window to the top") and "drag" not in label("move the video to the end"), label("move this window to the top"))

# ---- a second reviewer (1,846 sentences) and 100 sentences nobody had seen, 2026-12-26
def haiku(title, *says):
    for said in says: check(f"{title}: {said!r}", label(said) == "" and all(k == "model" for k, _ in pieces(said)) and len(pieces(said)) == 1, pieces(said))
def quick_as(want, *says):
    for said in says: check(f"{said!r} → {want}", " | ".join(label(t) or f"({t})" for _, t in pieces(said)) == want, (pieces(said), [label(t) for _, t in pieces(said)]))
at("Google Chrome", "Invoice for November - Gmail")
haiku("what was found, not what is open", "hey can you find the email with the tickets and archive it", "I want you to find the mail with the invoice and archive it", "search for the invoice and archive it", "look for the newsletter and archive it",
      "look for Anna's message and reply to it", "find the mail with the tickets. Now archive it.", "find the mail from Anna. Can you archive it?", "find the mail about the car. Now reply to it.")
haiku("described, not said", "find the mail with my name", "mails with my boss", "find the mail with something about taxes", "find the mails with many replies", "find the email with 3 pages", "search for mails from Helen that I haven't read yet")
quick_as("search the mail for 'budget'", "find the email with the word budget", "find the mail with the keyword budget"); quick_as("search the mail for 'from:(Helen)'", "search for mails from Helen")
at("Finder", "Downloads")
haiku("a name and more", "rename this to Budget and print it", "rename this to Budget and the next one Taxes", "make a folder called Taxes to put these files in", "make a folder called Work where I can put this in", "make a folder called Taxes that I can put this in",
      "hey can you rename this to print and sign please and zip it", "make a folder called copy and paste", "rename this to cut and paste", "make a folder called open and save", "make a folder called Backup and put a copy of this in, leave the original here")
quick_as("rename it 'Budget'", "rename this to Budget, please", "rename this to Budget for me please", "hey can you rename this to Budget"); quick_as("new folder 'Work'", "make a folder called Work, please")
at("Finder", "Downloads")
quick_as("new folder 'Taxes' with what is selected", "make a folder called Taxes for me and move this into it", "I want you to make a folder called Taxes and put this in it", "hey can you make a folder called Taxes and put these files in it")
quick_as("new folder 'Work' | window left", "make a folder called Work and move the window to the left"); quick_as("new folder 'Work' | volume up", "make a folder called Work and put the volume up")
at("Google Chrome", "Lisbon - Wikipedia")
haiku("a tab, and more", "open youtube in a new tab because I need it and close this", "search for jazz in a new tab please and close this one", "open youtube in a new tab and close the current tab", "open youtube in a new tab. Close this one.", "open youtube in a new tab, I need you to search for jazz",
      "open amazon in a new tab as well as youtube", "open youtube in a new tab but keep me on this page", "open gmail in a new tab and leave a comment here", "look up how tunnels are built, I want to keep watching this so do it in a new tab")
quick_as("press cmd+t → open https://www.youtube.com", "open youtube in a new tab", "open youtube in a second tab please", "open youtube in a new tab, don't close this one", "open youtube in a new tab so I can keep reading")
haiku("another product, or something only the screen explains", "look on Google Drive for the budget file", "look in Google Docs for the letter", "look on YouTube Music for Adele", "look on Amazon for a jacket like this", "find on YouTube a song like this one", "look on Amazon how much I paid for the kettle",
      "look on Wikipedia for his wife", "look on Amazon for the same one", "look up on Google what it means", "look up how to tie a tie, I only want videos")
quick_as("google search 'where to eat in lisbon'", "search on Google where to eat in Lisbon"); quick_as("wikipedia search 'who built the eiffel tower'", "look up on Wikipedia who built the Eiffel Tower")
quick_as("google 'how much cost the tram in lisbon'", "please search in internet how much cost the tram in Lisbon"); quick_as("google 'a plumber'", "look on the internet for a plumber")
quick_as("google 'mt. fuji height'", "google Mt. Fuji height"); quick_as("google 'no. 5 by chanel'", "google No. 5 by Chanel"); quick_as("google 'how to read an article without opening it'", "google how to read an article without opening it")
here = lambda q: f"search {q!r} on the site in front, else Google"
for said, q in {"search for the daily mail": "the daily mail", "search for St. Moritz hotels": "st. moritz hotels", "search for the pictures from the moon landing": "the pictures from the moon landing", "look up how to turn off the screen and keep the video playing": "how to turn off the screen and keep the video playing",
                "look up how long to boil a goose egg, I can't touch the keyboard, my hands are wet": "how long to boil a goose egg", "can you look up how to turn off autocorrect in word, it's driving me crazy": "how to turn off autocorrect in word", "search for baby, it's cold outside": "baby, it's cold outside"}.items(): quick_as(here(q), said)
at("Google Chrome", "How bridges are built - YouTube")
for q in ("pretty please", "yes please", "if you please", "queen, we are the champions", "bruno mars, just the way you are", "rihanna, don't stop the music"): quick_as(f"play the first {q!r} on YouTube", f"play {q}")
at("TextEdit", "Letter"); was_words, mac.has_the_words = mac.has_the_words, lambda w: w.lower().strip(" .") in ("monday", "presents", "the presents", "kids", "see you soon", "happy")
haiku("how it is to look, and where", "write thank you in Russian", "write thank you in purple", "write thank you in a bigger font", "write see you soon underneath", "write thank you and make it bold", "write in capital letters thank you", "write in French thank you", "write under the last line see you soon",
      "write we miss you, but put it before See you soon", "write the word very in front of happy", "write and the kids, don't touch anything above", "write thank you for the cake before See you soon")
for q in ("please answer in English", "I bought a cake and put it in the fridge", "the table is booked under my name", "we stayed in the end", "I'll tell you more at the end", "see you at the end", "oh no, sorry about that", "please sign at the bottom", "see you after Monday", "call Tom before Monday",
          "see you after the presents", "the date is after Easter", "the word is out", "are you free after Monday?", "how are you?"): quick_as(f"type {q!r}", f"write {q}")
mac.has_the_words = was_words; at("Notes", "Notes")
for said, want in {"turn off the wifi and then wait 5 seconds and turn it back on": "wifi off → wait 5s → wifi on", "turn off the wifi and then after five seconds turn it back on": "wifi off → wait 5s → wifi on", "turn off the wifi and then restart it": "wifi off → wait 2s → wifi on",
                   "turn the wifi off and on again, it's not working": "wifi off → wait 2s → wifi on", "restart the wifi, it's slow": "wifi off → wait 2s → wifi on", "turn bluetooth off, wait ten seconds, then turn it on again": "bluetooth off → wait 10s → bluetooth on"}.items(): quick_as(want, said)
quick_as("wifi off | bluetooth on", "turn off the wifi, then bluetooth on")
# what two readers of the rework found (2026-12-26): where each sentence was said, what it is to do ("": all of it is Haiku's), and the sentences
at('Google Chrome', 'How bridges are built - YouTube')
for want, *says in [('', "look up how to poach an egg but don't close the video", "look up how to poach an egg and don't stop the video", "look up how to poach an egg, but don't stop the music", 'look up how to poach an egg and keep the video playing', 'search for the invoice in my mail', 'search for the tickets in my email', 'look for the invoice in my inbox', 'look for the invoice in my downloads', 'look up this song', 'look up what this song is called', 'look up who sings this', 'google who sings this', 'play Adele on Spotify', 'play Hello by Adele on Spotify', 'play Adele on Spotify please', 'play Stranger Things on Netflix'),
                    ("google 'how to spell please'", 'google how to spell please'),
                    ("google 'another word for please'", 'google another word for please'),
                    ("google 'synonyms for please'", 'google synonyms for please'),
                    ("google 'the meaning of please'", 'google the meaning of please'),
                    ("google 'a plumber'", 'look for a plumber on the internet'),
                    ("google 'plumbers'", 'search for plumbers on the internet'),
                    ("google 'the zoo opening hours'", 'look up the zoo opening hours on the internet'),
                    ("google search 'pasta'", 'look up pasta on Google for me', 'look up pasta on Google now', 'look up pasta on Google instead', 'search for pasta on Google instead'),
                    ("google 'movies like the notebook'", 'google movies like the Notebook'),
                    ("search 'movies like the notebook' on the site in front, else Google", 'search for movies like the Notebook'),
                    ("search 'bands like the beatles' on the site in front, else Google", 'look up bands like the Beatles'),
                    ("google 'games like the sims'", 'google games like the Sims'),
                    ('play it again', 'play this song again', 'play that song again', 'play that song again please'),
                    ("search 'please please please' on the site in front, else Google", 'look up please please please'),
                    ("search 'james brown please please please' on the site in front, else Google", 'search for James Brown please please please'),
                    ("search 'pretty please' on the site in front, else Google", 'search for pretty please'),
                    ("search 'yes please' on the site in front, else Google", 'search for yes please'),
                    ("play the first 'taylor swift' on YouTube", 'play Taylor Swift please'),
                    ("play the first 'shake it off by taylor swift' on YouTube", 'play Shake It Off by Taylor Swift please', 'can you play Shake It Off by Taylor Swift please'),
                    ("play the first 'classical music' on YouTube", 'play classical music please'),
                    ("play the first 'window shopper' on YouTube", 'play window shopper'),
                    ("play the first 'how much is that doggie in the window' on YouTube", 'play How Much Is That Doggie in the Window'),
                    ("play the first 'how much is that doggy in the window' on YouTube", 'play How Much Is That Doggy in the Window on YouTube'),
                    ("play the first 'window in the skies by u2' on YouTube", 'play Window in the Skies by U2')]:
    quick_as(want, *says) if want else haiku("Haiku's", *says)
at('Google Chrome', 'Lisbon - Wikipedia')
for want, *says in [('google "what to cook for dinner, i\'m allergic to nuts"', "google what to cook for dinner, I'm allergic to nuts"),
                    ("google 'where to eat in porto, we are vegetarians'", 'google where to eat in Porto, we are vegetarians'),
                    ("search 'where to eat in porto, we have two small kids' on the site in front, else Google", 'look up where to eat in Porto, we have two small kids'),
                    ("google 'what to cook for my mother in law, because she eats no meat'", 'google what to cook for my mother in law, because she eats no meat'),
                    ('', 'open Wikipedia in a new tab, I want to read about Porto', "open Wikipedia in a new tab, I'd like to read about Porto", 'open Netflix in a new tab, I want to watch Stranger Things', 'open YouTube in a new tab, I want to see cat videos', 'look on the internet what that word means', 'look on the internet what this word means', 'find on the web who sings this song', 'look on the internet for his phone number', 'google a pancake recipe and print it', 'google a pancake recipe and print it out', 'google a coloring page for kids and print it', 'google the directions and print them', 'google the weather in Lisbon, sorry, in Porto', 'google the weather in Lisbon, I mean Porto', 'google the weather in Lisbon, no, in Porto', 'look up phones, actually tablets', 'search for castles in Portugal and show me pictures', 'google Lisbon and show me the pictures', 'show Notes and close this'),
                    ("press cmd+t → search 'a cake recipe' on the site in front, else Google", 'look up a cake recipe and open it in a new tab', 'look up a cake recipe. Open it in a new tab.', 'look up a cake recipe but do it in a new tab'),
                    ("press cmd+t → search 'jazz' on the site in front, else Google", 'search for jazz and open it in a new tab', 'look up jazz on a new tab'),
                    ("press cmd+t → search 'pancakes' on the site in front, else Google", 'look up pancakes in new tab', 'search for pancakes in new tab'),
                    ("press cmd+t → google 'pancakes'", 'google pancakes in new tab'),
                    ("press cmd+f → wait → type 'castles' + enter", 'search for castles on this page', 'search for castles in this article'),
                    ("press cmd+f → wait → type 'castle' + enter", 'search this page for castle'),
                    ("google 'the recipe' | (write down the ingredients)", 'google the recipe and write down the ingredients'),
                    ("search 'the tram' on the site in front, else Google | (write down the number)", 'look up the tram and write down the number'),
                    ("google 'the time in new york so i can call my daughter'", 'google the time in New York so I can call my daughter'),
                    ("google 'a nice poem so i can read it at the wedding'", 'google a nice poem so I can read it at the wedding'),
                    ("search 'the train times so i can plan my trip' on the site in front, else Google", 'look up the train times so I can plan my trip'),
                    ('search "a map of porto so we don\'t get lost" on the site in front, else Google', "look up a map of Porto so we don't get lost"),
                    ("google 'when is the next train, i need to leave now'", 'google when is the next train, I need to leave now'),
                    ("google 'when is the next bus to sintra, i need to be there by six'", 'google when is the next bus to Sintra, I need to be there by six'),
                    ("google 'what time it is in tokyo, i want to call my son'", 'google what time it is in Tokyo, I want to call my son'),
                    ("search 'how to get rid of ants, i need to cook here' on the site in front, else Google", 'look up how to get rid of ants, I need to cook here'),
                    ('open https://calendar.google.com | press cmd+w', 'show my calendar and close this tab', 'show my calendar and then close this tab'),
                    ('open downloads | press cmd+w', 'Show my downloads. Close this tab.', 'show my downloads and close this tab'),
                    ('show the desktop | press cmd+w', 'show the desktop and close this window'),
                    ('open Spotify | press cmd+w', 'show Spotify and close this window'),
                    ('open Calculator | press cmd+w', 'show the calculator and close this window')]:
    quick_as(want, *says) if want else haiku("Haiku's", *says)
at('Google Chrome', 'Invoice for November - Gmail')
for want, *says in [('open https://mail.google.com | (write to Anna)', 'open my mail and write to Anna'),
                    ("open https://mail.google.com | (write to my sister that I'm late)", "open Gmail, write to my sister that I'm late"),
                    ('open https://mail.google.com | (write to my boss that I am sick)', 'open my mail and write to my boss that I am sick'),
                    ('open https://mail.google.com | (write to Tom about the party)', 'open Gmail and write to Tom about the party'),
                    ('', 'find the mail from Anna. Thanks. Archive it.', 'find the mail from Anna. Good. Archive it.', 'find the mail from Anna. I think it was in May. Archive it.', 'find the mail from Anna and hit archive', 'show me the emails with high priority', 'show me emails with high importance', 'show me the mails with the highest priority', 'find the emails with a flag', 'find the mail with the Word document', 'find the email with the word document for the contract', 'open Gmail and search for the invoice', 'go to my mail and look for the invoice from Vodafone', 'open my mail and look for the one from Peter', 'search for the invoice', 'find mails from Monday', 'find mails from Friday', 'find mails from March', 'find mails from January 2024'),
                    ("search the mail for 'text message'", 'find the mail with the text message'),
                    ("search the mail for 'number plate'", 'find the mail with the number plate'),
                    ("search the mail for 'tickets'", 'find the mail with the tickets now', 'find the mail with the tickets quickly', 'find the mail with the tickets thanks'),
                    ("search the mail for 'wifi password'", 'find the email with the wifi password real quick'),
                    ("search the mail for 'from:(Peter)'", 'look up the mail from Peter', 'look up the email from Peter')]:
    quick_as(want, *says) if want else haiku("Haiku's", *says)
at('Finder', 'Downloads')
for want, *says in [("rename it 'Main St' | press cmd+w", 'Rename this to Main St. Close the window.'),
                    ("new folder 'Main St' | press cmd+w", 'Make a folder called Main St. Close the window.'),
                    ("rename it 'Main St' | (Open it)", 'Rename this to Main St. Open it.'),
                    ("type '12 Main St' | press enter", 'Write 12 Main St. Press enter.'),
                    ("rename it 'Order' | press enter", 'rename this to Order and press enter', 'rename this to Order and hit enter'),
                    ("rename it 'Answer' | press enter", 'rename this to Answer and press enter'),
                    ("rename it 'Check' | click 'Save'", 'rename this to Check and click Save'),
                    ('', 'rename this to bills and lock it', 'rename this to patients and lock it', 'make a folder called patients and lock it', 'rename this to patients with a capital P', 'rename this to PATIENTS in capital letters', 'rename this to trips all lowercase', 'rename this to shopping list dot txt', 'make a folder called Work and Play', 'make a folder called Print and Play', 'make a folder called Work and Save', 'make a folder called Wash, Cut and Go'),
                    ("new folder 'Photos' with what is selected", 'Make a folder called Photos. Put this in it.', 'Make a folder called Photos. And put this in it.'),
                    ("new folder 'Trips' with what is selected", 'make a folder called Trips. Then move this file into it.'),
                    ("new folder 'Recipes'", 'make a folder called Recipes, thank you', 'make a folder called Recipes, thanks', 'make a folder called Recipes, please, thank you', 'make a new folder and call it Recipes, thank you'),
                    ("new folder 'The Second Year'", 'make a folder called The Second Year'),
                    ("new folder 'The Other House'", 'make a folder called The Other House'),
                    ("new folder 'The Rest'", 'make a folder called The Rest'),
                    ("new folder 'The Next Trip'", 'make a folder called The Next Trip')]:
    quick_as(want, *says) if want else haiku("Haiku's", *says)
at('TextEdit', 'Letter')
was_words, mac.has_the_words = mac.has_the_words, lambda w: len(mac._places("Dear Tom, thank you for coming on Monday. The kids were happy with the presents. See you soon, Priya", w)) == 1
for want, *says in [("google 'how to copy and paste'", 'google how to copy and paste'),
                    ("search 'how to copy and paste' on the site in front, else Google", 'look up how to copy and paste'),
                    ("google 'how to copy, cut and paste'", 'google how to copy, cut and paste'),
                    ("search 'how to select all and copy' on the site in front, else Google", 'look up how to select all and copy'),
                    ('', 'write so much after thank you', 'write very much after thank you', 'write a lot after thank you', 'write kindly after thank you', 'write you are the best in capital letters', 'write you are the best in big letters', 'write we are closed on Monday in big letters', 'write we are closed on Monday in bold', 'write love Grandma in bold, thank you', 'write love Grandma in bold, thanks', 'write love Grandma in bold for me', 'write love Grandma in bold now', 'write thank you in the middle of the page', 'write thank you in the header', 'write thank you in the footer', 'write thank you in the subject', 'write Friday instead of Monday', 'write Friday instead of Monday please', 'write Tuesday instead of Monday', 'write love instead of Priya', 'write thanks and move it to the end', 'write we ate and then went home', 'write we had lunch and after that we went to the beach', "write I'll call you, then we talk", 'write I cried at the end'),
                    ("type 'are you coming tonight?' → press enter", 'Write are you coming tonight and press enter?'),
                    ("type 'how are you?' → press enter", 'Write how are you and press enter?', 'Write how are you and hit enter?'),
                    ("type 'are you there?' → press enter", 'Please write are you there and press enter?'),
                    ("type '5 mg. twice a day'", 'write 5 mg. twice a day'),
                    ("type '2 tsp. sugar'", 'write 2 tsp. sugar'),
                    ("type '5 lbs. of flour'", 'write 5 lbs. of flour'),
                    ("type '3 ft. long'", 'write 3 ft. long'),
                    ("type 'can you send it in English?'", 'write can you send it in English?'),
                    ("type 'please send me the form in English'", 'write please send me the form in English'),
                    ("type 'I got a good grade in English'", 'write I got a good grade in English'),
                    ("type 'I need help in English'", 'write I need help in English'),
                    ("type 'we won in the end'", 'write we won in the end'),
                    ("type 'we had to walk in the end'", 'write we had to walk in the end'),
                    ("type 'I found it hard in the beginning'", 'write I found it hard in the beginning'),
                    ("type 'please put it in the fridge'", 'write please put it in the fridge'),
                    ("type 'please put this back where you found it'", 'write please put this back where you found it'),
                    ("type 'please put that away'", 'write please put that away'),
                    ("type 'use the saw but please put it back'", 'write use the saw but please put it back')]:
    quick_as(want, *says) if want else haiku("Haiku's", *says)
mac.has_the_words = was_words
at('Finder', 'Downloads')
for want, *says in [("google search 'how to clean my oven'", 'search on Google how to clean my oven'),
                    ("google search 'how to unblock my sink'", 'look up on Google how to unblock my sink'),
                    ("youtube search 'how to fix my bike'", 'look up on YouTube how to fix my bike'),
                    ('wifi off → wait 10s → wifi on', 'turn the wifi off. Wait 10 seconds. Turn it back on.'),
                    ('', 'restart the wifi, the bluetooth too', 'restart the wifi, the bluetooth as well', 'turn the wifi off and on again, the volume up a bit', "write I'll be late and send it to Anna", "write I'll be late and send it to Mom please", "write I'll be late and send it please", "write I'll be late and send it now", 'start over', 'start over please'),
                    ("type 'milk' | (Start over)", 'write milk. Start over.'),
                    ('quit Notes | (start over)', 'quit Notes and start over')]:
    quick_as(want, *says) if want else haiku("Haiku's", *says)
at("Google Chrome", "How bridges are built - YouTube"); quick_as("google 'a plumber online'", "look for a plumber online")
# ... and what two more found when they set it beside the version before (2026-12-26, evening)
at("Google Chrome", "Lisbon - Wikipedia")
for q in ("how to pay my taxes online", "how to make money online", "how to stay safe on the internet", "how to open and close a window with the keyboard", "how to take a screenshot and copy it", "where to sit and watch the sunset"): quick_as(here(q), f"Look up {q}.")
for q in ("online banking", "online shops for shoes", "gta online", "games to play online", "the beatles"): quick_as(here(q), f"Search {q}." if q.startswith("online") else f"Search for {q}.")
haiku("not the internet's", "Find out how to pay taxes online.", "Find me a hotel online.", "Look at it online.", "Look on YouTube for how to make money online.", "Look up what the weather is tomorrow and send it to Anna.")
for said, want in {"Look up how to get to the airport and look up the weather.": here("how to get to the airport") + " | " + here("the weather"), "Google how to tie a tie and take a screenshot.": "google 'how to tie a tie' | screenshot of the screen",
                   "Look up how to boil eggs and open a new tab.": here("how to boil eggs") + " | press cmd+t", "Google when the museum opens and add it to my calendar.": "google 'when the museum opens' | (add it to my calendar)",
                   "Google how to make pancakes and close Mail.": "google 'how to make pancakes' | close the mail tab (cmd+w)", "Google pizza and refresh.": "google 'pizza' | press cmd+r", "google plug and play": "google 'plug and play'",
                   "Look up how to tie a tie and open the best one.": here("how to tie a tie") + " | (open the best one)"}.items(): quick_as(want, said)
for q in ("how do they make cheese", "what does it mean when my cat purrs", "how did they build the pyramids", "why do they call it football"): quick_as(f"google {q!r}", f"Google {q}.")
haiku("somebody on the screen", "Google how old is she.", "Google where he was born.", "Google how old are they.", "Google when was it built.", "Look up when it was built.")
at("Finder", "Downloads"); quick_as(here("the beatles"), "Search for the Beatles."); quick_as(here("the opening hours of ikea"), "Search for the opening hours of Ikea."); haiku("one of your own", "Search for the invoice.", "Search for my resume.", "Search for the photos from Rome.", "Look for the photos Tom sent.", "Search for the folder Taxes.")
at("TextEdit", "Letter")
for said, want in {"Can you open Notes and write buy milk?": "open Notes | type 'buy milk'", "Can you open Notes and write hello?": "open Notes | type 'hello'", "Can you undo that and write hello Tom?": "press cmd+z | type 'hello Tom'", "Can you undo that and write how are you?": "press cmd+z | type 'how are you?'",
                   "Can you write hello and then write goodbye?": "type 'hello' | type 'goodbye'", "Undo that and write are you free?": "press cmd+z | type 'are you free?'", "Write are you free?": "type 'are you free?'"}.items(): quick_as(want, said)
for q in ("Thanks that helps a lot", "Sorry that took so long", "Yes that works", "Welcome back Tom", "Get back to me soon"): quick_as(f"type {q!r}", f"Write {q}.")
haiku("to somebody", "Write Anna that I'm late.", "Write Tom back.")
at("Google Chrome", "Lisbon - Wikipedia")  # (and what the last two found: a second request must not vanish in the search, a full stop behind "Plan B" is one)
for said, want in {"Look up where to eat in Porto and book a table.": here("where to eat in porto") + " | (book a table)", "Google how to boil eggs and put on some music.": "google 'how to boil eggs' | (put on some music)",
                   "Google how to make pancakes and start a timer.": "google 'how to make pancakes' | (start a timer)", "Google how to make pancakes and make the text bigger.": "google 'how to make pancakes' | press cmd+=",
                   "Google how to boil eggs and add eggs to my shopping list.": "google 'how to boil eggs' | (add eggs to my shopping list)", "Google vitamin D. New tab.": "google 'vitamin d' | press cmd+t",
                   "google how to zoom in and zoom out": "google 'how to zoom in and zoom out'", "google how to turn off the wifi and turn it on again": "google 'how to turn off the wifi and turn it on again'",
                   "Open my mail and look for the mail from Anna.": "open https://mail.google.com | search the mail for 'from:(Anna)'", "Google J. K. Rowling. New tab.": "google 'j. k. rowling' | press cmd+t"}.items(): quick_as(want, said)
haiku("the pictures of it", "Google how to get to the zoo and show me the map.", "Google Lisbon and show me the pictures.")
at("Finder", "Downloads"); quick_as("rename it 'Plan B' | press cmd+shift+n", "Rename this to Plan B. New folder."); quick_as("rename it 'Plan B' | (Empty the trash)", "Rename this to Plan B. Empty the trash.")
at("TextEdit", "Letter"); quick_as("type 'best wishes from Tom and I' | press shift+enter | (See you soon)", "Write best wishes from Tom and I. New line. See you soon."); quick_as("type 'love, P' | dark mode", "Write love, P. Dark mode.")
for q in ("you look great in the picture", "we sat in the first row", "John F. Kennedy was here", "the U.S. Army is here"): quick_as(f"type {q!r}", f"write {q}")
# a search asked for in a new tab, before any browser is in front ("open Chrome and search for jazz in a new tab")
at("Finder", "Downloads"); step = sd.plan("search for jazz in a new tab")[-1]; at("Google Chrome", "Lisbon - Wikipedia"); went = []
was_tab, sd.tab_for, was_open, sd._open, was_load, sd.load_here = sd.tab_for, lambda *a, **k: "the tab in front", sd._open, lambda url, app=None: went.append("a new tab"), sd.load_here, lambda *a: went.append("the tab in front")
sd.run_step(step, sd.Run(), False); sd.run_step(sd.plan("search for jazz")[-1], sd.Run(), False); sd.tab_for, sd._open, sd.load_here = was_tab, was_open, was_load
check("a new tab stays a new tab", went == ["a new tab", "the tab in front"], went)

# ---- spoken: small words that may be the very end ("turn it on"), and what waits for more (2026-12-26, 22:52)
def said(text, hold=0.01):
    """What is handed over, and did it wait for more first?"""
    got = []; c = sd.Clauses(lambda clause, whole, first: got.append(clause)); c.HOLD = c.HOLD_CUT = hold; c.final(text); waits = bool(c.timer)
    if c.timer: c.timer.join(); time.sleep(0.002)
    return waits, got


for q in ("Turn off wifi and then turn it on", "Turn the wifi off and back on", "Turn wifi off for a second and then on", "Turn wifi off and bluetooth on", "Turn it on", "Turn it back on", "Turn the lights on", "Switch dark mode on",
          "Bluetooth on", "Is the wifi on", "Put some music on", "Keep the wifi on", "Zoom in", "Zoom in a bit", "Log in", "Sign me in", "Click on log in", "Fill it in", "What is this about", "What's this video about", "Where is he from",
          "What is this button for", "Who are you talking to", "What's going on", "Which one should I go with", "Which tab was I on", "Go back to the tab I was on", "Show me what I was working on", "Tell me what this is",
          "How old she is", "Look up how old the bridge is", "Leave it as it is", "What time it is", "Scroll to the top", "Call her", "Send it to her"):
    got = said(q + "."); check(f"spoken: {q!r} goes at once and whole", got == (False, [q]), got)
for q, left in {"Scroll down and": ["Scroll down"], "Scroll down to the": ["Scroll down"], "Open YouTube and then": ["Open YouTube"], "Close the tab and the": ["Close the tab"], "Click on the third": ["Click on the third"],
                "Send it to": ["Send it to"], "Send the file to": ["Send the file to"], "Send this to my": ["Send this to"], "Delete the file from": ["Delete the file from"], "Go on": ["Go on"], "Turn on": [], "Click on": [], "Rename it to": [],
                "What time is it in": ["What time is it in"], "Turn the volume up on": ["Turn the volume up on"], "Turn off the wifi and turn on": ["Turn off the wifi"], "Leave a comment on": ["Leave a comment on"],
                "What do you think about": ["What do you think about"], "Keep an eye on": ["Keep an eye on"], "Look up how far it is to": ["Look up how far it is to"]}.items():
    got = said(q); check(f"spoken: {q!r} waits for more", got == (True, left), got)
c = sd.Clauses(lambda clause, whole, first: went.append(clause)); went.clear(); c.HOLD = 5; c.final("Click on the third"); c.final("email"); check("... and goes on with it", went == ["Click on the third email"], went)
c = sd.Clauses(lambda clause, whole, first: went.append(clause)); went.clear(); c.HOLD = 5; c.final("Turn on"); c.final("bluetooth"); check("... “turn on” … “bluetooth”", went == ["Turn on bluetooth"], went)
# ---- "remember that …", spoken and typed (2026-12-28)
class Knows:
    """What it knows, without the window."""
    def __init__(self, *told): self.place = tempfile.TemporaryDirectory(prefix="skn", dir="/tmp"); self.notes = sd.WINDOW.MEMORY.Notes(Path(self.place.name) / "notes.json"); self.notes.sites = sd.SITES; [self.notes.keep(t, time.time() - 900) for t in told]
    def command(self, clause): what, which = self.notes.meant(clause, time.time()); return (f"{what} {which if isinstance(which, str) else which['text'] if which else ''}".strip(), lambda: "") if what else None
    def concerns(self, clause): return self.notes.concerns(clause)
    def browser(self, address): return self.notes.browser(address)
    def phrase(self, clause, first): return []
    def put_right(self, heard): return heard
    def names(self): return []
sd.NOTES = Knows("I like jazz")
for q, does in {"Remember that I like tea and quiet music.": ["keep I like tea and quiet music"], "Remember that I live in Pune and scroll down.": ["keep I live in Pune", "scroll down 5"], "Remember that I live in Pune. Then scroll down.": ["keep I live in Pune", "scroll down 5"],
                "Remember that when I say goodnight I mean lock the screen and mute the sound.": ["keep when I say goodnight I mean lock the screen and mute the sound"], "Forget that I like jazz.": ["drop I like jazz"], "What do you know about me?": ["tell"],
                "Remember this. My desk is upstairs.": ["keep My desk is upstairs"], "My boss is called Kim. Remember that.": ["keep My boss is called Kim"], "Type remember that I like tea": ["type 'remember that I like tea'"]}.items():
    got = [s.label for s in sd.plan(q) or []]; check(f"typed: {q}", got == does, got)
    if not q.startswith(("My boss", "Remember this")): got = [s.label for p in sd.spoken_parts(q) for s in (sd.plan(p.text) or [])]; check(f"spoken: {q}", got == does or q.startswith("Type"), got)
for q in ("Remember to buy milk", "Forget it", "Remember the milk", "Do you remember that I like jazz", "What do you know about my sister"): check(f"for Claude: {q}", sd.plan(q) is None, sd.plan(q))
sd.LAST["at"] = -1e9; got = said("Remember that"); check("spoken: “Remember that” waits for what", got[0], got)
c = sd.Clauses(lambda clause, whole, first: went.append(clause)); went.clear(); c.HOLD = 5; c.final("Remember that"); c.final("my desk is upstairs"); check("... and it is one sentence", went == ["Remember that my desk is upstairs"], went)
sd.LAST["at"] = time.monotonic(); got = said("Remember that"); check("... after an answer it means that one", got == (False, ["Remember that"]), got); sd.LAST["at"] = 0.0
sd.NOTES = Knows("Always open links in Firefox"); got = {q: [(s.label, s.browser) for s in sd.plan(q) or []] for q in ("open YouTube", "google tents", "open YouTube in Safari", "open Notes")}
check("the browser you named goes for quick commands", [v[0][1] if v else "" for v in got.values()] == ["Firefox", "Firefox", "Safari", None], got)
sd.NOTES = None
check("off and on again, as it was said", label("Turn off wifi and then turn it on") == label("turn the wifi off and then back on again") and "Haiku" not in label("Turn off wifi and then turn it on"), label("Turn off wifi and then turn it on"))

print(f"\n{ok} right, {fail} wrong")
import shutil; shutil.rmtree(sd.LIVE_DIR, ignore_errors=True)
sys.stdout.flush(); os._exit(1 if fail else 0)
