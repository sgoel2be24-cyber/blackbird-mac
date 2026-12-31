"""Everything blackbird says is a word or two, like its hello: what it says by
itself, why something did not work, and what Claude is told about its answers. Nothing is asked of Claude here."""
import importlib.util, re, shutil, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEMP = Path(tempfile.mkdtemp(prefix="skbr", dir="/tmp")); HOME = TEMP / "s"
shutil.copytree(ROOT, HOME, ignore=shutil.ignore_patterns("live", "whisper", "cohere", ".git", "*.log", "settings.json", "__pycache__", "*.bak-*"))
sys.argv = ["blackbird.py"]
spec = importlib.util.spec_from_file_location("blackbird", str(HOME / "blackbird.py"))
sd = importlib.util.module_from_spec(spec); spec.loader.exec_module(sd)
brief, ok, fail = sd.WINDOW.brief, 0, 0
source = "\n".join((HOME / f"blackbird{name}.py").read_text(encoding="utf-8") for name in ("", "-mac", "-memory", "-learn", "-window"))


def check(name, cond, more=""):
    global ok, fail
    ok += bool(cond); fail += (not cond)
    print(("✓ " if cond else "✗ ") + name + (f"   {more}" if more != "" and not cond else ""))


# ---- what it says by itself. The piece in front still stands in the program: a message that is worded anew is noticed here
for piece, long, short in [
    ("It's {datetime", "It's 4:10 PM.", "4:10 PM"), ("%A, %B", "It's Tuesday, December 29.", "Tuesday, December 29"), ("That's {sum_}.", "That's 391.", "391"), ("That's {sum_}.", "That's about 0.3333.", "About 0.3333"),
    ("Nothing can be divided by zero.", "Nothing can be divided by zero.", "Not possible"), (" percent, {state}", "82 percent, charging.", "82%, charging"), ("plugged in", "100 percent, plugged in.", "100%, plugged in"),
    ("on battery", "82 percent, on battery.", "82%"), ("about {int(left", "82 percent, on battery, about 5 hours 12 minutes left.", "82%, 5 h left"), ("minutes left", "9 percent, on battery, about 0 hours 40 minutes left.", "9%, 40 min left"),
    ("This Mac shows no battery.", "This Mac shows no battery.", "No battery"), ("Desktop {} of {}.", "Desktop 2 of 4.", "2 of 4"), ("Timer set for ", "Timer set for 5 minutes.", "5 minutes"),
    ("I'll remind you in ", "I'll remind you in 20 minutes.", "In 20 minutes"), ("I'll remind you at ", "I'll remind you at 5:00 PM.", "At 5:00 PM"), ("for the next 8 hours", "I'll remind you every 20 minutes, for the next 8 hours.", "Every 20 minutes"),
    (" left.\"", "3 minutes left.", "3 minutes left"), ("No timer is running.", "No timer is running.", "No timer"), ("No {name} is set.", "No reminder is set.", "No reminder"), ("The {name} is off.", "The timer is off.", "Timer off"),
    ("s are off.", "2 timers are off.", "2 timers off"), ("Reminder: {about}", "Reminder: call Anna.", "Call Anna"), ("Your timer is done: ", "Your timer is done: tea.", "Time's up: tea"), ("You asked me to remind you now.", "You asked me to remind you now.", "Reminder"),
    ("Copied a screenshot.", "Copied a screenshot.", "Copied"), ("Saved a screenshot on your Desktop.", "Saved a screenshot on your Desktop.", "Saved"), ("Choose the area; ", "Choose the area; it goes to your Desktop.", "Choose the area"),
    ("I'll remember: ", "I'll remember: My sister's name is Anna.", "Noted"), (" It was: ", "I'll remember: My sister's name is Anna. It was: My sister's name is Ann.", "Noted"),
    (" I won't remind you by myself, ", "I'll remember: The dentist is at 3 pm. I won't remind you by myself, unless you say “remind me”.", "Noted, no reminder"), ("I know that already.", "I know that already.", "I know"),
    ("Forgotten: ", "Forgotten: My sister's name is Anna.", "Forgotten"), ("That was forgotten already.", "That was forgotten already.", "Already forgotten"), ("I don't keep passwords, ", "I don't keep passwords, codes or card numbers. The Passwords app is the place for those.", "Not kept: no passwords"),
    ("That I don't keep: ", "That I don't keep: what you ask for I do at once. Before I spend money, or send or delete anything else, I ask.", "I do what you ask"), ("Remembering is switched off in Settings.", "Remembering is switched off in Settings.", "Memory is off"),
    ("Nothing yet. Say ", "Nothing yet. Say “remember that …” and I'll keep it.", "Nothing yet"), ("Nothing yet. I look ", "Nothing yet. I look once a day, while you're away. Say “learn now” and I do it at once.", "Nothing yet"),
    ("Nothing new. ", "Nothing new. I have to see a thing twice, a habit three times.", "Nothing new"), ("I couldn't ask Haiku just now. ", "I couldn't ask Haiku just now. Try again later.", "Try again later"),
    ("You told me:\\n", "You told me:\nMy sister's name is Anna.\nI like tea.", "My sister's name is Anna.\nI like tea."), ("I learned by myself:\\n", "You told me:\nI like tea.\nI learned by myself:\nPages open in Chrome.", "I like tea.\nPages open in Chrome."),
    ("I learned:\\n", "I learned:\nPages open in Chrome.\nIt stands in Saved, with Forget.", "Pages open in Chrome"), ("I didn't catch that. Say it once more?", "I didn't catch that. Say it once more?", "Once more?"),
    ("Shall I press {button}?", "Shall I press Send?", "Send?"), ("It is like that already.", "It is like that already.", "Already done"), ("There are only {len(ids)} desktops.", "There are only 3 desktops.", "Only 3 desktops"),
    ("There are only {len(found)} tabs.", "There are only 4 tabs.", "Only 4 tabs"), ("This is the last desktop on that side.", "This is the last desktop on that side.", "Last desktop"), ("No window of this app is minimized.", "No window of this app is minimized.", "None minimized"),
    ("No Finder window is open here.", "No Finder window is open here.", "No Finder window"), ("{name} is not running.", "Notes is not running.", "Notes isn't open"), (" is as it was before.", "Opacity is as it was before.", "Undone"), ("already.", "Bread is at the top already.", "Already done"),
    ("This display's brightness ", "This display's brightness cannot be changed from here.", "Can't change it"), ("macOS does not let me switch Bluetooth. ", "macOS does not let me switch Bluetooth. I opened its settings.", "Switch it here"),
    ("That would close blackbird itself. ", "That would close blackbird itself. Say exit to stop blackbird.", "Say “exit”"), ("I looked at {looked} places in the film", "I looked at 40 places in the film and did not find that.", "Not found"),
    ("I did not {", "I did not click Skip: it is covered.", "Didn't work"), ("I can do that while I listen: ", "I can do that while I listen: turn that on (fn twice), then say it again.", "Turn listening on first"),
    ("I can't click or type yet, ", sd.CANNOT, "Not allowed yet: press Fix"), ("Claude is signed out.", "Claude is signed out.", "Signed out"), ("Claude Code is signed out, ", "Claude Code is signed out, so only ⚡ instant commands work. Sign in with the button here, then carry on.", "Signed out"),
    ("Claude cannot be reached: ", "Claude cannot be reached: there is no internet connection. ⚡ instant commands still work; try this again in a moment.", "No internet"),
    ("Claude's limit is reached", "Claude's limit is reached until 5:30 PM.", "Limit until 5:30 PM"), ("Claude's limit is reached", "Claude's limit is reached.", "Limit reached"),
    ("I'm looking for the cause. ", "I'm looking for the cause. It takes some minutes, and I'll tell you.", "Repairing"), ("A repair is ready. ", "A repair is ready. It waits in History, under What went wrong.", "Repair ready"),
    ("This copy did not come from GitHub, so I can't repair it.", "This copy did not come from GitHub, so I can't repair it.", "Can't repair this copy"),
    ("Claude is not answering: it is too busy", "Claude is not answering: it is too busy at the moment. ⚡ instant commands still work; try this again in a moment.", "Claude is busy"),
    ("\"Claude is not answering.\"", "Claude is not answering. ⚡ instant commands still work; try this again in a moment.", "Claude isn't answering"), ("Not done either, say it again ", "Not done either, say it again when Claude answers: “open notes”", "Say it again later"),
]:
    check(f"{long.splitlines()[0][:60]!r}: {short.splitlines()[0]!r}", piece in source and brief(long) == short and brief(short) == short, (piece in source, brief(long), brief(short)))

