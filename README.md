# blackbird

A Mac assistant you talk or type to, which works your apps for you. It's a free, local take on
OpenAI's Skydive (December 2026), and runs on Apple silicon Macs.

- **⚡ Instant commands:** "open youtube", "new tab", "type hello", "scroll down", "close tab".
  They run straight through macOS in about 0.05 s, with no AI involved.
- **🧠 Everything else** goes to Claude Sonnet 5.6 through Claude Code, signed in with your Claude
  plan (no API key). It drives the Mac through blackbird's own tools (`act`, `look`, `screenshot`,
  `watch`), served by this same file running as an MCP server. When your plan's limit for Sonnet is reached, Haiku 5.5
  takes over for a while. "Think harder" in the settings, switched off, uses Haiku always: it takes less of your plan.
- **🧭 It knows what you mean:** "search for headphones in that tab" stays in that tab, "okay, that's enough" ends what you
  dictate and isn't typed, "I can't hear it" turns the sound up. Buttons that are only an icon ("click the gear",
  "save it to my favourites") are found by their looks: Claude gets a picture with a number beside each.
- **🎨 Building in Blender, and code** go to Claude Opus 5.6, and nothing else does. In Blender it builds by
  hand: blackbird presses Blender's own keys and moves the mouse, adding shapes, cutting, extruding, rounding
  and colouring them, with no drawing script. Code goes into the editor in front, or a new file, in one go.
  Small things in Blender ("make the hat green", "render it", "close this window") are Sonnet's or instant.
  Opus has its own session, so nothing else gets slower. You don't choose: blackbird goes by your words and
  the window in front. If Opus hangs or your plan's limit is reached, Sonnet does it instead.
- **👁 Screen watcher:** a Swift helper follows Accessibility events and a 4 fps ScreenCaptureKit
  stream. Each request carries the screen to Claude, so it can act in its first turn, and
  "tell me when …" watches run in the background.