# ---- why something did not work
for piece, long, short in [
    ("could not find {description!r} on screen", "could not find 'Save' on screen", "No “Save” here"), ("is no longer on screen", "'Save' is no longer on screen: a step before may have done that already", "It's gone"),
    ("is greyed out (disabled) right now", "'Save' is greyed out (disabled) right now", "“Save” is greyed out"), ("is covered by", "nothing was clicked: Save is covered by “Cookies”", "Something is in the way"),
    ("no tab here is called", "no tab here is called 'mail'", "No such tab"), ("there is no app called", "there is no app called 'Nots'", "No app “Nots”"), ("did not get the keyboard", "Notes did not get the keyboard, so nothing was typed or clicked", "Click the text first"),
    ("this Blender was opened ", "this Blender was opened without blackbird", "Quit Blender, ask again"), ("no window in front", "no window in front", "No window here"), ("Blender is not installed", "Blender is not installed", "Blender is not installed"),
    ("because you went to another app", sd.Haiku.PAUSED, "Paused: say “go on”"), ("you went to another app, so", "you went to another app, so the rest was not typed there", "Stopped: you switched apps"),
    ("stopped unexpectedly; it will restart", "Haiku stopped unexpectedly; it will restart on the next request.", "Ask again"), ("", "Haiku error: API Error: 529 Overloaded", "Claude is busy"), ("", "Haiku error: API Error: 400 something", "Ask again"),
    ("", "the page of the diagram is still loading here now and nothing at all could be drawn on it", "Didn't work"), ("", "the page is still loading, so nothing was drawn", "The page is still loading"), ("", "it is at 4 now, not at 5", "Didn't work"),
]:
    check(f"wrong: {long[:60]!r}: {short!r}", piece in source and brief(long, wrong=True) == short and brief(short, wrong=True) == short, (piece in source, brief(long, wrong=True), brief(short, wrong=True)))
check("every short form is short", all(len(s.split()) <= 5 for _, s in sd.WINDOW._BRIEF + sd.WINDOW._WRONG), [s for _, s in sd.WINDOW._BRIEF + sd.WINDOW._WRONG if len(s.split()) > 5])

# ---- what Claude says stays what it is
for long, short in [("Your name is Nora.", "Nora"), ("Your next meeting is at 5 PM.", "At 5 PM"), ("The answer is no.", "No"), ("Anna.", "Anna"), ("Beekeeping", "Beekeeping"), ("It's a page about bees.", "A page about bees"),
                    ("Your flight is late, and the gate has changed.", "Your flight is late, and the gate has changed"), ("Which Anna?", "Which Anna?"), ("Send it to Anna?", "Send it to Anna?"), ("At 5 p.m.", "At 5 p.m."), ("Dentist at 3.", "Dentist at 3"), ("Vitamin C.", "Vitamin C."),
                    ("It is late. Go home.", "It is late. Go home."), ("Bees dance. That shows the way.", "Bees dance. That shows the way."), ("Milk\nBread", "Milk\nBread"), ("", ""), (None, "")]:
    check(f"asked: {long!r}: {short!r}", brief(long, asked=True) == short, brief(long, asked=True))
check("told without being asked, it says what it is about", brief("The download is done.") == "The download is done", brief("The download is done."))
check("a question stays one, a statement never becomes one", all(sd.asks_you(q) and sd.asks_you(brief(q)) for q in ("I didn't catch that. Say it once more?", "Shall I press Send?", "Which one?")) and not sd.asks_you(brief("It is late.")))