- **🎙 Voice:** [Cohere Transcribe 2 Nano](https://huggingface.co/CohereLabs/cohere-transcribe-2.0-nano) (Apache-2.0)
  runs on your Mac and reads each sentence the moment your voice stops, in about a tenth of a second. It is told the
  names on your screen, so it spells them as they stand there. OpenAI's Whisper (large-v3-turbo) steps in when it
  isn't installed or stops. Apple's on-device recognition shows the words
  while you speak and gives a second opinion. Nothing you say leaves the Mac as sound; what Claude has
  to do goes to it as text. Tapping fn twice works in any app: once to talk, again to stop, or hold
  the second tap while you talk.
- **🗣 Step by step:** you can talk in whole paragraphs. Each part starts about a second after you have said
  it, while you are still talking, and what you dictate appears as you speak. Scrolling, changing tabs or desktops and
  going to an app that is open start as you pause, about 0.3 seconds after your voice, and are taken back if you go on
  and mean something else.
- **🖍 A pen of its own:** it can write, circle and point at things on top of the screen ("put a label above
  his head", "show me some ideas on the screen", "clear it"), and draws whole diagrams into Excalidraw.
- **🪟 Out of the way:** Blackbird.app sits in the menu bar. While you talk and it works, a small animation
  floats in the corner of the screen: fine dots that move with your voice and dissolve when it is done.
  Clicks go through it, and it turns dark on something light. In the settings you choose **Veil, Drift or
  Dune**, one of six colors, the place and how strongly it moves with your voice, or switch it off. Nothing else is there. Only an answer
  to a question, a question to you or a problem comes up for a moment, in a few words next to the dots, in
  their color and with no box ("What's my name?": "Nora"). Say hello and it says "Hello" back. In the settings you can switch that
  off too, or have a small bar with your words and the current step. Tap the right ⇧ key twice for the window, and twice again to put it away: type
  there, and see each step, saved commands, history, watches and settings. It closes by itself as soon as
  blackbird does something on the screen. `blackbird` in Terminal still works as before.

## Files

| File | What it is |
|---|---|
| `blackbird.py` | Everything in Python: the command parser, desktop control, the Sonnet, Haiku and Opus sessions, the MCP server, voice, tests |
| `blackbird-mac.py` | Desktops, windows, tabs, menus, system controls, dragging and drawing with the mouse |
| `blackbird-page.py` | What a web page holds beyond its visible part: fields, buttons and links further down, and how they are reached |
| `blackbird-board.py` | Chess by voice: finds the board and its pieces in the picture and plays the move you say |
| `blackbird-ahead.py` | Does what can be taken back (scrolling, tabs, desktops, apps that are open) while you pause, and takes it back if you meant something else |
| `blackbird-hands.py` | Builds in Blender by hand: turns each step Opus writes into key presses and clicks, and checks that it worked |
| `blackbird-blender.py` | Runs inside Blender: tells the hands where things are and whether a step worked; also does the ready movements |
| `blackbird-window.py` | The Python side of the window: events as lines of JSON, saved commands, history, building Blackbird.app |
| `blackbird-app.swift` | Blackbird.app: the menu bar icon, the floating panel, the permissions |
| `blackbird-bar.swift` | The small bar and the floating animation. It only draws what Python tells it, and needs no permission |
| `blackbird-memory.py` | The history, which keeps everything, the search through it, what you told it to remember, and where you left off: what a new conversation with Claude is told first |
| `blackbird-notice.py` | Notices when blackbird got you wrong: you say it again, correct it, it could not do it, or it is slow each time. Keeps no words, only when |
| `blackbird-update.py` | Newer versions: looks for one, installs it on your click, puts the old one back when the new one does not run |
| `blackbird-check.py` | What holds blackbird back on this Mac: a missing speech model, an app macOS keeps from it, Haiku standing in for Sonnet |
| `blackbird-learn.py` | Learns small things once a day: names it hears wrong, short requests that are always done the same way, habits |
| `blackbird-repair.py` | Repairs itself: takes a request that went wrong, has Opus look for the cause in a copy, tries the repair there, and shows it with Install and Not now |
| `blackbird-pen.py`, `blackbird-pen.swift` | The pen: words, circles, arrows, lists and clock hands on top of the screen, and drawings for Excalidraw |
| `window/` | What the panel shows (plain HTML, CSS and JavaScript). Changes here need no new app |
| `settings.json`, `live/history.jsonl`, `live/notes.json`, `live/learned.json`, `live/noticed.json`, `live/repair/` | Your settings with the saved commands, what you asked, on which page or in which app you were then, what you told it to remember, what it learned by itself, which of it went wrong, and the repairs it made; not in git |
| `bin/blackbird` | Launcher (link it into your `PATH`) |
| `blackbird-watch.swift` | Screen watcher: Accessibility events plus the ScreenCaptureKit stream |
| `blackbird-listen.swift` (+ `.plist`) | The microphone: the voice detector, Whisper and Apple's speech recognition |
| `blackbird-echo.swift` | Takes what the Mac itself plays out of what the microphone hears, so that a video cannot tell blackbird what to do (part of `blackbird-listen`) |
| `blackbird-hear.cpp` | Cohere's speech model, in a program of its own that `blackbird-listen` starts |
| `blackbird-read.swift` | Reads the words in a picture, for apps that hide their buttons (Blender) |
| `whisper/` | Whisper's library and models, made by `blackbird --install-whisper`; not in git |
| `cohere/` | Cohere Transcribe's library and model, made by `blackbird --install-cohere`; not in git |
| `blackbird-keys.swift` | The shortcuts (fn tapped twice, or a usual one; right ⇧ twice for the window), and with `--agent`, the login helper |
| `blackbird-popup.command` | What the login helper opens when blackbird isn't running and Blackbird.app isn't installed |
| `words.txt` | Names speech recognition should expect; add your own |
| `tests/` | `test_*.py` are offline (no clicking or typing); `live_*.py` use the real screen; `try_ears.py` plays a recording into voice mode |

The Swift helpers are built automatically on first use (`swiftc`, from Xcode's command line tools).

## Setup

It needs macOS 26 or newer. It was made on an Apple chip; nobody has tried an Intel Mac. It takes about 3 GB, and Apple's command line tools another 1.3 GB.

1. Paste this into Terminal, all of it at once. It gets Apple's command line tools (press Install in the window that comes up)
   and this repository, and then runs `bin/setup`, which installs the rest (uv, Claude Code, localdive, Whisper,
   Cohere Transcribe, Apple's speech model) and builds Blackbird.app. At the end it asks you to sign in to Claude in the browser.

```bash
if [ "$(sw_vers -productVersion | cut -d. -f1)" -lt 26 ]; then
  echo "This Mac needs macOS 26 or newer first (free): System Settings > General > Software Update"
else
  xcode-select -p >/dev/null 2>&1 || xcode-select --install
  until [ -x "$(xcode-select -p 2>/dev/null)/usr/bin/git" ]; do sleep 5; done
  [ -d ~/.local/share/blackbird ] || git clone https://github.com/sgoel2be24-cyber/blackbird-mac ~/.local/share/blackbird
  ~/.local/share/blackbird/bin/setup
fi
```

2. On the Settings page of Blackbird, which opens by itself, allow Accessibility (since macOS 27.3: System & App Protection Override), Screen Recording and Microphone.
3. System Settings › Keyboard › “Press 🌐 key to” › Do Nothing. Then tap fn twice and talk.

Did this Mac have an older macOS before? Then its command line tools may be too old; setup says so, with the line that gets new ones.

If something went wrong, paste it again or run `~/.local/share/blackbird/bin/setup`: what is there stays.
`bin/setup --check` only says what is missing.

**Updates:** Blackbird looks on GitHub every six hours. When there is a newer version, the word **Update** appears at the top of its
window; one click installs it and starts Blackbird again. The new version first has to build and run on your Mac, otherwise you keep
the one you have. To look yourself: Settings › Version › Check, or `blackbird --update` in Terminal. Your settings, saved commands,
history and names are not touched, and each Mac has its own.

**Slower, or understanding less, than on another Mac?** Settings › This Mac says how it hears and thinks there, how long requests take, and
what is wrong, with a button that puts it right. `blackbird --check` in Terminal prints the same and more: numbers only, nothing you said.
blackbird needs no Ollama and no other model server.

### What setup does, step by step

1. Install [localdive](https://github.com/EschatiaLabs/localdive) (Apache-2.0) as a uv tool. blackbird
   uses its Python and its input backend, and runs as `~/.local/share/uv/tools/localdive/bin/python`.
   It was built against localdive 0.2.3, commit `73a2567`:
   `uv tool install --python 3.12 "localdive[all] @ git+https://github.com/EschatiaLabs/localdive@73a2567"`
2. Put this folder at `~/.local/share/blackbird` and link the launcher:
   `ln -s ~/.local/share/blackbird/bin/blackbird ~/.local/bin/blackbird`
3. Sign Claude Code in: `claude auth login`. Version 2.1.354 or newer is recommended for Opus 5.6
   (`claude update`).
4. In System Settings → Privacy & Security, allow **Terminal** under Accessibility, Screen &
   System Audio Recording, and Microphone.
5. For voice: `blackbird --install-speech` (Apple's speech model) and `blackbird --install-whisper`
   (about 600 MB and a minute of building; it needs `uv`, `git` and Xcode's command line tools).
   Then `blackbird --install-cohere` (about 500 MB and a few minutes of building): faster and more of it right.
   Without it, voice mode uses Whisper; without Whisper, Apple's recognition alone.
6. For the window: `blackbird --install-app`. It builds `~/Applications/Blackbird.app` and sets up the
   shortcut everywhere: fn tapped twice. Open the app and allow **Blackbird** in the same places as Terminal in step 4; its Settings
   page has a button for each. The app is signed only for this Mac, so macOS asks again whenever
   `blackbird-app.swift` changes, but not for changes in Python or in `window/`.
7. Without the window: `blackbird --install-hotkey` (fn twice opens blackbird in Terminal).
8. macOS does something of its own at each tap of fn: with two or more keyboard layouts it changes the
   layout, with one it opens the emoji picker. Turn that off: System Settings › Keyboard ›
   “Press 🌐 key to” › Do Nothing. Some dictation apps (Wispr Flow) use fn as well: change the key in one
   of the two. Another key for blackbird: `export BLACKBIRD_TALK_KEY=twice+right-shift` (or `ctrl+alt+v`) in
   `~/.zshrc`, then `blackbird --install-hotkey`; the window's texts go on saying fn.

## Use

```bash
open -a Blackbird         # the window. fn twice in any app: talk; right ⇧ twice: the window
blackbird                 # type requests in Terminal
blackbird --voice         # talk; fn twice turns listening on and off
blackbird --voice --no-cohere    # Whisper instead of Cohere's model
blackbird --voice --no-whisper   # Apple's recognition alone (saves about 0.8 GB of memory)
blackbird --dry-run       # show what each request would do, without doing it
blackbird --selftest haiku all   # six real tasks, timed
blackbird --selftest watch       # the screen watcher, timed
```

Logs, live screen state and the built helpers stay on your Mac (see `.gitignore`).

### What you can say

These run at once, without a model. Anything else goes to Claude, which can use the same commands.

| | For example |
|---|---|
| Desktops | "next desktop", "go to desktop 2", "new desktop", "move this window to the next desktop", "mission control", "show the desktop", "bring the windows back" |
| Windows | "put the window on the left", "maximize the window", "Safari on the left and Notes on the right", "minimize this window", "bring the window back" |
| Tabs | "new tab", "switch to the YouTube tab", "close the third tab", "close the other tabs", "close the last three tabs", "close all YouTube tabs", "reopen the closed tab", "refresh the page", "incognito window" |
| The browser | "zoom to 150 percent", "copy the link of this page", "find the word privacy on this page", "search my email for the invoice", "find the mail with the train tickets", "look up how tunnels are built in a new tab", "what's the weather in Delhi tomorrow", "directions to the airport" |
| Videos | "play lofi music on YouTube" starts the first video; with YouTube in front: "play the second video", "skip the ad", "play it at 1.5x speed", "skip 30 seconds", "go to 2:15", "turn on captions", "restart the video", "like this video" |
| Files | "rename this to March budget", "make a folder called Taxes and put this in it" (what is selected in the Finder) |
| Menus | the name of any command in the app's menus: "duplicate this tab", "new folder" |
| Apps and places | "open Chrome", "quit Calculator", "hide this app", "open downloads", "open wifi settings", "turn the wifi off and on again" |
| The Mac | "brightness 40", "dark mode", "volume up", "take a screenshot", "lock the screen", "what time is it", "battery", "what's 15 percent of 240" |
| Timers | "set a timer for 5 minutes", "remind me in 20 minutes to call Anna", "remind me at 6 to …" (up to 8 hours ahead), "remind me every 20 minutes to drink water", "set an alarm for 6:30", "wake me up in ten minutes", "how much time is left", "cancel the timer". They run inside blackbird: quit it, and they are gone |
| Text | "delete the last word", "new line", "save this", "find invoice on this page", "replace Monday with Tuesday", "make a new note", "send it" |
| Save questions | "save", "don't save", "cancel", "quit Blender without saving" |
| Claude | "open Claude desktop", "new Claude chat" |
| Games | "left", "down", "left" … one move for each word; "play it yourself", "faster", "as fast as you can", "stop" |
| On the screen | "write that on the screen in red", "make it way bigger", "clear the drawings" |
| Talk along | "draw what we talk about", "take notes while I talk": it goes on with each sentence until you say "stop drawing" |
| Hang up | "hang up", "stop listening": the same as tapping fn twice |
| Mouse | "click Send", "right click here", "drag the file to the folder", "drag Milk to the top of the list", "shift click the last photo" |
| Blender | "open Blender and draw a snowman with a red hat", "make the hat blue", "draw a flat picture of a sunset", "show it from the side", "render it" |
| Things you drew | "let it dance", "make him walk to the house", "let them fight", "do a headstand", "wave", "fly", "crush it", "put it back together", "faster", "one more", "stop", "play" |

Blender must be opened by blackbird (just say "open Blender"), because the drawing helper starts with it. If
Blender is already open without it, blackbird leaves that one alone and opens a second. "Save" and "render" only
add new files to the Desktop.

**Leave the mouse and keyboard alone while it builds**, because it is using them. Clicking another app pauses
it at once, and it stays away until you say "go on"; "stop" ends it. What was built so far stays, and every step can be undone with ⌘Z like your own.

What you drew can move: blackbird finds the arms, legs, head and wheels by itself, and about 30 movements are built
in, so they start in under 0.1 s without AI. "Stop" puts the figure back as it was drawn, "play" goes on.
These movements, "stop", "play", looking from another side, "render" and "save" are the only things not done by hand.
Everything else is built by Opus: the first shape comes after 1 to 2 seconds as a rule, a new part takes 2 to 6
seconds, a whole new thing 15 to 45. Small changes (a colour, a size) are Sonnet's and take 1 to 2.
"Type" writes your words as you said them; "write a poem" or "write a letter" lets Claude do the writing.

Quitting apps from a longer request, deleting, sending and emptying the trash still need your OK.

Things worth knowing when you talk:

- **Remember:** "remember that I live in Lisbon", "remember that when I say movie night I mean open YouTube and full screen", "remember
  that this is my usual playlist" (the page in front). "What do you know about me?" tells you all of it, "forget that I live in Lisbon"
  drops it. The list is in Saved. Passwords, codes and card numbers are never kept.
- **Learning:** once a day, while you are away and the Mac is plugged in, it looks for names it hears wrong, short requests that are
  always done the same way (from then on they are done at once) and habits. All of it stands in the same list, with Forget. "Learn now"
  does it at once, "what have you learned?" tells you.
- **Repairing itself:** History › What went wrong › Repair, or say "repair yourself". Opus gets the request that went wrong most (what you said,
  what was done, what you said then; no passwords, addresses, dictated text or names from the screen) and looks for the cause in a copy of
  blackbird. It writes a test for it, then the repair. Both run cut off from your Mac: no clicks, no network, no other files. All other tests
  must go as before, and your requests of the last two weeks must still be understood as before. Then one line says what is better, with
  **Install** and **Not now**. What is installed has **Take back**, and stays when a new version comes. It takes 5 to 15 minutes. With "Repair
  itself while I'm away" in Settings (off at first) it does this once a day by itself, plugged in and only while nobody uses the Mac.
- **Dictate:** say "type …", then keep talking. It clicks the text box itself when the window has just one. While a text for Claude or ChatGPT is still unsent, what you say next is added to it, also "make it …" and questions. In web forms it fills date and time fields part by part and checks them, and takes entries from drop-down lists directly. Fields further down the page are filled without scrolling first. The next sentences are typed too, until you give a
  command, ask something, or pause for 20 seconds.
- **Dictate whole sentences:** say "type what I say". Every sentence after that is typed, questions too, except
  a command it knows ("open Safari"). Nothing is sent until you say "send it". Say "stop typing" or "okay, that's enough" when
  you are done, or pause for a minute.
- **Pause mid-command:** "click on" … "Send" is one command. blackbird waits 8 seconds for the rest.
- **How long it waits:** a command it knows goes about 0.35 s after your voice stops, a request for
  Claude after about 1 s, so you can take a breath in the middle.
- **Short commands heard nearly right:** "Next time.", "News app.", "Close this time." said alone with a browser in front mean the tab. "Last time." and
  the like only within a minute after a tab was changed, and never while you dictate.
- **Misheard words:** Claude gets both hearings when Cohere's model (or Whisper) and Apple differ, and goes by what is on
  screen. It asks first if its guess would send, delete, buy or close something.
- **Names:** put the ones it should know in `words.txt`, one per line. Names on the screen are known
  by themselves.
- **A video playing out loud on this Mac** is taken out of what the microphone hears, and only you are listened to. macOS gives blackbird a copy of the sound for that (the permission for screen and system audio); nothing of it is kept. In the
  first seconds it still learns how the video sounds in your room: if you say just what the video is saying at that moment, say it again. A television or a phone in the room is not covered.
- **Further down a page:** "scroll to the reviews", or click a link or button by its name although it is not in view.
- **Chess:** with a board from lichess or chess.com in front, say the move: "knight to f6", "queen takes the knight", "e2 to e4".
- **Follow up:** "scroll down" … "a little more" … "again".
- **"stop"** ends what is running, and **"shut up"** only stops the talking.
- blackbird speaks questions, answers and problems. It doesn't read out "Opened a new tab".
- Without internet, or when your plan's limit is reached, blackbird says so at once ("No internet", "Limit until 5 PM") and doesn't ask Claude
  again until it makes sense. Instant commands keep working.
- If Claude doesn't answer within about 2 seconds, blackbird asks a second session as well and goes on with the first that answers. Instant
  commands keep working meanwhile. A slow upload (someone sending large files, a weak Wi-Fi) shows here first.

## Tests

```bash
PY=~/.local/share/uv/tools/localdive/bin/python
for t in watcher screen_rule talkkey speed minds mac in_the_way blender hands moves ears window bar steps pen dictation everyday context leak quiet phrases sooner repair box dates board page ahead echo; do $PY tests/test_$t.py & done; wait
```

`test_hands.py` opens a small Blender window of its own for about 10 seconds and builds in it with simulated keys;
`test_hands.py quick` leaves that out.

`tests/live_mac.py` tries tabs, windows, desktops, dragging and drawing on the real screen in its own Safari
window (about 30 seconds, hands off). `tests/live_save.py` tries the save questions in TextEdit and Blender, if
neither is open. `tests/live_tricky.py` gives blackbird seven tricky little tasks on a page of its own (a banner over the
button, a cookie notice while typing, drag and drop, ...), close to the ones an outside benchmark gave OpenAI's
Blackbird (about a minute; it stops when you bring another app to the front). `tests/live_window.py <Blackbird.app> <folder>` checks
that the window never takes blackbird's keys or clicks. `tests/live_video.py <folder>` speaks the tasks of OpenAI's launch
video to blackbird, from silent recordings and with stand-in pages in a Chrome of its own (some minutes); with `--hidden <folder>` it does so without a window, also while the screen is locked. Run them in Terminal, which has the permissions.