# ---- what Claude is told
rule = next(line for line in sd.SYSTEM.splitlines() if line.startswith("- When you do reply:"))
check("Claude is told to answer in one to three words", "one to three words" in rule and "never a sentence around it" in rule, rule)
check("... what cannot be said that short: its main point, in a few words", "at most 8 words" in rule and "one main point" in rule, rule)
check("... longer only when the words themselves were asked for", "a joke, a translation" in rule, rule)
check("... with no greeting and no offer", "No greeting" in rule and "What would you like me to do?" in rule, rule)
check("what they ask for is their OK: no question before it", "Do what they ask for, without asking back" in sd.SYSTEM and "is their OK" in sd.SYSTEM and "what it is and what it costs" in sd.SYSTEM and sd.SYSTEM.count("always ask") == 1)
# ---- what is shown on the screen: at most a few words, however much Claude writes
for request, reply, good, did, want in [
    ("send an email to nora", "Nora Berg isn't in your contacts. What's the address: nora.berg@example.com?", True, True, "nora.berg@example.com?"),
    ("The address is nora", "The To field now has nora.berg@example.com and Gmail shows no contact with that address. Should I use that address, and what should the subject and message say?", True, True, "Subject and message?"),
    ("No, do it again", "Delete the To field and type it again as nora.berg@example.com?", True, True, "Delete To field?"), ("send that", "Which one do you mean: Nora Berg or Nora Lind?", True, True, "Nora Berg or Nora Lind?"),
    ("close it", "Do you want me to close the window without saving the changes?", True, True, "Close window without saving changes?"), ("send it", "Send the mail to Anna Berg, subject \"Friday\"?", True, True, "Send mail to Anna Berg?"),
    ("do that", "I'll need more to go on. Would you like me to open the page in Safari or in Chrome?", True, False, "Safari or Chrome?"), ("type this", "Type what exactly?", True, False, "Type what exactly?"),
    ("find the note", "I can't find the note: Notes won't come to the front, so I could not look for it.", True, True, "Can't find the note"), ("do it", "Something else came up over the page and I stopped there because it covers everything.", False, True, "Didn't work"),
    ("Why is the sky blue?", "The sky is blue because air molecules scatter the short blue waves of sunlight far more than the long red ones.", True, False, "Air molecules scatter the short blue waves…"),
    ("Why is the sky blue?", "Air scatters blue light most", True, False, "Air scatters blue light most"), ("Who wrote it?", "Dr. Tom Hale wrote it together with Dr. Mia Lind in March.", True, False, "Dr. Tom Hale wrote it together…"),
    ("What's the weather like?", "It's 12 degrees and cloudy in Berlin, with rain later this afternoon.", True, False, "12 degrees and cloudy in Berlin…"), ("Is it safe?", "It is safe if it was cooled the whole time and eaten the same day.", True, False, "Safe if it was cooled the whole time…"),
    ("Tell me a joke", "Why don't skeletons fight each other? They don't have the guts.", True, False, "Why don't skeletons fight each other? They don't have the guts."), ("close it", "This is not saved. Close it?", True, True, "Not saved. Close it?"), ("tidy up", "Delete the 3 files on the Desktop and empty the Trash?", True, True, "Delete 3 files on Desktop and empty Trash?"),
    ("open the mail from Sam and tell me what he wants", "He wants to meet on Friday.", True, True, "He wants to meet on Friday"), ("What's my name?", "Your name is Nora.", True, False, "Nora"), ("Hello", "Hello", True, False, "Hello"), ("open it", "", True, True, ""),
]:
    got = sd.WINDOW.least(reply, request, good, did); check(f"shown of {len(reply.split())} words: {want!r}", got == want, got)
import random
random.seed(5); pool = "the mail to Nora is now open and I typed what you said, but Gmail shows no contact with that address: should I use it or not because a window came up. What next? No. Dr. Hale 3.5 km (soon) – e.g. nora.berg@example.com".split()
long = [sd.WINDOW.least(" ".join(random.choices(pool, k=random.randint(5, 45))) + random.choice(".?!"), "open the mail", random.random() < .8, random.random() < .7) for _ in range(3000)]
check("whatever it writes: never more than eight words", max(len(x.split()) for x in long) <= 8, max(long, key=lambda x: len(x.split()))); check("... and never nothing", all(long))
check("a question of several answers has no Yes and No", sd.WINDOW._OPEN_QUESTION.match("What should the subject say?") and sd.WINDOW._OPEN_QUESTION.match("Nora Berg or Nora Lind?") and not sd.WINDOW._OPEN_QUESTION.match("Send it to Anna?"))

shutil.rmtree(TEMP, ignore_errors=True)
print(f"\n{ok} ok, {fail} wrong"); sys.stdout.flush()
import os; os._exit(bool(fail))
