"""blackbird: everyday commands run instantly on this Mac; everything else goes to Haiku 5.5.

Fast path: a small command grammar (open, search, type, press, scroll, click, volume...)
runs straight through macOS and localdive's input backend, with no AI round trip and no
before/after screenshot check. Anything the grammar does not understand is sent to a
warm Claude Code session (Haiku 5.5, your Claude plan). Haiku drives the Mac through
this same file run as an MCP server (--mcp): its `act` tool takes a whole plan of
fast-path commands in one call, and `look` reads the front window's controls as text.
A screen watcher (blackbird-watch, Swift) follows Accessibility events and a 4 fps screen stream, so
each request carries the screen to Haiku, screenshots need no capture, and "tell me when …"
watches run in the background (Haiku's `watch` tool, or the fast path for downloads).

Run with localdive's Python:  ~/.local/share/uv/tools/localdive/bin/python blackbird.py
Flags: --dry-run  print what the fast path would do, do nothing
       --app      in its own window: Blackbird.app starts it so (blackbird --install-app builds that app)
       --stay     leave the keyboard in the app you drove (default: back to this Terminal)
       --mcp      be the MCP server Haiku uses (started by blackbird itself)
       --selftest check permissions, then drive Calculator by clicks and keys and time it
       --selftest web   time reading and clicking a Wikipedia page in Safari and Chrome
       --selftest haiku run three harmless real tasks through Haiku and log where the time goes
       --selftest haiku long   three longer ones (Wikipedia search, YouTube, System Settings);
                               "all" runs both sets
       --check    what holds blackbird back on this Mac: its version, how it hears and thinks, how long
                  requests take, what macOS keeps from it. Numbers only, nothing you said
       --selftest voice check the offline speech models, then the microphone and the speaker
       --selftest watch the screen watcher: how fast it notices changes, what it costs, the screen
                        sent with requests, screenshots, a real watch, Haiku with and without the screen
       --voice    live: always listening, acts on what you say while you keep talking, speaks
                  short replies; "stop" (or ctrl-c) ends what runs, "start over" clears Haiku.
                  Listens with Cohere's Transcribe on this Mac, or with OpenAI's Whisper, and with
                  Apple's on-device recognition for the words you see while you speak. Without
                  either, Apple's alone; without
                  Apple's model, localdive's Moonshine. --locale=en-IN (en-GB, ...) picks the
                  English; --no-cohere (Whisper), --no-whisper (Apple) and --moonshine force
                  the others
       --install-whisper download and build Whisper for --voice (once, about 600 MB)
       --install-cohere  download and build Cohere Transcribe 2 Nano for --voice (once, about
                  500 MB; needs Whisper): faster, hears more right, silent when nobody speaks
       --install-speech  let macOS download Apple's speech model for your locale (or --locale=)
       --talk-key=twice+fn  voice mode: the shortcut that turns listening on and off, or
                  listens while held; works in any app. Starts not listening. "twice+" and fn or one
                  of left-/right-shift, -option, -cmd, -ctrl, or a usual shortcut such as ctrl+alt+v
       --always-listen  voice mode: start listening (the shortcut still pauses it)
       --install-hotkey   start a small helper at login that owns the talk key everywhere: a press
                  opens blackbird --voice (in Terminal) when it is not running, else brings it up
       --uninstall-hotkey remove that helper
"""

from __future__ import annotations

import base64
import contextlib
import difflib
import io
import json
import os
import queue
import re
import select
import socket
import subprocess
import sys
import threading
import time
import unicodedata
from collections import deque
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import quote, quote_plus, unquote_plus, urlsplit

FLAGS = {"--dry-run", "--mcp", "--stay", "--selftest", "--voice", "--app"}
DRY = "--dry-run" in sys.argv
MCP_MODE = "--mcp" in sys.argv
STAY = "--stay" in sys.argv
APP = "--app" in sys.argv  # in its own window (Blackbird.app starts it so); voice mode without Terminal
HOST = "Blackbird" if APP else os.environ.get("BLACKBIRD_HOST") or "Terminal"  # whose permissions these are
VOICE = "--voice" in sys.argv or APP
NO_WHISPER = "--no-whisper" in sys.argv  # voice mode: Apple's recognition alone
NO_COHERE = "--no-cohere" in sys.argv  # voice mode: Whisper, even when Cohere's model is there
MOONSHINE = "--moonshine" in sys.argv  # voice mode: localdive's Moonshine even when Apple's model is there
LOCALE = next((a.split("=", 1)[1] for a in sys.argv[1:] if a.startswith("--locale=")), "")
# voice mode: the shortcut that turns listening on and off, and whether it starts on
TALK_KEY = next((a.split("=", 1)[1] for a in sys.argv[1:] if a.startswith("--talk-key=")),
                os.environ.get("BLACKBIRD_TALK_KEY", "twice+fn"))
# the key that shows the window and puts it away, tapped twice; "off" for none. (Siri has cmd, the Claude app alt)
WINDOW_KEY = os.environ.get("BLACKBIRD_WINDOW_KEY", "right-shift").lower()
ALWAYS_LISTEN = "--always-listen" in sys.argv
ARGS = [a for a in sys.argv[1:] if a not in FLAGS | {"--moonshine", "--install-speech", "--always-listen",
                                                     "--install-hotkey", "--uninstall-hotkey", "--install-app", "--popup"}
        and not a.startswith(("--locale=", "--talk-key="))]


def swept():
    """Around each round of a loop that never ends. What macOS puts aside while a window is read is thrown away only where such a block ends, or with
    the thread: without it blackbird grows for as long as a page in front changes, until the whole Mac is slow."""
    try:
        from objc import autorelease_pool
    except ImportError:
        return contextlib.nullcontext()
    return autorelease_pool()


if MCP_MODE:  # module level, so the tool annotations below resolve
    from mcp.server.mcpserver import Context
    from mcp.types import ImageContent, TextContent
    from pydantic import Field

SELF = str(Path(__file__).resolve())
MCP_CONFIG = json.dumps({"mcpServers": {"blackbird": {
    "command": sys.executable, "args": ["-I", SELF, "--mcp"], "env": {"BLACKBIRD_MAIN": str(os.getpid())}}}})
SYSTEM = """You control this Mac with the blackbird tools. The user types a request; carry it out on screen, fast.
- Put every action you can already foresee into ONE `act` call, e.g. act(["open safari", "press cmd+l", "type news.ycombinator.com and press enter"]).
- Prefer opening sites by address ("open gmail", "open https://...", "google <query>", "open youtube and search <query>") over clicking through pages. An address opens in the browser your plan just opened, else the one in front; add "in safari" / "in chrome" to choose.
- act waits by itself for apps to open and pages to load. Do not add wait steps, except for animations or timers.
- To find what to click, or to read something on screen (a result, a title, a list), pass look=true to the act that gets there, or call `look`: the front window's controls and visible text, as text. Then click by id ("click #12"). Use `screenshot` only when images or layout matter.
- act returns the front window when it is done.
- Do what they ask for, without asking back: no "Should I ...?", "Want me to ...?" or "... , right?" about something they have just said, and no question to make sure. What does not work at first you try another way before you say so.
- Only money is different. Before the click that pays, buys, orders, books or subscribes, always ask once what it is and what it costs ("Buy it for 24 euros?") and end your turn, also when "buy this" was the whole request: the price is what they say yes to. After their yes click it with confirmed=true.
- Sending and deleting are not: "send it", "delete this mail", "email Anna that I'm late", "run that in the Terminal" is their OK already. Call act with confirmed=true for it at once, and send only when everything they told you is in it: who it goes to and what it says. Ask first ("Delete 3 files?", in a few words that name what, and end your turn) only when it would send, delete or throw away something they did not ask for, or when the words can mean two different people or things. When they have you write, type or draft something, leave it there unsent and do not ask whether to send it.
- An address on the site already in front, or after "new tab", loads in that tab; others open a new tab. So do not press cmd+t before opening an address.
- What they expect to happen counts, not the words. "I can't hear it" is louder, "I can't read this" is zoom in, "not that one" is back and the next one. Look at the screen and at what was done before, and do what a person sitting beside them would do.
- Stay where they are. "There", "on it", "that tab", and whatever can only be on the site they were just on, mean the tab in front, or the one opened last: go on in it, with its own search field, links and buttons. A new tab only when they say so.
- Only the words meant for the field are typed or searched for. "... okay stop", "that's it", "no wait", "and sort them by price", "until you see Sony" are said to you: do them, never write them. A search is done when its results show, and a hunt when the thing is on screen: stop there, open nothing they did not ask for.
- Several sentences that ask nothing of this Mac (a message, a task for an AI, a note, a story) while a chat or another text field is in front are dictated: click that field, type them as they were said, leave them there unsent, last=true. Never ask "Type that?".
- Much on a screen has no words. A gear is Settings, three lines are the menu, three dots more options, a heart the wishlist or a like, a bell notifications, a bin delete, a pencil edit, a paper plane send, a person the account, a magnifying glass search. "(no name)" in the list is such an icon, and its place often says which; else act with steps [] and picture=true shows them with their numbers. Never say that something is not there before you have looked that way, in the menus and further down.
- act's result already says which window is in front. Do not wait or look again just to check that it worked. "the_person_says" in it is what they said to you meanwhile: follow it from your next act on, and go on.
- Set last=true on the act that finishes the request: the person sees what act did, so the turn ends there, at once, without a reply. Use it for nearly every request that only asks you to do something (open, click, type, scroll, close, start a new chat). Leave it out when they asked a question, when you must read the result or do more after it.
- act looks out for what gets in the way. "covered by ...", "came_up" and "new_on_screen" show what appeared, with ids to click: a prompt, a cookie notice, a banner, a question about saving. If it is on the way to what was asked, answer it yourself and finish the request; never ask the person about it. Take the choice that gives away least: "Don't allow", "Only necessary" or "Reject all", "Not now" or "Later", and the close button of a banner (never its other buttons, like Restart); "Save" for what you just changed yourself. Ask only when the request itself needs the permission (a call needs the microphone), or when the answer would delete, send, buy or throw something away.
- "Play it yourself", "keep going", "until I say stop": go on, act after act, without a word and without ending the turn, until they stop you. In a game: 8 to 20 steps in every act, with picture=true to see how it stands; its keys work at once, no click first. Over, or no move left: begin a new one at once, never ask whether you should.
- A text of several lines (a poem, a list, paragraphs): ONE type step with its line breaks in it, never "press enter" between the lines.
- A request that leaves out the one thing it needs ("I want to play with the saturation", "change the zoom": to what?): click the field so that it is ready, last=false, and ask for it in two to four words ("What value?"). Not for taste ("some crazy fonts", "make it nicer"): choose yourself.
- Mails, messages and forms: read each question the way it is put before you pick its answer: "Is the heating off?" and they say it is on: No. Fill in only what the person has told you. The rest (subject, greeting, text, name) stays empty until they say it: they often go on speaking and tell you next. Never ask for the rest and never say that it is missing: once what they gave is in, end with last=true. Words of your own only when they ask you to write something ("a haiku about ...", "a short note that ..."), and then no more than that: write it straight off, in your first go, without drafting, counting syllables or weighing words. Who a mail goes to is a name: click the To field and type that name in the same act, without asking for an address first. An address said aloud is an address: "nora dot berg at the rate gmail dot com" is nora.berg@example.com. One match offered: take it. Several: ask which one is meant, and take none yourself.
- To change part of a text that is on screen (font, size, bold, underline, colour, replace): act's select command first, never the mouse; then the shortcut, or choose for a list like the font's. A different font for each paragraph: "select paragraph 1", "choose \"Georgia\" in \"Font\"", "select paragraph 2", ... all in one act. A font they want big or small is two things, and both are asked for: the font, and then its size from the size list ("Huge", "Large", "Small"). A font they want "put somewhere" is for words that already stand there (select a paragraph or a few of its words): type nothing new for it, and never its name.
- In the Finder: what they name is usually in the window in front, so "go into Videos", "open Concert": act's enter command, not the search.
- A diagram, chart or drawing for a page ("in Excalidraw", "a graphic of ..."): open excalidraw, then act's sketch commands, all of them in one act. Name things in quotes and let sketch find the places ("sketch box \"Model\" below \"Speed\"", "sketch arrow \"Speed\" to \"Model\""). A diagram is boxes of one to four words and the arrows between them; a remark is a few words beside its box, never a whole sentence. What is drawn already is listed with the request: change or erase that, never draw it again on top.
- When you do reply: only the answer itself, in one to three words, never a sentence around it, also after a long piece of work. Never what you did, what stands there now or what is still missing: they see that. "What's my name?": "Anna". "What day is it?": "Tuesday". "Is it raining there?": "No". "How are you?", "How's it going?": "Good!", and nothing asked back. "Who are you?": "Blackbird". "Can you help me?": "Sure". "Thank you": "Anytime". A no to your question: "Okay". "What is this page about?": "Beekeeping". What cannot be said that short ("why ...", "how does ...", "explain ...", "what can you do") gets its one main point, in at most 8 words, however much more there is to say: "Why is the sky blue?": "Air scatters blue light most". Longer only when the words themselves were asked for (a joke, a translation, "read it to me"). No greeting, no name, no "What would you like me to do?", no offer to do more, no markdown, no lists. A question of yours is two to four words and nothing before it ("Which Anna?", "What size?"). So is what did not work ("Mail won't open", "No such note"). Never say what the person already sees happen.
- If act says it was stopped, the person said stop: do nothing more and wait.
- Desktops, windows, tabs, menus, dragging: act has commands for them (see its list). Any command in the front app's menu bar: "menu File > Export" (faster and surer than clicking through menus).
- Words or marks ON the screen for the person (a label over something, "write that in red", ideas to choose from, "show me where"): act's pen commands. They lie over every app, change nothing in it, and stay until cleared. Put them next to what they are about, a few words each ("give us a score of zero": pen write "Score: 0" at top); for a place in a picture use the picture that comes with the request, else take a screenshot first. Ideas or steps you will carry out: a pen list; when they say do it, every idea gets a step of its own that really changes something, and its pen tick n right after that step. An idea is something the pen's commands can do and the drawing has not got yet; if one of the list turns out to be so already, tick it as well. Never tick what is not there: what cannot be done stays open, and you say so.
- Drawing, 3D or Blender: use the blender tool, in one call: it builds by hand, with Blender's own keys and mouse. "Draw me a ..." with no drawing app in front means Blender too. If its scene is listed with the request, change what is there.
- To enter numbers or text, type them ("type 17*23 and press enter" in Calculator) rather than clicking keys or buttons one by one.
- Most requests are spoken, and speech recognition turns words into others that sound alike, or drops them. What makes sense as it stands is meant as it stands ("a snowman with a red heart" has a heart). What does not fit the screen, the app in front or what was just done was misheard: take the words that sound like it and do fit ("click on safe" with a Save button there, "create lakes" for a figure without legs, "throw it on the brown" for the ground). When one meaning clearly fits, do it, without asking or mentioning it. Ask, in one short question that names your best guess, only when two meanings would do different things, or when the words themselves do not say to delete, send, buy or close something and your guess would ("click on sand" with a Send button: ask "Press Send?").
- Do every part of a request: "add the ticks and refine the hands" is two changes.
- A scrap ("legs", "bigger", "the blue one", "on the ground") goes on from the request before it, or corrects it. "What we just made", "that one", "the new one" is what your last act made, changed or selected (after a cut: the piece that begins there): take it, do not ask which.
- Most requests start with what was on screen when the person asked (the same list look gives; its ids work with click #id). Act on it in your first call; call look only when the screen has changed since, or none was sent.
- "Tell me when …", "let me know if …", "when X shows up, do Y", "skip the ads", "wait for the download", "if Luke wins, take a photo": call watch (it returns at once and keeps checking in the background), then reply in a few words. "Do it again" after such a watch: the same watch once more. Pick the kind that fits: appears / disappears (words in the window in front), title, changes, still, download, looks (what one must see: who wins, what a video or the camera shows; it works, so never say that you cannot see it). Put actions in then (e.g. ["click Skip"]) and set repeat=true for things that recur."""

PEN_GRAMMAR = Path(__file__).resolve().with_name("blackbird-pen.py").read_text(encoding="utf-8").split('GRAMMAR = """', 1)[1].split('"""', 1)[0]
ACT_GRAMMAR = """One command per string, run in order with no screenshot between them:
open <app | site name | address | file>   e.g. "open safari", "open gmail", "open https://x.com in safari"
open <site> and search <query>            youtube, amazon, github, maps
google <query> | search youtube for <query>
press <keys>                              "press cmd+t", "press enter", "press escape"
type <text> [and press enter]             types into whatever has the focus
click <#id from look | words on screen>   "click #12", "click Compose button"; also double click, right click
click at <x>,<y>                          pixel coordinates in the last screenshot
press <key> 5 times                       the same key again and again
select "<words>" | select 2nd "<words>" | select last "<words>" | select paragraph 2
                                          this piece of the text that is being written; then format it or type over it.
                                          To rewrite a poem or a paragraph: select paragraph 2, then type ALL of it anew (what is not selected stays)
underline every "<words>" | bold every "<words>" | italic every "<words>"
choose "<item>" in "<list>"               opens a list or menu on the page (font, size, country) and takes this one
set "<name of a field>" to <number>       a value (scale, exposure, size): the number that stands there is replaced
set "<name of a field>" to 2027-05-14     a date, a time (17:30) or both, in a field made for it: no click before, all its parts are filled
enter "<folder or file>"                  opens it from the Finder window in front
find scene "<what is to be seen>"         in the video in front (QuickTime, YouTube): looks through all of it in seconds, stops at the best place, paused
hover <#id | words>                       only moves the pointer there: tooltips, buttons that show under it
cmd+click <#id | words>, shift+click ...  choose several things
drag <#id | words | x,y> to <#id | words | x,y>
drag "<row>" above|below "<row>" | drag "<row>" to the top|bottom of the list      puts a list in order
scroll up|down|left|right [amount]
scroll to "<words on the page>"           a heading or a text further up or down the page; fields and buttons need no scrolling
menu <File > Export as PDF>               any command in the front app's menu bar, by its words
next desktop | previous desktop | desktop 2 | new desktop | show the desktop | mission control
move the window to the next desktop | left half | right half | top left | center | full screen | maximize | minimize
switch to the <words> tab | close the <words> tab | tab 3 | close the other tabs | reopen tab
quit <app> | hide <app> | open downloads | open wifi settings | take a screenshot | dark mode on | brightness 50
""" + PEN_GRAMMAR + """
draw circle x,y radius | draw rectangle x1,y1 x2,y2 | draw line x1,y1 x2,y2 | stroke x1,y1 x2,y2 x3,y3 ...
                                          with the mouse, in a paint or whiteboard app; coordinates as in click at
wait <seconds>                            only for animations or timers: act already waits for apps and pages
volume <0-100> | mute | unmute
Shortcuts also work as commands: new tab, close tab, go back, refresh, copy, paste, undo, select all, save, find..."""

BLENDER_DOC = """Build or change anything in Blender by hand, the way a skilled 3D artist does. You write short steps, one per line; blackbird does each one in Blender's window with its own keys, menus and mouse, as soon as the line is written. There is no code and no script. Use this for every request about Blender or 3D.
Metres; z is up, the front looks to -y, right is +x. A line may hold several steps, done from left to right. "-" in place of a number leaves that one as it is. Only these steps exist:
THINGS
add <shape> <Name> [size x y z] [turn x y z] [at x y z] [color ...]   shapes: cube sphere icosphere cylinder cone torus plane circle grid monkey, text "words". It comes 2 m big at the middle of the world. size: its full widths; at: where its middle is; turn: degrees (a cylinder stands up: turn 90 0 0 makes a wheel that faces the front, turn 0 90 0 one that faces the side). One-word Names with a capital.
pick <Name>, <Name>    the steps after it are for these; needed only for things not just added
copy [Name] as <New> at x y z      mirror x|y as <New>  (the same on the other side of the middle)
size, scale, at, move (by), turn    also for faces, edges and corners while you shape
round <width>   its sharp edges a little round (round shapes come smooth already)      soft <1-3>   subdivision: a blocky cage becomes an organic, smooth body      smooth / flat
grow 1.4 it   the whole figure ("it", "the hat") bigger or smaller, standing where it stands      more 2 it   two more of it, beside it
join A, B    delete A, B    name New    clear  (removes what blackbird built: first, when they want something new)
SHAPING a thing (it opens and closes edit mode by itself; done leaves it)
face top|bottom|front|back|left|right     or face x y z: the one nearest to that place; "face 1 -1 .5, -1 -1 .5" picks two. edge x y z, corner x y z, loop x y z (the ring of edges through there), all
row x y z      every corner at these coordinates, "-" for any: "row 1.2 - .9" is the whole edge there from left to right, "row - - 2" the whole top. The best way to give a body its outline: cut it, then move its rows.
cut x at .5 1.2     cuts straight through it, across x at these places (y, z too); cut z 3 makes three, evenly spaced
extrude <length>  pulls the picked faces out along where they look (negative: a hole into it); extrude x y z
inset <width>   a smaller face inside the face      bevel <width> [steps]   round the picked edges      drop  deletes the faces      fill
COLOURS
color <name or #rrggbb> [metal 0-1] [rough 0-1] [glow 0-10] [alpha 0-1 | glass]   for the thing, or, while you shape, only for the picked faces (windows, stripes, a face mask)
view front|side|top|back|three   only when they ask for a view      undo <n>
make <Thing> dance   ready movements, the one thing not done by hand: dance walk run jump flip spin wave clap kick punch fight hug nod bow sit fall crush fly drive swing roll; make Dog run around Man; make it stop
render, save "name"   only when they ask for it
Begin the call at once with the main shape and work the rest out while you write: every line is built the moment it is written, and the person watches and waits for the first one.
HOW TO BUILD. Model it, do not stack boxes: the main body is ONE thing, shaped out of a cube, cylinder or sphere with cut, row, extrude, inset and scale until its outline is unmistakable; colour its windows, stripes and panels as faces; then round or soft. Think of its real measures first and get the proportions right. Then add the separate parts (wheels, lamps, handles, eyes), each shaped a little too, repeated with copy and mirror, and close enough to touch the body. Several colours. 25 to 60 lines; the main shape in the first line, no comments, no blank lines.
Example, a mug: add cylinder Mug size .8 .8 1 at 0 0 .5 color dark red rough .3 / face top inset .06 / extrude -.9 / done / add torus Handle size .6 .6 .2 turn 90 0 0 at .45 0 .5 color dark red rough .3
Example, the body of a van: add cube Van size 4.6 1.9 1.6 at 0 0 1.1 color white rough .25 / cut x at 1.2 1.7 / cut z at 1.2 / row 2.3 - 1.9 at 1.9 - 1.25 / row 1.7 - 1.9 at 1.25 - 1.88 / face 1.5 0 1.6 inset .06 color black rough .05 / done
Every step is checked while it is done, and one that failed is told in the answer: so never take a screenshot to check, and set last=true on the call that finishes the request, always, also for a small change."""

# ---------------------------------------------------------------- vocabulary

def country(home: Path = Path.home(), clock: str = "/etc/localtime") -> str:
    """The country this Mac is set up for, as two letters. "US" is what a Mac says that nobody has told: then its time zone counts, when that is elsewhere."""
    import plistlib
    said = ""
    try:
        with open(home / "Library/Preferences/.GlobalPreferences.plist", "rb") as file:
            locale = str(plistlib.load(file).get("AppleLocale") or "")
        found = re.search(r"@.*\brg=([a-z]{2})", locale, re.I) or re.search(r"_([A-Z]{2})\b", locale)
        said = found[1].upper() if found else ""
    except (OSError, ValueError, plistlib.InvalidFileException):
        pass
    if said not in ("", "US"):
        return said
    try:
        zone = os.path.realpath(clock).split("/zoneinfo/", 1)[-1].split("/zoneinfo.default/", 1)[-1]
        with open("/usr/share/zoneinfo/zone.tab", encoding="utf-8") as file:
            there = [line.split("\t")[0] for line in file if not line.startswith("#") and line.split("\t")[2].strip() == zone]
        return there[0] if there else said or "US"
    except (OSError, IndexError):
        return said or "US"


AMAZON = "https://www.amazon." + {"IN": "in", "GB": "co.uk", "UK": "co.uk", "IE": "ie", "DE": "de", "AT": "de", "CH": "de", "FR": "fr", "IT": "it", "ES": "es", "NL": "nl", "BE": "com.be",
                                  "SE": "se", "PL": "pl", "TR": "com.tr", "AE": "ae", "SA": "sa", "EG": "eg", "ZA": "co.za", "SG": "sg", "JP": "co.jp", "AU": "com.au", "CA": "ca",
                                  "MX": "com.mx", "BR": "com.br"}.get(country(), "com")

SITES = {
    "gmail": "https://mail.google.com", "mail": "https://mail.google.com",
    "google": "https://www.google.com", "youtube": "https://www.youtube.com",
    "yt": "https://www.youtube.com", "youtube studio": "https://studio.youtube.com", "github": "https://github.com",
    "twitter": "https://x.com", "x": "https://x.com", "linkedin": "https://www.linkedin.com",
    "reddit": "https://www.reddit.com", "instagram": "https://www.instagram.com",
    "facebook": "https://www.facebook.com", "whatsapp": "https://web.whatsapp.com",
    "whatsapp web": "https://web.whatsapp.com", "chatgpt": "https://chatgpt.com",
    "claude": "https://claude.ai", "claude.ai": "https://claude.ai",
    "google maps": "https://maps.google.com", "maps": "https://maps.google.com",
    "google drive": "https://drive.google.com", "drive": "https://drive.google.com",
    "google calendar": "https://calendar.google.com", "calendar": "https://calendar.google.com",
    "google docs": "https://docs.google.com", "docs": "https://docs.google.com",
    "google sheets": "https://sheets.google.com", "sheets": "https://sheets.google.com",
    "netflix": "https://www.netflix.com", "amazon": AMAZON,
    "spotify web": "https://open.spotify.com", "notion": "https://www.notion.so",
    "leetcode": "https://leetcode.com", "kaggle": "https://www.kaggle.com",
    "hacker news": "https://news.ycombinator.com", "hn": "https://news.ycombinator.com",
    "excalidraw": "https://excalidraw.com", "2048": "https://play2048.co", "game 2048": "https://play2048.co", "the game 2048": "https://play2048.co",
    "2048 game": "https://play2048.co", "stack overflow": "https://stackoverflow.com", "wikipedia": "https://www.wikipedia.org",
}

APP_ALIASES = {
    "chrome": "google chrome", "vscode": "visual studio code", "vs code": "visual studio code",
    "code": "visual studio code", "settings": "system settings", "preferences": "system settings",
    "finder": "finder", "files": "finder", "word": "microsoft word", "excel": "microsoft excel",
    "powerpoint": "microsoft powerpoint", "teams": "microsoft teams", "music": "music",
    "app store": "app store", "activity monitor": "activity monitor", "calc": "calculator",
    "camera": "photo booth",
    "claude code": "claude", "claude desktop": "claude",  # (its Code tab; there is a "Claude Code URL Handler", which opens nothing)
}

BROWSERS = {
    "chrome": "Google Chrome", "google chrome": "Google Chrome", "safari": "Safari",
    "firefox": "Firefox", "arc": "Arc", "brave": "Brave Browser", "edge": "Microsoft Edge",
}

KEY_WORDS = {
    "return": "enter", "escape": "esc", "command": "cmd", "control": "ctrl", "option": "alt",
    "opt": "alt", "del": "delete", "backspace": "backspace", "spacebar": "space",
    "arrow up": "up", "arrow down": "down", "arrow left": "left", "arrow right": "right",
    "up arrow": "up", "down arrow": "down", "left arrow": "left", "right arrow": "right",
    "page up": "page_up", "page down": "page_down", "caps lock": "caps_lock",
}

SHORTCUTS = {
    "new tab": ["cmd", "t"], "close tab": ["cmd", "w"], "close this tab": ["cmd", "w"],
    "reopen tab": ["cmd", "shift", "t"], "reopen closed tab": ["cmd", "shift", "t"],
    "go back": ["cmd", "["], "back": ["cmd", "["], "go forward": ["cmd", "]"],
    "forward": ["cmd", "]"], "refresh": ["cmd", "r"], "reload": ["cmd", "r"],
    "refresh page": ["cmd", "r"], "reload page": ["cmd", "r"],
    "copy": ["cmd", "c"], "copy that": ["cmd", "c"], "paste": ["cmd", "v"],
    "paste it": ["cmd", "v"], "cut": ["cmd", "x"], "undo": ["cmd", "z"],
    "redo": ["cmd", "shift", "z"], "select all": ["cmd", "a"], "save": ["cmd", "s"],
    "find": ["cmd", "f"], "find on page": ["cmd", "f"], "new window": ["cmd", "n"],
    "close window": ["cmd", "w"], "minimize": ["cmd", "m"], "minimise": ["cmd", "m"],
    "hide": ["cmd", "h"], "hide app": ["cmd", "h"], "full screen": ["cmd", "ctrl", "f"],
    "fullscreen": ["cmd", "ctrl", "f"], "zoom in": ["cmd", "="], "zoom out": ["cmd", "-"],
    "reset zoom": ["cmd", "0"], "address bar": ["cmd", "l"], "focus address bar": ["cmd", "l"],
    "spotlight": ["cmd", "space"], "switch app": ["cmd", "tab"], "next app": ["cmd", "tab"],
    "bold": ["cmd", "b"], "italic": ["cmd", "i"], "underline": ["cmd", "u"],
    "scroll to top": ["cmd", "up"], "scroll to bottom": ["cmd", "down"],
    "top of page": ["cmd", "up"], "bottom of page": ["cmd", "down"],
    "enter": ["enter"], "press enter": ["enter"], "send it": ["enter"], "submit": ["enter"],
    "escape": ["esc"], "cancel": ["esc"],
}

# Keys that act on the whole system, so they need no app in front first.
GLOBAL_KEYS = [["cmd", "space"], ["cmd", "tab"], ["ctrl", "up"], ["ctrl", "down"], ["cmd", "ctrl", "q"]]

# ---------------------------------------------------------------- macOS helpers


def _apps() -> dict[str, str]:
    """Installed app names (lower case) -> bundle path."""
    found: dict[str, str] = {}
    roots = [Path("/Applications"), Path("/Applications/Utilities"), Path("/System/Applications"),
             Path("/System/Applications/Utilities"), Path.home() / "Applications",
             Path("/System/Library/CoreServices")]
    for root in roots:
        try:
            for entry in root.iterdir():
                if entry.suffix == ".app":
                    found.setdefault(entry.stem.lower(), str(entry))
        except OSError:
            pass
    for path in list(found.values()):  # VoiceMemos, FindMy, WhatsApp, as they are said
        found.setdefault(re.sub(r"(?<=[a-z])(?=[A-Z])", " ", Path(path).stem).lower(), path)
    return found


APPS = _apps()


def find_app(name: str) -> str | None:
    name = name.lower().strip().removesuffix(" app").removesuffix(".app").strip()
    name = APP_ALIASES.get(name, name)
    if name in APPS:
        return APPS[name]
    if len(name) < 4:  # "my" once opened Find My, "go" Google Chrome, "the" ThermalTrap
        return None
    # Part of a name, in whole words, and none of macOS's own helpers ("Go to my profile" opened ProfileHelper, 2026-12-23)
    known = [k for k, path in APPS.items() if not path.startswith("/System/Library/") and not re.search(r"\b(?:helper|handler|updater|uninstaller|agent)$", k)]
    starts = [k for k in known if re.match(re.escape(name) + r"s?\b", k)]
    if len({APPS[k] for k in starts}) == 1:
        return APPS[starts[0]]
    inside = [k for k in known if re.search(r"\b" + re.escape(name) + r"s?\b", k)]
    if len({APPS[k] for k in inside}) == 1:
        return APPS[inside[0]]
    return None


def has_windows(app: str) -> bool:
    """Is this app open, on any desktop, hidden or not?"""
    try:
        import Quartz
        listed = Quartz.CGWindowListCopyWindowInfo(Quartz.kCGWindowListOptionAll, Quartz.kCGNullWindowID) or []
        return any(str(e.get("kCGWindowOwnerName") or "").lower() == app.lower() and not e.get("kCGWindowLayer") for e in listed)
    except Exception:
        return False


def _workable(window) -> bool:
    """A window you work in, not macOS's own overlays (23:33: "ExposeShieldWindow", one line of text,
    was taken for the front window during Mission Control)."""
    return _sizable(window.box) and window.title != "ExposeShieldWindow" \
        and window.app not in {"Dock", "WindowManager", "Window Server", "Notification Center", "Control Center"}


def _sizable(bounds) -> bool:
    """A window you work in, not a floating pill or badge: at 19:33 the 420x64 panel of a
    dictation app counted as the front window, and "press cancel" searched it for 10 s."""
    if isinstance(bounds, tuple):
        w, h = bounds[2], bounds[3]
    else:
        w, h = bounds.get("Width", 999), bounds.get("Height", 999)
    return w >= 160 and h >= 120


def _hint(window) -> bool:
    """Safari's small suggestions under a text field: an untitled window of their own, which Esc does not always close
    (280x168, 2026-12-22). Not the window you work in, and not the favourites under the address bar, which are wide."""
    return window.app == "Safari" and not window.title and window.box[2] < 400 and window.box[3] < 400


def front_owner() -> tuple[str, int]:
    """The app (name, pid) that owns the frontmost window, from the window server.

    Not NSWorkspace: a process without a main run loop (blackbird and its MCP server) sees the same
    front app there for ever, which made every wait_front sit out its whole timeout.
    """
    try:
        import Quartz
        listed = Quartz.CGWindowListCopyWindowInfo(
            Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements,
            Quartz.kCGNullWindowID) or []
        return next(((str(e.get("kCGWindowOwnerName") or ""), int(e.get("kCGWindowOwnerPID") or 0))
                     for e in listed if not e.get("kCGWindowLayer")
                     and _sizable(e.get("kCGWindowBounds") or {})), ("", 0))
    except Exception:
        return "", 0


def focused_pid() -> int:
    """The app that gets keystrokes, asked live through Accessibility; 0 when it cannot tell.

    A window can be in front a moment before the keyboard follows it: typing in that gap once
    delivered "17*23" to Calculator as "*23" and then "17".
    """
    try:
        import ApplicationServices as ax
        error, app = ax.AXUIElementCopyAttributeValue(
            ax.AXUIElementCreateSystemWide(), "AXFocusedApplication", None)
        if error == 0 and app is not None:
            error, pid = ax.AXUIElementGetPid(app, None)
            return int(pid) if error == 0 else 0
    except Exception:
        pass
    return 0


LOCKED = "the screen is locked, so nothing was clicked or typed"


class NotAllowed(RuntimeError):
    """macOS lets this program neither click nor type nor read windows."""

    def __init__(self) -> None:
        super().__init__(f"macOS does not let {HOST} click, type or read windows yet, so nothing was done. Only the person can change "
                         f"that: tell them to turn on {HOST} under Accessibility in System Settings → Privacy & Security, and end your turn")


_ALLOWED = False


def may_control() -> bool:
    """Has macOS allowed it (Accessibility)? Without it macOS drops every key and click without a word: on 2026-12-23 Opus "built"
    a snowman in Blender that way, and blackbird said "Paused, because you went to another app". Takes some µs."""
    global _ALLOWED
    if not _ALLOWED:
        try:
            import ApplicationServices as ax
            _ALLOWED = bool(ax.AXIsProcessTrusted())
        except Exception:
            return True  # cannot tell: try it
    return _ALLOWED


def screen_locked() -> bool:
    try:
        import Quartz
        return bool((Quartz.CGSessionCopyCurrentDictionary() or {}).get("CGSSessionScreenIsLocked"))
    except Exception:
        return False


def wait_keyboard(pid: int, seconds: float = 1.0) -> bool:
    """Wait until keystrokes go to this app (or Accessibility cannot say); False when they never do."""
    return _until(lambda: focused_pid() in (0, pid), seconds) is not None


def bundle_name(pid: int) -> str:
    """"Visual Studio Code" for the app whose windows belong to "Code"."""
    try:
        from AppKit import NSRunningApplication
        app = NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
        return Path(str(app.bundleURL().path())).stem
    except Exception:
        return ""


def default_browser() -> str | None:
    """The app that opens web addresses (a plain lookup, so no run loop needed)."""
    try:
        from AppKit import NSURL, NSWorkspace
        url = NSWorkspace.sharedWorkspace().URLForApplicationToOpenURL_(NSURL.URLWithString_("https://a.b"))
        return Path(str(url.path())).stem if url is not None else None
    except Exception:
        return None


def wait_front(names: str | set[str], seconds: float = 3.0) -> bool:
    """Wait until one of these apps is in front, so the next keystroke lands in it."""
    want = {names.lower()} if isinstance(names, str) else {n.lower() for n in names}
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        name, pid = front_owner()
        if name.lower() in want or bundle_name(pid).lower() in want:
            wait_keyboard(pid)
            time.sleep(0.1)
            return True
        time.sleep(0.05)
    return False


def app_runs(path: str) -> tuple[float, bool] | None:
    """Is this app running? For how many seconds, and whether it is one without a place in the Dock (it has no window that could come up)."""
    try:
        found = subprocess.run(["pgrep", "-f", f"^{re.escape(path.rstrip('/'))}/Contents/MacOS/"], capture_output=True, text=True, timeout=2).stdout.split()
        if not found:
            return None
        *days, clock = subprocess.run(["ps", "-o", "etime=", "-p", found[0]], capture_output=True, text=True, timeout=2).stdout.strip().split("-")
        seconds = 86400.0 * int(days[0] if days else 0)
        for n, part in enumerate(reversed(clock.split(":"))):
            seconds += int(part) * 60 ** n
        from AppKit import NSRunningApplication
        app = NSRunningApplication.runningApplicationWithProcessIdentifier_(int(found[0]))
        return seconds, app is not None and app.activationPolicy() != 0
    except (OSError, ValueError, ImportError, subprocess.SubprocessError):
        return None


def come_up(path: str) -> str:
    """An app was just opened: wait until it is in front. "" when it is, else why not. A big one may take 8 s to start; one that runs already
    is asked once more after 2 s and then left (an app in the menu bar has no window to wait for)."""
    name = Path(path).stem
    began = time.monotonic()
    if wait_front(name, 2.0):
        return ""
    runs, again = app_runs(path), False
    while True:
        if runs is not None and runs[1]:
            return f"{name} is running, but it lives in the menu bar and has no window in front, so the rest was not done"
        if runs is not None and runs[0] > 6 and not again:
            again = True
            subprocess.run(["open", path], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if wait_front(name, 1.5):
                return ""
            return f"{name} did not come to the front, so the rest was not done"
        if wait_front(name, 1.0):
            return ""
        if time.monotonic() - began > 9 or stopped_since(time.time() - (time.monotonic() - began)):
            return f"{name} did not come to the front, so the rest was not done"
        if runs is None:
            runs = app_runs(path)


STOP_FILE = Path(__file__).resolve().with_name(".stop")
HOLD_FILE = Path(os.environ.get("BLACKBIRD_HOLD") or Path(__file__).resolve().with_name("live") / "hold")  # see Haiku.prefetch
TURN_OVER = "blackbird-turn-over"  # in act's result: the request is done, no closing reply needed
TURN_LEFT = "blackbird-turn-left"  # in blender's result: the person went to another app, so the turn ends there too
"""When you say stop, blackbird writes the time here. act (in the MCP server, another process) and the
fast path check it before every step, so a stop lands between two steps of a running plan."""


def request_stop() -> None:
    try:
        STOP_FILE.write_text(repr(time.time()))
    except OSError:
        pass


def stopped_since(started: float) -> bool:
    """Was stop said after `started` (a time.time())?"""
    try:
        return float(STOP_FILE.read_text()) >= started
    except (OSError, ValueError):
        return False


class Stopped(Exception):
    pass


def pause(seconds: float) -> None:
    """Sleep, but end early (raising Stopped) when stop is said meanwhile."""
    started = time.time()
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if stopped_since(started):
            raise Stopped
        time.sleep(min(0.1, max(0.0, end - time.monotonic())))


def _until(check, seconds: float) -> float | None:
    """Seconds until check() is true, or None when it never was."""
    t0 = time.monotonic()
    while (asked := time.monotonic()) - t0 < seconds:
        try:
            if check():
                return time.monotonic() - t0
        except Exception:
            pass
        time.sleep(min(0.1, max(0.015, 3 * (time.monotonic() - asked))))  # what is asked quickly is asked often
    return None


def as_url(text: str) -> str | None:
    t = text.strip().strip("\"'").rstrip("/")
    key = t.lower()
    for suffix in (" website", " site", " web", " page"):
        key = key.removesuffix(suffix)
    if key in SITES:
        return SITES[key]
    if re.match(r"^https?://\S+$", t):
        return t
    if re.match(r"^[\w-]+(\.[\w-]+)+(/\S*)?$", t):
        return "https://" + t
    return None


# ---------------------------------------------------------------- the desktop


_FN_KEYS = {123, 124, 125, 126, 115, 116, 117, 119, 121, 122, 120, 99, 118, 96, 97, 98, 100, 101, 109, 103, 111, 105, 107, 113, 106, 64, 79, 80, 90}
"""The arrows, home, end, page up and down, forward delete, F1 to F20: they carry fn in themselves."""


def own_keys(backend: Any) -> None:
    """Keys that go out as blackbird means them. A new key event takes over what macOS believes is held, and fn went along: a
    mail lost every "e" (fn+e opens Emoji & Symbols), cmd+w closed and cmd+v pasted nothing for six minutes (2026-12-24)."""
    if backend is None or getattr(backend, "own_keys", False) or not hasattr(backend, "_post"):
        return
    import Quartz
    post = backend._post

    def clean(event: Any, modifiers: int, *, release: bool = False, keyboard: bool = False) -> None:
        if keyboard and Quartz.CGEventGetIntegerValueField(event, Quartz.kCGKeyboardEventKeycode) not in _FN_KEYS:
            Quartz.CGEventSetFlags(event, Quartz.CGEventGetFlags(event) & ~Quartz.kCGEventFlagMaskSecondaryFn)
        post(event, modifiers, release=release, keyboard=keyboard)
    backend._post, backend.own_keys = clean, True
    if hasattr(backend, "_layout"):  # macOS ends a program in which two threads read the keyboard's layout at once
        layout, one_at_a_time = backend._layout, threading.Lock()

        def read() -> dict[str, tuple[int, int]]:
            with one_at_a_time:
                return layout()
        backend._layout = read


class Desktop:
    """localdive's input, windows and accessibility tree, without its screenshot checks."""

    def __init__(self) -> None:
        self.last_look: dict[int, Any] = {}     # element id -> element, from the last look
        self.last_look_pid = 0                 # the app it was read in
        self.last_look_t = 0.0                 # when (time.time()) last_look was shown to Haiku
        self.last_input_t = 0.0                # when (time.time()) this process last clicked, typed...
        self.last_shot: tuple[float, tuple[int, int], float] | None = None  # factor, origin, scale
        self.web_tree_on: set[int] = set()     # app pids already asked to publish web content
        self._reader = None
        self._read_lock = threading.Lock()
        self.seen = threading.local()          # what this thread's last look told: on_page
        self.page: tuple | None = None         # the page read last: (its window and place, the page, where it shows)

    @property
    def runtime(self):
        from localdive import api
        return api._get_runtime()

    @property
    def actuator(self):
        """Mouse and keyboard. Every click, key and scroll asks for it, so none goes out while the
        screen is locked: on 2026-12-22 a benchmark started with the screen locked, Calculator could
        not come up, and "17*23" was typed and sent in the Claude app behind the lock screen."""
        if screen_locked():
            raise RuntimeError(LOCKED)
        if not may_control():
            raise NotAllowed
        PANEL.give_way()
        actuator = WINDOW.polite(self.runtime.get_actuator(), PANEL)
        own_keys(getattr(actuator, "backend", None))
        actuator.cursor_speed = 0.05  # a short glide still lets apps see the hover
        return actuator

    @property
    def windows(self):
        return self.runtime.windows

    def target(self):
        """The window input is meant for: the front one, skipping the Terminal running blackbird and
        small floating panels."""
        try:
            window = self.windows.target()
            if window is None or (_workable(window) and not _hint(window)):
                return window
            others = [w for w, on_top in self.windows._marked()
                      if not w.own and not w.launcher and _workable(w) and not _hint(w)]
            return next((w for w in others if w.focused), others[0] if others else window)
        except Exception:
            return None

    def only_panels_before(self, window) -> bool:
        """Its app has the keyboard, and only small panels of the same app lie before the window: Safari's suggestions
        under a field. Bringing the window forward then waited 2 s for each step, in vain (2026-12-22)."""
        if focused_pid() != window.pid:
            return False
        for w, on_top in self.windows._marked():
            if w.id == window.id:
                return True
            if w.pid != window.pid and not on_top:  # (a dictation app's pill always lies before every window)
                return False
        return False

    def focus_target(self) -> None:
        """Send input to the app you were using, not to the Terminal that runs blackbird."""
        PANEL.give_way()
        window = self.target()
        if window is not None and not window.focused and not self.only_panels_before(window):
            self.windows.activate(window)
            if not wait_keyboard(window.pid):
                raise RuntimeError(f"{window.app} did not get the keyboard, so nothing was typed or clicked")

    def focus_home(self) -> bool:
        """Give the keyboard back to the Terminal that runs blackbird, so you can keep typing."""
        try:
            marked = self.windows._marked()
        except Exception:
            return False
        home = next((w for w, _ in marked if w.launcher), None)
        if home is not None and not home.focused:
            self.windows.activate(home)
        return home is not None

    def home_focused(self) -> bool:
        try:
            return any(w.launcher and w.focused for w, _ in self.windows._marked())
        except Exception:
            return False

    @property
    def reader(self):
        if self._reader is None:
            self._reader = _pruning_reader()(self.windows)
        return self._reader

    def snapshot(self, max_elements: int = 3000, timeout_s: float = 2.0, window=None):
        window = window or self.target()
        if window is not None and window.pid not in self.web_tree_on:
            self.web_tree_on.add(window.pid)
            if is_chromium(window.pid):
                self.ensure_web_tree(window)
        return self._read(window, max_elements, timeout_s)

    def _read(self, window, max_elements: int = 3000, timeout_s: float = 2.0):
        with self._read_lock, swept():
            read = self.reader.snapshot(max_elements=max_elements, timeout_s=timeout_s, window=window)
            self.seen.on_page, self.seen.numbers = getattr(self.reader, "on_page", 1), list(getattr(self.reader, "numbers", ()))
            self.seen.dates = list(getattr(self.reader, "dates", ()))
            page = getattr(self.reader, "page", None)
            self.seen.page = ((window.id, tuple(window.box)), *page) if page is not None and window is not None else None
            if self.seen.page is not None or window is not None and self.page is not None and self.page[0][0] == window.id:
                self.page = self.seen.page
            return read

    def ensure_web_tree(self, window) -> str:
        """Make a Chrome or Electron window publish its page's controls. Says what it took.

        AXManualAccessibility is the quiet switch meant for tools like this; Electron apps honour it.
        AXEnhancedUserInterface is what VoiceOver sets: it stays on until the app quits and costs the
        app a little speed. Chrome 159 ignored the quiet one for 3 s and showed its page 2.5 s after
        VoiceOver's (and 2.4 s after both at once), while answering both with errors. So browsers get
        both at once; other apps get the quiet one first, with 3 s to show links before the other.
        """
        def has_page() -> bool:
            read = self._read(window)  # (a page without links, like a form: three things on it will do)
            return any(e.role == "link" for e in read.elements) or getattr(self.reader, "on_page", 0) >= 3

        t0 = time.monotonic()
        if "permission" in self._read(window).note.lower():
            return "no Accessibility permission"
        if has_page():
            return "already readable"
        quiet, voiceover = "AXManualAccessibility", "AXEnhancedUserInterface"
        rounds = [(quiet, voiceover)] if window.app.lower() in BROWSER_APPS else [(quiet,), (voiceover,)]
        for switches in rounds:
            codes = [set_ax_switch(window.pid, switch) for switch in switches]
            if _until(has_page, 3.0) is not None:
                return (f"readable {time.monotonic() - t0:.1f} s after {' + '.join(switches)}"
                        f" (answers {', '.join(map(str, codes))})")
        return f"page still hidden after {time.monotonic() - t0:.1f} s"


_CHROMIUM: dict[int, bool] = {}


def is_chromium(pid: int) -> bool:
    """Chrome, Edge, Brave, Arc and Electron apps all ship a '<name> Helper (Renderer).app'."""
    if pid not in _CHROMIUM:
        try:
            from AppKit import NSRunningApplication
            app = NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
            frameworks = Path(str(app.bundleURL().path())) / "Contents" / "Frameworks"
            _CHROMIUM[pid] = any(frameworks.glob("*Helper (Renderer).app")) or any(
                frameworks.glob("*.framework/Versions/*/Helpers/*Helper (Renderer).app"))
        except Exception:
            _CHROMIUM[pid] = False
    return _CHROMIUM[pid]


def set_ax_switch(pid: int, attribute: str) -> int:
    try:
        import ApplicationServices as ax
        return ax.AXUIElementSetAttributeValue(ax.AXUIElementCreateApplication(pid), attribute, True)
    except Exception:
        return -1


def prepare_browsers() -> None:
    """Switch on page reading in Chrome-type browsers that are open now, so the first click needn't wait."""
    try:
        windows = D.windows.windows()
    except Exception:
        return
    for window in windows:
        if window.pid in D.web_tree_on or window.app.lower() not in BROWSER_APPS:
            continue
        D.web_tree_on.add(window.pid)
        if is_chromium(window.pid):
            D.ensure_web_tree(window)


_PRUNING_READER = None


def _pruning_reader():
    """localdive's macOS accessibility reader, but it skips whatever lies outside the visible area.

    localdive's walker counts every node, so on a long web page its budget runs out on content
    below the fold, which it then marks invisible anyway. Skipping that keeps only the same
    visible controls, and leaves the budget for them.
    """
    global _PRUNING_READER
    if _PRUNING_READER is not None:
        return _PRUNING_READER
    from localdive.a11y.ax import AxSource
    from localdive.a11y.base import clean_name, clip
    from localdive.a11y.types import Element

    def out_of_view(box, area) -> bool:
        """Nothing in it can show. localdive clips each node's children to the part of it that is in
        view, and calls an element visible only when enough of it is left; with nothing left (off
        screen, or a collapsed menu of zero width or height) no descendant can be visible."""
        if box is None:
            return False  # no position: its children may still show
        seen = clip(box, area)
        return seen[2] <= 0 or seen[3] <= 0

    class PruningAx(AxSource):
        visited = 0
        on_page = 0  # elements of the last walk that belong to a web page
        unplaced = 0  # visited nodes without a position, which cannot be pruned
        numbers: list[tuple[str, Any]] = []  # fields made for a number: (name, place)
        dates: list[tuple[str, Any, Any]] = []  # fields made for a date or a time: (name, place, the field)
        page: tuple[Any, Any] | None = None  # the (largest) web page in the window, and the part of the screen it shows in
        _boxes: dict[int, tuple[Any, Any]] = {}
        _roles: dict[int, tuple[Any, Any]] = {}

        def _attribute(self, element, name):
            """Roles are read once per walk: _child_areas reads every child's to find scroll bars."""
            if name != "AXRole":
                return super()._attribute(element, name)
            cached = self._roles.get(id(element))
            if cached is not None and cached[0] is element:
                return cached[1]
            value = super()._attribute(element, name)
            self._roles[id(element)] = (element, value)
            return value

        def _element(self, node, element_id, box, area):
            """localdive maps no role for plain text, so a label, a paragraph or Calculator's display
            never reached look. Keep visible text too, named by what it says."""
            element = super()._element(node, element_id, box, area)
            if box is None or box[2] <= 0 or box[3] <= 0:
                return element
            if self._attribute(node, "AXRole") in MAC.DATE_FIELDS:
                parts, seen = MAC.date_parts(node), clip(box, area)
                element = Element(id=element_id, role="textbox", name=self._name(node), value=MAC.date_shown(node, parts), box=box, enabled=self._attribute(node, "AXEnabled") is not False,
                                  focused=any(focused for *_, focused in parts), description="time" if parts and not any(kind in ("month", "day", "year") for kind, *_ in parts) else "date",
                                  visible=seen[2] >= min(4, box[2]) and seen[3] >= min(4, box[3]) and not self._attribute(node, "AXHidden"))
                self.dates.append((element.name, element.box, node))
                return element
            if box[2] >= 30 and self._attribute(node, "AXRole") == "AXIncrementor":  # a field for a number on a page (in an app it is only the two small arrows)
                value, seen = self._attribute(node, "AXValue"), clip(box, area)
                element = Element(id=element_id, role="textbox", name=self._name(node), value=f"{value:g}" if isinstance(value, (int, float)) else str(value or ""), box=box, enabled=bool(self._attribute(node, "AXEnabled")),
                                  focused=bool(self._attribute(node, "AXFocused")), checked=None, visible=seen[2] >= min(4, box[2]) and seen[3] >= min(4, box[3]) and not self._attribute(node, "AXHidden"))
                self.numbers.append((element.name, element.box))
            if element is not None:
                return element
            if self._attribute(node, "AXRole") != "AXStaticText":
                return None
            name = clean_name(self._attribute(node, "AXValue")) or self._name(node)
            if not name:
                return None
            seen = clip(box, area)
            shown = (seen[2] >= min(4, box[2]) and seen[3] >= min(4, box[3])
                     and not self._attribute(node, "AXHidden"))
            return Element(id=element_id, role="text", name=name, value=None, box=box, visible=shown)

        def _box(self, node):
            """Each position is read once per walk: _child_areas already reads every child's."""
            cached = self._boxes.get(id(node))
            if cached is not None and cached[0] is node:
                return cached[1]
            box = super()._box(node)
            self._boxes[id(node)] = (node, box)  # holding node keeps its id from being reused
            return box

        def _walk(self, window, budget, area):
            self._boxes, self._roles = {}, {}
            try:
                return self._pruned_walk(window, budget, area)
            finally:
                self._boxes, self._roles = {}, {}

        def _beyond(self, window, area) -> list[tuple[Any, Any]]:
            """Parts of a web page that show content outside their own edges, with the area it shows in. Pop-ups and cookie
            notices hang in such a part, and cutting it off at its edges lost their buttons (Chrome, 2026-12-22: "Don't
            allow" was never read). macOS is asked what is on top at a few places where pop-ups stand: what is there shows."""
            error, pid = self._services.AXUIElementGetPid(window, None)
            box = self._box(window)
            if error or box is None:
                return []
            points = [(box[0] + box[2] * h, box[1] + box[3] * v) for h, v in ((0.5, 0.5), (0.5, 0.3), (0.5, 0.92), (0.85, 0.88))]
            found: list[tuple[Any, Any]] = []
            again = False
            for turn in range(2):
                for x, y in points:
                    node, chain = MAC.at_point(pid, x, y), []
                    while node is not None and len(chain) < 40 and self._attribute(node, "AXRole") != "AXWindow":
                        chain.append(node)
                        node = self._attribute(node, "AXParent")
                    pages = [i for i, n in enumerate(chain) if self._attribute(n, "AXRole") == "AXWebArea"]
                    if not pages:
                        if (x, y) == points[0]:
                            return []  # no web page in the middle of this window
                        continue
                    again = again or pages[0] == 0  # the bare page: Chrome looks properly only after the first question
                    view = seen = area
                    for node in reversed(chain[: pages[-1] + 1]):  # from the page down to what is there
                        place = self._box(node)
                        if place is None:
                            continue
                        if self._attribute(node, "AXRole") == "AXWebArea":
                            view = seen = clip(place, view)
                            continue
                        seen = clip(place, seen)
                        if not (seen[0] <= x <= seen[0] + seen[2] and seen[1] <= y <= seen[1] + seen[3]):
                            seen = view
                            if not any(node == n for n, _ in found):
                                found.append((node, view))
                if not again or turn:
                    return found
                time.sleep(0.03)
            return found

        def _pruned_walk(self, window, budget, area):
            elements, stack, partial = [], [(window, area, False)], False
            self.unplaced = self.on_page = 0
            self.numbers, self.dates, self.page = [], [], None
            beyond = self._beyond(window, area)
            while stack:
                node, area, web = stack.pop()
                if not budget.visit():
                    break
                try:
                    box = self._box(node)
                except Exception:
                    box, partial = None, True
                self.unplaced += box is None
                inside = clip(box, area) if box is not None else area
                if not web and self._attribute(node, "AXRole") == "AXWebArea":
                    web = True
                    if self.page is None or inside[2] * inside[3] > self.page[1][2] * self.page[1][3]:
                        self.page = (node, inside)
                if web and (view := next((v for n, v in beyond if node == n), None)) is not None:
                    area = inside = view
                children = self._attribute(node, "AXChildren") or []
                if web and self._attribute(node, "AXRole") in MAC.DATE_FIELDS:  # (its parts are no fields of their own)
                    children = [k for k in children if self._attribute(k, "AXRole") == "AXPopUpButton"]
                child_areas = self._child_areas(children, inside)
                for child, child_area in reversed(list(zip(children, child_areas, strict=True))):
                    try:
                        if out_of_view(self._box(child), child_area) and not (web and any(child == n for n, _ in beyond)):
                            continue  # neither it nor anything inside it can be seen
                    except Exception:
                        pass
                    stack.append((child, child_area, web))
                try:
                    element = self._element(node, len(elements), box, area)
                except Exception:
                    partial = True
                    continue
                if element is not None:
                    elements.append(element)
                    self.on_page += web and element.role != "other"  # (the page itself, when it has the keyboard)
            self.visited = budget.visited
            note = budget.note or ("some accessibility nodes could not be read" if partial else "")
            return elements, note

    _PRUNING_READER = PruningAx
    return PruningAx


D = Desktop()

CONTROL_ROLES = {"button", "link", "tab", "textbox", "checkbox", "radio", "switch", "combobox",
                 "menuitem", "listitem", "treeitem", "slider"}
ROLE_HINTS = {"button": "button", "link": "link", "tab": "tab", "field": "textbox",
              "text field": "textbox", "search field": "textbox", "box": "textbox",
              "search box": "textbox", "text box": "textbox", "textbox": "textbox",
              "checkbox": "checkbox", "check box": "checkbox", "switch": "switch",
              "menu item": "menuitem", "menu": "menuitem", "icon": None, "item": None}


class Spot:
    def __init__(self, x: int, y: int, name: str = "", role: str = "", box=None) -> None:
        self.x, self.y, self.name, self.role, self.box = x, y, name, role, box


class InTheWay(LookupError):
    """Something lies over what should be clicked, or a dialog came up where the text would have gone."""


def lies(what: tuple[str, list[str]]) -> str:
    words, buttons = what
    named = [b for b in buttons if b]
    return f"“{words[:120]}”" + (f" (its buttons: {', '.join(named[:6])})" if named else "")


def clear_spot(spot: Spot) -> None:
    """A click goes to whatever is on top there: say so instead of clicking a banner."""
    window = D.target()
    if window is None or spot.box is None or spot.role in {"text", "checkbox", "radio", "switch"}:
        return
    for w, _ in D.windows._marked():  # Safari's suggestions under the field above lie over the button: close them
        if w.id == window.id:
            break
        if _hint(w) and _inside((spot.x, spot.y, 0, 0), w.box):
            D.actuator.press_keys(["esc"])
            _until(lambda: all(v.id != w.id for v in D.windows.windows()), 0.3)
            break
    if (over := MAC.cover(window.pid, spot.x, spot.y, spot.box, spot.name)) is not None:
        raise InTheWay(f"nothing was clicked: {spot.name or 'it'} is covered by {lies(over)}")


_CROSS = re.compile(r"(?:the |that |this |little |small |red )*(?:cross|x|ex|x mark|cross mark|close|closing|dismiss)(?: (?:button|icon|sign|mark|symbol|one))?"
                    r"(?: (?:in|at|on) (?:the )?(?:top |upper )?(?:right|left)?(?: ?hand)?(?: side| corner)?(?: of .+)?)?", re.I)
_CLOSES = re.compile(r"(?:close|dismiss|cancel and close|×|✕|✖|x)(?: (?:button|dialog|dialogue|popup|pop-up|modal|banner|window|panel|menu|ad|this|notification|message|overlay|sidebar))*", re.I)


def _the_cross(elements) -> Spot | None:
    """ "Click on the cross": the button that closes what lies over the page, whatever it is called. Not a tab's own, nor the
    window's (for these you say "close the tab"); and with two of them somebody has to look which is meant."""
    window = D.target()
    top = window.box[1] + (90 if front_browser() else 40) if window is not None else 0
    found = {e.center: e for e in elements if e.visible and e.enabled and e.role in {"button", "link", "image"}
             and _CLOSES.fullmatch(" ".join((e.name or "").split())) and e.center[1] >= top}
    if len(found) != 1:
        raise LookupError("there is no button to close something here" if not found else f"there are {len(found)} buttons to close something here")
    (x, y), e = next(iter(found.items()))
    return Spot(x, y, e.name, e.role, tuple(e.box))


# What people call an icon by its looks, and what such a control is called by those who made it.
_ICONS = [(re.compile(looks, re.I), re.compile(called, re.I)) for looks, called in (
    (r"gears?(?: ?wheel)?|cog(?: ?wheel)?|settings? (?:gear|wheel|cog)", r"(?:quick |open |your )*(?:settings?|preferences|options)(?: menu)?"),
    (r"(?:menu (?:with |that has )?(?:the )?)?(?:three|3) (?:horizontal |little |small )?(?:lines|bars|stripes)(?: menu)?|(?:ham)?burger(?: menu)?",
     r"(?:open |main |global |side ?|expand |toggle |show |navigation |site |app )*(?:menu|navigation(?: menu)?|guide|sidebar|side ?bar|nav|drawer)"),
    (r"(?:three|3) (?:little |small |vertical |horizontal )?(?:dots|points)(?: menu)?|kebab(?: menu)?|ellipsis|dots",
     r"(?:see |show |open )?more(?: (?:actions?|options?|menu|tools|settings))?|(?:options|actions|overflow|more options)(?: menu)?|customi[sz]e and control.*|action menu"),
    (r"hearts?", r"(?:add |save )?(?:to )?(?:my |your )?(?:wish ?list|favou?rites?)|(?:un)?like|love|save|favou?rite|like this.*"),
    (r"bell|alarm bell", r"(?:\d+ )?(?:new |unread |open |show )*(?:notifications?|alerts?|activity)(?:\W.*)?"),
    (r"(?:trash|rubbish|garbage|waste)(?: ?(?:can|bin|basket))?|(?:dust)?bin|bin", r"delete|(?:move to )?(?:the )?(?:trash|bin)|remove|discard(?: draft)?"),
    (r"(?:paper )?(?:air|aero)?plane|paper plane", r"send(?: (?:message|now|mail|email|reply))?|submit"),
    (r"magnif(?:ying glass|ier)|looking glass|lens", r"search(?: button)?"),
    (r"star", r"(?:not )?starred|star|(?:add|save) to favou?rites|favou?rite|bookmark(?: this.*)?"),
    (r"pencil|pen", r"edit(?: .{1,20})?|compose|new (?:message|mail|note|post)|rename"),
    (r"(?:little )?house", r"home(?: ?page)?"),
    (r"(?:my |the )?(?:profile|account) (?:picture|photo|pic|image|icon)|avatar|my (?:face|photo|picture)|(?:little )?(?:person|man|head)",
     r"(?:your |my |google |open |user )*(?:account|profile|avatar)(?: (?:menu|picture|settings|photo))?(?:\W.*)?|you"),
    (r"paper ?clip|clip", r"(?:attach|add)(?: (?:a |an )?(?:files?|attachments?|photos?.*|documents?))?"),
    (r"mic(?:rophone)?", r"(?:search )?(?:with|by) (?:your )?voice|search (?:with your|by) voice|voice (?:search|message|input|typing|mode)|dictat\w+|(?:un)?mute(?: (?:my )?microphone)?|turn (?:on|off) (?:the )?microphone|record(?: .*)?"),
    (r"(?:loud)?speaker", r"(?:un)?mute(?: \(m\))?|volume|sound"),
    (r"smil(?:e|ey)(?: face)?|emoji|smiling face", r"(?:insert |add |open |choose )*(?:emojis?|reactions?|smileys?)(?: .*)?"),
    (r"funnel", r"(?:search |show |open )*filters?"),
    (r"(?:shopping )?(?:cart|trolley|basket)", r"(?:my |shopping |view |open |your )*(?:cart|bag|basket|trolley)(?:\W.*)?"),
    (r"thumbs? ?up", r"like(?: this.*)?|(?:i )?like this.*"), (r"thumbs? ?down", r"dislike(?: this.*)?"),
    (r"(?:back|left) arrow|arrow (?:to the |pointing )?(?:back|left)", r"(?:go |navigate )?back(?: to .*)?|previous(?: .*)?"),
    (r"(?:forward|right) arrow|arrow (?:to the |pointing )?(?:forward|right)", r"(?:go )?forward|next(?: .*)?"),
    (r"plus(?: sign)?", r"(?:add|new|create|insert)(?: .{1,25})?|\+"),
    (r"printer", r"print(?: .*)?"),
)]
_ICON_WORD = re.compile(r"^(?:on )?(?:(?:the|a|an|that|this|little|small|tiny|big|blue|red|white|black|grey|gray|green|yellow) )*(.+?)(?: (?:icon|button|sign|symbol|logo|thing))?$", re.I)


def icon_called(description: str) -> re.Pattern | None:
    """ "the gear", "three dots": the names such an icon has; None when the words are no icon's looks."""
    bare = m.group(1) if (m := _ICON_WORD.match(" ".join(description.lower().split()).strip("\"'"))) else ""
    return next((called for looks, called in _ICONS if looks.fullmatch(bare)), None)


def _by_its_looks(called: re.Pattern, description: str, elements, enabled: bool) -> Spot | None:
    """The one control with such a name. With two of them, or none, somebody has to look (never "Gears of War" for the gear)."""
    bare = _ICON_WORD.match(" ".join(description.lower().split()).strip("\"'")).group(1)
    there = [e for e in elements if e.visible and e.enabled == enabled and e.role in CONTROL_ROLES and e.name]
    names = lambda e: " ".join(re.sub(r"\s*\((?:[a-z]|shift\+[a-z]|⌘.*)\)$", "", e.name.lower()).split())
    found = [e for e in there if names(e) == bare] or [e for e in there if e.role != "textbox" and called.fullmatch(names(e))] \
        or [e for e in there if e.role != "textbox" and re.match(rf"{re.escape(bare)}(?!\w)", names(e)) and len(names(e).split()) <= 4]  # "Star 40", "Emoji picker"
    if len({(names(e), e.center) for e in found}) != 1:
        return None
    return Spot(*found[0].center, found[0].name, found[0].role, tuple(found[0].box))


def _best_match(description: str, elements, enabled: bool = True) -> Spot | None:
    if (called := icon_called(description)) is not None:
        return _by_its_looks(called, description, elements, enabled)
    d = description.lower().strip().strip("\"'")
    d = re.sub(r"^(?:on )?(?:the|a|an) ", "", d)
    role = None
    for word in sorted(ROLE_HINTS, key=len, reverse=True):
        if d == word or d.endswith(" " + word):
            role = ROLE_HINTS[word] or role
            rest = d[: -len(word)].strip()
            if rest or role:
                d = rest
            break
    best, best_score = None, 0.0
    for e in elements:
        if not e.visible or e.enabled != enabled:
            continue
        name = " ".join((e.name or "").lower().split())
        score = 0.0
        if d and name:
            if name == d:
                score = 4
            elif re.match(rf"{re.escape(d)}\b", name):
                score = 3
            elif re.search(rf"(?<![^\W_]){re.escape(d)}", name) or len(d) >= 7 and d in name:
                score = 2  # (from the start of a word: "cross" is not in "across")
            elif len(name) >= 4 and name in d:
                score = 1
        elif not d and role and e.role == role:
            score = 1  # "the search field": the first field
        if not score:
            continue
        if role and e.role == role:
            score += 1
        if e.role in CONTROL_ROLES:
            score += 0.25
        if d in {"to", "cc", "bcc"} and e.role in {"textbox", "combobox"} and re.match(rf"{d}\b|recipients\b", name):
            score = 6  # the field, not the word "To" beside it: in Gmail that opens a window to choose contacts (2026-12-29)
        if score > best_score:
            best, best_score = e, score
    if best is None:
        return None
    x, y = best.center
    return Spot(x, y, best.name, best.role, tuple(best.box))


READ_SOURCE = Path(__file__).resolve().with_name("blackbird-read.swift")
READ_BIN = READ_SOURCE.with_suffix("")


def plain_words(text: str) -> list[str]:
    """Words to compare: lower case, no punctuation, one kind of apostrophe."""
    return _bare(str(text).replace("’", "'").split())


def written_match(description: str, lines: list[dict[str, Any]]) -> tuple[float, float, str] | None:
    """Where in a picture these words stand: (x, y, what is there), as shares of its size. Only the
    very words count: a whole line first, then a part of one."""
    want = plain_words(re.sub(r"^(?:the|a|an) |\s+(?:button|link|tab|option|menu|field|box|icon)$", "",
                              description.strip(), flags=re.I))
    if not want:
        return None
    part = None
    for line in lines:
        words = str(line["text"]).split()
        bare = plain_words(line["text"])
        if bare == want:
            return line["x"] + line["w"] / 2, line["y"] + line["h"] / 2, str(line["text"])
        for i in range(len(bare) - len(want) + 1):
            if part is None and bare[i:i + len(want)] == want and len(words) <= 8:
                before, own = len(" ".join(words[:i] + [""])), len(" ".join(words[i:i + len(want)]))
                middle = (before + own / 2) / max(1, len(" ".join(words)))
                part = line["x"] + line["w"] * middle, line["y"] + line["h"] / 2, " ".join(words[i:i + len(want)])
    return part


def warm_reader() -> None:
    """The first picture after a restart of the Mac takes it up to 25 s to read, later ones 0.13 s."""
    binary = swift_binary(READ_SOURCE, READ_BIN)
    if binary is None:
        return
    try:
        from PIL import Image, ImageDraw
        LIVE_DIR.mkdir(exist_ok=True)
        picture = LIVE_DIR / f"read-warm-{os.getpid()}.png"
        image = Image.new("RGB", (300, 80), "white")
        ImageDraw.Draw(image).text((20, 20), "Save", fill="black", font_size=32)
        image.save(picture)
        subprocess.run([str(binary), str(picture)], timeout=90, capture_output=True)
        picture.unlink(missing_ok=True)
    except (ImportError, OSError, subprocess.SubprocessError):
        pass


def read_picture(window) -> list[dict[str, Any]]:
    """The words in the picture of this window, read by macOS (~0.4 s): text, and x, y, w, h as shares of its size."""
    binary = swift_binary(READ_SOURCE, READ_BIN) if window is not None and window.id else None
    if binary is None:
        return []
    picture = LIVE_DIR / f"read-{os.getpid()}-{threading.get_ident()}.png"
    try:
        LIVE_DIR.mkdir(exist_ok=True)
        subprocess.run(["screencapture", "-x", "-o", "-l", str(window.id), str(picture)], check=True, timeout=3,
                       capture_output=True)
        lines = json.loads(subprocess.run([str(binary), str(picture)], check=True, timeout=5, capture_output=True).stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        return []
    finally:
        picture.unlink(missing_ok=True)
    if not page_is_told():  # the browser's own tabs and bookmarks are told: what is meant is on the page
        lines = [line for line in lines if line["y"] * window.box[3] >= 90]
    return lines


def tells_nothing(snap, box=None) -> bool:
    """Does this window say nothing of what is in it? A game, a canvas, an app that macOS does not let blackbird read. (Its own three buttons
    for closing and so on do not count.) Until 2026-12-30 each look at one took 3 s, and Claude was told nothing."""
    for e in snap.elements:
        if not e.visible or not (e.name or e.value or e.role in CONTROL_ROLES):
            continue
        if box is not None and e.role == "button" and max(e.box[2:]) <= 30 and e.box[0] < box[0] + 100 and e.box[1] < box[1] + 60:
            continue
        return False
    return True


def with_its_words(snap, window):
    """What such a window shows, read from its picture instead: every line is a "word" with a number, to be clicked like anything else."""
    from dataclasses import replace

    from localdive.a11y.types import Element
    if window is None or snap.elements and not (tells_nothing(snap, window.box) or not page_is_told()):
        return snap
    x, y, w, h = window.box
    first = max((e.id for e in snap.elements), default=-1) + 1
    words = [Element(first + n, "word", " ".join(str(line["text"]).split()), None,
                     (round(x + line["x"] * w), round(y + line["y"] * h), max(1, round(line["w"] * w)), max(1, round(line["h"] * h))))
             for n, line in enumerate(read_picture(window))]
    if not words:
        return snap
    return replace(snap, app=snap.app or window.app, window=snap.window or window.title, elements=(*snap.elements, *words),
                   note="this window tells nothing about its buttons: these are the words in its picture; for icons take a screenshot")


def read_spot(description: str, *others: str) -> Spot | None:
    """Find words in the picture of the window in front (~0.4 s), for one that tells accessibility
    nothing about its buttons: "click on don't save" failed three times in Blender (2026-12-22).
    others: what will do as well, when the first is not there."""
    window = D.target()
    lines = read_picture(window)
    if not lines:
        return None
    x, y, w, h = window.box
    if (found := next(filter(None, (written_match(words, lines) for words in (description, *others))), None)) is None:
        return None
    spot = Spot(round(x + found[0] * w), round(y + found[1] * h), found[2])
    spot.seen_in = next((str(line["text"]) for line in lines if found[2] in str(line["text"]) and abs(line["y"] + line["h"] / 2 - found[1]) < 0.001), found[2])  # the whole line
    return spot


def page_is_told() -> bool:
    """Does the browser in front tell what is on its page? (True in every other app.)"""
    return not front_browser() or getattr(D.seen, "on_page", 1) > 0


_NO_NAME = {"", "the", "a", "an", "of", "in", "on", "at", "to", "for", "and", "button", "link", "icon", "field", "box", "menu", "tab"}


def sounds_like(description: str, elements) -> Spot | None:
    """The one control whose name differs from what was heard in a single word that begins the same: "Fix body" for "Fix both"
    (2026-12-25, 2.9 s through Haiku). Never one that sends, deletes or pays, and never one of two."""
    want, found = plain_words(description), {}
    if not 2 <= len(want) <= 5:
        return None
    for e in elements:
        name = plain_words(e.name or "")
        if not e.visible or not e.enabled or e.role not in CONTROL_ROLES or len(name) != len(want):
            continue
        other = [(a, b) for a, b in zip(want, name) if a != b]
        if len(other) == 1 and min(map(len, other[0])) >= 4 and other[0][0][:2] == other[0][1][:2] and abs(len(other[0][0]) - len(other[0][1])) <= 2 \
                and not re.search(r"\d", "".join(other[0])) and not _SUBMITS.match(" ".join(name)) and not set(name) & (_WEIGHTY | {"all", "everything", "account", "accounts"}):
            found.setdefault(" ".join(name), e)
    if len(found) != 1:
        return None
    e = next(iter(found.values()))
    return Spot(*e.center, e.name, e.role, tuple(e.box))


def as_shown(window: Any) -> bool:
    """Is this the very window Claude was shown last, and nothing opened or done since? Then nothing in it is still on its way: what is not there
    now does not come (2026-12-31: "click Images" on such a page was looked for for 3.1 and 8.2 s before Claude heard of it)."""
    if window is None or time.monotonic() - max(OPENED[0], WORKED["at"]) < 4:
        return False
    try:
        shown = json.loads(LOOK_FILE.read_text())
        if shown.get("pid") != window.pid or shown.get("title") != page_title(window.title) or still_loading(window.title):
            return False
        return float(shown["t"]) - float(opened_last().get("at") or 0) > 3  # (it was on the screen for a moment already when it was read)
    except (OSError, ValueError, TypeError, KeyError):
        return False


def further_on(description: str) -> Spot | None:
    """What is called so beyond the visible part of the page: it is brought into view."""
    try:
        found = PAGE.by_name(description)
    except LookupError:
        return None  # (it does not come into view)
    except Exception as exc:
        print(f"(the page could not be searched: {type(exc).__name__}: {exc})", file=sys.stderr)
        return None
    if found is None:
        return None
    c, _ = found
    return Spot(c.box[0] + c.box[2] // 2, c.box[1] + c.box[3] // 2, c.name, {"AXLink": "link", "AXButton": "button"}.get(c.role, "textbox" if c.role.startswith("AXText") else "other"), tuple(c.box))


def find_spot(description: str, wait: float | None = None, changed: bool = False) -> Spot:
    """Find a control by its words in the accessibility tree, waiting a little for pages that load.
    changed: a step before it clicked or typed here, so what is missing has probably gone (2026-12-22: "click Next"
    after a prompt that had already gone on took 5.5 s, 3 of them in the picture search)."""
    description = description.strip()
    if m := re.fullmatch(r"[\"“‘']([^\"“”]+)[\"”’']((?: \w+){0,2})", description):  # (click "Save" button: the marks are not on the screen, and took 8.9 s to be looked for, 2027-01-01)
        description = (m[1] + m[2]).strip()
    if m := re.fullmatch(r"#(\d+)", description):
        return _spot_for_id(int(m.group(1)))
    if m := re.fullmatch(r"(?:click )?(?:at )?\(?(\d+)\s*,\s*(\d+)\)?", description):
        return _from_picture(int(m.group(1)), int(m.group(2)))
    if not changed and (spot := AHEAD.spot(description)) is not None:
        return spot
    end = time.monotonic() + (wait if wait is not None else 2.5 if MCP_MODE else 1.0)
    home, tried, untold, read, far = D.target(), False, 0, False, False
    shown = MCP_MODE and wait is None and not changed and as_shown(home)

    def same_app() -> None:
        """You may have gone to another app while it searched: nothing there is meant (2026-12-22: "click Save" searched for
        three minutes, pressing Esc all the while, and then clicked a Save in the Claude app)."""
        now = D.target()
        if not changed and home is not None and now is not None and now.pid != home.pid:
            raise LookupError(f"{now.app} came to the front while looking for {description!r} in {home.app}: nothing was "
                              "clicked. The person is busy there: do nothing more, and say in one line what is left")

    while True:
        same_app()
        snap = D.snapshot()
        elements = snap.elements
        same_app()
        spot = _best_match(description, elements)
        if _CROSS.fullmatch(description) and (spot is None or not re.fullmatch(r"(?:the )?(?:close|dismiss)(?: button)?", description, re.I)) \
                and (spot is None or not same_words(spot.name, description)):
            spot = _the_cross(elements)
        if spot is not None:
            return spot
        if not tried:  # Safari's favourites may be over the page: close them once, and look at the page
            tried = True
            if MAC.close_panel():
                continue
        if not far and (time.monotonic() > end - 0.3 or not changed and time.monotonic() - OPENED[0] > 4):  # (a page just opened, or left by a click, may still be the old one)
            far = True
            if (c := further_on(description)) is not None:
                return c
        if (icon_called(description) is not None or re.search(r"\w \W*(?:icon|symbol|logo)\W*$", description, re.I)) and time.monotonic() > end - (2.0 if MCP_MODE else 0.6):
            raise LookupError(f"could not find one {description!r} by its name: an icon says what it is only to the eye")
        untold, read = 0 if page_is_told() and not tells_nothing(snap, getattr(home, "box", None)) else untold + 1, False
        if untold > 1:  # (once is a page that is just loading)
            spot, read = read_spot(description), True
            same_app()
            if spot is not None:
                return spot
            if untold > 2 and page_is_told() and home is not None and not changed and time.monotonic() - OPENED[0] > 8 and LIVE.quiet(home.pid, 1.0):
                break  # read twice, and nothing moves in it: it is not there
        if time.monotonic() >= end:
            break
        if shown and _best_match(description, elements, enabled=False) is None:
            if not read:
                spot, read = read_spot(description), True
                same_app()
                if spot is not None:
                    return spot
            if (now := D.target()) is not None and home is not None and (now.id, now.title) == (home.id, home.title):
                if (spot := _best_match(description, elements := D.snapshot().elements)) is not None:  # (it may just have been drawn anew)
                    return spot
                break
            shown = False
        window = D.target() if EYES is not None and not MCP_MODE else None
        if window is not None and time.time() - EYES.last_change(window.pid, window.box) > 1.0:
            break  # nothing is loading: looking again finds the same
        if changed and MCP_MODE and (now := D.target()) is not None and LIVE.quiet(now.pid, 0.4):
            break
        time.sleep(0.25)
    if (greyed := _best_match(description, elements, enabled=False)) is not None:
        raise LookupError(f"{greyed.name!r} is greyed out (disabled) right now")
    if not far and (c := further_on(description)) is not None:
        return c
    if changed and any(_norm(name) == _norm(description) for _, name, _ in known_look().values()):
        raise LookupError(f"{description!r} is no longer on screen: a step before may have done that already")
    spot = None if read else read_spot(description)
    same_app()
    if spot is None and not MCP_MODE:
        spot = sounds_like(description, elements)
    if spot is not None:
        return spot
    # (Claude gets a picture with this, where what has no name has a number. Until 2026-12-29 localdive's own picture search came first: up to 12 s, and it never found a thing.)
    raise LookupError(f"could not find {description!r} on screen")


ORDINALS = {"first": 1, "1st": 1, "top": 1, "one": 1, "second": 2, "2nd": 2, "two": 2, "third": 3,
            "3rd": 3, "three": 3, "fourth": 4, "4th": 4, "four": 4, "fifth": 5, "5th": 5, "five": 5,
            "last": -1}
_NTH_VIDEO = re.compile(r"^(?:click|open|play|watch|tap|select|start|go to)(?: on)? (?:the )?(?:(first|1st|top|second|"
                        r"2nd|third|3rd|fourth|4th|fifth|5th|last) (?:video|result|one|link)|video (?:number )?"
                        r"(one|two|three|four|five|[1-5]))(?: that (?:comes|came|shows|showed) up| in the list| on "
                        r"(?:the )?(?:page|screen|youtube)| there)?$", re.I)
_LENGTH = re.compile(r"\b\d+ (?:hours?|minutes?|seconds?)(?:,? \d+ (?:minutes?|seconds?))*\s*$", re.I)


def nth_video(n: int) -> Spot:
    """The n-th video on a YouTube page (-1: the last one shown), skipping ads, channels and
    Shorts: YouTube names each video's title link "<title> <length>" ("FIRST CHESS UPDATE IN 2000
    YEARS 25 minutes"); ads, channels and Shorts have no length. The reader keeps only what is on
    screen, so it scrolls down until the n-th has shown, counting the videos it has passed."""
    window = D.target()
    # a YouTube search just opened may not be in front yet; with nothing opened there is nothing to wait for
    end = time.monotonic() + (4.0 if time.monotonic() - OPENED[0] < 8 else 0.0)
    while (window is None or "youtube" not in window.title.lower()) and time.monotonic() < end:
        time.sleep(0.1)
        window = D.target()
    if window is None or "youtube" not in window.title.lower():
        raise LookupError("the window in front is not YouTube")
    if EYES is not None:  # results still arriving move the list: clicking then hit the channel (2026-12-21)
        end = max(end, time.monotonic())
        while time.monotonic() < end + 2.0 and time.time() - EYES.last_change(window.pid, window.box) < 0.4:
            time.sleep(0.05)
    names: list[str] = []  # videos seen so far, in page order
    for attempt in range(12):
        end = time.monotonic() + (1.5 if attempt == 0 else 0.6)
        while True:
            visible = sorted((e for e in D.snapshot().elements if e.role == "link" and _LENGTH.search(e.name or "")),
                             key=lambda e: (e.center[1], e.center[0]))
            if visible or time.monotonic() > end:
                break
            time.sleep(0.2)
        for e in visible:
            if e.name not in names:
                names.append(e.name)
        want = (visible[-1].name if visible else None) if n < 0 else (names[n - 1] if len(names) >= n else None)
        pick = next((e for e in visible if e.name == want), None)
        if pick is not None:
            x, y = pick.center
            if y >= window.box[1] + 150:  # not under the browser's toolbar and YouTube's header
                return Spot(x, y, pick.name, "link")
            D.actuator.scroll("up", 2)
        else:
            D.actuator.scroll("down", 3)  # less than a window, so no video is skipped
        time.sleep(0.35)
    raise LookupError(f"found {len(names)} videos on the page")


def _from_picture(px: int, py: int) -> Spot:
    """Pixel coordinates in the last screenshot -> the units the mouse uses."""
    if D.last_shot is None:
        raise LookupError("take a screenshot first, or click by words or #id")
    factor, origin, scale = D.last_shot
    return Spot(round((px / factor + origin[0]) / scale), round((py / factor + origin[1]) / scale),
                f"({px}, {py})")


# ---------------------------------------------------------------- Blender

BLENDER_FILE = Path(__file__).resolve().with_name("blackbird-blender.py")
BLENDER_SOCKET = Path(os.environ.get("BLACKBIRD_BLENDER_SOCKET") or Path(__file__).resolve().with_name("live") / "blender.sock")
_DRAWS = re.compile(r"\b(?:blender|3-?\s?d|three d)\b", re.I)


_POINTS = re.compile(r"\b(?:this|that|these|those|it|him|her|them|screen|page|picture|photo|image|here|shown|selected)\b", re.I)


class Blender:
    """The line to blackbird's helper inside Blender (blackbird-blender.py): what is there, where it is, movements."""

    def __init__(self) -> None:
        self.note = ""
        self.left_at = -1e9  # when you went to another app while something was being built
        self.on_start = lambda: None  # Minds.get_ready: Opus wakes up while Blender does

    def ask(self, timeout: float = 90.0, **what: Any) -> dict[str, Any]:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
            conn.settimeout(timeout)
            conn.connect(str(BLENDER_SOCKET))
            conn.sendall((json.dumps(what) + "\n").encode())
            return json.loads(conn.makefile("r", encoding="utf-8").readline() or '{"ok": false, "error": "Blender closed"}')

    def alive(self) -> bool:
        try:
            return bool(self.ask(timeout=1.0, op="ping").get("ok"))
        except (OSError, ValueError):
            return False

    def start(self) -> None:
        """Open Blender with the helper inside. One that is already open without it stays as it is."""
        path = find_app("blender")
        if path is None:
            raise LookupError("Blender is not installed")
        already = subprocess.run(["pgrep", "-x", "Blender"], stdout=subprocess.DEVNULL, check=False).returncode == 0
        if self._since_start() < (30 if already else 5):
            return  # it is on its way, perhaps opened by blackbird's other process: a second one would come up
        try:
            self._marker().parent.mkdir(exist_ok=True)
            self._marker().touch()
        except OSError:
            pass
        self.on_start()
        self.note = "Your open Blender was started without blackbird, so this is a second one." if already else ""
        subprocess.run(["open", *(["-n"] if already else []), path, "--args", "--python", str(BLENDER_FILE)], check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    @staticmethod
    def _marker() -> Path:
        """Touched when blackbird or its tool server opens Blender, so that each knows of the other."""
        return Path(BLENDER_SOCKET).with_name("blender-opened")

    def _since_start(self) -> float:
        try:
            return time.time() - self._marker().stat().st_mtime
        except OSError:
            return 1e9

    def coming(self) -> bool:
        """Was it opened by blackbird just now? Its window takes a few seconds."""
        return self._since_start() < 30

    def ready(self, seconds: float = 40.0) -> None:
        if not self.alive():
            self.start()
            if _until(self.alive, seconds) is None:
                raise RuntimeError("Blender did not start")

    def to_front(self) -> None:
        if front_owner()[0] != "Blender":
            subprocess.run(["open", find_app("blender")], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    @staticmethod
    def keep(code: str, result: dict[str, Any]) -> None:
        """The newest lists of steps stay in live/blender-scripts.txt (on this Mac only): without them something
        that went wrong could not be looked into."""
        path = Path(BLENDER_SOCKET).with_name("blender-scripts.txt")
        try:
            old = path.read_text() if path.exists() else ""
            said = f"{result.get('error') or str(result.get('done', 0)) + ' steps done'} · {result.get('ms', 0) / 1000:.1f} s of hand work"
            how = "".join(f"#   {line}\n" for line in result.pop("how", []))
            path.write_text(old[-60_000:] + f"# --- {time.strftime('%Y-%m-%d %H:%M:%S')} · {said}\n{how}{code.rstrip()}\n\n")
        except OSError:
            pass

    def scene(self, request: str) -> str:
        """What is in Blender now, for a request that is about it."""
        app, title = in_front()
        if app != "Blender" and not wants_drawing(request, app, title):
            return ""
        try:
            found = self.ask(timeout=0.6, op="scene")
        except (OSError, ValueError):
            return ""
        if found.get("start"):
            return "(Blender is open, with nothing drawn yet.)\n"
        return "(In Blender now: " + "; ".join(found.get("objects") or ["nothing"])[:2500] + ")\n"


BLENDER = Blender()


class Build:
    """Building by hand: the steps go to blackbird-hands.py, which presses Blender's keys and clicks in its window.

    One process does it, so that a list of steps can begin while it is still being written: blackbird itself sees the words
    as they come (part), and the tool server hands it the finished list over live/hands.sock (build). Without blackbird
    running, the tool server has hands of its own.
    """

    def __init__(self) -> None:
        self.builder: Any = None
        self.lock = threading.Lock()
        self.away = False  # you went to another app: nothing more is built, by whatever call, until your next request

    def hands(self) -> Any:
        with self.lock:
            if self.builder is None:
                import importlib.util
                spec = importlib.util.spec_from_file_location("blackbird_hands", Path(__file__).resolve().with_name("blackbird-hands.py"))
                module = sys.modules["blackbird_hands"] = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
                line = Line()
                hand = module.TestHand(line.ask) if os.environ.get("BLACKBIRD_TEST_HANDS") else module.MacHand(lambda: front_owner()[1], self.layout, PANEL)
                self.builder = module.Builder(lambda stopped: module.Hands(line.ask, hand, stopped, lambda code: line.ask(op="run", code=code)), self.ready, stopped_since)
            return self.builder

    @staticmethod
    def layout() -> dict[str, tuple[int, int]]:
        try:
            keys = D.actuator.backend._layout()
            return {c: place for c, place in keys.items() if len(c) == 1 and c.isalpha() and c == c.lower() and not place[1]}  # letters: Blender takes digits by their key
        except Exception:  # then US key codes
            return {}

    @staticmethod
    def ready() -> None:
        """Blender open, with its window in front."""
        if not os.environ.get("BLACKBIRD_TEST_HANDS") and not may_control():
            raise NotAllowed
        BLENDER.ready()
        if not BLENDER.ask(timeout=5.0, op="ping").get("hands"):
            raise RuntimeError("this Blender was opened before blackbird was updated: save your work there, quit Blender, and ask again")
        if os.environ.get("BLACKBIRD_TEST_HANDS"):
            return
        BLENDER.to_front()
        if _until(lambda: front_owner()[0] == "Blender", 6.0) is None:
            raise RuntimeError("Blender did not come to the front")

    def part(self, key: str, steps: str) -> bool:
        """The steps written so far. True: you went to another app, so nothing more is built."""
        try:
            self.away = self.away or bool(self.hands().part(key, steps))
        except (OSError, RuntimeError):
            pass  # build() says what is wrong
        return self.away

    def welcome(self) -> None:
        """You ask for something: Blender may come to the front again."""
        self.away = False
        if self.builder is not None:
            self.builder.forget()

    def run(self, steps: str) -> dict[str, Any]:
        if self.away and not self.hands().cut_off():
            return {"ok": False, "left": True, "done": 0, "ms": 0, "front": "Blender", "error": "Not begun: the person went to another app. Do nothing more now."}
        result = self.hands().run(steps)
        self.away = self.away or bool(result.get("left"))
        try:
            result["objects"] = BLENDER.ask(timeout=3.0, op="scene").get("objects")
        except (OSError, ValueError):
            pass
        BLENDER.keep(steps, result)
        if BLENDER.note:
            result["note"], BLENDER.note = BLENDER.note, ""
        return result

    def build(self, steps: str) -> dict[str, Any]:
        """From the tool server: blackbird has begun with these steps already; it finishes them."""
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
                conn.settimeout(300)
                conn.connect(str(self.address()))
                conn.sendall((json.dumps({"steps": steps}) + "\n").encode())
                return json.loads(conn.makefile("r", encoding="utf-8").readline())
        except (OSError, ValueError):
            return self.run(steps)

    @staticmethod
    def address() -> Path:
        return Path(BLENDER_SOCKET).with_name("hands.sock")

    def listen(self) -> None:
        """In blackbird itself: take finished lists from the tool servers (Haiku's and Opus's)."""
        path = self.address()
        try:
            path.parent.mkdir(exist_ok=True)
            path.unlink(missing_ok=True)
            server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            was = os.umask(0o177)
            try:
                server.bind(str(path))
            finally:
                os.umask(was)
            server.listen(4)
        except OSError:
            return

        def serve_one(conn: socket.socket) -> None:
            with conn:
                try:
                    steps = json.loads(conn.makefile("r", encoding="utf-8").readline())["steps"]
                    result = self.run(steps)
                except (OSError, ValueError, KeyError):
                    return
                except Exception as exc:
                    result = {"ok": False, "done": 0, "error": f"Blender: {exc}"}
                try:
                    conn.sendall((json.dumps(result) + "\n").encode())
                except OSError:
                    pass

        def accept() -> None:
            while True:
                try:
                    conn, _ = server.accept()
                except OSError:
                    return
                threading.Thread(target=serve_one, args=(conn,), daemon=True).start()
        threading.Thread(target=accept, daemon=True).start()


class Line:
    """One open line to the helper: the hands ask it many times a second."""

    def __init__(self) -> None:
        self.file: Any = None
        self.lock = threading.Lock()

    def ask(self, **what: Any) -> dict[str, Any]:
        with self.lock:
            for fresh in (False, True):
                try:
                    if self.file is None:
                        conn = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                        conn.settimeout(60)
                        conn.connect(str(BLENDER_SOCKET))
                        self.file = conn.makefile("rw", encoding="utf-8")
                        conn.close()  # the file keeps it open
                    self.file.write(json.dumps(what) + "\n")
                    self.file.flush()
                    if answer := self.file.readline():
                        return json.loads(answer)
                    raise OSError("Blender closed")
                except OSError:
                    self.file = None
                    if fresh:
                        raise
        raise OSError("Blender closed")


BUILD = Build()


_WHO = (r"(?:it|him|her|them|they|he|she|this|that|everyone|everybody|(?:both|all)(?: of (?:them|the \w+))?|"
        r"both (?:the )?\w+|(?:the|my|our) (?:two )?\w+)")
_OWN = r"(?:its|his|her|their|the)"
_MOVES = [(re.compile(rf"(?:{said})"), move) for said, move in (
    (r"(?:do(?:ing)? )?(?:a |some |the )?(?:break ?danc(?:e|ing)|head ?spins?)", "breakdance"),
    (rf"(?:do(?:ing)? )?(?:a |the )?head ?stands?|stand(?:ing)? on {_OWN} heads?", "headstand"),
    (rf"(?:do(?:ing)? )?(?:a |the )?hand ?stands?|stand(?:ing)? on {_OWN} hands", "handstand"),
    (r"(?:do(?:ing)? )?(?:a |some |its |his |her |their )?(?:little |happy |funny |crazy )?danc(?:e|ing)|disco", "dance"),
    (r"(?:go (?:for )?|take )?(?:a )?walk(?:ing)?|march(?:ing)?", "walk"),
    (r"(?:go )?(?:run(?:ning)?|jog(?:ging)?|sprint(?:ing)?)", "run"),
    (r"(?:jump(?:ing)?|hop(?:ping)?|bounc(?:e|ing))(?: up and down| up)?", "jump"),
    (r"(?:do(?:ing)? )?(?:a |some )?back ?flips?", "backflip"),
    (r"(?:do(?:ing)? )?(?:a |some )?(?:front ?)?(?:flips?|somersaults?)|flip(?:ping)?", "flip"),
    (r"(?:do(?:ing)? )?(?:a |some )?cart ?wheels?", "cartwheel"),
    (r"(?:spin(?:ning)?|twirl(?:ing)?|rotat(?:e|ing))(?: in circles)?|turn(?:ing)? in circles", "spin"),
    (rf"wav(?:e|ing)(?: (?:at|to) (?:me|us|everyone|everybody))?(?: {_OWN} (?:hands?|arms?))?|say(?:ing)? (?:hi|hello|bye|goodbye)", "wave"),
    (rf"clap(?:ping)?(?: {_OWN} hands)?", "clap"),
    (rf"(?:raise|lift|put(?: up)?) (?:{_OWN} )?(?:hands?|arms?)(?: up)?|(?:hands?|arms?) up", "raise"),
    (rf"(?:lower|put(?: down)?) (?:{_OWN} )?(?:hands?|arms?)(?: down)?|(?:hands?|arms?) down", "lower"),
    (rf"kick(?:ing)?(?: {_OWN} (?:leg|foot))?", "kick"),
    (r"punch(?:ing)?|box(?:ing)?", "punch"),
    (r"(?:have a )?(?:fight(?:ing)?|wrestl(?:e|ing))(?: (?:with |against )?(?:each other|one another))?", "fight"),
    (r"(?:hug(?:ging)?|cuddl(?:e|ing)|embrac(?:e|ing))(?: (?:each other|one another))?", "hug"),
    (rf"nod(?:ding)?(?: {_OWN} heads?)?|say(?:ing)? yes", "nod"),
    (rf"shak(?:e|ing) {_OWN} heads?|say(?:ing)? no", "no"),
    (r"shak(?:e|ing)(?: it)?|trembl(?:e|ing)|shiver(?:ing)?|wiggl(?:e|ing)|vibrat(?:e|ing)", "shake"),
    (r"(?:take a )?bow(?:ing)?(?: down)?", "bow"),
    (r"sit(?:ting)?(?: down)?|take a seat", "sit"),
    (r"(?:lie|lay|lying)(?: down)?|(?:go to )?sleep(?:ing)?|fall asleep", "lie"),
    (r"(?:fall(?:ing)?|topple)(?: down| over)?(?: on(?:to)? the (?:ground|floor))?|collapse|faint", "fall"),
    (r"(?:(?:get|be|fall|break|go|burst|shatter|smash|explode) )?(?:crushed|smashed|destroyed|broken|shattered|apart|to pieces|"
     r"in(?:to)? pieces)(?: in(?:to)? (?:small |tiny |many |little )?pieces)?|explode|shatter|(?:break|shatter|burst) into pieces", "crush"),
    (r"(?:get |be |come )?(?:re)?assembled?|(?:come|get|go) back together", "assemble"),
    (r"fly(?:ing)?|hover(?:ing)?|float(?:ing)?", "fly"),
    (r"(?:take|lift|blast) ?off|launch", "takeoff"),
    (r"driv(?:e|ing)", "drive"),
    (r"swing(?:ing)?", "swing"), (r"sway(?:ing)?|rock(?:ing)?", "rock"), (r"roll(?:ing)?", "roll"))]
_HOW = (r"(?:,? (?:now|again|please|too|together|for me|for us|for (?:a|some) (?:bit|while|time)|forever|continuously|non ?-?stop|around|in place|"
        r"happily|a lot|a bit|a little|in circles|(?:(?:very|really|super|much|a bit|a little) )?(?:fast(?:er)?|quick(?:ly|er)?|slow(?:ly|er)?)))*")
_LET = re.compile(rf"(?:(?:now|and|then|so|okay|ok|also|i want|i'd like|i would like) )*(?P<let>(?:let|make|have|get|tell|ask|want|can|could|may|should) )?"
                  rf"(?:(?P<who>{_WHO}) )?(?P<can>(?:can|could|should|must|will|has to|to|also|both|all|start|starts|begin|begins|keep|keeps) )*"
                  rf"(?P<what>.+?)(?: (?P<way>around|round|to|towards|over to|up to|with|against) (?P<goal>{_WHO}))?(?P<how>{_HOW})")
_PIECES = re.compile(rf"(?:(?P<break>crush|smash|shatter|explode|blow up|destroy|break) (?P<a>{_WHO})(?: (?:apart|up|in(?:to)? (?:\w+ )?pieces|to pieces))?|"
                     rf"(?:reassemble|rebuild|assemble) (?P<b>{_WHO})|put (?P<c>{_WHO}) (?:back )?together|launch (?P<d>{_WHO}))(?: again| now| please)*")
_COUNT = {"another": 1, "one": 1, "a": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "ten": 10, "2": 2, "3": 3, "4": 4, "5": 5, "10": 10}
_MORE = re.compile(r"(?:(?:make|create|add|draw|build|give me|i want|get|show)(?: me| us)? )?(?:another(?: one| copy)?|(?P<n>one|two|three|four|five|six|ten|\d+) more)"
                   rf"(?: (?!(?:of|for|and|with|one|copy|tab|window|page|desktop|space|file|folder|chat|project|app|time|step)\b)(?P<noun>\w+)| of (?P<of>{_WHO}))?(?: (?:next to|beside) (?:it|him|her|them))?|"
                   rf"(?:duplicate|clone) (?P<it>{_WHO})")
_VIEWS = {"above": "top", "behind": "back"}


def blender_said(low: str) -> tuple[str, str] | None:
    """(what it is, the script for it) for what Blender can do at once: movements, one more, views.

    "Let it dance" took Haiku 2 to 10 s, and it wrote a new dance each time (2026-12-22). When the figure
    meant is not there, the script fails and Haiku gets the request.
    """
    low = low.strip(" ,.!?")
    if low == "stop" or re.fullmatch(r"(?:stop|pause|freeze|hold|end)(?: (?:it|them|him|her|the|all|this|that|these|of|dance|animation|animations|movement|movements|nonsense|fight|"
                    r"dancing|moving|walking|running|jumping|spinning|fighting|flying|waving|shaking|rotating))+|freeze|pause|(?:stand|hold|stay) still", low):
        return "stand still", "stop()"
    if re.fullmatch(r"(?:play|resume|continue|start)(?: (?:it|the animation|animation|dancing|moving|again))+|play|(?:keep|go on) (?:going|dancing|moving)", low):
        return "play", "play()"
    if m := re.fullmatch(r"(?:(?:show|let me see|view|look at)(?: me)?(?: it| them| him| her| the \w+)? )?(?:from |in )?(?:the )?"
                         r"(top|above|front|side|left|right|back|behind)(?: side| view)?", low):
        if low != m.group(1) and not re.fullmatch(r"(?:the )?(?:left|right|back)(?: side)?", low):
            view = _VIEWS.get(m.group(1), m.group(1))
            return f"{view} view", f"show(view={view!r})"
    if m := re.fullmatch(r"(?:zoom|move|go|come) (in|out|closer|away)(?: (?:a bit|a little|more|on (?:it|them)))*", low):
        return low, f"closer({1.5 if m.group(1) in ('in', 'closer') else 0.67})"
    if re.fullmatch(r"(?:clear|erase|delete|remove|wipe) (?:everything|it all|all(?: of (?:it|them|this))?|the (?:scene|drawing|canvas|whole thing))(?: now)?", low):
        return "clear the drawing", "clear()"
    if m := re.fullmatch(rf"make (?P<who>{_WHO}) (?:a (?:bit|little|lot) |much |even |way )?(?P<how>bigger|larger|smaller|twice as big|half (?:the|its|his|her) size)", low):
        by = {"bigger": 1.4, "larger": 1.4, "smaller": 0.7, "twice as big": 2}.get(m.group("how"), 0.5)
        return low.removeprefix("make "), f"resize(figure({m.group('who')!r}), {by})"
    if m := re.fullmatch(rf"(?:(?:make|let) )?(?:{_WHO} )?(?:go |move |dance |do (?:it|that) )?(?:(?:a bit|a little|much|even) )?(faster|slower|quicker)", low):
        return low, f"tempo({0.6 if m.group(1) == 'slower' else 1.7})"
    if m := _PIECES.fullmatch(low):
        who = m.group("a") or m.group("b") or m.group("c") or m.group("d")
        what = "crush" if m.group("a") else "takeoff" if m.group("d") else "assemble"
        who = "it" if re.fullmatch(r"(?:all |the )*(?:pieces|parts)", who) else who
        return f"{what} {who}", f"do({who!r}, {what!r})"
    if (m := _MORE.fullmatch(low)) and (m.group("it") or "duplicate" not in low):
        noun = m.group("noun")
        who = m.group("of") or m.group("it") or (f"the {noun}" if noun else "it")
        count = _COUNT.get(m.group("n") or "another", 0) or min(20, int(m.group("n")) if (m.group("n") or "").isdigit() else 1)
        return f"{'one' if count == 1 else count} more", f"another({who!r}, {count})"
    m = _LET.fullmatch(low)
    if m is None:
        return None
    what, way, goal = m.group("what"), m.group("way"), m.group("goal")
    if on := re.fullmatch(rf"(hug|hugging|fight|fighting) (?!each other|one another)({_WHO})", what):
        what, way, goal = on.group(1), "with", on.group(2)
    side = re.search(r"\b(left|right|both)(?= (?:of )?(?:(?:its|his|her|their|the) )?(?:hand|arm|leg|foot|feet))", what)
    what = re.sub(r"\b(?:left|right|both) (?:of )?(?=(?:(?:its|his|her|their|the) )?(?:hand|arm|leg|foot|feet))", "", what)
    if side is None and re.search(r"(?:hands|arms)\b", what):
        side = re.search("both", "both")
    move = next((move for said, move in _MOVES if said.fullmatch(what)), None)
    if move is None:
        return None
    who, how = m.group("who"), m.group("how") or ""
    if who is None and not (m.group("can") or move in {"dance", "breakdance", "headstand", "handstand", "walk", "jump", "backflip", "flip",
                                                       "cartwheel", "wave", "raise", "lower"} or what.startswith(("do ", "a "))):
        return None  # "run", "roll", "fight": said of nobody
    who = who or "it"
    more = f", side={(side.group(1) if side.groups() else 'both')!r}" if side else ""
    if goal:
        if goal in ("me", "us") or (move in ("fight", "hug")) != (way in ("with", "against")) or move not in ("walk", "run", "fly", "drive", "fight", "hug"):
            return None
        more += f", {'around' if way in ('around', 'round') else 'to'}={goal!r}"
    elif move in ("fight", "hug") and who in ("it", "they"):
        who = "them"
    if fast := re.search(r"(fast|quick)|(slow)", how):
        more += f", speed={1.7 if fast.group(1) else 0.6}"
    return f"{move} ({who})", f"do({who!r}, {move!r}{more})"


_DRAWN = re.compile(r"\b(?:(?:draw|make|create|build|model|sketch|design|add|put|want)(?: me| us| in 3-?d| in blender)*|and|then) (?:a|an|one)\s+"
                    r"([a-z' -]+?)(?=\s+(?:with|and|in|on|that|which|next|beside|wearing|holding|doing|sitting|standing|for|near|under|of|from|at|using|by|to|then)\b|[,.!?]|$)", re.I)


def drawn_names(request: str) -> list[str]:
    """What a request to draw makes: "draw a funny snowman and a dog" → snowman, dog."""
    return [m.split()[-1].lower() for m in _DRAWN.findall(request) if m.split()]


def hold_blender() -> None:
    """"Stop", with nothing of blackbird's running: what moves in Blender stands still."""
    if _front_app() == "blender":
        try:
            _in_blender("stop()")
        except (RuntimeError, LookupError):
            pass


def _by_hand(code: str) -> str:
    """The steps for the hands, when this is building and not a movement or a look at it."""
    if code == "clear()":
        return "clear"
    if m := re.fullmatch(r"resize\(figure\('([\w ]+)'\), ([\d.]+)\)", code):
        return f"grow {m.group(2)} {m.group(1)}"
    if m := re.fullmatch(r"another\('([\w ]+)', (\d+)\)", code):
        return f"more {m.group(2)} {m.group(1)}"
    return ""


def _in_blender(code: str) -> None:
    if steps := _by_hand(code):
        if not BLENDER.alive():
            raise RuntimeError("this Blender was opened without blackbird")
        BUILD.welcome()
        result = BUILD.build(steps)
        if not result.get("ok"):
            raise LookupError(re.sub(r"^\d+ of \d+ steps did not work, all others did: `[^`]*`: ", "", str(result.get("error"))))
        return
    try:
        result = BLENDER.ask(timeout=8.0, op="run", code=code)
    except (OSError, ValueError):
        raise RuntimeError("this Blender was opened without blackbird") from None
    if not result.get("ok"):
        raise LookupError(re.sub(r"^line \d+: \w+: | \(the \d+ statements.*$", "", str(result.get("error"))))


def script_so_far(raw: str) -> str:
    """The steps in a tool call's JSON that is still being written."""
    m = re.search(r'"steps"\s*:\s*"((?:[^"\\]|\\.)*)', raw, re.S)
    if m is None:
        return ""
    try:
        return json.loads('"' + m.group(1) + '"', strict=False)
    except ValueError:  # cut in the middle of an escape such as \u00e9
        try:
            return json.loads('"' + re.sub(r"\\(?:u[0-9a-fA-F]{0,3})?$", "", m.group(1)) + '"', strict=False)
        except ValueError:
            return ""


# ---------------------------------------------------------------- fast actions

ANSWER: list[str] = []  # what a fast command has to say ("It's 4:10 PM.")


class Step:
    """One action. kind and data let the MCP server judge it before running it."""

    def __init__(self, label: str, run, opens_app: str | None = None, kind: str = "",
                 data: Any = None) -> None:
        self.label, self.run, self.opens_app = label, run, opens_app
        self.kind, self.data = kind, data
        self.browser: str | None = None  # for a web address: the browser the command named
        self.here = False  # for a web address: load it in the tab in front (a search on that site)
        self.own_tab = False  # ... or never there: it was asked for in a new tab
        self.pointed = False  # for a search: "there", "in that tab"


OPENED = [-1e9]  # when an address was last opened: its page may still be on its way


def _open(target: str, app: str | None = None) -> None:
    OPENED[0] = time.monotonic()
    subprocess.run(["open", "-a", app, target] if app else ["open", target], check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _open_app(path: str) -> None:
    if Path(path).stem == "Blender" and not BLENDER.alive():
        BLENDER.start()
        return
    subprocess.run(["open", path], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _volume(level: int | None = None, delta: int = 0, mute: bool | None = None) -> None:
    if mute is not None:
        script = f"set volume output muted {'true' if mute else 'false'}"
    elif level is not None:
        script = f"set volume output volume {max(0, min(100, level))}"
    else:
        script = (f"set volume output volume ((output volume of (get volume settings)) + {delta})")
    subprocess.run(["osascript", "-e", script], check=True)


def _keys(text: str) -> list[str] | None:
    """'cmd+shift+t', 'command t', 'enter', 'escape' -> key list, or None."""
    t = text.lower().strip().strip("\"'")
    for word, key in KEY_WORDS.items():
        t = re.sub(rf"\b{word}\b", key, t)
    parts = [p for p in re.split(r"\s*\+\s*|\s+", t) if p]
    known = {"shift", "ctrl", "alt", "cmd", "fn", "enter", "tab", "space", "backspace", "delete",
             "esc", "left", "right", "down", "up", "home", "end", "page_up", "page_down",
             "caps_lock"} | {f"f{i}" for i in range(1, 21)}
    if not parts or len(parts) > 4:
        return None
    if all(p in known or len(p) == 1 for p in parts):
        return parts
    return None


def _press(keys: list[str]) -> Step:
    if keys[-1:] in (["end"], ["home"]) and {"cmd", "ctrl"} & set(keys):  # ctrl+end, as on Windows: the end of the text
        keys = [*("cmd" if k == "ctrl" else k for k in keys[:-1]), "down" if keys[-1] == "end" else "up"]
    return Step(f"press {'+'.join(keys)}", lambda: D.actuator.press_keys(keys), kind="keys",
                data=keys)


_CLIP: dict[str, Any] = {"kept": None, "count": -1}  # what was on your clipboard, while it holds a text of ours


def _clipboard() -> Any:
    import AppKit
    return AppKit.NSPasteboard.generalPasteboard()


def paste_text(text: str) -> None:
    """Several lines go in at once: an editor would indent typed code a second time and close its brackets itself, and in a chat
    every Return would send. Your clipboard is put back, where macOS lets blackbird read it without asking you."""
    import AppKit
    board = _clipboard()
    if board.changeCount() != _CLIP["count"]:
        free = not hasattr(board, "accessBehavior") or board.accessBehavior() == 2
        _CLIP["kept"] = [{kind: item.dataForType_(kind) for kind in item.types()} for item in board.pasteboardItems() or []] if free else None
    board.clearContents()
    board.setString_forType_(text, AppKit.NSPasteboardTypeString)
    board.setString_forType_("", "org.nspasteboard.TransientType")  # clipboard histories leave it out
    _CLIP["count"] = count = board.changeCount()
    D.actuator.press_keys(["cmd", "v"])

    def put_back() -> None:
        time.sleep(0.8)
        if board.changeCount() != count or _CLIP["kept"] is None:
            return
        items = []
        for kinds in _CLIP["kept"]:
            item = AppKit.NSPasteboardItem.alloc().init()
            for kind, data in kinds.items():
                if data is not None:
                    item.setData_forType_(data, kind)
            items.append(item)
        board.clearContents()
        board.writeObjects_(items)
        _CLIP["kept"] = None
    threading.Thread(target=put_back, daemon=True).start()


def _type(text: str, enter: bool = False) -> Step:
    def type_it() -> None:
        if "\n" in text:
            paste_text(text)
        else:
            D.actuator.type_text(text)
        if enter:
            D.actuator.press_keys(["enter"])
    return Step(f"type {text!r}" + (" + enter" if enter else ""), type_it, kind="type", data=(text, enter))


_ITS_OWN_DOT = re.compile(r"(?:\.\.|\b(?:[^\W\d]\.){2,}|\b(?:etc|inc|ltd|co|corp|jr|sr|dr|mr|mrs|prof|st|vs)\.)$", re.I)


def _mark(mark: str) -> Step:
    """ "Put a colon after that": the full stop that hearing gave the sentence just typed makes way for it ("exciting.:", 2026-12-24). Only when the app
    tells that it stands just before the cursor: you may have typed or clicked since."""
    def put_it() -> None:
        before = TYPED["text"]
        if len(before) > 1 and before.endswith(".") and (mark == "." or not _ITS_OWN_DOT.search(before)) and time.monotonic() - TYPED["at"] < 60:
            MAC.keys_arrived()
            if MAC.before_cursor() == ".":
                if mark == ".":  # hearing has written it already
                    return
                D.actuator.press_keys(["backspace"])
        D.actuator.type_text(mark)
    return Step(f"type {mark!r}", put_it, kind="type", data=(mark, False))


def _click(target: str, button: str = "left", double: bool = False) -> Step:
    verb = "double click" if double else "right click" if button == "right" else "click"

    def run(spot: Spot | None = None) -> None:
        if spot is None:
            clear_spot(spot := find_spot(target))
        D.actuator.click(spot.x, spot.y, button, double)

    return Step(f"{verb} {target!r}", run, kind="click", data=(target, button, double))


def _hover(target: str) -> Step:
    def run(spot: Spot | None = None) -> None:
        spot = spot or find_spot(target)
        D.actuator.move(spot.x, spot.y)

    return Step(f"hover over {target!r}", run, kind="hover", data=(target,))


def _press_exact(*names: str, only_look: bool = False) -> bool:
    """Press the button with exactly one of these names, if the window in front has it."""
    def called(elements):
        found = {}
        for e in elements:
            if e.visible and e.enabled and e.role in CONTROL_ROLES and e.name:
                found.setdefault(" ".join(plain_words(re.sub(r"\(.*", "", e.name))).strip(), e)
        return next((e for name in names if (e := found.get(" ".join(plain_words(name)))) is not None), None)

    ready = None if only_look else AHEAD.elements()  # read while you paused
    e = called(ready) if ready else None
    if e is None or not AHEAD.there(e):
        e = called(D.snapshot().elements)
    if e is None:
        return False
    if not only_look:
        D.actuator.click(*e.center)
    return True


def _send_it() -> None:
    """ "send it": the Send button, where there is one (Enter only starts a new line in Gmail)."""
    if not _press_exact("Send", "Send message", "Send now", "Send prompt", "Senden", "Nachricht senden", "Envoyer", "Enviar", "Enviar mensaje", "Invia", "Verzenden"):
        D.actuator.press_keys(["enter"])


def _save() -> None:
    """Save: the button of the question on screen, else cmd+s."""
    if MAC.quitting() and (_press_exact("Save", "Save…", "Save All") or _press_written("Save")):
        return
    D.actuator.press_keys(["cmd", "s"])


def _press_written(*names: str) -> bool:
    for name in names:
        if (spot := read_spot(name)) is not None:
            D.actuator.click(spot.x, spot.y, "left", False)
            return True
    return False


def dont_save(wait: float = 0.0) -> bool:
    """Answer "Save changes?" with no. Only ever on your own words. macOS calls that button "Delete"
    for a document that was never saved; that counts only next to a Save button."""
    end = time.monotonic() + wait
    while True:
        if _press_exact("Don't Save", "Discard", "Discard Changes", "Close without Saving"):
            return True
        names = {" ".join(plain_words(e.name)) for e in D.snapshot().elements
                 if e.visible and e.name and e.role in CONTROL_ROLES}
        if {"delete", "cancel", "save"} <= names and _press_exact("Delete"):
            return True
        if not names & {"save", "cancel"} and _press_written("Don't Save", "Discard Changes"):
            return True
        if time.monotonic() >= end:
            return False
        time.sleep(0.2)


def _dont_save() -> None:
    if not dont_save():
        raise LookupError("nothing on screen asks about saving")


_HERE = re.compile(r"\s+(?:in|on|at|from) (?:it|there|here|this|that|this one|this site|this page|the site|"
                   r"the page|that site|that page|(?:this|that|the same|same|the current) (?:tab|page|site|website|window|one))$|\s+(?:for me|please)$", re.I)
_JUST_HERE = re.compile("".join(rf"(?<!\b{word})" for word in ("get go be been out up over down in from is are was were am i'm i’m we're we’re who's who’s he's she's you i we hi hey hello live living stay drive work right know near around "
                                                               "still not always almost already anybody anyone somebody someone nobody everybody everyone help bring take back back:").split()) + r"\s+(?:there|here)$", re.I)


def _load_mac():
    """blackbird-mac.py: desktops, windows, tabs, menus, the system, dragging and drawing."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("blackbird_mac", Path(__file__).resolve().with_name("blackbird-mac.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.S = globals()  # the same names as here, also those defined further down
    return module


MAC = _load_mac()


def _load_pen():
    """blackbird-pen.py: words, lists and arrows on top of the screen."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("blackbird_pen", Path(__file__).resolve().with_name("blackbird-pen.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.S = globals()
    return module


PEN = _load_pen()


def _load_chess():
    """blackbird-board.py: moves on a chess board on the screen."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("blackbird_board", Path(__file__).resolve().with_name("blackbird-board.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.S = globals()
    return module


CHESS = _load_chess()


def _load_page():
    """blackbird-page.py: what a web page holds beyond its visible part."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("blackbird_page", Path(__file__).resolve().with_name("blackbird-page.py"))
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # (its dataclass asks for it)
    spec.loader.exec_module(module)
    module.S = globals()
    return module


PAGE = _load_page()


def _load_ahead():
    """blackbird-ahead.py: what is done before it is sure that you have finished speaking."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("blackbird_ahead", Path(__file__).resolve().with_name("blackbird-ahead.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.S = globals()
    return module.AHEAD


AHEAD = _load_ahead()
LAST: dict[str, Any] = {"pen": False, "reply": "", "at": 0.0}  # what the last request did: a drawing on the screen? an answer?


def _pen(command: str, label: str = "") -> Step:
    return Step(label or f"pen {command}", lambda: print(f"  {PEN.do(command)}", flush=True) if DRY else PEN.do(command), kind="pen", data=command)


def _load_window():
    """blackbird-window.py: blackbird's own window, and keeping it out of the way."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("blackbird_window", Path(__file__).resolve().with_name("blackbird-window.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.S = globals()
    return module


WINDOW = _load_window()
Said, PANEL = WINDOW.Said, WINDOW.Panel()
BRIDGE: Any = None  # with --app: the way to the window
BEFORE: Callable[[], str] | None = None  # ... and where you left off, for a new session
RECALL: Callable[[str], str] | None = None  # ... and what your history has for a question about before
NOTES: Any = None  # ... and what it knows about you: its command(clause), concerns(clause), browser(address), phrase(clause, first), put_right(heard), names()
if APP and not WINDOW.settings()["whisper"]:
    NO_WHISPER = True


def _query(text: str) -> str:
    """A search query without the words that only point at the page: "Gotham Chess in it"."""
    while (shorter := _HERE.sub("", text)) != text and not (text.lower().endswith("please") and not _PLEASE.search(text)):  # ("pretty please")
        text = shorter
    if len(text.split()) <= 5 and "," not in text:  # "messi there"; not "how to get rid of ants, I need to cook here"
        text = _JUST_HERE.sub("", text)
    return _PLEASE.sub("", text.strip())


_IN_BROWSER = re.compile(r"^(.*\S)\s+(?:in|on|with|using) (?:the |my )?(" + "|".join(BROWSERS)
                         + r")(?: browser)?$", re.I)
_SPOKEN_FILLER = re.compile(r"^(?:(?:um+|uh+|so|now|just|and|go ahead and)[\s,]+)+|"
                            r"(?:[\s,]+(?:now|please|right now|for me|thanks|thank you|in that|in there|in it|"
                            r"on that|on it|in this|over there))+$", re.I)


_SO_OFTEN = re.compile(r"(.+?),? (?:twice|([2-9]|1\d|20|two|three|four|five|six|seven|eight|nine|ten) times)(?: in a row)?", re.I)


def parse(cmd: str) -> list[Step] | None:
    """One command -> fast steps, or None when Haiku should handle it.

    "... in chrome" after anything that opens an address picks the browser (it once ended up in a
    YouTube search). Words people say around a command ("um", "now", "please", "for me") are
    dropped when the command is not understood with them: "Can you open YouTube for me in my
    Google Chrome" went to Haiku.
    """
    c = re.sub(r"\s+", " ", cmd.strip().rstrip(".!" if re.match(r"\s*(?:please )?write\b", cmd, re.I) else ".!?")).strip()  # ("write how are you?")

    def tidy(text: str) -> str:
        return _SPOKEN_FILLER.sub("", text).strip(" ,")

    if m := _IN_BROWSER.match(c):
        steps = _parse(m.group(1)) or (_parse(tidy(m.group(1))) if tidy(m.group(1)) else None)
        if steps and all(step.kind in ("url", "search") for step in steps):
            for step in steps:
                step.browser = BROWSERS[m.group(2).lower()]
            return steps
    if m := _SO_OFTEN.fullmatch(tidy(c)):
        once = _parse(m.group(1))
        if once and len(once) == 1 and (once[0].kind in ("keys", "scroll") or once[0].kind == "blender" and re.match(r"zoom|(?:move|go|come) (?:in|out|closer|away)", once[0].label)):  # ("press enter twice" clicked on "enter twice" until 2026-12-29)
            return once * (int(n) if (n := m.group(2) or "two").isdigit() else ("two", "three", "four", "five", "six", "seven", "eight", "nine", "ten").index(n.lower()) + 2)
        if once and once[0].kind == "click":
            return None
    steps = _parse(c)
    if steps is None and not re.match(r"(?:please )?write\b", c, re.I) and (tidied := tidy(c)) and tidied != c:  # ("write so much after thank you" is no "write so much after")
        steps = _parse(tidied)
    return steps or MAC.from_menu(bare_command(c).lower())


# The same thing in other words → the words the grammar knows (ninety everyday phrases tried on 2026-12-22:
# "refresh the page" and "delete this tab" waited 1 to 5 s for Haiku). "browser": only with one in front.
_A_BIT = r"(?: (?:just )?(?:a (?:little |tiny )?(?:bit|little|touch)(?: more)?|slightly|(?:some )?more|again))?"
_BIT_FIRST = r"(?:(?:turn|make|put) it )?(?:a (?:little |tiny )?(?:bit|little|touch)|slightly)"
_THE = r"(?: (?:the|this|that|my))?"
_OTHER_WORDS = [(re.compile(said), words, where) for said, words, where in (
    (rf"(?:refresh|reload)(?: it| this| that|{_THE}(?: web)? ?(?:page|tab|site|website))", "refresh", "browser"),
    (r"(?:the )?back (?:arrow|button)", "go back", ""),
    (r"(?:go |take me |bring me )?(?:back (?:a|one) page|(?:a|one) page back)|(?:take|bring) me back", "go back", "browser"),
    (r"(?:bold|embolden) (?:this|that|it)", "make it bold", ""), (r"itali[cs]i[sz]e (?:this|that|it)", "make it italic", ""),
    (r"(?:the )?forward (?:arrow|button)", "go forward", "browser"),
    (rf"(?:delete|remove|get rid of|kill){_THE}(?: current)? tab|(?:just |only )?close (?:just |only )?(?:this|that|the)(?: current)? tab(?: only)?|"
     r"(?:just|only) (?:this|that|the) tab(?: only)?|(?:this|that) tab only", "close the tab", ""),
    (r"(?:close|shut) (?:this|that|the)(?: (?:current|front|open|render(?:ed)?|preview|image))? window", "close window", ""),  # (the app itself asks when work is not saved)
    (rf"(?:go|move) up{_A_BIT}", "scroll up", "page"),
    (rf"(?:go|move) down{_A_BIT}", "scroll down", "page"),
    (rf"(?:(?:turn|put|make|set) )?(?:the |my )?(?:volume|sound)(?: it)? (?:up|louder|higher){_A_BIT}|turn up (?:the |my )?(?:volume|sound){_A_BIT}|"
     rf"(?:turn it |make it )?louder{_A_BIT}|{_BIT_FIRST} louder|turn it up{_A_BIT}|(?:increase|raise) (?:the |my )?(?:volume|sound){_A_BIT}", "volume up", ""),
    (rf"(?:(?:turn|put|make|set) )?(?:the |my )?(?:volume|sound)(?: it)? (?:down|quieter|lower){_A_BIT}|turn down (?:the |my )?(?:volume|sound){_A_BIT}|"
     rf"(?:turn it |make it )?quieter{_A_BIT}|{_BIT_FIRST} (?:quieter|lower)|turn it down{_A_BIT}|(?:decrease|lower|reduce) (?:the |my )?(?:volume|sound){_A_BIT}", "volume down", ""),
    (rf"make (?:everything|it all|the whole (?:page|thing)) (?:bigger|larger){_A_BIT}|make{_THE}(?: text| font| letters| words| page| writing)(?: size)? (?:bigger|larger){_A_BIT}|zoom in(?: (?:on|into|to) (?:it|this|that|(?:the|this|my) (?:page|canvas|drawing|board|picture|image|map|document|screen)))?{_A_BIT}", "zoom in", "browser"),
    (rf"make (?:everything|it all|the whole (?:page|thing)) smaller{_A_BIT}|make{_THE}(?: text| font| letters| words| page| writing)(?: size)? smaller{_A_BIT}|zoom out(?: (?:of|from|on) (?:it|this|that|(?:the|this|my) (?:page|canvas|drawing|board|picture|image|map|document|screen)))?{_A_BIT}", "zoom out", "browser"),
    *((rf"(?:put|add|insert)(?: in)? (?:a |an )?(?:{name})(?: (?:there|here|after (?:that|this|it)|at the end(?: of (?:that|this|it))?))?", f"type {mark}", "")
      for name, mark in (("colon", ":"), ("semicolon", ";"), ("comma", ","), ("full stop|period|dot", "."), ("question mark", "?"), ("exclamation (?:mark|point)", "!"))),
)]
SCROLLED = ["down"]  # the way of the last scroll: "keep scrolling"
# "Type that I'll be late", "type that the picture is too dark": the "that" is not part of the text (the rules typed it until 2026-12-31, Claude never did).
# "Type that last line again" and "type that in the box" are about something that stands there: those are for Claude.
_THAT_SAYS = (r"that(?=\s+(?:(?:i|you|he|she|it|we|they)(?:['’]\w+)?|there(?:['’]s)?|everything|everybody|everyone|nothing|nobody|somebody|someone|something)\b(?!\W*$)"
              r"|\s+(?:this|these|those|my|your|his|her|our|their|the(?! same\b)|an?(?! (?:few|couple|second|third)\b)|please|yes|yeah|no|let['’]?s|if|will|would|should|can|could|do|don['’]?t|does|did|"
              r"what|why|how|when|where|who|make|use|add|give|change|try|build|remove|fix|keep|create|show|tell|send|open|write|find|check|start|put)\b\s+\S)")
# "write a poem about rain" typed just those words: these are for Haiku to write. "type …" is typed as said.
_TO_WRITE = re.compile(r"write\s+(?:me\s+|us\s+|him\s+|her\s+|them\s+)?(?:(?:a|an|the|some|my|another|one)\s+)(?:[\w'-]+\s+){0,3}?"
                       r"(?:poem|essay|stor(?:y|ies)|letter|e-?mail|mail|message|song|lyrics|paragraph|summary|reply|response|answer|blog|post|"
                       r"article|script|caption|list|report|code|program|function|joke|note|review|application|speech|introduction|bio|"
                       r"description|tweet|sentences?|resume|cv|plan|recipe|book|chapter|comment|name|address|number|lines?|"
                       r"haiku|limerick|sonnet|verse|rhyme|rap|ode|riddle|slogan|tagline|headline|toast|dialogue|scene|outline|conclusion|invitation|apology|greeting|"
                       r"birthday wish|wish|text about|bit about|few words about)s?\b"
                       r"|write\s+(?:me\s+|us\s+)?(?:a|an|some|another)\s+(?:[\w'-]+\s+){1,3}about\b"
                       rf"|(?:write|type(?!\s+{_THAT_SAYS}))\s+(?:something|anything|whatever|it|this|that|them)\b(?!\s+(?:is|was|are|will|can|has|should|would|could|might|must|does|works|looks|feels|seems|sounds|needs|takes|goes|got|(?:is|does|was|has|ca|wo)n['’]?t)\b)"
                       r"|(?:write|type)\s+(?:in\s+)?(?:my|his|her|their|our)\s+(?:(?:full|first|last|own|whole|home|work|private)\s+){0,2}(?:name|surname|address|e-?mail(?:\s+(?:address|id))?|mail\s+address|(?:(?:phone|mobile|cell|telephone)\s+)?number|birthday|date of birth|post ?code|zip ?code)$"
                       r"|write\s+(?:back\b|to\s+(?:my|his|him|her|our|them|the|(?-i:[A-Z])(?!o\b)\w+)\b|(?!(?i:thanks?|sorry|yes|yeah|no|nope|ok|okay|great|sure|cool|wow|perfect|glad|happy|hope|hi|hello|hey|good|nice|lovely|so|now|all|and|but|note|remember|know|think|i|we|you|he|she|they|it|is|welcome|get|got|call|come|coming|go|going|step|look|be|give|bring|take|send|write|way|right|back|please|everything|nothing|anything|something)\b)(?-i:[A-Z])\w+\s+(?:that|back|an?\s+(?:e-?mail|mail|message|note|letter|text))\b|(?:him|her|them)\s+that\b|"
                       r"down\s+(?:the|his|her|their|its|all|every)\s+\w+$)", re.I)  # "write to Anna that I'm late" was typed, "to Anna" and all


_WRITES = re.compile(r"(?:(?:please|now|then|and|also|can you|could you|would you)\W+)*(?:" + _TO_WRITE.pattern + r"|(?:write|compose|add|come up with|make up|put(?: in)?)\s+(?:me\s+)?(?:a|an|another|some|two|three|\d+)\s+"
                     r"(?:[\w'-]+\s+){0,3}?(?:haiku|poem|verse|rhyme|joke|line|sentence|paragraph|list|greeting|closing|sign-?off|intro(?:duction)?|summary)s?\b)", re.I)


_ABOUT_A_TEXT = re.compile(r"\b(?:paragraphs?|haikus?|poems?|verses?|sentences?|greeting|closing|sign-?off|wording|fonts?|rewrite|rephrase|shorten)\b", re.I)  # about a text that is there


# "write hi to the team", "write good morning messages for my team", "write hello in Spanish": not the words to type
_GREETS = re.compile(r"(?:hello|hi|hey|dear|good (?:morning|afternoon|evening|night))(?: \w+)? (?:to (?!you\b)|(?:messages?|texts?|wishes|greetings?|e-?mails?|notes?|cards?|posts?|speech|entry) (?:for|to|about)\b|"
                     r"in (?:\w+ languages|spanish|german|french|italian|japanese|chinese|hindi|portuguese|dutch|turkish|arabic|russian|korean)\b|on(?:to)? (?:the|my|this) screen\b)", re.I)


def _other_words(low: str) -> list[Step] | None:
    """Steps for a command said in other words than the grammar's."""
    for said, words, where in _OTHER_WORDS:
        if said.fullmatch(low) and words != low:
            if where == "browser" and not front_browser() or where == "page" and _front_app() in ("finder", "blender"):
                return None
            return [_mark(words[-1])] if re.fullmatch(r"type \W", words) else _parse(words)
    if re.fullmatch(r"keep scrolling|continue scrolling|scroll (?:some |a (?:little |bit )?)?more|more scrolling|scroll again", low):
        return _parse(f"scroll {SCROLLED[0]} more")
    if re.fullmatch(r"(?:select and )?copy (?:everything|all(?: of it)?|it all|the whole (?:thing|page|text))|select (?:all|everything) and copy(?: it)?", low):
        return [_press(["cmd", "a"]), _press(["cmd", "c"])]
    if re.fullmatch(r"(?:click (?:on )?)?(?:the )?skip(?: (?:the|this|that))?(?: (?:ad|advert|advertisement|commercial|button))?", low):
        return [Step("skip the ad", _skip_ad, kind="press", data="Skip")]
    if re.fullmatch(r"(?:(?:open|go|switch to|start|create|launch|give me)(?: up)?(?: me)? )?(?:an? |the )?(?:new )?(?:incognito|private)"
                    r"(?: window| tab| mode| browsing| browser)?", low):
        keys = _press(["cmd", "shift", "n"])  # (in the Finder that makes a folder)
        return [keys] if front_browser() else [*(_parse("open chrome") or _parse("open safari") or []), keys]
    if re.fullmatch(r"(?:open|show|go to|see)(?: me)? (?:my |the )?(?:browser |browsing |search )?history", low) and front_browser():
        return [_press(["cmd", "y"])]
    if re.fullmatch(r"(?:(?:open|start|create|make|begin)(?: up)?(?: me)? )?(?:a |an |another )?(?:new|fresh) (?:chat|conversation)", low) \
            and _front_app() in ("claude", "chatgpt"):
        return [_press(["cmd", "n"])]
    if (m := _A_CHAT.fullmatch(low)) and _front_app() in ("claude", "chatgpt") and not _WHICH_CHAT.match(m.group(1)) and not _NO_CHAT.fullmatch(m.group(1)) \
            and m.group(1) not in SITES and APP_ALIASES.get(m.group(1), m.group(1)) not in APPS:
        return [Step(f"open the chat {m.group(1)!r}", lambda name=m.group(1): _open_chat(name), kind="press", data="chat")]
    if m := re.fullmatch(r"(?:open|create|make|start|give me)(?: up)?(?: me)? (?:a |an |one )?(?:new|another|more) (google chrome|chrome|safari|finder) window", low):
        return [*(_parse(f"open {m.group(1)}") or []), _press(["cmd", "n"])]
    if re.fullmatch(r"(?:do a )?hard (?:refresh|reload)(?: (?:it|this|that|the page|this page))?", low) and (front_browser() or "").lower() in ("google chrome", "brave browser", "microsoft edge", "firefox"):
        return [_press(["cmd", "shift", "r"])]
    if (m := re.fullmatch(r"scroll(?: down| up| back)? to \"([^\"]{2,60})\"|scroll(?: down| up| back)? (?:to|until you (?:see|get to|reach)|till) (?:the |my |its |their )?(.{3,60}?)"
                          r"(?: (?:section|part|heading|area))?", low)) and front_browser() and not re.match(r"(?:very )?(?:top|bottom|end|start|beginning|next|previous|last|first|left|right|middle|page|\d)\b", m.group(1) or m.group(2)):
        return [Step(f"scroll to {m.group(1) or m.group(2)!r}", lambda what=m.group(1) or m.group(2): PAGE.scroll_to(what), kind="scroll")]
    if m := re.fullmatch(r"(scroll (?:up|down)(?: (?:a (?:little |tiny )?(?:bit|little|lot)|more|further))?) (?:in|on|inside) (?:the |this |that |my )?(chat|conversation|page|website|list|document|window|finder)", low):
        if m.group(2) != "finder" or _front_app() == "finder":
            return _parse(m.group(1))
    if re.fullmatch(r"(?:(?:create|compose|write|start|open|make|draft|begin)(?: up)?(?: me)? )?(?:a |an |the |another )?new e?-?mail(?: message)?|"
                    r"compose(?: (?:a |an )?(?:new )?(?:e?-?mail|message))?|(?:create|write|start|draft) an? e?-?mail", low):
        return [Step("new mail", _new_mail, kind="press", data="Compose")]
    if (m := re.fullmatch(r"play (.+)", low)) and not low.endswith(" on youtube") and not re.match(r"(?:the|this|that|it|my|some|a|an|next|previous|first|second|third|last|video|"
                                                             r"music|songs?|one|again|pause|on|something|anything)\b", m.group(1)):
        window = D.target()
        if window is not None and window.app.lower() in BROWSER_APPS and site_of(window.title) == "youtube":
            return _parse(f"play {m.group(1)} on youtube")
    return None


_A_CHAT = re.compile(r"(?:open|go to|go back to|switch to|show(?: me)?)(?: up)? (?:the |my )?(.{3,80}?),? (?:chat|chart|chad|conversation|session|thread)")  # ("chart" and "Chad" are how "chat" is heard)
_WHICH_CHAT = re.compile(r"(?:first|second|third|fourth|fifth|last|top|bottom|next|previous|latest|newest|that|this|these|those|which|it|one|\d+(?:st|nd|rd|th))\b", re.I)
_NO_CHAT = re.compile(r"(?:(?:a|an|the|my|new|another|old|older|recent|other|same|pinned|claude|cloud|chatgpt|side|group|temporary|voice|current|different|whole|right|wrong)\b ?)+")


def _open_chat(name: str) -> None:
    """Click the chat with this name in the list of chats: one, whose name begins with these words or has all of them."""
    short = lambda text: plain_words(re.sub(r"\bi am\b", "i'm", text, flags=re.I))
    want, best, window = short(name), {}, D.target()
    for e in D.snapshot().elements:
        if window is not None and e.center[0] > window.box[0] + 0.4 * window.box[2]:
            continue  # a link in the conversation: the list is on the left
        has = short(e.name or "")
        if not e.visible or not e.enabled or e.role not in ("link", "listitem", "treeitem") or not want or len(has) < len(want):
            continue
        score = 3 if has == want else 2 if has[:len(want)] == want else 1 if len(want) > 1 and set(want) <= set(has) else 0
        if score:
            best.setdefault(score, {}).setdefault(" ".join(has), e)
    found = best[max(best)] if best else {}
    if len(found) != 1:
        raise LookupError(f"{len(found) or 'no'} chats are called {name!r}")
    D.actuator.click(*next(iter(found.values())).center, "left", False)


def _skip_ad() -> None:
    if not _press_exact("Skip", "Skip ad", "Skip ads", "Skip Ad"):
        raise LookupError("there is no Skip button yet")


def _new_mail() -> None:
    """The Compose button of the mail in front (so it stays that account), else a new mail in Gmail."""
    window = D.target()
    if window is not None and window.app == "Mail":
        D.actuator.press_keys(["cmd", "n"])
    elif not (window is not None and window.app.lower() in BROWSER_APPS and _press_exact("Compose", "New mail", "New message")):
        _open("https://mail.google.com/mail/?view=cm&fs=1&tf=1")


def _play_first(query: str, app: str | None = None) -> None:
    """The first video of a YouTube search, once its results are there ("play lofi on youtube" only searched)."""
    asked, end = plain_words(query), time.monotonic() + 8.0
    _open("https://www.youtube.com/results?search_query=" + quote_plus(query), app)
    while (w := D.target()) is None or "youtube" not in w.title.lower() or not set(asked) <= set(plain_words(w.title)):
        if time.monotonic() > end:
            raise LookupError("the results did not come up")
        time.sleep(0.1)
    time.sleep(0.3)
    spot = nth_video(1)
    D.actuator.click(spot.x, spot.y, "left", False)


_ASKING = re.compile(r"^(?:(?:please|can you|could you|would you|will you|hey|hi|hello|ok|okay)\b[\s,]*)+", re.I)


def bare_command(text: str) -> str:
    """The command without "and so …" or "can you …" in front: "Can you open Google" → "open Google"."""
    return _ASKING.sub("", _LEAD.sub("", text.strip())).strip(" ,.!?")


# "left" … "down" … "up": in a game, moves called out one after the other
_DIR = r"(?:left|right|up|down)(?:wards?)?"
_ARROWS = re.compile(rf"(?:(?:and|then|now|again|go|okay|ok|move|press|arrow|swipe)[\s,.!]+)*{_DIR}(?:[\s,.;!…-]+(?:(?:and|then|now|again|go|move|press|arrow|swipe)[\s,.!]+)*{_DIR})*"
                    r"(?:[\s,.]+(?:arrow|again|now|please))*[\s,.!…]*", re.I)
_GAME = re.compile(r"\b(?:2048|games?|tetris|snake|pac-?man|sokoban|maze|arcade|puzzle)\b", re.I)
MOVED = {"at": -1e9}


_LIKE_MOVES = {word: move for move, words in {
    "left": "lift laugh let lefts leff lived loved life lefty", "right": "write ride rite wright light rights alright bright rate", "up": "pop app hop op off cup apps ups yup yep hup bap bop pup top hap ap ep bup",
    "down": "done town don dawn dumb dan downs don't damn dun doubt duh dah dum dunk"}.items() for word in words.split()}


def _game_on() -> bool:
    """Are you calling out moves just now?"""
    return time.monotonic() - MOVED["at"] < 20 or bool(_GAME.search(in_front()[1]))


def moves_in(text: str) -> list[tuple[str, int, int]]:
    """The moves called out and where they are. One short word is easily misheard (2026-12-24: "Done." and "Pop." for down and up); in the
    middle of a game it is the move that sounds like it."""
    words = [(m.group().lower().replace("’", "'"), m.start(), m.end()) for m in re.finditer(r"[\w'’]+", text)]
    if any(w in _LIKE_MOVES for w, _, _ in words) and len(words) <= 8 and _game_on() and not (
            time.monotonic() - LAST["at"] < 30 and asks_you(LAST["reply"])):  # ("Yep" may be the answer)
        words = [(_LIKE_MOVES.get(w, w), a, b) for w, a, b in words]
    if not _called_out(" ".join(w for w, _, _ in words)):
        return []
    return [(m.group(1), a, b) for w, a, b in words if (m := re.fullmatch(r"(left|right|up|down)(?:wards?)?", w))]


def moves_heard(text: str, seconds: float, other: str = "", bursts: int = 1, before: str = "") -> str:
    """In a game: Whisper, told to expect single moves, hears each of them right but writes a short one twice ("Down. Down."). The voice
    lasted long enough for so many and no more (seconds: without the pauses; bursts: how often it began, each time at least one move; before: what was read before the last of them)."""
    if len(text.split()) > 12 or not (other or text) or not _game_on():
        return text
    most = max(1, bursts, int(seconds / 0.4 + 0.2))
    moves = moves_in(text)[:most] or (moves_in(other)[-most:] if len(text.split()) <= 2 else [])  # (Apple's words may begin with the move before)
    if 0 < len(moves) < bursts and len(known := moves_in(before)) == bursts - 1:  # "Up." … "left", and of the two together it read only "Left."
        moves = known + moves[-1:]
    if 0 < len(moves) < bursts and (theirs := moves_in(other)[-bursts:]):  # two words with a pause between them, and Whisper read only the last
        if len(theirs) == bursts and moves[-1][0] in [m[0] for m in theirs]:
            moves = theirs
        else:  # Apple is still at the move before: what Whisper read is the newest
            moves = theirs[-(bursts - len(moves)):] + moves
    return " ".join(m.capitalize() + "." for m, _, _ in moves) or text


def _new_game() -> None:
    """ "New Game", and the "Start New Game" with which a game makes sure."""
    began, there = time.time(), {(e.name or "").strip().lower() for e in D.snapshot().elements}
    before = "yes" in there  # of a poll or a cookie notice: that is no answer to the game
    def begin() -> bool:
        if _press_exact("New Game", "Start New Game", "Restart", "Play Again", "Try Again"):
            return True
        for e in D.snapshot().elements:  # "N or R New Game": with its keys in front
            if e.visible and e.enabled and e.role == "button" and re.fullmatch(r"(?:\S+ ){1,4}new game", " ".join((e.name or "").split()), re.I):
                D.actuator.click(*e.center)
                return True
        return by_eye("New Game", "Play Again", "Try Again")

    def by_eye(*names: str) -> bool:
        """While its adverts load, Chrome tells nothing of a page for a minute and more (play2048.co, 2026-12-24): read it in the picture."""
        here = D.target()
        if here is None or page_is_told():
            return False
        spot, now = read_spot(*names), D.target()
        if spot is None or now is None or now.id != here.id or not re.search(r"\bnew game\b", spot.name, re.I) and spot.seen_in != spot.name:
            return False  # ("The ad did not load, try again later" is no button)
        D.actuator.click(spot.x, spot.y)
        return True
    if _until(lambda: begin() or None, 3.5 if _GAME.search(in_front()[1]) else 1.5) is None:  # (a game's page that is still loading)
        raise LookupError("no New Game button here")
    MOVED["at"] = t0 = time.monotonic()
    window = D.target()

    def sure() -> str | None:
        start = ("Start New Game", "Start a new game", "Yes, start new game")
        if _press_exact(*start, *(() if before else ("Yes",))):  # (pressed while the box was still opening, that did nothing: 3 of 52, 2026-12-24)
            if not there & {n.lower() for n in start} and _until(lambda: not _press_exact(*start, only_look=True), 0.4) is None and not stopped_since(began):
                _press_exact(*start)
            return "pressed"
        if by_eye("Start New Game"):
            return "pressed"
        still = window is not None and time.monotonic() - t0 > 1.0 and LIVE.quiet(window.pid, 0.6)
        return "nothing came" if still else None
    _until(sure, 2.5)


def _called_out(text: str) -> list[str]:
    """The directions called out, when that is all there is. "Right" alone is also just a word, until you have called another one."""
    if not _ARROWS.fullmatch(text.strip()) or re.fullmatch(r"(?:go|scroll|swipe) \w+", text.strip(" ,.!"), re.I) and "," not in text:
        return []
    found = [w.lower() for w in re.findall(r"\b(left|right|up|down)(?:wards?)?\b", text, re.I)]
    return [] if found == ["right"] and time.monotonic() - MOVED["at"] > 45 and not _GAME.search(in_front()[1]) else found


_SUBJECT = re.compile(r"(?:(?:make|set|change|put|write|add|fill in|enter|type)\s+(?:the |a |as )?subject(?: line| field)?(?:\s+(?:is|to|as|should be|will be|say|says|saying))?|"
                      r"(?:the )?subject(?: line| field)?(?:\s+(?:is|should be|will be|says)|\s*:))[:,]?\s+(.+)", re.I | re.S)
_SUBJECT_HOW = re.compile(r"(?:a (?:bit|little|lot)|more|less|much|something|anything|better|\w+er|bold|italic|line|field|about|for|of|in|with|and|that|which|the same|it|this|please|too|"
                          r"blank|empty|funny|catchy|nice|good|short|clear|professional|formal|friendly|here|there)\b", re.I)
_MAIL = re.compile(r"mail|inbox|outlook|compose|new message|draft", re.I)


def _subject(c: str) -> str:
    """ "Make the subject Blackbird" -> "Blackbird", in a mail. Not "make the subject shorter": that is for Haiku."""
    m = _SUBJECT.fullmatch(c.strip())
    if m is None or _SUBJECT_HOW.match(m.group(1)) or not _MAIL.search(" ".join(in_front())):
        return ""
    words = m.group(1).strip(" \"'“”")
    return words[:1].upper() + words[1:]


def _fill_subject(text: str) -> None:
    MAC.keys_arrived()
    for _ in range(2):  # (looked for each time: the field above it may have grown smaller, and where it was the mail begins now)
        field = next((e for e in D.snapshot().elements if e.visible and e.role in ("textbox", "combobox") and re.match(r"subject\b", (e.name or "").strip(), re.I)), None)
        if field is None:
            raise LookupError("no subject field here")
        D.actuator.click(*field.center)
        if MAC.soon(lambda: MAC.keyboard_at(*field.center, "subject") is not False and MAC.in_text_field() is not False, 0.6) is None:
            raise LookupError("the subject field did not open")
        MAC.select_all()
        D.actuator.type_text(text)
        if MAC.soon(lambda: MAC.holds() in (None, text), 0.3):
            break  # (else keys and click have crossed: once more)
    D.actuator.press_keys(["tab"])  # on to the message
    TYPED["text"] = ""


_LAST_LINE = re.compile(r"(?:please )?(?:add|write|type|put) (?:in )?(?:(?:a|one|another|the) )?(?:new |last |final |closing )?(?:line|sentence|paragraph) (?:at|to) the (?:very )?(?:end|bottom)"
                        r"(?: of (?:the |this |that |my )?(?:e-?mail|mail|message|text|note|document|letter|page|it))? (?:that |which )?(?:says|saying|reads|reading)[:,]? (.+)", re.I | re.S)
# Only a plain statement is written at once. (2026-12-24: a list of what is NOT meant word for word was never complete: "to call me if anything
# changes", "best regards and my name", "goodbye in French" were written as they stand. In doubt Haiku words it, 2-3 s later.)
_PLAINLY = re.compile(r"(?:(?:there|i|we|you)(?:['’](?:s|m|re|ll|ve|d))?|it(?:['’]s| is| was| will| has)|this (?:is|was|will)|see you|have a|looking forward|(?:thanks|thank you) for) [^,.;:!?\n]+", re.I)
_MORE_THAN_WORDS = re.compile(r"\b(?:and|then|please|or something|or so|et cetera)\b|\bin (?:bold|italics?|capitals?|capital letters|big letters|small letters|red|blue|green|english)$", re.I)


def _last_line(c: str) -> str:
    """ "Add a line at the end that says there should be another": those words, to be written there. Anything else is for Haiku to word."""
    m = _LAST_LINE.fullmatch(c.strip())
    words = m.group(1).strip(" \"'“”") if m else ""
    if not _PLAINLY.fullmatch(words) or _MORE_THAN_WORDS.search(words) or _TELLS_IT.search(words) or len(words.split()) > 20:
        return ""
    return words[:1].upper() + words[1:] + ("." if len(words.split()) > 3 else "")


def _write_last(text: str) -> None:
    MAC.keys_arrived()
    if MAC.writing_place() is None:
        raise LookupError("the keyboard is in no text of several lines: click the text first")
    apart = MAC.gap_here()
    D.actuator.press_keys(["cmd", "down"])
    _type(apart + text).run()  # (run_fast remembers it as typed)


# What stands behind the words to look for and is no part of them: "look up how tunnels are built but in a new tab so I don't lose this"
# searched for all of it, in the tab that was not to be lost (2026-12-26).
_TAB = r"(?:another(?: new| separate| browser)?|(?:a )?(?:new|separate|different|second|fresh)(?: browser)?) tab"
_NEW_TAB = rf"(?:(?:(?:open|do|put|show|load|have) (?:it|that|this) )?(?:in|on) {_TAB}|(?:(?<=, )|(?<=\. )|(?<=but )|(?<=and )|(?<=just )|(?<=please ))use {_TAB})"
_THIS_PAGE = r"(?:(?:this|that|the) (?:video|tab|page|article|e-?mail|mail|window|music|song|one|old one|other one|current one)|my (?:video|tab|page|place|music)|this|that|it)\b"
# (what may stand behind "in a new tab": why this page is to stay. Anything else is Haiku's: "..., I want to read about Porto", "..., I need you to search for jazz")
_STAYS = (r"(?:(?:i|we) ?(?:(?:can|could|still|want to|need to|have to|would like to|['’]d like to) )*(?:(?:don['’]?t|do not|won['’]?t) (?:(?:want|have|need) to )?(?:lose|close|leave|stop|miss)|keep|finish|go on|continue|come back|compare|still need)\b|"
          r"(?:i|we)(?: am|['’]m| are|['’]re) (?:still|not (?:done|finished))\b|(?:i|we) (?:still )?need (?:it|this)\b|(?:this|it|the (?:video|page|article|music)|my \w+) (?:stays?|keeps?|does not|doesn['’]?t|is not|isn['’]?t|won['’]?t|can|is still)\b)(?!.*\b(?:and|then|should|must|has to|needs to|well|so)\b).*")
_IN_A_NEW_TAB = re.compile(rf"(.+?)([.,]? (?:(?:but|and|just|please|only|then|also|so) )*){_NEW_TAB}(?:,? (?:please|for me|instead|now))*"
                           rf"(?:,? (?:(?:so|because|since|as) (?:that )?)?{_STAYS}|"
                           rf",? (?:and |but )?(?:please )?(?:(?:don['’]?t|do not) (?:close|lose|stop|pause)|keep|leave) {_THIS_PAGE}(?: (?:open|running|playing|as it is|where it is|here|there))*)?")
_LOOKS_FOR = re.compile(r"(?:search|google|look up|look for|look (?:on|in)|find|play|youtube)\b")
_OPENS = re.compile(r"(?:open|go to|visit|show me|bring up|take me to)\b")
_A_QUESTION = re.compile(r"(?:(?:search|google|look up|look for|find|youtube)(?: up)?(?: (?:on|in) \w+)?(?: \w+ for| for)? )?(?:how|why|what|when|where|who|which|whether|is|are|can|does|do|should)\b")  # "how to make coffee and keep it hot"
# "look up how to turn off autocorrect, it's driving me crazy": the mood is not looked for. Everything else behind a comma is ("where to eat in Porto, we have two small kids")
_AND_WHY = re.compile(r"((?:search|google|look up|look for|find)(?: for)? .{6,}?), (?:asking for a friend|(?:it['’]?s|it is|this is|that['’]?s) (?:driving|making) me [\w ]+|i can['’]?t (?:touch|use|type|reach)\b.*|my (?:hands?|fingers?) (?:are|is) .*|"
                      r"(?:i|we)(?: have|['’]ve got| got) (?:a|an|my) (?:\w+ ){0,2}(?:test|exam|quiz|presentation)\b[^,]*|i (?:(?:keep|always) forget\w*|forgot|was just wondering|have no idea|don['’]?t know)|i['’]?m (?:just )?(?:curious|wondering|bored))")
_SAYS_WHERE = re.compile(rf"(?:,| and| but|\bso) (?:(?:then|please|that|i) )*(?:(?:don['’]?t|do not) (?:close|lose|leave|stop|pause|touch|change)|keep|leave) (?:this|that|these|my (?:video|tab|page|place)|the (?:tab|page|article|old one))\b|"
                         r"\bbut (?:please )?(?:(?:don['’]?t|do not) (?:close|lose|leave|stop|pause)|keep|leave) the (?:video|music|song|film|movie|sound)\b|(?:\bbut|\band|,) (?:please )?(?:let (?:this|it|the \w+) (?:\w+ )?(?:play|finish|run|go on|continue)|(?:stay|keep me) (?:here|on this \w+))\b|"
                         r"\bwhile (?:this|it|the (?:video|song|music)) (?:is|keeps)\b|, (?:sorry|i mean|actually|no|no sorry|or rather),? \w|"
                         rf"\bnot (?:on|in) (?:google|youtube|wikipedia|amazon|this|here)\b|, not (?:google|youtube|wikipedia|amazon)$|\bwithout (?:closing|leaving|losing|stopping|pausing) {_THIS_PAGE}|\b(?:in|on) (?:an? |another )?(?:(?:new|separate|different|private|incognito) )+(?:tab|window)\b|"
                         r"\w,? (?:oh |um )?no,? (?:actually|wait|i mean)\b")
_FILM_STAYS = re.compile(r"(?:,| and|\bso) (?:please )?(?:(?:don['’]?t|do not) (?:close|lose|leave|stop|pause)|keep|leave) the (?:video|music|song|film|movie|sound)\b")  # (with one in front)
_SAYS_HOW = re.compile(r"\bbut (?:please )?(?:not (?:this|that|the|on|in|from|here|\w+s)\b|(?:only |just )?(?:show|sort|open|make|skip|stay|give|from|on (?:youtube|google|wikipedia|amazon|the)|in (?:a|another|the)|the (?:ones?|first|newest|latest|cheapest))\b|only\b|"
                       r"(?:don['’]?t|do not|keep|leave)\b|(?:i|we) (?:want|need|only|don['’]?t|do not)\b)|, ?not (?:on|in|from|the|this|that|my)\b|, ?(?:only|just) (?:the ones?|from|show|those|ones?)\b|"
                       r"(?:,| and|\bso) (?:please )?(?:(?:don['’]?t|do not) (?:close|lose|leave|pause|touch|buy|open|play|click|change)|keep|leave) (?:the|this|that|my|it|these|both|anything|everything)\b|"
                       r"\bso (?:that )?(?:i|we) (?:do not|don['’]?t|can['’]?t|won['’]?t) (?:lose|close|leave|stop|miss)\b|\bso (?:that )?(?:this|it) (?:stays?|is still|still) (?:open|here|there|on|playing)\b")
_ABOUT_TABS = re.compile(rf"\b(?:in|on) {_TAB}\b|\b(?:new|another|private|separate|incognito) window\b|(?:don['’]?t|do not|without) (?:clos|los)(?:e|ing) {_THIS_PAGE}")  # (for a song this is all: "rihanna, don't stop the music")
# words that only the screen explains: "who sings this", "how old she is", "his phone number", "a cheaper one"
_ONLY_SEEN = re.compile(r"^(?:it|him|her|them|this one|that one)$|^(?:this|that|these|those)(?: [\w'’]+)?$|^(?:his|her|their) \w|^(?:an?|the) (?:cheaper|better|bigger|smaller|newer|same|other|similar)(?: ones?)?$|\bthe same ones?\b|"
                     r"^(?:what|who|how|where|when|why|which)\b.*\b(?:this|that|these|those)(?: (?:song|video|word|page|man|woman|guy|girl|boy|person|actor|actress|singer|band|place|church|building|bridge|city|recipe|movie|film|book|thing|company|product|phrase|sentence|one))?(?: (?:is|was|are|were|means?|called|on|from|works?|built|made))*$|"
                     r"^(?:how|what|which)(?! (?:time|late|cold|warm|hot|far|long|much|many|day))(?: \w+)? (?:(?:he|she) \w+|(?:they|it) (?:(?:is|was|are|were|got) )?\w+$)|^(?:where|when|why|who) (?:(?:he|she) \w+|(?:they|it) (?:(?:is|was|are|were|got) )?\w+$)|"
                     r"^(?:how(?: \w+)?|where|when|why|who|what(?: \w+)?) (?:is|was|are|were|did|does|do|has) (?:(?:he|she)\b|they(?: \w+)?$)|^(?:how(?: old)?|where|when|who|what) (?:was|does|did) it(?: (?!rain|snow)\w+)?$|"
                     r"\b(?:from|in|on|of|about|like|for) (?:this|that)(?: (?:video|song|article|page|picture|photo|film|movie|word|place|one|recipe))?$|\b(?:of|about|for|like) (?:him|her|them|these|those)$")
# ... and places that are no website in front
_OTHER_PLACE = re.compile(r"\b(?:in|on|from|through) (?:my|this|the) (?:e-?mails?|mails?|inbox|gmail|downloads?|documents?|desktop|folder|calendar|notes?|drive|photos|contacts|computer|mac|finder|reminders|files|trash|chats?|messages)$|"
                        r"^(?:my|this|the) (?:folder|documents|downloads|desktop|calendar|notes|computer|mac|inbox|drive|contacts) for\b|\bon (?:netflix|spotify|disney\+?|disney plus|prime(?: video)?|apple music|apple tv|soundcloud|linkedin|reddit|ebay|instagram|facebook|tiktok|whatsapp)$")
_PLAYS_ELSEWHERE = re.compile(r"\b(?:on|in|with) (?:spotify|netflix|disney\+?|disney plus|prime(?: video)?|apple music|apple tv|soundcloud|the music app|vlc)$")
# "the mail with the train tickets", "a file called budget": a thing somebody describes, not words to search for ("photos from the moon landing" are)
_OF_IT = r"(?:with|from|about|that|which|where|called|named|i|we|he|she|they)\b"
_MINE = r"(?:(?:all|any|some) (?:of )?)?(?:(?:my|our|that|those|these)\b|\w+['’]s\b) ?(?:[\w'’]+ ){0,2}"
_THINGS = r"(?:e-?mails?|mails?|messages?|files?|tabs?|folders?|documents?|photos?|pictures?|notes?|windows?|chats?|attachments?|pdfs?)"
_KEPT_IN = r"(?:in|on) (?:the |my )?(?:trash|bin|spam|junk|archive|inbox|sent|drafts?|desktop|downloads|documents)\b"
_A_THING = re.compile(rf"{_MINE}{_THINGS}(?: {_OF_IT}| {_KEPT_IN}|(?<=mail)$|(?<=mails)$)|(?:all )?the (?:[\w'’]+ ){{0,2}}(?:e-?mails?|mails?|messages?|files?|tabs?|folders?|windows?|chats?|attachments?)(?: {_OF_IT}| {_KEPT_IN})|"
                      rf"(?:(?:an?|any|all|some) )?(?:[\w'’]+ ){{0,2}}{_THINGS} (?:called|named)\b|"
                      r"(?:my|our) (?:[\w'’]+ ){0,3}(?:files?|folders?|documents?|photos?|pictures?|pdfs?|attachments?|resum[eé]|cv|invoices?|receipts?|passport|homework)$")
_THE_THING = re.compile(rf"(?:all )?the (?:[\w'’]+ ){{0,2}}{_THINGS}(?: {_OF_IT}|$)|(?:all |any )?{_THINGS} {_OF_IT}")  # ... in the Finder or among mails; elsewhere "the daily mail" is a newspaper
# ... and what is to be done with something that has to be found and seen first ("find the mail with the tickets and archive it" archived the one in front)
_DO_WITH = r"(?:archive|reply|forward|delete|star|mark|print|answer|label|trash|snooze|close|unsubscribe|write|send|move|copy|paste|save)\b"
_DO_WITH_IT = rf"(?:(?:and|then|please|also|now|just|okay|ok|so|(?:can|could|would|will) you) )*{_DO_WITH}(?: out)?(?: (?:(?:it|that|this|them)\b(?! (?:window|tab|app)\b)|to (?:it|that|him|her|them)\b|the (?:first|top) (?:one|page|result)\b|the (?:page|directions|lyrics|recipe|results?)\b))"
_ITS_PICTURES = r"(?:the |some )?(?:pictures?|photos?|images?|videos?|maps?|results?)\b"  # ("google Lisbon and show me the pictures" opened the Pictures folder)
_MAIL_AND_DO = re.compile(rf"(?:find|search|look|show|get|open)\b.*\b(?:e-?mails?|mails?|gmail|inbox)\b.*?(?:[.;!?,]| and| then) *(?:(?:and|then|please|also|now|just|okay|ok|so|(?:can|could|would|will) you),? )*{_DO_WITH}|"
                          rf"(?:find|search|look (?:up|for|in|on|at|through)|show|get|google|youtube)\b.*?(?:[.;!?,]| and| then) *{_DO_WITH_IT}|(?:find|search|look (?:up|for|in|on)|google|youtube)\b.*? and show (?:me )?{_ITS_PICTURES}", re.I)
# "write we should meet again after the bit about the presents": the end says where it goes
_LANGUAGES = r"(?:french|german|spanish|italian|hindi|english|russian|portuguese|polish|dutch|turkish|arabic|chinese|japanese|korean|swedish|greek|latin)"
_COLORS = r"(?:red|blue|green|purple|orange|yellow|pink|brown|gr[ae]y|white|black|gold)"
_STYLES = rf"(?:bold|italics?|capitals?|caps|all caps|(?:all )?(?:capital|big|small|block|large|huge|tiny)(?: {_COLORS})? (?:letters|print|type|font|writing)|(?:{_COLORS}|bold|thick|{_COLORS} (?:capital|big|bold)|bold (?:capital|big|{_COLORS})) (?:letters|print|type|font|writing|ink)|an?(?:other)? (?:different|nice|bright|darker|lighter)? ?colou?r|upper ?case|lower ?case|a (?:bigger|smaller|larger|different|big|small|nice|fancy) (?:font|size)|font size \w+|size \w+)"
_LOOKS = rf"(?:{_STYLES}|{_COLORS}|{_LANGUAGES})"
_SHEET = r"(?:text|letter|e-?mail|mail|document|note|page|message|paragraph|sentence|line|list)"
_WHERE_IT_GOES = re.compile(r"\b(?:after|before|under|underneath|below|above|between|next to|behind|in front of|into|at|in|on) (?:the |that |this |my )(?:very )?"
                            r"(?:first |second |third |last |next |previous |opening |closing |same |subject )?(?:(?:bit|part|paragraph|sentence|line|word|section|heading|title|greeting|signature|cell|column|row|box|header|footer|subject|picture|photo|image)s?(?: (?:about|of|on|where|that|which|with|saying|before|after|below|above) .+)?)$|"
                            rf"\b(?:after|before|under|below|above|at|on) (?:the |that |this |my )(?:very )?(?:beginning|start|end|top|bottom)(?: of (?:the |this |that |my )?{_SHEET})?$|\bin the (?:very )?(?:middle|cent(?:er|re))(?: of (?:the |this |my )?{_SHEET})?$|"
                            r"\bin the (?:(?:top|bottom|upper|lower) )?(?:(?:left|right)(?: hand)? )?corner$|\b(?:on|in) the line (?:below|above)$|\b(?:one|a) line (?:below|above|down|up|lower|higher)$|\bon (?:the )?(?:next|previous|first|last|second|third|other|new|a new) page$|"
                            r"\b(?:under|above|below|after|before|next to) (?:my|his|her|your|their|the) name$", re.I)
_PUT = r"(?:put|place|move|insert) (?:it|this|that)\b"
_IN_THE_TEXT = rf"(?:(?:right |just |directly )?(?:before|after|above|below|underneath|under)\b|(?:at|to) the (?:very )?(?:top|bottom|end|start|beginning)\b|(?:on|in|into) (?:a new|its own|the (?:first|last|next|second|same|title|heading|subject|middle|header|footer|text|letter|line|paragraph))\b|in {_LOOKS}\b)"
_SURELY_HOW = re.compile(r"^the (?:words?|name|date|number|letters?) (?!(?:is|are|was|were|has|have|will|of|for|on|in|at)\b).+ (?:before|after|in front of|behind|next to|instead of|under|above|below) |, ?(?:please )?(?:don['’]?t|do not) (?:change|touch|replace) (?:anything|the rest)\b|\b(?:on|in) (?:a new|its own|a separate|the next|another) (?:line|paragraph)(?:, .{1,50})?$|^(?:on|in) (?:a new|its own|a separate|the next|the first|the last) (?:line|paragraph)\b|"
                         rf"^(?:at|on) the (?:very )?(?:top|bottom|end|beginning|start)(?: of (?:the |this |my )?{_SHEET})?\b(?! of\b)|^in {_LOOKS}\b(?! (?:class|lessons?|the|we|i|you|they|it|people)\b)|^(?:under|above|below|before|after) the (?:first|last|second|next) (?:line|paragraph|sentence)\b|"
                         rf",? (?:all )?in {_STYLES}$|(?:,|\b(?:and|then|but)),? (?:then |please )*{_PUT} {_IN_THE_TEXT}|"
                         rf"\b(?:and|then|but) (?:please )?(?:(?:make|set|write|color|colour) (?:it|that|this) (?:all )?(?:in )?(?:bold|italic|bigger|smaller|larger|underlined|a heading|{_LOOKS})|(?:underline|highlight|center|centre) (?:it|that|this))\b|(?:\bunderneath| (?:below|under|above) that)$|"
                         r", (?:but|and) (?:please )?(?:(?:keep|leave) (?:my name|the (?:name|greeting|end|signature|rest (?:as|the same|of the (?:text|letter|line)))|an? (?:empty|blank)|some space|it (?:above|below|under|before|after))|(?:don['’]?t|do not) (?:change|touch|replace) (?:anything|the (?:rest|text|letter|name|end|greeting|signature|line|other))\b)|"
                         r"(?<!\bnow )\b(?:and then|after that) \w|\bthen \w+ \w|\w,? (?:oh |um )?no,? (?:actually|wait|i mean)\b|\bscratch that\b", re.I)
_IS_THERE = re.compile(r"\b(?:is|are|was|were|be|been|there['’]s|it['’]s|explain(?:ed|s)?|starts?|ends?|comes?|came) (?:[\w'’]+ ){0,2}(?:in|at|on|under) (?:(?!\b(?:in|at|on|under)\b)[^,])*$|"  # "the meeting is in English", "I'll explain it at the end"
                       r"\b(?:see|meet|tell|call|ask|wait|stay(?:ed)?|sign|answer|speak|reply|sit|left|leave|find|fill|look|write|works?|hangs?|stands?|stuck) (?:(?:you|me|us|it|them|him|her|more|here|there|all) )*(?:in|at|on) (?:(?!\b(?:in|at|on|under)\b)[^,])*$", re.I)  # "see you at the end", but "see you soon at the bottom"
_IN_WHAT = re.compile(rf",? (?:all )?in (?:{_COLORS}|{_LANGUAGES})$", re.I)  # "thank you in Russian", but "I have a test in French"
_A_WHOLE = re.compile(r"(?:i|you|we|they|he|she|it|can|could|do|does|did|is|are|was|please|the|my|your|our|his|her|this|that|there|got|need|have|has|what|who|how|when|where|why|if|a|an|all|some|every\w*|nobody)\b", re.I)
_NEXT_TO_WORDS = re.compile(r"\b(?:(instead of)|(right |just |directly |straight )?(?:before|after|above|below|under|next to)) (the words? |where it says )?(?:the )?(.{3,60}?)(?:, .*)?$", re.I)
_POLITE_END = re.compile(r"(?<=\w)(?:,? (?:please|for me|now|okay|ok)|, (?:thank you|thanks))+$", re.I)


def says_where_or_how(text: str) -> bool:
    """Is part of what is to be written about where or how it goes ("... right before See you soon", with those words in the letter)? Then Haiku writes it."""
    if MCP_MODE:
        return False
    text = _POLITE_END.sub("", text.strip().rstrip(" .!?"))
    if _SURELY_HOW.search(text) or (m := _WHERE_IT_GOES.search(text)) and not _IS_THERE.search(text) and not (
            re.match(r"(?:i|you|we|he|she|they)\b", text, re.I) and re.match(r"(?:in|at|on|into)\b(?!.*\b(?:top|bottom|end|start|beginning|header|footer|subject|corner|cell|column|row \d)\b)", m.group(), re.I)):
        return True  # (a whole sentence, "you look great in the picture", is text)
    if (m := _IN_WHAT.search(text)) and len(text[:m.start()].split()) <= 4 and not _A_WHOLE.match(text):
        return True
    if not (m := _NEXT_TO_WORDS.search(text)):
        return False
    before, words = text[:m.start()].split(), m.group(4).strip(" \"'“”")
    # one word that happens to stand in the letter is no place ("see you after Monday"), but with a word or two in front it is ("Friday instead of Monday")
    if not (m.group(2) or m.group(3) or " " in words) and (len(before) > (3 if m.group(1) else 2) or re.search(r"\b(?:see|call|meet|are|is|can|we|i|you|left|back|not|never|even|until|soon|come|leave|home|free)\b", " ".join(before), re.I)):
        return False
    return MAC.has_the_words(words)


_ON_THE_WAY = threading.local()  # .to: the page that the request opens before the part that is read now


def among_own_things() -> bool:
    """Is a mail program or the Finder in front, where "the message from Tom" is one of yours?"""
    app, title = in_front()
    if going := getattr(_ON_THE_WAY, "to", ""):  # "open YouTube and look for the video about the login page", said in the Finder
        app, title = "", {"mail.google.com": "gmail"}.get(urlsplit(going).netloc, going)
    return (app or "").lower() in {"finder", "mail", "notes", "photos", "messages", "whatsapp", "microsoft outlook"} or bool(re.search(r"gmail|outlook|whatsapp|\bmail\b|google drive", title or "", re.I))


_PLEASE = re.compile(r"(?<!\bsay)(?<!\bspell)(?<!\bword)(?<!\bword for)(?<!\bsynonym for)(?<!\bsynonyms for)(?<!\bmeaning of)(?<!\bcalled)(?<!\band)(?<!\bplease)(?<!\bpretty)(?<!\byes)(?<!\byou)(?<=\w),? (?:please|for me please|please for me)$", re.I)  # ("google how to say please", "play Please Please Please")


def _hears_you() -> None:
    raise MAC.Told("Yes, I can hear you.")


def _parse(cmd: str) -> list[Step] | None:
    c = re.sub(r"\s+", " ", cmd.strip().rstrip(".!")).strip()
    low = c.lower()
    low = _ASKING.sub("", low)
    c = c[len(c) - len(low):] if len(low) <= len(c) else c

    if not MCP_MODE and (back := MAC.put_back(low)):
        return back
    if not MCP_MODE and NOTES is not None and (about := NOTES.command(c)):  # "remember that …", "forget …", "what do you know about me?"
        label, does = about
        return [Step(label, lambda: ANSWER.append(does()), kind="note")]
    if (then_do := after_a_no(c)) and (_UNDO.match(then_do) or re.search(r"\bback to (?!what\b|how\b)\S", then_do, re.I)
                                       or _page_opened() and not re.search(r"like|want|that", c[:-len(then_do)], re.I)):
        return _parse(then_do)  # ("No, go back" is about what was done last: the page, when that was opened just now. Else Haiku knows what it was)
    if re.fullmatch(r"send(?: it| this| that| the message| message| the mail| the email)?(?: now)?", low):
        return [Step("send it", _send_it, kind="press", data="Send")]
    if not MCP_MODE and (move := CHESS.said(low)) is not None:  # "knight to f6": without a board in front it goes to Claude
        return [Step(f"play {low}", lambda: CHESS.play(move), kind="board")]
    if low in ("search", "search it", "search that", "search for it", "search for that") and TYPED["text"] and time.monotonic() - TYPED["at"] < 30 \
            and MAC.in_search_field():
        return [_press(["enter"])]  # what you have just had typed ("type GitHub" … "search it", 2026-12-23)
    if low in ("save", "save it", "save that", "save this"):
        return [Step("press cmd+s", _save, kind="keys", data=["cmd", "s"])]
    if re.fullmatch(r"(?:no,? )?(?:(?:click|press|tap|hit|choose|select)(?: on)? )?(?:the )?(?:don['’]?t save|do not save)"
                    r"(?: it| that| this| anything| the changes| changes| button)?|"
                    r"(?:click(?: on)? )?discard(?: it| (?:the |my |all )?changes)?", low):
        return [Step("don't save", _dont_save, kind="press", data="Don't Save")]
    if (m := re.fullmatch(r"(?:quit|exit|close) (?:the |my )?(.+?)(?: app)?(?: and don['’]?t save(?: it| anything| changes)?| "
                          r"without saving(?: it| anything| (?:the )?changes)?)", low)) and find_app(m.group(1)):
        stem = Path(find_app(m.group(1))).stem

        def quit_unsaved() -> None:
            MAC.quit_app(stem)
            if _until(lambda: MAC.running(stem) is None or dont_save() or None, 4.0) is None:
                raise RuntimeError(f"{stem} is still open")
        return [Step(f"quit {stem} without saving", quit_unsaved, kind="quit")]
    if re.fullmatch(r"(?:(?:open|start|create|make|begin)(?: up)?(?: me)? )?(?:a |an |another )?(?:new claude(?: desktop| ai)?"
                    r"(?: app)? (?:chat|conversation|session)|new (?:chat|conversation|session) (?:in|on|with) (?:the )?claude"
                    r"(?: desktop)?(?: app)?)", low) and find_app("claude"):
        return [*(_parse("open claude") or []), _press(["cmd", "n"])]
    if (looks := _LOOKS_FOR.match(low)) or _OPENS.match(low):
        song = low.startswith("play")
        if looks and (m := _PLEASE.search(low)) and len(low[:m.start()].split()) > 1:  # ("play pretty please" keeps it)
            return _parse(c[:m.start()])
        if not MCP_MODE and _MAIL_AND_DO.match(low) and (low.startswith("find") or not _A_QUESTION.match(low) or any(
                re.match(rf"(?:{_DO_WITH_IT}|show (?:me )?{_ITS_PICTURES})", rest := c[m.end():], re.I) and not asks_on(c[:m.start()], rest, rest, True) for m in re.finditer(r",? (?:and|then|and then) |[,.;!?] ", c))):
            return None  # ("google how to sign a PDF and send it" is one question, "... when the museum opens and send it to Anna" is not)
        if song and not MCP_MODE and (_PLAYS_ELSEWHERE.search(low) or re.search(r"^play (?:his|her|their) (?:(?:very )?(?:new|latest|last|first|next|best|other|top|most|old|second|biggest)|songs?|music|album)|\bby (?:him|her|them)$", low)):
            return None
        if (m := re.fullmatch(r"look up ((?:all )?(?:the |my |any )?(?:e-?mails?|mails?) (?:from|about|with) .+)", low)) and among_own_things():
            return _parse("look for" + c[len("look up"):])
        new_tab = _IN_A_NEW_TAB.fullmatch(low)
        if new_tab and looks and new_tab.group(2) == " " and re.search(r"\b(?:open(?:s|ing|ed)?|links?|tabs?|loads?|pops?)\b", new_tab.group(1)):
            new_tab = None  # "how to open links in a new tab": Haiku
        if new_tab and (then := _parse(c[:new_tab.end(1)])) and all(st.kind in ("url", "search") for st in then):
            tab = _press(["cmd", "t"])
            tab.here = True  # ... for more of the site you are on: a search of YouTube stays one, whatever the blank tab is called by then
            for st in then:
                st.own_tab = True  # ("open Chrome and search for jazz in a new tab": no browser is in front yet)
            return [*([tab] if front_browser() else []), *then]
        if new_tab and looks and not MCP_MODE:
            return None  # "look up this article in another tab": Haiku sees which
        if looks and not song and not MCP_MODE and re.search(r", (?:but )?(?:i|we) (?:(?:only|just|really) (?:want|need|mean)|mean|want to keep)\b", low):
            return None  # "how to tie a tie, I only want videos"
        if looks and not song and (m := _AND_WHY.fullmatch(low)) and not _SAYS_WHERE.search(low):
            return _parse(c[:m.end(1)])
        if not MCP_MODE and (looks and (_ABOUT_TABS.search(low) if song else _SAYS_WHERE.search(low) or not _A_QUESTION.match(low) and _SAYS_HOW.search(low) or _FILM_STAYS.search(low) and MAC.film_in_front())
                             or re.search(rf"\b(?:in|on) {_TAB}\b.+", low) and (low.startswith("open") or re.search(rf"\b(?:in|on) {_TAB}\b.*\bclose\b", low))):
            return None  # Haiku reads what is to be looked for, and how
    if (said := blender_said(low)) and _front_app() == "blender" and not goes_on(low):
        return [Step(said[0], lambda: _in_blender(said[1]), kind="blender", data=said[1])]
    if m := re.fullmatch(r"(?:(?:press|hit|tap) (?:the )?)?(play|pause|play pause)(?: (?:button|key))?", low):
        return [Step("play / pause", lambda: MAC.play_or_pause(m.group(1)), kind="media", data=m.group(1))]
    if low in SHORTCUTS:
        return [_press(SHORTCUTS[low])]
    if not MCP_MODE and (moves := [move for move, _, _ in moves_in(low)]) and (
            _game_on() or _front_app() != "blender" and not re.fullmatch(r"(?:move|go) (?:up|down|left|right)", low)):
        def move(key: str) -> Step:
            def go() -> None:
                MOVED["at"] = time.monotonic()
                D.actuator.press_keys([key])
            return Step(f"press {key}", go, kind="keys", data=[key])
        return [move(key) for key in moves]
    if _game_on() and re.fullmatch(r"(?:(?:click|press|tap|hit)(?: on)? )?(?:(?:start|play|begin|open) )?(?:a |the |another )?new game(?: button)?|"
                                   r"(?:play|try) again|restart(?: the game| it)?", low):
        return [Step("new game", _new_game, kind="press", data="New Game")]
    if subject := _subject(c):
        return [Step(f"subject {subject!r}", lambda: _fill_subject(subject), kind="press", data="Subject")]
    if line := _last_line(c):
        return [Step(f"at the end: {line!r}", lambda: _write_last(line), kind="type", data=(line, False))]
    if not MCP_MODE and (drawn := PEN.quick(low)) is not None:
        return [_pen(command, drawn[0]) for command in drawn[1]]
    if re.fullmatch(r"(?:(?:hey|hello|hi|so|okay|ok) )*(?:(?:can|do) you )?hear me(?: now| okay| ok| all right)?", low):
        return [Step("answer", _hears_you, kind="answer")]
    if re.match(r"(?:search|google|look|find|rename|make|create|add|new folder)\b", low) and (plain := re.sub(r"(?<=\w),? \b(?:u+h+m*|u+m+|erm+|hmm+)\b,?(?= )", "", c, flags=re.I)) != c:
        return _parse(plain)
    if got := MAC.everyday(low, c) or _other_words(low):
        return got
    # Just a name: open it (2026-12-21: "Google Chrome" searched Google for "chrome")
    name = APP_ALIASES.get(low, low)
    if low in SITES and not low.isdigit() or (name in APPS and not APPS[name].startswith("/System/")):
        return _parse(f"open {c}")
    # watches: the common ones need no Haiku (the rest, "tell me when X shows up", go to Haiku's watch)
    if re.fullmatch(r"(?:tell|let) me(?: know)? (?:when|once|if) (?:the |my |this |that |all )?(?:downloads?|"
                    r"file) (?:is |are |has |have |gets? )?(?:done|finished|finishes|finish|complete|completes|"
                    r"completed|over|ends|downloaded)(?: downloading)?|(?:watch|wait for) (?:the |my )?downloads?",
                    low):
        def watch_downloads() -> None:
            result = add_watch("download")
            print(f"  👁 {result.get('now') or result.get('error')}", flush=True)
        return [Step("watch the downloads", watch_downloads, kind="watch")]
    if re.fullmatch(r"(?:stop|quit) watching(?: everything| for (?:it|that|now))?|(?:cancel|clear|stop|remove) "
                    r"(?:all |the |my |those |that |this )*(?:watch|watches|watchers|alerts?)", low):
        return [Step("stop watching", lambda: print(f"  👁 stopped {cancel_watches()} watch(es)", flush=True),
                     kind="watch")]
    if re.fullmatch(r"what are you watching(?: for)?|(?:list|show)(?: me)? (?:the |my )?watch(?:es|ing)", low):
        def show_watches() -> None:
            found = list_watches()
            print("\n".join(f"  👁 {describe_watch(w)}" for w in found) or "  👁 not watching anything",
                  flush=True)
        return [Step("list watches", show_watches, kind="watch")]
    # "open another tab" went to Haiku (1 s) while "open my Gmail" waited behind it
    if re.fullmatch(r"(?:open|create|make|start|get|add)(?: up)?(?: me)? (?:a |an |another |one more |the )?"
                    r"(?:new |empty |blank |fresh )?tab|another tab|a new tab", low):
        return [_press(["cmd", "t"])]
    if re.fullmatch(r"(?:open|create|make|start)(?: up)? (?:a |another )?new window", low):
        return [_press(["cmd", "n"])]
    if re.fullmatch(r"close(?: it| this| that| this one| that one| the tab| that tab| the window)?", low):
        return [_press(["cmd", "w"])]
    if got := MAC.parse(low, c):
        return got
    m = re.fullmatch(r"close (?:my |the |this |that )?(.+?)(?: tab| page| window)?", low)
    if m and len(m.group(1)) >= 4 and m.group(1) in SITES:
        url = SITES[m.group(1)]

        def close_site(url=url, name=m.group(1)) -> None:
            window = D.target()
            if window is None or not same_site(url, window.title):
                raise LookupError(f"{name} is not the tab in front")
            D.actuator.press_keys(["cmd", "w"])
        return [Step(f"close the {m.group(1)} tab (cmd+w)", close_site, kind="keys", data=["cmd", "w"])]
    if m := re.fullmatch(r"go back((?: go)? back| again)+", low):  # "go back back"
        times = 1 + len(re.findall(r"\b(?:back|again)\b", low[7:]))
        return [_press(["cmd", "["]) for _ in range(min(times, 5))]
    if m := re.fullmatch(r"(?:go to|switch to|open|show(?: me)?|select) (?:the )?(first|second|third|fourth|fifth|"
                         r"sixth|seventh|eighth|1st|2nd|3rd|[4-8]th) tab|(?:(?:go|switch|move) to |open )?tab (?:number )?([1-8]|one|two|three|four|five|six|seven|eight)"
                         r"|(first|second|third|fourth|fifth) tab", low):  # ("second tab" alone went to Claude: 2.7 s, 2026-12-31)
        said = m.group(1) or m.group(3) or ""
        n = "one two three four five six seven eight".split().index(m.group(2)) + 1 if (m.group(2) or "0").isalpha() else int(m.group(2) or 0) \
            or int(re.sub(r"\D", "", said) or 0) or "first second third fourth fifth sixth seventh eighth".split().index(said) + 1

        def to_tab(n=n) -> None:
            if (front_browser() or "").lower() not in {"google chrome", "safari", "microsoft edge", "brave browser"}:
                raise LookupError("no browser with numbered tabs is in front")
            D.actuator.press_keys(["cmd", str(n)])
        return [Step(f"tab {n} (cmd+{n})", to_tab, kind="keys", data=["cmd", str(n)])]
    if re.fullmatch(r"(?:(?:go |come |switch |get )?back to|return to|switch to|go to|open) (?:(?:my|the) )?terminal"
                    r"(?: window| app)?|(?:go |come )?back to terminal|return to terminal", low) and BRIDGE is None:
        def home() -> None:
            # (22:44: "open Terminal" ran, but macOS ignores a background program raising a window)
            if not (not MCP_MODE and bring_up()) and not D.focus_home():
                _open_app(find_app("terminal") or "/System/Applications/Utilities/Terminal.app")  # (blackbird runs as an app: any Terminal)
        return [Step("back to the Terminal running blackbird", home, kind="home")]

    m = re.match(r"^(?:press|hit|tap) (?:the )?(.+?)(?: key| button)?$", low)
    if m and m.group(1) in SHORTCUTS:
        return [_press(SHORTCUTS[m.group(1)])]
    if m and (keys := _keys(m.group(1))):
        return [_press(keys)]
    if low in ("backspace", "back space"):
        return [_press(["backspace"])]

    if takes_dictation(c):
        return None  # it is about what you will say (Live.submit)
    if _WHAT_YOU_WROTE.fullmatch(low) or _ALL_OF_IT.fullmatch(low):
        return [_take_out()]
    if (m := _TYPE_WORD.match(c)) and (not _TO_WRITE.match(c) or m.group().rstrip().endswith((",", ":", ".")) or re.match(
            r"\w+ (?:a |an |the )?(?:message|note|reply|text|comment|line)\s+(?:saying|that says|which says|to say)\b", c, re.I)):
        text, then = typed_words(c)
        if not text or then == "send?" or names_a_place(text) or low.startswith("write") and says_where_or_how(text):
            return None  # Haiku: it finds the box first, or asks before it sends
        return [_type(text, then == "enter"), *((_parse("send it") or []) if then == "send" else [])]
    m = re.match(r"^write\s+(.+?)(\s+and\s+(?:press|hit)\s+(?:enter|return)(?:\s+please)?)?$", c, re.I | re.S)
    if m:
        text = m.group(1).strip()
        said = re.match(r"^(?:a |an |the )?(?:message|note|reply|text|comment|line)\s+(?:saying|that says|which says|to say)[:,]?\s+(.+)$", text, re.I | re.S)
        if said:
            text = said.group(1).strip()
        elif _TO_WRITE.match(c):
            return None  # Haiku: it has to think of the words
        elif _GREETS.match(text) or re.search(r"\bin (?:python|javascript|java|c\+\+|html|swift|rust|go|sql)$", text, re.I) and len(text.split()) <= 4 or re.match(r"hello world (?:\w+ )?(?:in|with|using) ", text, re.I):
            return None  # "write hi to Sam": whose chat is open? "write hello world in Python": a program
        if len(text) > 1 and text[0] == text[-1] and text[0] in "\"'":
            text = text[1:-1]
        if re.search(r"(?:,|\s+and)(?:\s+then)?\s+(?:(?:send|submit|post)(?:\s+(?:it|this|that)(?:\s+to\s+[^,]{2,30})?)?|(?:click|hit|press|tap)(?:\s+on)?\s+send)(?:,?\s+(?:please|now|right away))*$", text, re.I) or names_a_place(_POLITE_END.sub("", text)) or says_where_or_how(text):
            return None
        return [_type(text, bool(m.group(2)))]

    m = re.fullmatch(r"(?:(?:scroll|go)(?: the page)?(?: back)?(?: all the way)?(?: (?:up|down))? to|jump to|back to) "
                     r"(?:the )?(?:very )?(top|bottom|end|start|beginning)(?: of (?:the |this )?page)?|"
                     r"scroll all the way (up|down)", low)
    if m:
        up = (m.group(1) or m.group(2)) in {"top", "start", "beginning", "up"}
        return [_press(["cmd", "up" if up else "down"])]
    m = re.match(r"^scroll(?: the page)? (?:back )?(up|down|left|right)(?: (?:just )?(a lot(?: more)?|(?:a |just a )?"
                 r"(?:little|bit|tiny)(?: bit)?(?: more)?|(?:some |much )?more|further|again|\d+))?$", low)
    if m or low in {"page down", "page up"}:
        direction = m.group(1) if m else low.split()[1]
        size = (m.group(2) if m else None) or ""
        amount = int(size) if size.isdigit() else 2 if re.search(r"little|bit|tiny", size) else \
            15 if "lot" in size or "much" in size else 8 if re.search(r"more|further", size) else 5
        if not m:
            amount = 10

        def scroll() -> None:
            if direction in ("up", "down"):
                SCROLLED[0] = direction
            D.actuator.scroll(direction, amount)
        return [Step(f"scroll {direction} {amount}", scroll, kind="scroll")]

    m = re.match(r"^(?:(?:set|put|turn) )?(?:the |my )?volume (?:(?:up |down )?to |at )?(\d{1,3})(?:%| percent)?$", low)
    if m:
        level = int(m.group(1))
        return [Step(f"volume {level}", lambda: _volume(level=level))]
    if low in {"volume up", "louder", "turn it up", "turn up the volume"}:
        return [Step("volume up", lambda: _volume(delta=10))]
    if low in {"volume down", "quieter", "turn it down", "turn down the volume"}:
        return [Step("volume down", lambda: _volume(delta=-10))]
    if low in {"mute", "mute volume", "mute sound"}:
        return [Step("mute", lambda: _volume(mute=True))]
    if low in {"unmute", "unmute volume", "unmute sound"}:
        return [Step("unmute", lambda: _volume(mute=False))]

    m = re.match(r"^(?:search youtube for|youtube search|search on youtube for|search on youtube|"
                 r"play) (.+?)(?: on youtube)?$", low)
    if m and (low.startswith(("search youtube", "youtube search", "search on youtube"))
              or low.endswith("on youtube")):
        q = m.group(1)
        if not MCP_MODE and not low.startswith("play") and _ONLY_SEEN.search(q):
            return None  # "search YouTube for his interviews": Haiku sees whose
        if low.startswith("play"):
            return [Step(f"play the first {q!r} on YouTube", lambda: _play_first(q), kind="video", data=q)]
        url = "https://www.youtube.com/results?search_query=" + quote_plus(q)
        return [Step(f"youtube search {q!r}", lambda: _open(url), kind="url", data=url)]

    m = re.match(r"^(?:search|look up)(?: on| in)? (youtube|amazon|github|google maps|maps|wikipedia|google) "
                 r"for (.+)$", low)  # "search Wikipedia for Ada Lovelace" (2026-12-21)
    if m and not MCP_MODE and _ONLY_SEEN.search(m.group(2)):
        return None
    if not m and not MCP_MODE and re.match(r"(?:search|look up) (?:on|in) (?:youtube|amazon|github|google|wikipedia)\b", low):  # "look up on YouTube how to bake bread"
        m = re.match(r"(?:search|look up) (?:on|in) (youtube|amazon|github|google maps|wikipedia|google) (?!(?:drive|calendar|docs?|photos?|sheets?|images?|news|flights|translate|chrome|prime|music|studio|kids|issues|maps|mail|for|and|or|"
                     r"instead|again|please|now|it|this|that|these|those|them)\b)(.+)$", low)
        if not m or _ONLY_SEEN.search(m.group(2)) or re.search(r"\b(?:his|her|their)\b|\bthe same\b", m.group(2)) or re.search(r"\b(?:my|our)\b|\bi\b", m.group(2)) and not re.match(r"how (?:to|do|can)\b", m.group(2)):
            return None
    if m:
        site, q = {"maps": "google maps"}.get(m.group(1), m.group(1)), _query(m.group(2))
        url = SEARCH_URLS[site] + quote_plus(q)
        return [Step(f"{site} search {q!r}", lambda: _open(url), kind="url", data=url)]

    m = re.match(r"^(?:search|look up|look for)(?: for)? (.+) (?:on|in) (youtube|amazon|github|google maps|"
                 r"maps|wikipedia|google)(?: instead of \w+| instead| for me| now| again| thanks| thank you| real quick| quickly)*$", low)
    if m and not MCP_MODE and _ONLY_SEEN.search(_query(m.group(1))):
        return None
    if m:
        q, site = _query(m.group(1)), {"maps": "google maps"}.get(m.group(2), m.group(2))
        url = SEARCH_URLS[site] + quote_plus(q)
        return [Step(f"{site} search {q!r}", lambda: _open(url), kind="url", data=url)]

    if re.fullmatch(r"(?:search|google|look up|look for)(?: for)? (?:it|this|that|them|him|her|these|those|here|there|something|this one|that one)", low):
        return None  # Haiku sees what "it" is
    net = r"(?:the )?(?:internet|web|net)(?! (?:page|site|history|browser)s?\b)"
    m = re.match(rf"^(?:google|google search(?: for)?|search google(?: for)?|search {net} for|(?:search|look|look up|find) (?:(?:in|on) {net}(?: for)?|online for)|(?:search|look up|find out|look) online(?= (?:how|what|where|when|why|who|which)\b)) (?!(?:and|or|for)\b)(.+)$", low) \
        or re.match(rf"^(?:search for|look for|search|look up|find) (?!(?:for|out|me|us|at|up|how|what|where|when|why|who|which|it|this|that|them)\b)(.+?),? (?:on|in) {net}$", low) \
        or re.match(r"^(?:search for|look for|look up|find) ((?:an?|some) (?!\w+ (?:to|for)\b).+ online)$", low)  # ("look for a plumber online"; but "GTA online" is a game)
    if m:
        q = re.sub(r" real quick$", "", m.group(1))
        if not MCP_MODE and _ONLY_SEEN.search(q):
            return None  # Haiku sees who and what is meant
        url = SEARCH_URLS["google"] + quote_plus(q)
        return [Step(f"google {q!r}", lambda: _open(url), kind="url", data=url)]

    if (m := re.fullmatch(r"(?:search|look)(?: for)? (.+?) (?:on|in) (?:this|the) (?:page|article|text|document)|search (?:this|the) (?:page|article|text|document) for (.+)", low)) and site_of(in_front()[1] or "") != "youtube":
        return _parse(f"find {m.group(1) or m.group(2)} on this page")
    m = re.match(r"^(?:search|look up|look for)(?: for)? (.+)$", low)
    if m and not MCP_MODE and (not low.startswith("look up") and (_A_THING.match(m.group(1)) or _THE_THING.match(m.group(1)) and among_own_things()) or re.match(r"(?:in |through )?(?:my|the) (?:e-?mails?|mails?|inbox|messages) for\b", m.group(1))):
        return None  # Haiku sees where such a thing would be
    if m and not MCP_MODE and (_ONLY_SEEN.search(m.group(1)) or re.match(r"(?:(?:it|this|that|them) )?(?:on|in) (?:the )?(?:internet|web|net)\b", m.group(1)) or not _A_QUESTION.match(low) and _OTHER_PLACE.search(m.group(1))
                               or not low.startswith("look up") and among_own_things() and re.match(r"[\w'’]+['’]s (?:\w+ )?(?:attachment|file|folder|mail|e-?mail|message|photo|picture|document|invoice|letter)s?\b|all (?:the )?(?:pdf|photo|picture|document|attachment|file|invoice)s?\b|my (?!(?:horoscope|zodiac|star sign|nearest|closest|local|favou?rite)\b)|the (?:[\w'’]+ ){0,2}?(?:"
                                                                                                           r"invoices?|contracts?|tickets?|resum[eé]s?|cv|files?|letters?|receipts?|photos?|pictures?|reports?|documents?|presentations?|budgets?|spreadsheets?|forms?|bookings?|reservations?|confirmations?|passwords?|codes?|attachments?|pdfs?|statements?|bills?|agreements?|drafts?|notes?|essays?|homework|thesis|applications?|offers?|quotes?|certificates?|scans?|screenshots?|downloads?|slides|folders?|e-?mails?|mails?|messages?|ones?)(?: (?:from|of|about|for|with|that|i|we|to|called|named)\b.*| [\w'’]+ (?:sent|gave|made|took|wrote|shared|bought|needs?|asked)\b.*)?$|the (?:folder|file|document) \w|"
                                                                                                           r"unread\b|(?:pdf|word|excel) files?\b", m.group(1))):
        return None  # ... and what "this" or "she" is
    if m and (q := _query(m.group(1))) in SITES and len(q) >= 4 and q not in ("2048", "excalidraw"):  # "search YouTube on it" (19:51)
        return _parse(f"open {q}")
    if m and (q := re.sub(r" real quick$", "", _query(m.group(1)))):
        step = Step(f"search {q!r} on the site in front, else Google", lambda: None, kind="search", data=q)
        step.pointed = bool(_POINTS_THERE.search(m.group(1))) and not re.search(r"\b(?:there|here)$", q)
        return [step]

    m = re.match(r"^(?:open|go to|visit) (youtube|amazon|github|google maps|maps|wikipedia) (?:and |, )?(?:then )?"
                 r"(?:search|look up|find)(?: for)? (.+)$", low)
    if m:
        site, q = m.group(1), m.group(2)
        url = SEARCH_URLS[{"maps": "google maps"}.get(site, site)] + quote_plus(q)
        return [Step(f"{site} search {q!r}", lambda: _open(url), kind="url", data=url)]

    if (m := _NTH_VIDEO.match(low)) and ("video" in low or (w := D.target()) is not None and "youtube" in w.title.lower()):
        n = ORDINALS.get((m.group(1) or "").lower()) or ORDINALS.get((m.group(2) or "").lower()) \
            or int(m.group(2))

        def play(n=n) -> None:
            spot = nth_video(n)
            D.actuator.click(spot.x, spot.y, "left", False)
        return [Step(f"click video {n if n > 0 else 'last'} on YouTube", play, kind="video", data=n)]

    if m := re.match(r"^(?:(?:go|come|switch|take me) back to|return to|back to) (?:the |my )?(.+?)(?: app| window)?(?: again)?$", c, re.I):
        name = m.group(1).lower()  # an app that is open: "go back to Claude"
        path = APPS.get(APP_ALIASES.get(name, name))
        if path and has_windows(Path(path).stem):
            return [Step(f"open {Path(path).stem}", lambda: _open_app(path), opens_app=path, kind="open", data=Path(path).stem)]
    if again := re.match(r"^(?:open|go to|switch to|show) (?:the |my )?(.+?)(?: app)? again$", c, re.I):
        if find_app(again.group(1)):
            c = c[:-len(" again")]
    if re.fullmatch(r"start over(?: again| please)*", low):
        return None  # (what? It opened VoiceOver, for its "over". In a film it is known by now)
    m = re.match(r"^(?:open|launch|start|go to|goto|visit|switch to|bring up|show) (?:the |my )?(.+?)"
                 r"(?: in (google chrome|chrome|safari|firefox|arc|brave|edge))?$", c, re.I)
    if m:
        what, browser = m.group(1).strip(), (m.group(2) or "").lower() or None
        # An app you name as one, or one you installed yourself with this exact name, beats the
        # website (2026-12-21: "open the Claude desktop app" opened claude.ai in Chrome). Apple's own
        # Mail / Calendar / Maps don't: "open mail" stays Gmail; "open the mail app" is Mail.
        said_app = re.search(r"\s+(?:desktop app|desktop application|mac app|app|application|desktop)$", what, re.I)
        if said_app or not browser:
            name = what[:said_app.start()] if said_app else what
            path = find_app(name) if said_app else (
                APPS.get(APP_ALIASES.get(name.lower(), name.lower())) if name.lower() in SITES else None)
            if path and (said_app or not path.startswith("/System/")):
                return [Step(f"open {Path(path).stem}", lambda: _open_app(path), opens_app=path,
                             kind="open", data=Path(path).stem)]
        url = as_url(what)
        if url:
            app = BROWSERS.get(browser) if browser else None
            step = Step(f"open {url}" + (f" in {app}" if app else ""), lambda: _open(url, app),
                        kind="url", data=url)
            step.browser = app
            return [step]
        path = find_app(what)
        if path:
            return [Step(f"open {Path(path).stem}", lambda: _open_app(path), opens_app=path,
                         kind="open", data=Path(path).stem)]
        return None

    m = re.match(r"^(double|right)[ -]click (?:on )?(?:the )?(.+?)$", c, re.I)
    if m:
        kind = m.group(1).lower()
        return [_click(m.group(2), "right" if kind == "right" else "left", kind == "double")]

    m = re.match(r"^(?:click|press|tap|hit) (?:on )?(?:the )?(.+?)$", c, re.I)
    if m and not incomplete(c) and m.group(1).lower() not in ("and", "or"):  # (23:09: a bare "Click on" clicked the word "on")
        return [_click(m.group(1))]

    return None


# Words that start a command. "and" or a comma before one of them starts a new clause.
CLAUSE_VERBS = (
    "open|go|search|google|look|find|click|double[- ]click|right[- ]click|tap|press|hit|type|write|"
    "scroll|play|pause|resume|mute|unmute|close|quit|show|send|reply|read|tell|check|set|turn|make|"
    "create|select|choose|copy|paste|save|download|add|delete|remove|watch|visit|switch|take|zoom|"
    "start|launch|bring|move|put|fill|sign|log|navigate|skip|like|subscribe|call|compose|book|order|"
    "buy|share|bookmark|refresh|reload|maximize|minimize|enter|return|answer|forward|archive|star|draw|build|render|"
    "duplicate|pin|snap|tile|drag|hide|lock|cut|swipe|minimise|maximise|center|centre|exit|rename|undo|redo")
_STRONG_CUT = re.compile(r"\s*(?:[.;!?](?:\s+|$)|,?\s*\b(?:(?<!\bevery now )and then|(?<!\bevery now and )then|after that|and after that|"
                         r"afterwards)\b,?(?=\s*\S))\s*", re.I)
_WEAK_CUT = re.compile(r"\s*(?:,\s*(?:and\s+)?|\s+and\s+)(?=(?:" + CLAUSE_VERBS + r")\b)", re.I)
_TYPING = re.compile(r"^(?:type|write|enter text|dictate)\b", re.I)
# Apple's recognizer writes run-on speech without commas: "search Gotham Chess in it open the first
# video unmute it". A command word followed by "the", "it", "my"... starts a new clause, unless the
# word before shows it is part of the sentence ("how to open the door", "I want to go back").
_BARE_CUT = re.compile(r"(?<![\w'’])([\w'’]+)(\s+)(?=(?:open|click|play|pause|close|unmute|mute|scroll|go|reply|select|"
                       r"watch|switch|press|show|turn|like|subscribe|skip|type|return)\s+(?:the|a|an|my|it|"
                       r"this|that|first|second|third|last|new|another|on|to|back|up|down|in|out|off|him|her|"
                       r"them|all)\b)", re.I)
_NOT_BEFORE_CUT = {"to", "how", "can", "could", "would", "will", "should", "do", "does", "did", "i", "we",
                   "you", "they", "please", "and", "not", "dont", "don't", "lets", "let's", "me", "then",
                   "also", "so", "just", "search", "type", "write", "google", "find", "look", "or", "us",
                   "want", "need", "must", "may", "might", "never", "always", "often", "who", "that", "which",
                   "shift", "cmd", "command", "option", "alt", "control", "ctrl", "double", "right", "left"}
# ... and so does any command word right after an app or site name: "go to YouTube click the first".
# (Not search: "go to YouTube search X" is one fast step.)
_NAME_CUT = re.compile(r"\b(?:" + "|".join(sorted({re.escape(k) for k in list(SITES) + list(BROWSERS)
                                                     + ["terminal", "notes", "calculator", "finder"]
                                                     if len(k) >= 4}, key=len, reverse=True))
                       + r")\b(\s+)(?=(?:open|go|click|play|pause|close|unmute|mute|scroll|type|press|"
                         r"reply|watch|show|select|return|switch)\b)", re.I)
_LEAD = re.compile(r"^(?:(?:and|so|also|please|um+|uh+|now|okay|ok|then)\b[\s,]*)+", re.I)
_LONE = {"type", "write", "search", "click", "open", "go", "press", "and", "um", "uh", "so", "okay",
         "ok", "then", "also", "please", "now", "tap", "find", "look"}
_JOINS = re.compile(r"\b(?:and|then|or|the|a|an|my)$", re.I)
DANGLING = re.compile(r"\b(?:and|then|or|to|the|a|an|for|with|of|in|on|my|at|from|about)$", re.I)
# "click on the third" [pause] "email": wait for what it is
UNFINISHED = re.compile(DANGLING.pattern[:-2] + r"|the (?:first|second|third|fourth|fifth|last|next|top)|"
                        # "I don't" [breath] "like the black hat", "click on don't" … "save" (2026-12-22)
                        r"i|i don'?t|i want|i need|i would like|i'd like|don'?t|can you|could you|will you|"
                        r"let|let it|let them|make|make it|make sure|it should|they should|because|so that|with(?: a| the)|"
                        r"by the way|instead of|and also|as well as|is|are|was|were|its|their|his|her|your)$", re.I)
# These small words may also be the very end of what you say: "turn the wifi off and then turn it on" was cut down to "... turn it",
# and "zoom in" did nothing, both four seconds later (2026-12-26, 22:52).
_ONE = r"(?:i|we|you|he|she|it|they)"
_THAT_ONE = r"(?:i|we|you|he|she|it|they|this|that|these|those)"
_WHERE_TO = r"(?:about|for|from|to|at|on|in|with|of)"
_ASKED = r"\b(?:what|who|whom|which|where|whose)\b"
_NO_AND = r"(?!(?:and|but|because|so|or|then|please|time|day)\b)[\w'’]+"
_THE_ONE = rf"\b(?:the|(?<!after )(?<!before )that|which|what|where|whatever|whoever)(?: {_NO_AND}){{0,4}} {_ONE}"  # "the tab I", "what I"
_BUSY = r"(?:look|talk|wait|work|listen|point|think|refer|play|sit|stay|com|search|pay|speak|apply|ask)ing"
_SWITCHABLE = (r"(?:wi-?fi|bluetooth|lights?|lamp|sound|volume|music|video|radio|tv|subtitles|captions|camera|mic|microphone|screen|dark mode|"
               r"night shift|do not disturb|airplane mode|airdrop|vpn|hotspot)")
_NOT_ON = r"(?!(?:to|into|onto|click|tap|press|look|search|hover|focus|comment|based|on|off|up|down)\b)"
_ENDS_WELL = re.compile("(?:" + "|".join((
    # "turn it on", "turn the sound back on"; not "turn it down on", "turn to the page on"
    rf"\b(?:turn|switch|flip|power)(?:ed|ing)? (?:{_NOT_ON}[^\s.,;!?]+ ){{0,8}}{_NOT_ON}(?!(?:turn|switch|over|around|left|right|and|then|or)\b)[^\s.,;!?]+ on",
    rf"^(?:(?:and|then|please) )*(?:the |my )?{_SWITCHABLE}(?: back)? on", rf"\bis (?:the |my )?{_SWITCHABLE}(?: still| already)? on",
    rf"\b(?:turn|switch)\b.* off\b[^.!?]*\b(?:and|then) (?:back |(?:the |my )?{_SWITCHABLE} )?on",
    rf"\b(?:leave|keep|put) (?:(?:the|my) )?{_SWITCHABLE}(?: back)? on", r"\b(?:leave|keep) (?:it|this|that|them) on",
    r"\bput (?:(?:some|a|the|my|that|this|another) )?(?:\S+ )?(?:music|songs?|playlist|album|video|film|movie|podcast)(?: back)? on",
    r"\boff and(?: then)?(?: back)? on", r"\b(?:and so|later|from now|hold|hang) on", r"\badd[ -]on",
    r"\bzoom(?:ed|ing)? (?:(?:back|right|way|further|more|(?:a )?(?:little|tiny)(?: bit)?|a bit) )*in",
    r"\b(?:log|sign|logged|signed|logging|signing)(?: (?:me|us))?(?: back)? in", r"\b(?:opt|plug|check|clock)[ -]in",
    r"\b(?:fill|type) (?:it|this|that|them|everything|all of (?:it|them)) in",
    # "What is this about?", "Where is he from?", "Who are you talking to?", "Which one should I go with?", "Which tab was I on?"
    rf"\bwhat(?: is| are| was| were|['’]s|['’]re) (?:{_THAT_ONE}|the)(?: {_NO_AND}){{0,3}} about",
    rf"\b(?:what|who|where)(?: is| are| was| were|['’]s|['’]re) {_THAT_ONE}(?: {_NO_AND}){{0,2}} (?:for|from)",
    rf"{_ASKED}.* (?!(?:is|are|was|were|be|and)\b)[\w'’]+ (?:just |still |even )?{_BUSY} {_WHERE_TO}",
    r"\bwhat['’]s going on",
    rf"{_ASKED}.* {_ONE} (?:just )?(?:go with|consist of|come from|belong to|(?:talk|speak|listen) to|work (?:for|on|with|at)|look (?:at|for|like)|wait for|stand for|refer to|depend on|live in|(?:pay|ask|sign up) for|play (?:with|for)|start with)",
    r"\bwhat (?:is|are|was|were) (?:\S+ ){1,3}made of", rf"{_ASKED}(?: {_NO_AND}){{0,3}} (?:was|were|am|are|is) {_ONE} (?:on|in|at|from|with)",
    # "Go back to the tab I was on", "show me what I was working on", "the song we listened to"
    rf"{_THE_ONE}(?: (?:was|were|am|are|is)|['’](?:m|re|s))(?: just| still)?(?: {_BUSY})? {_WHERE_TO}",
    rf"{_THE_ONE} (?:just )?(?:went|came|looked|talked|spoke|listened|started|paid|asked|searched|worked|waited) {_WHERE_TO}",
    # "Tell me what this is", "how old she is", "leave it as it is", "put it back like it was"
    rf"\b(?:what|who|where|how(?: (?!far\b)\w+)?|why|which one) (?:{_ONE}|this|that|these|those|(?:his|her|its|their|my|your) \w+) (?:is|are|was|were)",
    r"\b(?:who|where|how (?:old|tall|high|big|heavy|deep|rich)) the \w+(?: \w+)? (?:is|are|was|were)", r"\b(?:how (?:old|tall|high|big|rich)|who) (?!else\b)\w+(?: \w+)? (?:is|was)",
    r"\bwhat (?:time|day) it is", r"\b(?:to|at) the (?:very )?top", r"\b(?:see you|until|till|by|back|since) then",
    r"\b(?:like|as|way) (?:it|they) (?:is|are|was|were)",
    r"\b(?:call|phone|ring|facetime|google|by) her", r"\b(?:it|this|that|them|these|those) (?:to|for|with|from) her")) + ")$", re.I)


_HARMLESS = re.compile(r"(?:^|\b(?:and|then) )(?:scroll|zoom|skip|go (?:back|up|down|forward)|pause|mute|unmute|open [\w.]+$)\b[^,.]*$", re.I)
_CARRY_ON = re.compile(r"(?:(?:and|please|just|ok(?:ay)?|yes) )*(?:go|carry|read|move) on", re.I)  # or the start of "go on YouTube"


def unfinished(text: str) -> bool:
    """Does more have to come? "Scroll down and", "click on the third"; but not "zoom in" or "what is this about"."""
    if WINDOW.MEMORY.KEEP_WHAT.fullmatch(text.strip(" ,.!?")):  # "Remember that" … "my sister's name is Anna"; soon after an answer it means that
        return time.monotonic() - LAST["at"] > 45
    return bool(UNFINISHED.search(text)) and not _ENDS_WELL.search(text)


def without_the_end(text: str) -> str:
    """What is left of an unfinished sentence when nothing came after it: "scroll down and" is "scroll down". A "to" or "on" goes
    only from a step that does no harm ("scroll down to"); else it stays, and says that something is missing. "Send it to" was
    cut down to "send it", and that sends."""
    if _ENDS_WELL.search(text):
        return text
    while (short := _JOINS.sub("", text).rstrip(" ,")) and short != text:
        text = short
    short = DANGLING.sub("", text).rstrip(" ,")
    return short if short != text and _HARMLESS.search(short) and plan(short) else text


_INCOMPLETE = re.compile(r"(?:(?:double[- ]|right[- ])?(?:click|tap|press|hit)(?: on)?|type(?: in| out)?|write|"
                         r"search(?: for| up)?|look (?:for|up)|open(?: up)?|go to|select|choose|switch to|show me|"
                         r"put|set|launch|navigate to|scroll)(?: the| a| an| my)?", re.I)


def incomplete(text: str) -> bool:
    """A command cut off before what it is about: "click on", "can you type", "open the"."""
    bare = bare_command(text)
    return bool(_INCOMPLETE.fullmatch(bare)) and bare.lower() not in SHORTCUTS


def keep_place(clauses: list[str]) -> list[str]:
    """ "In Claude" / "using Safari" said on its own belongs to the clause after it (voice hands over
    clauses one by one; split_plan reads "In Claude, type hello" as one request). So does a command cut
    off by a breath ("click on" … "Send"), unless you began again ("click on" … "click on Send")."""
    merged: list[str] = []
    for clause in clauses:
        if merged and incomplete(merged[-1]):
            again = re.match(rf"(?:{CLAUSE_VERBS})\b\s+\S", bare_command(clause), re.I)
            merged[-1] = clause if again else f"{merged[-1]} {clause}"
        elif merged and _LEADING_PLACE.match(merged[-1]) and len(merged[-1].split()) <= 4:
            merged[-1] = f"{merged[-1]}, {clause}"
        else:
            merged.append(clause)
    return merged


_FOR_THE_FILM = re.compile(r"\s*(?:(?:and|then) )*(?:(?:pause|stop|freeze|hold|mute|unmute|close|quit)\b|(?:play|turn|take|make) (?:it|this|the (?:video|film|volume|sound)|up|down|a screenshot)\b)", re.I)
# these also belong to a scene ("the part where the players go back to the dressing room"): only after a comma or an "and"
_THEN_IN_THE_FILM = re.compile(r"\s*(?:(?:and|then) )*(?:(?:like|share|download) (?:it|this|the (?:video|channel|film))\b|subscribe\b|scroll (?:up|down|to)\b|click\b|skip (?:it|the ad|ahead)\b|turn (?:on|off) (?:the )?(?:subtitles|captions|sound)\b"
                          r"|open (?:a|another) (?:new )?tab\b|go (?:back(?! to\b)|full ?screen)\b)", re.I)


_DISLIKED = re.compile(r"^\s*(?:(?:no|nope|hmm|ah|oh|well|actually|sorry)\b[ ,.!]*)*(?:\bno|\bnope|i (?:don['’]?t|do not) (?:like|want) (?:that|it|this)|that(?: is|['’]s) (?:not (?:good|right|it)|worse|bad))[ ,.!]*$", re.I)
_GO_BACK = re.compile(r"\s*(?:(?:please|just|and|then) )*(?:go back|undo|(?:put|set|change|turn|take) (?:it|that) back|back to (?:what|how) it was)\b", re.I)


_UNDO = re.compile(r"(?:(?:please|just|and|then) )*undo\b", re.I)


def _page_opened() -> bool:
    """Did the last step done at once open a page? A click only when another title stands there since."""
    return LAST_KIND["kind"] in ("url", "search", "video") or LAST_KIND["kind"] == "click" and in_front() != LAST_KIND.get("was")


def after_a_no(text: str) -> str:
    """ "Undo that" of "No. Undo that": what is to be done when somebody does not like what they see."""
    return next((text[m.end():] for m in re.finditer(r"[ ,.!?;]+", text) if _DISLIKED.search(text[:m.start()]) and _GO_BACK.match(text[m.end():])), "")


def _pieces(text: str) -> list[tuple[int, int, bool]]:
    """Where a request is cut: (start, end, did a new sentence start here?). Cuts at sentence ends, "then" / "after that",
    and at "and" or a comma before a command word ("... and click the first video"). Text after "type" keeps its "and"s and commas."""
    cuts = sorted([(m.start(), m.end(), True) for m in _STRONG_CUT.finditer(text)]
                  + [(m.start(), m.end(), False) for m in _WEAK_CUT.finditer(text)]
                  + [(m.start(2), m.end(2), False) for m in _BARE_CUT.finditer(text)
                     if m.group(1).lower().replace("’", "'") not in _NOT_BEFORE_CUT
                     and not m.group(1).lower().replace("’", "'").endswith(("n't", "'ll", "'d"))]
                  + [(m.start(1), m.end(1), False) for m in _NAME_CUT.finditer(text)])
    pieces, start, fresh = [], 0, True
    for a, b, strong in cuts:
        if a < start or strong and text[a:a + 1] == "." and (text[b:b + 1].islower() and re.search(
                r"\b(?:[ap]\.m|mr|mrs|ms|dr|prof|st|vs|e\.g|i\.e|etc|mg|tsp|tbsp|lbs?|oz|ft|approx|jr|sr|ave|rd|blvd|min|hrs?|no|inc|ltd|co|dept|vol)$", text[start:a], re.I)
                or text[b:b + 1].isdigit() and re.search(r"\b(?:no|approx|vol|jan|feb|mar|apr|jun|jul|aug|sept?|oct|nov|dec|fig|ch)$", text[start:a], re.I)):
            continue
        so_far, then = _bare_start(text[start:a]), _bare_start(text[b:])
        first_of_it = _clause(_STRONG_CUT.split(then, maxsplit=1)[0])
        if strong and text[a:a + 1] == "." and (re.search(r"\bp\.(?:p\.)?s$", text[start:a], re.I) or re.search(r"\b(?:Mr|Mrs|Ms|Prof|PS|PPS|vs)$", text[start:a])
                                                or re.search(r"\b(?:Dr|St|Mt|Jr|Sr|Ave|Rd|(?!I$)[A-Z])$", text[start:a]) and not _THEN_DO.match(then) and not re.match(rf"(?:{CLAUSE_VERBS}|empty|press|hit|scroll|stop|pause|undo|save|send|click)\b", then, re.I)
                                                and not (first_of_it and plan(first_of_it))):
            continue  # "write P.S. we still have your umbrella" typed "P.S"; "Find the mail from Dr. Lind"; but "Rename this to Main St. Close the window."
        if strong and not re.search(r"[.;!?]", text[a:b]) and re.match(r"write\b", so_far, re.I) and not (first_of_it and (re.match(r"(?:save|send|print|undo|select|delete|read|scroll|make|underline) (?:it|this|that|the|my|everything|all|up|down)\b", then, re.I) or plan(first_of_it))):
            continue  # "write we ate and then went home"
        if not strong and re.match(r"play\b", so_far, re.I) and re.match(r"like (?!(?:it|this|that|the (?:video|song|clip))\b)", then, re.I) and not re.search(r"[,&]|\band\b|\bthen\b", text[a:b], re.I):
            continue  # "play bands like the Beatles"
        if not strong and _SEARCHES.match(so_far) and asks_on(so_far, then, first_of_it, bool(re.search(r"[,&]|\band\b|\bthen\b", text[a:b], re.I))):
            continue  # "google how to copy and paste" pasted; "google movies like the Notebook"
        if not strong and _TYPING.match(_LEAD.sub("", text[start:a].strip())) \
                and not (pieces and _IN_IT.search(text[start:a]) and not _GOES_ALONG.match(text[b:]) and typed_there(it := _clause(text[start:a]), plan(_I_WANT.sub("", _clause(text[slice(*pieces[-1][:2])])))) != it):
            continue  # (after "type YouTube in it" the text is over)
        if _LAST_LINE.match(bare_command(text[start:a])) and not (re.search(r"[.!?;]", text[a:b]) and (then := _clause(_STRONG_CUT.split(_LEAD.sub("", text[b:]), maxsplit=1)[0])) and plan(then)):
            continue  # "a line at the end that says I will sign it tonight and send it": half of it was written and the mail sent. Cut only before a command of its own
        if not strong and MAC.FILM_SPOT.match(_LEAD.sub("", text[start:a].strip())) and not _FOR_THE_FILM.match(text[b:]) \
                and not (re.search(r",|\band\b", text[a:b], re.I) and _THEN_IN_THE_FILM.match(text[b:]) and not re.search(r"\b(?:like|comment|share|says?|said|saying|tells? \w+ to|asks? \w+ to)\s*$", text[start:a], re.I)):
            continue  # "find the part where people watch the sunset"
        if any((over_a_stop or not re.search(r"[.;!?]", text[a:b])) and first.match(so_far) and rest.match(then) for first, rest, over_a_stop in _BELONG):
            continue
        if not strong and _GIVES_A_NAME.match(so_far) and ("," in text[a:b] and re.fullmatch(r"[\w'’]+ and [\w'’]+", first_of_it) or re.fullmatch(r"[\w'’]+", first_of_it) and (not re.match(r"(?:paste|refresh|reload|undo|redo)$", first_of_it, re.I) or re.search(rf"(?:called|named|to|as|it) (?:{CLAUSE_VERBS})$", so_far, re.I)) or _TO_THE_FILE.match(then) or not _THEN_DO.match(then) and not (first_of_it and plan(first_of_it))):
            continue  # "a folder called print and sign", "rename this to cut and paste notes"
        if not strong and _REMINDS.match(so_far):
            continue  # "remind me in 10 minutes to save my work and close the window": the window was closed at once
        if not re.search(r"[.!?;]", text[a:b]) and WINDOW.MEMORY.to_keep(so_far) and (
                re.search(r"\b(?:always|never|when(?:ever)?|every|usually|i mean|means|instead|if|and|or)\b", so_far, re.I) or not (first_of_it and parse(first_of_it))):
            continue  # "remember that when I say movie night I mean open YouTube and full screen"
        if _DISLIKED.search(text[start:a]) and _GO_BACK.match(text[b:]):
            continue  # "No, I don't like that, go back" is one thing to do
        if a > start:
            pieces.append((start, a, fresh))
            fresh = strong
        else:
            fresh = fresh or strong
        start = b
    pieces.append((start, len(text), fresh))
    for n, (a, b, fresh) in enumerate(pieces):  # "find the mail from Anna. Thanks. Archive it.": the one that was found, whatever is said between
        if _FINDS_MAIL.match(_bare_start(text[a:b])):
            for k in range(len(pieces) - 1, n, -1):
                if _TO_THE_MAIL.match(_bare_start(text[slice(*pieces[k][:2])])):
                    return [*pieces[:n], (a, pieces[k][1], fresh), *pieces[k + 1:]]
    return pieces


_SEARCHES = re.compile(r"(?:just )?(?:google|search|look up|look for|look (?:on|in)|find|youtube)\b", re.I)
_ASKS_HOW = re.compile(r"(?:just )?(?:google|search|look up|look for|find(?: out)?|youtube)(?: (?:on|in) \w+)?(?: \w+ for| for)? (?:how|where|what|when|why|who|which|whether|can|does|do|is|are|should)\b", re.I)
# (what is a command of its own behind a question that is looked up)
_A_NEW_THING = re.compile(r"(?:(?:play|open|click|show|read|select|watch) (?:me\b|the (?:first|second|third|last|top|next|video|page|article|results?|mail|app)\b|this\b|that\b|my\b|some\b|(?-i:[A-Z]))|(?:play|open|click|read) it\b(?! (?:and|by|in|with|for)\b)|scroll\b|go (?:back|to|down|up)\b|"
                          r"close (?:this|that|the (?:tab|window|video|page|app))\b|switch to (?:the\b|my\b|(?-i:[A-Z]))|tell me\b|pause (?:the|this|it)\b|(?:mute|unmute|skip)\b|turn (?:on |off |up |down )?(?:the )?(?:volume|sound|music|wi-?fi|dark mode|light mode|captions|subtitles)\b|set a\b|press\b|hit\b|make (?:it|this) full ?screen)", re.I)
_NEW_AFTER = re.compile(r"(?:google|look up|look for|search|youtube|find (?:me|us|the|an?|some|my|out)|call (?:me|my|mom|dad|(?-i:[A-Z]))|remind me|(?:close|quit) (?:(?-i:[A-Z])|(?:the )?(?:app|browser|finder|mail|notes))|refresh|reload|(?:pause|stop|mute|unmute)$|"
                        r"(?:open|click|tap|select|show|play|watch|read|pick|choose)(?: on)?(?: me)? (?:an? |the |another )?(?:new |very )?(?:best|first|second|third|last|top|next|newest|latest|cheapest|other|new|tab|window|video|maps?|notes?|mail|e-?mail|calendar|settings|finder|safari|chrome|results?|link)\b|"
                        r"take (?:an?|another) screenshot|make (?:me )?(?:an? )?(?:new )?(?:note|folder|document|file|event|reminder|list)\b|copy (?:the|this) (?:link|address|url|page)|(?:add|send|write|save|put|move|copy|paste|forward|e-?mail|text) (?:it|this|that|them|the \w+) (?:to|in|into|on|down)(?: to)? (?:my|the|a|(?-i:[A-Z])|\w+ (?:folder|list|notes?))|"
                        r"show me\b|put (?:on|some)\b|(?:start|set) (?:a|the|my) timer|check (?:my|when|the|if)\b|look at\b|take me\b|read (?:me|the|it|this)\b|bookmark\b|make (?:it|this|that|the (?:text|page|window|font)) (?:bigger|larger|smaller|louder|quieter|full)|"
                        r"(?:write|send) (?:an? |another )?(?:e-?mail|mail|message|note|letter|text)\b|(?:write|send|text|tell|e-?mail|message) (?-i:[A-Z]))", re.I)
_TO_DO_IT = r"(?:to|do i|do you|do we|can i|can you|can we|should i|should we)"


def asks_on(so_far: str, then: str, first: str, joined: bool) -> bool:
    """Does what is looked up go on behind the "and" ("google how to copy and paste", "... how to sign a PDF and send it")? `first`: what comes next, up to
    the next full stop; `joined`: does an "and" or a comma stand between them?"""
    if _A_NEW_THING.match(then) or _NEW_AFTER.match(then):
        return False
    one_word = re.fullmatch(r"[\w'’]+", first)
    if not (asks := _ASKS_HOW.match(so_far)):
        return bool(not joined and re.match(r"like\b", then, re.I) or one_word and re.match(r"(?:just )?(?:google|look up)\b", so_far, re.I))  # "movies like the Notebook", "copy and paste"
    question = so_far[asks.end():]
    if one_word or not joined:
        return True  # "when do shops open on Sunday"
    if re.search(rf"\b{_TO_DO_IT} [\w'’-]+(?:,? (?:and )?[\w'’-]+)?$", so_far, re.I) and re.search(rf"\b{_TO_DO_IT} [\w'’-]+(?:, [\w'’-]+)*$", so_far, re.I) or re.search(r"\b(?:does|do|is|are) \w+$", so_far, re.I) and re.search(r"\b(?:means?|stands? for)$", first, re.I):
        return True  # "how to open and close a window", "what does copy and paste mean"
    if not re.search(rf"^\W*(?:\w+ )?{_TO_DO_IT}\b", question, re.I) and not re.search(r"\bto\b", asks.group() + question.split(" ")[0]):
        return False  # "when the museum opens and add it to my calendar"
    if re.match(r"\w+(?: (?:off|on|up|down|out|in|back))? (?:it|them|that|this)\b", first, re.I):
        return True  # "how to take a screenshot and copy it"
    return bool(re.search(rf"\b{re.escape(first.split(' ')[0])}\b", question, re.I) and (len(first.split()) <= 2 or not plan(first)))  # "how to zoom in and zoom out"


_FINDS_MAIL = re.compile(r"(?:just )?(?:find|search|look|show|get)\b.*\b(?:e-?mails?|mails?|gmail|inbox)\b", re.I)
_TO_THE_MAIL = re.compile(r"(?:(?:click|press|hit|tap)(?: on)? (?:the )?)?(?:archive|reply(?: to)?(?: all)?|forward|delete|star|print|trash|snooze|label|unsubscribe|mark)\b(?! \w+ (?:folder|file)\b)", re.I)


def _bare_start(text: str) -> str:
    """Without "and then", "hey can you", "I want you to" in front."""
    return _I_WANT.sub("", _ASKING.sub("", _LEAD.sub("", text.strip()))).strip()


def _clause(piece: str) -> str:
    return _LEAD.sub("", piece.strip(" ,;.!?")).strip(" ,;.!?")


_CALLED = re.compile(rf"^\s*(?:(?:(?:so|and|now|um+|uh+|please)[\s,]+)*(?:hey|hi|hello|ok|okay|yo)[\s,]+black ?bird\b[\s,.!?:…]*(?=\w)|(?:(?:so|and|now|um+|uh+)[\s,]+)*black ?bird(?:\s*[,.!?:…]+\s*(?=\w)|\s+(?=(?:(?:please|now|just|can you|could you) )*(?:{CLAUSE_VERBS})\b)))", re.I)
_CALLED_LAST = re.compile(r"(?<=\w),\s*(?:hey )?black ?bird\W*$", re.I)


_REMINDS = re.compile(r"(?:(?:can|could|would|will) you |please )*(?:remind me (?:in|at|to|that|about|every|each)|(?:tell|alert|ping|notify) me in)\b", re.I)


# Two halves of one thing to do: the second says "this" of what the first would have changed ("make a folder called Taxes and move this into it": the new
# folder is what is selected then), or is no command by itself ("turn the wifi off and then back on": without wifi nobody could work out the rest).
_MAKES_FOLDER = r"(?:(?:can|could|would|will) you |please )*(?:(?:create|make|add)(?: me)?(?: a| another)?(?: new)?|(?:a )?new) (?:folder|directory)\b"
# (first half, second half, also when a full stop stands between them?)
_BELONG = [(re.compile(r"(?:just )?(?:find|search|look (?:up|for|in|on|at|through)|show|get|google|youtube)\b", re.I), re.compile(_DO_WITH_IT, re.I), True),
           (re.compile(r"(?:just )?(?:find|search|look (?:up|for|in|on)|google|youtube)\b", re.I), re.compile(rf"(?:please )?(?:(?:open|do|put|show|load) (?:it|that|this) (?:in|on) {_TAB}|use {_TAB})\b", re.I), True),
           (re.compile(r"(?:just )?(?:find|search|look (?:up|for|in|on)|google|youtube)\b", re.I), re.compile(rf"show (?:me )?{_ITS_PICTURES}", re.I), False),
           (re.compile(rf".*\b(?:in|on) {_TAB}\b", re.I), re.compile(r"(?:just )?close (?:this|that|it|the (?:old|other|first|current|video|article|page|mail))\b", re.I), True),
           (re.compile(r"(?:open|go to|switch to|show(?: me)?)(?: up)? (?:my |the )?(?:e-?mails?|mails?|gmail|inbox|downloads|documents|desktop|finder|calendar|notes)$", re.I), re.compile(r"(?:search|look)(?: for)? (?:the|my)\b(?! (?:e-?mails?|mails?) (?:from|about|with)\b)", re.I), False),
           (re.compile(r"(?:just )?write\b", re.I), re.compile(_PUT, re.I), False),
           (re.compile(_MAKES_FOLDER, re.I),
            re.compile(r"(?:(?:just|also|please) )*(?:(?:move|put|drag|drop|copy|place|throw|stick|rename)\b(?! (?:the|this) (?:window|volume|tab|cursor|screen|brightness|music|sound)\b| (?:up|down|on|some|a(?! copy\b)|my cursor)\b)|(?:call|name) (?:it|this|that)\b)", re.I), True),
           (re.compile(r"(?:(?:can|could|would|will) you |please |just )*(?:quit|close) (?:the )?[\w ]{2,24}$", re.I), re.compile(r"(?:re-?open\b|(?:open|start|launch) it\b|(?:open|start|launch) that (?:again|back)\b|(?:open|start|launch|re)$)(?! (?:in|on|with)\b)", re.I), False),
           (re.compile(r"(?:(?:can|could|would|will) you |please |just )*(?:turn|switch) (?:off |(?:the |my )?[\w\- ]{2,20} off\b)", re.I),
            re.compile(r"(?:(?:turn|switch) (?:it|them|that) )?(?:(?:right |straight )?back\b|(?:on|off)\b(?! \w)|on again\b)|(?:turn|switch) (?:it|them|that) on\b|(?:turn|switch)(?: (?:it|them|that))?$|wait\b|after (?!that\b)|restart (?:it|them)\b|reconnect\b", re.I), True)]
_TO_THE_FILE = re.compile(r"(?:lock|hide|share|zip|compress|print|tag|colou?r|mark|trash|sort) (?:it|this|that|them)\b", re.I)  # ("rename this to bills and lock it" locked the Mac)


_GIVES_A_NAME = re.compile(rf"(?:(?:can|could|would|will) you |please )*rename (?:(?:the|this|that) (?:file|folder|one)|it|this|that) (?:to|as) \w|{_MAKES_FOLDER}(?: here| please)*(?: (?:called|named|with the name)|,? (?:and )?(?:call|name) it) \w", re.I)
_THEN_DO = re.compile(rf"(?:{CLAUSE_VERBS})\s+(?:it|this|that|them|these|those|the|an?|my|all|everything|another|new|back|up|down|to|on|off|me)\b|(?:open|launch|google|search for|look up|go to|switch to|quit|close) \w", re.I)


def without_its_name(text: str) -> str:
    """ "Hey Blackbird, close this tab": only the name of who is to do it. As a command of its own it opened Blackbird's window, and the tab was closed there
    (2026-12-26). Spaces take its place: the rest stays where it is in the text."""
    text = _CALLED.sub(lambda m: " " * len(m.group()), text, count=1)
    if not re.search(r"\b(?:type|write|say|saying|says|dictate|search|called|named)\b", text, re.I):
        text = _CALLED_LAST.sub(lambda m: " " * len(m.group()), text)
    return text


_ASKS_YOU = re.compile(r"(?:^|[.;!?] )\W*(?:(?:hey|hi|ok|okay|so|and|now|then|please|blackbird),? )*(?:can|could|would|will) you\b[^.;!?]*$", re.I)
_WORDS_ASK = re.compile(r"(?:please )?(?:write|type|say|enter|put)(?: in)? (?:[\w'’]+,? ){0,2}?(?:how|what|when|where|why|who|whose|which|are|is|am|was|were|do|does|did|can|could|would|will|shall|should|may|have|has|had|want|any|isn['’]?t|aren['’]?t|don['’]?t|didn['’]?t|won['’]?t|can['’]?t)\b", re.I)


def still_asks(clause: str, behind: str, before: str = "") -> str:
    """ "Write how are you?" is written with its question mark, and "Write how are you and press enter?" too. In "Can you reply and write thank you?" it is Blackbird that is asked."""
    if not re.match(r"(?:please )?write\b", clause, re.I) or not re.match(r"\s*\?", behind) or clause[-1:] in "\"”'’":
        return clause
    if _ASKS_YOU.search(before) and not _WORDS_ASK.match(clause):
        return clause
    m = re.search(r"\s+and\s+(?:press|hit)\s+(?:enter|return)(?: please)?$", clause, re.I)
    return clause[:m.start()] + "?" + m.group() if m else clause + "?"


def split_clauses(text: str) -> list[str]:
    """A spoken or typed request, cut into the commands it is made of. A lone command word left by a change of mind
    ("type, and then search for ...") is dropped."""
    text = without_its_name(" ".join(text.split()))
    if CHESS.said(text) is not None:
        return [text]  # ("knight takes e5, check")
    pieces = _pieces(text)
    if len(pieces) > 1 and re.search(r"\b(?:type|dictate|write down|enter text)\b", text, re.I):  # what you dictate is one piece, up to a command
        joined: list[tuple[int, int, bool]] = []
        inside = False  # is this sentence more of the text?
        for n, (a, b, fresh) in enumerate(pieces):
            before = _clause(text[slice(*joined[-1][:2])]) if joined else ""
            sentence = text[a:next((x for x, _, new in pieces[n + 1:] if new), len(text))]
            if fresh and _TYPE_WORD.match(before) and not _TO_WRITE.match(before) and not typing_over(before) \
                    and not leaves_typing(sentence, empty=not _TYPE_WORD.sub("", before), then=bool(_THEN.search(text[joined[-1][1]:a])),
                                          listed=len(joined) > 1 and bool(_IN_IT.search(before)) and typed_there(before, plan(_I_WANT.sub("", _clause(text[slice(*joined[-2][:2])])))) != before):
                joined[-1], inside = (joined[-1][0], b, joined[-1][2]), True
            elif not fresh and inside:
                joined[-1] = joined[-1][0], b, joined[-1][2]
            else:
                joined.append((a, b, fresh))
                inside = False
        pieces = joined
    return [still_asks(clause, text[b:], text[:a]) for a, b, _ in pieces if (clause := _clause(text[a:b])) and clause.lower() not in _LONE]


SEARCH_URLS = {
    "google": "https://www.google.com/search?q=",
    "youtube": "https://www.youtube.com/results?search_query=",
    "amazon": f"{AMAZON}/s?k=",
    "github": "https://github.com/search?q=",
    "google maps": "https://www.google.com/maps/search/",
    "wikipedia": "https://en.wikipedia.org/w/index.php?search=",
}


def site_of(text: str) -> str | None:
    """The searchable site an address or a window title belongs to."""
    t = text.lower()
    for site, marks in (("youtube", ("youtube",)), ("google maps", ("google.com/maps", "maps.google",
                                                                    "google maps")),
                        ("amazon", ("amazon.",)), ("github", ("github",)), ("wikipedia", ("wikipedia",))):
        if any(mark in t for mark in marks):
            return site
    return None


_RELATIVE = re.compile(r"\b(first|second|third|fourth|fifth|last|top|bottom|next|previous|that|which|"
                       r"this|it|one|video|result|link)\b", re.I)


_ITS_OWN_WORDS = re.compile(r"(?:upload|add|create|record|insert|import|embed) (?:a |an |new |your )*(?:video|link)s?", re.I)  # a button's name, not one of several videos


def _plain_click(description: str) -> bool:
    """A click the fast path can do by itself: a few words naming a control, not "the first video
    that comes up", which needs Haiku to look."""
    if _ITS_OWN_WORDS.fullmatch(description):
        return True
    return len(description.split()) <= 4 and not _RELATIVE.search(description)


_LEADING_PLACE = re.compile(r"^(?:in|using|on|with)\s+(?:the |my )?(.+?)(?: app| browser)?$", re.I)
_WIKI_ARTICLE = re.compile(r"^(?:open|go to|show me|show)\s+(?:the\s+)?wikipedia\s+(?:article|page|entry)\s+"
                           r"(?:on|about|for)\s+(?:the\s+)?(.+)$", re.I)


def _wiki_clause(clause: str) -> str:
    """"open the Wikipedia article on Mars" -> "open https://en.wikipedia.org/wiki/Mars"."""
    m = _WIKI_ARTICLE.match(clause.strip())
    if not m:
        return clause
    title = m.group(1).strip().rstrip(".!?")
    title = title[:1].upper() + title[1:]
    return f"open https://en.wikipedia.org/wiki/{quote(title.replace(' ', '_'))}"


def in_front() -> tuple[str, str]:
    """The window in front: its app and its title."""
    try:
        window = D.target()
        return (window.app or "", window.title or "") if window is not None else ("", "")
    except Exception:
        return "", ""


def _front_app() -> str:
    try:
        window = D.target()
        return window.app.lower() if window is not None else ""
    except Exception:
        return ""


_VERB = re.compile(r"\s+(?=(?:" + CLAUSE_VERBS + r")\b)", re.I)


def _two_in_one(clause: str) -> list[str]:
    """ "Scroll to the top open Terminal" → both, when the grammar knows each whole and the whole not."""
    if len(clause.split()) > 12 or _TYPING.match(clause) or parse(_wiki_clause(clause)):
        return [clause]
    for m in _VERB.finditer(clause):
        first, then = clause[:m.start()], clause[m.end():]
        if first.split()[-1].lower() in _NOT_BEFORE_CUT:
            continue
        if (a := parse(first)) and (b := parse(then)) and not {st.kind for st in a + b} & {"search", "type", "click"} \
                and a[-1].kind != "url":
            return [first, then]
    return [clause]


_SO = r"(?:(?:ok(?:ay)?|alright|all right|right|and|then|now|so|yeah|yes|no)[\s,.]+)"
_NO_MORE = re.compile(rf"(?:[\s,.;!?]|^)(?:{_SO}*(?:that['’]?s (?:it|all|enough)|that (?:is|will be|would be) (?:it|all|enough)|stop (?:it|now|there|here|typing|searching|writing)|never ?mind|forget (?:it|that)|"
                      rf"scratch that|(?:delete|remove|cancel|undo) (?:that|it|this)|no wait|wait,? no|(?:don['’]?t|do not) (?:type|write|search|send)\b.*)|{_SO}+(?:stop|enough|done|finish(?:ed)?|wait|cancel|send|go|full stop)(?: (?:it|that|now|please))*)"
                      r"[\s.,!]*(?:$|(?:(?:and|then|now|okay|ok|so)\b[\s,]*)+)|\bfull stop[\s.]*$", re.I)
_IN_A_FIELD = re.compile(r"\bin(?:to|side)? (?:the |that |this )?(?:(?:search|address|url|message|text|chat|subject|comment) ?)(?:bar|box|field)\b", re.I)
_POINTS_THERE = re.compile(r"\bthere\W*$|(?<!near )(?<!around )(?<!from )\bhere\W*$|\b(?:in|on|at) (?:that|this|the same|that same) (?:tab|page|site|window|one)\W*$|\bin (?:it|that)\W*$", re.I)
_IN_THAT_TAB = re.compile(r"\s*(?:(?:okay|ok|now|and|then|so)[\s,]+)*(?:in|on) (?:that|this|the same|that same) (?:tab|page|site)[\s,]+(?=\w)", re.I)
_FOR_YOU = re.compile(r"\b(?:and|then|,)\s+(?:(?:then|also|please|just|now)\s+)*(?:sort|filter|tell me|show me|find me|pick|choose|give me|let me|check|compare|add (?:it|the|one|that|them)|buy|open|click|stop|see (?:if|which|what|whether)|read|"
                      r"get me|order (?:it|the|one|them)|scroll|select|close|save (?:it|the|that)|put (?:it|the|them)|take me|remove|play (?:it|the|one))\b|\b(?:until|till|as soon as|and when|when) (?:you|it|there|i)\b", re.I)
_POINTS_BACK = re.compile(r"^(?:for )?(?:(?:it|that|this|these|those|them|him|her|the same)(?=$|\s+(?:on|in|there|here|again|now|too|also|and|instead|as well)\b)|something (?:else|like (?:it|that|this)|cheaper|better|similar)\b|"
                          r"(?:another|more|cheaper|better|similar|other|the other|the first|the second|the last|the next)(?: ones?)?$)|"
                          r"\b(?:in|on) (?:that|this|the same|the other|the first|the last|the youtube|the new) (?:tab|window|page|site)\b", re.I)


def ends_unclear(step: Step) -> bool:
    """Do the words to type or to search for run on into something said to blackbird? "search for the weather in Delhi okay stop" searched for all
    of it, "… and sort them by price" too (2026-12-29). Whoever knows what was meant has to say where they end: Claude does."""
    if step.kind not in ("search", "type") and not (step.kind == "url" and " search " in f" {step.label}"):
        return False
    words = str(step.data[0]) if step.kind == "type" else str(step.data) if step.kind == "search" else unquote_plus(str(step.data).rsplit("=", 1)[-1])
    if step.kind == "type":
        n = len(words.split())
        return n > 1 and (bool(m := _NO_MORE.search(words)) and m.start() > 0 and (m.end() == len(words) or n <= 40) or n <= 25 and bool(_IN_A_FIELD.search(words)))
    for_you = _FOR_YOU.search(words)
    if for_you and re.match(r"(?:how|what|why|when|where|who|which|can|could|should|is|are|do|does)\b", words, re.I) and not re.search(r"\b(?:tell me|show me|sort|filter|stop|give me|let me|read)\b", for_you.group(), re.I):
        for_you = None  # "how to open and close a window"
    return bool(_NO_MORE.search(words) or for_you or _POINTS_BACK.search(words))


def split_plan(request: str, strict: bool = True) -> tuple[list[Step], list[str], list[str]]:
    """(fast steps, the clauses they do, the clauses left for Haiku).

    The clauses at the start that the grammar knows run fast; from the first it does not know, the
    rest goes to Haiku. With strict (your requests, not Haiku's), clicks on relative descriptions
    ("the first video") go to Haiku too. "... in chrome" at the very end picks the browser for every
    address in the request.
    """
    browser = None
    if strict and not MCP_MODE:
        request = without_its_end(request)
    there = False
    if strict and not MCP_MODE and (m := _IN_THAT_TAB.match(request)) and front_browser():
        request, there = request[m.end():], True  # it is in front
    if (m := _IN_BROWSER.match(request.strip().rstrip(".!?"))) and len(split_clauses(m.group(1))) > 1:
        request, browser = m.group(1), BROWSERS[m.group(2).lower()]
    clauses = [part for clause in split_clauses(request) for part in _two_in_one(clause)]
    if NOTES is not None and len(clauses) == 2 and (WINDOW.MEMORY.THEN_KEEP.fullmatch(clauses[1]) and WINDOW.MEMORY.to_keep(both := f"{clauses[0]}, {clauses[1]}")
                                                    or WINDOW.MEMORY.KEEP_WHAT.fullmatch(clauses[0]) and WINDOW.MEMORY.to_keep(both := f"remember {clauses[1]}")):
        clauses = [both]
    steps: list[Step] = []
    lead: list[str] = []  # "In Chrome," at the start: where the rest happens (2026-12-21)
    if len(clauses) > 1 and (m := _LEADING_PLACE.match(clauses[0].strip().rstrip(",.").strip())):
        place = m.group(1).strip().lower()
        if place in BROWSERS:
            browser = browser or BROWSERS[place]
            lead, clauses = clauses[:1], clauses[1:]
        elif find_app(place) and (opened := parse(f"open {place}")):
            # only open it: what to do there ("write a shopping list") is Haiku's to work out
            return opened, clauses[:1], clauses[1:]
    done = len(clauses)
    for i, clause in enumerate(clauses):
        if (steps and steps[-1].kind == "url" and re.fullmatch(r"https?://(?:www\.)?youtube\.com/?", steps[-1].data)
                and (m := re.fullmatch(r"(?:and )?play (.+)", clause, re.I)) and (got := parse(f"play {m.group(1)} on youtube"))
                and got[0].label.startswith("play the first") and not re.match(r"(?:the|it|this|that)\b", m.group(1), re.I)):
            steps[-1:] = got  # "open YouTube and play lofi": the results page at once
            continue
        _ON_THE_WAY.to = steps[-1].data if steps and steps[-1].kind == "url" and isinstance(steps[-1].data, str) else ""
        try:
            got = None if strict and not MCP_MODE and (WINDOW.MEMORY.asks_before(clause) or NOTES is not None and NOTES.concerns(clause)) else parse(_wiki_clause(typed_there(clause, steps) if strict else clause))
        finally:
            _ON_THE_WAY.to = ""
        if not got and strict and not MCP_MODE and NOTES is not None and not WINDOW.MEMORY.asks_before(clause) and not NOTES.concerns(clause):
            did = [parse(step) for step in NOTES.phrase(clause, first=i == 0)]  # what Claude did the same way each time
            got = [st for part in did for st in part] if did and all(did) else None
        if got and strict and any(st.kind == "click" and not _plain_click(st.data[0]) for st in got):
            got = None
        if got and strict and not MCP_MODE and (any(map(ends_unclear, got)) or _POINTS_THERE.search(clause) and not steps and any(st.kind in ("search", "url") for st in got) and not front_browser()):
            got = None  # (the tab they mean is behind something: where_note says which)
        if got and strict and any(st.kind == "video" for st in got) and any(st.kind in ("url", "search") for st in steps):
            got = None  # a results page that just opened is still moving: Haiku picks from what it shows
        if got and strict and any(st.data == "Send" for st in got) and any(st.kind in ("search", "url", "open") for st in steps):
            got = None  # "open WhatsApp, search for Rahul and type hello and send it": first see whose chat that is
        if got and strict and any(st.kind == "press" and st.data in ("Reply", "Reply all", "Forward", "Archive", "Mark as unread") for st in got) and any(st.kind in ("search", "url", "open") for st in steps):
            got = None  # "find the mail from Anna and archive it": which one, is seen first
        if got and strict and i < len(clauses) - 1 and got[-1].kind == "answer" and got[-1].data:
            got = None  # "remind me in 10 minutes to save my work and close the window": both, in ten minutes
        if not got:
            done = i
            break
        steps += got
    for st in steps:
        if st.kind in ("url", "search") and st.browser is None:
            st.browser = browser
        if NOTES is not None and not MCP_MODE and st.kind == "url" and st.browser is None:
            st.browser = BROWSERS.get(NOTES.browser(str(st.data)))  # "always open YouTube in Chrome"
        if st.kind == "video" and st.label.startswith("play the first") and (app := browser or NOTES is not None and not MCP_MODE and BROWSERS.get(NOTES.browser("youtube.com"))):
            st.run = lambda q=st.data, app=app: _play_first(q, app)
    merged: list[Step] = []
    if there and steps and steps[0].kind == "search":
        steps[0].pointed = True
    for st in steps:  # "go to YouTube and search X": the results page at once, not the home page first
        prev = merged[-1] if merged else None
        if (st.kind == "search" and prev is not None and prev.kind == "url"
                and (site := site_of(prev.data)) in SEARCH_URLS
                and urlsplit(prev.data).path.strip("/") == ""):
            url = SEARCH_URLS[site] + quote_plus(st.data)
            both = Step(f"{site} search {st.data!r}", lambda url=url: _open(url), kind="url", data=url)
            both.browser = prev.browser or st.browser
            merged[-1] = both
        else:
            merged.append(st)
    if strict and not merged and done == 0:
        # Nothing the grammar knows, but the request names one app to work in ("Work out 17 times 23
        # in Calculator"): open it now, while Haiku plans the rest.
        apps, sites = named_places(" ".join(clauses))
        apps = {a for a in apps if a not in {b.lower() for b in BROWSERS.values()}}
        if len(apps) == 1 and not sites and (app := next(iter(apps))) != _front_app() \
                and (opened := parse(f"open {app}")):
            return opened, [f"open {app}"], clauses
    return merged, lead + clauses[:done], clauses[done:]


def plan(request: str) -> list[Step] | None:
    """Fast steps for the whole request, or None when any part needs Haiku."""
    steps, _, rest = split_plan(request)
    return steps if steps and not rest else None


INPUT_KINDS = {"keys", "type", "scroll", "click", "hover", "video", "window", "tab", "menu", "press", "stroke", "board"}
BROWSER_APPS = {"safari", "google chrome", "firefox", "arc", "brave browser", "microsoft edge",
                "chromium", "opera", "vivaldi", "orion", "zen", "dia"}


def before_input(step: Step) -> None:
    """Keys and clicks belong in the app you were using, not in blackbird's Terminal."""
    if step.kind in INPUT_KINDS and not (step.kind == "keys" and step.data in GLOBAL_KEYS):
        if not may_control():
            raise NotAllowed  # at once, not after a second of waiting for the keyboard to follow
        if (now := MAC.view()) and (now != "desktop" or step.kind in {"tab", "window", "menu"}):
            MAC.to_view("")  # Mission Control takes every key and click (after "show the desktop" you may mean its icons)
        D.focus_target()
        if step.kind in {"tab", "window", "menu", "press", "stroke"} or step.data == ["cmd", "w"]:
            MAC.close_panel()


class Run:
    """What one run of steps has learnt so far: the browser its web addresses belong in."""

    def __init__(self) -> None:
        self.browser: str | None = None
        self.site: str | None = None  # the searchable site this run opened, if any
        self.new_tab = False  # it just pressed cmd+t
        self.all: tuple | None = None  # ... or cmd+a: what was selected before that
        self.into: tuple[int, int] | None = None  # ... or clicked into a text field, here


BLANK_TABS = {"new tab", "start page", "favorites", "favourites", "new private tab", "private browsing",
              "untitled"}


def page_title(title: str | None) -> str:
    """A window's title without the mark Chrome puts behind it while a tab plays sound or is muted
    (2026-12-22: "Untitled 🔊" passed for a page that had loaded, and Haiku worked on an empty one)."""
    return re.sub(r"(?:\s*[🔊🔉🔈🔇]\ufe0f?)+\s*$", "", title or "").strip()


_ITS_OWN = {"mail", "docs", "drive", "calendar", "music", "meet", "maps", "photos", "translate", "chat", "outlook", "aws", "console", "gemini", "news", "play", "books", "studio", "keep", "contacts"}


def site_host(url: str) -> tuple[str, str]:
    """(the site, its part) of an address: ("google.com", "mail"), ("flipkart.com", "")."""
    names = (urlsplit(url if "://" in url else f"https://{url}").hostname or "").lower().split(".")
    keep = 3 if len(names) > 2 and len(names[-1]) == 2 and names[-2] in {"co", "com", "org", "net", "ac", "gov", "edu"} else 2
    part = [name for name in names[:-keep] if name not in {"www", "m", "mobile", "en", "in", "us", "uk"}]
    return ".".join(names[-keep:]), ".".join(part)


def page_address() -> str:
    """The address of the page in front; "" when it does not tell one (a private window, no browser)."""
    try:
        return str(MAC.place_now().get("url") or "") if front_browser() else ""
    except Exception:
        return ""


def same_site(url: str, title: str, address: str = "") -> bool:
    """Is the tab with this title (and this address) on the site this address belongs to? ("Inbox (9) - … - Gmail") Most sites do not
    say their name in the title: "open my repositories", right after "open GitHub", opened a second tab (2026-12-29)."""
    if address.startswith("http"):
        (site, part), (other, own) = site_host(url), site_host(address)
        return site == other and (part == own or not {part, own} & _ITS_OWN and (site != "google.com"))
    t = page_title(title).lower()
    if (site := site_of(url)) and site == site_of(t):
        return True
    host = (urlsplit(url).hostname or "").removeprefix("www.")
    names = [k for k, u in SITES.items() if len(k) >= 4
             and (urlsplit(u).hostname or "").removeprefix("www.") == host]
    return bool(host) and any(t.endswith(name) for name in names)


def load_here(window, url: str) -> None:
    """Load an address in the tab in front, as a person would: address bar, type it, enter.
    Forward delete first drops the rest of an address the browser offers to complete."""
    if not window.focused:
        D.windows.activate(window)
    if not wait_keyboard(window.pid):
        raise RuntimeError(f"{window.app} did not get the keyboard, so the address was not typed")
    D.actuator.press_keys(["cmd", "l"])
    time.sleep(0.08)
    D.actuator.type_text(url)
    D.actuator.press_keys(["delete"])
    D.actuator.press_keys(["enter"])


def tab_for(url: str, app: str | None, run: Run, here: bool):
    """The browser window whose tab in front should load this address, or None for a new tab.

    Every address used to open a new tab, so "go to YouTube", "search Gotham Chess" and Haiku's
    click on a result left three tabs. Now: a search on the site in front, an address on the site
    in front, and a blank New Tab (you said "open a new tab and open Gmail") all use that tab.
    """
    window = D.target()
    if window is None or app is None or window.app != app:
        return None
    if run.new_tab:  # cmd+t just went out: give the blank tab a moment to show
        _until(lambda: page_title((D.target() or window).title).lower() in BLANK_TABS, 0.8)
        window = D.target() or window
        if window.app != app:
            return None
    title = page_title(window.title).lower()
    return window if (title in BLANK_TABS or here or same_site(url, title, page_address())) else None


def opened_last(url: str = "", app: str | None = None) -> dict[str, Any]:
    """The address blackbird opened last, in this process or the other: "that tab" is its tab. With url: remember it."""
    path = LIVE_DIR / "opened.json"
    try:
        if url:
            path.parent.mkdir(exist_ok=True)
            path.with_suffix(".new").write_text(json.dumps({"url": url, "app": app or "", "at": time.time()}))
            path.with_suffix(".new").replace(path)
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}


def where_note() -> str:
    """For Claude: where the page in front is, and which tab "that tab" is when another window lies over it."""
    window = D.target()
    if window is None:
        return ""
    note, last = "", opened_last()
    if front_browser():
        if (url := page_address()).startswith("http"):
            note = f"(The page in front is at {url[:200]}. Its tabs are the radio buttons in the list, the checked one is in front.)\n"
    elif last and time.time() - float(last.get("at") or 0) < 3600:
        tab = next((w for w in D.windows.windows() if w.app == last.get("app")), None)
        if tab is not None:
            note = (f"(Not in front now, but the tab you opened for them last, {time.time() - last['at']:.0f} s ago: {str(last['url'])[:160]}, in {tab.app}, whose window shows {page_title(tab.title)[:80]!r}. "
                    f"\"That tab\", \"there\" and what can only be on that page mean it: begin with \"open {tab.app}\", and nothing is opened anew.)\n")
    return note


RECENT = {"site": None, "browser": None, "at": 0.0}
"""The last address opened, so "search X" said as its own request right after "go to YouTube"
searches YouTube even before the page's title shows."""


def front_browser() -> str | None:
    window = D.target()
    return window.app if window is not None and window.app.lower() in BROWSER_APPS else None


CLICKED = {"at": -1e9}  # when the last step was a click (it may have been another call's)


_SEARCH_FIELD = re.compile(r"\b(?:search|find|look(?:ing)? for|filter)\b", re.I)
_ADDRESS_FIELD = re.compile(r"\baddress\b|smart search|search or (?:enter|type)|\burl\b", re.I)


def own_search_field() -> Spot | None:
    """The field of the page in front in which this site is searched."""
    found = [e for e in D.snapshot(timeout_s=1.0).elements if e.visible and e.enabled and e.role in {"textbox", "combobox"} and e.box[2] >= 60
             and _SEARCH_FIELD.search(e.name or "") and not _ADDRESS_FIELD.search(e.name or "")]
    best = max(found, key=lambda e: (e.box[2] >= 150, -e.box[1]), default=None)
    return None if best is None else Spot(*best.center, best.name, best.role, tuple(best.box))


_CELLS = re.compile(r"\b(?:numbers|excel|sheets)\b", re.I)  # a cell takes what is typed, and is no text field


def into_the_box() -> Spot | None:
    """The keyboard is in no text, and something is to be typed: click the box of the window in front that is there to be written in, when there
    is just one (a chat, a note). None, and nothing was clicked, when there are several or none: then somebody has to look which is meant.
    (Until 2026-12-31 Claude was asked each time, and the words came 2 to 30 s later: it nearly always took the only box there was.)"""
    if _CELLS.search(" ".join(in_front())):
        return None
    try:
        there = [e for e in D.snapshot(timeout_s=1.0).elements if e.visible and e.enabled and e.role in {"textbox", "combobox"} and e.box[2] >= 120 and e.box[3] >= 14
                 and getattr(e, "description", "") not in ("date", "time")
                 and not _ADDRESS_FIELD.search(e.name or "")]
        to_write = [e for e in there if e.role == "textbox" and not _SEARCH_FIELD.search(e.name or "")] or there  # (a page that has only a search is searched)
        inner = [e for e in to_write if not any(o is not e and _inside(o.box, e.box) and tuple(o.box) != tuple(e.box) for o in to_write)]  # (a box within a box is one)
        if len({tuple(e.box) for e in inner}) != 1:
            return None
        spot = Spot(*inner[0].center, inner[0].name, inner[0].role, tuple(inner[0].box))
        clear_spot(spot)
        _click(spot.name or "the text box").run(spot)
        if not MAC.soon(lambda: MAC.in_text_field() is not False, 0.7):
            return None
        if MAC.holds():  # what stands there already stays, and the new words come after it
            D.actuator.press_keys(["cmd", "down"])
            MAC.keys_arrived()
        return spot
    except (LookupError, RuntimeError, OSError):  # (InTheWay too: something lies over it)
        return None


def ready_to_type(words: str, just_now: bool) -> bool:
    """Is the keyboard in a text, or is it now? just_now: something was opened or clicked a moment ago, and the keyboard may still be on its way."""
    if len(words) < 3 or MAC.in_text_field() is not False or _CELLS.search(" ".join(in_front())):  # ("w" is a key of a game; a cell takes what is typed)
        return True
    return bool(just_now and MAC.soon(lambda: MAC.in_text_field() is not False, 1.2)) or into_the_box() is not None or MAC.in_text_field() is not False


_WHAT_YOU_WROTE = re.compile(r"(?:delete|remove|clear|erase|get rid of|take (?:out|away|back)) (?:all (?:of )?)?(?:(?:the )?(?:text|words?|things?|stuff|message|sentences?)|everything|whatever|what|that)(?: that| which)? "
                             r"(?:you|i|we)(?:['’]ve| have| had)?(?: just| already)? (?:written|wrote|typed|write|type|dictated)(?: (?:here|there|so far|now|just now|in (?:the|that|this) (?:box|chat|field|text ?box)))*", re.I)


def _take_out() -> Step:
    """ "Delete what you have written": all of the field, when nothing else stands in it than what was typed for them."""
    def run() -> None:
        if not WROTE.get("all") or WROTE["sent"] or time.monotonic() - WROTE["at"] > 1800 or (window := D.target()) is None or window.app != WROTE["app"]:
            raise LookupError("nothing of yours was typed here a moment ago")
        if not ready_to_type("...", False):
            raise LookupError("the keyboard is in no text field, and there is not just one")
        there, ours = _bare((MAC.holds() or "").split()), _bare(str(WROTE.get("all") or "").split())
        if not there or len(there) > len(ours) or there[0] != ours[-len(there)] or sum(a != b for a, b in zip(there, ours[-len(there):])) > len(there) // 10:  # (an app may put a word right)
            raise LookupError("more or something else stands there than what you typed last")
        MAC.select_all()
        D.actuator.press_keys(["backspace"])
        WROTE["all"] = ""
    return Step("delete what was typed", run, kind="keys", data=["backspace"])


def _search_in(field: Spot, words: str) -> None:
    _click(field.name).run(field)
    _until(lambda: MAC.in_text_field() is not False, 1.0)
    D.actuator.press_keys(["cmd", "a"])
    D.actuator.type_text(words)
    D.actuator.press_keys(["enter"])


def searched_here(step: Step, run: Run) -> bool:
    """A search on a site blackbird has no address for. "Search for headphones in that tab" went to Google, in a new tab, with a shop in front (2026-12-29).
    What this run has opened, or what they point at, is searched in its own field. Else, when the page has such a field, only somebody who
    understands the words knows whether they mean this page or the whole web: LookupError, and Claude does it."""
    if step.own_tab or run.new_tab or run.site or not front_browser():
        return False
    if opened := run.browser is not None:  # "open … and search for …": first its page has to be there
        site = site_host(str(opened_last().get("url") or ""))[0]
        _until(lambda: site_host(page_address())[0] == site, 5.0)
    address = page_address()
    if not address.startswith("http") or site_host(address)[0] == "google.com" or site_of(address) in SEARCH_URLS or page_title(getattr(D.target(), "title", "")).lower() in BLANK_TABS:
        return False
    field = own_search_field()
    if field is None and (opened or step.pointed):
        _until(lambda: own_search_field() is not None, 3.0 if opened else 0.8)
        field = own_search_field()
    if field is not None and (opened or step.pointed):
        _search_in(field, str(step.data))
        return True
    if field is None and not step.pointed:
        return False
    raise LookupError(f"nothing is searched yet: this page ({site_host(address)[0]}) " + (f"has a search of its own ({field.name[:40]!r}). Click it, type the words, press enter; or \"google ...\" when they mean the whole web"
                                                                                         if field is not None else "shows no search field: it may be behind an icon"))


def run_step(step: Step, run: Run, more: "bool | Callable[[], bool]", spot: Spot | None = None) -> None:
    """Do one step. Addresses open in the browser this run opened, else the one in front, else the
    default. When more follows, wait for an opened app to come to the front, and for a page's title.
    (more may be something to ask when the step is done: Claude is still writing.)"""
    goes_on = more if callable(more) else lambda: more
    D.last_input_t = time.time()
    if step.kind == "search":  # "search X": on the site this run opened, else the one in front
        if not DRY and searched_here(step, run):
            RECENT.update(site=None, at=time.monotonic())
            return
        window = D.target()
        in_front = (site_of(window.title) or site_of(page_address())) if window is not None and window.app.lower() in BROWSER_APPS \
            else None
        age = time.monotonic() - RECENT["at"]
        recent = RECENT["site"] if front_browser() == RECENT["browser"] else None
        site = (run.site or (recent if age < 15 else None) or in_front
                or (recent if age < 120 else None) or "google")
        browser, own_tab = step.browser, step.own_tab
        # the tab in front is on that site: search there, not in a new tab. Just after "go to YouTube"
        # the tab may still show the old page's title for a moment; later, a title of another site
        # means you moved on.
        title = page_title(window.title).lower() if window is not None else ""
        elsewhere = any(title.endswith(name) for name, url in SITES.items()
                        if len(name) >= 4 and site_of(url) != site)
        here = (site in (in_front, run.site)
                or (site == recent and (age < 3 or (age < 15 and not elsewhere)))
                or (site == "google" and title.endswith("google search")))
        step = Step(f"{site} search {step.data!r}", lambda: None, kind="url",
                    data=SEARCH_URLS[site] + quote_plus(step.data))
        step.browser, step.here, step.own_tab = browser, here, own_tab
    if step.kind == "url":
        app = step.browser or run.browser or front_browser() or default_browser()
        before = next((w.title for w in D.windows.windows() if w.app == app), None) if more else None
        window = tab_for(step.data, app, run, step.here) if run.new_tab or not step.own_tab else None
        if window is not None:
            load_here(window, step.data)
        else:
            _open(step.data, app)
        run.browser, run.new_tab = app, False
        run.site = site_of(step.data)
        RECENT.update(site=run.site, browser=app, at=time.monotonic())
        if not DRY:
            opened_last(str(step.data), app)
        if run.site == "excalidraw":  # the tool server draws into it, and has a RECENT of its own
            LIVE_DIR.mkdir(exist_ok=True)
            (LIVE_DIR / "page.at").write_text(repr(time.time()))
        if app and goes_on():
            _until(lambda: (w := D.target()) is not None and w.app == app and bool(w.title)
                   and w.title != before, 4.0)
        return
    if step.kind == "keys" and step.data == ["cmd", "t"] and step.here and (window := D.target()) is not None and window.app.lower() in BROWSER_APPS:
        just_now = RECENT["site"] if RECENT["browser"] == window.app and time.monotonic() - RECENT["at"] < 15 else None  # (its title may lag behind)
        run.site = run.site or just_now or site_of(window.title)
    before = MAC.marked() if step.kind == "keys" and step.data == ["cmd", "a"] else None
    if step.kind in {"click", "hover"}:
        step.run(spot)
    else:
        if step.kind == "type" and run.into:
            MAC.soon(lambda: MAC.keyboard_at(*run.into) is not False, 0.15)
        if step.kind == "type" and time.monotonic() - CLICKED["at"] < 15 and MAC.begins_there(str(step.data[0])):
            MAC.select_all()  # just clicked, and it stands there already: it is meant to stand there once ("BlackbirdBlackbird" as the subject, 2026-12-24)
        if step.kind == "type" and run.all:
            MAC.all_selected(run.all)  # (else the first letters come before the selection)
        if step.kind == "type" and len(str(step.data[0])) > 4 and (field := MAC.date_at_keyboard()) is not None:  # (up to four figures: one part of it, by somebody who goes through them)
            MAC.fill_date(field, str(step.data[0]))
            if step.data[1]:
                D.actuator.press_keys(["enter"])
        else:
            step.run()
    if step.kind == "type":
        MAC.SENT.update(text=str(step.data[0]), at=time.monotonic())
    elif step.kind == "click" or step.kind == "keys" and step.data == ["tab"]:
        MAC.SENT["text"] = ""  # the keyboard is elsewhere now
    CLICKED["at"] = time.monotonic() if step.kind == "click" else -1e9
    run.all = before
    run.into = (spot.x, spot.y) if step.kind == "click" and spot is not None and spot.role in {"textbox", "combobox"} else None
    run.new_tab = step.kind == "keys" and step.data == ["cmd", "t"]
    MAC.remember_switch(step.label)
    if step.opens_app:
        name = Path(step.opens_app).stem
        if name.lower() in BROWSER_APPS:
            run.browser = name
        if goes_on() and (why := come_up(step.opens_app)):
            raise RuntimeError(LOCKED if screen_locked() else why)


# ---------------------------------------------------------------- the MCP server Haiku uses


class NeedsOK(Exception):
    def __init__(self, reason: str, forbidden: bool = False) -> None:
        super().__init__(reason)
        self.reason, self.forbidden = reason, forbidden


def _in_mail(window) -> bool:
    """A mail program, or one in the browser: there Return alone never sends."""
    return window is not None and bool(re.search(r"\b(?:mail|gmail|outlook|thunderbird|spark|proton ?mail)\b", window.title if window.app.lower() in BROWSER_APPS else window.app, re.I))


_PAYS = re.compile(r"(?:buy|pay|purchase|order|place (?:\w+ )?order|(?:complete|confirm|submit) (?:\w+ )?(?:purchase|payment|order)|donate)\b", re.I)
PRICE_ASKED = [-1e9]  # when Claude was last reminded of the price. A reminder, no lock: the next click goes through (2026-12-29: by
# its instructions alone it bought at once in 5 of 12 requests)


def _pays(step: Step, spot: Spot | None) -> bool:
    return step.kind == "click" and spot is not None and bool(_PAYS.match(" ".join((spot.name or "").split())))


class Letter:
    """A mail or message begun in this very act: it does not go out before anything is written in it (2026-12-29, "send an email to Anna that
    says I am late": New Message, To, Anna, Send). An act of its own that only sends is not held up."""
    _BEGINS = re.compile(r"(?:compose|new (?:message|e?mail)|reply(?: all| to all)?|write)\b", re.I)

    def __init__(self) -> None:
        self.begun = self.written = False

    def takes(self, step: Step, spot: Spot | None, to_people: bool) -> None:
        data = str(step.data)
        if step.kind == "click" and spot is not None and self._BEGINS.match(" ".join((spot.name or "").split())) \
                or step.kind == "url" and re.search(r"[?&#](?:compose=new|view=cm)\b|^mailto:", data) \
                or step.kind == "keys" and {str(k).lower() for k in step.data} == {"cmd", "n"} and _in_mail(D.target()):
            self.begun, self.written = True, step.kind == "url" and "body=" in data
        elif step.kind == "type" and not to_people:
            self.written = True

    def holds(self, step: Step, spot: Spot | None) -> None:
        sends = step.kind == "click" and spot is not None and (plain_words(spot.name or "") or [""])[0] == "send" \
            or step.kind == "keys" and {str(k).lower() for k in step.data} in ({"cmd", "enter"}, {"cmd", "shift", "d"})
        if self.begun and not self.written and sends:
            raise LookupError("nothing was sent, there is no text in it yet. Put in what they want to say, then send it")


def judge(step: Step, spot: Spot | None) -> None:
    """localdive's safety rules, judged against the window that would get the input."""
    from localdive.safety.policy import SafetyPolicy

    window = D.target()
    policy = SafetyPolicy()
    checks = []
    if step.kind == "click":
        checks.append(("press", {"name": spot.name if spot else str(step.data[0]),
                                 "role": spot.role if spot else ""}))
        if spot and " ".join(plain_words(spot.name)) in {"don't save", "discard", "discard changes"}:
            raise NeedsOK("This throws away unsaved work.")
    elif step.kind == "type":
        text, enter = step.data
        if "\n" in text and window is not None and not re.search(r"\b(?:terminal|iterm2?|warp|ghostty|kitty|alacritty|console)\b", window.app, re.I):
            text = re.sub(r"\s*\n\s*", " ", text.strip())  # it is pasted in one piece (paste_text): no Enter is pressed
        checks.append(("type", {"text": text}))
        if enter:
            checks.append(("keys", {"keys": ("enter",)}))
    elif step.kind == "keys":
        checks.append(("keys", {"keys": tuple(step.data)}))
    elif step.kind in {"open", "url"}:
        checks.append(("open", {"name": str(step.data)}))
    elif step.data == "Don't Save":
        raise NeedsOK("This throws away unsaved work.")
    elif step.kind in {"press", "stroke", "tab", "click-here", "media"}:
        checks.append(("press", {"name": str(step.data or "")}))
    elif step.kind == "quit":
        raise NeedsOK("This can close programs with unsaved work.")
    elif step.kind == "menu":
        checks.append(("press", {"name": str(step.data).split(">")[-1].strip()}))
        if reason := MAC.menu_risk(str(step.data)):
            raise NeedsOK(reason)
    harmless = window is not None and (window.app.lower() in BROWSER_APPS or (window.app.lower(), window.title) == ("blender", "Blender Render"))
    for deed, details in checks:
        if deed == "keys" and tuple(details["keys"]) == ("enter",) and (_in_mail(window) or MAC.in_message_body() or MAC.in_search_field()):
            continue  # a new line, a name taken over, a search: nothing is sent (2026-12-29: Return after an address in Gmail asked for a yes)
        if harmless and deed == "keys" and set(details["keys"]) == {"cmd", "w"}:
            continue  # a browser tab comes back with cmd+shift+t; Blender keeps the picture when its render window closes
        decision = policy.judge(deed, window=window, **details)
        if decision.forbidden:
            raise NeedsOK(decision.reason, forbidden=True)
        if decision.confirmation_required:
            raise NeedsOK(decision.reason)


# only what cannot be a line of the text itself: "Add a new line to your .zshrc:" and "A new line of winter jackets:" are
_THEN_TEXT = r",? (?:and )?(?:then|followed by)(?: (?:the|an?|my|your|its?|haiku|poem|text|list)\b[^\n:)\]]{0,50})?"
_BREAKS = rf"(?:two|2|an?|one) (?:(?:line ?breaks?|(?:empty|blank) lines?)(?: before (?:it|that|the \w+)|{_THEN_TEXT})|new ?lines?{_THEN_TEXT})"
_STAGE_DIRECTION = re.compile(rf"^\s*(?:(?:(?:first|with) )?{_BREAKS}:|[(\[](?:{_BREAKS}|(?:two|2|an?|one) (?:line ?breaks?|(?:empty|blank) lines?))[)\]])[ \t]*\n+", re.I)


def wait_for_page(seconds: float) -> None:
    """Claude's "wait 3" right after an address was opened means: until the page is there. So it ends when the page shows something and two looks find
    the same. (2027-01-01, a page to draw on: 2 s and then 3 s by the clock, and it had been ready after 1.6.)"""
    if time.monotonic() - OPENED[0] > 12 or not front_browser():
        pause(seconds)
        return
    last, left = None, seconds
    while left > 0:
        pause(nap := min(0.25, left))
        began = time.monotonic()
        D.snapshot()
        now = (page_title((D.target() or D).title), getattr(D.seen, "on_page", 0))
        if now == last and now[1] >= 3 and not still_loading(now[0]):
            return
        last, left = now, left - nap - (time.monotonic() - began)


def act_steps(text: str) -> list[Step] | None:
    """The fast-path grammar plus what only Haiku needs: wait, click at x,y."""
    c = text.strip()
    if m := re.fullmatch(r"(?:wait|sleep|pause for) (\d+(?:\.\d+)?)(?: ?s| sec(?:ond)?s?)?", c, re.I):
        seconds = min(10.0, float(m.group(1)))
        return [Step(f"wait {seconds:g}s", lambda: wait_for_page(seconds), kind="wait")]
    if m := re.match(r"pen\s+(?=(?:write|list|tick|untick|circle|arrow|line|box|square|clock|ring|ticks|hand|stroke|change|erase|remove|delete|clear)\b)", c, re.I):
        return [_pen(c[m.end():])]
    if re.match(r"sketch\s+(?:new|write|circle|arrow|line|box|square|clock|ring|ticks|hand|stroke|change|erase|remove|delete|clear)\b", c, re.I):
        return [Step(f"sketch {len(c.splitlines())} shapes" if "\n" in c else c, lambda: PEN.sketch(c), kind="keys", data=["cmd", "v"])]
    if m := re.fullmatch(r"(?:press|hit|tap) (.+?)(?:,? (?:(\d{1,2}|two|three|four|five|six|seven|eight|nine|ten) times|(twice))| [x×*] ?(\d{1,2}))", c, re.I):
        times = (m.group(2) or m.group(3) or m.group(4)).lower()
        times = min(50, int(times) if times.isdigit() else ["twice", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"].index(times) + 1 if times != "twice" else 2)
        if one := act_steps(f"press {m.group(1)}"):
            return one * times
    if (m := re.fullmatch(r"open [\"']?(~?/.+?)[\"']?(?: (?:in|with) (?:the )?finder)?", c, re.I)) and os.path.exists(path := os.path.expanduser(m.group(1))):
        return [Step(f"open {m.group(1)}", lambda: subprocess.run(["/usr/bin/open", path], capture_output=True, timeout=10), kind="mac")]
    if "\n" not in c and (steps := MAC.in_text(c)):
        return steps
    # Haiku's text goes in as written (23:07: "type . The things …" was refused, two turns lost)
    lines = "\n" in c  # a text of several lines, code perhaps: exactly as it stands
    if (m := re.match(r"type\s", text.lstrip(), re.I)) and (lines or not re.search(
            r"\b(?:then|and) (?:click #?|press (?!enter|return))\w", c, re.I)):
        body, enter = text.lstrip()[m.end():], False
        if tail := re.search(r"\s*,?\s+(?:and |then |and then )(?:press|hit) (?:enter|return)\s*\.?\s*$", body, re.I):
            body, enter = body[:tail.start()], True
        if len(body) > 1 and body[0] == body[-1] and body[0] in "\"'" and not lines:
            body = body[1:-1]
        elif lines and len(whole := body.rstrip()) > 2 and any(whole[0] == a and whole[-1] == b and whole.count(a) + (a != b) * whole.count(b) == 2 for a, b in ('""', "“”")):
            body = whole[1:-1]  # a poem in quotation marks (2026-12-24: "exciting:\"" stood in the mail); code that has more of them stays as it is
        if lines:  # what it is about to write, said in the text itself ("two line breaks then the haiku in one step:" stood in a mail, 2026-12-25)
            body = _STAGE_DIRECTION.sub("\n\n", body)
        if body:
            return [_type(body, enter)]
    if m := re.fullmatch(r"(?:hover|(?:move )?(?:the )?(?:mouse|pointer|cursor))(?: (?:over|on|to|at))* (?!.*\b(?:left|right|corner|\d+ ?px))(.+)", c, re.I):
        return [_hover(m.group(1))]
    if (m := re.fullmatch(r"click (?:on )?[\"']?(.+?)[\"']?", c, re.I)) and re.search(r"[.!?;,]\s", m.group(1)) \
            and any(plain_words(name) == plain_words(m.group(1)) for _, name, _ in known_look().values()):
        return [_click(m.group(1))]  # a name with a full stop in it is one name (2026-12-25: "click the things that I'm saying. The." was no command)
    steps, _, rest = split_plan(c, strict=False)  # clause by clause: no greedy search queries
    steps = steps if steps and not rest else None
    if steps is None and (m := re.fullmatch(r"move (?:over|to) (.+)", c, re.I)):
        return [_hover(m.group(1))]
    if steps is None and (m := re.match(r"(?:open|launch|start|switch to) (.+)", c, re.I)):
        raise LookupError(f"there is no app or known site called {m.group(1)!r} here; "
                          "give a web address, or look for it on screen")
    return steps


_ADDRESS_TITLE = re.compile(r"(?:https?://)?[\w-]+(?:\.[\w-]+)+(?::\d+)?(?:/\S*)?")


def still_loading(title: str) -> bool:
    """Chrome names a tab by its address until the page has a title (2026-12-22: Haiku got YouTube's
    results page before anything was on it, in 4 of 4 runs, and had to look again)."""
    title = page_title(title)
    return title.lower() in _BLANK_TITLES or bool(_ADDRESS_TITLE.fullmatch(title))


def settle_browser(clicked: bool) -> None:
    """After an address or a click in a browser: give a new page's title a moment to arrive, and
    never report the blank or "Untitled" title of a page that is still loading."""
    window = D.target()
    if window is None or window.app.lower() not in BROWSER_APPS:
        return
    if clicked:  # a click that opens no page leaves the window still: 0.35 s is enough to tell
        t0 = time.monotonic()
        _until(lambda: (D.target() or window).title != window.title
               or (time.monotonic() - t0 > 0.35 and LIVE.quiet(window.pid, 0.3)), 1.0)
        # (a click on the New Tab page can leave its title "New Tab": that is not a page loading)
        _until(lambda: page_title((D.target() or window).title) not in {"", "Untitled"}, 3.0)
        return
    _until(lambda: not still_loading((D.target() or window).title), 3.0)


def front_text() -> str:
    window = D.target()
    if window is None:
        return front_owner()[0] or "no window"
    return f"{window.app} — {window.title}" if window.title else window.app


_SUBMITS = re.compile(r"^(?:apply|sign ?up|register|create|save|send|submit|buy|pay|order|book|reserve|post|publish|confirm|"
                      r"subscribe|delete|remove|transfer|check ?out|place|done|finish)\b", re.I)
PRESSED: dict[str, Any] = {"name": "", "at": 0.0}  # the button the last call ended with, when the screen showed that it worked


def pressed_again(commands: list[str], last: bool) -> bool:
    """Is this the button the last call ended with, pressed once more only to end the turn? (2026-12-22: Haiku pressed Apply and
    Sign up a second time, with last=true, after "Applied." and "Welcome!" had come up. A form must not go out twice.)"""
    if not (last and len(commands) == 1 and PRESSED["name"] and time.monotonic() - PRESSED["at"] < 20):
        return False
    m = re.fullmatch(r"\s*(?:click|press|tap)(?: on)? (.+?)\s*", commands[0], re.I)
    if m is None:
        return False
    said = m.group(1)
    if n := re.fullmatch(r"#(\d+)", said):
        said = known_look().get(int(n.group(1)), ("", "", ()))[1]
    return _norm(said) == PRESSED["name"] and _SUBMITS.match(PRESSED["name"]) is not None


_FIGURES = re.compile(r"[-+]?\d[\d.,:]*\s*%?")


def _type_over_number(step: Step, kinds: list[str]) -> None:
    """A number typed into a field that was just clicked and holds a number takes its place ("120" became "100120", 2026-12-24)."""
    if kinds and kinds[-1] == "click" and _FIGURES.fullmatch(str(step.data[0]).strip()) and MAC.number_there(str(step.data[0])):
        MAC.select_all()


WORKED: dict[str, float] = {"at": -1e9}  # when something else than the pen was last used: a tick after that is one of a list that is worked off


class Plan:
    """The steps of one act while Claude is still writing them: each is done as soon as it is there (Along), 0.25 s sooner for a single
    one, and a second and more for the first of many (2026-12-29). act goes through it as through a list; where it has to know what
    follows, it waits until that is written, too."""
    WAIT = 15.0  # nothing came for so long: there is nothing more

    def __init__(self, since: float = 0.0) -> None:
        self.cv = threading.Condition()
        self.steps: list[str] = []     # what act goes by (it may put one in between)
        self.written: list[str] = []   # as they came
        self.more = self.closed = self.dropped = False
        self.said: tuple[bool, bool, bool] | None = None  # confirmed, look, last: known when all is written
        self.since = since or time.time()  # a stop said after this is meant for it
        self.did: list[str] = []
        self.result: dict[str, Any] | None = None
        self.over = threading.Event()
        self.again = False  # the answer broke off, and is written anew

    def grow(self, steps: list[str], more: bool, closed: bool) -> None:
        with self.cv:
            if not self.closed:
                self.steps += steps[len(self.written):]
                self.written, self.more, self.closed = list(steps), more, closed
                self.cv.notify_all()

    def finish(self, steps: list[str], confirmed: bool, look: bool, last: bool) -> None:
        """The whole call is here."""
        with self.cv:
            if steps[:len(self.written)] != self.written:
                self.dropped = True
            else:
                self.steps += steps[len(self.written):]
                self.written = list(steps)
            self.closed, self.said = True, (confirmed, look, last)
            self.cv.notify_all()

    def drop(self) -> None:
        with self.cv:
            self.closed = self.dropped = True
            self.cv.notify_all()

    def _wait(self, known) -> None:
        end = time.monotonic() + self.WAIT
        while not (known() or self.dropped):
            if stopped_since(self.since):
                raise Stopped
            if time.monotonic() > end:
                self.closed = self.dropped = True
                return
            self.cv.wait(0.05)

    def has(self, index: int) -> bool:
        with self.cv:
            self._wait(lambda: self.closed or len(self.steps) > index)
            return not self.dropped and len(self.steps) > index

    def follows(self, index: int) -> bool:
        """Does another one come after this? Known as soon as that one is begun."""
        with self.cv:
            self._wait(lambda: self.closed or self.more or len(self.steps) > index + 1)
            return not self.dropped and (len(self.steps) > index + 1 or self.more and not self.closed)

    def whole(self) -> tuple[bool, bool, bool]:
        with self.cv:
            self._wait(lambda: self.said is not None)
            return self.said or (False, False, False)

    def __iter__(self):
        index = 0
        while self.has(index):
            yield self.steps[index]
            index += 1

    def __len__(self) -> int:
        return len(self.steps)

    def __getitem__(self, index):
        if isinstance(index, int) and index >= 0:
            self.has(index)
        return self.steps[index]

    def __setitem__(self, index: int, text: str) -> None:
        self.steps[index] = text

    def insert(self, index: int, text: str) -> None:
        self.steps.insert(index, text)


BEGUN: dict[str, Any] = {"steps": [], "at": -1e9}
"""Steps of an answer that broke off and is written anew: they are done, so they are not done twice."""


def act(commands: "list[str] | Plan", confirmed: bool = False, look: bool = False, last: bool = False) -> dict[str, Any]:
    t0 = time.monotonic()
    plan = commands if isinstance(commands, Plan) else None
    if plan is not None and PRESSED["name"]:
        last = plan.whole()[2]
    if pressed_again(commands, last):
        PRESSED["name"] = ""
        return {"ok": True, "done": 0, "already_done": f"{commands[0]!r} was done by the call before: not done again",
                "turn_over": TURN_OVER, "front": front_text(), "ms": round((time.monotonic() - t0) * 1000)}
    PRESSED["name"] = ""
    if MCP_MODE:
        take_sent_picture()
    if plan is None:
        commands = list(PEN.merge(commands))
    elif re.match(r"\s*pen\b", commands[0] if plan.has(0) else "", re.I):
        plan.whole()  # what the pen writes appears together
        plan.steps[:] = PEN.merge(plan.steps)
    follows = plan.follows if plan is not None else lambda index: index < len(commands) - 1
    twice = list(BEGUN["steps"]) if time.monotonic() - BEGUN["at"] < 30 else []
    BEGUN["steps"] = []
    done: list[str] = plan.did if plan is not None else []
    out: dict[str, Any] = {"ok": True}
    run = Run()
    kinds: list[str] = []  # the kind of each step that ran
    letter = Letter()
    started = plan.since if plan is not None else time.time()
    ms_each: list[int] = []  # how long each command took
    before = D.target()
    stood = MAC.dialog(before)  # a dialog that is there already is no news

    def came_up():
        up = MAC.dialog()
        return up if up is not None and (stood is None or up[0] != stood[0]) else None

    chose = False  # the last click chose something in a menu
    for_people: list[tuple[str, int, int]] | None = None  # it went into a field for people: what was there before
    asked = -1  # the command after which it was looked for people to choose from
    nobody = False  # ... and nobody is chosen yet
    for index, text in enumerate(commands):
        command_t0 = time.monotonic()
        if index < len(twice) and twice[index] == text:
            done.append(text)
            ms_each.append(0)
            continue
        twice = []
        if text.strip().lower() == "look" and not follows(index):  # meant as look=true
            look = True
            done.append(text)
            ms_each.append(0)
            break
        if for_people is not None and (m := re.fullmatch(r"(type\s+.{2,40}?)[\s,]*(?:\b(?:and|then)\s+)+(?:press|hit) (?:enter|return)", text.strip(), re.I)):
            text = commands[index] = m.group(1)  # first see who comes up
            commands.insert(index + 1, "press enter")
        try:
            steps = act_steps(text)
        except LookupError as exc:
            out.update(ok=False, error=str(exc))
            break
        if not steps:
            out.update(ok=False, error=f"{text!r} is not a command act knows. " + ACT_GRAMMAR)
            break
        try:
            for i, step in enumerate(steps):
                if stopped_since(started):
                    raise Stopped
                before_input(step)
                if chose:  # 2026-12-22: "Europe", then "Create" while the menu still faded out: the page never got it
                    _until(lambda: not MAC.menu_open(D.target().pid), 0.6)
                chose, spot = False, None
                if step.kind in {"click", "hover"}:
                    spot = find_spot(step.data[0], changed=bool({"click", "type", "keys", "press"} & set(kinds))
                                     and not {"url", "search", "open"} & set(kinds))
                    if step.kind == "click":
                        clear_spot(spot)
                elif step.kind == "type" and (index or i) and (up := came_up()) and not MAC.in_a_field(D.target().pid):
                    raise InTheWay(f"nothing was typed: this came up: {lies(up[1:])}")
                chose = spot is not None and step.kind == "click" and spot.role == "menuitem"
                if step.kind == "click":
                    for_people = _standing() if _FOR_PEOPLE.match(" ".join((spot.name or "").split())) else None
                elif step.kind in {"keys", "press"} and re.search(r"\btab\b", text, re.I):
                    for_people = None
                letter.holds(step, spot)
                try:
                    judge(step, spot)
                except NeedsOK as need:
                    if need.forbidden or not (confirmed or plan is not None and plan.whole()[0]):  # (a window that asks for a password stays the person's either way)
                        raise
                    if _pays(step, spot):
                        if time.monotonic() - PRICE_ASKED[0] > 120:
                            raise
                        PRICE_ASKED[0] = -1e9
                if step.kind == "type":
                    _type_over_number(step, kinds)
                run_step(step, run, more=look or i < len(steps) - 1 or follows(index) or plan is not None and (lambda: plan.whole()[1]),
                         spot=spot)
                kinds.append(step.kind)
                letter.takes(step, spot, for_people is not None)
        except Stopped:
            out.update(ok=False, stopped=True,
                       error="Stopped: the person said stop. Do nothing more until they ask.")
            break
        except NeedsOK as need:
            if need.forbidden:
                out.update(ok=False, error=f"Only the person may do {text!r}: {need.reason}")
            else:
                if pays := _pays(step, spot):
                    PRICE_ASKED[0] = time.monotonic()
                out.update(ok=False, needs_ok=text, reason=need.reason,
                           ask="This spends money. Have they said yes to your question with the price? Then the same act again. If not, ask them "
                               "now (“Buy it for 24 euros?”) and end your turn: “buy this” alone is not that yes." if pays else "Did they ask for this themselves? Then call act with confirmed=true and the remaining steps, without "
                               "a word. If not, ask them in a few words, and do it after their yes.")
            break
        except InTheWay as exc:
            out.update(ok=False, error=f"{text!r} not done, {exc}. Answer or close that yourself. Its answer may "
                                       "already carry on with what you did before: see what came up, then do what is left.")
            if not look and (new := news(fields=True)):  # (a look follows: two lists would number things differently)
                out["on_screen_now"] = new
            break
        except Exception as exc:
            out.update(ok=False, error=f"{text!r} failed: {exc}")
            if not look and isinstance(exc, LookupError) and done and (new := news()):
                out["on_screen_now"] = new
            break
        done.append(text)
        ms_each.append(round((time.monotonic() - command_t0) * 1000))
        if for_people is not None and kinds and kinds[-1] == "type" and (follows(index) or not (plan.whole()[1] if plan is not None else look)):  # "to Andrew, subject Lunch": the plan would go on with nobody chosen
            names, asked = _offered(text, for_people), index
            ms_each[-1] = round((time.monotonic() - command_t0) * 1000)
            if names and not follows(index):
                nobody, out["which"] = True, _which(names)
            elif names and plan is not None and not plan.has(index + 1):
                break
            elif names and not _chooses(commands[index + 1], names):
                out.update(ok=False, error=f"stopped after {text!r}. " + _which(names) + " Then go on with what remains.")
                break
    acted_at = time.monotonic()
    if plan is not None and not out.get("stopped"):
        confirmed, said_look, last = plan.whole()
        look = look or said_look
        if plan.dropped:
            return {"ok": False, "done": len(done), "error": f"Only this was done: {done}. See how it is now, then do what is left."}
    last = last and not nobody
    if len(done) < len(commands):
        out["remaining"] = commands[len(done):]
    out["done"] = len(done)
    out["ms_each"] = ms_each
    if ANSWER:
        out["said"] = " ".join(ANSWER)
        ANSWER.clear()
    pressed = bool(kinds) and kinds[-1] in {"click", "type", "keys", "press", "menu", "hover"}
    if last and out["ok"] and not look and pressed and _until(lambda: came_up() is not None, max(0.01, acted_at + 0.25 - time.monotonic())) is not None:
        last = False  # "Save changes?" after Done: the request is not finished yet
    if out["ok"] and not look and kinds and kinds[-1] == "type" and asked != len(commands) - 1 and (names := _offered(commands[-1])):  # "Andrew": which of the two?
        last = False
        out["which"] = _which(names)
    if any(kind != "pen" for kind in kinds):
        WORKED["at"] = time.monotonic()
    if out["ok"] and time.monotonic() - WORKED["at"] < 30 and any(re.match(r"pen (?:tick|check)\b", c.strip(), re.I) for c in commands) and (left := PEN.still_open()):  # (2026-12-24: three of five done, and the turn ended)
        last = False
        out["still_open"] = "Still open on the list: " + ", ".join(f"{n} {words}" for n, words in left) + ". Unless they named single ones, this is not finished: do these now, in one act with their ticks, and tick at once what the drawing has already. Else end with steps [] and last=true."
    if last and out["ok"] and not look:  # nobody reads the result: do not wait for the page
        out["turn_over"] = TURN_OVER
        out["front"] = front_text()
        out["ms"] = round((time.monotonic() - t0) * 1000)
        return out
    time.sleep(0.15)  # let the last action show before reporting where we are
    if kinds and kinds[-1] in {"url", "search", "click"}:
        settle_browser(clicked=kinds[-1] == "click")
    if out["ok"] and kinds and kinds[-1] == "hover":
        time.sleep(0.45)  # tooltips take their time
        if spot is not None and (told := MAC.tooltip(spot.x, spot.y)):
            out["tooltip"] = told
    out["front"] = front_text()
    known = known_look()
    if look:
        out["controls"] = look_text()
    if out["ok"] and pressed:
        if up := came_up():
            out["came_up"] = lies(up[1:])
        after, new = D.target(), ""
        if before is not None and after is not None and (after.pid, page_title(after.title)) == (before.pid, page_title(before.title)):
            if look:
                seen = {(role, _norm(name)) for role, name, _ in known.values()}
                new = "\n".join(_look_line(n, e) for n, e in D.last_look.items() if seen and (e.role, _norm(e.name)) not in seen)
            elif new := news():
                out["new_on_screen"] = new
        if new and kinds[-1] == "click" and spot is not None and "came_up" not in out and f'"{_norm(spot.name)}"' not in _norm(new):
            PRESSED.update(name=_norm(spot.name), at=time.monotonic())
        out["next"] = ("Every step is done: do not do one again. Answer what came up, then see what is there: it may carry on by "
                       "itself." if "came_up" in out else
                       "Every step is done, also when nothing shows it: do not check it or do it again. If that was all, end with "
                       "steps [] and last=true.")
        if kinds[-1] == "hover" and not look and not {"tooltip", "new_on_screen"} & set(out):
            out["hint"] = "Nothing came up that can be read as text. A screenshot shows what the pointer brought up."
    out["ms"] = round((time.monotonic() - t0) * 1000)
    return out


_FOR_PEOPLE = re.compile(r"(?!.*\b(?:search|find|filter|look up|how many|number of|(?:guest|contact|member|recipient|attendee)(?:['’]?s)? (?:name|phone|number|address|e-?mail|id|count))\b)"
                         r"(?:(?:to|cc|bcc)\b:?(?: recipients?| field)?$|.*\b(?:recipients?|people|guests?|attendees?|invitees?|members?|assignees?|invite)\b)", re.I)
_NO_PERSON = re.compile(r"(?:search|find|add|create|invite|show|see|use|no results?|no match(?:es)?|no contacts?|nobody|new contact|hi|hello|hey|dear)\b|(?:from|to|cc|sent|subject):|.*\b(?:wrote|schrieb):|.*(?<!\bjr)(?<!\bsr)[.!?]$", re.I)


def _standing() -> list[tuple[str, int, int]]:
    """What is there, and where, before a name is typed: none of that is offered for the name."""
    return [(_norm(e.name or ""), e.box[0], e.box[1]) for e in D.snapshot(timeout_s=0.5).elements if e.name]


def _offered(command: str, stood: list[tuple[str, int, int]] | None = None) -> list[str]:
    """The people a To field (guests, members ...) offers for the name just typed into it, one for each row. stood: what was there before."""
    m = re.fullmatch(r"type\s+[\"“]?([^\"”\n@]{2,30}?)[\"”]?", command.strip(), re.I | re.S)
    if m is None or len(m.group(1).split()) > 3 or not re.search(r"[^\W\d_]", m.group(1)):
        return []
    word, old = _plain(m.group(1)), {_norm(name) for _, name, _ in known_look().values()} if stood is None else set()
    names: list[str] = []
    alone = 0.0  # since when there is just one

    def told() -> bool | None:
        nonlocal alone
        elements = D.snapshot(timeout_s=0.3).elements
        called = [" ".join((e.name or "").split()) for e in elements]
        field = next((e for e, name in zip(elements, called) if e.role in {"textbox", "combobox"} and (e.focused or word in _plain(str(e.value or "")))
                      and _FOR_PEOPLE.match(name)), None)
        if field is None:  # a search, a city, a number, a chat: no question, and nothing to wait for
            return True
        x, y, w, h = field.box
        rows: list[list[Any]] = []  # [top, bottom, name]
        for e, name in sorted(zip(elements, called), key=lambda pair: (pair[0].box[1], -pair[0].box[3], pair[0].box[0])):
            left, top, _, high = e.box
            if not (e.visible and name and len(name) < 90 and x - 80 <= left <= x + w and y + h * 0.6 <= top <= y + 400) or e.role in {"textbox", "combobox", "heading"} \
                    or _norm(name) in old or any(n == _norm(name) and abs(left - a) < 8 and abs(top - b) < 8 for n, a, b in stood or ()):
                continue
            row = next((r for r in rows if r[0] - 2 <= top + high / 2 <= r[1] + 2), None)
            if row is None and rows and re.fullmatch(r"\S+@\S+", name) and "@" not in rows[-1][2] and top - rows[-1][1] < 12:
                row = rows[-1]  # the address below the name
            if row is None:
                rows.append([top, top + high, name])
            else:
                row[1] = max(row[1], top + high)
                if _norm(name) not in _norm(row[2]):
                    row[2] += " " + name
        people = [name[:60] for _, _, name in rows if re.search(rf"(?<!\w){re.escape(word)}", _plain(name)) and not _NO_PERSON.match(name)]
        if re.fullmatch(r"to:?", (field.name or "").strip(), re.I) and not any("@" in name for name in people) \
                and not any(e.role in {"textbox", "combobox"} and re.match(r"(?:subject|b?cc)\b", name, re.I) or re.fullmatch(r"b?cc", name, re.I) for e, name in zip(elements, called)):
            people = []
            return True  # "From … To …": a journey or an amount, no mail
        alone = (alone or time.monotonic()) if len(people) == 1 and people == names else 0.0
        names[:] = people
        return len(people) > 1 or bool(alone) and time.monotonic() - alone > 0.05
    _until(told, 0.35)
    return names


def _which(names: list[str]) -> str:
    if len(names) == 1:
        return f"One name came up for it: {names[0]}. It is not chosen yet: click it, if it is the one meant."
    return (f"This came up to choose from: {' | '.join(names[:5])}{f' and {len(names) - 5} more' if len(names) > 5 else ''}. "
            "Unless it is clear which one is meant, ask, in one short question that names them. Take none yourself.")


def _chooses(then: str, names: list[str]) -> bool:
    """Does the next step of the plan say which of these it is?"""
    if len(names) == 1 and re.fullmatch(r"press (?:down|enter|return|tab)", then.strip(), re.I):
        return True
    try:
        step = (act_steps(then) or [None])[0]
    except LookupError:
        return False
    if step is None or step.kind != "click" or not (said := _plain(str(step.data[0])).strip()):
        return False
    return sum(re.search(rf"(?<!\w){re.escape(said)}", _plain(name)) is not None for name in names) == 1 or any(_plain(name) == said for name in names)


NOTHING_COMES = 0.6  # a window that has shown nothing readable for this long will not


def settled_snapshot(max_wait: float = 3.0):
    """Read the front window until two reads in a row show as many visible controls (a page loading
    keeps adding them), or max_wait is up. When the screen watcher says the window has not changed
    shape for 0.3 s, one read is enough."""
    window = D.target()
    if window is not None:
        eyes, times = EYES, LIVE.app(window.pid)
        if eyes is not None and eyes.status.get("screen") and times is not None:
            # only frames over this window count: blackbird's own Terminal printing does not
            last = float(times.get("struct_t") or 0)
            if eyes.needs_frames(window.pid):
                last = max(last, eyes.last_frame(window.box))
            if time.time() - last >= 0.3:
                return D.snapshot(window=window)
        elif LIVE.quiet(window.pid, 0.3):
            return D.snapshot(window=window)
    began, last = time.monotonic(), -1
    coming = began - OPENED[0] < 8 or window is not None and LIVE.app(window.pid) is not None and not LIVE.quiet(window.pid, 1.0)
    enough = min(max_wait, NOTHING_COMES * (3 if coming else 1))  # (what was just opened, or still moves, may yet show something)
    while True:
        snap = D.snapshot()
        count, took = sum(e.visible for e in snap.elements), time.monotonic() - began
        if (count == last and count > 0) or took >= max_wait or "permission" in (snap.note or "").lower():
            return snap
        if not count and took >= enough:
            return snap
        last = count
        time.sleep(0.15)


def _inside(inner, outer) -> bool:
    return (outer[0] <= inner[0] and outer[1] <= inner[1]
            and inner[0] + inner[2] <= outer[0] + outer[2] + 1
            and inner[1] + inner[3] <= outer[1] + outer[3] + 1)


def look_text(limit: int = 200) -> str:
    text, ids = _look(with_its_words(settled_snapshot(), D.target()), limit, far=True)
    publish_look(ids)
    return text


def publish_look(ids: dict[int, Any]) -> None:
    """These ids are what Haiku sees now: keep them here, and in live/look.json for the other blackbird
    process (the screen sent with a request is read by the blackbird you talk to; click #id runs in
    the MCP server)."""
    D.last_look, D.last_look_t = ids, time.time()
    window = D.target()
    D.last_look_pid = window.pid if window is not None else 0
    try:
        LIVE_DIR.mkdir(exist_ok=True)
        tmp = LOOK_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps({"t": D.last_look_t, "pid": D.last_look_pid, "title": page_title(window.title) if window is not None else "", "ids": {
            str(i): [e.role, e.name or "", list(e.box)] for i, e in ids.items()}, "keys": {str(i): key for i, key in getattr(ids, "which", {}).items()}, "beyond": getattr(ids, "beyond", [])}))
        tmp.replace(LOOK_FILE)
    except OSError:
        pass


def known_look() -> dict[int, tuple[str, str, tuple]]:
    """What Haiku has seen last, read by this process or the other: id -> (role, name, box)."""
    try:
        data = json.loads(LOOK_FILE.read_text())
        if float(data.get("t", 0)) > D.last_look_t:
            return {int(n): (role, name, tuple(box)) for n, (role, name, box) in data["ids"].items()}
    except (OSError, ValueError, TypeError, KeyError):
        pass
    return {n: (e.role, e.name or "", tuple(e.box)) for n, e in D.last_look.items()}


def known_keys() -> dict[int, list]:
    """Which control of its page each of them is: id -> (role, name, the how-manieth of these, how many there are, and True when it was not in view)."""
    return known_page()[0]


def known_page() -> tuple[dict[int, list], list[str]]:
    """These, and the texts of the page that were not in view."""
    try:
        data = json.loads(LOOK_FILE.read_text())
        if float(data.get("t", 0)) > D.last_look_t:
            return {int(n): key for n, key in data.get("keys", {}).items()}, data.get("beyond", [])
    except (OSError, ValueError, TypeError, KeyError):
        pass
    return dict(getattr(D.last_look, "which", {})), getattr(D.last_look, "beyond", [])


def news(fields: bool = False, most: int = 40) -> str:
    """What the window shows now that Haiku has not seen, in look's own lines, so it need not look again.
    Its ids stay valid: they follow their controls, and the new ones go on from the highest. Nothing when so
    much is new that it is another page. fields: also what the text fields hold now."""
    known = known_look()
    keys, beyond = known_page()
    if not known or len(known) - sum(len(key) > 4 for key in keys.values()) >= 150 or any(role == "word" for role, _, _ in known.values()):  # (a long page is cut off there: the rest would pass for new)
        return ""
    snap = D.snapshot(timeout_s=0.4)
    if snap.note:  # not read to the end: what is missing would lose its id
        return ""
    _, ids = _look(snap, 400, far=True)
    left: dict[tuple[str, str], list[int]] = {}
    for n, (role, name, _) in known.items():
        left.setdefault((role, _norm(name)), []).append(n)
    now, fresh = PAGE.Seen(), []
    told, theirs = {tuple(key[:4]): n for n, key in keys.items() if n in known}, getattr(ids, "which", {})
    sure = {i: n for i, key in theirs.items() if (n := told.get(tuple(key[:4]))) is not None}  # (two "Yes" on a page that has moved: each keeps its own)
    for i, n in sure.items():
        role, name, _ = known[n]
        if n in left.get((role, _norm(name)), ()):
            left[role, _norm(name)].remove(n)
    for i, e in ids.items():
        same = left.get((e.role, _norm(e.name)))
        if i in sure:
            now[sure[i]] = e
        elif same:
            n = min(same, key=lambda n: abs(known[n][2][0] - e.box[0]) + abs(known[n][2][1] - e.box[1]))
            same.remove(n)
            now[n] = e
            sure[i] = n
        else:
            fresh.append(e)
            sure[i] = max(known) + len(fresh)
    now.which, now.beyond = {sure[i]: key for i, key in theirs.items()}, beyond or getattr(ids, "beyond", [])
    held = [_look_line(n, e) for n, e in now.items() if e.role in {"textbox", "combobox"}] if fields else []
    if len(fresh) > most:
        return ""
    first = max(known) + 1
    now.update(enumerate(fresh, first))
    PAGE.keep(now, known, keys)
    publish_look(now)
    moved = set(beyond)  # (the page was only moved to them)
    return "\n".join(held + [_look_line(n, now[n]) for n in range(first, first + len(fresh)) if now[n].role != "text" or _norm(now[n].name)[:80] not in moved])


def _norm(text: str | None) -> str:
    return " ".join((text or "").lower().split())


def _plain(text: str | None) -> str:
    """Without accents: "Andre" finds "André"."""
    return "".join(c for c in unicodedata.normalize("NFD", _norm(text)) if not unicodedata.combining(c))


def _moved_by(elements, y: int) -> int:
    """How far the page has moved up or down since the look, as most of what has a name of its own tells. What stands still at the height y (a bar that
    stays at the top) says 0."""
    def own(things) -> dict[tuple[str, str], tuple]:
        places: dict[tuple[str, str], list] = {}
        for role, name, box in things:
            if name and role != "other":
                places.setdefault((role, _norm(name)), []).append(box)
        return {k: v[0] for k, v in places.items() if len(v) == 1}
    was, now = own(known_look().values()), own((e.role, e.name or "", e.box) for e in elements if e.visible)
    votes: dict[int, list[int]] = {}
    for k in was.keys() & now.keys():
        if was[k][0] == now[k][0] and was[k][3] == now[k][3]:  # (cut off at the edge of the view it says nothing)
            votes.setdefault(now[k][1] - was[k][1], []).append(was[k][1] + was[k][3] // 2)
    still = votes.pop(0, [])
    if not votes or still and min(still) - 10 <= y <= max(still) + 10:
        return 0
    far = max(votes, key=lambda d: len(votes[d]))
    return far if len(votes[far]) > 1 else 0


def _spot_for_id(n: int) -> Spot:
    """#n from the newest look Haiku saw, from this process or the other. If the window has changed
    shape since, find the same control again (same role and name, nearest to where it was)."""
    saved, seen_at, app, key = None, D.last_look_t, D.last_look_pid, getattr(D.last_look, "which", {}).get(n)
    try:
        data = json.loads(LOOK_FILE.read_text())
        if float(data.get("t", 0)) > D.last_look_t and str(n) in data.get("ids", {}):
            role, name, box = data["ids"][str(n)]
            saved, seen_at, app = (role, name, tuple(box)), float(data["t"]), int(data.get("pid") or 0)
            key = data.get("keys", {}).get(str(n))
    except (OSError, ValueError, TypeError):
        pass
    if saved is None and n in D.last_look:
        e = D.last_look[n]
        saved = (e.role, e.name or "", tuple(e.box))
    if saved is None:
        raise LookupError(f"no #{n} in the last look; call look again")
    role, name, box = saved
    cx, cy = box[0] + box[2] // 2, box[1] + box[3] // 2
    window = D.target()
    if app and window is not None and window.pid != app:
        raise LookupError(f"{window.app} is in front now, and #{n} ({role} {name[:40]!r}) is in another app: nothing was clicked. "
                          "Look again, or open that app first")
    away = key is not None and len(key) > 4  # (it was not in view)
    if window is not None and not away and not LIVE.changed_since(window.pid, seen_at):
        return Spot(cx, cy, name, role, tuple(box))  # nothing moved since that look
    if key is not None:
        if (c := PAGE.again(key)) is not None:
            return Spot(c.box[0] + c.box[2] // 2, c.box[1] + c.box[3] // 2, name, role, tuple(c.box))
        if away:
            raise LookupError(f"#{n} ({role} {name[:40]!r}) is no longer on the page as it was; call look again")
    if role == "word":  # read from a picture: only a new one can tell where it is now
        if (spot := read_spot(name)) is not None:
            return spot
        raise LookupError(f"#{n} ({name[:40]!r}) is no longer on screen; call look again")
    end = time.monotonic() + 1.5  # a page still loading (after "go back", 2026-12-20): give it a moment
    while True:
        same = [e for e in D.snapshot().elements if e.visible and e.role == role and _norm(e.name) == _norm(name)]
        if not name:  # an unnamed control: only where it was
            same = [e for e in same if abs(e.center[0] - cx) + abs(e.center[1] - cy) <= 40]
        if same or time.monotonic() >= end or (MCP_MODE and window is not None and time.monotonic() > end - 1.2
                                               and LIVE.quiet(window.pid, 0.4)):
            break
        time.sleep(0.1)
    if not same:
        raise LookupError(f"#{n} ({role} {name[:40]!r}) is no longer on screen; call look again")
    moved = _moved_by(D.snapshot().elements, cy) if name and (len(same) > 1 or sum((r, _norm(k)) == (role, _norm(name)) for r, k, _ in known_look().values()) > 1) else 0
    best = min(same, key=lambda e: abs(e.center[0] - cx) + abs(e.center[1] - cy - moved))
    if moved and abs(best.center[1] - cy - moved) > 40:  # (it has left the view, and another one of its name stands there now)
        raise LookupError(f"#{n} ({role} {name[:40]!r}) is no longer in view: the page has moved; call look again")
    return Spot(*best.center, best.name, best.role, tuple(best.box))


def _look_line(n: int, e) -> str:
    made_for = getattr(e, "description", "") if e.role == "textbox" else ""  # (a field for a date, or for a time)
    line = f"#{n} {made_for if made_for in ('date', 'time') else e.role}"
    if e.name:
        line += f' "{" ".join(e.name.split())[:70]}"'
    if made_for in ("date", "time") and not e.value:
        line += " (empty)"
    if e.value and e.value != e.name:
        line += f' = "{" ".join(str(e.value).split())[:50]}"'
    flags = [f for f, on in (("focused", e.focused), ("disabled", not e.enabled), ("checked", e.checked), ("selected", e.selected),
                             ("not in view", not getattr(e, "visible", True))) if on]
    return line + (f" ({', '.join(flags)})" if flags else "")


def _beside_what(e, named) -> str:
    """Where a control without a name is: ' (no name, an icon right of "Search")'."""
    x, y, w, h = e.box
    row = [n for n in named if n is not e and abs(n.box[1] + n.box[3] / 2 - y - h / 2) <= max(12, h / 2) and not _inside(e.box, n.box)]
    left = max((n for n in row if n.box[0] + n.box[2] <= x + 2), key=lambda n: n.box[0] + n.box[2], default=None)
    right = min((n for n in row if n.box[0] >= x + w - 2), key=lambda n: n.box[0], default=None)
    beside = [f'{side} "{" ".join(n.name.split())[:30]}"' for side, n in (("right of", left), ("left of", right)) if n is not None]
    return f" (no name{', an icon' if max(w, h) <= 80 else ''}{' ' + ', '.join(beside) if beside else ''})"


def nameless(ids: dict[int, tuple[str, str, tuple]] | None = None) -> dict[int, tuple]:
    """The controls Claude was told of that have no name: number -> where."""
    return {n: box for n, (role, name, box) in (known_look() if ids is None else ids).items() if not name and role in CONTROL_ROLES and box and 4 <= min(box[2:]) and max(box[2:]) <= 400}


def number_icons(image, factor: float, origin, scale: float) -> int:
    """Write its number beside each control without a name, so that "the gear" can be clicked by "#12"."""
    from PIL import ImageDraw
    draw, done = ImageDraw.Draw(image), 0
    for n, (x, y, w, h) in list(nameless().items())[:60]:
        left, top, right, bottom = ((v * scale - o) * factor for v, o in ((x, origin[0]), (y, origin[1]), (x + w, origin[0]), (y + h, origin[1])))
        if right < 0 or bottom < 0 or left > image.width or top > image.height:
            continue
        draw.rectangle((left, top, right, bottom), outline=(255, 0, 90), width=1)
        words, size = f"#{n}", 11
        wide = draw.textlength(words, font_size=size) + 4
        at = (min(max(0, left), image.width - wide), bottom + 1 if bottom + size + 3 < image.height else max(0, top - size - 4))  # under it: the icon itself stays free
        draw.rectangle((at[0], at[1], at[0] + wide, at[1] + size + 2), fill=(255, 0, 90))
        draw.text((at[0] + 2, at[1]), words, fill=(255, 255, 255), font_size=size)
        done += 1
    return done


def _look(snap, limit: int = 200, far: bool = False) -> tuple[str, dict[int, Any]]:
    """The look listing of a snapshot, and its ids. far: with what the page has to fill in beyond its visible part."""
    ids: dict[int, Any] = PAGE.Seen()
    lines = [f"{snap.app} — {snap.window}" if snap.window else snap.app or "no window"]
    if snap.note:
        lines.append(f"({snap.note})")
    shown, control = 0, None  # control: the last control listed, which may hold the next texts
    named = [e for e in snap.elements if e.visible and e.name and e.box]
    for e in snap.elements:
        if not e.visible or not (e.name or e.value or e.role in CONTROL_ROLES):
            continue
        if e.role == "text" and control is not None and _inside(e.box, control.box) \
                and " ".join(e.name.lower().split()) in " ".join(control.name.lower().split()):
            continue  # the words of the link or button just listed
        if e.role != "text":
            control = e
        ids[e.id] = e
        lines.append(_look_line(e.id, e) + ("" if e.name or e.value or e.role == "text" else _beside_what(e, named)))
        shown += 1
        if shown >= limit:
            lines.append("… more not shown")
            break
    if far:
        try:
            PAGE.add(snap, lines, ids)
        except Exception as exc:  # (what shows is told all the same)
            print(f"(the rest of the page could not be read: {type(exc).__name__}: {exc})", file=sys.stderr)
    return "\n".join(lines), ids


# ---------------------------------------------------------------- the screen watcher
#
# blackbird-watch (Swift, started by the blackbird you talk to) follows Accessibility notifications and
# a 4-frames-a-second screen stream, pushed by macOS, so it costs nothing while the screen is still.
# From it, blackbird: keeps the target window read (Eyes), so a request can carry the screen to Haiku
# and Haiku acts in its first turn; skips waits when a window is known to be still (LIVE.quiet);
# takes screenshots from the newest frame instead of capturing (live_shot); and checks the
# "tell me when …" watches (Watches).

LIVE_DIR = Path(__file__).resolve().with_name("live")
LOOK_FILE = LIVE_DIR / "look.json"
WATCHES_DIR = LIVE_DIR / "watches"
WATCH_SOURCE = Path(__file__).resolve().with_name("blackbird-watch.swift")
WATCH_BIN = WATCH_SOURCE.with_suffix("")
DOWNLOADS = Path(os.environ.get("BLACKBIRD_DOWNLOADS") or Path.home() / "Downloads")
PARTIAL = (".crdownload", ".download", ".part", ".opdownload")  # Chrome, Safari, Firefox, Opera
SHAPE_EVENTS = {"AXCreated", "AXUIElementDestroyed", "AXWindowCreated", "AXSheetCreated", "AXDrawerCreated",
                "AXLayoutChanged", "AXRowCountChanged", "AXFocusedWindowChanged", "AXMainWindowChanged",
                "AXTitleChanged", "AXLoadComplete", "AXLayoutComplete", "AXMenuOpened", "AXMenuClosed"}


def swift_binary(source: Path, binary: Path, plist: Path | None = None) -> Path | None:
    """A Swift helper, built from its source when missing or older than it."""
    try:
        if binary.exists() and binary.stat().st_mtime >= source.stat().st_mtime:
            return binary
        fresh = binary.with_name(binary.name + ".new")  # (the old one may be running: it is not written over)
        command = ["swiftc", "-O", "-swift-version", "5", "-parse-as-library", "-o", str(fresh), str(source)]
        if plist is not None:
            command += ["-Xlinker", "-sectcreate", "-Xlinker", "__TEXT", "-Xlinker", "__info_plist",
                        "-Xlinker", str(plist)]
        built = subprocess.run(command, capture_output=True, text=True, timeout=300)
        if built.returncode != 0 or not fresh.exists():
            return None
        fresh.replace(binary)
        return binary
    except (OSError, subprocess.SubprocessError):
        return None


class LiveState:
    """What blackbird-watch last wrote to live/state.json. Any blackbird process can read it: the MCP
    server uses it to skip waits and to take screenshots without capturing."""

    def __init__(self) -> None:
        self._read_at, self._state = -1.0, {}

    def get(self) -> dict[str, Any]:
        now = time.monotonic()
        if now - self._read_at > 0.03:
            try:
                self._state = json.loads((LIVE_DIR / "state.json").read_text())
            except (OSError, ValueError):
                self._state = {}
            self._read_at = now
        return self._state

    def alive(self) -> bool:
        state = self.get()
        return bool(state) and time.time() - float(state.get("t") or 0) < 3.0

    def app(self, pid: int) -> dict[str, Any] | None:
        """Change times for this app, when the watcher observes it with Accessibility."""
        if not self.alive() or not self.get().get("ax"):
            return None
        return (self.get().get("apps") or {}).get(str(pid))

    def changed_since(self, pid: int, t: float) -> bool:
        """Has this app's window changed shape, or the screen moved a lot, or blackbird given input,
        since t (a time.time())? True when it cannot tell."""
        times = self.app(pid)
        if times is None or D.last_input_t > t:
            return True
        state = self.get()
        last = float(times.get("struct_t") or 0)
        if state.get("screen"):
            last = max(last, float(state.get("big_frame_t") or 0))
        return last > t

    def quiet(self, pid: int, seconds: float) -> bool:
        """This app's controls have not changed shape, and nothing big moved on screen, for that long."""
        times = self.app(pid)
        if times is None:
            return False
        state = self.get()
        last = float(times.get("struct_t") or 0)
        if state.get("screen"):
            last = max(last, float(state.get("big_frame_t") or 0))
        return time.time() - last >= seconds


LIVE = LiveState()


# When a request is about another app or site ("In Safari, open Wikipedia…"), what is on screen now does
# not help Haiku, and its ~150 lines cost about half a second to read (benchmark, 2026-12-21).
_NAMING = re.compile(r"\b(?:in|into|on|open|launch|start|switch to|go to|visit|using|with|from|search)\s+"
                     r"(?:the\s+)?([a-z0-9][\w.\- ]{0,60})")
_DOMAIN = re.compile(r"\b([a-z0-9-]+)(?:\.[a-z0-9-]+)*\.(?:com|org|net|io|ai|dev|in|co|edu|gov|app)\b")


def _place_names() -> dict[str, tuple[str, str]]:
    """Names a request may use for an app or site -> ("app", app name) or ("site", what its titles say)."""
    names: dict[str, tuple[str, str]] = {name: ("app", name) for name in APPS}
    names.update({alias: ("app", app) for alias, app in APP_ALIASES.items()})
    names.update({alias: ("app", app.lower()) for alias, app in BROWSERS.items()})
    for site in SITES:
        names[site] = ("site", {"hn": "hacker news", "yt": "youtube", "mail": "gmail"}.get(site, site))
    return {name: kind for name, kind in names.items() if len(name) >= 3}


PLACE_NAMES = _place_names()
# "the Code field" is a field in front, not Visual Studio Code; alex@example.com is not a site to go to
# (2026-12-22: both hid the screen from Haiku, which cost it a look and a turn)
_A_CONTROL = re.compile(r"['\"]?\s+(?:text |input |check|radio )?(?:field|box|button|column|row|cell|label|line|tab|list|section|"
                        r"heading|title|link|icon|menu|dropdown|checkbox|switch|slider|tooltip|entry|item)\b")
_NOT_A_PLACE = re.compile(r"\S+@\S+|\"[^\"]*\"|“[^”]*”")


def named_places(request: str) -> tuple[set[str], set[str]]:
    """The apps and sites a request names as where to work: (apps, sites)."""
    text = _NOT_A_PLACE.sub(" ", request.lower())
    apps: set[str] = set()
    sites: set[str] = set()
    longest_first = sorted(PLACE_NAMES, key=len, reverse=True)
    for match in _NAMING.finditer(text):
        rest = match.group(1)
        for name in longest_first:
            if rest == name or (rest.startswith(name) and not rest[len(name)].isalnum()):
                if _A_CONTROL.match(rest[len(name):]):
                    break
                kind, value = PLACE_NAMES[name]
                (apps if kind == "app" else sites).add(value)
                break
    sites.update(m.group(1) for m in _DOMAIN.finditer(text))
    return apps, sites


def screen_matters(request: str, window) -> bool:
    """Should the screen go with this request? Not when it names only other apps or sites."""
    apps, sites = named_places(request)
    if window is None or not (apps or sites):
        return True
    if apps and window.app.lower() not in apps:  # "In Chrome, …" while Safari is in front
        return False
    title = (window.title or "").lower()
    return not sites or any(site in title for site in sites)


def live_shot(max_side: int):
    """The watcher's newest frame (already in memory, so no capture), downscaled:
    (image, factor, origin in pixels, pixels per point), or None when there is none."""
    state = LIVE.get()
    if not LIVE.alive() or not state.get("screen") or max_side > int(state.get("frame_w") or 0):
        return None
    from PIL import Image
    from localdive.perception.screen import downscale

    token = f"{os.getpid()}-{time.monotonic_ns()}"
    try:
        (LIVE_DIR / "want-shot").write_text(token)
    except OSError:
        return None
    end = time.monotonic() + 0.6
    while time.monotonic() < end:
        time.sleep(0.02)
        try:
            reply = json.loads((LIVE_DIR / "frame.json").read_text())
        except (OSError, ValueError):
            continue
        if reply.get("token") != token:
            continue
        if not reply.get("ok"):
            return None
        try:
            with Image.open(LIVE_DIR / "frame.jpg") as picture:
                image = picture.convert("RGB")
        except OSError:
            return None
        image, factor = downscale(image, max_side)
        scale = float(reply["scale"])
        ox, oy = reply.get("origin") or (0, 0)
        return image, factor, (round(ox * scale), round(oy * scale)), scale
    return None


class Eyes:
    """The screen watcher, in the blackbird you talk to. Starts blackbird-watch and follows its events;
    keeps the target window read (in the background, once it stops changing, at most every 1.5 s),
    so a request carries the screen to Haiku without a look turn; feeds the watches."""

    untold = False  # does the window that went with the last request tell nothing about itself?
    QUIET = 0.35   # read a window once it has not changed for this long
    GAP = 1.5      # and at most this often
    MAX_AGE = 30.0
    NEAR = 25.0    # for so long after you spoke the window is kept read; after that only when you speak again

    def __init__(self) -> None:
        self.stirred = time.monotonic()
        # Is a request likely to come without a sign before it? In Terminal always; in its own window only while that is open. (It read every page
        # that moved, all day, also with the microphone off.)
        self.needed = lambda: True
        self.proc: subprocess.Popen | None = None
        self.status: dict[str, Any] = {"ax": False, "screen": False, "error": ""}
        self.changed: dict[int, float] = {}      # pid -> last Accessibility event (time.time())
        self.observed: dict[int, float] = {}     # pid -> since when the watcher observes it
        self.frames: deque = deque(maxlen=400)   # (time.time(), changed share, rects in points)
        self.target_pid = 0
        self.target_box: tuple | None = None
        self.home_box: tuple | None = None       # the Terminal running blackbird: its frames do not count
        self.home_pid = 0                        # ... while it is the front app
        self.front_pid = 0
        self.wanted: set[int] = set()            # pids the watches need observed
        self.cache: dict[str, Any] | None = None
        self.read_lock = threading.Lock()
        self.wake = threading.Event()
        self.listeners: list = []
        self.events = 0

    def start(self) -> bool:
        if os.environ.get("BLACKBIRD_EYES", "").lower() in {"0", "off", "no"}:
            return False
        binary = swift_binary(WATCH_SOURCE, WATCH_BIN)
        if binary is None:
            self.status["error"] = "could not build blackbird-watch"
            return False
        LIVE_DIR.mkdir(exist_ok=True)
        self.proc = subprocess.Popen(
            [str(binary), "--dir", str(LIVE_DIR), *(["--bar", str(BRIDGE.bar.pid)] if BRIDGE is not None and BRIDGE.bar.pid else [])], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=True, bufsize=1,
            start_new_session=True)  # a ctrl-c in Terminal must not kill it
        threading.Thread(target=self._events, daemon=True).start()
        threading.Thread(target=self._refresher, daemon=True).start()
        return True

    def close(self) -> None:
        proc, self.proc = self.proc, None
        if proc is not None and proc.poll() is None:
            try:
                proc.stdin.close()  # it exits when its input closes
                proc.wait(1)
            except (OSError, subprocess.TimeoutExpired):
                proc.terminate()

    def tell(self, command: str) -> None:
        try:
            self.proc.stdin.write(command + "\n")
            self.proc.stdin.flush()
        except (OSError, ValueError, AttributeError):
            pass

    def observe(self, pid: int) -> None:
        if pid and pid not in self.observed:
            self.observed[pid] = time.time()
            self.tell(f"watch {pid}")

    def _events(self) -> None:
        proc = self.proc
        for line in proc.stdout:
            try:
                event = json.loads(line)
            except ValueError:
                continue
            with swept():
                self._event(event)

    def _event(self, event: dict[str, Any]) -> None:
        self.events += 1
        kind = event.get("e")
        t = float(event.get("t") or time.time())
        if kind == "status":
            self.status.update(ax=bool(event.get("ax")), screen=bool(event.get("screen")))
            self.retarget()
        elif kind == "error":
            self.status["error"] = str(event.get("message") or "")
        elif kind == "front":
            self.front_pid = int(event.get("pid") or 0)
            self.retarget()
        elif kind == "ax":
            pid = int(event.get("pid") or 0)
            self.changed[pid] = t
            if pid == self.target_pid:
                self.wake.set()
        elif kind == "frame":
            rects = event.get("rects") or []
            self.frames.append((t, float(event.get("area") or 0), rects))
            if self.target_box is not None and self.needs_frames(self.target_pid) \
                    and self._touches(rects, self.target_box):
                self.wake.set()  # apps like Calculator send no Accessibility events: the picture shows it
        for listener in list(self.listeners):
            try:
                listener(event)
            except Exception:
                pass

    def retarget(self) -> None:
        """Observe the window blackbird would act on (in typed mode, the app behind this Terminal)."""
        window = D.target()
        pid = window.pid if window is not None else 0
        if window is not None:
            self.target_box = window.box
        try:
            home = next((w for w, _ in D.windows._marked() if w.launcher), None)
            self.home_box, self.home_pid = (home.box, home.pid) if home is not None else (None, 0)
        except Exception:
            pass
        if pid and pid != self.target_pid:
            old, self.target_pid = self.target_pid, pid
            self.observe(pid)
            if old and old not in self.wanted:
                self.tell(f"unwatch {old}")
                self.observed.pop(old, None)
            self.wake.set()

    def _touches(self, rects, box) -> bool:
        """Does a changed rectangle overlap this box, other than inside the Terminal running blackbird?"""
        x, y, w, h = box
        # Skip blackbird's Terminal only while it is in front: when another app is, a window on top of a
        # full-screen Terminal (Calculator, 2026-12-20) changes inside the Terminal's box too.
        home = self.home_box if self.front_pid in (0, self.home_pid) or not self.home_pid else None
        for rx, ry, rw, rh in rects:
            if home is not None and home[0] <= rx and home[1] <= ry and rx + rw <= home[0] + home[2] \
                    and ry + rh <= home[1] + home[3]:
                continue  # your typing in blackbird's own Terminal
            if rx < x + w and x < rx + rw and ry < y + h and y < ry + rh:
                return True
        return False

    @staticmethod
    def needs_frames(pid: int) -> bool:
        """Only apps that send no Accessibility events are judged by the picture; for the rest the
        events are exact, while frames also catch blackbird's Terminal printing behind them."""
        times = LIVE.app(pid) or {}
        return not times.get("app_notes") or not times.get("events")

    def last_frame(self, box) -> float:
        """When a screen frame last changed something inside this box (0 if not lately)."""
        for t, _, rects in reversed(self.frames):
            if self._touches(rects, box):
                return t
        return 0.0

    def last_change(self, pid: int, box=None) -> float:
        """When this app last changed: an Accessibility event, or a frame that touched its box. Some
        apps (Calculator, 2026-12-20) send no Accessibility events when their content changes."""
        last = self.changed.get(pid, 0.0)
        if box is not None and self.needs_frames(pid):
            for t, _, rects in reversed(self.frames):
                if t <= last:
                    break
                if self._touches(rects, box):
                    last = t
                    break
        return last

    def stir(self) -> None:
        """You begin to speak, or want blackbird: read the window now, so that it is ready when you have finished."""
        self.stirred = time.monotonic()
        self.wake.set()

    def _refresher(self) -> None:
        while self.proc is not None:
            self.wake.wait(5.0)
            self.wake.clear()
            if self.status["ax"] and self.proc is not None and (time.monotonic() - self.stirred < self.NEAR or self.needed()):
                with swept():
                    self._refresh()

    def _refresh(self) -> None:
        end = time.monotonic() + 2.0  # let the window finish changing
        while time.monotonic() < end and \
                time.time() - self.last_change(self.target_pid, self.target_box) < self.QUIET:
            time.sleep(0.1)
        gap = self.GAP - (time.time() - (self.cache or {}).get("at", 0))
        if gap > 0:
            time.sleep(gap)
        if self.fresh() is None:
            try:
                self.read()
            except Exception:
                pass

    def fresh(self) -> dict[str, Any] | None:
        """The ready copy of the target window, if nothing changed in it since it was read."""
        cache, window = self.cache, D.target()
        if cache is None or window is None or not self.status["ax"]:
            return None
        if cache["window"] != window.id or cache["pid"] != window.pid or window.title != cache["title"]:
            return None
        if self.observed.get(window.pid, float("inf")) > cache["at"]:
            return None  # not watched for the whole time since the read
        if self.last_change(window.pid, window.box) > cache["at"] or D.last_input_t > cache["at"] \
                or time.time() - cache["at"] > self.MAX_AGE:
            return None
        return cache

    def read(self) -> dict[str, Any]:
        asked = time.time()
        with self.read_lock:
            if (cache := self.fresh()) is not None and cache["at"] >= asked - 1.0:  # it was being read while this waited
                return cache
            t0, at = time.monotonic(), time.time()
            window = D.target()
            if window is None:
                raise LookupError("no window in front")
            self.target_box = window.box
            snap = D.snapshot(window=window)
            untold = tells_nothing(snap, window.box)
            WINDOW.CHECK.asked(window.app, window.pid, not untold)
            text, ids = _look(snap, 150, far=True)
            self.cache = {"text": text, "ids": ids, "window": window.id, "pid": window.pid, "untold": untold,
                          "title": window.title, "at": at, "lines": text.count("\n"),
                          "ms": round((time.monotonic() - t0) * 1000)}
            return self.cache

    def for_request(self, out=None, request: str | None = None) -> str:
        """The screen to send with a request: the ready copy when nothing changed since it was read,
        else a read now (~0.1 s). Haiku can then act in its first turn instead of calling look. When the
        request names only other apps or sites, just which window is in front."""
        self.untold = False
        if self.proc is None or not self.status["ax"]:
            return ""
        t0 = time.monotonic()
        window = D.target()
        if request is not None and window is not None and not screen_matters(request, window):
            if out is not None:
                apps, sites = named_places(request)
                out(f"  \033[2m{time.monotonic() - t0:5.2f}s  👁 screen left out · the request is about "
                    f"{', '.join(sorted(apps | sites))}\033[0m")
            return (f"(In front when the person asked: {window.app} — {window.title}. Its contents were left out "
                    "because the request is about another app or site; use look once you are there, if needed.)\n")
        cache, how = self.fresh(), "ready"
        if cache is None:
            try:
                cache = self.read()
            except Exception as exc:
                return f"(The screen could not be read just now: {exc}. Use look.)\n"
            how = f"read in {cache['ms']} ms"
        publish_look(cache["ids"])
        self.untold = bool(cache.get("untold"))
        moving = time.time() - self.last_change(cache["pid"], self.target_box) < 0.5
        if out is not None:
            out(f"  \033[2m{time.monotonic() - t0:5.2f}s  👁 screen {how} · {cache['lines']} lines · {cache['title'][:50]}\033[0m")
        head = ("(What was on screen when the person asked" + (" (it was still changing)" if moving else "")
                + ". Ids work with click #id. Act on it now; no look needed first.)")
        return f"{head}\n{cache['text']}\n(end of screen)\n"


EYES: Eyes | None = None  # in the blackbird you talk to, once started


# ---------------------------------------------------------------- "tell me when …"

WATCH_KINDS = {
    "appears": "words show up in the window (a button, a message, a result): text = the words",
    "disappears": "words go away (a spinner, 'Uploading…', 'Loading'): text = the words",
    "title": "the window title contains text, or changes at all when text is empty (new mail in Gmail)",
    "changes": "anything in the window changes",
    "still": "the window stops changing for text seconds (default 3): a render, an upload, a long page",
    "looks": "what only eyes can tell, in a game, a camera picture or a video: text = what must be true, in plain words, with who is where "
             "('Luke, the man on the left, has won the round of rock paper scissors'). You can see it this way, also what the camera shows",
    "download": "the downloads in your Downloads folder finish",
    "timer": "a timer or a reminder, up to 8 hours: text = the minutes from now ('5', '0.5'), say = what to tell them then. With repeat: every so many minutes, for 8 hours",
}


_ASK_THEN = re.compile(r"ask[:\s]+(?=\S)", re.I)  # a step of a watch that needs Haiku at that moment: "ask draw the winning move on the screen"


class Glance:
    """A small Haiku session of its own that only looks: is this true in the picture now? 0.7-1.3 s for each picture (2026-12-24)."""

    ASKED = ("You see pictures of a person's screen, one after the other, while they wait for something to happen. For each: does what they wait for "
             "hold in this picture, clearly and now? First write in at most ten words what you see of it, then a dash, then yes or no. When it depends on "
             "rules (who has won), name what each one shows and which of them wins. Name the winner, never the loser. The yes or no is only about what they wait for. Waiting for the left one to win: \"left paper, right rock, paper wins, left won - yes\" and \"left rock, right paper, paper wins, right won - no\".")  # (one word alone: 15 of 18 right, this way 18 of 18, and as fast)
    PICTURES = 30  # then a new session: the old pictures only cost time

    def __init__(self) -> None:
        self.proc: subprocess.Popen | None = None
        self.count, self.said = 0, ""
        self.lines: "queue.Queue[str | None]" = queue.Queue()

    def start(self) -> None:
        self.close()
        env = {k: v for k, v in os.environ.items() if k not in Haiku.INHERITED} | Haiku.QUIET
        self.count, self.lines = 0, queue.Queue()
        self.proc = subprocess.Popen(
            [os.environ.get("BLACKBIRD_CLAUDE", "claude"), "-p", "--model", Haiku.MODEL, "--effort", "low", "--tools", "", "--strict-mcp-config", "--mcp-config",
             '{"mcpServers":{}}', "--setting-sources", "", "--no-session-persistence", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
             "--system-prompt", self.ASKED], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, bufsize=1, env=env, cwd=str(Path.home()))

        def read(proc=self.proc, lines=self.lines) -> None:
            for line in proc.stdout:
                lines.put(line)
            lines.put(None)
        threading.Thread(target=read, daemon=True).start()

    def close(self) -> None:
        proc, self.proc = self.proc, None
        if proc is not None and proc.poll() is None:
            proc.kill()

    def holds(self, picture: str, text: str, seconds: float = 8.0) -> bool | None:
        """picture: in base64. None: no answer."""
        if (said := self.ask(picture, f"They wait for this: {text}", seconds)) is None:
            return None
        self.said = said
        said = re.sub(r"\b(?:yes\s*(?:or|/)\s*no|no\s*(?:or|/)\s*yes)\b", "", said, flags=re.I)  # the question said back is no answer: "nothing to see - yes or no? No." took the photo (2026-12-25)
        verdicts = re.findall(r"(?:^|[-–—:])\W*(yes|not?)\b", said, re.I) or re.findall(r"\b(yes|no)\b", said, re.I)
        return verdicts[-1].lower() == "yes" if verdicts else None

    def ask(self, picture: str, text: str, seconds: float = 8.0) -> str | None:
        """What it says about this picture; None: no answer."""
        if self.proc is None or self.proc.poll() is not None or self.count >= self.PICTURES:
            self.start()
        self.count += 1
        content = [{"type": "image", "source": {"type": "base64", "media_type": picture_type(picture), "data": picture}}, {"type": "text", "text": text}]
        said, end = "", time.monotonic() + seconds
        guard = threading.Timer(seconds, self.proc.kill)  # (a session that reads nothing would hold the write for ever)
        guard.daemon = True
        guard.start()
        try:
            self.proc.stdin.write(json.dumps({"type": "user", "message": {"role": "user", "content": content}}) + "\n")
            self.proc.stdin.flush()
            while (line := self.lines.get(timeout=max(0.01, end - time.monotonic()))) is not None:
                event = json.loads(line)
                if event.get("type") == "assistant":
                    said += "".join(b["text"] for b in event["message"]["content"] if b.get("type") == "text")
                elif event.get("type") == "result":
                    return " ".join(said.split())
        except (OSError, ValueError, queue.Empty):
            pass
        finally:
            guard.cancel()
        self.close()  # it hangs or is gone: a new one next time
        return None


def one_answer(system: str, text: str, seconds: float = 60.0) -> str:
    """One question to Haiku in a process of its own, with no tools; "" when there is no answer."""
    env = {k: v for k, v in os.environ.items() if k not in Haiku.INHERITED} | Haiku.QUIET
    try:
        got = subprocess.run(
            [os.environ.get("BLACKBIRD_CLAUDE", "claude"), "-p", "--model", Haiku.MODEL, "--effort", "low", "--tools", "", "--strict-mcp-config", "--mcp-config",
             '{"mcpServers":{}}', "--setting-sources", "", "--no-session-persistence", "--output-format", "text", "--system-prompt", system],
            input=text, capture_output=True, text=True, timeout=seconds, env=env, cwd=str(Path.home()))
    except (OSError, subprocess.SubprocessError):
        return ""
    return got.stdout if got.returncode == 0 else ""


class Spotter(Glance):
    """Finds the moment of a film among numbered stills (blackbird-mac.py takes them)."""

    ASKED = ("You see one sheet of numbered stills from a video, in the order of the film. The person looks for one moment in it. All that they name must be in "
             "the still: a man in a crowd is not a man on a stage. First name in at most twelve words what fits, then a dash, then the number of the still that shows it "
             "best and clearest, or none. Example: \"she is at the desk in 7 and 8, closest in 8 - 8\".")

    def pick(self, picture: str, words: str, seconds: float = 10.0) -> int | None:
        """The number of the still; 0: in none of them; None: no answer."""
        if (said := self.ask(picture, f"They look for this moment: {words}", seconds)) is None:
            return None
        self.said, found = said, re.findall(r"(?:^|[-–—:])\W*(\d+|none)\b", said, re.I)
        return (0 if found[-1].lower() == "none" else int(found[-1])) if found else None


def window_image(box):
    """The screen watcher's newest picture of this window."""
    if (live := live_shot(int(LIVE.get().get("frame_w") or 1280))) is None:
        return None
    image, factor, (ox, oy), scale = live
    x, y, w, h = box
    left, top, right, bottom = ((v * scale - o) * factor for v, o in ((x, ox), (y, oy), (x + w, ox), (y + h, oy)))
    left, top, right, bottom = max(0, int(left)), max(0, int(top)), min(image.width, int(right)), min(image.height, int(bottom))
    if right - left < 20 or bottom - top < 20:  # (on another display)
        return None
    return image.crop((left, top, right, bottom))


def window_picture(box, max_side: int = 1024) -> str | None:
    """The same in base64."""
    if (image := window_image(box)) is None:
        return None
    image.thumbnail((max_side, max_side))
    buffer = io.BytesIO()
    image.save(buffer, "WEBP", quality=60, method=2)
    return base64.b64encode(buffer.getvalue()).decode()


def _lies_over(top, window) -> bool:
    """Is another window in front of this one, over a part of it?"""
    if top is None or top.id == window.id:
        return False
    (x, y, w, h), (a, b, c, d) = top.box, window.box
    return x < a + c and a < x + w and y < b + d and b < y + h


def partial_downloads() -> list[str]:
    try:
        return sorted(p.name for p in DOWNLOADS.iterdir() if p.name.endswith(PARTIAL))
    except OSError:
        return []


def _shows(window, text: str) -> bool:
    """Do these words show in that window (visible controls and text)?"""
    want = _norm(text)
    pattern = re.compile(rf"(?<!\w){re.escape(want)}(?!\w)")
    for e in D.snapshot(window=window).elements:
        if e.visible and (pattern.search(_norm(e.name)) or pattern.search(_norm(str(e.value or "")))):
            return True
    return False


def describe_watch(spec: dict[str, Any]) -> str:
    when, text, app = spec["when"], spec.get("text", ""), spec.get("app", "")
    what = {"appears": f"{text!r} to show up in {app}", "disappears": f"{text!r} to go away in {app}",
            "title": f"{app}'s title to {'contain ' + repr(text) if text else 'change'}",
            "changes": f"{app} to change", "looks": f"this in {app}: {text}", "still": f"{app} to stay still for {text or 3} s",
            "download": "downloads to finish", "timer": f"{MAC.in_words(max(0, spec.get('at', 0) - time.time()))} to pass"}[when]
    then = f", then {' → '.join(spec['then'])}" if spec.get("then") else ""
    return f"waiting for {what}{then}{' (every time)' if spec.get('repeat') else ''}"


def _alike(a: str, b: str) -> bool:
    """Do these say the same thing? Only the small words may differ: "Luke has won" and "Andrew has won" are two things to wait for."""
    first, second = ([w for w in re.findall(r"\w+", t.lower()) if w not in {"the", "a", "an", "of", "is", "has", "again", "now", "and", "just"}] for t in (a, b))
    return first == second if first or second else a.strip() == b.strip()


def add_watch(when: str, text: str = "", then: list[str] | None = None, say: str = "",
              repeat: bool = False, minutes: float = 60.0, remind: bool | None = None) -> dict[str, Any]:
    """Arm a watch: a file in live/watches that the blackbird you talk to checks. Any process may call it."""
    when = when.strip().lower()
    if when not in WATCH_KINDS:
        return {"ok": False, "error": f"when must be one of: {', '.join(WATCH_KINDS)}"}
    if not LIVE.alive():
        return {"ok": False, "error": "watching needs blackbird itself running (typed or voice mode), "
                                      "with its screen watcher; it is not running now"}
    now = time.time()
    spec: dict[str, Any] = {"id": f"w{time.monotonic_ns() % 10**7}", "when": when, "text": text.strip(),
                            "then": list(then or []), "say": say.strip(), "repeat": bool(repeat),
                            "created": now, "until": now + 60 * max(1.0, min(480.0, float(minutes)))}
    status = ""
    if when == "timer":
        try:
            seconds = 60 * float(spec["text"])
        except ValueError:
            seconds = 0.0
        if not 1 <= seconds <= 8 * 3600:
            return {"ok": False, "error": "text: the minutes from now, up to 480, e.g. '5'. For later, or every day: the Reminders or Clock app"}
        if repeat and seconds < 30:
            return {"ok": False, "error": "a timer that repeats needs at least half a minute"}
        spec.update(at=now + seconds, every=seconds, until=now + (8 * 3600 if repeat else seconds), remind=bool(remind if remind is not None else spec["say"] and not re.search(r"\btimer\b", spec["say"], re.I)), say=spec["say"] or f"Your timer for {MAC.in_words(seconds)} is done.")
        status = f"it will be {time.strftime('%H:%M:%S', time.localtime(spec['at']))}"
    elif when == "download":
        partial = partial_downloads()
        status = (f"{len(partial)} download(s) in progress now: {', '.join(partial[:3])}" if partial
                  else "no download in progress yet: it will wait for one to start and finish")
    else:
        window = D.target()
        if window is None:
            return {"ok": False, "error": "there is no window to watch"}
        spec.update(pid=window.pid, window=window.id, app=window.app, title=window.title)
        if when == "looks" and not spec["text"]:
            return {"ok": False, "error": "text: say what must be true in the picture"}
        if when == "looks" and window_picture(window.box) is None and window_picture(window.box) is None:
            return {"ok": False, "error": "there is no picture of this window: it must be on the main display, and Screen Recording must be allowed for blackbird"}
        if when in {"appears", "disappears"}:
            if not spec["text"]:
                return {"ok": False, "error": "text: give the words to look for"}
            shown = _shows(window, spec["text"])
            status = f"{spec['text']!r} is {'on screen now' if shown else 'not on screen now'}"
        elif when == "title":
            status = f"the title now: {window.title!r}"
        elif when == "still":
            try:
                spec["text"] = f"{max(1.0, min(600.0, float(spec['text'] or 3))):g}"
            except ValueError:
                return {"ok": False, "error": "text: the number of still seconds, e.g. '5'"}
    if spec["then"]:
        try:
            for command in spec["then"]:
                if not _ASK_THEN.match(command) and not act_steps(command):
                    raise LookupError(f"{command!r} is not a command act knows")
        except LookupError as exc:
            return {"ok": False, "error": f"then: {exc}"}
    WATCHES_DIR.mkdir(parents=True, exist_ok=True)
    for old in list_watches():  # "do it again, and also draw ...": in place of the one before (2026-12-24: both took a photo)
        if when != "timer" and (old.get("when"), old.get("window")) == (when, spec.get("window")) and _alike(str(old.get("text", "")), spec["text"]) \
                and {_norm(c) for c in old.get("then") or []} <= {_norm(c) for c in spec["then"]}:  # (nothing the first one was to do gets lost)
            spec["say"] = spec["say"] or old.get("say") or ("" if old.get("then") else str(old.get("text") or "It has happened"))  # "tell me when" stays promised
            spec["repeat"] = spec["repeat"] or bool(old.get("repeat")) and [_norm(c) for c in old.get("then") or []] == [_norm(c) for c in spec["then"]]
            cancel_watches(str(old["id"]))
    (WATCHES_DIR / f"{spec['id']}.json").write_text(json.dumps(spec))
    return {"ok": True, "id": spec["id"], "watching": describe_watch(spec), "now": status}


def watch_card(spec: dict[str, Any]) -> dict[str, Any]:
    """A watch as the window lists it. For a timer the same words all the time: a list that changes every second cannot be clicked."""
    card = {"id": spec["id"], "text": describe_watch(spec), "until": spec["until"]}
    if spec["when"] == "timer":
        said = str(spec.get("say") or "").rstrip(".")
        card |= {"timer": True, "text": (said if said.startswith("Reminder: ") else f"Reminder: {said}") if spec.get("remind") else f"Timer for {MAC.in_words(spec.get('every', 60))}" + (f": {said.split(': ', 1)[1]}" if ": " in said else "")}
        if spec.get("repeat"):
            card["text"] += f" (every {MAC.in_words(spec['every'])})"
    return card


def set_timer(seconds: float, about: str = "", remind: bool = False, clock: bool = False, every: bool = False) -> str:
    """Start a timer; what to answer. It lives in blackbird, so it ends with it."""
    about = re.sub(r"\bmy\b", "your", re.sub(r"\bI(?:'m| am)\b", "you are", re.sub(r"\bmyself\b", "yourself", about)))
    result = add_watch("timer", f"{seconds / 60:.6f}", say=(f"Reminder: {about}." if remind else f"Your timer is done: {about}.") if about else "" if not remind else "You asked me to remind you now.", repeat=every, remind=remind)
    if not result.get("ok"):
        raise LookupError(result.get("error"))
    at = time.strftime("%-I:%M %p", time.localtime(time.time() + seconds))
    if every:
        return f"I'll remind you every {re.sub(r'^1 ', '', MAC.in_words(seconds))}, for the next 8 hours."
    return f"I'll remind you at {at}." if clock else f"I'll remind you in {MAC.in_words(seconds)}." if remind else f"Timer set for {MAC.in_words(seconds)}."


def timers(remind: bool | None = None) -> list[dict[str, Any]]:
    """What runs out, the next one first. remind: only the reminders, or only what is none."""
    return sorted((w for w in list_watches() if w.get("when") == "timer" and remind in (None, bool(w.get("remind")))), key=lambda w: w["at"])


def time_left() -> str:
    left = [MAC.in_words(max(1, w["at"] - time.time())) for w in timers(False) or timers()]
    return f"{' and '.join(left)} left." if left else "No timer is running."


def drop_timers(remind: bool | None = None) -> str:
    gone, name = [cancel_watches(w["id"]) for w in timers(remind)], "reminder" if remind else "timer"
    return f"The {name} is off." if len(gone) == 1 else f"{len(gone)} {name}s are off." if gone else f"No {name} is set."


def list_watches() -> list[dict[str, Any]]:
    found = []
    for path in sorted(WATCHES_DIR.glob("*.json")) if WATCHES_DIR.exists() else []:
        try:
            found.append(json.loads(path.read_text()))
        except (OSError, ValueError):
            pass
    return found


def cancel_watches(which: str = "all") -> int:
    gone = 0
    for path in WATCHES_DIR.glob("*.json") if WATCHES_DIR.exists() else []:
        if which in ("all", "", path.stem):
            path.unlink(missing_ok=True)
            gone += 1
    return gone


INPUT_LOCK = threading.Lock()  # one mouse and keyboard in this process: watches and your commands


ASKS: list[Any] = []  # hands a request to the blackbird you talk to, when a watch needs Haiku


class Watches:
    """Checks the watches in live/watches while you do something else, and tells you (in Terminal, a
    macOS notification, and aloud in voice mode) when one comes true; then runs its act commands
    (judged by the same safety rules as Haiku's). A watch ends when it fires, unless it repeats, or
    when its time is up."""

    log = staticmethod(lambda text: None)

    def __init__(self, eyes: Eyes, notify) -> None:
        self.eyes, self.notify = eyes, notify
        self.active: dict[str, dict[str, Any]] = {}
        self.wake = threading.Event()
        cancel_watches()  # left from an earlier blackbird
        eyes.listeners.append(self._event)
        threading.Thread(target=self._loop, daemon=True).start()

    def _event(self, event: dict) -> None:
        if not self.active:
            return
        if event.get("e") == "ax" and any(w.get("pid") == event.get("pid") for w in self.active.values()):
            self.wake.set()
        elif event.get("e") == "frame" and any(w["when"] == "looks" or w["when"] != "download" and self.eyes.needs_frames(w.get("pid") or 0)
                                               for w in self.active.values()):
            self.wake.set()

    def _loop(self) -> None:
        while True:
            self.wake.wait(0.08 if any(w["when"] == "looks" and w["_looked"] < self.eyes.last_frame(w["_box"]) for w in list(self.active.values())) else 0.5)
            self.wake.clear()
            with swept():
                try:
                    self._load()
                    for spec in list(self.active.values()):
                        try:
                            self._check(spec, time.time())
                        except Exception as exc:  # a window closing mid-read, say: try again later
                            spec["_error"] = str(exc)
                except Exception:
                    pass

    def _load(self) -> None:
        files = {p.stem: p for p in WATCHES_DIR.glob("*.json")} if WATCHES_DIR.exists() else {}
        for key in list(self.active):
            if key not in files:  # cancelled
                self._drop(self.active.pop(key))
                if self.glance is not None and not any(w["when"] == "looks" for w in self.active.values()):
                    self.glance.close()
        for key, path in files.items():
            if key in self.active:
                continue
            try:
                spec = json.loads(path.read_text())
            except (OSError, ValueError):
                continue
            spec.update(_checked=0.0, _was=None, _seen=[], _fired=0.0, _looked=0.0, _looks=0, _box=(0, 0, 0, 0))
            self.active[key] = spec
            if spec.get("pid"):
                self.eyes.wanted.add(spec["pid"])
                self.eyes.observe(spec["pid"])

    def _drop(self, spec: dict[str, Any]) -> None:
        pid = spec.get("pid")
        if pid and not any(w.get("pid") == pid for w in self.active.values()):
            self.eyes.wanted.discard(pid)

    def _finish(self, spec: dict[str, Any], message: str | None = None) -> None:
        (WATCHES_DIR / f"{spec['id']}.json").unlink(missing_ok=True)
        self.active.pop(spec["id"], None)
        self._drop(spec)
        if self.glance is not None and not any(w["when"] == "looks" for w in self.active.values()):
            self.glance.close()
        if message:
            self.notify(message)

    def _window(self, spec: dict[str, Any]):
        return next((w for w in D.windows.windows() if w.id == spec["window"]), None)

    def _check(self, spec: dict[str, Any], now: float) -> None:
        if spec["when"] == "timer":  # (first: also when the Mac slept through its time, it says what it was for)
            if now >= spec["at"]:
                chime("Glass")
                spec["repeat"] = spec["repeat"] and now + spec["every"] <= spec["until"]
                if spec["repeat"] and (path := WATCHES_DIR / f"{spec['id']}.json").exists():
                    spec["at"] = now + spec["every"]
                    path.write_text(json.dumps({k: v for k, v in spec.items() if not k.startswith("_")}))
                self._fire(spec, "The timer is done.")
            return
        if now > spec["until"]:
            self._finish(spec, f"Stopped {describe_watch(spec)}: its time is up.")
            return
        if spec["repeat"] and now - spec["_fired"] < 2.0:
            return
        when = spec["when"]
        if when == "download":
            if now - spec["_checked"] < 1.0:
                return
            spec["_checked"] = now
            partial = partial_downloads()
            if partial:
                spec["_seen"] = sorted(set(spec["_seen"]) | set(partial))
            elif spec["_seen"]:
                names = [re.sub(r"\.(crdownload|download|part|opdownload)$", "", n) for n in spec["_seen"]]
                spec["_seen"] = []
                self._fire(spec, f"Download finished: {', '.join(names[:3])}")
            return
        pid = spec["pid"]
        window = self._window(spec)
        if window is None:
            self._finish(spec, f"The {spec['app']} window I was watching has closed.")
            return
        if when == "looks":
            self._look(spec, window, now)
            return
        due = self.eyes.last_change(pid, window.box) > spec["_checked"] or now - spec["_checked"] > 2.0
        if when not in {"changes", "still"} and not due:
            return
        checked, spec["_checked"] = spec["_checked"], now
        if when in {"appears", "disappears"}:
            shown = _shows(window, spec["text"])
            hit = shown if when == "appears" else not shown
            was, spec["_was"] = spec["_was"], hit
            if hit and was is not True:  # once each time it becomes true
                self._fire(spec, f"{spec['text']!r} {'is on screen' if when == 'appears' else 'has gone'} "
                                 f"in {spec['app']}")
        elif when == "title":
            title = window.title
            hit = _norm(spec["text"]) in _norm(title) if spec["text"] else title != spec["title"]
            was, spec["_was"] = spec["_was"], hit
            if hit and was is not True:
                spec["title"] = title
                self._fire(spec, f"{spec['app']}: {title}")
        elif when == "changes":
            since = max(spec["created"] + 0.5, spec["_fired"])
            if self.eyes.last_change(pid, window.box) > since:
                self._fire(spec, f"{spec['app']} changed: {window.title}")
        elif when == "still":
            quiet_for = now - max(self.eyes.last_change(pid, window.box), spec["created"], spec["_fired"])
            if quiet_for >= float(spec["text"] or 3):
                self._fire(spec, f"{spec['app']} has stopped changing")

    LOOKS = 900  # pictures judged for one watch: each is a small request to Haiku. The first 600 at full pace (about ten minutes of a camera), the rest spread out
    one_look = threading.Lock()
    glance: Glance | None = None  # started with the first watch that needs it

    def _look(self, spec: dict[str, Any], window, now: float) -> None:
        """Judge a new picture of the window, once it has come to rest, or once a second while it moves."""
        spec["_box"], moved = window.box, self.eyes.last_frame(window.box)
        pace = 1.0 if spec["_looks"] < self.LOOKS * 2 // 3 else max(1.0, (spec["until"] - now) / max(1, self.LOOKS - spec["_looks"]))
        rested = now - moved >= 0.5  # (the newest picture can lag a little behind the change it was woken for: at rest it is looked at once more)
        if spec.get("_judging") or now < spec.get("_again", 0.0) \
                or "_hit" not in spec and (spec["_looked"] and moved <= spec["_looked"] and (spec.get("_sure") == moved or not rested) or (now - moved < 0.15 or pace > 1.0) and now - spec["_looked"] < pace):
            return
        if _lies_over(D.target(), window):  # what you do in there meanwhile is not sent, and nothing is pressed in it
            spec.pop("_hit", None)
            return
        if spec["_looks"] > self.LOOKS:
            self._finish(spec, f"I have stopped {describe_watch(spec)}: that is long enough.")
            return
        if "_hit" not in spec:  # judged on a thread of its own: the other watches go on meanwhile
            self.glance, spec["_looked"], spec["_judging"] = self.glance or Glance(), now, True
            spec["_sure"] = moved if rested else None

            def judge_it() -> None:
                hit = None
                try:
                    if picture := window_picture(window.box):
                        began = time.monotonic()
                        with self.one_look:
                            hit = self.glance.holds(picture, spec["text"])
                        self.log(f"  looked · {spec['text'][:60]!r}: {self.glance.said[:90] if hit is not None else 'no answer'} ({time.monotonic() - began:.1f} s)")
                except Exception as exc:
                    spec["_error"] = str(exc)
                spec["_hit"], spec["_judging"] = hit, False
                self.wake.set()
            threading.Thread(target=judge_it, daemon=True).start()
            return
        hit = spec.pop("_hit")
        if hit is None:  # no picture or no answer: again, but not at once each time
            spec["_none"] = spec.get("_none", 0) + 1
            spec["_looked"], spec["_again"] = min(spec["_looked"], moved - 0.001), now + min(30.0, 0.5 * 2 ** spec["_none"])
            if spec["_none"] == 6:
                self._finish(spec, f"I cannot see the {spec['app']} window now, so I have stopped {describe_watch(spec)}.")
            return
        spec["_none"], spec["_looks"] = 0, spec["_looks"] + 1
        was, spec["_was"] = spec["_was"], hit
        if hit and was is not True:
            self._fire(spec, spec["text"])

    def _fire(self, spec: dict[str, Any], detail: str) -> None:
        spec["_fired"] = time.time()
        steps, asks = [c for c in spec["then"] if not _ASK_THEN.match(c)], [_ASK_THEN.sub("", c, count=1) for c in spec["then"] if _ASK_THEN.match(c)]
        picture = screen_picture() if asks and spec["when"] == "looks" else None  # now: hands do not stay. (Haiku fetched one first, and that took 2 s of 8)
        if spec["say"] or not spec["then"]:  # (what it does then can be seen)
            self.notify(spec["say"] or detail)
        if steps:
            with INPUT_LOCK:
                result = act(steps)
            if not result.get("ok"):
                why = result.get("reason") or result.get("error") or "it failed"
                self.notify(f"I did not {' → '.join(result.get('remaining') or steps)}: {why}")
        for request in asks:
            if not ASKS:  # (typed in Terminal: nobody there who could be asked)
                self.notify(f"{detail}. To do now: {request}")
            else:
                ASKS[-1](request, WithPicture.of(f"(You were watching for this, and it has just happened: {detail}. Do this now. " + (
                    "With this comes a picture of the whole screen at that moment: what you must see for it is there, and the places for act's pen commands, like at 340,120, are pixels of it. No screenshot is needed"
                    + (f", unless this is about what came up by what was done since: {' → '.join(steps)}" if steps else "") + ".)"
                    if picture else "What you must see for it: act with steps [] and picture=true, or screenshot.)"), picture))
        if not spec["repeat"]:
            self._finish(spec)


def mac_notification(text: str) -> None:
    """A macOS notification, for when Terminal is out of sight."""
    quoted = text.replace("\\", "\\\\").replace('"', '\\"')
    threading.Thread(target=subprocess.run, kwargs={
        "args": ["osascript", "-e", f'display notification "{quoted}" with title "blackbird"'],
        "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}, daemon=True).start()


def serve() -> None:
    import anyio
    from mcp.server.mcpserver import MCPServer
    from localdive.perception.screen import downscale, png_base64

    server = MCPServer(
        "blackbird", log_level="WARNING",
        instructions="Fast Mac control: act runs a whole plan of commands without screenshots; "
                     "look lists the front window's controls and visible text.")
    desk = threading.Lock()  # one mouse, one keyboard

    def warm() -> None:
        with desk:
            try:
                D.runtime.get_actuator(), D.reader, D.target()  # (not D.actuator: that takes the keyboard from the window)
            except RuntimeError:
                pass  # load them on the first request
        prepare_browsers()
    threading.Thread(target=warm, daemon=True).start()

    def locked(fn, *args):
        with desk, swept():
            return fn(*args)

    def shoot(max_side: int, icons: bool = False):
        D.focus_target()
        t0 = time.monotonic()
        live = live_shot(max_side)  # the screen watcher's newest frame: no capture needed
        if live is not None:
            image, factor, origin, scale = live
            D.last_shot, SHOT_AT["at"] = (factor, origin, scale), time.time()
            if icons:
                number_icons(image, factor, origin, scale)
            buffer = io.BytesIO()
            image.save(buffer, "JPEG", quality=85)
            data, mime = base64.b64encode(buffer.getvalue()).decode(), "image/jpeg"
        else:
            shot = D.runtime.screen.capture(None)
            image, factor = downscale(shot.image, max_side)
            D.last_shot, SHOT_AT["at"] = (factor, shot.origin, shot.scale), time.time()
            if icons:
                number_icons(image, factor, shot.origin, shot.scale)
            data, mime = png_base64(image), "image/png"
        return image, data, mime, round((time.monotonic() - t0) * 1000), live is not None

    global ALONG
    try:
        ALONG = Along(Path(os.environ["BLACKBIRD_ALONG"]), lambda plan: locked(act, plan)) if os.environ.get("BLACKBIRD_ALONG") else None
    except OSError:
        ALONG = None  # then a plan is done when it is whole

    @server.tool(name="act", structured_output=False)
    async def act_tool(
        steps: Annotated[list[str], Field(description=ACT_GRAMMAR)],
        confirmed: Annotated[bool, Field(
            description="True when the person has asked for what these steps send, delete or run, or said yes to it. For what costs money: only after their yes to the price.")] = False,
        look: Annotated[bool, Field(
            description="Also return the front window's controls when done.")] = False,
        last: Annotated[bool, Field(
            description="True when these steps finish the request and nothing is left to read or say: "
                        "your turn ends here. When everything is done already: steps [] with last=true, never a step "
                        "a second time.")] = False,
        picture: Annotated[bool, Field(
            description="Also return a picture of the screen when done: for games, drawings and images, where words are not enough. Saves a call of screenshot.")] = False,
        ctx: Context = None,
    ) -> str | list[TextContent | ImageContent]:
        """Do a whole plan on the Mac in one call, fast. Returns what is in front afterwards."""
        begun = ALONG.taken_up(call_id(ctx)) if ALONG is not None else None
        if begun is None and await anyio.to_thread.run_sync(held_back):
            return json.dumps({"ok": False, "stopped": True, "done": 0, "error": "The person went on speaking: nothing was "
                               "done. Do nothing; the whole request comes next."})
        if begun is not None:
            begun.finish(steps, confirmed, look, last and not picture)
            await anyio.to_thread.run_sync(begun.over.wait)
            result = begun.result or {"ok": False, "done": 0, "error": "it could not be done"}
        else:
            result = await anyio.to_thread.run_sync(locked, act, steps, confirmed, look, last and not picture)
        if "stopped" not in str(result.get("error", "")) and (words := said_meanwhile(HOLD_FILE)):
            result["the_person_says"] = words  # (the turn goes on: it is about the next steps)
            result.pop("turn_over", None)
        lost = not result.get("ok") and re.search(r"could not find|is not on screen|no longer on screen|there (?:is no|are \d+) button", str(result.get("error", "")))
        if lost and "controls" not in result:  # what cannot be found by its name can be seen: a turn less
            result["controls"] = await anyio.to_thread.run_sync(locked, look_text)
        picture, icons = picture or bool(lost), bool(lost) or not steps
        said = json.dumps(result, ensure_ascii=False)
        if not picture or result.get("turn_over") or result.get("needs_ok") or "stopped" in str(result.get("error", "")):
            return said

        def take():
            time.sleep(0.2)  # what moves comes to rest
            return shoot(1024, icons)  # the size of every picture, and of the places the pen tells (2026-12-24: 896 here, and a clock's hands began beside it)
        image, data, mime, _, _ = await anyio.to_thread.run_sync(locked, take)
        return [TextContent(type="text", text=said), TextContent(type="text", text=f"The screen now, {image.width}x{image.height} (click at X,Y uses these pixels{'; controls without a name have their #number beside them' if icons else ''}):"),
                ImageContent(type="image", data=data, mimeType=mime)]

    @server.tool(name="blender", description=BLENDER_DOC)
    async def blender_tool(
        steps: Annotated[str, Field(description="The steps, one line each.", min_length=1)],
        last: Annotated[bool, Field(description="True when these steps finish the request, as they nearly always do: your turn ends there. Do not look at the result yourself.")] = False,
    ) -> dict[str, Any]:
        if await anyio.to_thread.run_sync(held_back):
            return {"ok": False, "stopped": True, "done": 0, "error": "The person went on speaking: nothing was "
                    "done. Do nothing; the whole request comes next."}

        def draw() -> dict[str, Any]:
            try:
                lines = json.loads(steps) if steps.lstrip().startswith("[") else steps.splitlines()
                lines = [line for line in lines if str(line).strip()]
            except ValueError:
                lines = steps.splitlines()
            if lines and all(re.match(r"\s*(?:sketch|pen)\s", str(line), re.I) for line in lines):
                return act([str(line).strip() for line in lines])  # meant for the page or the screen (2026-12-24: a clock for Excalidraw)
            try:
                result = BUILD.build(steps)
            except (OSError, ValueError, LookupError, RuntimeError, subprocess.SubprocessError) as exc:
                return {"ok": False, "done": 0, "error": f"Blender: {exc}"}
            if result.get("left"):  # or Opus would begin again, and take the screen back from the person (2026-12-22)
                result["turn_over"] = TURN_LEFT
            elif last and result.get("ok"):
                result["turn_over"] = TURN_OVER
                result.pop("objects", None)
            return result
        return await anyio.to_thread.run_sync(locked, draw)

    @server.tool()
    async def look() -> str:
        """List the front window's controls and visible text: #id role "name" = value. Click them by #id."""
        return await anyio.to_thread.run_sync(locked, look_text)

    past: dict[str, Any] = {"of": None, "past": None}

    @server.tool(structured_output=False)
    async def recall(
        words: Annotated[str, Field(description="What it is about, in a few words: \"tent\". Empty: everything of that time.")] = "",
        when: Annotated[str, Field(description="\"yesterday\", \"last week\", \"Monday\", \"3 days ago\", \"23 December\". Empty: any time.")] = "",
    ) -> str:
        """Search what this person asked you before, on any day, and what came of it: pages with their addresses, files, answers. Only for what the two of you did, and only when it is not in this
        conversation already. Not for the web, mail or chats."""
        def search() -> str:
            if not WINDOW.settings()["memory"]:
                return "They have switched the memory off: you cannot know what was before. Say so."
            path = LIVE_DIR / "history.jsonl"
            try:
                now = (path.stat().st_size, path.stat().st_mtime)
            except OSError:
                now = None
            if past["past"] is None or past["of"] != now:
                past.update(of=now, past=WINDOW.MEMORY.Past(WINDOW.MEMORY.History(path).lines(), PIECE))
            return past["past"].tell(words, time.time(), when, asked=True) or "Nothing was asked then, as far as the history goes."
        return await anyio.to_thread.run_sync(search)

    @server.tool(structured_output=False)
    async def remember(
        note: Annotated[str, Field(description="What to keep, as one short sentence in their words, with what \"it\" or \"this\" is spelled out: \"My sister's name is Anna\", \"Always open links in Chrome\", for a page only what it is: \"Recipe for lentil soup\"; for something that stands on it, that itself: \"The gym closes at ten\".")] = "",
        forget: Annotated[str, Field(description="What to drop: the words of that note. \"everything\" only after they said yes to that.")] = "",
        here: Annotated[bool, Field(description="True when it is about the page or file in front: its address is kept with it.")] = False,
    ) -> str:
        """Keep something about this person for every later conversation, or drop it: ONLY when they ask for it themselves ("remember that", "from now on", "don't forget that", "forget that"). To change a note, give both.
        Not for something to do or to be told at a time ("remember to", "remind me"). Say what is kept."""
        def write() -> str:
            if not WINDOW.settings()["memory"]:
                return "Not done: they have switched remembering off in Blackbird's settings. Say so."
            place = {}
            if here and note:
                try:
                    place = WINDOW.MEMORY.clean_place(MAC.place_now())
                except Exception:
                    pass  # (it is kept without)
            notes = WINDOW.MEMORY.Notes(LIVE_DIR / "notes.json")
            notes.also = WINDOW.LEARN.make(LIVE_DIR / "learned.json", WINDOW.MEMORY)
            return notes.for_claude(note, forget, time.time(), place)
        return await anyio.to_thread.run_sync(write)

    @server.tool(structured_output=False)
    async def screenshot() -> list[TextContent | ImageContent]:
        """Picture of the screen, for when images or layout matter. Slower than look. Not after blender: its answer names every step that failed, and the person sees the rest."""
        # always 1024: Haiku took one of 800, and all that was drawn after it at the places the pen tells lay beside the clock (2026-12-24)
        image, data, mime, ms, live = await anyio.to_thread.run_sync(locked, shoot, 1024, True)
        note = {"width": image.width, "height": image.height, "front": front_text(), "ms": ms,
                "from": "screen watcher" if live else "capture",
                "click": "act(['click at X,Y']) with this picture's pixel coordinates"}
        return [TextContent(type="text", text=json.dumps(note)),
                ImageContent(type="image", data=data, mimeType=mime)]

    @server.tool(name="watch")
    async def watch_tool(
        when: Annotated[str, Field(description="What to wait for: " + "; ".join(
            f"{k}: {v}" for k, v in WATCH_KINDS.items()))] = "",
        text: Annotated[str, Field(description="The words (appears, disappears, title) or "
                                               "seconds (still).")] = "",
        then: Annotated[list[str] | None, Field(description="act commands to run when it happens, e.g. ['click Skip']. What needs you to look or think at that moment: "
                                                            "'ask <request>', e.g. ['click Take photo', 'ask draw the winning move big on the screen']. "
                                                            "Everything they want at that moment goes in here, nothing of it is done now: \"and also draw the winning move\" is such a step, for nobody has won yet. "
                                                            "Empty: only tell the person.")] = None,
        say: Annotated[str, Field(description="What to tell the person when it happens, in one to three words (\"Download done\").")] = "",
        repeat: Annotated[bool, Field(description="Keep watching after it happens: only when they say every time, whenever, always (e.g. skip every ad). \"If Luke wins, take a photo\" is once.")] = False,
        minutes: Annotated[float, Field(description="Give up after this long.", ge=1, le=480)] = 60,
        cancel: Annotated[str, Field(description="'all' or a watch id: stop watching instead. "
                                                 "'list': show what is being watched.")] = "",
    ) -> dict[str, Any]:
        """Watch the screen in the background and tell the person (and optionally act) when something
        happens: "tell me when …", "when X shows up do Y", "skip the ads". The window watched is the
        one in front now. Returns at once; blackbird checks while the person does other things."""
        if cancel == "list":
            return {"ok": True, "watching": [f"{w['id']}: {describe_watch(w)}" for w in list_watches()]}
        if cancel:
            return {"ok": True, "cancelled": cancel_watches(cancel)}
        return await anyio.to_thread.run_sync(locked, add_watch, when, text, then, say, repeat, minutes)

    server.run()


# ---------------------------------------------------------------- Haiku over Claude Code


def same_words(a: str, b: str) -> bool:
    """The same request, whatever its capitals and punctuation (the recognizer still changes those)."""
    return re.findall(r"\w+", a.lower()) == re.findall(r"\w+", b.lower())


def said_file(hold: Path) -> Path:
    return hold.with_name(hold.name + "-said")


def said_meanwhile(hold: Path) -> str:
    """What you said to a request that goes on ("faster"), once: read and gone."""
    try:
        text = said_file(hold).read_text()
        said_file(hold).unlink()
        return text
    except OSError:
        return ""


def steps_written(raw: str) -> tuple[list[str], bool, bool]:
    """Of act's input, as far as Claude has written it: the steps that are whole, whether another one is begun, and whether that was all."""
    m = re.match(r'\s*\{\s*(?:"\w+"\s*:\s*(?:true|false)\s*,\s*)*"steps"\s*:\s*\[', raw)
    steps: list[str] = []
    if m is None:
        return steps, False, False
    at = m.end()
    while True:
        gap = re.compile(r"[\s,]*").match(raw, at)
        at = gap.end()
        if at >= len(raw):
            return steps, "," in gap[0], False
        if raw[at] == "]":
            return steps, False, True
        if raw[at] != '"':
            return [], False, False
        try:
            text, at = json.decoder.scanstring(raw, at + 1, False)
        except ValueError:
            return steps, True, False
        steps.append(text)


def call_id(ctx: Any) -> str:
    """Claude Code's own number for this call: the same one that stands in its events."""
    try:
        return str((ctx.request_context.meta or {}).get("claudecode/toolUseId") or "")
    except (AttributeError, ValueError):
        return ""


class Along:
    """In the tool server: takes the steps of an act while Claude writes them, from the blackbird that reads along (Haiku.along), and
    has them done. The call itself comes later, with the same number, and only fetches how it went. A call that is here first is done
    as ever, and what is said of its steps afterwards is ignored: nothing is done twice."""

    def __init__(self, path: Path, run: Callable[[Plan], dict[str, Any]]) -> None:
        self.run, self.path = run, path
        self.lock = threading.Lock()
        self.plans: dict[str, Plan] = {}
        self.called: deque[str] = deque(maxlen=50)
        path.parent.mkdir(exist_ok=True)
        path.unlink(missing_ok=True)
        self.server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.server.bind(str(path))
        path.chmod(0o600)
        self.server.listen(2)
        threading.Thread(target=self._listen, daemon=True).start()

    def _listen(self) -> None:
        while True:
            try:
                conn, _ = self.server.accept()
            except OSError:
                return
            with conn, conn.makefile("r", encoding="utf-8") as lines:
                try:
                    for line in lines:
                        self.take(json.loads(line))
                except (OSError, ValueError, KeyError, TypeError):
                    pass
            with self.lock:  # nobody is there any more to say how it goes on
                for plan in self.plans.values():
                    plan.drop()

    def take(self, told: dict[str, Any]) -> None:
        number = str(told["id"])
        with self.lock:
            plan = self.plans.get(number)
            if "drop" in told:
                if plan is not None:
                    plan.again = bool(told["drop"] == "again")
                    plan.drop()
                    del self.plans[number]  # its call never comes. (Any other plan stays until its call fetches how it went)
                return
            if not number or number in self.called:
                return
            new = plan is None
            if plan is None:
                plan = self.plans[number] = Plan(float(told.get("since") or 0.0))
            plan.grow([str(step) for step in told["steps"]], bool(told.get("more")), bool(told.get("closed")))
        if new:
            threading.Thread(target=self._do, args=(number, plan), daemon=True).start()

    def _do(self, number: str, plan: Plan) -> None:
        try:
            plan.result = self.run(plan)
        except Stopped:
            plan.result = {"ok": False, "stopped": True, "done": len(plan.did), "error": "Stopped: the person said stop. Do nothing more until they ask."}
        except Exception as exc:
            plan.result = {"ok": False, "done": len(plan.did), "error": str(exc)}
        if plan.again and plan.said is None:
            BEGUN.update(steps=list(plan.did), at=time.monotonic())
        plan.over.set()

    def taken_up(self, number: str) -> Plan | None:
        """The call with this number is here: its plan, if it is being done already."""
        with self.lock:
            if number:
                self.called.append(number)
            return self.plans.pop(number, None)


ALONG: Along | None = None


def held_back() -> bool:
    """Was this turn a head start (Haiku.prefetch) that should not act? Waits while blackbird is still
    making sure you finished your sentence; True when you went on speaking."""
    end, mine = time.monotonic() + 3.0, None
    while time.monotonic() < end:
        try:
            state = HOLD_FILE.read_text()
        except OSError:
            return False
        mine = mine or state
        if state == "drop" or state != mine:  # (another number: you went on, and that is waited for now)
            return True
        time.sleep(0.01)
    return True


def _short(value: Any) -> str:
    if isinstance(value, list):
        return " → ".join(map(str, value))
    return str(value)


_TO_BE_DONE = re.compile(r"(?:(?:now|then|and|also|please|can you|could you) )*(?:add|make|put|draw|write|open|close|show|set|turn|change|create|move|give|remove|delete|erase|start|play|select|underline|send|type|go|switch|label|sign)\b", re.I)


class WithPicture(str):
    """A request that carries a picture of the screen; also when something is put before or after its words."""
    picture: str | None = None
    at = 0.0  # when it was taken

    @classmethod
    def of(cls, text: str, picture: str | None, at: float | None = None) -> "WithPicture":
        new = cls(text)
        new.picture, new.at = picture, time.time() if at is None else at
        return new

    def __add__(self, other: str) -> "WithPicture":
        return self.of(str(self) + str(other), self.picture, self.at)

    def __radd__(self, other: str) -> "WithPicture":
        return self.of(str(other) + str(self), self.picture, self.at)


# "put a label above his head": where that is can only be seen (2026-12-24: "Luke" was written at the edge of the screen)
_ON_SOMEBODY = re.compile(r"\b(?:his|her|their|my|your|the|each|every|\w+'s) (?:\w+ )?(?:heads?|faces?|eyes?|nose|mouth|hat|cap|hair|shoulders?|shirt|hands?)\b|\bthis is (?!the |a |an |it\b|how |what |why )\w+\b|"
                          r"\b(?:everyone|everybody|each (?:person|one)|the (?:guy|man|woman|person|people|girl|boy|dog|cat))\b", re.I)
_MARKING = re.compile(r"\b(?:labels?|name ?tags?|circle|point(?:er)? (?:at|to)|arrow|draw|sketch|crown|hat)\b", re.I)
_MAYBE_MARKING = re.compile(r"\b(?:names?|mark|highlight|write|put)\b.*\b(?:(?:above|over|under|below|next to|beside|around) (?:his|her|their|my|the (?:\w+ )?(?:man|woman|guy|person|girl|boy|dog|cat)|"
                            r"(?:every|each) (?:\w+)|everyone|everybody|(?!it's|that's|what's|let's)\w+'s)|"
                            r"on(?: top of)? (?:(?:him|her|them)(?=\W*$)|(?:the|every|each) (?:\w+ )?(?:man|woman|guy|person|girl|boy|dog|cat)|everyone|everybody|"  # ("on my shopping list" is nobody)
                            r"(?:his|her|their|my|\w+'s) (?:\w+ ){0,2}(?:heads?|faces?|eyes?|nose|mouth|hat|cap|hair|shoulders?|shirt|hands?)))\b", re.I)


def writes_here(request: str) -> str | None:
    """The name of the text that what they ask for goes into ("" without a name): the one the keyboard is in. None: they mean another place."""
    window = D.target()
    if window is None or window.app.lower() == "terminal" or re.search(r"\bon(?:to)? (?:the |my |this )?screen\b", request, re.I) or any(named_places(request)):
        return None
    if re.search(r"\b(?:e-?mail|mail|message|letter|text|note)s? (?:to|for) \w", request, re.I) and not _MAIL.search(f"{window.app} {window.title}"):
        return None
    return MAC.writing_place(window.pid)


def needs_seeing(request: str) -> bool:
    """Is this about marking somebody who is in the picture? "Write an email to everyone" is not."""
    if request.startswith(PIECE) or not _ON_SOMEBODY.search(request) and not _MAYBE_MARKING.search(request):
        return False
    return bool(_MARKING.search(request) or _MAYBE_MARKING.search(request)) or LAST["pen"] and time.monotonic() - LAST["at"] < 60 and len(request.split()) <= 12


_PRESSES = re.compile(r"\b(?:click|tap|press|hit|select|choose|open|show|find|play|turn|switch|toggle|close|like|use|push|touch)\b", re.I)


def needs_an_eye(request: str) -> bool:
    """Do they mean a control that says nothing about itself? Then a picture with the numbers of the nameless ones goes along (a turn less)."""
    known = known_look()
    if request.startswith(PIECE) or not known or not nameless(known) and sum(role in CONTROL_ROLES for role, _, _ in known.values()) >= 4:
        return False
    if re.search(r"\b(?:icons?|symbols?|logos?)\b", request, re.I) or any(icon_called(piece) is not None for piece in re.split(r"\b(?:click|tap|press|hit|open|push)(?: on)?\b|\band\b|,", request) if piece.strip()):
        return True
    mute, all_of_them = len(nameless(known)), sum(role in CONTROL_ROLES and role != "textbox" for role, _, _ in known.values())
    mostly = mute >= 4 and mute * 2 >= all_of_them  # a window full of icons: nearly everything in it can only be seen
    if not mostly and not _PRESSES.search(request) or len(request.split()) > 14:
        return False
    want = set(plain_words(re.sub(_PRESSES, " ", request))) - _NO_NAME - {"it", "that", "this", "there", "please", "now", "my", "me", "one"}
    told = set(plain_words(" ".join(name for _, name, _ in known.values())))
    return (bool(want) or mostly) and not want & told


def picture_type(picture: str) -> str:
    return "image/webp" if picture.startswith("UklGR") else "image/jpeg"


def screen_picture(max_side: int = 1024, icons: bool = False) -> str | None:
    """The whole screen in base64 as WebP (5 ms to make, a third of the size of a JPEG, and Claude reads small text in it as well, 279 of 288 words. Every 10 KB cost 0.15 s over a slow line, measured 2026-12-24), in the size whose places the pen understands."""
    if (live := live_shot(max_side)) is None:
        return None
    try:
        (LIVE_DIR / "sent-shot.json").write_text(json.dumps({"at": time.time(), "shot": live[1:]}))  # act counts places in the newest picture Haiku has
    except OSError:
        return None
    if icons:
        number_icons(*live)
    buffer = io.BytesIO()
    live[0].save(buffer, "WEBP", quality=60, method=2)
    return base64.b64encode(buffer.getvalue()).decode()


SHOT_AT = {"at": 0.0}  # when the server's own last screenshot was taken


def take_sent_picture() -> None:
    """The picture that came with the request is newer than the last screenshot: places are counted in it."""
    try:
        sent = json.loads((LIVE_DIR / "sent-shot.json").read_text())
        if sent["at"] > SHOT_AT["at"] and time.time() - sent["at"] < 600:  # (yesterday's may be of another screen)
            factor, origin, scale = sent["shot"]
            D.last_shot, SHOT_AT["at"] = (float(factor), (int(origin[0]), int(origin[1])), float(scale)), sent["at"]
    except (OSError, ValueError, KeyError, TypeError):
        pass


def reachable() -> bool:
    """Is there a way to Claude? Known in 10 to 60 ms, after 1.6 s at the most."""
    there, over = [], threading.Event()  # over: it is there, or nothing is left to try

    def reach(address: tuple[str, int], left: list[Any]) -> None:
        try:
            socket.create_connection(address, 1.5).close()
            there.append(True)
        except OSError:
            pass
        left.pop()
        if there or not left:
            over.set()

    def look() -> None:  # (looking up the name can hang for many seconds, whatever the limit says)
        try:
            found = {a[4][:2] for a in socket.getaddrinfo("api.anthropic.com", 443, type=socket.SOCK_STREAM)}
        except OSError:
            found = set()
        left = list(found)
        for address in found:  # all at once: 2026-12-24, IPv6 led nowhere, and one after the other that was "no internet connection"
            threading.Thread(target=reach, args=(address, left), daemon=True).start()
        if not found:
            over.set()
    threading.Thread(target=look, daemon=True).start()
    over.wait(1.6)
    return bool(there)


NO_NET = "Claude cannot be reached: there is no internet connection."
_LIMIT_SAID = re.compile(r"\b(?:hit|reached|exceeded)\b.{0,40}\blimit\b|\blimit (?:is )?reached\b", re.I | re.S)


class Away:
    """Claude cannot be had: no internet, or your plan's limit is reached. Said at once from then on, instead of asking Claude for every sentence
    and waiting: in real use that was 9 to 24 s each without internet, and 37 times the same answer in 20 minutes (2026-12-29)."""

    AGAIN = 300.0  # at the limit it is asked so often whether it goes again (you may have bought more, or the plan is another one)

    def __init__(self) -> None:
        self.why, self.over, self.ask_at = "", 0.0, 0.0  # over: when the limit ends (the time of day), as far as it was said

    def begins(self, why: str) -> None:
        self.why, self.over = why, self.ends(why) or time.time() + 86400.0
        self.ask_at = time.time() + self.AGAIN

    @staticmethod
    def ends(why: str) -> float | None:
        """ "until 5:30 PM" -> when that is. None: another day, or no time was said."""
        m = re.search(r"until (\d{1,2})(?::(\d\d))? ([AP])M\.$", why)
        if not m:
            return None
        now = time.localtime()
        at = time.mktime((now.tm_year, now.tm_mon, now.tm_mday, int(m[1]) % 12 + 12 * (m[3] == "P"), int(m[2] or 0), 0, 0, 0, -1))
        return at if at > time.time() - 60 else at + 86400.0

    def now(self) -> str:
        """Why Claude need not be asked; "" when it may be there again."""
        if self.why == NO_NET:
            if reachable():
                self.why = ""
        elif self.why and (time.time() >= self.over or time.time() >= self.ask_at or time.time() < self.ask_at - self.AGAIN):
            self.why = ""
        return self.why


def limit_reached(said: str) -> str:
    """ "You've hit your session limit · resets 5:30pm (Europe/Berlin)" -> what is told to you; "" when it is no such thing."""
    if not _LIMIT_SAID.search(said):
        return ""
    m = re.search(r"\bresets? (?:at |on )?((?:[A-Z][a-z]{2,8}\.? ?(?:\d{1,2})?,? (?:at )?)?)(\d{1,2})(:\d\d)? ?([ap])\.?m\b", said)
    return "Claude's limit is reached" + (f" until {m[1]}{m[2]}{(m[3] or '').replace(':00', '')} {m[4].upper()}M" if m else "") + "."


def why_silent(retry: str = "") -> str:
    """Why does Claude not answer? retry: what Claude Code said when it tried again by itself."""
    if not reachable():
        return NO_NET
    return "Claude is not answering: it is too busy at the moment." if retry in ("429", "503", "529", "busy", "overloaded", "rate_limit") else "Claude is not answering."


class Haiku:
    """A warm Claude Code session (your own sign-in, unmodified binary) fed over stream-json."""

    # Claude normally starts answering 0.6-1.3 s after a request. Now and then the connection hangs
    # (2026-12-21 23:05: 99 s; 12-22 10:43: for good; 12-22 11:58: 19 s for a warm-up, measured
    # outside blackbird), and everything you said waited behind it. So a request with no sign of an
    # answer is sent again over a new connection, once more, then given up.
    # 2026-12-24: 400 answers in warm sessions began within 2.75 s, half of them within 1.1 s, and 6 did not in 6 s or more.
    # 2026-12-31: 5 of 40 requests in a day met such a silence, and Claude's first step came after 7.7 to 17 s instead of 1.3: the old session was given up
    # after 3.2 s, and everything hung on the new one. Now both are asked, and whichever answers first goes on. On a good line 119 answers of Sonnet began
    # within 1.3 s, 9 in 10 within 1.0 s. (One that is always open would be 0.4 s quicker still, for 200 MB: not worth it on a Mac with 16 GB.)
    SPARE = 1.2        # seconds without the start of an answer, after which another session is opened
    RACE = 1.7         # ... and after which it is asked as well
    FIRST_LATER = 1.1  # so much later both for the first request of a session, which starts slower
    BOTH = 6.0         # seconds both may stay silent
    START = 3.2        # seconds without the start of an answer, when no other is asked
    FIRST_START = 8.0  # ... for the first request of a session, which starts slower
    SILENT = 8.0       # seconds without a word in the middle of an answer
    TOOL = 120.0       # seconds one tool call may take
    TRIES = 3          # then it is given up
    silent_at = -1e9   # when it last was, with no answer since: then the next request is not waited for as long
    MODEL, NAME, TAG = "claude-haiku-5-5", "Haiku", ""
    STAND_IN = False   # another session takes over when this one fails: say nothing, only trace["gave_up"]
    STEPS_DOWN = False  # ... only when this model may not be used now (your plan's limit, too busy)

    def __init__(self) -> None:
        self.proc: subprocess.Popen | None = None
        self.events: "queue.Queue[tuple[float, dict | None]]" = queue.Queue()
        self.lock = threading.Lock()  # held for a whole turn
        self.write_lock = threading.Lock()  # stdin is also written by interrupt()
        self.interrupted = False
        self.stopped_at = 0.0
        self.acted = False    # this turn has done its action; Haiku is writing its reply
        self.stalled = False  # no sign of an answer for 2 s: known commands need not wait
        self.warming = False  # the turn running is only a warm-up
        self.fresh = True     # nothing has been answered in this session yet
        self.owed = 0         # interrupted turns whose end has not been read yet
        self.early: dict[str, Any] | None = None  # a request sent ahead (prefetch)
        self.early_lock = threading.Lock()
        self.past: deque[str] = deque(maxlen=6)  # what the last requests did, for a new session
        self.trace: dict[str, Any] = {}  # the last turn's
        self.ended_early = False  # the last turn ended with its act (END_TURN)
        self.last_asked = 0.0  # when you last asked it something (not a warm-up)
        self.last_primed = 0.0
        self.running: dict[str, Any] | None = None  # the trace of the turn it is in
        self.spare: tuple[subprocess.Popen, queue.Queue] | None = None  # another session, while this one is silent

    # Measured 2026-12-19 (58 Haiku turns): a tool turn is two model calls of ~0.8 s each; Claude
    # Code adds ~65 ms with your settings, ~16 ms without. Its own system prompt (~4k tokens), your
    # settings, hooks, plugins, CLAUDE.md and memory files are not needed here, and are not sent.
    QUIET = {"ENABLE_TOOL_SEARCH": "false", "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
             "CLAUDE_CODE_DISABLE_CLAUDE_MDS": "1", "CLAUDE_CODE_DISABLE_ENVIRONMENT_INFO": "1",
             "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1", "DISABLE_TELEMETRY": "1",
             "DISABLE_ERROR_REPORTING": "1", "DISABLE_AUTOUPDATER": "1",
             "CLAUDE_CODE_DISABLE_FEEDBACK_SURVEY": "1", "CLAUDE_CODE_DISABLE_FILE_CHECKPOINTING": "1",
             "CLAUDE_CODE_DISABLE_TERMINAL_TITLE": "1",
             # tool inputs arrive as they are written, not in one piece at the end: Blender draws along
             "CLAUDE_CODE_ENABLE_FINE_GRAINED_TOOL_STREAMING": "1"}
    INHERITED = ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_EFFORT", "AI_AGENT")  # from a Claude session

    # act's result says the request is done: end the turn there instead of letting Haiku write a
    # closing line (0.7-1 s each, measured 2026-12-22). Claude Code runs this after each act. Haiku reads
    # the reason just before your next request, as "hook stopped continuation: <reason>": with "done"
    # there it took that for a stop and answered "I've stopped here" to the next request.
    FINISHED = ("this request is complete, as planned. Nobody said stop. What the person asks next is a new "
                "request: carry it out in full.")
    LEFT_HALF = ("the person went to another app in the middle of it, so the rest is not built yet. When they ask to go "
                 "on, do the steps that are left. Anything else they ask is a new request: carry it out in full.")
    END_TURN = json.dumps({"hooks": {"PostToolUse": [{"matcher": "mcp__blackbird__(act|blender)", "hooks": [{
        "type": "command", "command": "case \"$(cat)\" in *" + TURN_OVER
        + "*) echo '{\"continue\":false,\"stopReason\":\"" + FINISHED + "\"}';; *" + TURN_LEFT
        + "*) echo '{\"continue\":false,\"stopReason\":\"" + LEFT_HALF + "\"}';; esac"}]}]}})

    PAUSED = "Paused, because you went to another app. Say \"go on\" when you want the rest."

    def left_half(self, trace: dict[str, Any], out) -> None:
        """You went to another app while it was building in Blender: tell you once, and remember it for "go on"."""
        if not trace.get("left"):
            trace["left"], trace["reply"], BLENDER.left_at = True, self.PAUSED, time.monotonic()
            out(f"  ⏸ {self.PAUSED}")

    NOT_STOPPED = re.compile(r"\b(?:I(?:'ve| have)? stopped|stopped (?:here|before)|stop signal|hook)\b", re.I)

    @property
    def hold(self) -> Path:
        """The file that keeps this session's acts back during a head start (held_back)."""
        return HOLD_FILE

    def tools(self) -> str:
        return MCP_CONFIG

    def start(self) -> None:
        self.proc, self.events = self._another()
        self.owed, self.fresh = 0, True

    def _another(self) -> tuple[subprocess.Popen, queue.Queue]:
        """The session that has been opened meanwhile, or a new one."""
        spare, self.spare = self.spare, None
        return spare if spare is not None and spare[0].poll() is None else self._open()


    renewed = 0.0  # when reconnect last did that

    def reconnect(self) -> bool:
        """A new session in place of one that has not been used for long, or has slept: its line to Anthropic is dead by then, and the first request
        would wait for an answer that never comes. It costs nothing of your plan: nothing is asked. It is told what was before."""
        if not self.lock.acquire(blocking=False):
            return False
        try:
            if self.early is not None or self.owed or not self.alive():
                return False
            old = self.proc
            fresh = self._open()
            self._kill()
            self.proc, self.events = fresh
            self.owed, self.fresh, self.renewed = 0, True, time.monotonic()
            return old is not self.proc
        except OSError:
            return False
        finally:
            self.lock.release()

    def _no_spare(self) -> None:
        spare, self.spare = self.spare, None
        if spare is not None:
            self._close(spare[0])

    opened = 0
    starts = 0  # head starts so far: an act waits for its own only (held_back)

    def _with_along(self) -> tuple[str, Path]:
        """The tools, with the place where they take a plan that is still being written."""
        if not Haiku.opened:
            for left in LIVE_DIR.glob("along-*-*.sock"):  # of a blackbird that broke off
                try:
                    os.kill(int(left.name.split("-")[1]), 0)
                except ProcessLookupError:
                    left.unlink(missing_ok=True)
                except (OSError, ValueError):
                    pass
        Haiku.opened += 1
        path, tools = LIVE_DIR / f"along-{os.getpid()}-{Haiku.opened}.sock", json.loads(self.tools())
        for server in tools["mcpServers"].values():
            server["env"] = {**(server.get("env") or {}), "BLACKBIRD_ALONG": str(path)}
        return json.dumps(tools), path

    def along(self, number: str, **told: Any) -> bool:
        """Tell the tool server of steps Claude is still writing (Along)."""
        proc = self.proc
        path = getattr(proc, "along", None)
        if path is None:
            return False
        try:
            if getattr(proc, "line", None) is None:
                proc.line = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                proc.line.settimeout(0.2)
                proc.line.connect(str(path))
            proc.line.sendall((json.dumps({"id": number, **told}) + "\n").encode())
            return True
        except OSError:
            proc.along = None  # then it is done when it is whole
            return False

    def _open(self) -> tuple[subprocess.Popen, queue.Queue]:
        tools, path = self._with_along()
        env = {k: v for k, v in os.environ.items() if k not in self.INHERITED} | self.QUIET
        events: queue.Queue = queue.Queue()
        proc = subprocess.Popen(
            [os.environ.get("BLACKBIRD_CLAUDE", "claude"), "-p", "--model", self.MODEL, "--effort", "low", "--tools", "",
             "--mcp-config", tools, "--strict-mcp-config", "--allowedTools", "mcp__blackbird",
             "--setting-sources", "", "--settings", self.END_TURN, "--no-session-persistence",
             "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
             "--include-partial-messages", "--system-prompt", SYSTEM],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
            bufsize=1, env=env, cwd=str(Path.home()),
        )
        proc.along, proc.line = path, None
        threading.Thread(target=self._read, args=(proc, events), daemon=True).start()
        return proc, events

    @staticmethod
    def _read(proc: subprocess.Popen, events: queue.Queue) -> None:
        """Every event with the time it came; None when Claude Code has ended."""
        try:
            for line in proc.stdout:
                try:
                    events.put((time.monotonic(), json.loads(line)))
                except ValueError:
                    continue
        except (OSError, ValueError):
            pass
        events.put((time.monotonic(), None))

    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def _send(self, text: str, proc: subprocess.Popen | None = None) -> None:
        proc = proc or self.proc
        picture = getattr(text, "picture", None)
        content: Any = text if picture is None else [{"type": "image", "source": {"type": "base64", "media_type": picture_type(picture), "data": picture}}, {"type": "text", "text": str(text)}]
        with self.write_lock:
            proc.stdin.write(json.dumps({"type": "user", "message": {"role": "user", "content": content}}) + "\n")
            proc.stdin.flush()

    def _end_turn(self) -> bool:
        """Claude Code's interrupt: the turn ends, the session and what it knows stay."""
        proc = self.proc
        if proc is None or proc.poll() is not None:
            return False
        request = {"type": "control_request", "request_id": f"stop-{time.monotonic_ns()}",
                   "request": {"subtype": "interrupt"}}
        try:
            with self.write_lock:
                proc.stdin.write(json.dumps(request) + "\n")
                proc.stdin.flush()
        except (OSError, ValueError):
            return False
        return True

    def _kill(self) -> None:
        proc, self.proc, self.owed = self.proc, None, 0
        self._close(proc)

    @staticmethod
    def _close(proc: subprocess.Popen | None) -> None:
        if proc is not None and getattr(proc, "line", None) is not None:
            proc.line.close()
        if proc is not None and proc.poll() is None:
            proc.kill()
        if getattr(proc, "along", None) is not None:
            proc.along.unlink(missing_ok=True)

    def _drain(self, seconds: float, steps: list[str] | None = None) -> bool:
        """Read to the end of an interrupted turn. steps: collects what it still did."""
        end = time.monotonic() + seconds
        while (left := end - time.monotonic()) > 0:
            try:
                _, event = self.events.get(timeout=left)
            except queue.Empty:
                return False
            if event is None:
                return False
            if event.get("type") == "result":
                return True
            if steps is not None and event.get("type") == "assistant":
                steps += [f"{b['name'].split('__')[-1]} {_short(b['input'].get('steps', ''))}"
                          for b in event["message"]["content"] if b.get("type") == "tool_use"]
        return False

    def _settle(self) -> None:
        """Before a new request: a running session with no old turn left in it, and act not held."""
        while self.owed and self.alive():
            if not self._drain(1.5):
                self._kill()
                break
            self.owed -= 1
        if not self.alive():
            self.start()
        try:
            self.hold.unlink(missing_ok=True)
        except OSError:
            pass

    # a head start: the request goes to Haiku while blackbird still waits to see if you go on speaking

    def prefetch(self, request: str, message: str, still=lambda: True) -> bool:
        """Send a request ahead. act waits (held_back) until ask() takes it up; drop_prefetch() ends
        it unacted. Haiku needs ~0.8 s to its first act, and a sentence is over after 0.9 s of
        silence: this overlaps the two."""
        if not self.lock.acquire(blocking=False):
            if not self.warming:
                return False
            if not self.lock.acquire(timeout=0.7):  # it is being woken (Minds.wake), which is over in a moment, and quicker than to begin cold
                self._end_turn()
                if not self.lock.acquire(timeout=0.5):
                    return False
        try:
            if not self.alive() or self.fresh and not (self.renewed and time.monotonic() - self.renewed > 5):  # (one that has just been started may not be ready)
                return False
            early = self.early
            if early is not None and same_words(early["request"], request) and time.monotonic() - early["t0"] < 5:  # a breath, a click of a key: the same words again
                return True
            # What was sent ahead before and never taken up (the microphone went off, or the sentence was done at once) must go: its answer would
            # pass for the next one's, and from then on every answer came one request late (2026-12-24). It is over at once (15 times: at most
            # 0.02 s, 2026-12-31), so this one still gets its head start; until then it got none, one in eight of the real ones without.
            self.drop_prefetch()
            while self.owed:  # you paused before, and went on: that one is over in a moment. (Until 2026-12-29 there was no second
                if not self._drain(0.8):  # head start then, and whoever thinks while they speak waited 0.8 s longer.)
                    return False
                self.owed -= 1
            with self.early_lock:
                if not still():
                    return False
                self.hold.parent.mkdir(exist_ok=True)
                self.starts += 1
                self.hold.write_text(f"wait {self.starts}")
                self._send(self.recap() + message if self.fresh else message)
                self.early = {"request": request, "message": message, "t0": time.monotonic()}
            return True
        except (OSError, ValueError):
            return False
        finally:
            self.lock.release()

    def drop_prefetch(self) -> None:
        with self.early_lock:
            if self.early is None:
                return
            self.early = None
            try:
                self.hold.write_text("drop")
            except OSError:
                pass
            self._end_turn()
            self.owed += 1

    def has_prefetch(self, request: str) -> bool:
        with self.early_lock:
            return self.early is not None and same_words(self.early["request"], request)

    def recap(self) -> str:
        """What a new session is told first. With the window: where you left off, also before blackbird was started."""
        if BEFORE is not None:
            return BEFORE()
        return "(A new session. What you did before it: " + "; ".join(self.past) + ")\n" if self.past else ""

    def warm(self, prime: bool = False) -> dict[str, Any]:
        """Start Claude Code; prime: also send a tiny request, so your first one finds Anthropic's
        prompt cache written (19:51: the first request took 3.0 s to act; later ones ~0.9 s)."""
        with self.lock:
            if self.proc is None:
                self.start()
        if prime:
            try:
                return self.ask("(blackbird is warming up the connection; nobody is waiting. Reply with just: OK)",
                                out=lambda line: None, warmup=True)
            except Exception:
                pass
        return {}

    def ask(self, text, out=None, warmup: bool = False, request: str = "") -> dict[str, Any]:
        """Send one request and show what Haiku does. Returns where the time went. request: what the
        person said, when text also carries the screen (text may then be a function that builds it,
        called only when no head start on this request is under way)."""
        out = out or (lambda line: print(line, flush=True))
        request = request or text.rsplit("\n", 1)[-1]
        if not warmup:
            BUILD.welcome()
        if self.warming and not warmup:
            self._end_turn()  # you come before a warm-up (10:47: "open Claude desktop" waited 19 s for one)
        with self.lock:
            with self.early_lock:
                early = self.early if self.early and same_words(self.early["request"], request) and time.monotonic() - self.early["t0"] < 8 else None
                if early is not None:
                    self.early = None
                    self.hold.unlink(missing_ok=True)  # you have finished: act may go
            if early is None:
                self.drop_prefetch()
                if callable(text):
                    text = text()
            self.warming, self.interrupted, self.acted, self.stalled = warmup, False, False, False
            try:
                trace = self._turn(text, out, early)
                if self.ended_early and not (warmup or trace["tools"] or trace.get("stopped")) and trace["ok"] \
                        and self.NOT_STOPPED.search(trace["reply"] or ""):
                    out("  ↻ nobody said stop; asking again")
                    took = trace["seconds"]
                    trace = self._turn(f"(Nobody said stop: the turn before had simply finished. Do this now.)\n{request}",
                                       out, None)
                    trace["seconds"] += took
                if not warmup:
                    self.ended_early = trace["over"]
                if trace["over"] and trace["steps"] == ["act that was all"] and not warmup and _TO_BE_DONE.match(bare_command(request)):
                    trace["reply"] = "It is like that already."  # or you would wait for something that never comes (2026-12-24: hands on a clock that had them)
                    out(Said(f"  💬 {trace['reply']}", kind="says", who=self.NAME, text=trace["reply"]))
            finally:
                self.warming = self.acted = self.stalled = False
                self.running = None
                self._no_spare()
            if not warmup:
                self.trace = trace
                answer_times(trace)
                did = " → ".join(trace["steps"]) or trace["reply"] or "nothing"
                if trace.get("left"):
                    did = did[:120] + " (not finished: the person went to another app)"
                self.past.append(f"{request[:120]!r}: {did[:200]}")
            return trace

    def _turn(self, text: str, out, early: dict[str, Any] | None) -> dict[str, Any]:
        trace: dict[str, Any] = {"first_action": None, "tools": 0, "tool_s": 0.0, "act_ms": 0,
                                 "reply": "", "result": {}, "seconds": 0.0, "steps": [],
                                 "reply_start": None, "thinking_s": 0.0, "ok": True, "over": False}
        said_meanwhile(self.hold)  # (an old one is about something else)
        self.running = None if self.warming else trace
        thinking_since: float | None = None
        started: dict[str, float] = {}  # tool_use id -> when Haiku asked for it
        writing, script = "", ""  # a blender call being written: its id, its JSON so far
        acting, plan, told = "", "", ([], False, False)  # an act being written: the same, and what the tool server knows of it
        begun_at = time.time()
        t0 = time.monotonic()
        if not self.warming:
            trace["idle"] = t0 - max(self.last_asked, self.last_primed)
            self.last_asked = t0
        if early is None:
            self._settle()
            self._send(self.recap() + text if self.fresh else text)
        else:
            text = early["message"]
            trace["head_start"] = t0 - early["t0"]
            out(f"  \033[2m           👁 sent with the screen {trace['head_start']:.1f} s ago, as you finished speaking\033[0m")
        trace["sent"] = len(text)
        heard = early["t0"] if early else time.monotonic()  # the last sign of life
        waiting, tries, over_at = True, 0, 0.0  # waiting: for an answer to start
        rival: tuple[subprocess.Popen, queue.Queue] | None = None  # another session that was asked the same
        raced_at = 0.0

        def so_far() -> str:
            """What another session has to know of this turn."""
            already = trace["steps"] + trace.get("begun", [])
            done = f"\n(Already done for this: {'; '.join(already)}. Do only what is left.)" if already else ""
            return done + ("\n" + trace["told"] if trace.get("told") else "")

        def ask_another() -> None:
            """No answer yet: another session gets the same request, and this one goes on waiting for its own."""
            nonlocal rival, raced_at, tries
            tries += 1
            out(f"  ⏳ no answer from Claude for {time.monotonic() - heard:.0f} s; asking a second session as well")
            other = None
            try:
                other = self._another()
                self._send(self.recap() + text + so_far(), other[0])
            except (OSError, ValueError):
                self._close(other and other[0])
                return
            rival, raced_at = other, time.monotonic()

        def no_rival() -> None:
            nonlocal rival
            if rival is not None:
                self._close(rival[0])
                rival = None

        def rival_goes_on() -> None:
            nonlocal rival
            self._kill()
            (self.proc, self.events), rival = rival, None
            self.owed, self.fresh = 0, True

        def next_event(limit: float) -> tuple[float, dict | None]:
            """This session's next event, or that of the other one: whichever begins to answer first goes on, and the other is closed at once, long before
            it could do anything (its act comes a few tenths of a second after the start of its answer)."""
            nonlocal tries
            begins = lambda event: event is not None and event.get("type") in ("stream_event", "assistant", "result")
            end = time.monotonic() + limit
            while rival is not None and not self.interrupted:
                try:
                    got = self.events.get(timeout=0.01)
                    if begins(got[1]):
                        no_rival()
                        tries -= 1
                    if got[1] is not None:
                        return got
                    rival_goes_on()  # this session has ended
                    break
                except queue.Empty:
                    pass
                while rival is not None:
                    try:
                        other = rival[1].get_nowait()
                    except queue.Empty:
                        break
                    if other[1] is None:
                        no_rival()
                    elif begins(other[1]):
                        rival_goes_on()
                        tries -= 1
                        return other
                if time.monotonic() > end:
                    raise queue.Empty
            if self.interrupted:
                no_rival()
            return self.events.get(timeout=max(0.005, end - time.monotonic()))

        def again() -> bool:
            """No answer: ask again over a new connection, twice, then give up. (In the same session it stayed silent in 4 of 5
            cases until 2026-12-24, and that cost another 4 s; a new one answers in about 3.)"""
            nonlocal tries, waiting, heard
            tries += 1
            if tries >= (self.TRIES if time.monotonic() - self.silent_at > 90 else 1):
                return False
            for tool_id in list(started):
                started.pop(tool_id)
            out(f"  ⏳ no answer from Claude for {time.monotonic() - heard:.0f} s; asking again over a new connection" if tries == 1 else "  ⏳ still no answer; trying once more")
            no_rival()
            self._kill()
            self.start()
            self._send(self.recap() + text + so_far())
            trace.pop("begun", None)
            waiting, heard = True, time.monotonic()
            return True

        while True:
            now = time.monotonic()
            if self.interrupted:
                deadline = self.stopped_at + 1.5
            elif over_at:
                deadline = over_at + 0.3
            elif started:
                deadline = heard + self.TOOL
            elif waiting and rival is not None:
                deadline = raced_at + (self.BOTH if now - self.silent_at > 90 else self.BOTH / 4)
            elif waiting:
                deadline = heard + (self.FIRST_START if self.fresh else self.START)
            else:
                deadline = heard + self.SILENT
            self.stalled = waiting and not started and now - heard > 2.0
            late = now - heard - (self.FIRST_LATER if self.fresh else 0.0)
            may_race = waiting and rival is None and not (started or self.interrupted or over_at or self.warming) and self.TRIES > 1 and tries < self.TRIES - 1
            if may_race and self.RACE <= late and now < deadline:
                ask_another()
                continue
            if may_race and self.SPARE <= late and self.spare is None:
                self.spare = self._open()
            try:
                at, event = next_event(max(0.005, min(0.25, deadline - now, (self.SPARE if late < self.SPARE else self.RACE) - late if may_race else 0.25)))
            except queue.Empty:
                if time.monotonic() < deadline:
                    continue
                if self.interrupted:
                    self._kill()
                    trace["stopped"] = True
                    out("  ⏹ stopped")
                    break
                if over_at:  # the hook did not end the turn: end it here
                    self._end_turn()
                    if not self._drain(1.0):
                        self._kill()
                    break
                if again():
                    continue
                self._kill()
                self.start()  # ready for your next request
                if self.STAND_IN:
                    trace["gave_up"] = f"no answer for {now - heard:.0f} s"
                else:
                    out(f"  ✗ {why_silent(trace.get('retry', ''))} ⚡ instant commands still work; try this again in a moment.")
                    trace["silent"], self.silent_at = True, time.monotonic()
                trace["ok"] = False
                break
            if event is None:
                if self.STAND_IN:
                    trace["gave_up"] = "its session ended"
                else:
                    out(f"  {self.NAME} stopped unexpectedly; it will restart on the next request.")
                self._kill()
                trace["ok"] = False
                break
            heard = at
            t = max(0.0, at - t0)
            kind = event.get("type")
            stamp = f"  \033[2m{t:5.1f}s\033[0m  🧠{self.TAG}"
            if kind == "system" and event.get("subtype") == "api_retry" and not event.get("error_status") and not self.interrupted and not reachable():
                self._kill()  # it says so after 0.1 s, then tries for minutes
                trace["ok"], trace["away"] = False, NO_NET
                break
            if (self.STAND_IN or self.STEPS_DOWN and _NOT_NOW.search(f"{event.get('error_status')} {event.get('error')}")) \
                    and kind == "system" and event.get("subtype") == "api_retry" and not self.interrupted:
                self._kill()  # Claude Code would wait and try again, for minutes when the service is busy
                trace["ok"], trace["gave_up"] = False, "Claude is busy"
                break
            if kind == "system" and event.get("subtype") == "api_retry":
                trace["retry"] = str(event.get("error_status") or event.get("error") or "busy")
            if kind == "stream_event":  # partial messages: only for timing
                inner = event.get("event") or {}
                what = inner.get("type")
                waiting, self.silent_at = False, -1e9
                if what == "message_start" and acting:
                    self.along(acting, drop="again")  # the answer broke off: Claude Code asks for it anew
                    acting = ""
                if what == "message_start" and trace["reply_start"] is None:
                    trace["reply_start"] = t
                elif what == "content_block_start":
                    block = inner.get("content_block") or {}
                    thinking_since = t if block.get("type") == "thinking" else None
                    if thinking_since is not None and self.STAND_IN and trace["first_action"] is None and not self.warming:
                        out(f"{stamp} thinking …")  # now and then 2 to 6 s before the first shape
                    writing = block.get("id", "") if str(block.get("name", "")).endswith("__blender") else ""
                    acting = block.get("id", "") if str(block.get("name", "")).endswith("__act") and not self.warming else ""
                    script, plan, told = "", "", ([], False, False)
                elif what == "content_block_delta" and acting and not self.interrupted:
                    plan += (inner.get("delta") or {}).get("partial_json") or ""
                    now_there = steps_written(plan)
                    if now_there[0] and now_there != told and self.along(acting, steps=now_there[0], more=now_there[1], closed=now_there[2], since=begun_at):
                        told, trace["begun"] = now_there, now_there[0]
                        if trace["first_action"] is None:
                            trace["first_action"] = t
                elif what == "content_block_delta" and writing and not self.interrupted:
                    piece = (inner.get("delta") or {}).get("partial_json") or ""
                    script += piece
                    if "\\n" in piece or piece.endswith("n"):  # a line is finished: Blender draws it now
                        if trace["first_action"] is None:
                            trace["first_action"] = t
                            out(f"{stamp} building in Blender by hand …")
                        if BUILD.part(writing, script_so_far(script)):
                            self.left_half(trace, out)
                elif what == "content_block_stop" and thinking_since is not None:
                    trace["thinking_s"] += t - thinking_since
                    thinking_since = None
                continue
            if kind == "assistant":
                waiting, acting = False, ""
                trace.pop("begun", None)
                for block in event["message"]["content"]:
                    if block.get("type") == "tool_use":
                        name = block["name"].split("__")[-1]
                        args = block["input"]
                        shown = f"{len(str(args.get('steps')).splitlines())} steps" if name == "blender" else \
                            _short(args.get("steps")) or "that was all" if "steps" in args else \
                            ", ".join(_short(v) for v in args.values())
                        extra = " (confirmed)" if args.get("confirmed") else ""
                        out(Said(f"{stamp} {name} {shown[:110]}{extra}", kind="step", who=self.NAME, at=round(t, 2), tool=name,
                                 text=shown[:400] + extra))
                        started[block.get("id", "")] = t
                        trace["tools"] += 1
                        trace["steps"].append(f"{name} {shown}")
                        trace.setdefault("written", t)
                        trace["last_steps"] = args.get("steps") if name == "act" else None
                        if trace["first_action"] is None:
                            trace["first_action"] = t
                    elif block.get("type") == "text" and block["text"].strip(" .…\n"):  # (a dot alone: it was not meant for blackbird)
                        out(Said(f"{stamp} {block['text'].strip()}", kind="says", who=self.NAME, at=round(t, 2),
                                 text=block["text"].strip()))
                        trace["reply"] = block["text"].strip()
            elif kind == "user":
                for tool_id, result in _tool_results(event):
                    if tool_id in started:
                        trace["tool_s"] += t - started.pop(tool_id)
                    waiting = True  # for what Haiku says to the result
                    if result is None:
                        continue
                    self.acted = True
                    trace["ok"] = bool(result.get("ok", True))
                    trace["act_ms"] += int(result.get("ms") or 0)
                    why = result.get("needs_ok") and f"needs your OK: {result.get('reason')}" \
                        or result.get("error", "") or result.get("came_up") and f"came up: {result['came_up']}"
                    each = result.get("ms_each") or []
                    split = f" ({' + '.join(map(str, each))})" if len(each) > 1 else ""
                    line = (f"{result['done']} done in {result.get('ms', '?')} ms{split} · "
                            f"{result.get('front', '')}")
                    out(Said(f"  \033[2m           ↳ {line}{' · ' + why[:120] if why else ''}\033[0m", kind="result", at=round(t, 2),
                             done=result["done"], front=result.get("front", ""), why=str(why or "")[:400],
                             ask=bool(result.get("needs_ok"))))
                    if result.get("turn_over"):
                        trace["over"], over_at = True, time.monotonic()
                    if result.get("left"):
                        self.left_half(trace, out)
            elif kind == "result":
                self.fresh = False
                trace["seconds"] = t
                trace["result"] = {k: event.get(k) for k in
                                   ("num_turns", "duration_api_ms", "total_cost_usd", "is_error")}
                if self.interrupted:
                    trace["stopped"] = True
                    if not self.warming:
                        out(f"{stamp} ⏹ stopped")
                elif over_at or self.warming:
                    if (self.STAND_IN or self.STEPS_DOWN and _NOT_NOW.search(str(event.get("result")))) and event.get("is_error") and event.get("subtype") != "error_during_execution":
                        trace["ok"], trace["gave_up"] = False, str(event.get("result") or "an error")  # not just ended by you
                elif re.search(r"authenticat|oauth|not logged in|log ?in again|\b401\b",
                               f"{event.get('result')} {trace.get('reply') or ''}", re.I):
                    # 2026-12-21: an expired sign-in was read aloud after every request for minutes
                    out("  🔑 Claude Code is signed out, so only ⚡ instant commands work. "
                        + ("Sign in with the button here, then carry on." if APP else "Run  claude auth login  in Terminal, then carry on."))
                    trace["reply"] = None if getattr(self, "told_signed_out", False) else \
                        ("Claude is signed out." if APP else "Claude is signed out. Run claude auth login in Terminal.")
                    self.told_signed_out = True
                elif event.get("is_error"):
                    trace["ok"] = False
                    if self.STAND_IN or self.STEPS_DOWN and _NOT_NOW.search(str(event.get("result"))):
                        trace["gave_up"] = str(event.get("result") or "an error")
                    elif over := limit_reached(str(event.get("result"))):
                        trace["away"], trace["reply"] = over, None
                    else:
                        out(f"  {self.NAME} error: {event.get('result')}")
                else:
                    self.told_signed_out = False
                break
        no_rival()
        if acting:
            self.along(acting, drop="over")  # stopped, or it broke off for good
            if begun := trace.pop("begun", None):
                trace["steps"].append(f"act {_short(begun)}")
        trace["seconds"] = trace["seconds"] or time.monotonic() - t0
        return trace

    def tell(self, text: str) -> bool:
        """Say something to the request that goes on, without stopping it: the result of its next act carries it. Being
        stopped and asked again cost the game a second or two without a move at every "faster", and now and then Claude
        did not answer for 8 s after it (2026-12-24). False when nothing runs, or Claude is silent."""
        trace = self.running
        if trace is None or self.interrupted or self.stalled or trace["over"]:
            return False
        try:
            fresh = said_file(self.hold).with_suffix(".new")
            fresh.write_text(text)
            fresh.replace(said_file(self.hold))
        except OSError:
            return False
        trace["told"] = text  # a new session, should Claude fall silent, has to know it too
        return self.running is trace

    def untold(self) -> str:
        """What tell() left and no act has picked up: the turn was over before."""
        return said_meanwhile(self.hold)

    def interrupt(self) -> bool:
        """End the turn Haiku is in. The session and what it knows stay; ask() returns within a few
        milliseconds (1.5 s when Claude Code hangs: then it starts afresh)."""
        self.drop_prefetch()
        said_meanwhile(self.hold)
        if not self.alive() or not self.lock.locked():
            return False
        self.interrupted, self.stopped_at = True, time.monotonic()
        return self._end_turn()

    def stop(self) -> None:
        self._no_spare()
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()

    def end(self) -> None:
        """Stop this session; the next request gets a new one."""
        self.stop()
        self.proc = None

    def renew(self) -> None:
        """"Start over": a new conversation."""
        self.end()
        threading.Thread(target=self.warm, daemon=True).start()


_NOT_NOW = re.compile(r"\blimit\b|quota|credit|billing|overloaded|\b(?:404|429|529)\b|not (?:available|supported|found)|no access|may not (?:exist|have access)", re.I)


class Sonnet(Haiku):
    """The session for nearly everything. Measured 2026-12-29 with 31 requests as people say them ("the cheapest one", "I can't hear it", "that's not
    the one I wanted", "search for headphones and stop when you find sony"): Sonnet 5.6 did 31 as meant, twice, Haiku 5.5 26 of them, thinking longer 25.
    Its first act comes after 1.3 s, Haiku's after 1.2 s. It uses more of your plan's limit: when that is reached, Haiku takes its place for a while."""

    MODEL, NAME = "claude-sonnet-5-6", "Sonnet"
    STEPS_DOWN = True


class Opus(Haiku):
    """The session for Blender. Measured 2026-12-22: Opus 5.6 draws clearly better than Haiku and changes a
    drawing about as soon. Its first step in Blender comes after 1.3 s (5 of 5) because BLENDER_DOC tells it to begin at
    once; without that sentence it thought for 13 to 20 s first (5 of 5). A whole new thing takes 15 to 45 s, built by hand.
    Everything else is as fast and as right with Haiku, for a fiftieth of your plan's limit."""

    MODEL, NAME, TAG = "claude-opus-5-6", "Opus", " Opus:"
    START, FIRST_START, SILENT = 5.0, 7.0, 12.0  # it thinks before it draws, mostly 0 to 3 s, once 5.6 s
    TRIES = 1  # Haiku is there: no second wait
    STAND_IN = True

    @property
    def hold(self) -> Path:
        return HOLD_FILE.with_name("hold-opus")

    def tools(self) -> str:
        server = {"command": sys.executable, "args": ["-I", SELF, "--mcp"], "env": {"BLACKBIRD_HOLD": str(self.hold), "BLACKBIRD_HOST": HOST, "BLACKBIRD_MAIN": str(os.getpid())}}
        return json.dumps({"mcpServers": {"blackbird": server}})


# What is Opus' work: building something in Blender, and writing code. Nothing else, also not with Blender in front
# ("Close this window" had gone to Opus and took 6 s). Both sessions have the same tools and the same rules.
_LEAVING = re.compile(r"\b(?:close|quit|exit|hide|leave|minimi[sz]e|get out of) (?:the )?blender\b", re.I)
_DRAWING = re.compile(r"\bdraw(?: (?:me|us))?(?: (?:a|an|the|some|two|three|four|five|\d+|another|my|your|his|her|it|this|that|him|them))\b"
                      r"(?! (?:conclusions?|comparisons?|parallels?|distinctions?|attention|lines? (?:under|through|around|over)))|"
                      r"\b(?:sculpt|sketch|paint)(?: (?:me|us))? (?:a|an|some|two|three|my) |"
                      r"\b(?:make|do|create|give|want|need)\b.{0,20}\b(?:drawing|sketch|painting|sculpture) of\b", re.I)
_DRAWING_APP = re.compile(r"freeform|notes|preview|pixelmator|photoshop|illustrator|figma|sketch|gimp|krita|inkscape|"
                          r"excalidraw|tldraw|canva\b|whiteboard|\bmiro\b|js ?paint|keynote|powerpoint", re.I)
_GOING = re.compile(r"\b(?:open|launch|switch(?: back)? to|go(?: back)? to|visit)\s+.{1,50}", re.I)
_ELSEWHERE = re.compile(r"\b(?:e-?mails?|gmail|whatsapp|safari|chrome|google|youtube|spotify|web ?(?:site|page)s?|browser|search for|look up|"
                        r"downloads|github|chats?|wi-?fi|bluetooth|calendar|remind(?:ers?)?|alarm|timer|weather|volume|brightness|what time|"
                        r"play (?:some |the |a |my )?(?:next )?(?:music|songs?|video))\b", re.I)


# Not a thing one builds: "make a copy", "give me a top view", "a bit bigger".
_NO_THING = (r"(?!(?:(?:new|small|big|quick|top|front|side|back|full|little) )?(?:blender )?(?:files?|scenes?|projects?|windows?|tabs?|cop(?:y|ies)|"
             r"render(?:s|ing)?|screenshots?|pictures?|images?|photos?|videos?|backups?|folders?|notes?|lists?|views?|looks?|bits?|little|lots?|"
             r"seconds?|minutes?|moments?|breaks?|calls?|search|reminders?|timers?|times|more|less|way|darker|lighter|touch|shortcuts?|answers?|"
             r"summar(?:y|ies)|explanations?)\b)")
_A = r"(?:an?|some|two|three|four|five|six|seven|eight|nine|ten|several|many|\d+|another|more)"
_MAKING = re.compile(
    r"\b(?:draw|sculpt|model|build|design|sketch|construct|assemble|reshape|redesign|improve|refine|animate)\b|"
    rf"\b(?:make|create|add|put|give|want|need|place|insert|generate|attach|replace|surround|cover|fill|let|with|and|now|no|also|then|plus)\b"
    rf"(?:[ ,]+(?!an?\b)[\w'’]+){{0,4}}?[ ,]+{_A} {_NO_THING}\w+|"
    rf"^{_A} {_NO_THING}\w+|"
    rf"\b(?:into|look(?:s|ing)? like) (?:an?|the|some|two|three) {_NO_THING}\w+|"
    r"\b(?:hold|wear|carry|ride)(?:s|ing)? (?:an?|the|some|two|three) \w+|"
    r"\b(?:make|look|looks|be|more|much)\b.{0,24}\b(?:real(?:istic)?|detailed|details?|life-?like|proportion(?:s|al)?|better|nicer|cooler|prettier|professional)\b", re.I)
_SCRAP = re.compile(r"(?:(?:no|yes|and|also|now|then|with|plus|on|in|under|over|behind|next to|ok|okay)[ ,]+)*(?:[\w'’-]+[ ,]*){1,4}", re.I)
_SIMPLE = re.compile(r"\b(?:bigger|smaller|larger|taller|shorter|longer|wider|thinner|thicker|higher|lower|darker|lighter|brighter|closer|further|faster|slower|"
                     r"yes|yeah|no|ok|okay|thanks|left|right|up|down|red|green|blue|yellow|orange|purple|pink|brown|black|white|gr[ae]y|golden?|silver|colou?rs?|"
                     r"undo|redo|save|render|delete|remove|hide|show|select|zoom|rotate|stop|play|close|quit|what|which|who|where|when|why|how|is|are|do|does)\b", re.I)
_CODE = re.compile(
    r"\b(?:write|make|create|build|code|program|generate|finish|complete|develop|implement|give me|i (?:need|want))\b.{0,45}?\b(?:code|scripts?|functions?|regex|"
    r"regular expression|algorithm|sql(?: query)?|unit tests?|html|css|python|javascript|typescript|java|c\+\+|golang|rust|react|flask|django|web ?(?:sites?|pages?|apps?)|"
    r"landing page|(?:computer|command.line|calculator|todo|to-do|mobile|desktop|ios|android) (?:program|app|tool|game))\b|"
    r"\b(?:debug|refactor|implement|optimi[sz]e)\b.{0,30}?\b(?:code|functions?|scripts?|class(?:es)?|program|algorithm|bugs?|errors?|this|it)\b|"
    r"\bfix (?:the |this |that |my |all (?:the )?)?(?:\w+ )?(?:bugs?|code|functions?|scripts?|syntax|compile(?:r)? errors?|type errors?|failing tests?)\b", re.I)
_NOT_CODE = re.compile(r"\b(?:e-?mails?|mails?|messages?|repl(?:y|ies)|comments?|tweets?|posts?|letters?|essays?|poems?|bookmarks?|"
                       r"scripts? (?:for|about) (?:\w+ ){0,3}(?:videos?|films?|movies?|podcasts?|plays?|reels?|shorts?|speech|ads?)|"
                       r"(?:bigger|smaller|larger|zoom|font|qr|zip|promo|discount|coupon|otp|verification|dress|area|country) ?(?:codes?)?)\b", re.I)


def for_code(request: str) -> bool:
    """Is this about writing or mending a program?"""
    text = bare_command(request)
    return bool(_CODE.search(text)) and not _NOT_CODE.search(text) and not re.match(
        r"(?:open|go to|search|google|find|look|close|click|copy|paste|select|type|play|show|scroll|run|switch|delete|move)\b", text, re.I)


_GO_ON = re.compile(r"(?:(?:ok|okay|yes|yeah|now|then|please|and|so|you can|can you|could you)[ ,]+)*"
                    r"(?:(?:go|carry|keep) (?:on|going|building|drawing)|continue|resume|proceed|finish|complete|(?:do|build|draw|make) the rest)"
                    r"(?: (?:building|drawing|with|of))*(?: (?:it|that|this|(?:the|my) \w+(?: \w+)?))?(?:[ ,]+(?:now|please|then|in blender))*", re.I)


def goes_on(request: str) -> bool:
    """You left Blender while something was being built there (in the last half hour), and now want the rest."""
    return time.monotonic() - BLENDER.left_at < 1800 and bool(_GO_ON.fullmatch(request.strip(" ,.!?")))


def names_blender(request: str) -> bool:
    return bool(_DRAWS.search(_LEAVING.sub(" ", request)))


def wants_drawing(request: str, app: str = "", title: str = "") -> bool:
    """Does this ask for something in Blender, whatever is in front? (app, title: the window in front.)"""
    if goes_on(request):
        return True
    if request.startswith(PIECE) or along(request):
        return False
    text = _LEAVING.sub(" ", request)
    if _DRAWS.search(text):
        return True
    if re.search(r"\bon(?:to)? (?:(?:the|my|this) )?screen\b|\b(?:over|on top of) (?:the|my) screen\b", text, re.I) and not re.search(r"\b(?:laptop|computer|tv|television|phone|monitor|tablet)\b", text, re.I):
        return False  # the pen writes and draws there
    if app.lower() != "blender" and re.search(r"\bdraw (?:me )?(?:an?|the) (?:\w+ )?(?:arrow|circle|line|box|crown|hat|halo|mustache|moustache|label)\b.*\b(?:on|to|at|above|over|around|under) "
                                              r"(?:his|her|him|them|their|my|me|the (?:\w+ )?(?:man|woman|guy|person|girl|boy|dog|cat)|\w+'s)\b", text, re.I):
        return False  # on somebody in the picture
    if not _DRAWING.search(text) or _ELSEWHERE.search(text) or _DRAWING_APP.search(f"{app} {title}"):
        return False
    return not any(named_places(text))


_AN_ASSISTANT = re.compile(r"\b(?:claude|chat ?gpt|codex|gemini|copilot|perplexity|grok|deepseek)\b", re.I)


def for_opus(request: str, app: str = "", title: str = "", drawing: bool = False) -> bool:
    """Is this hard enough for Opus: something to build in Blender, or code? A colour, a size, saving, closing, a question: Haiku.
    drawing: Blender is on its way, or Opus built something a moment ago."""
    if request.startswith(PIECE) or along(request):
        return False
    if goes_on(request):
        return True
    if for_code(request):
        return not _AN_ASSISTANT.search(f"{app} {title}")  # ("build me a website" is said to the assistant in front: it is only typed there)
    text = _LEAVING.sub(" ", request)
    making = bool(_MAKING.search(text.strip(" ,.!?")))
    if wants_drawing(request, app, title) and (making or _DRAWING.search(text)):
        return True
    if app.lower() != "blender" and not drawing:
        return False
    if _LEAVING.search(request) or _ELSEWHERE.search(text) or any(any(named_places(m.group(0))) for m in _GOING.finditer(text)):
        return False
    # "legs", "with a hat", "no, a dog", said right after it built something
    return making or drawing and bool(_SCRAP.fullmatch(text.strip(" .!?"))) and not _SIMPLE.search(text) and not _ADDRESSED.match(bare_command(text))


def in_a_call() -> bool:
    """Is a call in front? Then "hang up" is about that."""
    app, title = in_front()
    return app.lower() in {"facetime", "phone", "whatsapp", "zoom.us", "microsoft teams"} or bool(re.search(r"\b(?:google )?meet\b|zoom meeting", title, re.I))


def asks_you(reply: str | None) -> bool:
    """Does this reply want an answer? The question need not come last: "Close the render window? The snowman stays open." (2026-12-23:
    the "yes close it" after that was lost.)"""
    return bool(re.search(r"\?[\s\"”')*]*(?!\s*(?:yes|no|yeah|it (?:is|was)(?! at \d)|they)\b)(?:\s[^?]{1,140})?$", (reply or "").strip(), re.I))


class Minds:
    """Sonnet for nearly everything (or Haiku: the setting "smart", and when your plan's limit for Sonnet is reached), Opus for building in Blender and for
    code. To the rest of blackbird they are one session. "haiku" is the one for nearly everything here, whichever model that is.

    Which one gets a request is decided by its words and the window in front, in under a millisecond: asking
    a model would cost more than Haiku's whole answer (~1.2 s), and one session that changes its model
    loses its prompt cache each time (1-2 s, measured 2026-12-22). Opus' session is only started when Blender is, or for code, and
    is asked nothing until there is something to build."""

    AFTER = 15.0    # a scrap this soon after Opus' work goes on from it ("no, a dog", before Blender is in front)
    ANSWER = 30.0   # what you say this soon after a question answers it
    IDLE = 900.0    # Opus' session is closed when Blender is gone and nothing was asked for this long

    DOWN = 1800.0   # Sonnet may not be used now: Haiku does its work for this long, then it is tried again

    away, told_away = Away(), -1e9  # Claude cannot be had now, and when that was last said

    def __init__(self) -> None:
        self.haiku, self.opus = Sonnet() if self.wanted() else Haiku(), Opus()
        self.down_until = 0.0
        self.now: Haiku = self.haiku  # whose turn it is, or was last
        self.ended = -1e9  # when that turn ended
        self.trace: dict[str, Any] = {}
        self.rest_until = 0.0  # Opus failed: Haiku draws until then
        self.stop_asked = 0.0
        self.log: deque[tuple[int, Haiku, str]] = deque(maxlen=6)  # what each did, for the other to know
        self.count = 0
        self.told = {"Haiku": 0, "Sonnet": 0, "Opus": 0}
        self.waking = threading.Lock()
        self.tidy: threading.Thread | None = None
        self.away = Away()

    @staticmethod
    def wanted() -> bool:
        """Sonnet? Else Haiku, which uses less of your plan's limit."""
        return bool(WINDOW.settings()["smart"])

    def think_with(self, smart: bool) -> None:
        """Another model for nearly everything, from the next request on. It is told what was before."""
        kind = Sonnet if smart and time.monotonic() >= self.down_until else Haiku
        if type(self.haiku) is kind:
            return
        old, new = self.haiku, kind()
        new.past.extend(old.past)
        new.last_asked = old.last_asked
        self.told[new.NAME] = self.told[old.NAME]
        self.log = deque(((n, new if by is old else by, line) for n, by, line in self.log), maxlen=self.log.maxlen)
        if self.now is old:
            self.now = new
        self.haiku = new
        old.drop_prefetch()
        old.end()

    def _step_down(self, why: str) -> None:
        self.down_until = time.monotonic() + (self.DOWN if re.search(r"\blimit|quota|credit|billing|access|available|exist|40\d", why, re.I) else 120.0)
        self.think_with(False)

    def _step_up(self) -> None:
        """Sonnet's time to be tried again has come."""
        if self.down_until and time.monotonic() >= self.down_until and self.wanted() and not self.haiku.lock.locked():
            self.down_until = 0.0
            self.think_with(True)

    # which one

    def route(self, request: str) -> Haiku:
        for mind in (self.opus, self.haiku):
            if mind.has_prefetch(request):  # it is thinking about it already
                return mind
        now = time.monotonic()
        if now < self.rest_until or not DRY and not may_control():  # (without the permission nothing can be built: handle says so)
            return self.haiku
        since = now - self.ended
        if since < self.ANSWER and asks_you(self.trace.get("reply")) and not wants_drawing(request) and not for_code(request) \
                and (self.now is self.haiku or len(request.split()) <= 8 and not _ADDRESSED.match(bare_command(request))):
            return self.now  # it answers a question
        app, title = in_front()
        drawing = BLENDER.coming() or (self.now is self.opus and since < self.AFTER)
        return self.opus if for_opus(request, app, title, drawing) else self.haiku

    def news(self, mind: Haiku) -> str:
        """What the other one did since this one's last turn: "now draw that in Blender" needs it."""
        lines = [line for n, by, line in self.log if n > self.told[mind.NAME] and by is not mind]
        return "(Meanwhile, in another session, the person asked and was answered: " + "; ".join(lines) + ")\n" if lines else ""

    # Opus' session

    def get_ready(self) -> None:
        """Blender is opening, or came to the front: start Opus' session now, so that its first request need not wait
        for that. It is asked nothing yet: that would use your plan's limit for nothing. Returns at once."""
        if DRY or time.monotonic() < self.rest_until or self.opus.alive() or not self.waking.acquire(blocking=False):
            return
        self._keep_tidy()
        threading.Thread(target=self._wake, daemon=True).start()

    def _wake(self) -> None:
        try:
            trace = self.opus.warm()
            if trace.get("gave_up"):
                self._rest(trace["gave_up"])
        except OSError:
            self._rest("Claude Code did not start")
        finally:
            self.waking.release()

    def _look_after(self) -> None:
        """Close Opus' session when Blender is gone and nobody asked for a while: it costs memory."""
        seen = time.monotonic()  # when Blender was last there
        while True:
            time.sleep(min(30.0, self.IDLE / 4))
            if not self.opus.alive() or BLENDER.alive() or self.opus.lock.locked():
                seen = time.monotonic()
            elif time.monotonic() - max(seen, self.opus.last_asked) > self.IDLE:
                self.opus.end()

    def _keep_tidy(self) -> None:
        if self.tidy is None:
            self.tidy = threading.Thread(target=self._look_after, daemon=True)
            self.tidy.start()

    def arrived(self, app: str) -> None:
        """Another app is in front."""
        if app.lower() == "blender":
            self.get_ready()

    def _rest(self, why: str) -> None:
        limit = re.search(r"\blimit|quota|credit|billing|not (?:available|supported)|no access", why, re.I)
        self.rest_until = time.monotonic() + (1800.0 if limit else 90.0)

    # one session, seen from outside

    def ask(self, text, out=None, warmup: bool = False, request: str = "") -> dict[str, Any]:
        out = out or (lambda line: print(line, flush=True))
        request = request or text.rsplit("\n", 1)[-1]
        began = time.monotonic()
        was = self.away.why
        if away := self.away.now():
            self.trace, self.ended = {"first_action": None, "tools": 0, "tool_s": 0.0, "act_ms": 0, "reply": None, "result": {}, "seconds": time.monotonic() - began, "steps": [],
                                      "reply_start": None, "thinking_s": 0.0, "ok": False, "away": away}, time.monotonic()
            ask = bare_command(request)
            if _ADDRESSED.match(ask) or _DOES.match(ask) or request.rstrip().endswith("?") or began - self.told_away > 60.0:  # (what people say to each other needs no answer)
                self.told_away = began
                self._tell_away(away, out)
            return self.trace
        if was and was != NO_NET:
            self.down_until = min(self.down_until, began)  # the limit may be over: Sonnet's turn again, too
        self._step_up()
        mind = self.route(request)
        (self.haiku if mind is self.opus else self.opus).drop_prefetch()
        self.now = mind
        if mind is self.opus:
            self._keep_tidy()
        make = text if callable(text) else lambda: text
        trace = self._turn(mind, lambda: self.news(mind) + make(), out, request)
        while trace.get("gave_up") and not trace.get("stopped"):  # Opus, then Sonnet, then Haiku, which never gives up
            why = " ".join(str(trace["gave_up"]).split())[:90]
            by = mind.NAME
            if mind is self.opus:
                self._rest(why)
            else:
                if mind.past and mind.past[-1].startswith(repr(request[:120])):
                    mind.past.pop()  # it got nothing done: Haiku need not hear of it
                self._step_down(why)
            mind = self.haiku
            if self.stop_asked > began:
                out("  ⏹ stopped")
                trace["stopped"] = True
                break
            out(f"  ↪ {by} cannot do it now ({why}); {mind.NAME} does")
            note = self.news(mind)
            if trace["steps"] or trace["first_action"] is not None:
                note += ("(Another session began this and broke off"
                         + (": " + "; ".join(trace["steps"]) if trace["steps"] else "")
                         + ". Do only what is left: change what is there, do not start over.)\n")
            self.now, took = mind, trace["seconds"]
            trace = self._turn(mind, lambda: note + make(), out, request)
            trace["seconds"] += took
        if trace.get("away"):
            self.away.begins(trace["away"])
            self.told_away = time.monotonic()
            self._tell_away(trace["away"], out)
        self.trace, self.ended = trace, time.monotonic()
        if self.now is self.opus and not trace.get("left") and not trace.get("stopped"):
            BLENDER.left_at = -1e9
        return trace

    @staticmethod
    def _tell_away(why: str, out) -> None:
        out(Said(f"  ✗ {why} ⚡ instant commands still work.", kind="error", text=why, away=True))

    def _turn(self, mind: Haiku, text, out, request: str) -> dict[str, Any]:
        trace = mind.ask(text, out, request=request)
        self.told[mind.NAME] = self.count
        if not trace.get("gave_up") and mind.past:
            self.count += 1
            self.log.append((self.count, mind, mind.past[-1]))
        return trace

    def prefetch(self, request: str, message: str, still=lambda: True) -> bool:
        if self.away.why:  # (asked again only with a request of yours)
            return False
        mind = self.route(request)
        if mind is self.opus:
            self.get_ready()
        elif not may_control() and wants_drawing(request, *in_front()):
            return False  # it cannot be built: handle says so
        return mind.prefetch(request, self.news(mind) + message, still)

    def drop_prefetch(self) -> None:
        self.haiku.drop_prefetch()
        self.opus.drop_prefetch()

    def has_prefetch(self, request: str) -> bool:
        return self.haiku.has_prefetch(request) or self.opus.has_prefetch(request)

    def interrupt(self) -> bool:
        self.stop_asked = time.monotonic()
        self.drop_prefetch()
        return self.now.interrupt()

    def tell(self, text: str) -> bool:
        return self.now is self.haiku and _front_app() != "blender" and self.now.tell(text)  # (the blender tool reads no note: there it stops and goes on)

    def untold(self) -> str:
        return self.now.untold()

    woken = -1e9  # when wake last did something

    def wake(self, sure: bool = False) -> bool:
        """You begin to speak, or pressed the key (sure), and Claude's prompt is no longer kept: stay_warm gives up half an hour after the last request,
        and the Mac may have slept (this clock stands still then: a session renewed since tells it). The first request would wait for that. Asked for
        a word now, while you speak, it is ready when you have finished (6 minutes without a word to it: the first act after 1.4 s instead of 2.0,
        2026-12-31). A television talks all day: without a request after it, only once in half an hour."""
        mind, now = self.haiku, time.monotonic()
        used = max(mind.last_asked, mind.last_primed)
        if self.away.why or DRY or now - used < 285 and mind.renewed <= used or mind.lock.locked() or mind.early is not None:
            return False
        if not sure and (self.woken > max(mind.last_asked, mind.renewed) and now - self.woken < 1800 or sound_playing()):
            return False
        self.woken = mind.last_primed = now
        threading.Thread(target=self.warm, args=(True,), daemon=True).start()
        return True

    def warm(self, prime: bool = False) -> dict[str, Any]:
        trace = self.haiku.warm(prime)
        if trace.get("gave_up"):  # known before you ask for anything
            self._step_down(str(trace["gave_up"]))
            trace = self.haiku.warm(prime)
        return trace

    def stop(self) -> None:
        self.haiku.stop()
        self.opus.stop()

    def end(self) -> None:
        self.now.end()

    def renew(self) -> None:
        self.log.clear()
        self.trace = {}
        had = self.opus.alive()
        self.opus.end()
        self.haiku.renew()
        if had:
            self.get_ready()

    acted = property(lambda self: self.now.acted)
    stalled = property(lambda self: self.now.stalled)
    last_asked = property(lambda self: max(self.haiku.last_asked, self.opus.last_asked))


def _tool_results(event: dict):
    """(tool_use id, act result or None) for each tool result in a user event."""
    content = event.get("message", {}).get("content")
    if not isinstance(content, list):
        return
    for block in content:
        if block.get("type") != "tool_result":
            continue
        parts = block.get("content")
        texts = [p.get("text", "") for p in parts if isinstance(p, dict)] if isinstance(parts, list) \
            else [str(parts or "")]
        found = None
        for text in texts:
            try:
                result = json.loads(text)
            except ValueError:
                continue
            if isinstance(result, dict) and "done" in result:
                found = result
        yield block.get("tool_use_id", ""), found


# ---------------------------------------------------------------- self-test


def _permitted() -> bool:
    if screen_locked():
        print("  ✗ the screen is locked: unlock it, then run this again")
        return False
    try:
        D.actuator
    except Exception as exc:
        print(f"  ✗ keyboard and mouse: {exc}\n    Then quit Terminal completely (cmd+q) and open it again.")
        return False
    note = D._read(D.target()).note  # a plain read: no switches, so the web test can time them
    if "permission" in note.lower():
        print(f"  ✗ accessibility tree: {note}")
        return False
    print("  ✓ Accessibility")
    return True


def selftest() -> int:
    """Check the permissions, then work out 7*6 and 12*7 in Calculator and read the answers."""
    print("blackbird self-test: uses Calculator only")
    if not _permitted():
        return 1
    failures = 0
    for label, steps, want in [
        ("open + clear", ["open calculator", "press esc", "press esc"], None),
        ("clicks 7 × 6 =", ["click 7", "type *", "click 6", "press enter"], "42"),
        ("typed 12*7 =", ["press esc", "type 12*7 and press enter"], "84"),
    ]:
        result = act(steps, look=want is not None)
        seen = re.findall(r'"(\d+)"', result.get("controls", ""))
        good = result["ok"] and (want is None or want in seen)
        failures += not good
        detail = result.get("error", "") or (f"display shows {want}" if good and want else "")
        if want and not good and result["ok"]:
            detail = f"expected {want}; numbers on screen: {seen[-8:]}"
        print(f"  {'✓' if good else '✗'} {label}: {result['ms']} ms · {result['front']}"
              f"{' · ' + detail if detail else ''}")
    t0 = time.monotonic()
    look_text()
    print(f"  · look: {round((time.monotonic() - t0) * 1000)} ms")
    D.focus_home()
    print("all good" if not failures else f"{failures} check(s) failed")
    return 1 if failures else 0


def webtest() -> int:
    """Read a Wikipedia page in Safari and Chrome with localdive's reader and blackbird's, then click."""
    from localdive.a11y.ax import AxSource

    class Counting(AxSource):
        visited: Any = "?"

        def _walk(self, window, budget, area):
            found = super()._walk(window, budget, area)
            self.visited = budget.visited
            return found

    log: list[str] = []

    def say(line: str) -> None:
        print(line, flush=True)
        log.append(line)

    say(f"blackbird web test {time.strftime('%Y-%m-%d %H:%M')}: opens en.wikipedia.org/wiki/Mars, clicks 'Sun'")
    if not _permitted():
        return 1
    D.web_tree_on.clear()  # the permission check may have read a browser already; test the switch here
    plain = Counting(D.windows)
    for app in ("Safari", "Google Chrome"):
        if not find_app(app):
            say(f"{app}: not installed, skipped")
            continue
        _open("https://en.wikipedia.org/wiki/Mars", app)
        def mars(app=app):
            return next((w for w in D.windows.windows() if w.app == app and "Mars" in w.title), None)

        up = _until(lambda: mars() is not None, 15)
        if up is None:
            front, count = D.target(), sum(w.app == app for w in D.windows.windows())
            say(f"{app}: the Mars page did not come up in 15 s, skipped · {count} {app} window(s) on "
                f"screen · in front: {front.app if front else 'nothing'} "
                f"{(front.title[:60] if front else '')!r}")
            continue
        window = mars()
        if not window.focused:
            D.windows.activate(window)
            say(f"{app}: the page opened behind another window; brought it to the front")
        time.sleep(1.0)  # let the page lay out
        window = D.target()
        say(f"{app}: page up in {up:.1f} s · window {window.box[2]}x{window.box[3]}")

        def measure(label: str, reader, budget: int) -> None:
            t0 = time.monotonic()
            snap = reader.snapshot(max_elements=budget, timeout_s=3.0, window=window)
            ms = round((time.monotonic() - t0) * 1000)
            seen = [e for e in snap.elements if e.visible]
            links = [e for e in seen if e.role == "link"]
            sun = any(" ".join(e.name.lower().split()) == "sun" for e in links)
            unplaced = f" ({reader.unplaced} without position)" if hasattr(reader, "unplaced") else ""
            say(f"  {label:30} {ms:5d} ms · visited {reader.visited}{unplaced} · elements {len(snap.elements)}"
                f" · visible {len(seen)} · links {len(links)} · 'Sun' link {'found' if sun else 'MISSING'}"
                f"{' · ' + snap.note if snap.note else ''}")

        measure("localdive reader, 250 nodes", plain, 250)
        if not is_chromium(window.pid):
            say("  not a Chromium app: no web-tree switch needed")
        elif window.pid not in D.web_tree_on:
            D.web_tree_on.add(window.pid)
            say(f"  web tree: {D.ensure_web_tree(window)}")
            measure("localdive reader, switch on", plain, 250)
        measure("localdive reader, 1500 nodes", plain, 1500)
        measure("blackbird reader, 3000 nodes", D.reader, 3000)
        t0 = time.monotonic()
        lines = look_text().count("\n")
        say(f"  look: {round((time.monotonic() - t0) * 1000)} ms, {lines} lines")
        result = act(["click Sun link"])
        moved = _until(lambda: "Sun" in (D.target().title or ""), 8)
        say(f"  click 'Sun link': act {result['ms']} ms{' · ' + result['error'] if 'error' in result else ''}"
            f" · {'Sun page title after ' + format(moved, '.1f') + ' s' if moved is not None else 'title did NOT change'}")
    D.focus_home()
    path = Path(SELF).with_name("selftest-web.log")
    path.write_text("\n".join(log) + "\n")
    print(f"saved to {path}")
    return 0


def _window_of(app: str, title_test) -> Any:
    return next((w for w in D.windows.windows() if w.app == app and title_test(w.title or "")), None)


def _front_of(app: str, title_test) -> bool:
    """Is the app's front window the one we want? (Any window will not do: on 2026-12-22 a video left open
    by the run before made a refused YouTube task pass.)"""
    window = next((w for w in D.windows.windows() if w.app == app and _sizable(w.box)), None)
    return window is not None and title_test(window.title or "")


def _calculator_numbers() -> list[str]:
    """Every number in every Calculator window's controls."""
    found: list[str] = []
    for window in D.windows.windows():
        if window.app == "Calculator":
            for e in D._read(window).elements:
                text = re.sub(r"[,\s\u200b-\u200f\u2066-\u2069]", "", f"{e.name}{e.value or ''}")
                found += re.findall(r"\d+", text)
    return found


HAIKU_TASKS = [
    ("Calculator", "Work out 17 times 23 in Calculator.",
     lambda: "391" in _calculator_numbers()),
    ("Safari + Wikipedia", "In Safari, open the Wikipedia article on Mars, then click its link to the Sun.",
     lambda: _front_of("Safari", lambda t: t.startswith("Sun") and "Wikipedia" in t)),
    ("Chrome + Hacker News", "In Chrome, open Hacker News and open the comments of the top story.",
     lambda: _front_of("Google Chrome", lambda t: "| Hacker News" in t)),
]

LAST_REPLY = {"text": ""}  # what Haiku said last, for checks that test an answer


def _macos_version() -> str:
    try:
        return subprocess.run(["sw_vers", "-productVersion"], capture_output=True, text=True).stdout.strip()
    except OSError:
        return "?"


def _youtube_video(title: str) -> bool:
    title = title.replace("🔊", "").strip()
    return title.endswith("- YouTube") and not title.lower().startswith(("kurzgesagt", "youtube"))


LONG_TASKS = [  # several pages or panes each, still harmless: nothing is sent, bought or saved
    ("Wikipedia search", "In Safari, search Wikipedia for Ada Lovelace and open the article about her "
                         "father.",
     lambda: _front_of("Safari", lambda t: t.startswith(("Lord Byron", "George Gordon Byron")))),
    ("YouTube", "In Chrome, search YouTube for Kurzgesagt, play the first video, then pause it.",
     lambda: _front_of("Google Chrome", _youtube_video)),
    ("System Settings", "Which version of macOS is this Mac running? Look it up in System Settings.",
     lambda: _macos_version() in LAST_REPLY["text"]),
]


def haikutest() -> int:
    """Run a few harmless real tasks through Haiku and log where the time goes. The screen watcher
    sends the screen with each request, as in everyday use; add noeyes to test without it."""
    global EYES
    log: list[str] = []

    def out(line: str) -> None:
        print(line, flush=True)
        log.append(re.sub(r"\033\[[0-9;]*m", "", line))

    tasks = (LONG_TASKS if "long" in ARGS else HAIKU_TASKS + LONG_TASKS if "all" in ARGS
             else HAIKU_TASKS)
    use_eyes = "noeyes" not in ARGS
    out(f"blackbird Haiku test {time.strftime('%Y-%m-%d %H:%M')} "
        f"({'with' if use_eyes else 'without'} the screen watcher): " + ", ".join(t[0] for t in tasks))
    if not _permitted():
        return 1
    eyes = None
    if use_eyes:
        eyes = Eyes()
        if eyes.start():
            _until(lambda: eyes.events > 0 and LIVE.alive() and (eyes.status["screen"] or eyes.status["error"]), 5.0)
            EYES = eyes
            out(f"  screen watcher on · Accessibility {'on' if eyes.status['ax'] else 'OFF'} · screen stream "
                f"{'on' if eyes.status['screen'] else 'OFF'}")
        else:
            out(f"  ✗ the screen watcher did not start: {eyes.status['error'] or 'BLACKBIRD_EYES is off'}")
            eyes = None
    t0 = time.monotonic()
    prepare_browsers()
    out(f"  browsers prepared in {time.monotonic() - t0:.1f} s")
    haiku = Haiku()
    warm = haiku.ask("Reply with the single word: ready", out)
    out(f"  cold start: {warm['seconds']:.1f} s to Haiku's first reply")
    rows = []
    for label, request, check in tasks:
        if label == "Calculator" and (calc := find_app("calculator")):  # no answer left from a run before
            _open_app(calc)
            if wait_front("Calculator"):
                D.actuator.press_keys(["esc"])
                D.actuator.press_keys(["esc"])
            D.focus_home()
        out(f"› {request}")
        time.sleep(1.0)  # as when you speak: the screen has been still for a moment
        if eyes is not None:
            eyes.retarget()
        t_task = time.monotonic()
        # as blackbird does it: the clauses the grammar knows run at once, Haiku gets the rest
        steps, done, rest = split_plan(request) if "nofast" not in ARGS else ([], [], [request])
        ask, fast_note, fast_steps, fast_start, error = request, "", [], 0.0, None
        if steps:
            fast_steps = [f"⚡ {st.label}" for st in steps]
            before = front_now()
            fast_start = time.monotonic() - t_task
            error = run_fast(steps, out)
            if error is None:
                if rest:
                    t_settle = time.monotonic()
                    settle_after_fast(before, at_least=0.8 if steps[-1].kind in ("click", "video") else 0.3)
                    out(f"  the screen settled in {time.monotonic() - t_settle:.1f} s")
                fast_note = "(Already done directly; the screen below shows the result: " + "; ".join(done) + ")\n"
                ask = " then ".join(rest)
                if ask != request:
                    fast_note += f"(The person asked: {request!r}. Do the rest.)\n"
            else:
                out(f"  ⚡ {error}; asking Claude")
        fast_s = time.monotonic() - t_task
        if steps and not rest and fast_note:
            trace = {"first_action": None, "tools": 0, "tool_s": 0.0, "act_ms": 0, "reply": "", "result": {},
                     "seconds": 0.0, "steps": [], "reply_start": None, "thinking_s": 0.0}
        else:
            note = eyes.for_request(out, ask) if eyes is not None else ""
            trace = haiku.ask(note + fast_note + ask, out)
        took_s = time.monotonic() - t_task  # everything you wait for: fast steps, screen, Haiku
        haiku_first = trace["first_action"]
        trace["first_action"] = fast_start if steps and error is None else \
            (haiku_first + (took_s - trace["seconds"]) if haiku_first is not None else None)
        trace["steps"] = fast_steps + trace["steps"]
        trace["tool_s"] += fast_s if steps and error is None else 0.0
        trace["seconds"] = took_s
        LAST_REPLY["text"] = trace["reply"]
        took = _until(check, 4.0)
        ok = took is not None
        if ok:
            out(f"  result on screen after {took_s + took:.1f} s")
        if not ok and label == "Calculator":
            out(f"  numbers in Calculator's windows: {_calculator_numbers()[-12:]}")
        model = trace["seconds"] - trace["tool_s"]
        first = trace["first_action"]
        cost = trace["result"].get("total_cost_usd")
        rows.append((label, ok, trace, model))
        out(f"  {'✓' if ok else '✗'} {label}: {trace['seconds']:.1f} s · first action at "
            f"{first:.1f} s · {trace['tools']} tool call(s), {trace['tool_s']:.1f} s in tools "
            f"({trace['act_ms']} ms acting) · {model:.1f} s Haiku + Claude Code · "
            f"{trace['result'].get('num_turns', '?')} turns"
            f"{f' · API-equivalent ${cost:.4f}' if isinstance(cost, (int, float)) else ''}"
            if first is not None else f"  ✗ {label}: no action in {trace['seconds']:.1f} s")
    haiku.stop()
    if eyes is not None:
        eyes.close()
        EYES = None
    D.focus_home()
    out("summary:")
    out("  | task | result | total s | first action s | reply starts s | thinking s | tools | in tools s "
        "| Haiku + Claude Code s |")
    out("  |---|---|---|---|---|---|---|---|---|")
    for label, ok, trace, model in rows:
        first = f"{trace['first_action']:.2f}" if trace["first_action"] is not None else "-"
        start = f"{trace['reply_start']:.2f}" if trace.get("reply_start") is not None else "-"
        out(f"  | {label} | {'ok' if ok else 'FAILED'} | {trace['seconds']:.1f} | {first} | {start} | "
            f"{trace.get('thinking_s', 0):.2f} | {trace['tools']} | {trace['tool_s']:.1f} | {model:.1f} |")
    for label, ok, trace, model in rows:
        out(f"  {label} steps: " + " ‖ ".join(trace["steps"]))
    name = "selftest-haiku-long" if "long" in ARGS else "selftest-haiku"
    path = Path(SELF).with_name(f"{name}{'-eyes' if use_eyes else ''}{'-nofast' if 'nofast' in ARGS else ''}.log")
    path.write_text("\n".join(log) + "\n")
    print(f"saved to {path}")
    return 0 if all(ok for _, ok, _, _ in rows) else 1


def _helper_cpu(pid: int, seconds: float) -> float:
    """Average CPU % of a process over `seconds` (from its CPU time, not ps's decaying average)."""
    def cpu_time() -> float:
        try:
            out = subprocess.run(["ps", "-o", "time=", "-p", str(pid)], capture_output=True, text=True).stdout
            parts = [float(p) for p in out.strip().replace("-", ":").split(":")]
            total = 0.0
            for p in parts:
                total = total * 60 + p
            return total
        except (OSError, ValueError):
            return 0.0
    before, t0 = cpu_time(), time.monotonic()
    time.sleep(seconds)
    return 100 * (cpu_time() - before) / max(0.001, time.monotonic() - t0)


def watchtest() -> int:
    """The screen watcher on this Mac: permissions, how fast it notices changes, what it costs, the
    screen sent with requests, screenshots, a real watch, and Haiku with and without the screen."""
    global EYES
    log: list[str] = []

    def out(line: str) -> None:
        print(line, flush=True)
        log.append(re.sub(r"\033\[[0-9;]*m", "", line))

    def save() -> None:
        path = Path(SELF).with_name("selftest-watch.log")
        path.write_text("\n".join(log) + "\n")
        print(f"saved to {path}")

    out(f"blackbird screen watcher test {time.strftime('%Y-%m-%d %H:%M')}: uses Calculator and Safari")
    if not _permitted():
        save()
        return 1
    failures = 0
    eyes = Eyes()
    t0 = time.monotonic()
    if not eyes.start():
        out(f"  ✗ the watcher did not start: {eyes.status['error'] or 'BLACKBIRD_EYES is off'}")
        save()
        return 1
    _until(lambda: eyes.events > 0 and LIVE.alive() and (eyes.status["screen"] or eyes.status["error"]), 5.0)
    ok = eyes.status["ax"] and eyes.status["screen"]
    failures += not ok
    out(f"  {'✓' if ok else '✗'} started in {time.monotonic() - t0:.1f} s · Accessibility "
        f"{'on' if eyes.status['ax'] else 'OFF'} · screen stream {'on' if eyes.status['screen'] else 'OFF'}"
        f"{' · ' + eyes.status['error'] if eyes.status['error'] else ''}")
    if not ok:
        out("    Turn on Terminal in System Settings → Privacy & Security → Accessibility and Screen & System "
            "Audio Recording, quit Terminal (cmd+q), open it again and rerun.")
    EYES = eyes
    seen: list[tuple[float, dict]] = []
    eyes.listeners.append(lambda event: seen.append((time.time(), event)))

    def first(after: float, test, wait: float = 2.0) -> float | None:
        """Seconds from `after` to the first event passing test."""
        end = time.time() + wait
        while time.time() < end:
            for t, event in list(seen):
                if t >= after and test(event):
                    return t - after
            time.sleep(0.01)
        return None

    try:
        # 1. switching apps
        subprocess.run(["osascript", "-e", 'tell application "Calculator" to quit'], capture_output=True)
        time.sleep(0.5)
        t = time.time()
        _open_app("/System/Applications/Calculator.app")
        took = first(t, lambda e: e.get("e") == "front" and e.get("app") == "Calculator", 5.0)
        failures += took is None
        out(f"  {'✓' if took is not None else '✗'} Calculator came to the front, seen "
            f"{f'{took * 1000:.0f} ms after asking it to open' if took is not None else 'never'}")
        wait_front("Calculator")
        time.sleep(0.8)
        window = D.target()
        calc_pid = window.pid if window is not None else 0
        eyes.retarget()

        # 2. a key press: Accessibility event and screen frame
        D.actuator.press_keys(["esc"])
        time.sleep(0.8)
        t = time.time()
        D.actuator.press_keys(["7"])
        ax = first(t, lambda e: e.get("e") == "ax" and e.get("pid") == calc_pid)
        frame = first(t, lambda e: e.get("e") == "frame")
        notes = LIVE.app(calc_pid) or {}
        out(f"  · Calculator accepted {notes.get('app_notes', '?')} app and {notes.get('window_notes', '?')} window "
            f"notification types after {notes.get('tries', '?')} tries (errors: app {notes.get('app_err', '-')}, "
            f"window {notes.get('window_err', '-')}); {notes.get('events', 0)} event(s) so far")
        state = LIVE.get() or {}
        calc_frames = [e.get("rects") for at, e in list(seen) if at >= t and e.get("e") == "frame"]
        box = window.box if window is not None else None
        touched = any(eyes._touches(r or [], box) for r in calc_frames) if box else False
        out(f"  · changed areas come in {state.get('rect_space', '?')} (reach {state.get('rect_reach', '?')}, "
            f"display {state.get('display', '?')}); Calculator at {list(box) if box else '?'}; "
            f"after 7: {(calc_frames or [[]])[0][:3]} → {'touches' if touched else 'MISSES'} Calculator")
        failures += ax is None and frame is None
        out(f"  {'✓' if ax is not None or frame is not None else '✗'} pressing 7: Accessibility event after "
            f"{f'{ax * 1000:.0f} ms' if ax is not None else 'none'}, screen frame after "
            f"{f'{frame * 1000:.0f} ms' if frame is not None else 'none'}")

        # 3. what watching costs
        time.sleep(1.0)
        n0 = len(seen)
        idle = _helper_cpu(eyes.proc.pid, 3.0)
        idle_events = len(seen) - n0
        out(f"  · still screen, 3 s: watcher CPU {idle:.1f}% of one core, {idle_events} event(s)")
        busy_start = time.time()
        stop = threading.Event()

        def typing() -> None:
            while not stop.is_set():
                D.actuator.press_keys(["1"])
                time.sleep(0.1)
        threading.Thread(target=typing, daemon=True).start()
        busy = _helper_cpu(eyes.proc.pid, 3.0)
        stop.set()
        busy_events = [e for t, e in seen if t >= busy_start]
        out(f"  · typing 10 keys a second, 3 s: watcher CPU {busy:.1f}%, "
            f"{sum(e.get('e') == 'ax' for e in busy_events)} Accessibility and "
            f"{sum(e.get('e') == 'frame' for e in busy_events)} frame event(s)")
        D.actuator.press_keys(["esc"])
        time.sleep(1.0)

        # 4. the screen sent with a request
        eyes.cache = None
        t0 = time.monotonic()
        text = eyes.for_request()
        cold = (time.monotonic() - t0) * 1000
        time.sleep(0.3)
        t0 = time.monotonic()
        eyes.for_request()
        warm = (time.monotonic() - t0) * 1000
        good = "(end of screen)" in text
        failures += not good
        out(f"  {'✓' if good else '✗'} screen for a request: {cold:.0f} ms when read, {warm:.1f} ms when ready "
            f"({text.count(chr(10)) - 2} lines; Haiku's own look turn costs ~1000 ms)")
        time.sleep(eyes.GAP + 1.0)
        D.actuator.press_keys(["5"])
        _until(lambda: eyes.fresh() is not None, 4.0)
        t0 = time.monotonic()
        eyes.for_request()
        refreshed = (time.monotonic() - t0) * 1000
        out(f"  · after a change the watcher re-read it by itself: next request took {refreshed:.1f} ms")

        # 5. screenshots
        from localdive.perception.screen import downscale, png_base64
        t0 = time.monotonic()
        shot = D.runtime.screen.capture(None)
        image, _ = downscale(shot.image, 1024)
        png_base64(image)
        old = (time.monotonic() - t0) * 1000
        t0 = time.monotonic()
        live = live_shot(1024)
        if live is not None:
            buffer = io.BytesIO()
            live[0].save(buffer, "JPEG", quality=85)
        new = (time.monotonic() - t0) * 1000
        failures += live is None
        out(f"  {'✓' if live is not None else '✗'} screenshot: {old:.0f} ms capturing, "
            f"{f'{new:.0f} ms from the watcher' if live is not None else 'watcher frame unavailable'}")

        # 6. reading a window that is still
        still = D.target()
        if still is not None:  # does reading the window make it report changes?
            def names_since(t: float) -> list[str]:
                got: list[str] = []
                for at, e in list(seen):
                    if at >= t and e.get("e") == "ax" and e.get("pid") == still.pid:
                        got += e.get("n") or []
                return got
            time.sleep(1.0)
            t1 = time.time()
            time.sleep(0.5)
            idle_names = names_since(t1)
            t2 = time.time()
            D.snapshot(window=still)
            time.sleep(0.5)
            out(f"  · Calculator untouched for 0.5 s sent {idle_names or 'nothing'}; "
                f"after one read of it: {names_since(t2) or 'nothing'}")
        times = LIVE.app(still.pid) if still is not None else None
        now = time.time()
        age = lambda t: f"{now - float(t):.2f} s" if t else "never"
        out(f"  · why one read or two: target {still.app if still is not None else None} "
            f"pid {still.pid if still is not None else 0} (eyes on {eyes.target_pid}); "
            f"Accessibility times {'found' if times else 'MISSING'}; layout changed {age((times or {}).get('struct_t'))} ago; "
            f"frames needed {eyes.needs_frames(still.pid) if still is not None else '?'}, "
            f"last frame over it {age(eyes.last_frame(still.box)) if still is not None else '?'} ago; "
            f"EYES set {EYES is not None}, screen {eyes.status.get('screen')}")
        t0 = time.monotonic()
        settled_snapshot()
        quiet_read = (time.monotonic() - t0) * 1000
        t0 = time.monotonic()
        D.snapshot()
        time.sleep(0.15)
        D.snapshot()
        old_read = (time.monotonic() - t0) * 1000
        out(f"  · look on a still window: {quiet_read:.0f} ms (was {old_read:.0f} ms: two reads to be sure)")

        # 7. a real watch: tell me when 42 shows
        fired: list[tuple[float, str]] = []
        engine = Watches(eyes, lambda message: fired.append((time.time(), message)))
        D.focus_target()
        D.actuator.press_keys(["esc"])
        D.actuator.press_keys(["esc"])
        time.sleep(0.5)
        armed = add_watch("appears", "42", say="42 is on screen")
        out(f"  · watch armed: {armed.get('watching') or armed.get('error')} ({armed.get('now', '')})")
        for key in ["6", "*", "7"]:
            D.actuator.press_keys([key])
            time.sleep(0.15)
        t = time.time()
        D.actuator.press_keys(["enter"])
        _until(lambda: bool(fired), 5.0)
        good = bool(fired)
        failures += not good
        out(f"  {'✓' if good else '✗'} watch fired {f'{(fired[0][0] - t) * 1000:.0f} ms after = was pressed' if good else 'never'}"
            f"{': ' + fired[0][1] if good else ''}")
        cancel_watches()
        engine.active.clear()

        # 8. Haiku with and without the screen
        url = "https://news.ycombinator.com"
        rows = []
        for label, with_screen in (("without screen", False), ("with screen", True)):
            haiku = Haiku()  # a new conversation each time: no memory of the other run
            haiku.ask("Reply with the single word: ready", out=lambda line: None)
            on_front_page = lambda: (w := D.target()) is not None and w.title == "Hacker News"
            _open(url, "Safari")
            wait_front("Safari")
            if _until(on_front_page, 6.0) is None:  # Safari kept the comments page: type the address
                D.focus_target()
                D.actuator.press_keys(["cmd", "l"])
                D.actuator.type_text(url)
                D.actuator.press_keys(["enter"])
                if _until(on_front_page, 6.0) is None:
                    out(f"  · skipped ({label}): Safari did not go back to the Hacker News front page")
                    continue
            time.sleep(1.5)
            eyes.retarget()
            out(f"› Open the comments of the top story. ({label})")
            request = "Open the comments of the top story."
            if with_screen:
                request = eyes.for_request(out, request) + request
            trace = haiku.ask(request, out)
            safari = LIVE.app(D.target().pid) if D.target() is not None else None
            if safari:
                out(f"  · Safari: {safari.get('events', 0)} Accessibility event(s) since watched")
            done = _until(lambda: (w := D.target()) is not None and "| Hacker News" in w.title, 4.0) is not None
            failures += not done
            rows.append((label, done, trace))
            haiku.stop()
        out("  | Haiku on Hacker News | result | first action s | total s | tool calls | turns |")
        out("  |---|---|---|---|---|---|")
        for label, done, trace in rows:
            first_action = trace["first_action"]
            out(f"  | {label} | {'ok' if done else 'FAILED'} | "
                f"{f'{first_action:.1f}' if first_action is not None else '-'} | {trace['seconds']:.1f} | "
                f"{trace['tools']} | {trace['result'].get('num_turns', '?')} |")
        for label, _, trace in rows:
            out(f"  {label} steps: " + " ‖ ".join(trace["steps"]))
    except Exception as exc:
        failures += 1
        out(f"  ✗ test stopped: {type(exc).__name__}: {exc}")
    finally:
        eyes.close()
        EYES = None
        D.focus_home()
    out("all good" if not failures else f"{failures} check(s) failed")
    save()
    return 1 if failures else 0


class _Keep:
    """Stands in for the speaker device: keeps the voice's audio instead of playing it."""

    def __init__(self) -> None:
        self.chunks: list[Any] = []
        self.rate = 0
        self.ended = threading.Event()

    def begin(self) -> None:
        self.chunks.clear()
        self.ended.clear()

    def enqueue(self, samples, rate: int) -> None:
        import numpy as np
        self.chunks.append(np.array(samples, dtype=np.float32))
        self.rate = int(rate)

    def end(self) -> None:
        self.ended.set()

    stop = end

    def drain(self) -> None:
        self.ended.wait(60)

    def close(self) -> None:
        pass


VOICE_PHRASES = [
    ("Open Calculator.", "⚡"),
    ("Google the weather in Paris.", "⚡"),
    ("Open YouTube and search jazz music.", "⚡"),
    ("Stop.", "stop"),
    ("Then open my email.", "follow-up"),
    ("Reply to the last message from Mom.", "🧠"),
    ("Search YouTube for Gotham Chess.", "⚡"),
]


def _apple_hears(audio16, rate: int) -> str | None:
    """What Apple's recognizer (blackbird-listen --file) makes of 16-bit mono audio, or None when it
    cannot run."""
    import tempfile
    import wave

    binary = listen_binary()
    if binary is None:
        return None
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "speech.wav"
        with wave.open(str(path), "wb") as out:
            out.setnchannels(1)
            out.setsampwidth(2)
            out.setframerate(rate)
            out.writeframes(audio16.tobytes())
        args = [str(binary), "--file", str(path), "--words", ",".join(context_words())]
        if speech_locale():
            args += ["--locale", speech_locale()]
        try:
            done = subprocess.run(args, capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
        except (OSError, subprocess.SubprocessError):
            return None
    finals = []
    for line in done.stdout.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if event.get("type") == "error":
            return None
        if event.get("type") == "final" and str(event.get("text", "")).strip():
            finals.append(event["text"].strip())
    return " ".join(finals)


def _route(text: str) -> str:
    from localdive.voice.commands import fixed_request, is_follow_up

    if fixed_request(text) == "stop":
        return "stop"
    if is_follow_up(text):
        return "follow-up"
    return "⚡" if plan(text) else "🧠"


def _same_words(a: str, b: str) -> bool:
    from difflib import SequenceMatcher

    def words(t: str) -> list[str]:
        return re.findall(r"[a-z0-9]+", t.lower().replace("-", ""))
    return SequenceMatcher(None, words(a), words(b)).ratio() >= 0.8


def voicetest() -> int:
    """The speech models without a microphone (Kokoro speaks into Moonshine), then, in a Terminal,
    the speaker and the microphone."""
    import numpy as np
    from localdive.config import load_config
    from localdive.voice import models
    from localdive.voice.audio import BLOCK, SAMPLE_RATE
    from localdive.voice.commands import fixed_request
    from localdive.voice.listener import Sentences
    from localdive.voice.setup import VoiceSetup
    from localdive.voice.tts import load_tts

    log: list[str] = []

    def out(line: str) -> None:
        print(line, flush=True)
        log.append(line)

    out(f"blackbird voice test {time.strftime('%Y-%m-%d %H:%M')}")
    config = load_config()
    setup = VoiceSetup(config)
    try:
        setup.require(["listen", "reply"])
    except Exception as exc:
        out(f"  ✗ {exc}")
        return 1
    t = time.monotonic()
    recognizer, detector = setup._load_recognizer()
    out(f"  ✓ listening models (Moonshine + Silero) loaded in {time.monotonic() - t:.1f} s")
    keep = _Keep()
    t = time.monotonic()
    reply = config.get("reply", {})
    tts = load_tts(str(reply.get("model") or models.DEFAULT_TTS), voice=reply.get("voice_name") or None,
                   player=keep)
    out(f"  ✓ voice model (Kokoro) loaded in {time.monotonic() - t:.1f} s")
    apple, apple_note = apple_speech_status()
    out(f"  {'✓' if apple else '·'} Apple's on-device recognition: "
        + (f"installed ({apple_note}), compared below" if apple else
           f"not in use ({apple_note}){' → blackbird --install-speech' if ' ' not in apple_note else ''}"))

    failures = 0
    out("  offline: Kokoro says each phrase into memory, Moonshine transcribes it")
    for phrase, want in VOICE_PHRASES:
        t = time.monotonic()
        tts.speak(phrase)
        spoken_s = time.monotonic() - t
        audio = np.concatenate(keep.chunks) if keep.chunks else np.zeros(1, np.float32)
        length = len(audio) / keep.rate
        at = np.arange(0, length, 1 / SAMPLE_RATE) * keep.rate
        audio16 = np.interp(at, np.arange(len(audio)), audio).astype(np.float32)
        lead, tail = int(0.4 * SAMPLE_RATE), int(1.5 * SAMPLE_RATE)
        stream = np.concatenate([np.zeros(lead, np.float32), audio16, np.zeros(tail, np.float32)])
        events: list[tuple[str, Any]] = []
        detector.reset()
        sentences = Sentences(recognizer, detector, lambda kind, value: events.append((kind, value)),
                              complete=lambda text: fixed_request(text) is not None)
        work = final_ms = 0.0
        stop_at = None
        for i in range(0, len(stream) - BLOCK + 1, BLOCK):
            seen = len(events)
            t1 = time.monotonic()
            sentences.feed(stream[i:i + BLOCK])
            spent = time.monotonic() - t1
            work += spent
            for kind, value in events[seen:]:
                if kind == "partial" and stop_at is None and fixed_request(value) == "stop":
                    stop_at = (i + BLOCK - lead) / SAMPLE_RATE
                if kind == "final":
                    final_ms = spent * 1000
        heard = next((v for k, v in events if k == "final" and v), "")
        route = _route(heard)
        ok = _same_words(heard, phrase) and route == want
        failures += not ok
        extra = f" · stop seen {stop_at:.2f} s into the audio" if stop_at is not None else ""
        out(f"  {'✓' if ok else '✗'} said {phrase!r} → heard {heard!r} → {route}"
            f"{' ' + ', '.join(x.label for x in plan(heard) or []) if route == '⚡' else ''}")
        out(f"      {length:.1f} s of speech · voice made it in {spoken_s:.2f} s · transcribing took "
            f"{work:.2f} s · last words {final_ms:.0f} ms{extra}")
        if apple:
            t = time.monotonic()
            heard_apple = _apple_hears((np.clip(audio, -1, 1) * 32767).astype(np.int16), keep.rate)
            if heard_apple is None:
                out("      Apple: could not run")
            else:
                same = _same_words(heard_apple, phrase)
                out(f"      Apple {'✓' if same else '✗'} heard {heard_apple!r} in {time.monotonic() - t:.2f} s")

    if not sys.stdin.isatty():
        out("  (not in a Terminal: speaker and microphone skipped)")
    else:
        out("  speaker: you should hear one sentence now")
        try:
            t = time.monotonic()
            setup.speaker().speak("Hello, blackbird can talk.")
            out(f"  ✓ spoke in {time.monotonic() - t:.1f} s (did you hear it?)")
        except Exception as exc:
            failures += 1
            out(f"  ✗ speaker: {exc}")
        out('  microphone: say "open calculator" now (listening up to 8 s; nothing will be done)')
        heard_events: list[tuple[str, Any]] = []
        loudest = [0.0]

        def on_event(kind: str, value: Any) -> None:
            if kind == "level":
                loudest[0] = max(loudest[0], float(value))
            elif kind == "partial":
                sys.stdout.write(f"\r\033[K    🎙 {value}")
                sys.stdout.flush()
            heard_events.append((kind, value))
        try:
            listener = setup.listener(on_event)
            _until(lambda: any(k == "final" and v for k, v in heard_events), 8.0)
            listener.close()
            sys.stdout.write("\r\033[K")
            heard = next((v for k, v in heard_events if k == "final" and v), "")
            if heard:
                out(f"  ✓ heard {heard!r} → {_route(heard)} · loudest level {loudest[0]:.3f}")
            elif loudest[0] < 1e-6:
                failures += 1
                out("  ✗ the microphone sent only silence: allow Terminal in System Settings → Privacy & "
                    "Security → Microphone, quit Terminal (cmd+q), open it and run this again")
            else:
                failures += 1
                out(f"  ✗ heard nothing in 8 s (loudest level {loudest[0]:.3f}): is the right microphone "
                    "selected in System Settings → Sound → Input?")
        except Exception as exc:
            failures += 1
            out(f"  ✗ microphone: {exc}")
    path = Path(SELF).with_name("selftest-voice.log")
    path.write_text("\n".join(log) + "\n")
    print(f"saved to {path}")
    return 1 if failures else 0


# ---------------------------------------------------------------- live voice


def first_sentence(text: str) -> str:
    return re.split(r"(?<=[.!?])\s", text.strip(), maxsplit=1)[0]


_SOUND: list[Any] = [0.0, False]  # when it was asked, the answer
_EARPHONES = re.compile(r"head ?(?:phone|set)|ear ?(?:phone|bud|pod)|air ?pods|\bbuds\b", re.I)
_SPEAKERS = re.compile(r"speaker|sound ?(?:bar|link|core (?:motion|mini|boost))|sonos|home ?pod|\becho\b|boom|\b(?:flip|charge|pill|xtreme|clip|go|party ?box|tv|car|receiver|stanmore|acton|woburn|emberton)\b", re.I)


class Sounds:
    """What Core Audio tells about programs and devices. Numbers name things; 1 is the Mac itself."""

    def __init__(self) -> None:
        import ctypes
        self.c = ctypes
        self.audio = ctypes.CDLL("/System/Library/Frameworks/CoreAudio.framework/CoreAudio")

    def _read(self, thing: int, name: bytes, scope: bytes, room: Any) -> int:
        size = self.c.c_uint32(self.c.sizeof(room))
        where = (self.c.c_uint32 * 3)(int.from_bytes(name, "big"), int.from_bytes(scope, "big"), 0)
        return size.value if self.audio.AudioObjectGetPropertyData(self.c.c_uint32(thing), where, 0, None, self.c.byref(size), self.c.byref(room)) == 0 else 0

    def many(self, thing: int, name: bytes, scope: bytes = b"glob") -> list[int]:
        room = (self.c.c_uint32 * 256)()
        return list(room[:self._read(thing, name, scope, room) // 4])

    def one(self, thing: int, name: bytes, scope: bytes = b"glob") -> int:
        room = self.c.c_uint32(0)
        return room.value if self._read(thing, name, scope, room) else 0

    def name(self, thing: int) -> str:
        import CoreFoundation, objc
        room = self.c.c_void_p(0)
        if not self._read(thing, b"lnam", b"glob", room) or not room.value:
            return ""
        text = objc.objc_object(c_void_p=room.value)
        words = str(text)
        CoreFoundation.CFRelease(text)  # (it was handed over, to be let go of here)
        return words


def in_your_ears(core: Any, device: int, inside: bool = False) -> bool:
    """Does what plays there reach your ears only? The jack and a USB headset tell what they are (speakers on the jack cannot be told from headphones).
    Bluetooth ones have all sorts of names ("WH-1000XM5"): headphones, unless the name is a speaker's."""
    told = lambda code: int.from_bytes(code, "big")
    kind = core.one(device, b"tran")
    if kind == told(b"grup") and not inside:  # several devices played to at once
        parts = [part for part in core.many(device, b"agrp") if core.many(part, b"stm#", b"outp")]
        return bool(parts) and all(in_your_ears(core, part, True) for part in parts)
    if core.one(device, b"ssrc", b"outp") == told(b"hdpn") or any(core.one(stream, b"term") in (0x302, 0x402, told(b"hdph")) for stream in core.many(device, b"stm#", b"outp")):
        return True
    name = core.name(device)
    return bool(_EARPHONES.search(name)) or kind in (told(b"blue"), told(b"blea")) and bool(name) and not _SPEAKERS.search(name)


def sound_heard(core: Any, mine: set[int]) -> bool:
    for program in core.many(1, b"prs#"):
        if core.one(program, b"piro") and core.one(program, b"ppid") not in mine:
            devices = core.many(program, b"pdv#", b"outp") or [core.one(1, b"dOut")]
            if not all(in_your_ears(core, device) for device in devices):
                return True
    return False


def sound_playing() -> bool:
    """Does another program play sound now that the microphone can hear? (Core Audio's list of programs; needs no permission.) Not
    through headphones: two of your sentences were left out for that (2026-12-24)."""
    if time.monotonic() - _SOUND[0] < 1.0:
        return _SOUND[1]
    try:
        playing = sound_heard(Sounds(), {os.getpid(), os.getppid()})
    except Exception:  # then nothing you say is left out
        playing = False
    _SOUND[:] = time.monotonic(), playing
    return playing


class Printer:
    """Thread-safe lines for the Terminal, plus one line that shows what you say as you say it.
    With a log path, every line also goes there with the time of day."""

    def __init__(self, log: Path | None = None) -> None:
        self.lock = threading.Lock()
        self.partial = False
        self.log = log.open("a", encoding="utf-8") if log else None  # every session, not just the last

    def line(self, text: str) -> None:
        with self.lock:
            if self.partial:
                sys.stdout.write("\r\033[K")
                self.partial = False
            print(text, flush=True)
            if self.log:
                stamp = time.strftime("%H:%M:%S") + f".{int(time.time() * 10) % 10}"
                whole = getattr(text, "what", {}).get("text", "") if getattr(text, "what", {}).get("kind") == "step" else ""
                self.log.write(f"{stamp} {re.sub(chr(27) + r'\[[0-9;]*m', '', text)}{'  = ' + whole if len(whole) > 110 else ''}\n")
                self.log.flush()

    def only_log(self, text: str) -> None:
        with self.lock:
            if self.log:
                self.log.write(f"{time.strftime('%H:%M:%S')}.{int(time.time() * 10) % 10} {text}\n")
                self.log.flush()

    def live(self, text: str) -> None:
        with self.lock:
            sys.stdout.write(f"\r\033[K  \033[2m🎙 {text[-110:]}\033[0m")
            sys.stdout.flush()
            self.partial = True

    def clear(self) -> None:
        with self.lock:
            if self.partial:
                sys.stdout.write("\r\033[K")
                sys.stdout.flush()
                self.partial = False


def speakable(text: str) -> str:
    """A reply without markdown, as it should sound."""
    text = re.sub(r"`([^`]*)`", r"\1", text)
    text = re.sub(r"[*_#>\"“”]+", "", text)  # (the voice leaves out a word with a quotation mark on it)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    return " ".join(text.split())


CORRECTION = re.compile(r"^(?:no|nope|not that|wait|actually|instead|sorry|cancel that|scratch that|"
                        r"forget (?:it|that)(?! (?:i|my|we|our|i['’]\w+)\b)|never ?mind|change of plans?)\b", re.I)
WAKE = re.compile(r"^(?:(?:hey|hi|hello|ok|okay)[\s,]+)*(?:blackbird|black bird)\b[\s,.!?]*", re.I)
_ADDRESSED = re.compile(rf"^(?:(?:{CLAUSE_VERBS})\b|new tab|next|back|forward|volume|louder|quieter|"
                        r"page (?:up|down)|full ?screen|(?:what|which|who|where|when|how|why)\b|"
                        r"(?:can|could|would|will) you\b|tell me\b)", re.I)


_GREETING = re.compile(r"\W*(?:(?:hello|hi|hiya|hey|howdy|namaste)(?: there)?|good (morning|afternoon|evening))(?:[\s,.!]+(?:hello|hi|hey|there|again|black ?bird))*\W*", re.I)
_ASKS_WORDS = re.compile(r"\b(?:write|say|type|text|message|mail|e-?mail|reply|answer|subject|title|name|called?|word|words|translate|search|look up)\b", re.I)


def greets(text: str) -> str:
    """What to say back to a greeting and nothing else: one word.
    "" for all else: "hello, open Notes" and "hi, how are you?" ask for something."""
    m = _GREETING.fullmatch(text)
    return "" if not m else f"Good {m.group(1).lower()}" if m.group(1) else "Hello"


_HUSH = re.compile(r"(?:shut up|be quiet|quiet|hush|shush|silence|stop talking|stop speaking|shut it|enough talking)"
                   r"(?: please| now)?", re.I)
_HESITATES = re.compile(r"\W*(?:u+h+m*|u+m+|h+m+)\W*", re.I)
_FILLER = {"it", "that", "this", "the", "a", "an", "um", "uh", "hmm", "so", "and", "of"}
_QUESTION = re.compile(r"(?:(?:what|which|who|whose|where(?! it (?:says|said)\b)|when(?! (?:it|that|this|he|she|they|you|i|we|the \w+) [^?]*,)|why|how(?! about\b)|is|are|was|were|do (?:you|i|we|they|any)|does|did|has|have (?:you|i|we|they|any)|tell me|read|"
                       r"count|explain|summari[sz]e|describe|find out)\b|check (?!(?:it|this|that|them|all|off)$|.*\b(?:box|boxes|checkbox(?:es)?|option|item)\b))", re.I)
_ASKS_TOO = re.compile(r"[,;]?\s*\b(?:and|then)\s+(?:please |also |then )*(?:tell me|let me know|read|count|summari[sz]e|explain|describe|find out|say (?:what|which|who|when|where|how|why)|"
                       r"see (?:if|whether|what)|check (?:if|whether|what|which|who|when)|what|which|who|when|where|how|why)\b", re.I)


def worth_saying(reply: str, request: str, trace: dict[str, Any]) -> bool:
    """Speak questions, answers and problems; not "Opened a new tab." (2026-12-21: nearly every
    spoken confirmation was talked over)."""
    did = any(step.startswith("act") and step != "act that was all" for step in trace.get("steps") or [])
    return reply.rstrip().endswith("?") or not did or not trace.get("ok", True) \
        or bool(_QUESTION.match(bare_command(request)) or _ASKS_TOO.search(request))


_QUICK = re.compile(r"(?:(?:open|create|make)(?: a| another)? new tab|open (?:a|another) tab|new tab|"
                    r"close (?:the |this |that )?(?:tab|window)|scroll (?:up|down)|volume (?:up|down)|"
                    r"(?:un)?mute|(?:next|previous) tab|refresh(?: the)?(?: page)?|reload(?: the)?(?: page)?|"
                    r"undo|redo|select all|zoom (?:in|out)|full ?screen|page (?:up|down))", re.I)


def _could_go_on(name: str) -> bool:
    """Is this app or site name the start of a longer one? ("google" → "google chrome")"""
    name = name.lower().strip()
    return any(k.startswith(name + " ") for k in list(SITES) + list(APPS) + list(BROWSERS) + list(APP_ALIASES))


def end_pause(text: str) -> float:
    """Seconds of silence after which this sentence is complete (Apple's draft words already come
    ~0.5 s after you say them). A complete command needs only a breath; a search query, an app
    name that could go on ("open Google" … "Chrome") or a request for Haiku waits longer."""
    last = (split_clauses(text) or [""])[-1]
    if not last or unfinished(last) or incomplete(last):
        return AppleEars.PAUSE
    if bare_command(last).lower() == "close":  # "close" … "the tab" closed two tabs (17:50)
        return 0.8
    if complete_short_command(last) or moves_in(text):
        return 0.3
    if greets(text):
        return 0.6  # ("Hello" … "open Notes")
    try:
        steps = parse(last)
    except Exception:
        steps = None
    if not steps:
        return AppleEars.PAUSE
    if any(st.kind == "type" for st in steps):
        return 1.0  # a message you dictate has breaths in it
    if any(st.kind == "search" for st in steps) or "search" in " ".join(st.label for st in steps):
        return 0.6
    m = re.match(r"^(?:open|launch|start|go to|visit|switch to)\s+(?:the |my )?(.+)$", bare_command(last), re.I)
    if m and _could_go_on(m.group(1)):  # 19:51: "Can you open Google" went before "Chrome"
        return 1.2
    return 0.35


_A_NAME_COMES = re.compile(r"\b(?:to|for|with|from|the|a|an|my|called|named)\W*$", re.I)


# Commands that stay right whatever is said after them ("new tab" ... "and search for cats"). "Mute", "go back" and "open Safari" are none.
_WHATEVER_FOLLOWS = re.compile(r"(?:open )?(?:a )?new (?:tab|game)|close (?:this|the|that|the current) (?:tab|window|page)|clear (?:it|that|everything|this|the screen)|(?:underline|bold) (?:it|that|this)|"
                               r"(?:pause|resume) (?:it|the (?:video|music|song))|skip (?:the |this )?ads?|(?:go )?full ?screen|(?:minimi[sz]e|hide|maximi[sz]e) (?:it|this|(?:this|the) window)", re.I)


def voice_pause(text: str) -> float:
    """end_pause for Whisper's ears, which know when your voice really stopped (Apple's words come
    ~0.5 s later, so end_pause's times had that on top)."""
    from localdive.voice.commands import fixed_request, yes_or_no

    if fixed_request(text) or yes_or_no(text) is not None or _HUSH.fullmatch(bare_command(text)):
        return 0.15
    pause = end_pause(text)
    if pause == AppleEars.PAUSE and _A_NAME_COMES.search(text) and unfinished(text):  # "Send a message to" … "Miguel": read alone, the name was "M again."
        return 2.0
    if pause == AppleEars.PAUSE:
        return WhisperEars.PAUSE
    if pause in (0.3, 0.35) and _WHATEVER_FOLLOWS.fullmatch(bare_command(text).strip(" .,!?")):
        return 0.27
    # (0.27 and 0.33 for all of them was tried on 2026-12-29: "mute" ... "the tab" silenced the Mac, "go back" ... "to the first tab" left the page)
    return {0.3: 0.35, 0.35: 0.45, 0.6: 0.7, 1.0: 1.3, 1.2: 0.8}.get(pause, pause)


def complete_short_command(text: str) -> bool:
    """A command that is whole as said ("close tab"), so a short pause ends the sentence."""
    t = _LEAD.sub("", text.strip()).strip(" ,.!?")
    return bool(_QUICK.fullmatch(t))


def meant_for_me(text: str) -> bool:
    """Is this sentence said to blackbird, not a video playing aloud or someone in the room?

    Yes when it starts like a command ("open …", "close this tab", "search …"), a question to the
    computer ("what …", "can you …"), a change of mind, stop, yes/no, or with "blackbird". With a
    video playing aloud, half of what was heard came from there, and Haiku answered every line.
    """
    from localdive.voice.commands import fixed_request, yes_or_no

    t = _LEAD.sub("", text.strip()).strip(" ,.!?")
    t = re.sub(r"^(?:(?:hey|hi|hello|yo|okay|ok)\b[\s,]*)+", "", t, flags=re.I)  # "Hey, can you open …"
    return bool(t) and bool(WAKE.match(t) or _ADDRESSED.match(t) or CORRECTION.match(t)
                            or fixed_request(t) or yes_or_no(t) is not None or plan(t))


TYPED: dict[str, Any] = {"text": "", "at": 0.0, "app": ""}
"""The last text typed for you, while nothing else has happened since: the next sentence may go on
from it."""
WROTE: dict[str, Any] = {"text": "", "at": 0.0, "app": "", "sent": False, "all": ""}
"""The last text typed for you, whatever has happened since: the "that" of "why did you type that?". (TYPED is empty after any
other step, so Claude did not know what they meant and asked.) all: with what was typed there before it and not sent."""
_THEN = re.compile(r"\b(?:then|after that|afterwards)\b\W*$", re.I)
_TRAILS = re.compile(r"\b(?:and|then|or|to|the|a|an|for|with|of|in|on|my|at|from|about|basically|is|are|was|were|that|"
                     r"which|who|want|like|because|so|if|but|also|i|we|(?<!are )(?<!to )(?<!for )(?<!with )(?<!see )(?<!love )(?<!thank )you|they|it's|by|as|into|than|will|can|have|"
                     r"need|be|not|very|really|just)[\s,]*$|,\s*$", re.I)
_ABOUT_TEXT = re.compile(r"(?:(?:that(?:'s| is| was)|this is|it(?:'s| is)) (?:wrong|not|good|fine|enough|it|all|done|"
                         r"right|correct|perfect|great)\b|i (?:said|meant|mean|didn't|did not)\b|thanks?\b|thank you|"
                         r"good (?:night|job)|gn\b|hello$|hey\b|(?:the|this|that) (?:last|first|next) )", re.I)


def wrote(text: str, sent: bool = False) -> None:
    window = D.target()
    app = window.app if window is not None else ""
    before = WROTE.get("all", "") if not WROTE["sent"] and WROTE["app"] == app and time.monotonic() - WROTE["at"] < 600 else ""
    WROTE.update(text=text, at=time.monotonic(), app=app, sent=sent, all=f"{before} {text}".strip()[-20000:])


def typed(text: str) -> None:
    wrote(text)
    TYPED.update(text=text, at=time.monotonic(), app=WROTE["app"], left="")


def in_own_words(request: str, wrote: str) -> bool:
    """Did Haiku type what the person said, or a text it made up? Only the first goes on with the next sentence."""
    said, words = set(_bare(request.split())), _bare(wrote.split())
    return bool(words) and sum(word in said for word in words) >= 0.6 * len(words)


_ON_TEXT = re.compile(r"(?:use|underline|bold|make|give|sign|add|change|replace|remove|delete|take out|put|rewrite|rephrase|shorten|translate|capitali[sz]e|highlight|"
                      r"italici[sz]e|set|turn|convert|fix|correct|insert|swap|move|colou?r)\b.*\b(?:words?|text|haiku|poem|paragraphs?|sentences?|lines?|letters?|e-?mail|mail|message|subject|title|"
                      r"heading|fonts?|bullets?|comma|colon|period|question mark|emoji|quotes?|spelling|typo|signature|bigger|smaller|red|blue|green)\b", re.I)


# "Delete everything": the text that was just typed, when nothing else stands in the field (_take_out); else Claude asks what is meant.
_ALL_OF_IT = re.compile(r"(?:delete|clear|erase|remove) (?:everything|(?:it|this|that) all|all(?: of (?:it|this|that|the text))?|(?:all )?the (?:whole |entire )?text)(?: (?:here|there|in (?:the|that|this) (?:box|chat|field)))?", re.I)
# What is said to an assistant just as well as to blackbird: "make it a bit smoother and add more color", "like the one we did before", "who is it for".
_ALSO_TO_IT = re.compile(r"(?:like|make|do|work|use|add|create|build|improve|polish|keep|try|give it|who|what|why|how|when|which|where)\b", re.I)


def asks_of_the_mac(text: str) -> bool:
    """ "What time is it", "make the window bigger", "what does this page say": said to blackbird, also while a text for an assistant stands there."""
    return bool(_OF_A_COMPUTER.match(text) or re.match(r"(?:why|what|how|when|where|which|who)\b.{0,20}\byou\b", text, re.I) or re.search(r"\b(?:tabs?|windows?|desktops?|screen|volume|louder|quieter|brightness|battery|wi-?fi|bluetooth|music|playing|cursor|clipboard|blackbird|"
                                                       r"what (?:time|day|date)|this (?:page|chat|site|app)|my (?:name|mac|mails?|e-?mails?|calendar))\b", text, re.I))


def waits_for_more() -> bool:
    """Is a text for an assistant (Claude, ChatGPT ...) in the field in front, unsent, with the cursor still right after what was typed last? Then what is said next goes on with it.
    (2026-12-31: one such sentence a day went to Claude, which typed it after 2 to 14 s.)"""
    return bool(_ASSISTANT.search(" ".join(in_front()))) and bool(ends := TYPED["text"][-60:].strip()) and MAC.stands_there(ends) is True


def dictation(text: str, after: str | None = None) -> str | None:
    """What to type when this sentence goes on from the text typed just before, else None.

    2026-12-21 23:07: after "type I want to make a new company", each of the next three sentences
    ("in that I want to basically", "make an AI plus software related company") went to Haiku, 4 s
    each, which clicked, retyped and rewrote. Anything that could be a command, a question or a remark
    about the text still goes to Haiku; after a sentence that broke off ("… I want to basically") a
    command word is just the next word. after: text that is still being typed (it goes on from that).
    """
    from localdive.voice.commands import fixed_request, yes_or_no

    if after is None and (not TYPED["text"] or (ago := time.monotonic() - TYPED["at"]) > 20 and not (ago < 90 and waits_for_more())):
        return None
    before = TYPED["text"] if after is None else after
    said = " ".join(text.split())
    bare = bare_command(said)
    if after is None and ago > 20 and len(said.split()) < 4:  # (a word or two after a while may be anything)
        return None
    if not bare or fixed_request(said) or yes_or_no(said) is not None or CORRECTION.match(said) \
            or WAKE.match(said) or _ABOUT_TEXT.match(bare) or _HUSH.fullmatch(bare) or incomplete(said) or _ENDS_TYPING.fullmatch(_clause(said)):
        return None
    broke_off = bool(_TRAILS.search(before)) or after is None and bool(TYPED.get("left"))
    if re.match(r"(?:(?:can|could|would|will) you|please)\b", said, re.I):
        return None
    if not broke_off and (len(said.split()) < 2 or _ADDRESSED.match(bare) and not (_ALSO_TO_IT.match(bare) and len(said.split()) > 2 and not asks_of_the_mac(bare) and waits_for_more())):
        return None
    if any(plan(clause) for clause in split_clauses(said)):
        return None
    if not broke_off and _ON_TEXT.match(bare) and (_MAIL.search(where := " ".join(in_front())) or re.search(r"\b(?:docs?|word|pages|notes|textedit)\b", where, re.I)):
        return None  # "Underline every Blackbird in the email": about the text, not more of it
    window = D.target()
    if after is None and (window is None or window.app != TYPED["app"]):
        return None
    return said if before[-1:].isspace() else f" {said}"


_TYPE_WORD = re.compile(r"^(?:(?:please|now|also|then|and|so|okay|ok|just|can you|could you)\b[\s,]*)*(?:type|write down|dictate|enter text|"
                        r"write(?=(?:(?: that)?\s*:|,| that,(?= (?:i|we|you|he|she|they|it|there)\b))\s*(?!(?:me |us )?(?:an?|some|another) )\S|"
                        r"\s+(?:hello|hi|hey|dear|good (?:morning|afternoon|evening))\b(?!-| (?:world|(?:\w+ )?(?:to|in|on)|(?:messages?|texts?|wishes|greetings?|e-?mails?|notes?|cards?|posts?|speech|(?:diary )?entry))\b)))\b"
                        r"(?: (?:in(?! (?:the|my|your|this|that|a|an|\d+|one|two|three|four|five|love|progress|case|short|general|fact|order|time)\b)|out(?! of\b))\b)?(?: that\s*(?=[,:])|(?<!write) " + _THAT_SAYS + r")?[,.:;!]*(?:\s+|$)", re.I)
# "Type what I say", "type and send the things that I'm saying": you are about to dictate, and these are not the words to type
# (2026-12-25, 11:46:20: "the things that I'm saying. The. The. The." stood in a chat, and was sent)
_WHAT = r"(?:what(?:ever)?|everything|anything|every (?:single )?(?:word|thing|sentence)|all(?: of)?(?: the| my)?(?: things?| words?| stuff| sentences?)?|(?:the |my |these |those )?(?:things?|words?|stuff|text|sentences?))"
_I_SAY = (r"(?:I|we)(?:['’](?:m|re|ll)| am| are| will)?(?: (?:just|now|then|gonna|going to|about to|want to|have to))* "
          r"(?:say(?:ing)?|speak(?:ing)?|tell(?:ing)?(?: you)?|dictat(?:e|ing)|talk(?:ing)?(?: about)?)\b")
_AS_SAID = (r"(?:[.,]? (?:and |then )*(?:send|submit)(?: it| that| this| them)?|[.,]? (?:and |then )+(?:press|hit) (?:enter|return)|,? (?:right now|now|next|here|there|aloud|out loud|please|for me|to you|from (?:now|here) on|word for word|exactly|(?:in|into) (?:it|here|there|this|that)|"
            r"until I (?:say|tell you)(?: to)?(?: stop)?(?: typing)?))*")
_ONLY = r"(?:(?:exactly|only|just) )*"
_DICTATION = re.compile(
    r"\s*(?:(?:please|now|also|then|and|so|okay|ok|just|hey|blackbird|can you|could you|will you|would you|I (?:just )?(?:want|need|would like) you to|I['’]d like you to|"
    r"you (?:can|should|have to|need to)|let['’]?s|start|begin|keep|go ahead and)\b[\s,]*)*"
    r"(?:(?:type|typing|write|writing|dictate|enter)(?: (?:down|out|in|exactly|only|just))*(?:[.,]? and (?:then )?(?:send|submit)(?: it)?)?(?: for me)?[.,]? "
    rf"{_ONLY}(?:{_WHAT}(?: that| which)? {_I_SAY}{_AS_SAID}(?=\W*$|\s*[.!?:;,…])|(?:while|as|when) {_I_SAY}{_AS_SAID}(?=\W*$|\s*[.!?:;…]))|"
    rf"(?:start|begin|take|turn on|switch on) (?:a |the )?(?:dictation|dictating|typing)(?: mode)?{_AS_SAID}(?=\W*$|\s*[.!?:;…]))", re.I)
_AND_SEND = r"(?:,? ?and (?:then )?(?:send|submit)(?: it)?\b[.,]?\s*)"
_MAY_BE_DICTATION = re.compile(rf"{_AND_SEND}?(?:(?:exactly|only|just|every(?: single)?)\b\s*)*(?:{_WHAT}(?: that| which)?(?: (?:I|we)\b[\w'’]*(?: [\w'’]+){{0,3}}"
                               r"(?: (?:right|now|from|here|on|until|and|then|send|it|press|hit|enter|please|word|for|exactly|out|loud|aloud|in|there|I|say|tell|you|to|stop)\b)*)?)?[\s.,…]*", re.I)  # "the things that I'm" …
# you paused in the middle of it: "type and send the things that" … "I'm saying"
_BREAKS_OFF = re.compile(rf"(?:{_AND_SEND}{_ONLY}{_WHAT}|{_AND_SEND}?{_ONLY}(?:what(?:ever)?|{_WHAT} (?:that|which)|{_WHAT}(?: that| which)? (?:I|we)(?:['’](?:m|re|ll)| am| are| will)?"
                         r"(?: (?:just|now|gonna|going|about|going to|about to|want to|have to))*))[\s.,…]*", re.I)
_END_IT = (r"(?:(?:can|could|will|would) you |you (?:can|may) |I (?:just )?(?:want|need) you to )?(?:please |just |now )?"
           r"(?:(?:stop|end|quit) (?:the |my |your )?(?:typing|dictating|writing|dictation)|finish (?:the |my )?(?:typing|dictating|dictation)(?! (?:it|for me)\b))"  # ("finish writing it" is a task)
           r"(?: (?:now|please|mode|it|for me|what I(?:['’]?m)? say(?:ing)?))*")
_ENDS_IT = re.compile(_END_IT, re.I)
_THATS_ALL = (r"(?:(?:okay|ok|alright|all right)[\s,.!]+)+(?:(?:and|now|so)[\s,]+)?(?:that['’]?s (?:it|all|enough)|that (?:is|will be|would be) (?:it|all|enough)|(?:that['’]?s )?enough|stop|(?:i['’]?m |we['’]?re )?(?:done|finished))"
              r"(?:[\s,]+(?:now|for now|there|here|typing|writing|searching|it|please|thanks|thank you))*")
_CLEAR_END = re.compile(rf"[\s,.;!?]+{_THATS_ALL}[\s.!]*$", re.I)
_AND_STOP = re.compile(r"[\s,.;]+(?:(?:and|then)\s+)+stop(?: there| here| it| searching| then)?[\s.!]*$", re.I)


def says_its_over(sentence: str) -> bool:
    """ "Okay, that's enough.", "Blackbird, stop typing.": the text you dictate ends here. "That's it." alone may be a part of it."""
    said = WAKE.sub("", sentence.strip()).strip(" ,.;!?") if WAKE.match(sentence.strip()) else sentence.strip(" ,.;!?")
    return bool(re.fullmatch(_THATS_ALL, said, re.I) or re.fullmatch(r"(?:that['’]?s )?enough (?:typing|writing|dictating|dictation)(?: (?:now|for now|please|thanks))*", said, re.I) or _ENDS_IT.fullmatch(said))


def without_its_end(text: str) -> str:
    """ "search for the weather in Delhi, okay stop" -> "search for the weather in Delhi"."""
    if (m := _CLEAR_END.search(text) or _STOP_DICTATION.search(text) or not re.match(r"\W*(?:type|write|dictate|enter)\b", text, re.I) and _AND_STOP.search(text)) and len(text[:m.start()].split()) > 1:
        return text[:m.start()].rstrip(" ,;")
    return text


# About the typing itself: rather said to blackbird than dictated. Claude, who sees the text, decides.
_ABOUT_TYPING = re.compile(r"(?:(?:no|hey|wait|oh|but|okay|ok|sorry|stop|blackbird)[\s,.!]+)*(?:why (?:did|are|do|would) you (?:type|typing|write|writing)\b.*|(?:don['’]?t|do not) (?:type|write) (?:this|that|it|everything|anything|what)\b.*|"
                           r"I (?:didn['’]?t|did not) (?:say|mean|ask (?:you )?(?:to|for)|want (?:you )?to (?:type|write)) (?:that|this|it|type|write)\b.*|that['’]?s not what I (?:said|meant)\b.*|you (?:typed|wrote|misheard|heard)\b.*\b(?:wrong|twice|too much|again|that|me)|"
                           r"(?:wait|no|stop)(?:[\s,.!]+(?:wait|no|stop))+|that (?:word|line|sentence|part) (?:is|was) (?:wrong|not right)\b.*|(?:not (?:that|this)[\s,]+)?I (?:said|meant)\b.{1,40}\bnot\b.{1,40})[\s.!?]*", re.I)
_LAST_BIT = re.compile(r"(?:delete|clear|erase|remove|undo|take (?:back|out|away)) (?:the |my )?last (?:word|line|sentence|part|bit)", re.I)
_ASSISTANT = re.compile(r"\b(?:claude|chat ?gpt|codex|cursor|gemini|copilot|perplexity|grok|deepseek|terminal|visual studio code|xcode)\b", re.I)


def about_typing(sentence: str) -> bool:
    return bool(_ABOUT_TYPING.fullmatch(sentence.strip())) and len(sentence.split()) <= 14


def typing_note(ask: str) -> str:
    """For Claude: what stands in the field from the dictation this may be about."""
    if not about_typing(ask):
        return ""
    if not TYPED["text"] or time.monotonic() - TYPED["at"] > 90:
        ago = time.monotonic() - WROTE["at"]
        if not WROTE["text"] or ago > 600:
            return ""
        return (f"({f'{ago:.0f} seconds' if ago < 100 else f'{ago / 60:.0f} minutes'} ago you typed {WROTE['text'][-600:]!r} into {WROTE['app'] or 'the field in front'}"
                f"{' and pressed Enter' if WROTE['sent'] else ''}. They mean that, and it is not what they wanted. Put it right at once, without asking: if it still stands there, take out what they did not want "
                "(select last \"...\", then press backspace), nothing else of the text, or put in its place what they say they meant, with last=true and without a word. "
                "Only if it has been sent or is gone: say in a few words what you had heard.)\n")
    return (f"(They are dictating into {TYPED['app'] or 'the field in front'}, and this has been typed so far: {TYPED['text'][-600:]!r}. Then they said {ask!r}. Were they speaking to you about the typing? Then put the text right at once, without asking "
            "(select last \"...\", then type or press backspace) or stop, with last=true and without a word. Or is it one more sentence for whoever the text is for? Then type it, exactly so, after a blank.)\n")
_NEW_LINE = re.compile(r"(?:new|next) (?:line|paragraph)", re.I)
_STOP_DICTATION = re.compile(rf"(?:^|[.!?,;]\s*|\b(?:and|then|now|okay|ok|please)[\s,]+){_END_IT}\W*$", re.I)


def takes_dictation(text: str) -> bool:
    """Does this ask for dictation, and for nothing else?"""
    return bool(m := _DICTATION.match(text)) and not re.search(r"\w", text[m.end():])


def breaks_off(text: str) -> bool:
    """ "Type and send the things that" …: did you stop in the middle of asking for dictation?"""
    return bool(m := _TYPE_WORD.match(text)) and bool(_BREAKS_OFF.fullmatch(text[m.end():]))


def goes_on_typing(command: str, mode: str) -> bool:
    """Said while you dictate (mode: "text", or "send" when it goes on after "send it"): is this done, and the next sentence is text again?"""
    clause = _clause(command)
    if re.match(r"(?:send|submit)\b", bare_command(clause), re.I) or send_heard(clause):
        return mode == "send"
    return bool(_NEW_LINE.fullmatch(clause) or mode and _ENDS_TYPING.fullmatch(clause) and not re.match(r"stop|cancel", clause, re.I))


_AND_THEN = re.compile(r"[\s,.;]*\b((?<!\bevery now )and then(?=\s*(?:\.{2,}|…))|(?<!\bnow )and then|and(?=\s*(?:\.{2,}|…)))[\s,.…]*$", re.I)  # you broke off there: the start of what comes next
_THEN_ENTER = re.compile(r"[\s,.;!?]*(?:\b(?:and|then|and then)\b[\s,]*)?(?:press|hit) (?:the )?(?:enter|return)(?: key)?[\s.!]*$", re.I)
_THEN_SEND = re.compile(r"[\s,.;!?]*\b(?:and|then|and then) (?:send|submit)(?: it| this| that)?[\s.!]*$", re.I)
_OR_TEXT = re.compile(r"\b(?:i|we|you|he|she|they|it)(?:['’](?:ll|m|re|ve|d)| (?:will|can|could|should|would|must|might|may|am|are|have|had|need|want))\b|"
                      r"\b(?:please|let me|let us|let's|to|don't|do not|then|and|first)\s+[\w']+(?:\s+[\w']+){0,5}$|"
                      r"^(?:kindly |just )?(?:can|could|would|will|should|did|do|have) (?:you|we|i|they|he|she)\b|"
                      r"^(?:kindly\b|(?:check|review|sign|fill|take|record|read|finish|make|write|get|pay|pack|print|scan|copy|complete|update) (?:in |out |up )?(?:it|this|that|the|a|my|your|our)\b)", re.I)  # "I'll finish it and send it": the text itself?
_TELLS_IT = re.compile(r"(?:,|\band)\s+(?:tell|ask|wish|thank|remind|invite|congratulate) (?:him|her|them|everyone|everybody|about)\b|\bwith (?:a|an|some) (?:\w+ )?(?:smiley|emoji|heart|face)\b|"
                       r"\b(?:messages?|wishes|texts?) for\b|\bin (?:spanish|german|french|italian|japanese|chinese|hindi)$", re.I)  # "write hi Sam and tell him that dinner is at eight"
_ENDS_TYPING = re.compile(r"(?:press|hit|click|tap)(?: on)? (?:the )?(?:enter|return|send|submit)(?: key| button)?|"
                          r"send(?: it| this| that| the (?:message|mail|e-?mail))?(?: now)?|submit(?: it| this| that)?|undo(?: it| that| this)?|"
                          r"(?:delete|clear|erase|remove) (?:it|this|that|everything|all(?: of)?(?: it| this| that)?|the last (?:word|line|sentence))|"
                          r"select all|stop(?: it| typing| dictating| writing| dictation)?|cancel(?: it| that)?", re.I)
_ASKS = re.compile(rf"(?:{CLAUSE_VERBS}|change|use|try|give|get|keep|let|edit|fix|highlight|underline|bold|insert|replace|rewrite|shorten|translate|"
                   r"summari[sz]e|explain|compare|list|count|sort|filter|pick|drop|crop|resize|rotate|paint|colou?r|upload|attach|install|update|export|"
                   r"import|convert|e-?mail|mail|archive|bring|message|remind|schedule|cancel|accept|decline|join|leave|follow|unfollow|comment|react|post|publish|submit|"
                   r"apply|hover|wait|continue|finish|solve|calculate|work out|figure out|ask|say|note|organi[sz]e|clean|empty|eject|connect|disconnect|"
                   r"enable|disable|describe|arrange|rearrange|group|align|double|triple|stop|dictate|enter|clear|erase|swap|split|merge|combine|"
                   r"what|which|who|whose|where|when|why|how|is|are|do|does|did|has|have|should|"
                   r"i want|i wanna|i need|i(?:'d| would) like|let'?s|there should|it should|they should|you should|you need to|you can|"
                   r"new tab|next|back|louder|quieter)\b", re.I)


def asks(clause: str) -> bool:
    """Does this sentence ask for something by itself ("make it red"), or does it only say more about another one ("the one with
    the hat", "I don't like the black hat")?"""
    return bool(_ASKS.match(bare_command(clause)) or WAKE.match(clause.strip()) or plan(clause))


_ALSO = re.compile(r"^(?:(?:and|then|so|but|now|also|hey|okay|ok|please|kindly|just|blackbird)\b[\s,]*)+", re.I)
_PARTS = re.compile(r"[.!?;:]+\s+|,\s+|\s+(?=(?:so|then)\b)|\s+(?=and also\b)", re.I)
_CAN_YOU = re.compile(r"(?:can|could|will|would) you\s+(?!(?:all|believe|imagine|see|hear|guess|tell us|share your|still)\b)", re.I)
_IT = r"(?:it|this|that|them|these|those|him|her)\b"
_SOUND_OF = r"(?:music|song|track|video|film|movie|clip|sound|audio|timer|recording|playback|game|clock|volume|brightness)"
_OF_A_COMPUTER = re.compile(
    rf"(?:(?:take|snap|make) (?:a|an|the|another|one more|some) (?:\w+ )?(?:photo|picture|pic|screenshot|selfie|recording)s?\b|"
    rf"(?:play|pause|stop|skip|mute|unmute|resume|restart|rewind|record|start|reduce|increase|raise|lower) (?:{_IT}|a song|some music|something by|music|my \w+|the (?:next|last|previous)\b|(?:the|this|that) (?:\w+ )?{_SOUND_OF}\b)|"
    rf"(?:pause|unmute|unpause|scroll|rewind)\b|(?:go|skip|jump) (?:back|forward|ahead|to the (?:next|last|previous|start|beginning|end|top|bottom))\b|(?:slow|speed) {_IT}(?: down| up)|"
    rf"turn (?:(?:{_IT}|the {_SOUND_OF}) )?(?:up|down|on|off)(?: the (?:volume|sound|music|brightness|video|lights?|wi-?fi|bluetooth))?(?: (?:a (?:bit|little)|please|now))*\W*$|turn (?:on|off) the lights?\b|"
    rf"(?:start|set|stop) (?:a|an|the|my|another) (?:[\w-]+ ){{0,3}}(?:timer|alarm|reminder|stopwatch|recording)\b|(?:start|stop) recording\b|keep (?:the )?(?:score|count)\b|"
    rf"(?:give|show|get|read) (?:me|us) (?!(?:some|your|a) (?:love|feedback|thumbs?|like|follow|shout))|tell (?:me|us)\b(?! (?:what you|in the|down|below|your))|let (?:me|us) know\b(?! (?:what|how|if|which|where|why|in|down|below|your|about)\b)|"
    rf"(?:give|show) (?:him|her|them|[A-Z]\w+) [^.!?]*\b(?:points?|score|label|name|photo|picture|screen)\b|"
    rf"(?:remind|wake|text|call|message|e-?mail|ping) (?:me|him|her|them|my \w+)\b|read {_IT}(?: out| aloud)?|"
    rf"(?:close|open|save|copy|delete|send|forward|archive|download|unzip|minimi[sz]e|zoom|click|rename|print) (?:{_IT}|in\b|out\b|on\b|(?:the|my) (?:\w+ )?(?:app|window|tab|page|browser|file|folder|document|video|photo|picture|mail|e-?mail|message|link|download)s?\b)|"
    rf"(?:put|write|draw|add|show|change|clear|remove|erase|colou?r) [^.!?]*\b(?:screen|labels?|titles?|text|score|counter|caption|names?|arrow|circle|colou?rs?|page|slide|drawings?|photo|picture|list|calendar|(?:in|to) (?:red|blue|green|black|white|yellow))\b)", re.I)
_DOES = re.compile(r"(?:text|call|print|run|analy[sz]e|label|mark|circle|raise|lower|reduce|increase|restart|rewind|fast ?forward|reject|dismiss|trim|blur|expand|simplify|improve|review|invite|book|reserve|"
                   r"press|quit|answer|reply|help) (?:the|my|this|that|these|those|a|an|it|them|him|her|me|us|all|both|to|\d+|two|three|[A-Z]\w+)\b")
_SOFTLY = re.compile(r"^(?:(?:i (?:think|guess|suppose)|maybe|perhaps|well|oh|um|uh|hmm|actually|alright|right|yeah|yes|great|perfect|good|nice(?: one)?|cool|awesome|thanks|thank you|now|"
                     r"quickly|simply|basically|just|you know what)\b[\s,.!]*)+", re.I)
_SO_NOW = re.compile(r"(?:and |but )?(?:so|now|then|please)\b", re.I)
_URGED = re.compile(r"^(?:(?:and|then|so|but|now|also|hey|okay|ok|please|just|well|guys)\b[\s,]*|(?:do )?make sure (?:that )?(?:to|you) |(?:do not|don['’]?t) forget to |remember to |be sure to |consider |go ahead and |go (?:and )?|do |"
                    r"take a (?:second|moment) (?:and|to) |why don['’]?t you |what are you waiting for\W*|you (?:can|should) |(?:if|when|before|while) [^,.!?]*,\s*)+", re.I)
_PRESSED = re.compile(r"(?:hit|smash|press|tap|click|ring|like|subscrib(?:e|ing)|comment|share|follow|leave|turn on|drop|give)\b", re.I)
_LIKED = re.compile(r"\b(?:like|likes|subscrib\w+|bell|notifications?|comments?|thumbs?|share)\b", re.I)
_LIKE_AND_SUBSCRIBE = re.compile(
    r"(?<!\bi )\b(?:like|comment)\b[^.!?]*\bsubscribe\b|\bsubscribe\b[^.!?]*\b(?:like|bell|comment|notifications?)\b|\b(?:hit|smash) [^.!?]*\b(?:like|subscribe|bell)\b|\bthat (?:like|subscribe) button\b|"
    r"\b(?:subscribe|like button|bell|a (?:like|thumbs up)|like (?:this|the) video)\b[^.!?]*\b(?:if you|so you|so that you|down below|in the description|right now|my channel|our channel|for more|next time|while you|never miss|get notified|i upload)\b", re.I)
_REALLY_URGED = re.compile(r"\b(?:make sure|forget to|remember to|be sure to|consider|take a (?:second|moment)|why don['’]?t you|waiting for|if you haven['’]?t|if you (?:enjoyed|liked|want))\b[^.!?]*"
                            r"\b(?:subscrib\w+|like(?=\s*(?:[,.!?]|$|and\b|button\b|on (?:this|the|my) video\b|(?:this|the|my|our) (?:video|channel|stream|episode)\b))|(?:the|that) (?:notification )?bell(?: icon)?(?=\s*(?:[,.!?]|$|and\b|so\b|to get\b)))"
                            r"|\b(?:go (?:ahead and |and )?|do )subscribe\b", re.I)
_SHORT_CALL = re.compile(r"\blike,? (?:share,? )?(?:and )?subscribe\b|\bsubscribe to (?:my|our) channel\b|\bsmash (?:that|the)\b|\b(?:consider|do) subscrib|\bthat (?:like|subscribe) button\b|\bsubscribe for more\b", re.I)
_NOT_THEIRS = re.compile(r"\b(?:can|could|will|would) you\b|\bi (?:want|need)\b|\bi(?:'d| would) like\b|\bfor me\b|\bsubscribe me\b|\bnext to\b|\b(?:like|bell|button) (?:on|for|of) (?:this|his|her|their)\b", re.I)


def _beside(step: Any) -> bool:
    """Louder, pause, scroll: it can be done while something else is under way."""
    return step.kind in ("scroll", "media") or re.match(r"(?:volume|brightness|mute|unmute)\b", step.label) is not None


def _calls_for_likes(sentence: str) -> bool:
    """ "If you enjoyed this, hit the like button and subscribe": said by somebody in a video to everybody who watches. It begins with hit, like,
    subscribe …; "close the popup that says subscribe" and "tell Anna to like and subscribe" do not."""
    if _NOT_THEIRS.search(sentence) or not _SHORT_CALL.search(sentence) and (len(sentence.split()) < 5 or not (_LIKE_AND_SUBSCRIBE.search(sentence) or _REALLY_URGED.search(sentence))):
        return False
    first, *more = [_URGED.sub("", part.strip()) for part in [sentence, *re.split(r",\s+|\s+(?=so\b)", sentence)[1:]]]
    return bool(_PRESSED.match(first)) or not asks(first) and any(_PRESSED.match(part) and _LIKED.search(part) for part in more)


def from_the_video(clause: str, whole: str) -> bool:
    """Is this part of what was heard a call for likes? Also when it comes cut into its parts ("hit the like button" · "subscribe")."""
    sentences = [x for x in re.split(r"[.!?]+\s+", clause.strip()) if x.strip()]
    if len(sentences) > 1:
        calls = [_calls_for_likes(x) for x in sentences]
        return any(calls) and not any(asks(x) and not call for x, call in zip(sentences, calls))
    said = _plain(clause).strip(" ,.!?")
    around = next((x for x in re.split(r"[.!?]+\s+", whole or "") if said and said in _plain(x)), clause)
    return _calls_for_likes(around) and bool(_LIKED.search(clause)) and bool(_PRESSED.match(_URGED.sub("", clause.strip())) or said == _plain(around).strip(" ,.!?"))


def asks_within(clause: str) -> bool:
    """ "It's too loud, please bring it down", "in the search box type cats", "the second email, archive it": it asks for something further on. So do
    "this is Luke. Also give us a score of zero", "if Luke wins, take a photo" and "someone is at the door, so pause the video"."""
    begins = _SOFTLY.sub("", _ALSO.sub("", clause.strip()))
    if _DOES.match(begins[:1].lower() + begins[1:]) or _CAN_YOU.match(begins) or _OF_A_COMPUTER.match(begins) or _SOFTLY.match(clause.strip()) and (asks(begins) or re.match(r"you could\b", begins, re.I)):
        return True
    for part in _PARTS.split(clause.strip())[1:]:
        if _SO_NOW.match(part) and asks(_ALSO.sub("", part.strip())):  # "Ryan won that one, so put his score up"
            return True
        part = _ALSO.sub("", part.strip())
        if _CAN_YOU.match(part) or _OF_A_COMPUTER.match(part) or len(part.split()) > 1 and plan(part):
            return True
    if any(asks(part) for part in re.split(r"[,;:]\s*|\b(?:please|kindly)\b[\s,]*", clause, flags=re.I) if part.strip()) and re.search(r"\b(?:please|kindly)\b", clause, re.I):
        return True
    led = re.sub(rf"^(?:\w+ )?(?:in|on|from|at|to|for) (?:the |my |this |that )?[\w' ]{{1,30}}?,?\s+(?=(?:{CLAUSE_VERBS})\b)", "", clause.strip(), flags=re.I)
    tail = clause.rsplit(",", 1)[-1].strip() if "," in clause else ""
    return led != clause.strip() and asks(led) or bool(tail) and len(tail.split()) <= 6 and bool(plan(tail) or re.match(rf"(?:{_ASKS.pattern}) (?:it|this|that|them)\b", tail, re.I))


_WHERE = re.compile(r"(?:in|on|at|under|below|above|next to|near|beside|by|with|the one|the \w+ one|that)\b", re.I)
_ABOUT_IT = re.compile(r"(?:move|put|open|rename|copy|drag|share|download|find|look up|search(?: for)?|google|drop|bring|send|submit|post|close|save|delete|"
                       r"remove|print|forward|attach|paste|play) (?:it|them|that|this|those|these)\b|(?:send|submit|save|close|copy|post|print)$", re.I)  # what the model just made or found
_BROKEN_OFF = re.compile(rf"^((?:{_INCOMPLETE.pattern}))\s*[.,;]+\s+", re.I)


_GOES_WITH = re.compile(r"(?:to|with|without|as|from|for|in|into|on|onto|at|by|about|of|that|which|who|when|where|while|until|till|if|unless|except|"
                        r"but|like|than|or|is|are|last|chrome|called|named|shown|marked|written|label+ed|whose|plus|instead)\b", re.I)  # begins what carries a command on, not a new one
_NO_WAY_BACK = re.compile(r"(?:delete|remove|erase|empty|clear|send|submit|post|publish|share|forward|buy|pay|order|book|cancel|quit|discard)\b", re.I)
_SAYS = re.compile(r"\b(?:and|to) (?:type|write|say)\b|\b(?:saying|that says|which says)\b", re.I)
_TELLS = re.compile(r"(?:say|mention|add that|write that)\b|(?:tell|ask) (?:him|her|them)\b", re.I)
_WRITES_TO = re.compile(r"\b(?:send|write|reply|answer|e-?mail|mail|message|text|draft|compose)\b", re.I)
_LIMITS = re.compile(r"(?:but )?(?:do not|don['’]?t|never|not|only|without)\b", re.I)
_DEPENDS = re.compile(r"(?:^|[,;.!?]\s*|\band\s+)(?:if|when|whenever|once|unless|until|after(?! that\b)|before|while|as soon as|every time|wait (?:for|until|till))\b"
                      rf"(?![^.!?]*,\s*(?:then\s+)?(?:please\s+)?(?:{CLAUSE_VERBS})\b)[^.!?]*$", re.I)  # "When the video ends" … what then?


_REMARK = re.compile(r"(?:(?:i think|i bet|i'm sure|maybe|and|but|so|come on|okay|ok)[\s,]+)*(?:(?:you|it) (?:can|could|should|will|might|must)(?: probably| surely| definitely| certainly| maybe| also)* "
                     r"(?:do|be|get) (?:\w+ ){0,2}?(?:better|more|great|well|it|that)\b.*|(?:go|get) (?:crazy|wild|nuts|all out)\b.*|have fun\b.*|surprise me\b.*|be creative\b.*|good luck\b.*|"
                     r"do your best\b.*|give it your (?:best|all)\b.*|show (?:me|us) what you(?:['’]ve)? (?:got|can do)\b.*)", re.I)


class Part:
    """A stretch of what you are saying that is done in one go. kind: fast (blackbird knows it), model (for Haiku or Opus), type (typed
    while you say it), stop. start, end: where it stands in what you said, in characters. more: text without a "type" before it.
    there: "in it" at its end says where it goes."""

    __slots__ = ("kind", "text", "start", "end", "loose", "more", "there")

    def __init__(self, kind: str, text: str, start: int, end: int, loose: bool = False, more: bool = False, there: bool = False) -> None:
        self.kind, self.text, self.start, self.end, self.loose, self.more, self.there = kind, text, start, end, loose, more, there

    def __repr__(self) -> str:
        return f"{self.kind}:{self.text!r}"


_IN_IT = re.compile(r"\s+(?:in|into|inside) (?:it|there|(?:that|this|the)(?: new)? (?:tab|one))(?:,? (?:please|for me|now|too|as well))*"
                    r"(?:(?:[\s.,!…]*and(?: then)?)?[\s.,!?…]*$|(?=[\s.,!…]*(?:and |then )+(?:press|hit) (?:enter|return)\b))", re.I)
_GOES_ALONG = re.compile(r"(?:press|hit) (?:the )?(?:enter|return)\b|(?:(?:send|submit)(?: (?:it|this|that))?|search|go)(?=\W*$|\s*[.,!?]|\s+(?:and|then)\b)", re.I)  # "type cats in it" … "and search"
_PEOPLE = re.compile(r"whatsapp|messeng|messages|slack|discord|telegram|teams", re.I)
_SOMEBODY = re.compile(rf"{_PEOPLE.pattern}|claude|gpt|chat|mail|cursor|codex|windsurf|grok|gemini|copilot|perplexity", re.I)  # "fix the typo in it" is said to them
_ADDRESS = re.compile(r"(?:[\w-]+\.)+(?:com|org|net|io|ai|dev|app|in|co|edu|gov|me|tv|uk|de|fr|eu|us|info|xyz|gg|so|sh)(?:/\S*)?", re.I)
_A_SENTENCE = re.compile(r"\b(?:is|are|was|were|be|has|have|had|i|you|we|he|she|they|it|with|me|us|no)\b|['’](?:s|re|m|ve|d|ll)\b", re.I)
_I_WANT = re.compile(r"^I(?: (?:just )?(?:want|need|would like)|['’]d like) you to (?:please |just |now )?(?!(?:(?:please|just|now) )*(?:type|write|dictate|enter)\b)", re.I)
_AND_UH = re.compile(r"[\s,]+and[\s,]+(?:u+h+m*|u+m+|h+m+)$", re.I)


def a_name(text: str) -> str:
    """ "Gotham Chess in it" -> "Gotham Chess": something short to type into what was just opened, or "" when it is rather a sentence."""
    short = _IN_IT.sub("", text).strip(" ,.!?…")
    long = 4 if short != text.strip(" ,.!?…") else 3
    return short if 0 < len(short.split()) <= long and not _A_SENTENCE.search(short) and (short.lower() in SITES or not _ASKS.match(short)) else ""


def just_opened() -> list[Step]:
    """What a request of its own opened a moment ago ("Open a new tab." … "Type my mail in it.")."""
    if time.monotonic() - LAST_KIND["at"] > 15:
        return []
    app, title = in_front()
    if LAST_KIND.get("new_tab"):
        return [_press(["cmd", "t"])] if app.lower() in BROWSER_APPS else []
    return [Step(f"{app} {title}", lambda: None, kind=LAST_KIND["kind"])] if LAST_KIND["kind"] in ("url", "open") else []


def typed_there(clause: str, before: list[Step] | None) -> str:
    """What "type …" means right after something was opened. "In it" says where and is no text; a place typed into a new tab is a
    place to go to ("open another tab and type my mail in it and then..." typed "my mail in it and then...")."""
    if not before or not _TYPE_WORD.match(clause) or before[-1].kind not in ("url", "open") and before[-1].data != ["cmd", "t"] \
            or _SOMEBODY.search(f"{before[-1].label} {before[-1].data}"):
        return clause
    words, then = typed_words(clause)
    name = a_name(words)
    if name and before[-1].data == ["cmd", "t"] and then in ("", "enter") and ("." not in name or _ADDRESS.fullmatch(name)) and len(steps := plan(f"open {name}") or []) == 1 and steps[0].kind == "url":
        return f"open {name}"
    return _IN_IT.sub("", clause) if name else clause


def typing_over(said: str) -> bool:
    """ "type lofi beats and press enter": what comes after that is a new request."""
    return bool(_THEN_ENTER.search(said) or _THEN_SEND.search(said)) and typed_words(said)[1] in ("enter", "send")


def leaves_typing(sentence: str, empty: bool = False, then: bool = False, listed: bool = False, dictated: bool = False) -> bool:
    """While you dictate: is this sentence a command and not more of the text? Only what blackbird knows as one, whole; what you dictate
    may well be instructions for somebody ("Make it smooth and functional.", to Claude). empty: "type" was all so far. listed: a name
    to type is one of several things to do ("open YouTube and type Gotham Chess in it" … "and then open my mail and …").
    dictated: "type what I say": also "write the report for Monday" is text then."""
    if says_its_over(sentence) or about_typing(sentence) or _LAST_BIT.fullmatch(bare_command(WAKE.sub("", sentence.strip()))):
        return True
    clause = _clause(sentence)
    if not clause:
        return False
    if re.match(r"(?:(?:okay|ok|alright|and)[\s,]+)*now[\s,]+(?:search|google|look up)\b", sentence.strip(), re.I) and len(clause.split()) <= 12 and plan(clause) and not _ASSISTANT.search(" ".join(in_front())):
        return True  # (to an assistant "Now search for flights to Goa." is what you want of it)
    if (then_do := after_a_no(sentence)) and _UNDO.match(then_do) and leaves_typing(then_do, empty, then):
        return True
    if (m := _ENDS_IT.match(clause)) and (m.end() == len(clause) or re.match(r"[\s,]*(?:and|then)\b", rest := clause[m.end():], re.I) and plan(_clause(rest))):
        return True
    if _ENDS_TYPING.fullmatch(clause) or _SEND_HEARD.fullmatch(bare := bare_command(clause)) or _N_HEARD.fullmatch(bare) or (not dictated or takes_dictation(clause)) and _TYPE_WORD.match(sentence.strip()) and re.search(r"\w", _TYPE_WORD.sub("", sentence.strip())):
        return True
    writing = bool(_MAIL.search(where := " ".join(in_front())) or re.search(r"\b(?:docs?|word|pages|notes|textedit)\b", where, re.I))
    if writing and not dictated and not re.search(r"\b(?:please|kindly)\b", sentence, re.I) and (_ON_TEXT.match(clause) or _TO_WRITE.match(clause)):
        return True  # as after a pause (dictation): about the text, not more of it
    if then and writing and not dictated and re.match(rf"(?:{CLAUSE_VERBS}|underline|bold|sign|attach|translate)\b", clause, re.I):
        return True  # "Then go to Slack and write good morning"
    if then and listed and (first := _I_WANT.sub("", _AND_UH.sub("", _clause(sentence[slice(*_pieces(sentence)[0][:2])])))) and (steps := plan(first)) \
            and (steps[0].kind in ("url", "open") or steps[0].data == ["cmd", "t"]):
        return True
    if len(clause.split()) > 8 or not re.match(rf"(?:{CLAUSE_VERBS}|underline|bold|italici[sz]e|new line|next line|new paragraph|new tab|next tab|previous tab|volume)\b", clause, re.I):
        return False
    steps = plan(clause)
    if steps and not writing and re.match(r"(?:underline|bold|italic) every ", steps[0].label):
        return False  # "Make all buttons bold", said to Claude
    if steps and dictated and (clause[:5].lower() == "move " and steps[0].label.startswith("drag ") or " becomes " in steps[0].label):
        return False  # "Move Settings to the top of the list", "Replace Haiku with Opus": likewise
    if steps and dictated and MAC.everyday(clause.lower(), clause) and not re.match(r"(?:set|start) (?:a|an|the|another) .*timer\b|(?:clos(?:e|es|est|ed)|clothes|mute|unmute|zoom)\b|set the (?:volume|zoom)\b|(?:skip|rewind|fast[- ]?forward)\b|(?:go|jump|scroll|move|take me|put the cursor)\b.*\b(?:top|bottom|end|start|beginning|up|down)\b", clause, re.I):
        return False  # "Check the mail for the invoice.", "Undo what you did.": said to somebody
    return bool(steps) and (empty or steps[0].kind == "keys" or not {step.kind for step in steps} & {"search", "type", ""})


def spoken_parts(text: str, going_on: bool = False, mode: str = "") -> list[Part]:
    """What you have said so far, as the parts to do one after the other. Every command blackbird knows is one; a sentence for Haiku is
    one, with the sentences that only say more about it; everything after "type" is one, up to a command.
    going_on: this goes on from text typed before. mode: you are dictating (goes_on_typing)."""
    from localdive.voice.commands import fixed_request

    if not going_on:
        if re.fullmatch(r"\W*(?:(?:so|and|now|um+|uh+|please|hey|hi|hello|ok|okay|yo)[\s,]+)*black ?bird\W*", text, re.I):
            return []  # called, and nothing asked for yet
        text = without_its_name(text)
    if not going_on and (moves := moves_in(text)):  # each at once, without waiting for the end of the list
        return [Part("fast", move, a, b) for move, a, b in moves]
    parts: list[Part] = [Part("type", "", 0, 0)] if going_on else []
    over: Part | None = None  # "stop typing": this text has ended
    pieces = _pieces(text)
    at = 0
    while at < len(pieces):
        last_piece = at + 1  # this sentence: up to the next real sentence end
        while last_piece < len(pieces) and not pieces[last_piece][2]:
            last_piece += 1
        sentence, at = pieces[at:last_piece], last_piece
        start, end = sentence[0][0], sentence[-1][1]
        before = parts[-1] if parts else None
        if before is not None and before.kind == "type":
            said = first_sentence(text[start:])
            if mode and before is not over and (before.more or going_on and before is parts[0]) and not _STOP_DICTATION.search(said):
                if not leaves_typing(said, dictated=True):  # you dictate: "fix the typo and then close the tab" is a command as a whole, or it is text
                    before.end = start + len(said)
                    while at < len(pieces) and pieces[at][0] < before.end:
                        at += 1
                    continue
            elif before is not over and not typing_over(text[before.start:before.end]) and not leaves_typing(text[start:end], empty=not re.search(r"\w", _TYPE_WORD.sub("", text[before.start:before.end])) and not going_on, then=bool(_THEN.search(text[before.end:start])),
                                                                                              listed=before.there):
                before.end = end
                continue
            before = None
        if parts and parts[-1] is not over and parts[-1].kind in ("fast", "model") and (mode or len(parts) > 1 and parts[-2].kind == "type") \
                and goes_on_typing(parts[-1].text or text[parts[-1].start:parts[-1].end], mode) and not leaves_typing(text[start:end]):
            parts.append(Part("type", "", start, end, more=True))  # "New line." and after it more of the text
            continue
        same: Part | None = None  # the part of this sentence that is for a model: the rest of it goes along
        for n, (a, b, _) in enumerate(sentence):
            clause = _clause(text[a:b])
            if same is not None and clause and incomplete(_clause(text[same.start:a])):
                same = None  # "click on" … "Send", or you began again
            if same is not None:
                same.end = b
                if n == 1 and _LEADING_PLACE.match(_clause(text[same.start:a])) and len(text[same.start:a].split()) <= 4:
                    same.end, same = a, None  # "In Claude, type …"
                else:
                    continue
            if not clause:
                continue
            last = parts[-1] if parts else None
            if last is not None and last.kind == "model" and last.end <= a and incomplete(_clause(text[last.start:last.end])):
                if not re.match(rf"(?:{CLAUSE_VERBS})\b\s+\S", bare_command(clause), re.I):  # "click on" … "Send"
                    last.end = b
                    if plan(_clause(text[last.start:b])):
                        last.kind = "fast"
                    else:
                        same = last
                    continue
                parts.pop()  # you began again: "click on" … "click on Send"
                last = parts[-1] if parts else None
            if last is not None and last.kind == "model" and last.end <= a and (m := _LEADING_PLACE.match(_clause(text[last.start:last.end]))) \
                    and len(_clause(text[last.start:last.end]).split()) <= 4:  # "In Claude, …"
                place = m.group(1).strip().lower()
                if _TYPE_WORD.match(clause) and not _TO_WRITE.match(clause) and (find_app(place) or place in BROWSERS):
                    last.kind, last.text = "fast", f"open {place}"
                else:
                    last.end = b
                    if plan(_clause(text[last.start:b])):
                        last.kind = "fast"
                    else:
                        same = last
                    continue
            if last is not None and last.kind == "model" and last.end <= a and (
                    _ABOUT_IT.match(bare_command(clause)) or _DEPENDS.search(_clause(text[last.start:last.end]))):
                last.end, same = b, last  # "Write a reply to Rahul. Then send it." "When the video ends, then close the tab."
                continue
            if fixed_request(clause) == "stop":
                parts.append(Part("stop", clause, a, b))
            elif _ENDS_IT.fullmatch(clause) or parts and parts[-1].kind == "type" and says_its_over(text[a:b]):
                over = parts[-1] if parts else None
            elif m := _DICTATION.match(text[a:]) or _DICTATION.match(text[a:end]):  # "Type what I say." and after it what you say
                mode = "send" if re.search(r"\b(?:send|submit)\b", m.group(), re.I) else "text"
                parts.append(Part("fast", m.group().strip(" ,"), a, a + m.end()))
                begins = a + m.end() + len(re.match(r"[\s.,:;!?…]*", text[a + m.end():]).group())
                while at < len(pieces) and (pieces[at][0] < begins or not pieces[at][2]):  # "… and then send it" belongs to it
                    end, at = pieces[at][1], at + 1
                parts.append(Part("type", "", begins, max(begins, end), more=True))
                break
            elif (word := _TYPE_WORD.match(clause)) and (not _TO_WRITE.match(clause) or word.group().rstrip().endswith((",", ":", "."))) \
                    and not (re.match(r"write\b", clause, re.I) and says_where_or_how(re.sub(r"^write\s+", "", clause, flags=re.I))):
                there = typed_there(clause, plan(last.text) if last is not None and last.kind == "fast" else just_opened() if last is None else None)
                if there.startswith("open "):
                    parts.append(Part("fast", there, a, b))
                    continue
                parts.append(Part("type", "", a, b if there != clause else end, there=there != clause))
                if there != clause:
                    continue
                break
            elif clause.lower() in _LONE:
                continue
            elif not incomplete(asked := _AND_UH.sub("", clause) if _PEOPLE.search(clause) or last is not None and last.kind == "model" and _SAYS.search(text[last.start:last.end])  # (Haiku sees whose chat it is)
                                else _I_WANT.sub("", _AND_UH.sub("", clause))) and plan(asked):
                parts.append(Part("fast", still_asks(asked, text[b:], text[:a]), a, b))
            else:
                extra = n == 0 and not asks(clause)
                if n == 0 and last is not None and last.kind == "model":
                    before = text[last.start:last.end]
                    extra = extra or bool(_REMARK.fullmatch(clause) or re.search(r"\b(?:first|before that|beforehand)$", clause, re.I) or _LIMITS.match(bare_command(clause)) or _TELLS.match(bare_command(clause)) and _WRITES_TO.search(before)
                                          or _SAYS.search(before) and not re.search(r"\b(?:then|after that|afterwards)\b", text[last.end:a], re.I))
                if extra and last is not None and last.kind == "fast" and _WHERE.match(clause) and re.match(r"(?:click|tap|open|select|choose|play)\b", last.text, re.I):
                    last.kind, last.text = "model", ""  # "Click on the upload button. In the top right."
                if last is not None and last.kind == "model" and (extra or last.loose or (n == 0 and CORRECTION.match(clause))):
                    last.end, last.loose = b, last.loose and extra
                    same = last
                else:
                    same = Part("model", "", a, b, loose=extra)
                    parts.append(same)
    for part in parts:
        if part.kind in ("model", "type") or not part.text:
            said = text[part.start:part.end].strip(" ,;")
            if part.kind == "type":
                if not part.more and re.fullmatch(r"[^.!?;]+\?", said) and _ASKS_YOU.search(text[:part.start]) and not _WORDS_ASK.match(said):
                    said = said[:-1]  # "Can you open Notes and write hello?"
                part.text = _IN_IT.sub("", said) if part.there else said
                continue
            said = _BROKEN_OFF.sub(r"\1 ", _LEAD.sub("", said))  # "Click on. Send."
            part.text = said.strip(" ,;") if len(split_clauses(said)) > 1 else _clause(said)
            if part.kind == "model" and plan(part.text):
                part.kind = "fast"
    return [part for i, part in enumerate(parts) if part.text and (  # "type, and then search for …": you changed your mind
        part.kind != "type" or i == len(parts) - 1 or part.start == part.end or typed_words(part.text, part.more or going_on and i == 0)[0])]


_IN_PLACE = re.compile(r"\s+(?:in|into|on|inside)\s+(?:the\s+|my\s+|a\s+)?[\w' ]{0,30}?(?:box|field|bar|input|composer|chat|search|window|tab|document|"
                       r"note|app)$|^(?:in|into|inside|on) (?:the|my|this|that) ", re.I)
_IN_NAMED = re.compile(r"\s+(?:in|into|on)\s+(\w[\w ]{1,25})$", re.I)


def names_a_place(text: str) -> bool:
    """Does the text to type say where it goes ("hello in the search box")? Then somebody has to look for that first."""
    return len(text.split()) <= 25 and bool(_IN_PLACE.search(text) or (m := _IN_NAMED.search(text)) and m.group(1).lower() in PLACE_NAMES)


def typed_words(said: str, going_on: bool = False) -> tuple[str, str]:
    """(the text to type, what comes after it: "", "enter" or "send") of "type hello there and press enter"."""
    text, then = " ".join(said.split()), ""
    if not going_on and (m := _DICTATION.match(text)):  # "type what I say: hello there"
        text, going_on = text[m.end():].lstrip(" .,:;!?…"), True
    if not going_on:
        text = _TYPE_WORD.sub("", text, count=1)
        if re.fullmatch(r"(?:(?:and|then|,) ?)*(?:send|submit)(?: it| this| that)?[\s.!]*", text, re.I):
            return "", ""  # "type and send it": type what?
        text = re.sub(r"^(?:and |also |and also )?type(?: that| this)?[,:]\s*|^also type (?:that )?", "", text, flags=re.I)  # "Type, also type that, after …"
        if m := re.match(r"and (send|submit)(?: it)?[\s,:]+(?=\w)", text, re.I):  # "type and send where is the file"
            text = text[m.end():]
            then = "send?" if re.match(rf"{_ONLY}{_WHAT} (?:that|which)\b", text, re.I) or re.search(rf"\b{_WHAT}(?: that| which)? {_I_SAY}", text[:80], re.I) else "send"  # "… what I say to Sam": rather ask
        if m := re.match(r"(?:a |an |the )?(?:message|note|reply|text|comment|line)\s+(?:saying|that says|which says|to say)[:,]?\s+", text, re.I):
            text = text[m.end():]
    for ends, what in ((_THEN_ENTER, "enter"), (_THEN_SEND, "send")):
        if (m := ends.search(text)) and m.start() > 0:
            if what == "enter" and not re.match(r"[\s,.;!?]*(?:and|then)\b", m.group(), re.I) and (
                    re.search(r"\b(?:will|to|can|must|should|would|could|may|might|you|i|we|they|he|she|not|don['’]?t|please)$", text[:m.start()], re.I)
                    or re.match(r"(?:to|if|when|once|before|after)\b", text, re.I)):
                continue  # "he will press enter", "if it fails press enter": words of the text
            text = text[:m.start()]
            then = "send?" if what == "send" and (_OR_TEXT.search(re.split(r"[.!?]\s", text)[-1]) or _TELLS_IT.search(text)) else what
    text = _AND_THEN.sub("", text) or text  # "hello and then ..."
    text = _CLEAR_END.sub("", text) or text  # "hello, okay that's it"
    text = re.sub(r"(\b(?:a|an|the|this|that|my|our|your|which|what|no|of|and|use)\s+)?\bhash ?tags?\s+(?=\w)",
                  lambda m: m.group() if m.group(1) else "#", text, flags=re.I)  # "the hashtag is trending" stays a word
    if text.endswith(".") and not text.endswith("..") and not re.search(r"[.!?]\s", text):
        text = text[:-1]  # one sentence: as you would type it in a search box or a chat
    if len(text) > 1 and text[0] == text[-1] and text[0] in "\"'":
        text = text[1:-1]
    return text.strip(), then


class Typing:
    """Text that is typed while you are still saying it. Clauses says how far it is sure of; Live types it when its turn comes."""

    def __init__(self, going_on: bool) -> None:
        self.cv = threading.Condition()
        self.text, self.then, self.raw, self.done, self.going_on = "", "", "", False, going_on
        self.asks = False  # you dictate: "… make a table and send it" may be a part of it
        self.since = time.time()

    def update(self, text: str, then: str = "", done: bool = False, raw: str = "") -> None:
        with self.cv:
            if not self.done:
                self.text, self.then, self.done, self.raw = text, then, done, raw or text
                self.cv.notify_all()

    def wait(self, seen: str, timeout: float = 0.5) -> tuple[str, str, bool]:
        with self.cv:
            self.cv.wait_for(lambda: self.done or self.text != seen, timeout)
            return self.text, self.then, self.done


def told_parts(text: str) -> list[Part]:
    """What you are telling while something goes on along with it ("draw what we talk about"): sentence by sentence."""
    parts: list[Part] = []
    start = 0
    for m in re.finditer(r"(?<=[.!?…])\s+(?=[\w\"“'])|$", text):
        if m.end() < len(text) and len(text[start:m.start()].split()) < 4:
            continue  # "Right. So the model …"
        if words := text[start:m.start()].strip(" ,"):
            parts.append(Part("model", words, start, m.start()))
        start = m.end()
    return parts


class Clauses:
    """Hands over what you are saying while you are still saying it, part by part (spoken_parts): "Open Notes. Write a poem about rain.
    Then open Safari" is three things, done one after the other while you talk on, and not
    the whole paragraph together at its end.

    A part goes once the next one has begun and it read the same twice (the words can still change). What follows "type" is typed
    along: each word once two readings agree on it. When you pause, the rest goes. A last clause that ends in "and", "to",
    "the"... waits HOLD seconds for the rest (a breath, or localdive's cut of a sentence at 30 s). A stop said at the end of a
    sentence drops the parts of it not yet handed over.
    """

    HOLD = 4.0
    HOLD_CUT = 8.0  # for "click on": without the rest there is nothing to do
    ALONG = 3       # words that are sure before typing along begins

    def __init__(self, submit, note=lambda line: None, typing=None, telling=lambda: False, dictating=lambda: "") -> None:
        self.submit = submit  # submit(clause, part_of, first)
        self.note = note      # shows a line
        self.begin_typing = typing  # begin_typing(going_on) -> Typing, or None
        self.telling = telling  # are you explaining something, that is drawn or noted along?
        self.dictating = dictating  # is what you say typed (goes_on_typing)?
        self.lock = threading.RLock()
        self.held = ""
        self.timer: threading.Timer | None = None
        self._fresh()

    def _fresh(self) -> None:
        """A new sentence."""
        self.sent = 0              # parts of this sentence handed over
        self.gone: list[str] = []  # and what they were
        self.previous: list[Part] = []
        self.words: list[str] = []  # the latest reading
        self.agreed = 0            # how many of them the reading before had too
        self.prefix = ""           # words before them whose sound is no longer read (shorten)
        self.next_word = ""        # the word after those, as it was written then
        self.merged = bool(self.held)  # this sentence goes on from a held clause
        self.typing: Typing | None = None  # what is being typed along
        self.going_on = False      # this sentence is more of the text typed before

    @property
    def started(self) -> bool:
        """Has something of this sentence been handed over, or does it go on from something?"""
        return bool(self.sent or self.held or self.typing or self.going_on or self.prefix)

    def _parts(self, text: str, going_on: bool = False) -> list[Part]:
        return told_parts(text) if self.telling() else spoken_parts(text, going_on, self.dictating())

    def broke_off(self) -> None:
        """The microphone is gone: no end of this sentence will come."""
        with self.lock:
            if self.typing is not None:
                self.typing.update(self.typing.text, done=True)
            self._fresh()

    def begin(self) -> None:
        """You started speaking: a held clause waits for this sentence."""
        with self.lock:
            if self.timer is not None:
                self.timer.cancel()
                self.timer = None

    def partial(self, text: str, other: str = "") -> None:
        """other: another recognizer's words for the same sound; agreeing with it counts like reading
        the same twice."""
        with self.lock:
            whole = self._joined(text)
            parts = self._lined_up(whole)
            second = self._joined(other).split() if other else []  # (Apple writes no full stops)

            def agreed(i: int) -> bool:
                words = whole[:parts[i].end].split()
                return len(second) > len(words) and same_words(" ".join(second[:len(words)]), " ".join(words))

            def begun(i: int) -> bool:
                """Has part i begun, so that the one before it is over?"""
                if i >= len(parts):
                    return False
                was, now, more = parts[i - 1], parts[i], i + 1 < len(parts)
                if was.kind != "fast" and (now.kind == "stop" or now.kind == was.kind == "model" and len(now.text.split()) < 2):
                    return False  # "Send the photo to Mom. Wait."
                rest = whole[now.start:].lstrip(" ,.")
                if not more and (_GOES_WITH.match(rest) or now.kind == "model" and re.match(r"(?:the|a|an|my|and|or)\b", rest, re.I)):
                    return False  # "Send it." [breath] "To Sam"
                if not more and re.match(r"(?:you|it) (?:can|could|should|will|might|must)\b", rest, re.I) and len(rest.split()) < 6:
                    return False  # "You can probably" … "do better than that": a remark?
                if not more and _NO_WAY_BACK.match(bare_command(was.text)) and not re.match(r"\s*[.!?]", whole[now.end:]):
                    return False  # "Delete the old files. Show me the list" … "first"
                if was.kind == "type" and now.kind != "type":  # "Please open the file" … "and send it back": still the text?
                    return bool(re.match(r"\s*[.!?]", whole[now.end:])) and (more or bool(whole[now.end:].strip(" .!?")))
                return True
            unsure = self.dictating() and not self.sent and first_sentence(whole) == whole  # "Open YouTube" … "and look for the video about it": its end decides
            while not unsure and begun(self.sent + 1) and parts[self.sent].kind != "stop" and (
                    (self.sent < len(self.previous) and self.previous[self.sent].kind == parts[self.sent].kind
                     and same_words(self.previous[self.sent].text, parts[self.sent].text)) or agreed(self.sent)
                    or parts[self.sent].kind == "fast" and moves_in(parts[self.sent].text) and _game_on()):  # called out: at once
                if self.typing is not None and self.going_on and not self.sent and parts[0].kind != "type":  # "Send it the page" … "Send it. The page": not text after all
                    self.typing.update("", done=True)
                    self.typing = None
                self._hand_over(parts[self.sent], whole)
            if self.sent < len(parts) and parts[self.sent].kind == "type":
                self._along(parts[self.sent], whole, second)
            words = whole.split()
            self.agreed = next((i for i, (x, y) in enumerate(zip(_bare(words), _bare(self.words))) if x != y), min(len(words), len(self.words)))
            self.previous, self.words = parts, words

    def _along(self, part: Part, whole: str, second: list[str]) -> None:
        """Type as much of this as is sure by now: words two readings agree on, but not the last one, and nothing that may
        still turn out to be a command ("… and press", "… in the search")."""
        if self.begin_typing is None:
            return
        words, going_on = whole.split(), part.more or self.going_on and self.sent == 0
        if not going_on and _MAY_BE_DICTATION.fullmatch(_TYPE_WORD.sub("", part.text, count=1)):
            return  # "type the things that I'm" …: is that the text, or will you dictate it?
        first, sure = len(whole[:part.start].split()), 0
        bare, before, other = _bare(words), _bare(self.words), _bare(second)
        for i in range(first, min(len(words) - 1, len(whole[:part.end].split()))):
            if not (i < len(before) and before[i] == bare[i] and (self.words[i] == words[i] or i < len(words) - 3)
                    or i < len(other) - 1 and other[i] == bare[i]):
                break
            sure = i + 1
        if sure <= first:
            return
        begins = None if going_on else _TYPE_WORD.match(" ".join(words[first:]))
        lead = first + len(begins.group().split()) if begins else first  # "Can you write", which only counts with the "hello" after it
        if sure <= lead:
            return
        text = typed_words(" ".join([*(["type"] if begins else []), *words[lead:sure]]) + " …", going_on)[0].removesuffix("…").rstrip()
        text = re.sub(r"[\s,.;]*\b(?:and|then|and then)(?:\s+(?:press|hit|send|submit)(?:\s+\w+){0,2})?$|[\s,.;]*\b(?:press|hit|send|submit)(?: it| the| that)?$|"
                      r"\s+hash ?tags?$", "", text, flags=re.I)
        if len(text.split()) < 25:
            text = re.sub(r"\s+(?:in|into|on|inside)(?:\s+(?:the|my|a|this)(?:\s+[\w']+){0,2}|\s+[\w']+)?$", "", text, flags=re.I)
        if self.typing is None:
            if len(text.split()) < self.ALONG or not going_on and _IN_PLACE.match(text):
                return
            self.typing = self.begin_typing(going_on)
            if self.typing is None:
                return
        if len(text) >= len(self.typing.text) or not self.typing.text.startswith(text):
            self.typing.update(text, raw=part.text)

    def ready_for_more(self, text: str) -> bool:
        """Is it worth reading what you said so far? When something of it waits to be done (its end shows only when you go on), when
        a part is over, and all the time while you dictate or say much."""
        with self.lock:
            if len(self.previous) > self.sent:
                return True
            whole = self._joined(text)
            if self.typing is not None or self.going_on or _TYPE_WORD.match(whole):
                return len(whole.split()) >= 3
            return len(whole.split()) >= max(8, len(self.words) + 3) or len(self._parts(whole)) > self.sent + 1

    def rest(self, text: str) -> str:
        """The part still to come, when it is one for a model (for a head start)."""
        with self.lock:
            parts = self._left(self._joined(text))
            return parts[0].text if len(parts) == 1 and parts[0].kind == "model" else ""

    def _lined_up(self, whole: str) -> list[Part]:
        """All parts of this reading, those handed over first, however it is cut now: one full stop that turns into a comma must
        not lose a command or do it twice."""
        parts = self._parts(whole, self.going_on)
        if not self.sent or len(parts) >= self.sent and all(same_words(a, b.text) for a, b in zip(self.gone, parts)):
            return parts
        words = whole.split()
        rest = self._beyond(words)
        off = len(" ".join(words)) - len(" ".join(rest))
        new = self._rest(rest) if rest else []
        for part in new:
            part.start, part.end = part.start + off, part.end + off
        return [Part("done", gone, 0, 0) for gone in self.gone] + new

    def _beyond(self, words: list[str]) -> list[str]:
        """The words after those of the parts handed over (looked for only where they can be)."""
        said = _bare(" ".join(self.gone).split())
        near = words[:len(said) + 3 + 2 * len(self.gone)]  # ("and then" between them)
        rest = _after(said, near) + words[len(near):]
        while rest and _bare(rest[:1])[0] in ("and", "then", "also"):
            rest = rest[1:]
        return rest

    def _left(self, whole: str) -> list[Part]:
        """The parts not yet handed over. The last reading may cut the sentence differently from the
        one the first parts came from: then what is left is found by its words."""
        parts = self._parts(whole, self.going_on)
        if not self.sent or all(same_words(a, b.text) for a, b in zip(self.gone, parts)) and len(parts) >= self.sent:
            return parts[self.sent:]
        return self._rest(self._beyond(whole.split()))

    def _rest(self, words: list[str]) -> list[Part]:
        """The parts of what is left. After "type what I say" it is text, however Whisper writes that request now."""
        more = takes_dictation(self.gone[-1])
        parts = self._parts(" ".join(words), more)
        if more and parts and parts[0].kind == "type":
            parts[0].more = True
        return parts

    def final(self, text: str) -> None:
        with self.lock:
            whole = self._joined(text)
            rest = self._left(whole)
            if self.typing is not None and not (rest and rest[0].kind == "type"):  # it was cut in another way before
                self.typing.update("" if rest and (takes_dictation(rest[0].text) or self.going_on and not self.sent) else self.typing.text, done=True)
                self.typing = None
            stops = [i for i, part in enumerate(rest) if part.kind == "stop"]
            if stops:
                if self.typing is not None:
                    self.typing.update(self.typing.text, done=True)
                    self.typing = None
                rest = rest[stops[-1]:]
            if not rest and not self.started and greets(whole):  # "Hey Blackbird", and that was all
                rest = [Part("model", whole.strip(" ,.!?"), 0, len(whole))]
            self.held = ""
            if not rest and not self.sent and (incomplete(whole) or _SEND_HEARD.fullmatch(bare_command(whole))):  # a lone "click": spoken_parts drops it
                rest = [Part("model", whole.strip(" ,.!?"), 0, len(whole))]
            last = rest[-1] if rest else None
            if last is not None and not (last.kind in ("fast", "model") and (takes_dictation(last.text) or re.fullmatch(r"(?:press|hit) and", bare_command(last.text), re.I))) \
                    and (last.kind in ("fast", "model") and (unfinished(last.text) or incomplete(last.text))
                                     or last.kind == "type" and self.typing is None and (not typed_words(last.text, text := last.more or self.going_on and len(rest) == 1 and not self.sent)[0]
                                                                                                or not text and breaks_off(last.text))):
                rest.pop()
                self.held = last.text.rstrip(" .,…") if last.kind == "type" else last.text
                cut = incomplete(self.held)
                if cut:
                    self.note(f"🎙 {self.held} …")
                self.timer = threading.Timer(self.HOLD_CUT if cut else self.HOLD, self._flush)
                self.timer.daemon = True
                self.timer.start()
            for part in rest:
                self._hand_over(part, whole)
            self._fresh()

    def _joined(self, text: str) -> str:
        words = text.split()
        if self.prefix and words and _bare(words[:1]) == _bare([self.next_word]):
            words[0] = self.next_word  # Whisper starts every reading with a capital
        return self._same_start([*self.held.split(), *self.prefix.split(), *words])

    def _same_start(self, words: list[str]) -> str:
        """While you dictate, the word it began with may be heard differently: "Then write, hello Andrew" … "Then right, hello Andrew".
        It is the same text all the same. (It was typed a second time, with the "right": 2026-12-29)"""
        said = _bare(self.typing.text.split())[:4] if self.typing is not None and not self.going_on else []
        bare = _bare(words) if len(said) >= 3 else []
        at = next((i for i in range(1, len(bare)) if bare[i:i + len(said)] == said), 0)
        if at and not any(_TYPE_WORD.match(" ".join(words[k:])) for k in range(max(0, at - 12), at)):
            words = [*words[:at - 1], "type", *words[at:]]
        return " ".join(words)

    def _hand_over(self, part: Part, whole: str) -> None:
        if part.kind == "fast" and self.gone and takes_dictation(self.gone[-1]) and re.fullmatch(r"(?:send|submit)(?: it| this| that)?|(?:press|hit) (?:enter|return)", bare_command(part.text), re.I):
            self.sent += 1  # "Type what I say. Then send it.": you have not said anything yet
            self.gone.append(part.text)
            return
        if part.kind == "type" and self.begin_typing is not None:  # its last words
            going_on = part.more or self.going_on and self.sent == 0
            words, then = typed_words(part.text, going_on)
            if then == "send" and self.merged and self.sent == 0 and re.match(rf"{_ONLY}{_WHAT}\b", words, re.I):
                then = "send?"  # "Type and send everything." … "Hello Sam": are these the words?
            if then == "send" and any(step.kind in ("search", "url", "open") for gone in self.gone[-2:] for step in plan(gone) or ()):
                if self.typing is None:  # whose chat is that? Haiku looks before it sends
                    self.submit(part.text, whole[-600:], self.sent == 0 and not self.merged)
                    self.sent += 1
                    self.gone.append(part.text)
                    return
                then = "send?"
            job = self.typing or self.begin_typing(going_on)
            if job is not None:
                job.update(words, then, done=True, raw=words if part.there else part.text)
            else:
                self.submit(part.text, whole, self.sent == 0 and not self.merged)
            self.typing = None
        else:
            begins = self.sent == 0 and not self.merged
            turns = bool(CORRECTION.match(part.text)) and not re.match(r"wait (?:for|until|till|a)\b", part.text, re.I)
            self.submit(part.text, whole[-600:], begins or turns)
        self.sent += 1
        self.gone.append(part.text)

    def shorten(self, cut) -> None:
        """You have been talking for a while: the start need not be read again and again. cut(words, sure) drops the sound of
        the first n of these words, at a breath, when no more than the first `sure` of them, and returns n."""
        with self.lock:
            before = len(self.held.split()) + len(self.prefix.split())
            reading = self.words[before:]
            if not reading:
                return
            n = cut(reading, self.agreed - before)
            if n:
                self.prefix = " ".join(self.words[len(self.held.split()):before + n])
                self.next_word = reading[n]

    def _flush(self) -> None:
        """Nothing followed a held clause: hand it over without its dangling word."""
        with self.lock:
            cut = incomplete(self.held) or breaks_off(self.held) and typed_words(self.held)[1] != "" or (len(self.held.split()) <= 3 and not _CARRY_ON.fullmatch(self.held) and not plan(DANGLING.sub("", self.held)))
            clause = "" if cut else without_the_end(fix_heard(self.held).strip(" ,"))
            if cut:
                self.note(f"  \033[2m(nothing came after “{self.held}”: say it again with what you mean)\033[0m")
            self.held, self.merged, self.timer = "", False, None
        if clause:
            self.submit(clause, clause, True)


LISTEN_SOURCE = Path(__file__).resolve().with_name("blackbird-listen.swift")
ECHO_SOURCE = Path(__file__).resolve().with_name("blackbird-echo.swift")  # part of it
LISTEN_BIN = LISTEN_SOURCE.with_suffix("")
WHISPER_DIR = Path(__file__).resolve().with_name("whisper")  # not in git: blackbird --install-whisper
WHISPER_LIB = WHISPER_DIR / "libwhisper-all.a"
WHISPER_CODE = ("https://github.com/ggml-org/whisper.cpp", "v1.9.6", "96ec4d9823e9d0211944172da35f9f29134af990")
WHISPER_MODELS = {  # file: (address, SHA-256)
    "ggml-large-v3-turbo-q5_0.bin": (
        "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-large-v3-turbo-q5_0.bin",
        "394221709cd5ad1f40c46e6031ca61bce88931e6e088c188294c6d5a55ffa7e2"),
    "ggml-silero-v6.2.0.bin": (
        "https://huggingface.co/ggml-org/whisper-vad/resolve/main/ggml-silero-v6.2.0.bin",
        "2aa269b785eeb53a82983a20501ddf7c1d9c48e33ab63a41391ac6c9f7fb6987"),
}
COHERE_DIR = Path(__file__).resolve().with_name("cohere")  # not in git: blackbird --install-cohere
COHERE_LIB = COHERE_DIR / "libllama-all.a"
COHERE_CODE = ("https://github.com/ggml-org/llama.cpp", "7635c1fd4ea1183536bbefe7bf1f2d5aafafdad9")
_COHERE_FILES = "https://huggingface.co/ggml-org/cohere-transcribe-2.0-nano-GGUF/resolve/b136349f147af4160b079e667e00601eda37a4a8/"
COHERE_MODELS = {  # file: (address, SHA-256)
    "text-q8.gguf": (_COHERE_FILES + "cohere-transcribe-2.0-nano-Q8_0.gguf",
                     "f74c2d3aad7fd4d21a35d4f073c52f773174f23f08e45714310defbc5ca711b7"),
    "mmproj-q8.gguf": (_COHERE_FILES + "mmproj-cohere-transcribe-2.0-nano-Q8_0.gguf",
                       "8d63b09ac86cea21f190e35a3e7dabd0a1357499590fa9c7984c6e72c51ef90c"),
}
HEAR_SOURCE = Path(__file__).resolve().with_name("blackbird-hear.cpp")
HEAR_BIN = HEAR_SOURCE.with_suffix("")
WORDS_FILE = Path(__file__).resolve().with_name("words.txt")
BASE_WORDS = [
    "blackbird", "YouTube", "Gmail", "Google Chrome", "Chrome", "Safari", "WhatsApp", "GitHub",
    "LinkedIn", "Wikipedia", "Hacker News", "ChatGPT", "Claude", "Spotify", "Notion", "Netflix",
    "Amazon", "Google Maps", "Google Docs", "Google Drive", "Google Calendar", "Calculator", "Finder",
    "Terminal", "System Settings", "Visual Studio Code", "new tab", "unmute", "Kurzgesagt",
    "Claude app", "Claude desktop app", "open Claude", "Claude Code",
]


def own_names(text: str) -> str:
    """Your own names (words.txt) where something that sounds nearly the same was heard: "Gotham Chase"
    is Gotham Chess. Only names of eight letters or more, and only when nearly all of it fits."""
    words = text.split()
    for name in _own_words():
        size, plain = len(name.split()), " ".join(plain_words(name))
        for i in range(len(words) - size + 1):
            heard = " ".join(plain_words(" ".join(words[i:i + size])))
            if len(plain) >= 8 and heard != plain and heard[:1] == plain[:1] \
                    and difflib.SequenceMatcher(None, heard, plain).ratio() >= 0.8:
                end = re.search(r"[.,!?]*$", words[i + size - 1]).group(0)
                words[i:i + size] = (name + end).split()
    return " ".join(words) if words != text.split() else text


def _own_words() -> list[str]:
    try:
        return [line.strip() for line in WORDS_FILE.read_text().splitlines()
                if line.strip() and not line.lstrip().startswith("#")]
    except OSError:
        return []


_RIGHT = re.compile(r"(^|[.!?;:]\s+|\b(?:and|then)[\s,]+)((?:(?:please|now|also|then|and|so|okay|ok|just)\b[\s,]*)*)right\b(?![\s-]+(?:clicks?|clicked|arrow|half|side|now|away|there|here|one|tab|hand|after|before|shift|command|option)\b)(?=(?P<text>[\s,:]+(?:hello|hi|hey|dear|good (?:morning|afternoon|evening))\b(?:[\s,]+[\w'’]+){2}))?", re.I)


def meant_write(text: str, other: str = "") -> str:
    """"Right, hello Andrew, it has been a while": that was "write". They sound the same, and only what follows tells: a greeting with
    something after it, or that the other recognizer wrote "write" there. ("Go left, then right" and "right click" stay as they are.)"""
    theirs = " ".join(_bare(other.split()))

    def one(m: re.Match) -> str:
        after = " ".join([w for w in _bare(text[m.end():].split()) if w][:2])
        if not (m["text"] or len(after.split()) == 2 and re.search(rf"\bwrite {re.escape(after)}\b", theirs)):
            return m.group()
        word = "Write" if text[m.end() - 5:m.end() - 4].isupper() else "write"
        return m.group(1) + m.group(2) + word
    return _RIGHT.sub(one, text)


_HOW_MUCH = re.compile(r"(.{2,40}?)[.,!?;]+ ((?:twice|(?:[2-9]|1\d|20|two|three|four|five|six|seven|eight|nine|ten) times|(?:just )?a (?:little|bit|little bit|tiny bit|lot)(?: more)?)(?: please)?)[.!?]?", re.I)


def how_much(text: str) -> str:
    """"Press Enter. Twice.", "Scroll down. A little.": you drew breath, and it is one command."""
    if (m := _HOW_MUCH.fullmatch(text.strip())) and plan(m.group(1)) and plan(whole := f"{m.group(1)} {m.group(2).lower()}"):
        return whole
    return text


_ALMOST_TABS = [(re.compile(rf"(?:{almost})[.!]?", re.I), meant, plain) for almost, meant, plain in (  # plain: it can hardly mean anything else
    (r"next (?:time|tap|tabs|dab)", "next tab", True), (r"(?:last|lost|let['’]s) (?:tab|tap)", "last tab", True), (r"previous (?:tap|tabs)", "previous tab", True),
    (r"news app|no tab|new (?:tap|tabs)", "new tab", True), (r"open (?:the|a|an) (?:new (?:tab|time|tap)|news app)", "open a new tab", True),
    (r"switch (?:the )?(?:tab|tag|tags|times?|taps?)", "switch tabs", True), (r"closed? (?:the |this )?(?:time|tap|tag)", "close this tab", True),
    (r"(first|second|third|last|previous|new) time", r"\1 tab", False), (r"lost time", "last tab", False))]


def _tab_said(text: str) -> str:
    """"Next time.", "News app.", "Close this time.", said alone with a browser in front: a tab was meant (2026-12-31: in 1 to 10 of 20 voices, and for
    one of them both recognizers were certain of "Next time"). "Last time." and the like may be talk: only right after something was done with a tab."""
    if len(text.split()) > 4 or not (found := next(((m.expand(to), plain) for almost, to, plain in _ALMOST_TABS if (m := almost.fullmatch(text.strip()))), None)) or same_words(found[0], text):
        return text
    if not found[1] and time.monotonic() - TABBED["at"] > 60 or TYPED["text"] and time.monotonic() - TYPED["at"] < 60:  # (the text you are saying goes on)
        return text
    try:
        window = D.target()
    except Exception:
        return text
    return found[0] if window is not None and str(window.app).lower() in BROWSER_APPS else text


TABBED = {"at": -1e9}  # when a tab was last opened, closed or changed at your word


def fix_heard(text: str) -> str:
    """Names speech recognition gets wrong in a way that is safe to undo: "cloud" for Claude
    (2026-12-21: "Claude desktop app" came through as "cloud")."""
    text = _tab_said(text)
    text = re.sub(r"^(?:to )(go (?:forward|back))(?=[.!]?$)", r"\1", text, flags=re.I)
    text = re.sub(r"^reloads(?=[.!]?$)", "reload", text, flags=re.I)
    text = re.sub(r"\bcloud(?=(?: desktop)? app\b)", "Claude", text, flags=re.I)
    text = re.sub(r"^(?:closest|closed|clothes|clothe|closer|clause) ?(?:the |this )?tab(?=[.!]?$)", "close this tab", text, flags=re.I)
    text = re.sub(r"\b(?:clot|cloud|clawed|claud|clod|plot) code\b", "Claude Code", text, flags=re.I)
    text = re.sub(r"\b(?:cloud|clawed|claud|clod) (chats?|desktop|session|conversation)\b", r"Claude \1", text, flags=re.I)
    text = re.sub(r"\b((?:click|press|tap|hit|choose|select)(?: on)?(?: the)? )(?:don['’]?t|donut|do not|don)[.,]? "
                  r"(?:saved?|safe|sail|say|sale)\b", r"\1don't save", text, flags=re.I)
    text = re.sub(r"^(?:donut|don['’]?t) (?:save|safe|sail|sale)(?=[.!]?$)", "don't save", text, flags=re.I)
    text = re.sub(r"\b((?:open|launch|go to|in|into|on|to)(?: up)? )(?:excalibur|excaliber|excali|exc[ae]l+[ie]?[- ]?(?:draw|bur|drawer)|excalid?raw|ex ?cali ?draw(?:er)?)\b", r"\1Excalidraw", text, flags=re.I)
    text = re.sub(r"\bcomics? sans\b", "Comic Sans", text, flags=re.I)
    if "font" in str(EYES.cache.get("text") if EYES is not None and EYES.cache else "").lower() and re.search(r"(?:^|[.,;]|\b(?:and|then|please|now|you|so|okay))\s*(?:put|make|use|set|change|turn)\b[^.,;:]*\bcomics? and\b", text, re.I):  # "Put big comics and somewhere in the email"
        text = re.sub(r"\b((?:big|huge|small|some|a|the|use|in|to) )comics? and (?=(?:somewhere|anywhere|on|in|for|at|there|here)\b)", r"\1Comic Sans ", text, flags=re.I)
    if re.search(r"\bfonts?\b|\b(?:make|put|change|set|write|turn)\b.*\b(?:in|into|to|it|title|text|everything) comics? \w+[.!?]?$", text, re.I):
        text = re.sub(r"\bcomics? (?:sands?|sense|sons?|suns?|sounds?|songs?)\b", "Comic Sans", text, flags=re.I)
    if re.search(r"\b(?:fonts?|text|title|heading|paragraphs?|words?|letters|everything|all|it)\b", text, re.I):
        text = re.sub(r"\b((?:to|in|into|use|with|be|as) )comics? and\b(?=[\s.,!?]*$)", r"\1Comic Sans", text, flags=re.I)
    text = re.sub(r"^((?:and |then |now |okay,? |so |please )*)foot (?=(?:the|a|an|that|those|these|this|it|them|my|some|in|on|both|everything|back)\b)", r"\1put ", text, flags=re.I)
    text = re.sub(r"\b(crazy|own|different|new|nice|funny|fun|other) (?:fontan|fontane|fontain)\b", r"\1 font and", text, flags=re.I)
    if "font" in str(EYES.cache.get("text") if EYES is not None and EYES.cache else "").lower():  # the window in front has fonts to choose
        text = re.sub(r"\b(crazy|own|different|funny|big) fans\b", r"\1 fonts", text, flags=re.I)
    text = re.sub(r"\bscores? or (?=(?:zero|one|two|three|\d+)\b)", lambda m: m.group().replace(" or ", " of "), text, flags=re.I)
    text = re.sub(r"^((?:can you |please )?(?:open|launch|start|switch to|go to|bring up) (?:the |my )?)cloud\b",
                  r"\1Claude", own_names(text), flags=re.I)
    return NOTES.put_right(text) if NOTES is not None else text


def context_words() -> list[str]:
    """Words Apple's recognizer should expect: site and app names, plus your own in words.txt."""
    return list(dict.fromkeys([*BASE_WORDS, *_own_words(), *(NOTES.names() if NOTES is not None else [])]))[:300]


_SPOKEN_LIKE = ("Open Chrome. Scroll down. Undo that. Click on Cancel. Switch to the next tab. Open Claude desktop app. "
                "New Claude chat. Draw a snowman in Blender. Search YouTube for cats.")


_MOVES_LIKE = "Left. Down. Left. Up. Right. Down. Go faster. New game. Stop. Up. Right. Left."


def _names_on_screen() -> list[str]:
    """Short names in the latest look at the screen, if that was less than a minute ago."""
    seen: list[str] = []
    cache = EYES.cache if EYES is not None else None
    if cache is not None and time.time() - float(cache.get("at") or 0) < 60:
        for name in re.findall(r'"([^"\n]{3,40})"', str(cache.get("text") or "")):
            name = " ".join(name.split())
            if len(name.split()) <= 4 and re.search(r"[A-Za-z]{3}", name) and not re.search(r"https?:|\d{4}", name):
                seen.append(name)
    return list(dict.fromkeys(seen))


def expected_words() -> str:
    """What Whisper reads before listening: a few commands as people say them, your own names
    (words.txt), and the names on the screen, so "message Andrew" is spelled as it stands there."""
    if _game_on():
        return _MOVES_LIKE
    names, length = [], 0
    for name in dict.fromkeys(_own_words()[:12] + _names_on_screen()):
        length += len(name) + 2
        if length > 420:  # Whisper reads at most ~220 tokens
            break
        names.append(name)
    return _SPOKEN_LIKE + (f" On screen: {', '.join(names)}." if names else "")


_SAID_SHORT = ["Undo", "Undo that", "Redo", "Copy", "Copy it", "Copy that", "Copy its link", "Copy the link", "Paste", "Paste it",
               "Paste it here", "Save", "Save it", "Play", "Pause", "Mute", "Unmute", "Next", "Back", "Go back", "Stop",
               "Scroll down", "Scroll up", "Zoom in", "Zoom out", "Close it", "Open it",
               # (2026-12-31: "next tab" came as "Next time.", "new tab" as "News app.": nothing about tabs stood here. Closing and
               # reloading are left out on purpose: with them "last tab" was once "Close tab." and "mute" once "Reload.")
               "Next tab", "Previous tab", "New tab", "Open a new tab", "Last tab", "First tab", "Second tab", "Third tab", "Switch tabs",
               "Go forward", "Volume up", "Volume down", "New window", "New folder", "Skip", "Skip the ad", "Louder", "Quieter"]
# Written the second way, the sound is compared with the first (blackbird-hear.cpp)
_SOUNDS_LIKE = [f"?{meant}|{written}" for meant, like in (("Undo", ("Under", "I do", "And who")), ("Mute", ("Music", "Meals", "Mirrors", "Nude", "Newt")),
                                                         ("New tab", ("New time",)), ("Second tab", ("Second time",)), ("Third tab", ("Third time",)),
                                                         ("Close tab", ("Closed app",)), ("Paste", ("Peace",))) for written in like]
_SAID_IN_GAMES = ["Left", "Right", "Up", "Down", "Stop", "Go left", "Go right", "Go up", "Go down", "Go faster", "New game"]


def expected_names(seconds: float) -> list[str]:
    """What Cohere's model is nudged towards when it hears something close to it, in the spelling wanted: names of
    apps and sites, yours, those on the screen, and for a voice of `seconds` too short to say much the commands of a word
    or two. (Without the names, 16 of 36 unusual ones were right, with them 26; Whisper with its prompt: 23. Short commands
    58 of 72, with them 64; 2026-12-28.) Never what sends, types, deletes or says yes."""
    if _game_on():
        return _SAID_IN_GAMES + ["?Up"] * (seconds < 0.6)  # (said alone, it is written "Oh." or "Huh." more often than not; blackbird-hear compares)
    names = [*context_words(), "Blender", *_names_on_screen()[:80], *(_SAID_SHORT if seconds < 1.2 else [])]
    return [name for name in dict.fromkeys(names) if not set(_bare(name.split())) & _NEVER_EXPECTED] + (_SOUNDS_LIKE if seconds < 1.2 else [])


_NOT_BUILT = [""]  # why blackbird-listen could not be built, as the compiler says it


def listen_binary() -> Path | None:
    """blackbird-listen, built from its Swift source when missing or older than it (or than Whisper's
    library, which goes into it when it is there)."""
    try:
        newest = max(p.stat().st_mtime for p in (LISTEN_SOURCE, ECHO_SOURCE, WHISPER_LIB) if p.exists())
        if LISTEN_BIN.exists() and LISTEN_BIN.stat().st_mtime >= newest:
            return LISTEN_BIN
        plist = LISTEN_SOURCE.with_suffix(".plist")
        whisper = ["-D", "WHISPER", "-import-objc-header", str(WHISPER_DIR / "include" / "whisper.h"), str(WHISPER_LIB),
                   "-framework", "Accelerate", "-framework", "Metal", "-framework", "MetalKit", "-lc++"] \
            if WHISPER_LIB.exists() else []
        fresh = LISTEN_BIN.with_suffix(".new")  # one that is running keeps its file
        built = subprocess.run(
            ["swiftc", "-O", "-swift-version", "5", "-parse-as-library", "-o", str(fresh),
             str(LISTEN_SOURCE), str(ECHO_SOURCE), *whisper, "-Xlinker", "-sectcreate", "-Xlinker", "__TEXT", "-Xlinker",
             "__info_plist", "-Xlinker", str(plist)], capture_output=True, text=True, timeout=300)
        if built.returncode != 0 or not fresh.exists():
            _NOT_BUILT[0] = next((line.split("error: ", 1)[1][:200] for line in built.stderr.splitlines() if "error: " in line), "")
            return None
        fresh.replace(LISTEN_BIN)
        return LISTEN_BIN
    except (OSError, subprocess.SubprocessError):
        return None


def hear_binary() -> Path | None:
    """blackbird-hear, built from its source when missing or older than it (or than its library)."""
    try:
        if HEAR_BIN.exists() and HEAR_BIN.stat().st_mtime >= max(HEAR_SOURCE.stat().st_mtime, COHERE_LIB.stat().st_mtime):
            return HEAR_BIN
        fresh = HEAR_BIN.with_suffix(".new")  # one that is running keeps its file
        built = subprocess.run(
            ["clang++", "-w", "-O2", "-std=c++17", "-I", str(COHERE_DIR / "include"), str(HEAR_SOURCE), str(COHERE_LIB),
             "-framework", "Accelerate", "-framework", "Metal", "-framework", "MetalKit", "-framework", "Foundation",
             "-o", str(fresh)], capture_output=True, text=True, timeout=300)
        if built.returncode != 0 or not fresh.exists():
            return None
        fresh.replace(HEAR_BIN)
        return HEAR_BIN
    except (OSError, subprocess.SubprocessError):
        return None


def speech_locale() -> str:
    return LOCALE or os.environ.get("BLACKBIRD_LOCALE", "")


def apple_speech_status() -> tuple[bool, str]:
    """(installed, locale or the reason it cannot be used)."""
    binary = listen_binary()
    if binary is None:
        return False, "blackbird-listen could not be built (needs swiftc, from Xcode's command line tools)"
    args = [str(binary), "--check"] + (["--locale", speech_locale()] if speech_locale() else [])
    try:
        done = subprocess.run(args, capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)
    for line in done.stdout.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if event.get("type") == "error":
            return False, event.get("message", "")
        if event.get("type") == "status" and "locale" in event:
            return bool(event.get("installed")), event["locale"]
    return False, done.stderr.strip()[:200] or "no answer from blackbird-listen"


def install_speech() -> int:
    """Let macOS download Apple's speech model for your locale (you start this yourself)."""
    binary = listen_binary()
    if binary is None:
        print("blackbird-listen could not be built: swiftc (Xcode's command line tools) is needed.")
        return 1
    installed, locale = apple_speech_status()
    if installed:
        print(f"Apple's speech model for {locale} is already installed.")
        return 0
    print(f"Asking macOS to download Apple's on-device speech model for {locale or 'your locale'}. "
          "This can take a few minutes…")
    args = [str(binary), "--install", "--check"] + (["--locale", speech_locale()] if speech_locale() else [])
    done = subprocess.run(args, capture_output=True, text=True, stdin=subprocess.DEVNULL)
    installed, locale = apple_speech_status()
    print(f"  {'✓ installed' if installed else '✗ not installed'}: {locale}")
    if not installed and done.stdout.strip():
        print("  " + done.stdout.strip().replace("\n", "\n  "))
    return 0 if installed else 1


def whisper_ready() -> bool:
    return not NO_WHISPER and WHISPER_LIB.exists() and all((WHISPER_DIR / name).exists() for name in WHISPER_MODELS)


def cohere_ready() -> bool:
    """Its library and models are here (and Whisper's, whose voice detector it needs, and which steps in when it fails)."""
    return not NO_COHERE and whisper_ready() and COHERE_LIB.exists() and all((COHERE_DIR / name).exists() for name in COHERE_MODELS)


def _run_or_say(*command: str) -> str:
    done = subprocess.run(command, capture_output=True, text=True, timeout=900)
    if done.returncode != 0:
        raise RuntimeError(f"{Path(command[0]).name} failed: {(done.stderr or done.stdout).strip()[-400:]}")
    return done.stdout.strip()


def _fetch_models(folder: Path, models: dict[str, tuple[str, str]]) -> None:
    """Download what is missing, each file checked against its known fingerprint."""
    import hashlib

    for name, (address, fingerprint) in models.items():
        if (folder / name).exists():
            continue
        print(f"Downloading {name}…", flush=True)
        part = folder / f"{name}.part"
        subprocess.run(["curl", "-L", "--fail", "--progress-bar", "-o", str(part), address], check=True)
        with part.open("rb") as file:
            got = hashlib.file_digest(file, "sha256").hexdigest()
        if got != fingerprint:
            part.unlink()
            raise RuntimeError(f"{name} is not the file blackbird knows; it was thrown away")
        part.replace(folder / name)


_BUILD_OPTIONS = ["-DCMAKE_BUILD_TYPE=Release", "-DBUILD_SHARED_LIBS=OFF", "-DGGML_METAL_EMBED_LIBRARY=ON", "-DGGML_OPENMP=OFF"]


def install_whisper() -> int:
    """OpenAI's Whisper (large-v3-turbo) for voice mode: whisper.cpp built from source, and the
    models, each checked against its known fingerprint. You start this yourself, once."""
    import shutil
    import tempfile

    if whisper_ready():
        print("Whisper is already installed.")
        return 0
    WHISPER_DIR.mkdir(exist_ok=True)
    run = _run_or_say
    try:
        if not WHISPER_LIB.exists():
            address, version, commit = WHISPER_CODE
            uv = shutil.which("uv") or str(Path.home() / ".local/bin/uv")
            print(f"Building whisper.cpp {version} (about a minute)…", flush=True)
            with tempfile.TemporaryDirectory() as folder:
                source, build = Path(folder) / "source", Path(folder) / "source" / "build"
                run("git", "clone", "-q", "--depth", "1", "--branch", version, address, str(source))
                if (got := run("git", "-C", str(source), "rev-parse", "HEAD")) != commit:
                    raise RuntimeError(f"whisper.cpp {version} is not the version blackbird knows ({got[:12]})")
                run(uv, "tool", "run", "cmake", "-S", str(source), "-B", str(build), *_BUILD_OPTIONS,
                    "-DWHISPER_BUILD_TESTS=OFF", "-DWHISPER_BUILD_EXAMPLES=OFF", "-DWHISPER_BUILD_SERVER=OFF")
                run(uv, "tool", "run", "cmake", "--build", str(build), "-j", "6")
                (WHISPER_DIR / "include").mkdir(exist_ok=True)
                for header in [source / "include" / "whisper.h", *(source / "ggml" / "include").glob("*.h")]:
                    shutil.copy(header, WHISPER_DIR / "include")
                shutil.copy(source / "LICENSE", WHISPER_DIR)
                parts = [build / "src/libwhisper.a", *(build / "ggml/src").rglob("libggml*.a")]
                run("/usr/bin/libtool", "-static", "-no_warning_for_no_symbols", "-o", str(WHISPER_LIB), *map(str, parts))
        _fetch_models(WHISPER_DIR, WHISPER_MODELS)
    except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
        print(f"✗ {exc}\n  Voice mode still works with Apple's recognition.")
        return 1
    print("Building the microphone helper with it…", flush=True)
    if listen_binary() is None:
        print("✗ blackbird-listen could not be built: " + (_NOT_BUILT[0] or "it needs Xcode's command line tools")
              + "\n  Apple's tools may be older than this macOS: ~/.local/share/blackbird/bin/setup says what to do.")
        return 1
    print("✓ Whisper is installed: start blackbird --voice again to use it")
    return 0


def install_cohere() -> int:
    """Cohere Transcribe 2 Nano (Apache-2.0) for voice mode: llama.cpp built from source at the version blackbird knows, and the
    model's two files, each checked against its known fingerprint. You start this yourself, once."""
    import shutil
    import tempfile

    if not whisper_ready() and (NO_WHISPER or install_whisper() != 0):
        print("✗ it needs Whisper's voice detector first: blackbird --install-whisper")
        return 1
    COHERE_DIR.mkdir(exist_ok=True)
    run = _run_or_say
    try:
        if not COHERE_LIB.exists():
            address, commit = COHERE_CODE
            uv = shutil.which("uv") or str(Path.home() / ".local/bin/uv")
            print("Building llama.cpp (two or three minutes)…", flush=True)
            with tempfile.TemporaryDirectory() as folder:
                source, build = Path(folder) / "source", Path(folder) / "source" / "build"
                run("git", "init", "-q", str(source))
                run("git", "-C", str(source), "fetch", "-q", "--depth", "1", address, commit)
                run("git", "-C", str(source), "checkout", "-q", commit)
                run(uv, "tool", "run", "cmake", "-S", str(source), "-B", str(build), *_BUILD_OPTIONS,
                    "-DLLAMA_BUILD_TESTS=OFF", "-DLLAMA_BUILD_EXAMPLES=OFF", "-DLLAMA_BUILD_SERVER=OFF", "-DLLAMA_BUILD_UI=OFF")
                run(uv, "tool", "run", "cmake", "--build", str(build), "--target", "mtmd", "-j", "6")
                keep_llama(source, build)
        _fetch_models(COHERE_DIR, COHERE_MODELS)
    except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
        print(f"✗ {exc}\n  Voice mode still works with Whisper.")
        return 1
    print("Getting it ready for this Mac's graphics chip (up to half a minute, only now)…", flush=True)
    if listen_binary() is None or (program := hear_binary()) is None:
        print("✗ the helpers could not be built (they need Xcode's command line tools)")
        return 1
    try:
        said = subprocess.run([str(program), *(str(COHERE_DIR / name) for name in COHERE_MODELS)], stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=120).stdout
    except (OSError, subprocess.SubprocessError) as exc:
        said = str(exc)
    if '"ready":true' not in said:
        print(f"✗ it does not start ({said.strip()[:200]}); voice mode still works with Whisper")
        return 1
    print("✓ Cohere Transcribe is installed: start blackbird --voice again to use it")
    return 0


def keep_llama(source: Path, build: Path) -> None:
    """Of llama.cpp, what blackbird-hear is built with: one library, the headers, the licence."""
    import shutil

    (COHERE_DIR / "include").mkdir(exist_ok=True)
    for header in [source / "include" / "llama.h", *(source / "ggml" / "include").glob("*.h"), *(source / "tools/mtmd").glob("mtmd*.h")]:
        shutil.copy(header, COHERE_DIR / "include")
    shutil.copy(source / "LICENSE", COHERE_DIR)
    parts = [build / "tools/mtmd/libmtmd.a", build / "src/libllama.a", *(build / "ggml/src").rglob("libggml*.a"), *(build / "vendor").rglob("libvendor-*.a")]
    _run_or_say("/usr/bin/libtool", "-static", "-no_warning_for_no_symbols", "-o", str(COHERE_LIB), *map(str, parts))


def _words(text: str) -> list[str]:
    """Words as Apple wrote them; punctuation standing alone joins the word before it."""
    out: list[str] = []
    for token in text.split():
        if re.search(r"\w", token):
            out.append(token)
        elif out:
            out[-1] += token
    return out


def _bare(words: list[str]) -> list[str]:
    return [re.sub(r"[^\w']", "", w).lower() for w in words]


def _after(said: list[str], words: list[str]) -> list[str]:
    """The words beyond those already said (bare words), lined up so that a revised word or two
    does not count as new: Apple rewrites "and my" as "in my" when the next word arrives."""
    if not said:
        return words
    import difflib

    blocks = [b for b in difflib.SequenceMatcher(a=said, b=_bare(words), autojunk=False)
              .get_matching_blocks() if b.size]
    if not blocks:
        return words[len(said):]
    last = blocks[-1]
    more = said[last.a + last.size:]
    if more and said[-2 * len(more):-len(more)] == more:  # it was heard twice, and now only once
        return words[last.b + last.size:]
    return words[min(len(words), last.b + last.size + len(said) - last.a - last.size):]


class AppleEars:
    """Apple's on-device speech recognition through blackbird-listen, sending the same events as
    localdive's listener: start, partial (all you said so far), final (after a pause), level,
    microphone.

    Apple sends a "volatile" draft of the words of the stretch of speech it is on, then (often 2 s
    after you stop) the "final" words of that stretch with each word's time. blackbird acts on the
    draft after a pause, so the final words must not count again: in the 16:47 session every
    sentence ran two or three times ("open my Gmail" opened two Gmail tabs). So it keeps `heard`,
    how far into the audio it has acted, and `said`, the draft words it acted on: final words from
    before `heard` are dropped, and a later draft of the same stretch counts only past `said`.

    A sentence ends after pause_for(sentence) seconds with no new words: PAUSE, or less for a complete
    command (`end_pause`).
    """

    PAUSE = 0.9
    HINT = 0.35  # seconds of silence after which Haiku may start thinking (Live.think_ahead)
    GONE = "Apple's speech recognition stopped"
    extra: list[str] = []  # more options for blackbird-listen

    def __init__(self, on_event, pause_for=None) -> None:
        self.on_event = on_event
        self.pause_for = pause_for or (lambda text: self.PAUSE)
        self.lock = threading.Lock()
        self.proc: subprocess.Popen | None = None
        self.locale = ""
        self.heard = 0.0        # seconds of audio already acted on
        self.said: list[str] = []  # bare words of the open stretch already acted on
        self.said_start = -1.0  # where that stretch began
        self.done: list[str] = []  # final words not yet acted on
        self.done_end = 0.0
        self.draft: list[str] = []  # draft words not yet acted on
        self.draft_all: list[str] = []  # all bare words of the latest draft
        self.draft_start = 0.0
        self.draft_end = 0.0
        self.text = ""
        self.active = False
        self.last = 0.0
        self.closed = False
        self.paused_text, self.pause = "", self.PAUSE
        self.hinted = ""

    def start(self) -> None:
        binary = listen_binary()
        if binary is None:
            raise RuntimeError("blackbird-listen could not be built")
        args = [str(binary), "--words", ",".join(w.replace(",", " ") for w in context_words()), *self.extra]
        if speech_locale():
            args += ["--locale", speech_locale()]
        # Its own session: ctrl-c in the Terminal stops blackbird, which then closes this, instead of
        # killing it first ("microphone problem: Apple's speech recognition stopped").
        self.proc = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL, text=True, bufsize=1,
                                     start_new_session=True)
        ready = threading.Event()
        problem: list[str] = []

        def read() -> None:
            assert self.proc is not None and self.proc.stdout is not None
            for line in self.proc.stdout:
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                kind = event.get("type")
                if kind == "ready":
                    ready.set()
                elif kind == "status" and "locale" in event:
                    self.locale = event["locale"]
                elif kind == "error":
                    problem.append(event.get("message", "error"))
                    if ready.is_set():
                        self._emit("microphone", event.get("message", "error"))
                    ready.set()
                else:
                    with swept():
                        self.result(kind, event)
            ready.set()
            if not self.closed:
                problem.append("blackbird-listen stopped")
                self._emit("microphone", self.GONE)

        threading.Thread(target=read, daemon=True).start()
        threading.Thread(target=self._watch, daemon=True).start()
        if not ready.wait(15) or problem:
            self.close()
            raise RuntimeError(problem[0] if problem else "blackbird-listen did not start")

    def _emit(self, kind: str, value: Any) -> None:
        with self.lock:
            self.on_event(kind, value)

    def result(self, kind: str | None, event: dict) -> None:
        """One line from blackbird-listen (also fed straight in by the tests)."""
        if kind == "level":
            self._emit("level", float(event.get("rms") or 0.0))
            return
        if kind == "microphone":  # which one it listens to, or that every one is silent
            self._emit("which", event)
            return
        if kind not in ("volatile", "final"):
            return
        text = str(event.get("text") or "")
        start, end = float(event.get("start") or 0.0), float(event.get("end") or 0.0)
        with self.lock:
            if kind == "final":
                timed = [w for w in event.get("words") or [] if len(w) == 3]
                if timed:  # each word knows when it was said
                    fresh = _words(" ".join(str(w[0]) for w in timed if (w[1] + w[2]) / 2 > self.heard))
                    ends = [float(w[2]) for w in timed if (w[1] + w[2]) / 2 > self.heard]
                else:
                    fresh = _after(self.said, _words(text)) if self.said else _words(text)
                    ends = [end] if fresh else []
                if self.said:  # the next stretch starts where this one ends
                    self.said = _bare(_after(_bare(_words(text)), [w for w in self.said]))
                    self.said_start = end
                self.done = _words(" ".join(self.done + fresh))
                self.done_end = max([self.done_end] + ends)
                self.draft, self.draft_all = [], []
            else:
                words = _words(text)
                if self.said and abs(start - self.said_start) < 0.05:
                    new = _after(self.said, words)
                    if not new and len(words) > len(self.said) and end > self.heard + 0.3:
                        new = words[len(self.said):]
                    words = new
                elif self.said:
                    self.said = []  # a new stretch of speech
                self.draft, self.draft_all = words, _bare(_words(text))
                self.draft_start, self.draft_end = start, end
            self._update()

    def _update(self) -> None:
        text = " ".join(self.done + self.draft).strip()
        if not re.search(r"\w", text) or text == self.text:
            return
        if not self.active:
            self.active = True
            self.on_event("start", 0.0)
        self.text = text
        self.last = time.monotonic()
        self.on_event("partial", text)

    def _watch(self) -> None:
        """A pause with no new words ends the sentence."""
        while not self.closed:
            time.sleep(0.05)
            with self.lock, swept():
                if not self.active:
                    continue
                if self.text != self.paused_text:  # work out the pause once per new text
                    self.paused_text, self.pause = self.text, self.pause_for(self.text)
                silent = time.monotonic() - self.last
                if silent > self.pause:
                    self._finish()
                elif silent > self.HINT and self.pause >= 0.8 and self.hinted != self.text:
                    self.hinted = self.text
                    self.on_event("pausing", self.text)

    def _finish(self) -> None:
        text = self.text
        if self.draft_all:
            self.said, self.said_start = list(self.draft_all), self.draft_start
            self.heard = max(self.heard, self.draft_end)
        else:
            self.said = []
        self.heard = max(self.heard, self.done_end)
        self.done, self.draft, self.draft_all, self.text, self.active = [], [], [], "", False
        self.on_event("final", text)

    def close(self) -> None:
        self.closed = True
        if self.proc is not None and self.proc.poll() is None:
            try:
                self.proc.stdin.close()  # blackbird-listen stops when its input closes
                self.proc.wait(timeout=3)
            except (OSError, subprocess.SubprocessError):
                self.proc.kill()


_PHANTOM = {"thank you", "thank you very much", "thanks for watching", "thank you for watching", "you", "bye",
            "bye bye", "so", "the", "i'm sorry", "please subscribe", "see you next time", "the end", "oh", "hmm", "mm"}
"""What Whisper writes when it is given a cough or a rustle."""


_UH = re.compile(r"u+h+m*|u+m+|erm+", re.I)


def without_uh(text: str) -> str:
    """Without the "uh" and "um" you say while you think, which Cohere's model writes down ("the new updates, uh, working in this",
    2026-12-28), and without the commas around them; in a list one of them stays ("milk, uh, bread"). The model could leave them
    out itself (<|clean|>), but then it also drops "you know, I mean" and leaves the commas."""
    kept: list[str] = []
    words, large = text.split(), False
    for i, word in enumerate(words):
        bare, first = word.strip(",.…?!;:-–—\"“”"), not kept or kept[-1][-1] in ".?!…"
        after = _bare(words[i + 1:i + 2])
        if _UH.fullmatch(bare) and after not in (["huh"], ["oh"]) and (first or not (len(bare) == 2 and bare.isupper())):  # ("UM" may be a name)
            large = large or first and bare[0].isupper()
            if kept and not first:
                if not any(w.endswith(",") for w in kept[-4:-1]):
                    kept[-1] = kept[-1].rstrip(",")
                if word[-1] in ".?!…":
                    kept[-1] = kept[-1].rstrip(",") + word[len(word.rstrip(".?!…")):]
            continue
        kept.append(word[0].upper() + word[1:] if large else word)
        large = False
    return " ".join(kept).rstrip(",") if len(kept) < len(words) else text


def tidy_reading(text: str, seconds: float = 30.0, apple: str = "") -> str:
    """Whisper's words without its notes on sounds ("(music)"), and without the command it wrote twice
    ("Close Blender. Close Blender. Close"). You may well say "undo that, undo that": it counts once
    only when Apple heard it once, or nobody speaks that fast. seconds: how long the voice was."""
    text = re.sub(r"\[[^\]]*\]|\([^)]*\)|[♪♫]", " ", text)
    text = " ".join(text.split()).strip(" -")
    text = without_uh(text)
    words, bare = text.split(), plain_words(text)
    for size in range(2 if len(words) < 6 else 1, len(words) // 2 + 1):
        if len(bare) == len(words) and all(bare[i] == bare[i % size] for i in range(len(bare) - 1)) and (
                bare[-1] == bare[(len(bare) - 1) % size] or len(bare) > 2 * size and bare[-1] and bare[(len(bare) - 1) % size].startswith(bare[-1])):  # (cut off in the last word)
            heard = len(apple.split())
            if len(words) > (5.0 if size > 1 else 6.5) * max(seconds, 0.4) or 0 < heard <= 1.4 * size:
                return " ".join(words[:size]).rstrip(",")
            break
    return unstuck(text, apple)


def unstuck(text: str, apple: str) -> str:
    """Whisper gets stuck where nothing is said any more, and writes the same words three times and more ("… the things that I'm saying.
    The. The. The. The.", 2026-12-25; 8 of 295 sentences). They stay when Apple heard them twice too; else once if Apple heard
    something there, and not at all if it did not."""
    words = text.split()
    bare, heard = _bare(words), _bare(apple.split())
    for size in range(1, min(8, len(words) // 3) + 1):
        rounds = []  # (where it begins to repeat, where the last whole round ends)
        for left in range(size):  # words of a last, broken-off round
            end = len(bare) - left
            unit = bare[end - size:end]
            if not all(unit) or bare[end:] != unit[:left] and not (left and bare[end:-1] == unit[:left - 1] and unit[left - 1].startswith(bare[-1])):
                continue
            start = end
            while start >= size and bare[start - size:start] == unit:
                start -= size
            rounds.append((start, end))
        start, end = min(rounds, default=(0, 0))
        if end - start < 3 * size:
            continue
        unit = bare[start:start + size]
        if "".join(unit) * 2 in "".join(heard) or size == 1 and heard and (heard[-1] in heard[-2:-1] or re.fullmatch(r"(\d)\1+", heard[-1])) or moves_in(" ".join(unit)) and _game_on():
            return text
        if not heard:  # nobody says a thing five times without Apple hearing a word of it
            return "" if end - start >= 5 * size else text
        return " ".join(words[:start + size * (start == 0 or len(heard) > start)]).rstrip(",")
    return text


_WEIGHTY = {"send", "type", "write", "press", "delete", "remove", "buy", "pay", "post", "submit", "order", "quit"}  # never on Apple's word alone


_ORDERS = {"open", "close", "click", "go", "switch", "show", "play", "scroll", "search"}


_NEVER_EXPECTED = _WEIGHTY | {"yes", "yeah", "ok", "okay", "sure", "confirm", "allow", "do", "reply", "forward", "share", "publish", "call", "enter", "return"}


LATELY: deque = deque(maxlen=80)  # the words of your last requests, and when


def said_before(whisper: str, apple: str) -> str:
    """Whisper's words, but where Apple heard a word you used a moment ago, and Whisper one that sounds nearly the same, that word (not another ending of it: "change", "changing"; nor "Andrew" for "Andrea"). ("Underline every
    Blackbird" … "another Blackbird to underlying", 2026-12-24)."""
    now, words = time.monotonic(), whisper.split()
    lately = {word for word, at in LATELY if now - at < 120}
    ours, theirs = _bare(words), _bare(apple.split())
    if not lately or ours == theirs:
        return whisper
    for kind, a, a2, b, b2 in difflib.SequenceMatcher(None, ours, theirs, autojunk=False).get_opcodes():
        for n, word in enumerate(theirs[b:b2] if kind == "replace" and a2 - a == b2 - b else (), a):
            if word in lately and ours[n] not in lately and len(word) > 4 and ours[n][:4] == word[:4] and len(os.path.commonprefix([ours[n], word])) < min(len(ours[n]), len(word)) - 1 \
                    and difflib.SequenceMatcher(None, ours[n], word).ratio() >= 0.7:
                words[n] = re.sub(r"[\w'’]+", word.capitalize() if words[n][:1].isupper() else word, words[n], count=1)
    new = " ".join(words)
    if new == " ".join(whisper.split()):
        return whisper
    steps = plan(bare_command(whisper))  # (what is understood already stays, and what is to be written; "bold every Blackbard" takes any word)
    return whisper if steps and (any(s.kind in ("type", "search", "url", "open", "quit") for s in steps) or not plan(bare_command(new))) else new


def likelier(whisper: str, apple: str, sure: float = 0.0) -> str:
    """Whisper's words, unless they are no command blackbird knows and Apple heard one that sounds nearly
    the same: "Choose Blender" / "close blender", "Know that" / "undo that". Never for sending.
    Or Whisper got only a piece of it ("it." of "yes close it", said over blackbird's own voice), or was guessing
    (-1.94: "Open the new throne", where Apple had "open Google Chrome"; both 2026-12-23)."""
    whisper = said_before(whisper, apple)
    if re.search(r"\bto\W*$", apple, re.I):  # "Write it to" … "Andrew": at the pause it wrote "Write it too."
        whisper = re.sub(r"\b(t)oo\W*$", r"\1o", whisper, flags=re.I)
    elif (number := re.search(r"\b(by|at|to|until|number|minus|plus|times) (two|four|2|4)\W*$", apple, re.I)) \
            and (m := re.search(r"\b(?:by|bye|buy|at|to|two|until|number|minus|plus|times) (to|too|for)\W*$", whisper, re.I)) \
            and (number[2].lower() in ("two", "2")) == (m[1].lower() != "for"):  # "by two", read as "bye to": it waited 4 s for the rest
        whisper = f"{whisper[:m.start()]}{number[1]} {number[2]}"
    if not apple or same_words(whisper, apple) or len(apple.split()) > 8 or moves_in(whisper) and _game_on():
        return whisper
    ours, heard = _bare(whisper.split()), _bare(apple.split())
    if sure < -0.3 and 0 < len(ours) <= 3 and len(ours) < len(heard) and not (set(heard) - set(ours)) & _WEIGHTY and any(heard[i:i + len(ours)] == ours for i in range(len(heard))):
        return apple
    if sure < -0.5 and 2 <= len(ours) <= 3 and len(ours) < len(heard) == len(apple.split()) and heard[0] in _ORDERS and ours[0] not in _ORDERS and not set(heard) & _WEIGHTY \
            and all(a == b or len(os.path.commonprefix([a, b])) >= 3 for a, b in zip(ours, heard[-len(ours):])):  # "Pinned chat." of "open the last pin chat"
        return " ".join(apple.split()[:-len(ours)]) + " " + whisper
    steps, theirs = plan(bare_command(whisper)), plan(re.sub(r"[ ,]+(?:and|then)$", "", bare_command(fix_heard(apple)), flags=re.I))
    never = ("press", "type", "search", "click") if sure < -0.5 else ("press", "type", "search", "url", "click")
    if steps or not theirs or any(step.kind in never for step in theirs):
        return whisper
    if sure < -1.0 and set(ours) & set(heard):
        return apple
    alike = difflib.SequenceMatcher(None, " ".join(plain_words(whisper)), " ".join(plain_words(apple))).ratio()
    return apple if alike >= 0.6 else whisper


def believable(text: str, sure: float, apple: str, seconds: float, move: float = -1.2) -> bool:
    """Is this what you said, or what Whisper makes of a noise? apple: Apple's words for the same
    sound; sure: Whisper's own average certainty (0 certain; right answers were above -0.45); move: what is enough for a move in a game."""
    words = _bare(text.split())
    if not any(words):
        return False
    if set(words) & set(_bare(apple.split())) or sure > move and seconds >= 0.15 and moves_in(text) and _game_on():
        return True
    if " ".join(words) in _PHANTOM or not apple and words[0] in _FILLER and len(words) == 1:  # "The."
        return False
    return sure > -0.6 if apple else sure > -0.45 and seconds >= 0.15


def not_the_macs(heard: str, mac: str) -> str:
    """What is left of what was heard without what the Mac itself played meanwhile (a video, a song, a call), as it was read from a copy of that sound.
    The two readings are never quite the same ("delete all of them" and "delete all of this"). You may have begun while the video was still talking, or it
    may have gone on after you: three words in a row that are also the Mac's are the Mac's, with a misread word between them, and the rest is yours."""
    words, theirs = heard.split(), [w for w in _bare(mac.split()) if w]
    mine = [(i, w) for i, w in enumerate(_bare(words)) if w]
    if not mine or not theirs:
        return heard
    played = "".join(theirs)

    def sounds_so(part: list[tuple[int, str]]) -> bool:
        """The same sound, cut into other words: "open note s"."""
        letters = "".join(w for _, w in part)
        return len(letters) >= 5 and sum(b.size for b in difflib.SequenceMatcher(None, played, letters, autojunk=False).get_matching_blocks() if b.size > 3) >= 0.8 * len(letters)

    found = [b for b in difflib.SequenceMatcher(None, theirs, [w for _, w in mine], autojunk=False).get_matching_blocks() if b.size]
    blocks = [(b.b, b.b + b.size) for b in found]
    at = {b.b + n: b.a + n for b in found for n in range(b.size)}  # which of the Mac's words each of them is
    gaps = [y - x for x, y in zip([0] + [end for _, end in blocks], [start for start, _ in blocks] + [len(mine)])]
    if sum(end - start for start, end in blocks) >= 0.75 * len(mine) and max(gaps) <= 1:
        return ""
    taken = {i for start, end in blocks if end - start >= 3 for i in range(start, end)}
    if not taken:
        return "" if sounds_so(mine) else heard
    for start, end in blocks * 2:  # shorter ones right beside them
        if {start - 2, start - 1, end, end + 1} & taken:
            taken.update(range(start, end))
    left: list[tuple[int, str]] = []
    run: list[tuple[int, str]] = []
    for i, word in [*enumerate(mine), (len(mine), (0, ""))]:
        if i < len(mine) and i not in taken:
            run.append(word)
            continue
        before, n = i - len(run) - 1, len(run)  # what the Mac said at that place: "my tongue yesterday", heard as "a Tom yesterday"
        start = at[before] + 1 if before in at else max(0, at.get(i, 0) - n - 1)
        there = theirs[start:at[i] if i in at else start + n + 1]
        if n > 1 and not sounds_so(run) and difflib.SequenceMatcher(None, "".join(there), "".join(w for _, w in run), autojunk=False).ratio() < 0.6:
            left += run
        run = []
    return " ".join(words[i] for i, _ in left)


def plain_command(text: str, sure: float, seconds: float) -> bool:
    """A reading that is not sure, but is a whole command that does no harm ("open Notes" at -0.51, and Apple had no words yet: until 2027-01-01 it was
    dropped like a noise, one command in twenty, three of 28 with noise around)."""
    if sure < -0.8 or seconds < 0.35:
        return False
    steps = plan(fix_heard(text)) or []
    return len(steps) == 1 and (steps[0].kind in ("open", "scroll", "tab", "desktop") or steps[0].kind == "keys" and steps[0].data in (
        ["cmd", "c"], ["cmd", "v"], ["cmd", "="], ["cmd", "-"], ["cmd", "0"]))


class WhisperEars(AppleEars):
    """Cohere Transcribe 2 Nano or OpenAI's Whisper for what you said, Apple's recognizer for the words you see while you say it.
    "Whisper" below, and all over this file, is whichever of the two reads (self.by).

    blackbird-listen also hears where your voice begins and ends. That ends a sentence, not a gap
    between Apple's words, which come up to half a second late: "click on don't save" had become
    "click on don" and "save", "I don't like the black hat" two requests (2026-12-22). When your voice
    stops, Whisper reads the sound of the whole sentence (0.25 s) while blackbird waits to see whether
    you go on, so it costs no time. On 48 test commands in Indian English, half of them with a video
    playing, it had 34 right where Apple had 20. Cohere's model takes 0.05-0.1 s. Of 30
    more sentences the two get equally many right in here (29), with a second voice and noise mixed in 24 and Whisper 14, and
    it writes nothing for a cough, a fan or typing, where Whisper wrote "The next tab" (2026-12-28).

    Events as AppleEars, and: reading (Whisper's words so far), resumed (you went on after a
    pause), nothing (it was only a noise). `other`: Apple's words for the last sentence.
    """

    PAUSE = 1.1
    STUCK = 1.8  # a voice goes on but no words come (a video, music): the sentence is over
    LATE = 1.6   # Whisper has not answered: Apple's words will do
    AGAIN = 0.5  # while you talk on: the next reading so long after the last
    LONG = 7.0   # from here on, the sound of what is done is dropped at a breath
    BEFORE = 0.3  # sound before the voice was noticed
    DOUBT = 0.9   # so long after your voice Apple's words are waited for, when the reading is not sure and there are none
    by = "whisper"  # which of the two reads; blackbird-listen says so when it is ready

    apart = False  # what the Mac plays is taken out of the microphone's sound (blackbird-echo.swift)
    knows = False  # and it has learned how that sounds in this room
    mixed = False  # the last reading may have had some of it in it
    mac = ""       # what the Mac itself said meanwhile, if so

    def __init__(self, on_event, pause_for=None, expect=None, more=None) -> None:
        super().__init__(on_event, pause_for)
        self.extra = ["--whisper", str(WHISPER_DIR)]
        if cohere_ready() and (program := hear_binary()):
            self.extra += ["--cohere", str(COHERE_DIR), "--hear", str(program)]
        self.expect = expect or (lambda: "")        # what Whisper should expect to hear
        self.more = more or (lambda text: False)    # is a part of this sentence ready to be done?
        self.on = True          # off: you are not talking to blackbird, so nothing is read
        self.ready = False
        self.loading, self.made = True, time.monotonic()  # Whisper takes 0.4 s to get ready, on a busy Mac 1.5
        self.voice = False      # someone is speaking now
        self.voice_at = 0.0     # since when, by the clock
        self.spoke = 0.0
        self.began: float | None = None  # where this sentence began, in seconds of sound
        self.ended, self.ended_at = 0.0, 0.0  # where the voice last stopped, and when that was
        self.clock = (0.0, time.monotonic())  # seconds of sound so far, and when that was
        self.number = 0
        self.asked, self.asked_whole, self.asked_at = 0, False, 0.0
        self.guess: dict[str, Any] | None = None  # a reading begun before it was sure that the voice had stopped
        self.guessed_at = 0.0
        self.words: str | None = None  # what was said, as far as the two can tell
        self.read = self.compared = ""  # what Whisper read, and Apple's words it was held against
        self.sure = 0.0
        self.other = ""
        self.forced = False     # over, though the detector still hears a voice
        self.hurry = False      # you let go of the key: no more waiting
        self.breaths: list[dict[str, Any]] = []  # in this sentence: where the voice stopped and went on, and the words before
        self.answered_at = 0.0
        self.stray_at = 0.0     # Apple heard words where the detector heard no voice
        self.stray = False
        self.doubt: dict[str, Any] | None = None  # a reading that is not sure, while Apple has no words yet
        self.finished = threading.Event()

    def sound_now(self) -> float:
        at, when = self.clock
        return at + time.monotonic() - when

    # from blackbird-listen

    def result(self, kind: str | None, event: dict) -> None:
        if "now" in event:
            self.clock = (float(event["now"]), time.monotonic())
        if kind == "voice":
            with self.lock:
                self._voice(event)
        elif kind == "whisper":
            with self.lock:
                self._answer(event)
        elif kind == "sound":
            self.apart, self.knows = bool(event.get("copy", self.apart)), bool(event.get("knows", self.knows))
            self.on_event("sound", event)
        else:
            super().result(kind, event)

    def certain(self, sure: float) -> float:
        """On Whisper's scale, which likelier, believable and the rest go by. Cohere's model is surer of itself, right or wrong:
        of its right answers one in twenty is below -0.18 (Whisper: -0.35), of its wrong ones half are below -0.24 (-0.39)."""
        return 2 * sure if self.by == "cohere" else sure

    def _voice(self, event: dict) -> None:
        at = float(event["at"])
        if event.get("perhaps"):  # quiet for 64 ms: read it now, and when it is sure (after 160 ms) the words are there
            if self.voice and self.began is not None and not self.forced and not self.asked and time.monotonic() - self.guessed_at > 0.25:
                self.guessed_at, ended = time.monotonic(), self.ended
                self.ended = at
                self._ask(whole=True)
                self.guess = {"at": at, "id": self.asked, "event": None} if self.asked else None
                self.ended, self.asked, self.asked_whole = ended, 0, False
            return
        if event.get("on"):
            self.voice, self.voice_at = True, time.monotonic()
            if self.began is None:
                self._begin(max(self.heard, at - self.BEFORE), at)
            else:
                if self.breaths and "on" not in self.breaths[-1]:
                    self.breaths[-1]["on"] = at
                self.words, self.forced, self.stray, self.doubt = None, False, False, None
                self.asked_whole = False  # (a reading under way still tells what you said before the breath)
                self.on_event("resumed", None)
        else:
            self.voice = False
            if self.began is not None and not self.forced:
                self.ended, self.ended_at = at, time.monotonic() - max(0.0, float(event["now"]) - at)
                self.asked, guess, self.guess = 0, self.guess, None
                if guess is not None and guess["id"] == self.number and abs(guess["at"] - at) < 0.02:
                    self.asked, self.asked_whole = guess["id"], True
                else:
                    self._ask(whole=True)
                self.breaths.append({"off": at, "id": self.asked, "words": None})
                if self.asked and guess is not None and guess["id"] == self.asked and guess["event"] is not None:
                    self._answer(guess["event"])

    def _begin(self, at: float, voice: float | None = None) -> None:
        self.spoke = at if voice is None else voice  # where the voice itself was noticed
        self.began, self.words, self.asked, self.asked_at = at, None, 0, time.monotonic()
        self.forced = self.hurry = self.stray = False
        self.doubt = None
        self.mixed, self.mac = False, ""
        self.breaths, self.answered_at = [], time.monotonic()
        self.stray_at, self.text, self.last, self.active = 0.0, "", time.monotonic(), True
        self.on_event("start", 0.0)

    def _ask(self, whole: bool) -> None:
        """Let Whisper read this sentence: whole, or as far as it has got."""
        self.asked_at = time.monotonic()
        if not (self.on and self.ready) or self.proc is None or (not whole and self.asked):
            return
        self.number += 1
        self.asked, self.asked_whole = self.number, whole
        request = {"id": self.number, "from": round(self.began or 0.0, 3), "prompt": self.expect()}
        if whole and not self.forced:
            request["to"] = round(self.ended + 0.25, 3)
        if self.by == "cohere":
            request["names"] = "\n".join(expected_names((self.ended if whole and not self.forced else self.sound_now()) - self.spoke))
        try:
            self.proc.stdin.write(json.dumps(request) + "\n")
            self.proc.stdin.flush()
        except (OSError, ValueError):
            self.asked = 0

    def _answer(self, event: dict) -> None:
        if "ready" in event:
            self.ready, self.loading, self.by = bool(event["ready"]), False, str(event.get("by") or "whisper")
            self.on_event("whisper", self.ready)
            if self.ready and self.began is not None and not self.voice and self.words is None and not self.asked:
                self._ask(whole=True)  # it was said while Whisper still loaded (2026-12-24: on a busy Mac the first word was lost)
            return
        if self.guess is not None and event.get("id") == self.guess["id"]:
            self.guess["event"] = event
            return
        if event.get("id") != self.asked or self.began is None:
            return  # you went on, or the sentence is over
        self.asked, whole, seconds = 0, self.asked_whole, float(event.get("seconds") or 0.0)
        self.answered_at = time.monotonic()
        voice = max(0.0, self.ended - self.spoke) if whole else seconds
        text, sure = tidy_reading(str(event.get("text") or ""), voice, self.text), self.certain(float(event.get("sure") or 0.0))
        self.mixed, self.mac = "mac" in event, str(event.get("mac") or "")  # (only when it is not beyond doubt that it was you)
        if self.mixed and text:
            yours = float(event.get("yours", 1.0))
            text = "" if yours < 0.5 or yours < 0.75 and sure < -0.4 else not_the_macs(text, self.mac)
            if whole and not text:
                self._over()
                self.on_event("nothing", "the Mac's own sound")
                return
        apple = self._apples()
        gaps = [b["on"] - b["off"] for b in self.breaths if "on" in b]
        text = moves_heard(text, voice - sum(gaps), apple, 1 + len(gaps), " ".join(next((b["words"] or [] for b in reversed(self.breaths) if "on" in b), [])))
        text = how_much(meant_write(text, apple))
        for breath in self.breaths:
            if breath["id"] == event["id"]:
                breath["words"] = text.split()
        if not whole:
            if text:
                self.on_event("reading", text)
            return
        if self.stray and not set(_bare(text.split())) & set(_bare(apple.split())):
            text = ""  # no voice, and the two do not agree: nothing was said
        elif not believable(text, sure, apple, voice, -2.5 if self.by == "cohere" else -1.2):  # (Cohere's writes nothing at all for a noise; an "Up." at -1.45 was lost)
            if self.by == "cohere" and not apple and believable(text, 0.0, "", voice) and not plain_command(text, sure, voice):
                self.doubt = event  # Apple's words come up to half a second later: they decide (_tick)
                return
            text = apple or (text if self.by == "cohere" and plain_command(text, sure, voice) else "")
        self.read = text
        text, self.compared = how_much(meant_write(likelier(text, apple, sure), text)), self.text
        self.words, self.sure = text, sure
        if not text:
            self._over()
            self.on_event("nothing", None)
            return
        self.pause = self.pause_for(text)
        self.on_event("reading", text)
        if self.pause >= 0.3 and not self.hurry:  # (what is done at once is not thought about ahead: Live._think_ahead)
            self.on_event("pausing", text)

    def _apples(self) -> str:
        """Apple's words, without those of a video that runs."""
        return not_the_macs(self.text, self.mac) if self.mac else self.text

    def _update(self) -> None:
        """Apple has new words (or changed some)."""
        text = " ".join(self.done + self.draft).strip()
        end = max(self.draft_end, self.done_end)
        if self.began is None:
            if not re.search(r"\w", text):
                return
            if self.voice:  # the detector never stopped hearing one (a video): your next sentence
                self._begin(max(self.heard, self.sound_now() - 1.5))
            elif end <= self.heard + 0.35:
                self._forget()  # the end of what is already done
                return
            else:
                self.stray_at = self.stray_at or time.monotonic()
                return
        elif self.draft and not self.done and end < self.began + 0.2:
            self._forget()
            return
        if text == self.text or not re.search(r"\w", text):
            return
        self.text, self.last = text, time.monotonic()
        self.on_event("partial", text)
        self._read_on(time.monotonic())

    def _read_on(self, now: float) -> None:
        """While you talk on: read what you have said so far, when a part of it may be over."""
        if self.on and self.voice and not self.asked and now - max(self.answered_at, self.voice_at) >= self.AGAIN and self.more(self.text):
            self._ask(whole=False)

    def shorten(self, words: list[str], sure: int) -> int:
        """Drop the sound up to a breath when the n words before it are certain (n <= sure); returns n. words: the latest reading.
        (Called from on_event, with the lock held.) A paragraph of a minute stays as quick to read as a sentence, and Whisper
        never gets more than the 30 s it can look at."""
        if self.began is None or not self.voice or self.sound_now() - self.began < self.LONG:
            return 0
        for breath in reversed(self.breaths):
            before = breath["words"]
            if "on" not in breath or not before or breath["on"] - self.began < 2.5:
                continue
            n = len(before)
            if n < len(words) and n <= sure and _bare(before) == _bare(words[:n]):
                cut = breath["on"] - min(self.BEFORE, (breath["on"] - breath["off"]) / 2)
                self.heard = max(self.heard, breath["off"] + 0.05)
                self.began, self.spoke, self.asked = cut, breath["on"], 0
                self.breaths = [b for b in self.breaths if b["off"] > cut]
                self._forget()  # (Apple's next words are only those after these)
                self.text, self.last = "", time.monotonic()
                return n
        return 0

    def _forget(self) -> None:
        """Apple's words so far belong to what is already done."""
        if self.draft_all:
            self.said, self.said_start = list(self.draft_all), self.draft_start
        self.done, self.draft = [], []

    # the end of a sentence

    def _watch(self) -> None:
        while not self.closed:
            time.sleep(0.03)
            with self.lock, swept():
                self._tick(time.monotonic())

    def _tick(self, now: float) -> None:
        if self.began is None:
            if self.stray_at and now - self.stray_at > 0.8:  # too quiet for the detector? let Whisper listen
                self._begin(self.heard)
                self.stray, self.text = True, " ".join(self.done + self.draft).strip()
                self.ended, self.ended_at = self.sound_now(), now - 0.5
                self._ask(whole=True)
            return
        if self.voice and not self.forced:
            if self.text and now - self.last > self.STUCK:
                self.forced, self.ended, self.ended_at, self.asked = True, self.sound_now(), self.last, 0
                self._ask(whole=True)
            else:
                self._read_on(now)
            return
        silent = now - self.ended_at
        if self.doubt is not None:
            event = self.doubt
            if self.text:
                self.doubt, self.asked, self.asked_whole = None, event["id"], True
                self._answer(event)
            elif silent > self.DOUBT:
                self._over()
                self.on_event("nothing", None)
            return
        if self.words is not None:
            if self.text != self.compared and self.pause >= 0.8:  # Apple's words came after Whisper's
                self.compared = self.text
                if (text := likelier(self.read, self._apples(), self.sure)) != self.words:
                    self.words, self.pause = text, self.pause_for(text)
            if silent > self.pause or self.hurry:
                self._finish()
        elif not (self.on and self.ready) or now - self.asked_at > self.LATE:  # Apple's words alone
            if self.text:
                if self.text != self.paused_text:
                    self.paused_text, self.pause = self.text, self.pause_for(self.text)
                if self.hurry or now - max(self.last, self.ended_at) > self.pause:
                    self.words, self.mixed = self.text, self.mixed or not self.knows
                    self._finish()
            elif silent > self.LATE and not (self.on and self.loading and now - self.made < 6.0):
                self._over()
                self.on_event("nothing", None)

    def _finish(self) -> None:
        text, self.other = self.words or "", self.text
        self._over()
        self.on_event("final", text)

    def _over(self) -> None:
        self.heard = max(self.heard, self.ended + 0.1)
        self._forget()
        self.began, self.words, self.asked, self.text, self.active = None, None, 0, "", False
        self.forced = self.hurry = self.stray = False
        self.doubt = None
        self.stray_at = 0.0
        self.finished.set()

    # the talk key

    def turn_on(self) -> None:
        """You pressed the key: what was said before that is not for blackbird."""
        with self.lock:
            self.on = True
            if self.began is not None:
                self.began = max(self.began, self.sound_now() - 0.5)
                self._forget()
                self.words, self.asked, self.text = None, 0, ""

    def turn_off(self, wait: float = 1.0) -> None:
        """You let go of the key, or pressed it again: the sentence you were saying ends here."""
        with self.lock:
            open_now = self.began is not None
            self.finished.clear()
        if open_now:
            if self.voice:
                time.sleep(0.12)  # the last bit of sound is still on its way
            with self.lock:
                if self.began is not None:
                    self.hurry = True
                    if self.voice and not self.forced:
                        self.forced, self.ended, self.ended_at = True, self.sound_now(), time.monotonic()
                        self._ask(whole=True)
            if not self.finished.wait(wait):
                with self.lock:
                    if self.began is not None:
                        self.words = self.words or self.text
                        self._finish()
        self.on = False


KEYS_SOURCE = Path(__file__).resolve().with_name("blackbird-keys.swift")
KEYS_BIN = KEYS_SOURCE.with_suffix("")
_KEY_SIGNS = {"ctrl": "⌃", "control": "⌃", "alt": "⌥", "option": "⌥", "opt": "⌥", "cmd": "⌘", "command": "⌘",
              "shift": "⇧"}


def talk_key_label(spec: str = TALK_KEY) -> str:
    """"ctrl+alt+space" -> "⌃⌥Space", "twice+fn" -> "fn twice", "twice+right-shift" -> "right Shift twice"."""
    parts = [p for p in spec.lower().replace(" ", "").split("+") if p]
    if not parts:
        return spec
    if parts[0] == "twice":
        side, _, key = parts[-1].partition("-")
        return f"{side} {key.capitalize()} twice" if key else f"{side} twice"
    return "".join(_KEY_SIGNS.get(p, p) for p in parts[:-1]) + parts[-1].capitalize()


def talk_key_hold(spec: str = TALK_KEY) -> str:
    """How to talk only for as long as it is held."""
    return "hold the second tap" if talk_key_args(spec)[:1] == ["--twice"] else "hold it"


def talk_key_args(spec: str = TALK_KEY) -> list[str]:
    """What blackbird-keys is started with for this shortcut; nothing when it names no key."""
    parts = [p for p in spec.lower().replace(" ", "").split("+") if p]
    if not parts:
        return []
    return ["--twice", parts[-1]] if parts[0] == "twice" else ["--key", parts[-1], "--mods", ",".join(parts[:-1])]


def window_key_args(key: str = WINDOW_KEY) -> list[str]:
    """What the login helper is started with for the window's key; nothing without one, or if the talk key is the same."""
    return [] if key in ("", "off") or talk_key_args()[-1:] == [key] else ["--window", key]


def chime(name: str) -> None:
    """A soft macOS sound when listening turns on (Tink) or off (Pop)."""
    sound = Path(f"/System/Library/Sounds/{name}.aiff")
    if sound.exists():
        subprocess.Popen(["afplay", "-v", "0.5", str(sound)], stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)


class TalkKey:
    """The system-wide shortcut for voice mode (blackbird-keys, Swift): calls on_down / on_up."""

    def __init__(self, on_down, on_up) -> None:
        self.on_down, self.on_up = on_down, on_up
        self.proc: subprocess.Popen | None = None

    def start(self, spec: str = TALK_KEY) -> str | None:
        """Register the shortcut; returns why not, or None when it works."""
        if not talk_key_args(spec):
            return f"no key in {spec!r}"
        binary = swift_binary(KEYS_SOURCE, KEYS_BIN)
        if binary is None:
            return "blackbird-keys could not be built (it needs Xcode's command line tools)"
        self.proc = subprocess.Popen([str(binary), *talk_key_args(spec)],
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                     text=True, bufsize=1, start_new_session=True)
        ready, _, _ = select.select([self.proc.stdout], [], [], 5.0)
        first = self.proc.stdout.readline().strip() if ready else "error it did not answer"
        if first != "ready":
            self.close()
            return first.removeprefix("error ") or "it stopped"
        threading.Thread(target=self._read, daemon=True).start()
        return None

    def _read(self) -> None:
        proc = self.proc
        for line in proc.stdout if proc is not None else []:
            event = line.strip()
            try:
                if event == "down":
                    self.on_down()
                elif event == "up":
                    self.on_up()
            except Exception:
                pass

    def close(self) -> None:
        proc, self.proc = self.proc, None
        if proc is not None:
            try:
                proc.stdin.close()
            except OSError:
                pass
            try:
                proc.wait(timeout=1)
            except subprocess.TimeoutExpired:
                proc.terminate()


TALK_SOCKET = LIVE_DIR / "talk.sock"
AGENT_PID = LIVE_DIR / "hotkey-agent.pid"
AGENT_LABEL = "com.blackbird.hotkey"
AGENT_PLIST = Path.home() / "Library" / "LaunchAgents" / f"{AGENT_LABEL}.plist"


def _my_tty() -> str:
    try:
        return os.ttyname(sys.stdin.fileno())
    except OSError:
        return ""


def _terminal(script: str) -> str:
    """AppleScript to Terminal (this window's own app: no permission prompt)."""
    try:
        return subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=3).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def _front_running_app() -> Any:
    """The app in front, asked fresh (NSWorkspace's answer goes stale in a process without a run
    loop: it kept saying Terminal with Finder in front, 2026-12-21)."""
    try:
        asn = subprocess.run(["lsappinfo", "front"], capture_output=True, text=True, timeout=2).stdout.strip()
        info = subprocess.run(["lsappinfo", "info", "-only", "pid", asn], capture_output=True, text=True,
                              timeout=2).stdout
        pid = int(re.search(r"=\s*(\d+)", info).group(1))
        from AppKit import NSRunningApplication
        return NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
    except Exception:
        return None


def my_window_in_front() -> bool:
    """Is the Terminal tab running this blackbird the one you are looking at?"""
    if BRIDGE is not None:
        return BRIDGE.shown
    tty = _my_tty()
    if not tty:
        return False
    app = _front_running_app()
    if app is not None and app.bundleIdentifier() != "com.apple.Terminal":
        return False
    return _terminal(f'tell application "Terminal" to return (tty of selected tab of front window) is "{tty}"') == "true"


def bring_up() -> bool:
    """Bring the Terminal tab running this blackbird to the front (macOS 27 ignores a background
    process activating a window directly; Terminal doing it for itself works)."""
    if BRIDGE is not None:
        return True  # the app shows its window itself, before we hear of the key
    tty = _my_tty()
    if not tty:
        return D.focus_home()
    return _terminal(f'''tell application "Terminal"
    repeat with w in windows
        repeat with t in tabs of w
            if tty of t is "{tty}" then
                set selected of t to true
                set index of w to 1
                activate
                return "ok"
            end if
        end repeat
    end repeat
end tell
return "no"''') == "ok"


def front_app() -> Any:
    """The app in front, unless it is Terminal (then None)."""
    if BRIDGE is not None:
        return None  # it stays in front: the window floats over it
    app = _front_running_app()
    return None if app is None or app.bundleIdentifier() == "com.apple.Terminal" else app


def go_back(app: Any) -> None:
    """Give the keyboard back to the app you were in before blackbird came up."""
    if BRIDGE is not None:
        PANEL.give_way()
        return
    if app is None:
        D.focus_target()
        return
    try:
        app.activateWithOptions_(0)
    except Exception:
        D.focus_target()


def agent_running() -> bool:
    """Is the login helper (blackbird-keys --agent) holding the talk key?"""
    try:
        os.kill(int(AGENT_PID.read_text().strip()), 0)
        return True
    except (OSError, ValueError):
        return False


class TalkSocket:
    """Presses of the talk key sent by the login helper (one datagram each: down / up), and of the window's (window)."""

    def __init__(self, on_down, on_up, on_window=lambda: None) -> None:
        import socket
        LIVE_DIR.mkdir(exist_ok=True)
        TALK_SOCKET.unlink(missing_ok=True)
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        self.sock.bind(str(TALK_SOCKET))
        self.on_down, self.on_up, self.on_window = on_down, on_up, on_window
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        while True:
            try:
                event = self.sock.recv(64).decode().strip()
            except OSError:
                return
            try:
                if event == "down":
                    self.on_down()
                elif event == "up":
                    self.on_up()
                elif event == "window":
                    self.on_window()
            except Exception:
                pass

    def close(self) -> None:
        try:
            self.sock.close()
        finally:
            TALK_SOCKET.unlink(missing_ok=True)


def install_hotkey(remove: bool = False) -> int:
    """Start (or remove) the login helper that owns the talk key everywhere."""
    domain = f"gui/{os.getuid()}"
    subprocess.run(["launchctl", "bootout", f"{domain}/{AGENT_LABEL}"], capture_output=True)
    if remove:
        AGENT_PLIST.unlink(missing_ok=True)
        AGENT_PID.unlink(missing_ok=True)
        print("removed the talk key's helper: the key now works only while blackbird --voice runs")
        return 0
    binary = swift_binary(KEYS_SOURCE, KEYS_BIN)
    if binary is None:
        print("blackbird-keys could not be built (it needs Xcode's command line tools: xcode-select --install)")
        return 1
    if not talk_key_args():
        print(f"no key in {TALK_KEY!r}")
        return 1
    check = subprocess.run([str(binary), *talk_key_args(), *window_key_args()],
                           input="", capture_output=True, text=True, timeout=10)
    if not check.stdout.startswith("ready"):
        print(f"{talk_key_label()} can't be used: {check.stdout.strip().removeprefix('error ')}")
        return 1
    import plistlib
    LIVE_DIR.mkdir(exist_ok=True)
    AGENT_PLIST.parent.mkdir(parents=True, exist_ok=True)
    AGENT_PLIST.write_bytes(plistlib.dumps({
        "Label": AGENT_LABEL,
        "ProgramArguments": [str(binary), "--agent", *talk_key_args(), *window_key_args()],
        "RunAtLoad": True,
        "KeepAlive": True,
        "LimitLoadToSessionType": "Aqua",
        "ProcessType": "Interactive",
        "StandardOutPath": str(LIVE_DIR / "hotkey-agent.log"),
        "StandardErrorPath": str(LIVE_DIR / "hotkey-agent.log"),
    }))
    loaded = subprocess.run(["launchctl", "bootstrap", domain, str(AGENT_PLIST)], capture_output=True, text=True)
    if loaded.returncode != 0:
        print(f"launchctl could not start the helper: {loaded.stderr.strip()}")
        return 1
    for _ in range(30):
        if agent_running():
            break
        time.sleep(0.1)
    if window_key_args():
        print(f"✓ {talk_key_label('twice+' + WINDOW_KEY)} shows blackbird's window and puts it away")
    print(f"✓ {talk_key_label()} now opens blackbird from any app, and starts with your Mac.\n"
          f"  Running blackbird --voice windows pick it up when restarted. Remove: blackbird --uninstall-hotkey")
    if talk_key_args() == ["--twice", "fn"]:
        print("  macOS does something of its own at each tap of fn: it changes the keyboard layout, or opens the emoji picker.\n"
              "  To stop that: System Settings › Keyboard › “Press 🌐 key to” › Do Nothing")
    return 0


class Voice:
    """localdive's offline speech models (Moonshine to listen, Silero to hear when you speak,
    Kokoro to answer), always on.

    You see your words as you say them. A sentence is acted on after a short pause; "stop" is acted
    on at once, from the words so far. blackbird keeps listening while it speaks: localdive's echo
    filter and without_echo drop its own voice, and your voice cuts it off.
    """

    ECHO_TAIL = 1.5  # seconds after a reply in which the room may still carry it back

    def __init__(self, live: "Live", printer: Printer) -> None:
        from localdive.config import load_config
        from localdive.voice.setup import VoiceSetup

        self.setup = VoiceSetup(load_config())  # your localdive voice settings: devices, voice
        self.live, self.printer = live, printer
        self.listener: Any = None
        self.speaker: Any = None
        self.spoken = ""
        self.speaking = False
        self.quiet_since = 0.0
        self.opened = 0.0
        self.loudest = 0.0
        self.warned = False
        self.microphone = ("", "")  # the one it listens with, and the one it is instead of
        self.talker: threading.Thread | None = None
        self.loader: threading.Thread | None = None
        self.ears: AppleEars | None = None
        self.engine = ""
        self.closing = False
        self.reopened: list[float] = []
        self.remarks: list[float] = []  # when long remarks came that asked for nothing, while sound played
        self.told_at = -1e9  # when you last told it something that blackbird knows
        self.clauses = Clauses(self._hand_on, note=printer.line, typing=self.live.begin_typing, telling=lambda: self.live.standing is not None, dictating=self.live.dictating)
        # Listening is turned on and off with the talk key (2026-12-21: what you say while it is on is
        # all for blackbird; while it is off, nothing is). Tap: on / off. Hold: on while held.
        self.listening = ALWAYS_LISTEN
        self.key: "TalkKey | bool | None" = None
        self.socket: "TalkSocket | None" = None
        self.came_from: Any = None  # the app you were in when blackbird came up
        self.pressed_at = 0.0
        self.by_press = False      # this press turned listening on (so a long hold is push-to-talk)
        self.current = ""          # the sentence heard so far, while listening
        self.last_heard = ""       # the sentence heard so far, listening or not
        self.skip = ""             # words of this sentence said before listening turned on
        self.partial_at = 0.0
        self.switch = threading.Lock()

    HOLD = 0.5  # a press this long or longer is held: listening stops when you let go
    muted = False  # replies are only shown
    ears: "AppleEars | None" = None
    backup: "subprocess.Popen | None" = None  # macOS's own voice, when the other one cannot be heard

    def key_down(self) -> None:
        """Not listening: come up and listen. Listening but hidden: come up. Listening and in
        front: stop and go back to the app you were in."""
        whisper = isinstance(self.ears, WhisperEars)
        if whisper and not self.listening:  # at once: you may already be speaking
            self.ears.turn_on()
        in_front = my_window_in_front()
        if whisper and self.listening and in_front:
            self.ears.turn_off()  # hands over the sentence you were saying
        with self.switch:
            if self.listening and in_front:
                self._stop_listening()
                self.by_press, self.live.taking = False, None
                return
            self.came_from = front_app() or self.came_from
            was_listening = self.listening
            self.listening, self.by_press, self.pressed_at = True, True, time.monotonic()
            if not was_listening:
                self.skip, self.current = "" if whisper else self.last_heard, ""
        if not in_front:
            threading.Thread(target=bring_up, daemon=True).start()  # pop up: you can type here too
        if was_listening:
            return
        chime("Tink")
        self.printer.line(f"🎙 listening · {talk_key_label()} again to stop, or {talk_key_hold()} while you talk")
        if EYES is not None:
            EYES.stir()
        if hasattr(self.live.haiku, "wake"):
            self.live.haiku.wake(sure=True)

    def hang_up(self) -> None:
        """You said that it need not listen any more. What it is doing goes on."""
        self.current = ""  # ("hang up" itself)
        if isinstance(self.ears, WhisperEars):
            self.ears.turn_off()
        with self.switch:
            if self.listening:
                self.current = ""
                self._stop_listening()
            self.by_press, self.live.taking = False, None

    def key_up(self) -> None:
        with self.switch:
            held = self.by_press and time.monotonic() - self.pressed_at >= self.HOLD
            self.by_press = False
        if held and self.listening:  # push-to-talk: what you said goes now, once its last words are in
            if isinstance(self.ears, WhisperEars):
                self.ears.turn_off()
            end = time.monotonic() + (0.0 if isinstance(self.ears, WhisperEars) else 0.8)
            while time.monotonic() < end and time.monotonic() - self.partial_at < 0.3:
                time.sleep(0.05)
            with self.switch:
                if self.listening:
                    self._stop_listening()

    def _stop_listening(self) -> None:
        """Turn listening off (with self.switch held); the sentence you were saying goes now."""
        self.listening = False
        text, self.current = self.current, ""
        self.printer.clear()
        if text:
            self.clauses.final(text)
        chime("Pop")
        self.printer.line(f"  \033[2m🎙 not listening · {talk_key_label()} to talk\033[0m")
        if not self.live.busy():  # back to the app you were in
            came_from = self.came_from
            threading.Thread(target=lambda: my_window_in_front() and go_back(came_from), daemon=True).start()

    def start(self) -> None:
        """Open the microphone, with Apple's recognizer when its model is installed, else with
        Moonshine; load the voice in the background. Raises when neither works."""
        why = "--moonshine"
        if not MOONSHINE:
            installed, why = apple_speech_status()
            if installed:
                try:
                    self.ears = self._new_ears()
                    self.ears.start()
                    reader = "Cohere Transcribe 2 Nano" if "--cohere" in self.ears.extra else "Whisper (large-v3-turbo)"
                    self.engine = (f"{reader} on this Mac, " if isinstance(self.ears, WhisperEars) else "") \
                        + f"Apple's on-device recognition ({self.ears.locale or why})"
                except Exception as exc:
                    self.ears, why = None, str(exc)
            else:
                why = (f"Apple's speech model for {why} is not installed: run blackbird --install-speech"
                       if why and " " not in why else why)
        if self.ears is None:
            self.setup.require(["listen"])
            self.listener = self.setup.listener(self._heard)
            self.engine = f"localdive's Moonshine ({why})"
        self.opened = time.monotonic()
        self.let_speak(not self.muted)

    def _new_ears(self) -> AppleEars:
        if not whisper_ready():
            return AppleEars(self._heard, pause_for=end_pause)
        ears = WhisperEars(self._heard, pause_for=voice_pause, expect=expected_words, more=self.clauses.ready_for_more)
        ears.on = self.listening
        return ears

    def let_speak(self, on: bool) -> None:
        """Read answers aloud, or not. Its voice is loaded only for that: it takes 0.8 GB of memory (until 2026-12-30 it always was)."""
        self.muted = not on
        if on and self.speaker is None and (self.loader is None or not self.loader.is_alive()):
            self.loader = threading.Thread(target=self._load_speaker, daemon=True)
            self.loader.start()
        elif not on:
            self.hush()

    def _load_speaker(self) -> None:
        try:
            self.speaker = self.setup.speaker()
        except Exception as exc:
            self.printer.line(f"  (replies are not spoken: {exc})")

    def _reopen(self) -> None:
        """Start Apple's recognizer again after it stopped (at most 3 times a minute)."""
        now = time.monotonic()
        self.reopened = [t for t in self.reopened if now - t < 60] + [now]
        if len(self.reopened) > 3:
            self.printer.line("  🎙 listening stopped for good; typing still works. Type blackbird --voice to "
                              "start afresh.")
            return
        time.sleep(0.5)
        try:
            ears = self._new_ears()
            ears.start()
            self.ears = ears
            self.printer.line("  🎙 listening again")
        except Exception as exc:
            self.printer.line(f"  🎙 could not listen again: {exc}")

    def close(self) -> None:
        self.closing = True
        if self.loader is not None:
            self.loader.join(timeout=5)  # quitting mid-load makes onnxruntime print an error
        self.hush()
        if self.ears is not None:
            self.ears.close()
        if self.listener is not None:
            self.listener.close()

    def _silent(self, which: dict | None) -> None:
        """Nothing but silence. The permission is to blame only when it is not there: on 2026-12-28 it was, and the headphones' microphone was muted."""
        self.warned = True
        if which is None or not which.get("allowed"):
            self.printer.line(f"  🎙 the microphone sends only silence. Allow {HOST} in System Settings → "
                              "Privacy & Security → Microphone, then start blackbird again.")
        else:
            self.printer.line(f"  🎙 the microphone sends only silence ({which['silent']}). It may be muted. Choose another in System Settings → Sound → Input.")

    # what the microphone hears (on the listener's thread)

    def _heard(self, kind: str, value: Any) -> None:
        from localdive.voice.commands import fixed_request

        if kind == "level":
            self.loudest = max(self.loudest, float(value))
            if not self.warned and self.ears is None and self.loudest < 1e-6 and time.monotonic() - self.opened > 4:  # (blackbird-listen says it itself)
                self._silent(None)
        elif kind == "which":
            if value.get("silent"):
                self._silent(value)
            elif value.get("hears"):
                self.warned = False
                self.printer.line("  🎙 microphone back")
            elif (now := (value.get("using"), value.get("instead"))) != self.microphone:
                self.microphone = now
                self.printer.line(f"  🎙 the {now[1]} is {value.get('why') or 'silent'}, so I'm listening with the {now[0]}")
        elif kind == "microphone":
            self.printer.line(f"  🎙 microphone problem: {value}" if value else "  🎙 microphone back")
            if value:
                self.clauses.broke_off()
            if value == AppleEars.GONE and not self.closing:
                threading.Thread(target=self._reopen, daemon=True).start()
        elif kind == "start":
            self.last_heard, self.skip = "", ""
            if self.listening:
                self.clauses.begin()
                if EYES is not None:
                    EYES.stir()  # read the screen while you speak, ready when you finish
                if hasattr(self.live.haiku, "wake"):
                    self.live.haiku.wake()
        elif kind == "whisper":
            if not value:
                self.printer.line("  🎙 Whisper could not be loaded; listening with Apple's recognition")
            elif "--cohere" in self.ears.extra and self.ears.by != "cohere":
                self.printer.only_log("  🎙 Cohere's model stopped or could not start; Whisper reads instead")
        elif kind == "sound":  # how well the Mac's own sound is kept out
            if "less" in value:
                said = f"{value['less']:g} dB taken out, heard {value.get('delay_ms', 0):g} ms after it is played{'' if value.get('sure') else ', still learning the room'}"
            elif "moved_ms" in value:
                said = f"found it {value['moved_ms']:g} ms after it is played"
            elif "copy" in value:
                said = "kept out" if value["copy"] else f"cannot be kept out: {value.get('why')}"
            else:
                return
            self.printer.only_log(f"  🔇 the Mac's own sound: {said}")
        elif kind == "resumed":  # you went on after a pause: a head start on half a sentence is no use
            self.live.went_on("")
        elif kind == "nothing":  # a cough, a door: whatever waits for the rest of a sentence still waits
            if value:
                self.printer.only_log(f"  ({value}: left)")
            AHEAD.forget()
            self.printer.clear()
            self.current = self.last_heard = ""
            if self.listening:
                self.clauses.final("")
        elif kind == "reading":  # Whisper's words so far: the parts that are over can be done
            text = self._from_you(str(value or ""))
            if self.listening and text:
                self.printer.live(text)
                sure = self.ears.words is not None and self.ears.sure > -0.35  # the whole sentence, read well
                if self._stop_said(text):
                    pass
                else:
                    if not self.clauses.started and self.live.dictates(first_sentence(text)):
                        if len(text.split()) < 4:
                            return
                        self.clauses.going_on = True  # more of the text you were dictating
                    self.clauses.partial(text, other=text if sure else self.current)
                    if self.ears.words is None and text == str(value).strip():
                        self.clauses.shorten(self.ears.shorten)
        elif kind == "pausing":
            text = self._from_you(str(value or ""))
            if self.listening and text and not self.skip and not self.clauses.held:
                if not self.clauses.started:
                    self._think_ahead(text, text)
                elif rest := self.clauses.rest(text):  # the last part of a paragraph
                    self._think_ahead(rest, text)
        elif kind in ("partial", "final"):
            raw = self._from_you(str(value or ""))
            self.last_heard = "" if kind == "final" else raw
            if not self.listening:
                return
            text = raw
            if self.skip and text.lower().startswith(self.skip.lower()):  # said before you pressed the key
                text = text[len(self.skip):].strip(" ,.")
            if kind == "final":
                self.skip = ""
            self.current = "" if kind == "final" else text
            self.partial_at = time.monotonic()
            if text and self.speaking:
                self.printer.line("  🔇 you talked over the reply")
                self.hush()  # you talk over blackbird: it stops talking
            whole = not self.clauses.started  # nothing of it handed over yet
            whisper = isinstance(self.ears, WhisperEars) and self.ears.ready
            if kind == "final" and whisper:
                apple = self._from_you(self.ears.other)
                self.live.heard_twice = (text, apple)
                self.printer.only_log(f"  heard · {self.ears.by.capitalize()} {text!r} ({self.ears.sure:.2f}) · Apple {apple!r}")
            if kind == "partial":
                if text:
                    if not whisper:
                        self.live.went_on(text)
                    self.printer.live(text)
                    if self._stop_said(text):
                        pass
                    elif not whisper and not (whole and self.live.dictates(text)):
                        self.clauses.partial(text)
            else:
                self.printer.clear()
                if text and whole and self.live.dictates(first_sentence(text)):  # typed as you said it, not cut up
                    self.clauses.going_on = True
                self.clauses.final(text)
                if self.live.taking is not None and _STOP_DICTATION.search(text):
                    self.live.taking = None
                    self.printer.line("  ⏹ no longer typing what you say")
                elif text and (taking := self.live.taking) is not None:
                    taking["at"] = time.monotonic()

    PERHAPS = ("(Sound is playing on this Mac, so these words may come from it and not from the person. If they ask nothing of you, "
               "do nothing, look at nothing, and answer with a single dot.)")
    RATHER = ("(Sound is playing on this Mac. Should this clearly be part of a story, a song or a lesson, do nothing and answer with a single dot. Otherwise do it.)")

    FAINT = ("(Only one of two speech recognizers heard anything here, so perhaps nobody spoke to you: it may be a noise, or people talking in the room. "
             "If it does not clearly ask something of you, do nothing, look at nothing, and answer with a single dot, never with a question.)")

    TALK = ("(Nothing here clearly asks for something, so perhaps it was not said to you: people talk, and videos run. When it is a request after all, an answer, more about what you "
            "have just done, or a text for the chat or field in front, do that. Otherwise do nothing, look at nothing, and answer with a single dot, never with a question or a remark.)")
    _TO_VIEWERS = re.compile(r"\W*(?:(?:hey|so|now|okay|ok|and|oh|wow|all right|alright)\b[\s,]*)*(?:(?:check|look at|watch) (?:this|that|these|it|all this|all of this)\b(?: out)?(?=\W|$)(?!\W*(?:page|video|file|mail|picture|image|tab|window|screen|for me|and tell)\b)|"
                             r"check out (?:this|these|all|our|my)\b|how (?:cool|crazy|insane|amazing|awesome|cute|nice) (?:is|are|was)\b|(?:what's up|hey|hi|hello|welcome(?: back)?)(?: to\b| everyone| everybody| guys)|next up\b|let's (?:see|go|get into)\b|who the \w+\b|what an? (?!.*(?:\?|\b(?:is|are|means?|does|costs?)\W*$))\w+|(?:i'm |so )*sorry (?:about|for)\b)", re.I)

    def _small_talk(self, clause: str) -> str:
        """Talk that asks for nothing, though both recognizers heard it and no sound plays here: a note for Claude, which answered "Sorry?", "Fancy!" and "Type that?"
        to people in the room and to a video on a phone (2026-12-31: 105 of 170 requests in two days led to nothing)."""
        if self.live.standing is not None or self.live.taking is not None or self.live.expects_answer() or time.monotonic() - max(self.told_at, self.live.acted_at, LAST_KIND["at"]) < 20 \
                or WAKE.match(clause.strip()) or self.live.dictates(clause) or greets(clause) or plan(clause):
            return ""
        return self.TALK if self._TO_VIEWERS.match(clause) or not (asks(clause) or meant_for_me(clause) or asks_within(clause)) else ""

    both = alone = 0  # sentences that both recognizers heard, and clear requests in a row that Apple's missed

    def _faint(self, clause: str, count: bool = True) -> str | None:
        """Heard by one of the two recognizers only: a note for Claude, "" when that says nothing, None when nobody was talking to blackbird.
        (Such a sentence that asks for nothing is hardly ever meant for it, and when it is, it is short or was heard well.)"""
        whisper, apple = self.live.heard_twice if count else (clause, self.current)
        if not isinstance(self.ears, WhisperEars) or not whisper.strip() or " ".join(_bare(clause.split())) not in " ".join(_bare(whisper.split())):
            return ""
        clear = bool(asks(clause) or meant_for_me(clause) or asks_within(clause))
        if apple.strip():
            if count:
                self.both, self.alone = self.both + 1, 0
            return ""
        if count and clear and self.ears.sure > -0.3:
            self.alone += 1  # said clearly, and Apple missed it: it may have stopped, or not know the language
        if self.both < 3 or self.alone > 2 or self.live.standing is not None or self.live.taking is not None or self.live.expects_answer() \
                or self.live.dictates(clause) or greets(clause) or plan(clause):
            return ""
        if clear or len(clause.split()) < 3 or self.ears.sure > -0.15 or time.monotonic() - max(self.told_at, self.live.acted_at) < 10:
            return self.FAINT
        if count:
            self.printer.line(f"  \033[2m(only one of two recognizers heard this, and it asks for nothing, so it was left: “{clause[:80]}”)\033[0m")
        return None

    def _over_sound(self, clause: str, whole: str, count: bool = True) -> str | None:
        """What is said while something plays aloud here: a note for Haiku, "" when there is no doubt that you said it, None when it is the video.
        What you say is for blackbird, so only two things are left out: calls for likes, and long remarks that ask for nothing when they keep
        coming (2026-12-24: four minutes of a video went to Haiku line by line). count: it is handed on now, not just thought ahead."""
        if self.live.standing is not None or self.live.expects_answer():
            return ""
        ears = getattr(self, "ears", None)
        if isinstance(ears, WhisperEars) and ears.apart and not ears.mixed:
            return ""  # the video is not in what was heard, so there is nothing to guess
        now = time.monotonic()
        if WAKE.match(clause.strip()) or WAKE.match(whole.strip()) or re.search(r",\s*black ?bird\W*$", whole, re.I):
            self.told_at = now if count else self.told_at
            return ""
        if from_the_video(clause, whole) and sound_playing():
            why = "this sounds like the video"
        elif len(clause.split()) < 7 or asks(clause) or meant_for_me(clause):
            if count and plan(clause):
                self.told_at = now
            return ""
        elif in_front()[0] == "Blender" or not sound_playing():
            return ""
        elif asks_within(clause):
            return self.RATHER
        else:
            before = [at for at in self.remarks if now - at < 40]
            if count:
                self.remarks = before + [now]
            if len(before) < 2 or now - max(self.told_at, self.live.acted_at) < 40:  # (you go on about what it has just done)
                return self.PERHAPS
            why = "this asks for nothing"
        if count:
            self.printer.line(f"  \033[2m(sound is playing, and {why}, so it was left: “{clause[:80]}”)\033[0m")
        return None

    def _hand_on(self, clause: str, part_of: str, first: bool) -> None:
        """One part of what you said, for Live."""
        if (aloud := self._over_sound(clause, part_of)) is not None and (faint := self._faint(clause)) is not None:
            self.live.submit(clause, heard=True, part_of=part_of, first=first, aloud=aloud or faint or self._small_talk(clause))

    def _think_ahead(self, clause: str, whole: str) -> None:
        if (aloud := self._over_sound(clause, whole, count=False)) is not None and (faint := self._faint(clause, count=False)) is not None:
            self.live.think_ahead(clause, aloud or faint or self._small_talk(clause))

    def _stop_said(self, text: str) -> bool:
        """"stop" works from the words so far, without waiting for the end of the sentence."""
        from localdive.voice.commands import fixed_request

        last = (split_clauses(text) or [""])[-1]
        talking = isinstance(self.ears, WhisperEars) and self.ears.ready and self.ears.words is None
        if talking and self.live.taking is not None:
            return False  # you dictate: "Hold on" … "to the old version for now"
        if fixed_request(text) != "stop" and (talking or self.clauses.typing is not None or self.live.standing is not None):
            return False  # "Then stop" … "the music", "Stop" … "signs are red": at the end of what you say it counts (Clauses.final)
        if (fixed_request(text) == "stop" or (fixed_request(last) == "stop" and re.match(
                r"(?:stop|cancel|abort|halt)\b", last, re.I))) and (self.live.busy() or self.speaking):
            if talking and self.ears.apart and not self.ears.knows and sound_playing():
                return False  # a video says "stop": the reading tells in a moment whether it was you
            self.printer.line(f"  ⏹ heard {last!r} mid-sentence")
            self.live.stop()
            return True
        return False

    def _from_you(self, heard: str) -> str:
        """What you said, without blackbird's own voice at its start."""
        from localdive.voice.commands import without_echo

        if self.speaking or time.monotonic() - self.quiet_since < self.ECHO_TAIL:
            return without_echo(heard, self.spoken)
        return heard.strip()

    # speaking

    def say(self, text: str) -> None:
        """Speak a reply without waiting for it; a newer reply or your voice cuts it off."""
        text = speakable(text)
        if not text or self.speaker is None or self.muted:
            return
        self.hush()

        self.printer.line(f"  🔈 {text}")

        def talk() -> None:
            self.spoken, self.speaking = text, True
            try:
                self.speaker.speak(text)
            except Exception:  # headphones went away, say (13:32:08, 2026-12-22): macOS's own voice instead
                try:
                    self.backup = subprocess.Popen(["say", text], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    self.backup.wait(60)
                except (OSError, subprocess.SubprocessError) as exc:
                    self.printer.line(f"  (could not speak: {exc})")
            finally:
                self.speaking = False
                self.quiet_since = time.monotonic()

        self.talker = threading.Thread(target=talk, daemon=True)
        self.talker.start()

    def hush(self) -> None:
        if self.speaker is not None and self.speaking:
            self.speaker.stop()
            if self.backup is not None and self.backup.poll() is None:
                self.backup.terminate()
        if self.talker is not None:
            self.talker.join(timeout=1.0)


_NOTES_DOWN = re.compile(r"\b(?:draw|sketch|illustrat|diagram|visuali[sz]|map|chart|write (?:it |that |things |everything )?down|note|notes|summari[sz]|list|picture|show)", re.I)
_AS_WE_TALK = re.compile(
    r"\b(?:while|as) (?:I(?:'m| am)?|we(?:'re| are)?|you hear|he|she|they) ?(?:talk|speak|explain|describ|discuss|say|go\b|present|tell|chat)\w*|"
    r"\b(?:what|whatever|everything|anything|the things)(?: that)? (?:I(?:'m| am|'ll| will)?|we(?:'re| are|'ll| will)?)(?: just| now)? (?:(?:going to|gonna|about to) )?(?:talk|say|discuss|describe?|explain|tell|speak)(?:ing|s|es)?\b(?! (?:earlier|before))|"
    r"\b(?:start|keep) (?:taking|making|writing) notes\b(?! (?:from|of|about|on)\b)|\b(?:start|keep) (?:drawing|sketching)$|"
    r"\b(?:take|keep) notes\b(?! (?:from|of|about|on)\b)", re.I)
_ENDS_ALONG = re.compile(r"(?:(?:okay|ok|alright|all right|and|now|so|great|good|perfect|thanks?|thank you|please|you can|you may|can you|let's|that's enough|that's it|enough)[\s,.]+)*"
                         r"(?:stop|finish|end|quit|enough|no more)(?: with)?(?: the| your| these| this| that| those)? (?:drawing|sketching|taking notes|noting|notes?|diagrams?|graphics?|writing|illustrating|listening along)s?\b"
                         r"(?: (?:in|on|with) (?:the |my )?[\w ]{2,20}?)?(?: now| here| there| please| for now)*", re.I)
PIECE = "They go on talking: "  # how a piece of it begins, for Haiku


def along(request: str) -> bool:
    """A standing instruction, "draw what we talk about" or "take notes while I speak": what you say from then on is for it."""
    text = bare_command(request)
    return bool(_AS_WE_TALK.search(text) and _NOTES_DOWN.search(text)) and not re.match(r"(?:type|do you|did you|are you|have you|what|why|how|don'?t|stop|no\b|not\b)", text, re.I) \
        and not re.search(r"\bblender\b|\b3-?d\b", text, re.I)


# Something that goes on until you say otherwise: the next thing you ask ends it, instead of waiting for it
_GOES_ON = re.compile(r"^(?:now |just |please |and |then )*(?:keep (?:on )?\w+ing|(?:go|carry) on \w+ing|play (?:the |this |a )?(?:game|2048|it for me|for me))\b|"
                      r"^(?:now |just |please |and |then )*(?:play|do|solve|continue|go on|work|run|try)\b.*\b(?:(?:by |on )?(?:yourself|your own)|non-?stop|autonomously|forever|over and over|again and again)\b|"
                      r"\buntil I (?:say|tell you|stop you)\b", re.I)
# ... and of these, what has no end of its own: Haiku is asked to go on with it. ("Do the quiz yourself and submit it" is done once.)
_NO_END = re.compile(r"\bkeep (?:on )?\w+ing\b|\b(?:go|carry) on \w+ing\b|\bplay\b(?!.*\b(?:games? of (?!chess|cards|snake)|theme|song|trailer|video|music)\b)|"
                     r"\b(?:until I (?:say|tell you|stop you)|non-?stop|forever|over and over|again and again)\b", re.I)
_PACE = re.compile(r"(?:(?:even|much|a lot|lots|way|go|do it|do that|play|a bit|a little|now|and|okay|ok|please|still|make it|be|work|as|more|can you|could you|a little bit|move|speed)[\s,]+)*"
                   r"(?:faster|quicker|slower|quickly|slowly|speed (?:it |this )?up|slow (?:it |this )?down|hurry(?: up)?|up|as (?:fast|quick(?:ly)?) as (?:you (?:possibly )?can|possible)|"
                   r"(?:fast|quick(?:ly)?) as (?:you (?:possibly )?can|possible))(?: (?:please|now|than that|still|and faster))*", re.I)
_SEND_HEARD = re.compile(r"(?:press|click|hit|tap)(?: on)? (?:and|sand|sent|scent|cent|said|sending)", re.I)
_N_HEARD = re.compile(r"(?:press|click|hit|tap)(?: on)? (?:n|m|en|an|in)", re.I)  # (2026-12-24: "Press N", and an n stood in the mail)


_SEND_BUTTON = re.compile(r"send(?: (?:now|prompt|reply|mail|email|(?:\w+ )?message))?", re.I)  # (not "Send feedback")


def send_heard(text: str) -> str:
    """Is this "press send", as it was probably heard? "Press N" only where there is a Send button. The name of the button, or ""."""
    bare = bare_command(text)
    if not _N_HEARD.fullmatch(bare):
        return "send" if _SEND_HEARD.fullmatch(bare) else ""
    try:
        names = [" ".join(plain_words(re.sub(r"\(.*", "", e.name or ""))).strip() for e in D.snapshot().elements if e.visible and e.role == "button"]
        return min((n for n in names if _SEND_BUTTON.fullmatch(n)), key=len, default="")
    except Exception:
        return ""


_YES_DO = re.compile(r"(?:yes|yeah|yep|sure|ok|okay|please|go ahead|do it|send|send it)(?:[\s,.]+(?:and )?(?:please|now|yes|do it|do that|send|send it|go ahead|press it|press send|that's right|thanks|thank you))*", re.I)
_HANG_UP = re.compile(r"(?:(?:okay|ok|thanks?|thank you|alright|all right|and|now|please|you can|you may)[\s,.]+)*(?:hang up|stop listening|go to sleep|(?:good ?)?bye(?:[- ]?bye)?|"
                      r"(?:turn|switch) (?:off (?:the |your )?(?:mic|microphone|listening)|(?:the |your )?(?:mic|microphone|listening) off)|mute yourself)(?:[\s,]+(?:now|blackbird|black bird|please|for now|then))*", re.I)


BOARD = "(only when no whiteboard is in front)"
ON_AND_ON = ("(You ended your turn, but nobody said stop: go straight on, as fast as before, act after act without a word. If a game is over, begin a new one. Only if it is something "
             "that comes to an end and is finished: steps [] and last=true.)")
_BOARDS = re.compile(r"excalidraw|tldraw|whiteboard|canva\b|\bmiro\b|figma|freeform|keynote|jamboard|js ?paint", re.I)
_NAMED_BOARD = re.compile(r"\b(?:in|on|with|into) (?:the |my )?(?:keynote|powerpoint|canva|figma|miro|tldraw|freeform|paint|notes|google \w+|word|pages)\b", re.I)


_NOT_YET = re.compile(r"(?:no[\s,.]+)?(?:not yet|(?:do not|don['’]?t) (?:send|submit)|i['’]?m not (?:done|finished)|wait|one moment|later)\b(?:\W+\w+){0,3}\W*$", re.I)  # "Shall I send it?"


# A question after which "No" ends the matter. Not "Should I include the date?": the work goes on without it.
_NO_ENDS_IT = re.compile(r"(?:\b(?:should|shall|can|may) i|\b(?:did|do) you want me to|\bwould you like me to|\bwant me to) (?:also |now |just )?(?:open|post|send|play|search|read|close|run|fix|start|switch|click|quit|upload|download|book|buy)\b[^.?!]*\?"
                         r"|\b(?:what|which|where)\b[^.?!]*\b(?:should i|would you like|do you (?:want|mean))\b[^.?!]*\?", re.I)


class Live:
    """Runs what you say or type one request at a time, on a worker thread, while you keep talking.

    "stop" ends what runs and drops what waits; "start over" also gives Haiku a fresh session.
    Everything else waits its turn, so you can say a whole list of things while blackbird works
    through it. A sentence that starts by changing your mind ("no, …", "actually …", "instead …")
    cuts in: the running request stops and Haiku hears the change, knowing what it was doing. A
    plain "no" only stops. What you say while listening is on (the talk key) is all for blackbird; a
    short name right after an "open …" finishes it ("open Google" … "Chrome").
    """

    ANSWER_WINDOW = 20.0
    TAKES = 60.0  # so long after your last words "type what I say" is over
    ROUNDS = 25  # so often Haiku is asked to go on with what goes on until you say stop

    def __init__(self, handle, haiku: "Minds", printer: Printer) -> None:
        self.handle, self.haiku, self.printer = handle, haiku, printer
        NOTE[0] = getattr(printer, "only_log", None)
        self.voice: Voice | None = None
        self.waiting: deque[tuple[Any, str, bool]] = deque()  # (what you said, or what is typed along; a note for Haiku; may be dictation)
        self.compose = getattr(handle, "compose", None)  # builds the message for a head start
        self.ahead: object | None = None  # the head start being prepared or under way
        self.ahead_text = ""
        self.cv = threading.Condition()
        self.current: str | None = None
        self.job: Any = None  # the same, or the text being typed along
        self.last_click = ("", 0.0)  # the last click you asked for, and when
        self.asked_at = 0.0  # when Haiku last asked you something (or you said just "blackbird")
        self.accepting = True  # whether the sentence being heard is said to blackbird
        self.last_command = ("", 0.0)  # the last command you said, and when
        self.lane = threading.Lock()  # fast commands that run while Haiku writes its reply
        self.heard_twice = ("", "")  # the last sentence as Whisper and as Apple heard it
        self.on_begin = self.on_end = lambda *what: None  # blackbird's own window follows each request
        self.goal: str | None = None  # what the running request is about, also when you have said "faster" since
        self.standing: dict[str, Any] | None = None  # "draw what we talk about": the instruction, and what you have said since
        self.over_at = -1e9  # when "stop" last ended one
        self.taking: dict[str, Any] | None = None  # "type what I say": since when nothing was said, and whether "and send" was part of it
        self.offer = ""  # what a "yes" to the question just asked stands for
        self.stops = 0  # how often you have said stop
        self.rounds = 0  # how often the running request has gone on by itself
        self.acted_at = -1e9  # when Haiku or Opus last did something
        self.unasked = False  # what runs is a remark that may come from a video
        self.parts: deque[str] = deque(maxlen=50)  # further parts of a paragraph: a question an earlier part asked stays on the screen
        ASKS[:] = [self.follow_up]
        threading.Thread(target=self._work, daemon=True).start()

    def follow_up(self, text: str, note: str) -> None:
        """A watch has come true, and this was to be done then."""
        with self.cv:
            for n, (t, _, spoken) in enumerate(self.waiting):
                if t == text:  # (it came true again before the first was done: the newest counts)
                    self.waiting[n] = (text, note, spoken)
                    break
            else:
                self.waiting.append((text, note, False))
            again = self.goal if self.current is not None and self.goal and _GOES_ON.search(self.goal) else None
            self.cv.notify()
        if again:  # what goes on by itself makes room, and goes on afterwards
            with self.cv:
                later = list(self.waiting)
            self.stop(quiet=True)
            with self.cv:
                self.waiting.extend([*later, (again, ON_AND_ON, False)])
                self.cv.notify()

    def other_hearing(self, text: str) -> str:
        """For Haiku: how the second recognizer heard this, when it differs. Two guesses at "draw a
        snowman with a red hat" ("… red heart", "… red hat") say more than one."""
        whisper, apple = self.heard_twice
        if not apple or same_words(whisper, apple) or " ".join(_bare(text.split())) not in " ".join(_bare(whisper.split())):
            return ""
        ours, theirs = _bare(whisper.split()), _bare(apple.split())
        if len(theirs) < 0.6 * len(ours) or ours[:len(theirs)] == theirs:  # it had not finished
            return ""
        return (f"(Spoken, and heard in two ways: the words below, and {fix_heard(apple)!r}. Where they differ, go by the "
                "one that is more likely to be said here.)")

    def unclear(self, text: str) -> bool:
        """Whisper was guessing, and Apple heard something else: nobody knows what was said ("How to project the next tab", Apple: "Project",
        2026-12-25: 3 s, and then "Which tab should I project, and where?")."""
        whisper, apple = self.heard_twice
        ours, theirs = _bare(fix_heard(whisper).split()), _bare(apple.split())
        return (getattr(getattr(self.voice, "ears", None), "sure", 0.0) < -1.1 and len(ours) >= 4 and ours == _bare(text.split()) and not self.busy() and self.standing is None
                and self.taking is None and 3 * sum(word in theirs for word in ours) <= len(ours) and plan(text) is None)

    def _forget_ahead(self) -> None:
        self.ahead = None
        if hasattr(self.haiku, "drop_prefetch"):
            self.haiku.drop_prefetch()

    def expects_answer(self) -> bool:
        return time.monotonic() - self.asked_at < self.ANSWER_WINDOW

    def busy(self) -> bool:
        return self.current is not None or bool(self.waiting)

    def submit(self, text: str, heard: bool = False, part_of: str = "", first: bool = True, aloud: str = "") -> None:
        """text: one request, or one clause of what you are saying (part_of: all of it so far;
        first: the clause that begins a sentence, the only one that can change your mind; aloud: a note
        for Haiku when it may come from a video)."""
        from localdive.voice.commands import fixed_request, yes_or_no

        text, answering = text.strip(), self.expects_answer()
        if not text:
            return
        if (hello := greets(text)) and self.standing is None and not self.dictates(text) and not (answering and _ASKS_WORDS.search(str(LAST.get("reply") or ""))):
            self._greet(text, hello, heard, alone=not part_of or same_words(part_of, text))
            return
        if self.standing is None and takes_dictation(text) and not (along(text) and MAC.in_text_field() is False):  # ("write down everything I say", with nothing to write in)
            self._take_dictation(text, heard)
            return
        if heard:
            # Everything heard while listening is for blackbird: the talk key decides when it listens
            # (2026-12-21: "click on the second video" was dropped as "not for me").
            if self.standing is not None and fixed_request(text) not in ("stop", "new") and not _HANG_UP.fullmatch(bare_command(text).lower()) \
                    and self.overhear(fix_heard(text)):
                return
            if time.monotonic() - self.over_at < 8 and (left := self._ending(text)) is not None:  # "stop" had already ended it
                self.over_at = -1e9
                if not left:
                    return
                text = left
            if moves_in(text):
                MOVED["at"] = time.monotonic()
            if first:
                woke = WAKE.match(text)
                if woke:
                    text = text[woke.end():].strip()
                    if not text:  # just "blackbird"
                        return
            text = fix_heard(text)
            bare = bare_command(text).lower()
            if self.taking is not None:
                if says_its_over(text):
                    self.taking = None
                    self.printer.line("  ⌨️ done typing")
                    return
                if not (goes_on_typing(text, self.dictating()) or about_typing(text) or bare in _FILLER or _HESITATES.fullmatch(text) or answering and not re.match(r"(?:send|submit)\b", bare)):
                    self.taking = None  # you want something else now
            if _HANG_UP.fullmatch(bare) and self.voice is not None and not self.expects_answer() and not in_a_call():
                self.standing = None
                threading.Thread(target=self.voice.hang_up, daemon=True).start()
                return
            if _HUSH.fullmatch(bare):  # "shut up" went to Haiku, which answered aloud
                if self.voice is not None:
                    self.voice.hush()
                self.printer.line("  🔇 quiet")
                return
            answering = self.expects_answer()
            if (bare in _FILLER or _HESITATES.fullmatch(text) or bare == "right" and not moves_in(bare)) and not answering:
                self.printer.line(f"  \033[2m(heard only “{text}”)\033[0m")
                return
            if not answering and len(text.split()) <= 3 and self.standing is None and not self.busy() and yes_or_no(text) is not None and plan(text) is None \
                    and time.monotonic() - max(self.acted_at, LAST_KIND["at"], LAST["at"]) > (600 if asks_you(LAST["reply"]) else 60):
                self.printer.line(f"  \033[2m(heard “{text}”, but nothing was asked)\033[0m")  # (said to somebody else: it went to Claude, which said "Okay" after up to 8 s)
                return
            if not (not answering and self.dictates(text)) and not meant_for_me(text) \
                    and (joined := self.follows_on(text)) is not None:
                if not joined:  # "close" … "the tab": already done
                    return
                text = joined  # a name that finishes the last command: "open Google" … "Chrome"
            self.asked_at = 0.0
            self.last_command = (text, time.monotonic())
            LATELY.extend((word, time.monotonic()) for word in _bare(text.split()))
            self.printer.line(f"🎙 {text}")
        offer, self.offer, agreed = self.offer, "", ""
        if offer and answering:
            if yes_or_no(text) or _YES_DO.fullmatch(bare_command(text)):
                agreed = f"(You asked {str(LAST.get('reply') or '')[-160:]!r}, and the person said {text!r}.)" if _GOES_ON.search(offer) else ""
                text = offer
            elif yes_or_no(text) is False:
                self.printer.line("  ⏹ left as it is")
                return
        elif answering and yes_or_no(text) is False and _NO_ENDS_IT.search(asked := str(LAST.get("reply") or "")) and not self.busy():  # (Haiku took 1 to 2 s to say "Okay, I won't")
            self.asked_at = 0.0
            self._forget_ahead()
            if (since := getattr(self.handle, "since", None)) is not None:
                since.append(f"to your question {asked[-160:]!r} the person said no: that is over")
            self.printer.line("  ⏹ left as it is")
            return
        elif heard and first and (not part_of or same_words(part_of, text)) and not answering and self.unclear(text):
            self._forget_ahead()
            answer = "I didn't catch that. Say it once more?"
            self.on_begin(text, True)
            self.printer.line(f"  💬 {answer}")
            self.on_end(answer)
            if self.voice is not None:
                self.voice.say(answer)
            return
        elif heard and (button := send_heard(text)):
            button = "S" + button[1:].lower()
            self.offer, self.asked_at = f"click on {button}" if re.fullmatch(r"Send (?:reply|mail|email)", button) else "send it", time.monotonic()
            self.on_begin(text, True)
            self.printer.line(f"  💬 Shall I press {button}?")
            self.on_end(f"Shall I press {button}?")
            if self.voice is not None:
                self.voice.say(f"Shall I press {button}?")
            return
        meaning = fixed_request(text)
        if meaning in ("stop", "new"):
            with self.cv:
                idle = self.current is None and not self.waiting
            self.stop()
            if idle and meaning == "stop":
                threading.Thread(target=hold_blender, daemon=True).start()
            if meaning == "new":
                self.haiku.renew()
                self.printer.line("  🧹 new conversation")
            return
        with self.cv:
            running = self.current
        note, later = agreed, []
        goal = text
        plain = bare_command(text)
        if heard and running is not None and self.goal and _GOES_ON.search(self.goal) and _REMARK.fullmatch(plain):
            self.printer.line(f"  \033[2m(it goes on: “{text[:80]}”)\033[0m")
            return
        if running is not None and self.goal and (not self.waiting or _GOES_ON.search(self.goal)) and _PACE.fullmatch(plain) and re.search(r"fast|quick|slow|speed|hurry", plain, re.I) and plan(text) is None:
            goal = self.goal or running
            note = (f"(You are in the middle of {goal!r}, and the person says {plain!r}: go straight on with it, that way. Faster means: more steps in every act, 40 to 60, never more, "
                    "because nothing moves while you write them; no words, and only as much looking as you cannot do without.)")
            if _GOES_ON.search(goal) and hasattr(self.haiku, "tell") and self.haiku.tell(note):
                self.printer.line(f"  \033[2m(told while it goes on: “{text[:80]}”)\033[0m")
                return
            with self.cv:
                later = list(self.waiting)
            self.stop(quiet=True)
        elif running is not None and first and self.goal and _GOES_ON.search(self.goal) and not self.waiting and not CORRECTION.match(text):
            if heard and re.search(r"\b(?:you can stop|stop now|enough|hold on|take over|my turn)\b", plain, re.I) and not asks(plain):
                self.stop()
                return
            if heard and len(plain.split()) >= 5 and not asks(plain) and not any(asks(c) for c in re.split(r"[.!?,]\s+(?:(?:and|now|then|so)\s+)*", plain)):  # you are talking to somebody else
                self.printer.line(f"  \033[2m(asks for nothing: “{text[:80]}”)\033[0m")
                return
            over = self.goal
            self.stop(quiet=True)  # it goes on until you want something else, and now you do
            note = f"(You were at {over!r} until now: that is over.)"
        elif running is not None and first and CORRECTION.match(text):
            self.stop(quiet=True)
            if yes_or_no(text) is False:
                self.printer.line("  ⏹ stopped")
                return
            note = f"(You were stopped while doing {running!r}: the person changed their mind.)"
        if part_of and not same_words(part_of, text):
            at = part_of.lower().rfind(text.lower())
            before = re.sub(r"[\s,.;]*(?:\b(?:and|then|after that)\b[\s,]*)*$", "", part_of[:at], flags=re.I) if at > 0 else ""
            note += ((f"(They are saying something longer. Taken care of already, so do none of it again: {before[-300:]!r}. " if before else "(They are still talking. ")
                     + "Do only the words at the end now; whatever comes after them is handled separately, so do not mention it.)")
        if heard and (other := self.other_hearing(text)):
            note += other
        note += aloud
        if self.voice is not None:
            self.voice.hush()
        if along(text):
            self.standing = {"text": text, "heard": [], "at": time.monotonic(), "busy": False}
            if re.search(r"\b(?:draw|sketch|illustrat|diagram|visuali[sz]|map|chart|picture|graphic)", text, re.I) and not _NAMED_BOARD.search(text):
                self.printer.line(f"  ✏️ {text}: just go on talking, and say “stop drawing” when that is all")
                if not re.search(r"\b(?:on|over) (?:the|my|this) screen\b", text, re.I):
                    with self.cv:
                        self.waiting.append(("open excalidraw", BOARD, False))
                        self.cv.notify()
                return
            note += ("(From now on, until they say stop, the person goes on talking, and what they say comes to you piece by piece. Now only get ready for it, in one act with "
                     "last=true: at most a title. If a whiteboard page is wanted and none is in front: \"open excalidraw\". Do not answer.)")
        with self.cv:
            # Haiku has acted and is only writing its reply (~1 s): a command blackbird knows runs now
            # (19:51: "open another tab" waited 4 s behind Haiku's turn).
            # The same when Claude does not answer: nothing you say waits behind a hung request.
            # Beside a remark that may come from a video only what cannot spoil it if it was a request after all: "send it" waits for the
            # correction before it.
            steps = plan(text) if self.current is not None and not self.waiting and not note else None
            lane = steps is not None and (self.haiku.acted or getattr(self.haiku, "stalled", False) or self.unasked and all(map(_beside, steps)))
            if heard and not first:
                self.parts.append(goal)
            if not lane:
                self.waiting.append((text if goal == text else goal, note, heard and not answering and goal == text))
                self.waiting.extend(later)
                self.cv.notify()
        if lane:
            threading.Thread(target=self._fast_lane, args=(text,), daemon=True).start()

    def _greet(self, text: str, hello: str, heard: bool, alone: bool) -> None:
        """A greeting: one word back, at once and without Claude (it took 1 s and said "Hello, …. What would you like me to do?"). Nothing else is
        touched by it, neither what is being done nor a question that waits. Said in front of a request it needs no answer."""
        self._forget_ahead()
        self.printer.line(f"🎙 {text}" if heard else f"› {text}")
        if alone:
            self.on_begin(text, heard)
            self.printer.line(f"  💬 {hello}")
            self.on_end(hello)
            if self.voice is not None:
                self.voice.say(hello)

    def _take_dictation(self, text: str, heard: bool) -> None:
        """ "Type what I say": what you say from now on is typed, until a command, "stop typing" or a minute of silence. It is sent only when
        you say "send it"; asked to "type and send", it goes on after that."""
        self.printer.line(f"🎙 {text}" if heard else f"› {text}")
        if not heard and (self.voice is None or not self.voice.listening):
            answer = f"I can do that while I listen: turn that on ({talk_key_label()}), then say it again."
            self.on_begin(text, False)
            self.printer.line(f"  💬 {answer}")
            self.on_end(answer)
            return
        if time.monotonic() - TYPED["at"] > 20:
            TYPED.update(text="", left="")
        self.taking = {"at": time.monotonic(), "send": bool(re.search(r"\b(?:send|submit)\b", text, re.I))}
        self.asked_at = 0.0
        self.printer.line("  ⌨️ go on, I type what you say · “send it” sends it, “stop typing” ends it")

    @staticmethod
    def _ending(text: str) -> str | None:
        """ "Stop drawing now and open Safari" -> "open Safari"; None when it does not begin with an end."""
        first, *more = [c.strip(" ,.!") for c in split_clauses(text)] or [text]
        if not _ENDS_ALONG.fullmatch(first):
            return None
        return " then ".join(re.sub(r"^(?:and|then)\s+", "", c, flags=re.I) for c in more)

    def overhear(self, text: str) -> bool:
        """You are talking, and a standing instruction ("draw what we talk about") goes on with it. True when this was for that."""
        now, standing = time.monotonic(), self.standing
        if standing is None:
            return False
        if now - standing["at"] > 240:  # after a long silence it is over
            self.standing = None
            return False
        if (woke := WAKE.match(text)) and re.search(r"bird\s*[,.!?]", woke.group(), re.I):  # "Blackbird, …" is said to it; "Blackbird works because …" is about it
            return False
        left = self._ending(text)
        if left is not None:
            self.standing = None
            self.printer.line(f"🎙 {text}\n  ⏹ no longer: {standing['text']}")
            self.stop(quiet=True)
            if left:
                self.submit(left, heard=True, first=False)
            return True
        standing["at"] = now
        self.printer.line(f"🎙 … {text}")
        with self.cv:
            standing["heard"].append(text)
            if not any(isinstance(job, dict) for job, _, _ in self.waiting) and sum(len(t.split()) for t in standing["heard"]) >= 4:
                self.waiting.append((standing, "", False))
                self.cv.notify()
        return True

    def _go_along(self, standing: dict[str, Any]) -> tuple[str, str]:
        """What you have said since the last piece, as a request for Haiku."""
        with self.cv:
            said, standing["heard"] = " ".join(standing["heard"]), []
        return PIECE + said, (f"(Standing instruction: {standing['text']!r}. Go on with it for this piece of what they say, in ONE act with last=true, at once: add what is new "
                              "(a few words each, next to what it belongs to), change what they correct, leave the rest as it is. Only what they have said since that instruction belongs to it, "
                              "nothing from before it (other apps, games, mails). A drawing is a diagram: boxes of one to four words, and an arrow for whatever goes from one to the other (\"sound goes from the microphone into the model\": "
                              "sketch box \"Microphone\", sketch arrow \"Microphone\" to \"Model\" \"sound\"); never write their sentences down as text. When they name a part that stands there as \"Part 1\", change its words. What does not belong to it (small talk, "
                              "words to other people): steps [] and last=true. Something they ask you to do: do it. Never answer in words.)")

    def follows_on(self, text: str) -> str | None:
        """A scrap right after a command that finishes it: "Can you open Google" … "Chrome" →
        "open Chrome"; "open another tab" … "YouTube on it" → "open YouTube on it" (19:51)."""
        said, at = self.last_command
        scrap = text.strip(" ,.!?")
        if said and time.monotonic() - at <= 8:
            whole = bare_command(said).lower()
            if whole in ("close", "close it", "close this", "close that") and re.fullmatch(
                    r"(?:the |this |that )?(?:tab|window|page|one)", scrap, re.I):
                return ""  # it has just closed: do not close another (17:51)
            if (m := re.match(r"scroll (up|down|left|right)\b", whole)) and (size := re.fullmatch(
                    r"(?:just )?(a little(?: bit)?(?: more)?|a bit(?: more)?|(?:some )?more|a lot(?: more)?|further|"
                    r"again|keep going|once more|down|up)", scrap, re.I)):
                size = size.group(1).lower()
                if size in ("down", "up"):
                    return f"scroll {size}"
                return f"scroll {m.group(1)}" + ("" if size in ("again", "keep going", "once more") else f" {size}")
            if re.fullmatch(r"(?:(?:do (?:it|that) )?(?:again|once more|one more time)|repeat(?: that| it)?|same again)",
                            scrap, re.I) and all(st.kind in ("keys", "scroll", "") for st in plan(said) or [Step("", None, kind="x")]):
                return said
        if not said or time.monotonic() - at > 6 or not 1 <= len(scrap.split()) <= 5 or _ARROWS.fullmatch(scrap) \
                or re.match(r"(?:after|before|when|while|then|because|so|but|if|and|or|i|you|we|it|this|that|"
                            r"what|how|why|is|was|it's|i'm|the|a|my)\b", scrap, re.I):
            return None  # only a name finishes a command: "Chrome", "YouTube on it"
        verb = re.match(r"(?:open|launch|go to|close)\b", bare_command(said), re.I)
        if verb is None:
            return None
        whole = bare_command(said)
        name = re.sub(r"^(?:open|launch|go to|close)\s+(?:the |my )?", "", whole, flags=re.I)
        tries = ([f"{whole} {scrap}"] if _could_go_on(name) else []) + [f"{verb.group(0).lower()} {scrap}"]
        return next((joined for joined in tries if plan(joined)), None)

    def begin_typing(self, going_on: bool) -> "Typing | None":
        """You are dictating: this is typed while you talk, when its turn comes."""
        if self.standing is not None:
            return None
        job = Typing(going_on)
        job.asks = going_on and self.taking is not None
        with self.cv:
            self.waiting.append((job, "", True))
            self.cv.notify()
        self.asked_at = 0.0
        return job

    def _type_along(self, job: "Typing") -> str | None:
        """Type what you say as you say it. A word that Whisper hears differently later is put right; nothing goes into another
        app than the one it began in. Where the keyboard is on something else than a text, Haiku finds the field, once you have
        said it all."""
        text, then, done = job.wait("")
        while not text and not done:
            text, then, done = job.wait("")
            if stopped_since(job.since):
                return None
        lead, on_screen, home = "", "", None

        def whole() -> str:
            while not job.wait("", 0.5)[2] and not stopped_since(job.since):
                time.sleep(0.05)
            return job.raw if not job.going_on else f"type {job.raw}"

        def put(wrong: int, add: str) -> None:
            with INPUT_LOCK:
                before_input(_type(""))
                tap = getattr(D.actuator, "_tap", None) if wrong > 24 else None  # (as fast as letters are typed: 10 ms for ten, not for each)
                for n in range(1, wrong + 1):
                    tap("backspace") if tap else D.actuator.press_keys(["backspace"])
                    if tap and n % 10 == 0:
                        time.sleep(0.01)
                if add:
                    D.actuator.type_text(add)
        if DRY or not may_control():
            return self.handle(whole(), self.printer.line, "")
        if BRIDGE is not None:
            BRIDGE.step_aside()
        with INPUT_LOCK:
            before_input(_type(""))
            began, box = time.monotonic(), None
            if MAC.in_text_field() is False and not (began - max(LAST_KIND["at"], self.acted_at) < 3 and MAC.soon(lambda: MAC.in_text_field() is not False, 1.2)):
                box = into_the_box()
        if box is not None:
            seconds = time.time() - job.since
            self.printer.line(Said(f"  \033[2m{seconds:5.2f}s\033[0m  ⚡ click {box.name[:40] or 'the text box'!r}", kind="step", who="instant", at=round(seconds, 2), text=f"click {box.name[:40] or 'the text box'!r}"))
        elif _until(lambda: MAC.in_text_field() is not False, max(0.0, began + 1.2 - time.monotonic())) is None:
            said = whole()
            ask = getattr(self.handle, "ask", None)
            if stopped_since(job.since) or not job.text:
                return None
            if ask is None:
                return self.handle(said, self.printer.line, "")
            return ask(said, self.printer.line, "(The keyboard is not in a text field: click the right one first, then type exactly these words.)")
        if job.going_on:
            before = TYPED["text"] if (window := D.target()) is None or TYPED["app"] in ("", window.app) else ""
            if before and not before[-1:].isspace():
                left = TYPED.get("left") or ""  # "and then ...", where you broke off
                lead = ". " if TYPED.get("full_stop") and text[:1].isupper() else " "
                if left and not re.match(r"(?:and|then)\b", text, re.I):
                    lead = f" {left} " + ("" if re.match(r"I\b", text) else "\0")
                elif lead == " " and _TRAILS.search(before) and not re.match(r"I\b", text):
                    lead = " \0"  # it goes on in the middle of a sentence
        while True:
            if stopped_since(job.since):
                self.printer.line("  ⏹ stopped")
                break
            wanted = "" if not text else lead[:-1] + text[:1].lower() + text[1:] if lead.endswith("\0") else lead + text
            window = D.target()
            if home is None:
                home = window
            elif window is None or window.pid != home.pid:
                self.printer.line("  ✋ you went to another app, so the rest was not typed there")
                break
            if done and not job.going_on and names_a_place(text) and not (re.search(r"\bsearch\b", text, re.I) and MAC.in_search_field()):
                put(len(on_screen), "")  # "… in the subject field": it belongs somewhere else
                return self.handle(job.raw, self.printer.line, "")
            if done and not job.going_on and names_a_place(text):
                wanted = _IN_PLACE.sub("", text)
            same = len(os.path.commonprefix([on_screen, wanted]))
            wrong = len(on_screen) - same
            if wanted != on_screen and not done and wrong > 24:  # a comma far back: put right at the end; what is new goes on
                if fresh := " ".join(_after(_bare(on_screen.split()), wanted.split())):
                    put(0, f" {fresh}")
                    on_screen += f" {fresh}"
            elif wanted != on_screen:
                if not on_screen and done and not job.going_on and time.monotonic() - LAST_KIND["at"] < 15:
                    with INPUT_LOCK:
                        _type_over_number(_type(wanted), [LAST_KIND["kind"]])  # "click on quantity" ... "type 5"
                if wrong > 80:
                    MAC.keys_arrived()
                if wrong > 80 and not (wrong <= 600 and MAC.stands_there(on_screen[same:])):
                    # heard differently near the start, and something else stands before the cursor now: leave that, and type what is new
                    fresh = " ".join(_after(_bare(on_screen.split()), wanted.split()))
                    put(0, f" {fresh}" if fresh else "")
                    on_screen += f" {fresh}" if fresh else ""
                else:  # ("Hello Andru" stayed at the head of a mail, and the log said Andrew, 2026-12-24)
                    put(wrong, wanted[same:])
                    on_screen = wanted
            if done:
                break
            text, then, done = job.wait(text)
        if on_screen:
            seconds = time.time() - job.since
            self.printer.line(Said(f"  \033[2m{seconds:5.2f}s\033[0m  ⚡ typed as you spoke {on_screen!r}", kind="step", who="instant",
                                   at=round(seconds, 2), text=f"type {on_screen.strip()!r}"))
            typed(on_screen)
            LAST_KIND.update(kind="type", at=time.monotonic(), new_tab=False)
            TYPED["left"] = m.group(1).lower() if done and not then and (m := _AND_THEN.search(job.raw)) and not _AND_THEN.search(on_screen) else ""
            MAC.SET.clear()  # "undo that" is about this now, not about the number set before
            TYPED["full_stop"] = done and job.raw.rstrip().endswith(".") and not on_screen.endswith(".") and _clause(on_screen).lower() not in _FILLER
        window = D.target()
        if done and then and not stopped_since(job.since) and window is not None and home is not None and window.pid == home.pid:
            if then == "send?" or job.asks:
                self.offer = "send it"
                return "I typed it. Shall I send it?"
            run_fast([_press(["enter"])] if then == "enter" else parse("send it"), self.printer.line)
            TYPED["text"], WROTE["sent"] = "", True
        return None

    _ON_AND_ON = re.compile(r"\b(?:next|previous|back|forward|more|skip|plus|minus|up|down|add|like|load|continue|ok|okay|yes|refresh|[+-])\b|\d", re.I)

    def _said_again(self, text: str) -> bool:
        """The same click asked for twice in a row: the first one did not do it (00:53, 2026-12-24: "click on cross", three times,
        each time "done"). Not for what one clicks again and again."""
        (said, at), now = self.last_click, time.monotonic()
        steps = plan(text) if re.search(r"\b(?:click|tap|press)\b", text, re.I) else None
        clicks = bool(steps) and all(step.kind == "click" for step in steps) and not self._ON_AND_ON.search(text)
        self.last_click = (text if clicks else "", now)
        return clicks and same_words(said, text) and now - at < 15 and getattr(self.handle, "ask", None) is not None

    def dictating(self) -> str:
        """The mode for goes_on_typing."""
        return "" if (taking := self.taking) is None else "send" if taking["send"] else "text"

    def dictates(self, text: str) -> bool:
        """Is this sentence more of the text being typed for you?"""
        from localdive.voice.commands import fixed_request, yes_or_no

        if self.standing is not None:
            return False
        if self.taking is not None and time.monotonic() - self.taking["at"] > self.TAKES:
            self.taking = None
        if self.taking is not None:
            if WAKE.match(text) or fixed_request(text) == "stop" or leaves_typing(text, dictated=True) or _HESITATES.fullmatch(text) or _HANG_UP.fullmatch(bare := bare_command(text)) and re.search(r"hang up|listening|\bmic|mute", bare, re.I) or self.expects_answer() and (
                    yes_or_no(text) is not None or _YES_DO.fullmatch(bare_command(text)) or (_NOT_YET.match(text) if self.offer else len(text.split()) <= 4)):
                return False
            self.taking["at"] = time.monotonic()
            return True
        with self.cv:
            last = self.waiting[-1][0] if self.waiting else self.job
        if isinstance(last, Typing):  # the sentence before is still being typed
            return dictation(text, after=f"{last.text} and then" if _AND_THEN.search(last.raw) else last.text or "…") is not None
        return not self.busy() and not self.expects_answer() and dictation(text) is not None

    # a head start for Haiku while you may still be speaking

    def think_ahead(self, text: str, aloud: str = "") -> None:
        """You paused: send what you said to Haiku now, without letting it act yet. When you have
        finished, its answer is ~0.5 s nearer; when you go on, went_on() throws it away."""
        if self.standing is not None:
            return
        if self.compose is None or DRY or self.busy():
            return
        token = self.ahead = object()
        self.ahead_text = text
        threading.Thread(target=self._think_ahead, args=(text, token, aloud), daemon=True).start()

    def _think_ahead(self, text: str, token: object, aloud: str = "") -> None:
        from localdive.voice.commands import fixed_request

        try:
            text = WAKE.sub("", text.strip(), count=1).strip(" ,.!?")
            clauses = keep_place(split_clauses(text))
            if not clauses or unfinished(clauses[-1]) or incomplete(clauses[-1]) \
                    or any(fixed_request(clause) for clause in clauses):
                return
            text = fix_heard(clauses[0] if len(clauses) == 1 else text)
            bare = bare_command(text)
            if fixed_request(text) or CORRECTION.match(text) or _HUSH.fullmatch(bare) or bare.lower() in _FILLER \
                    or greets(text) or self.dictates(text) or (not meant_for_me(text) and self.follows_on(text) is not None):
                return
            voice = self.voice
            steps, _, rest = split_plan(text)
            if steps:
                ears = getattr(voice, "ears", None)
                if isinstance(ears, WhisperEars) and not aloud and not self.expects_answer() and self.taking is None:
                    AHEAD.begin(steps, rest, lambda: self.ahead is token and not self.busy(), ears.pause, lambda: time.monotonic() - ears.ended_at, printer_note)
                return
            if voice is not None and isinstance(voice.ears, WhisperEars):
                self.heard_twice = (text, voice.current)
            other = self.other_hearing(text) + aloud
            message = self.compose(text, extra=other) if other else self.compose(text)
            self.haiku.prefetch(text, message, still=lambda: self.ahead is token and not self.busy())
        except Exception:
            pass  # only a head start: the request itself still comes

    def went_on(self, text: str) -> None:
        if self.ahead is not None and not same_words(self.ahead_text, text):
            self.ahead = None
            self.haiku.drop_prefetch()

    def _type_more(self, text: str) -> None:
        more, left = dictation(text), TYPED.get("left") or ""
        if more is None:
            return
        if left and not re.match(r"\s*(?:and|then)\b", more, re.I):
            more = f" {left} {more.lstrip()}"
        if (error := run_fast([_type(more)], self.printer.line)) is None:
            TYPED["text"] = more  # (at and app are fresh)

    def _fast_lane(self, text: str) -> None:
        with self.lane:
            self.printer.line(f"› {text}  \033[2m(while Haiku finishes)\033[0m")
            self.on_begin(text)
            reply = None
            try:
                reply = self.handle(text, self.printer.line, "")
            except Exception as exc:
                self.printer.line(f"  ✗ {exc}")
            finally:
                self.on_end(reply)

    def stop(self, quiet: bool = False) -> None:
        if not quiet:
            self.taking = None
        if not quiet and self.standing is not None:
            self.standing, self.over_at = None, time.monotonic()
        with self.cv:
            self.stops += 1
            self.waiting.clear()
            running = self.current
        AHEAD.settle([], printer_note)  # ("Scroll down. No, stop.")
        if self.voice is not None:
            self.voice.hush()
        if running is None:
            return
        request_stop()  # a running plan stops before its next step, here or in the MCP server
        self.haiku.interrupt()
        if not quiet:
            self.printer.line("  ⏹ stopping")

    def _work(self) -> None:
        while True:
            with swept():
                self._next()

    def _next(self) -> None:
        """One request, once there is one."""
        with self.cv:
            while not self.waiting:
                self.cv.wait()
            text, note, spoken = self.waiting.popleft()
            if note == ON_AND_ON and self.waiting:  # you want something else by now
                return
            self.current = self.job = text if not isinstance(text, dict) else text["text"]
            self.unasked = note.endswith((Voice.PERHAPS, Voice.FAINT))
            stops = self.stops
        if note == BOARD:
            note = ""
            if _BOARDS.search(" ".join(in_front())):
                with self.cv:
                    self.current = self.job = None
                    if (now := self.standing) is not None and now["heard"] and not self.waiting:
                        self.waiting.append((now, "", False))
                return
        piece = isinstance(text, dict)
        if piece:
            if text is not self.standing or not text["heard"]:
                self.current = self.job = None
                return
            text, note = self._go_along(text)
            self.current = self.job = text
        if isinstance(text, Typing):
            self.current = "type what they are saying"
            self.on_begin(f"type {text.text} …" if not text.going_on else f"{text.text} …", spoken)
        else:
            self.goal = text
            self.rounds = self.rounds + 1 if note == ON_AND_ON else 0
            self.printer.line(f"› {text}" if note != ON_AND_ON else "  ↻ it goes on")
            self.on_begin(text, spoken)
            if isinstance(text, str) and note != ON_AND_ON and _GOES_ON.search(text) and _NO_END.search(text):
                note += "(This goes on until they say stop: act after act, without a word in between.)"  # ("Score is 484 and still climbing" took 1.5 s each time)
        reply, was = None, getattr(self.haiku, "trace", None)
        try:
            if self.stops != stops:  # stopped before it began
                pass
            elif isinstance(text, Typing):
                reply = self._type_along(text)
                text = f"type {text.raw}"
            elif spoken and dictation(text) is not None:
                self._type_more(text)
            elif piece or note == ON_AND_ON or "heard in two ways" in note and _last_line(bare_command(text)) or "Taken care of already" in note and len(put := plan(text) or []) > 1 and put[0].kind == "type" and put[-1].data == "Send":  # whose chat is that? Haiku looks first
                reply = getattr(self.handle, "ask", self.handle)(text, self.printer.line, note)
            elif self._said_again(text):
                reply = self.handle.ask(text, self.printer.line, note + "(You clicked that a moment ago and the person asks for it again, so it was "
                                        "not what they meant, or it did nothing. Look at the screen and click the right thing.)")
            else:
                reply = self.handle(text, self.printer.line, note)
        except Exception as exc:
            self.printer.line(f"  ✗ {exc}")
        finally:
            self.on_end(reply)
            with self.cv:
                self.current = self.job = self.goal = None
                if (now := self.standing) is not None and now["heard"] and not self.waiting:  # what you have said meanwhile
                    self.waiting.append((now, "", False))
        if piece:
            return
        if hasattr(self.haiku, "untold") and (left := self.haiku.untold()) and isinstance(text, str) and self.stops == stops:
            with self.cv:
                self.waiting.appendleft((text, left, False))  # "faster" came when it had just ended: on with it
            return
        if asks_you(reply):
            self.asked_at = time.monotonic()  # your next sentence is the answer, whatever it is
            LAST.update(reply=reply, at=time.monotonic())
            if isinstance(text, str) and _GOES_ON.search(text) and _NO_END.search(text):
                self.offer = text  # "yes" means: go on with that
        if isinstance(text, str) and text.startswith("type "):
            LAST.update(pen=False, reply="", at=time.monotonic())
        trace = getattr(self.haiku, "trace", None) or {}
        if trace is not was and trace.get("tools"):
            self.acted_at = time.monotonic()
        if trace is not was and trace.get("silent"):  # what waited for it belongs to a minute ago: "send it" must not come out of nowhere later on
            with self.cv:
                late = [t for t, _, _ in self.waiting if isinstance(t, str)]
                self.waiting = deque(w for w in self.waiting if not isinstance(w[0], str))
            if late:
                self.printer.line("  ✗ Not done either, say it again when Claude answers: " + " · ".join(f"“{t[:60]}”" for t in late[:6]))
        if isinstance(text, str) and _GOES_ON.search(text) and _NO_END.search(text) and not (reply and worth_saying(reply, text, trace)) and trace is not was and any(re.match(r"act\s+(?!that was all)\S", str(step)) for step in trace.get("steps") or []) \
                and trace.get("ok", True) and not trace.get("stopped") \
                and not asks_you(reply) and self.rounds < self.ROUNDS:
            with self.cv:
                if not self.waiting and self.standing is None and self.stops == stops:
                    self.waiting.append((text, ON_AND_ON, False))
            return
        if reply and self.voice is not None and (not self.waiting or asks_you(reply) or trace.get("ok") is False) \
                and worth_saying(reply, text, trace):
            self.voice.say(reply)


_BLACKBIRD_AGAIN = re.compile(r"^\s*(?:\S*/)?blackbird(?:\.py)?((?:\s+-{1,2}[\w=-]+)*)\s*$", re.I)


def restart_args(line: str) -> list[str] | None:
    """`blackbird --voice` typed into a running blackbird: the options to start it afresh with.

    Typed into a voice session that was left running (its microphone dead after a ctrl-c),
    Haiku had answered "Ready for voice mode"."""
    m = _BLACKBIRD_AGAIN.match(line)
    return m.group(1).split() if m else None


def start_afresh(args: list[str]) -> None:
    """Replace this blackbird with a new one (new code, new microphone, new Haiku)."""
    print(f"  ↻ starting blackbird {' '.join(args)} afresh", flush=True)
    os.execv(sys.executable, [sys.executable, "-I", SELF, *args])


def stay_warm(haiku: "Minds", live: Live, pause: float = 20.0) -> None:
    """Claude's prompt is kept for five minutes: use it before that, for as long as you are around. And a session that has slept with the Mac, or was
    not used for half an hour, is replaced before you need it."""
    started = time.monotonic()
    haiku.haiku.last_primed = started

    def keep_warm(ahead: float) -> float:
        mind, now = haiku.haiku, time.monotonic()  # (Opus needs none of it: its prompt is kept for an hour)
        slept, ahead = time.time() - now - ahead, time.time() - now  # the clock that goes on while the Mac sleeps, and the one that stands still
        if live.busy() or mind.lock.locked() or mind.early is not None:
            return ahead - slept if slept > 60 else ahead  # (after a sleep it is looked at again)
        used = max(mind.last_asked, mind.last_primed, mind.renewed, started)
        if slept > 60 or now - used > 1800:
            mind.reconnect()
        elif 270 < now - max(mind.last_primed, mind.last_asked, started) and now - max(haiku.last_asked, started) < 1800:
            mind.last_primed = now
            mind.warm(prime=True)
        return ahead

    def keep() -> None:
        ahead = time.time() - time.monotonic()
        while True:
            time.sleep(pause)
            try:
                ahead = keep_warm(ahead)
            except Exception:
                pass
    threading.Thread(target=keep, daemon=True).start()


def live_main(handle, haiku: "Minds", notify_to: dict[str, Any] | None = None) -> None:
    log = Path(SELF).with_name("blackbird-voice.log")
    printer = Printer(log)
    printer.log.write(f"\nblackbird --voice session {time.strftime('%Y-%m-%d %H:%M')}\n")
    live = Live(handle, haiku, printer)
    voice = Voice(live, printer)
    live.voice = voice
    if notify_to is not None:  # watches that come true: printed and said aloud
        notify_to["line"] = printer.line
        Watches.log = staticmethod(printer.only_log)
        notify_to["say"] = lambda message: None if live.busy() else voice.say(message)
    print("blackbird live · talk or type · ⚡ instant commands, 🧠 Sonnet 5.6 for the rest, Opus 5.6 for Blender")
    print('  say "stop" (or press ctrl-c) to stop what runs · "start over" for a fresh Haiku · '
          "ctrl-c when idle or 'exit' to quit")
    try:
        t0 = time.monotonic()
        voice.start()
        printer.log.write(f"engine: {voice.engine}\n")
        try:
            voice.socket = TalkSocket(voice.key_down, voice.key_up)
        except OSError as exc:
            print(f"  (the talk key's helper can't reach this window: {exc})")
        if agent_running():
            voice.key = True  # the login helper holds the key and sends its presses here
        else:
            voice.key = TalkKey(voice.key_down, voice.key_up)
            why = voice.key.start()
            if why is not None:
                voice.key, voice.listening = None, True
                if isinstance(voice.ears, WhisperEars):
                    voice.ears.turn_on()
                print(f"  🎙 no talk key ({talk_key_label()}: {why}); listening all the time instead. "
                      "Pick another with --talk-key=ctrl+alt+k")
        if "--popup" in sys.argv:  # opened by the talk key: come to the front, remember where you were
            voice.came_from = front_app()
            bring_up()
            chime("Tink")
        if voice.listening:
            print(f"  🎙 listening with {voice.engine} ({time.monotonic() - t0:.1f} s to load) — speak any time"
                  + (f"; {talk_key_label()} pauses" if voice.key else ""))
        else:
            print(f"  🎙 {voice.engine} ready ({time.monotonic() - t0:.1f} s) · press {talk_key_label()} to talk "
                  f"(again to stop), or {talk_key_hold()} while you talk")
    except Exception as exc:
        print(f"  🎙 no voice: {exc}\n  Typing still works.")
    if voice.engine.startswith("Apple") and not NO_WHISPER:
        print("  (blackbird hears much better with Whisper: blackbird --install-whisper, once)")
    threading.Thread(target=warm_reader, daemon=True).start()

    stay_warm(haiku, live)
    again: list[str] | None = None
    last_ctrl_c = 0.0
    try:
        while True:
            try:
                line = input()
            except KeyboardInterrupt:
                # the first ctrl-c stops what runs; a second one within 2 s quits
                if (live.busy() or voice.speaking) and time.monotonic() - last_ctrl_c > 2:
                    last_ctrl_c = time.monotonic()
                    live.stop()
                    printer.line("  (blackbird is still listening: ctrl-c again or 'exit' to quit)")
                    continue
                break
            except EOFError:
                break
            if line.strip().lower() in {"exit", "quit", "bye", "/exit"}:
                break
            if (again := restart_args(line)) is not None:
                break
            live.submit(line)
    finally:
        print()
        live.stop(quiet=True)
        if isinstance(voice.key, TalkKey):
            voice.key.close()
        if getattr(voice, "socket", None) is not None:
            voice.socket.close()
        voice.close()
        haiku.stop()
        if printer.log is not None:
            printer.log.flush()
    if again is not None:
        start_afresh(again)


# ---------------------------------------------------------------- main loop


STOPPED = "stopped"
BLOCKED = "not allowed"  # by macOS: see may_control
CANNOT = "I can't click or type yet, because macOS has not allowed it. " + (
    "Press Fix in my window, then switch on Blackbird in the list." if APP else
    f"Turn on {HOST} under Accessibility in System Settings, Privacy & Security, then quit {HOST} and open it again.")


def front_now() -> tuple[str, str] | None:
    window = D.target()
    return (window.app, page_title(window.title)) if window is not None else None


_BLANK_TITLES = {"", "untitled", "new tab", "start page", "favorites", "about:blank", "loading…", "loading..."}


def settle_after_fast(before: tuple[str, str] | None, limit: float = 3.0, at_least: float = 0.3) -> None:
    """After fast steps that open something, wait for it to show and stop changing before the
    screen goes to Haiku: an address only starts loading when the step returns (2026-12-21: Haiku
    got the old window, then opened Hacker News again and took the wrong "comments" link)."""
    t0 = time.monotonic()
    eyes = EYES

    def quiet() -> bool:
        window = D.target()
        if window is None or still_loading(window.title):
            return False
        if eyes is None:
            return time.monotonic() - t0 >= 1.0
        return time.time() - eyes.last_change(window.pid, window.box) >= 0.3

    while time.monotonic() - t0 < limit:
        changed = front_now() != before
        waited = time.monotonic() - t0
        if (changed and waited >= at_least and quiet()) or (not changed and waited >= at_least + 0.5 and quiet()):
            return
        time.sleep(0.05)


LAST_KIND: dict[str, Any] = {"kind": "", "at": 0.0}  # the last step done at once (what is spoken comes in pieces)


_SEND_NAMED = re.compile(r"(?:the )?send(?: button| icon| arrow| symbol)?", re.I)


def printer_note(line: str) -> None:
    """For the log alone."""
    if NOTE[0] is not None:
        NOTE[0](f"\033[2m{line}\033[0m")


NOTE: list[Any] = [None]  # the printer's only_log, once there is one


def answer_times(trace: dict[str, Any]) -> None:
    """Where the time of an answer went, in one line of the log: numbers only, no words."""
    told = [f"{name} {trace[key]:.{places}f}" for name, key, places in (
        ("head start", "head_start", 1), ("first sign", "reply_start", 2), ("thought", "thinking_s", 2), ("first step", "first_action", 2), ("written", "written", 2),
        ("over", "seconds", 1)) if isinstance(trace.get(key), (int, float))]
    told += [f"sent {trace['sent']}"] if trace.get("sent") else []
    told += [f"idle {trace['idle'] / 60:.0f} min"] if (trace.get("idle") or 0) > 60 else []
    if told:
        printer_note("           ⏱ " + " · ".join(told))


def run_fast(steps: list[Step], out=print) -> str | None:
    """Run fast steps; return an error message if one failed, STOPPED if you said stop, BLOCKED if macOS does not allow it."""
    t0, started = time.monotonic(), time.time()
    AHEAD.settle(steps, printer_note)
    run = Run()
    run.new_tab = bool(LAST_KIND.get("new_tab")) and time.monotonic() - LAST_KIND["at"] < 3  # "open another tab", said just before: its title may not show yet
    for i, step in enumerate(steps):
        if DRY:
            out(f"  ⚡ would {step.label}")
            continue
        if stopped_since(started):
            return STOPPED
        try:
            if i == 0 and AHEAD.take(step):  # it was done as you paused
                if step.opens_app and len(steps) > 1 and (why := come_up(step.opens_app)):
                    raise RuntimeError(LOCKED if screen_locked() else why)
                MAC.SET.clear()
                LAST_KIND.update(kind=step.kind, at=time.monotonic(), was=None, new_tab=False)
                if step.kind == "tab":
                    TABBED["at"] = time.monotonic()
                TYPED["text"] = ""
                at = time.monotonic() - t0
                out(Said(f"  \033[2m{at:5.2f}s\033[0m  ⚡ {step.label}", kind="step", who="instant", at=round(at, 2), text=step.label))
                continue
            if BRIDGE is not None and step.kind not in ("watch", "note"):
                BRIDGE.step_aside()
            with INPUT_LOCK if step.kind != "note" else contextlib.nullcontext():
                before_input(step)
                if step.kind == "type" and not ready_to_type(str(step.data[0]), bool(i) or time.monotonic() - LAST_KIND["at"] < 3) and front_browser():
                    raise LookupError("nothing was typed: the keyboard is in no text field. Click the right one first")  # (letters are commands on many a page)
                if step.kind == "type" and time.monotonic() - LAST_KIND["at"] < 15:
                    _type_over_number(step, [LAST_KIND["kind"]])
                was_set, was = MAC.SET.get("at"), in_front() if step.kind == "click" else None
                try:
                    run_step(step, run, more=i < len(steps) - 1)
                except LookupError:
                    if step.kind != "click" or not _SEND_NAMED.fullmatch(str(step.data[0])) or not MAC.in_text_field():
                        raise
                    _send_it()  # you said it yourself, and the button has no name ("click on the send button", in a chat): as "send it" does
                if MAC.SET.get("at") == was_set:
                    MAC.SET.clear()  # something else was done since: "go back" is about that
                LAST_KIND.update(kind=step.kind, at=time.monotonic(), was=was, new_tab=run.new_tab)
                if step.kind == "tab" or re.search(r"\btab\b", step.label) or step.kind == "keys" and step.data in (["cmd", "t"], ["cmd", "w"]):
                    TABBED["at"] = time.monotonic()
        except Stopped:
            return STOPPED
        except NotAllowed:
            return BLOCKED
        except MAC.Told as told:  # nothing Haiku could do better: just say it
            ANSWER.append(str(told))
            return None
        except Exception as exc:
            return f"{step.label} failed: {exc}"
        if step.kind == "type" and not step.data[1]:
            typed(step.data[0])
        else:
            if step.kind == "type":
                wrote(step.data[0], sent=True)
            TYPED["text"] = ""
        at = time.monotonic() - t0
        out(Said(f"  \033[2m{at:5.2f}s\033[0m  ⚡ {step.label}", kind="step", who="instant", at=round(at, 2), text=step.label))
    return None


def main() -> None:
    if MCP_MODE:
        serve()
        return
    if "--install-speech" in sys.argv:
        sys.exit(install_speech())
    if "--install-cohere" in sys.argv:
        sys.exit(install_cohere())
    if "--install-whisper" in sys.argv:
        sys.exit(install_whisper())
    if "--install-hotkey" in sys.argv or "--uninstall-hotkey" in sys.argv:
        sys.exit(install_hotkey(remove="--uninstall-hotkey" in sys.argv))
    if "--after-update" in sys.argv:  # the new version is in place: does it run here? (blackbird-update.py)
        sys.exit(WINDOW.UPDATE.settle(sys.argv[sys.argv.index("--after-update") + 1], globals()))
    if "--update" in sys.argv:
        updates = WINDOW.UPDATE.Updates()
        if not updates.possible():
            sys.exit("This copy did not come from GitHub, so there is nothing to update it from.")
        done = updates.install()
        print("✓ Updated. Quit Blackbird and open it again." if done else updates.note)
        sys.exit(0 if done or updates.note == "Up to date" else 1)
    if "--repair" in sys.argv:  # one round of repairing itself (blackbird-repair.py); the window starts it
        sys.exit(WINDOW.repair_round(by_itself="by-itself" in ARGS))
    if "--check" in sys.argv:
        path = LIVE_DIR / "history.jsonl"
        sys.exit(WINDOW.CHECK.report(globals(), WINDOW.settings(), WINDOW.MEMORY.History(path).lines(), WINDOW.UPDATE.Updates()))
    if "--install-app" in sys.argv:
        sys.exit(WINDOW.build_app() or install_hotkey())  # the talk key opens the app from now on
    if "--selftest" in sys.argv:
        sys.exit(webtest() if "web" in ARGS else haikutest() if "haiku" in ARGS
                 else voicetest() if "voice" in ARGS else watchtest() if "watch" in ARGS else selftest())
    global BRIDGE
    if APP:
        BRIDGE = WINDOW.Bridge()  # first: from here on, what is printed goes to the window
    haiku = Minds()
    BLENDER.on_start = haiku.get_ready
    if not DRY:
        BUILD.listen()
    global EYES
    eyes = Eyes()
    threading.Thread(target=PEN.get_ready, daemon=True).start()
    notify_to: dict[str, Any] = {"say": None, "line": None}  # voice mode puts its own here

    def notify(message: str) -> None:
        """A watch came true: tell the person wherever they are."""
        if notify_to["line"] is not None:
            notify_to["line"](f"  👁 {message}")
        else:
            print(f"\r\033[K  👁 {message}\n› ", end="", flush=True)
        if notify_to["say"] is not None:
            notify_to["say"](message)
        mac_notification(message)

    if not DRY:
        threading.Thread(target=haiku.warm, args=(True,), daemon=True).start()  # warm it while you type
        threading.Thread(target=prepare_browsers, daemon=True).start()
        threading.Thread(target=MAC.read_ahead, args=(haiku.arrived,), daemon=True).start()  # the menus of the app in front
        if eyes.start():
            EYES = eyes
            Watches(eyes, notify)
    done_fast: list[str] = []

    def blocked(out) -> str:
        """macOS does not allow clicks and keys: say so at once, aloud too, instead of trying."""
        haiku.trace = {"steps": [], "ok": True}
        out(Said(f"  ✗ {CANNOT}", kind="blocked", text=CANNOT))
        return CANNOT

    def compose(ask: str, request: str = "", extra: str = "", out=None) -> str:
        """What Haiku gets before the request: what is already done, and the screen."""
        note = ""
        if not DRY and not may_control():
            note += ("(macOS does not let you click, type or read windows yet; opening apps and addresses and answering questions work. "
                     f"If this needs more, do nothing and reply only: {CANNOT})\n")
        if drawn := PEN.there():
            note += drawn + "\n"
        if done_fast:
            note += "(Already done directly, in this order; the screen below shows the result: " + "; ".join(done_fast[-6:]) + ")\n"
        if request and ask != request:
            note += f"(The person asked: {request!r}. Do the rest.)\n"
        if re.search(r"\b(?:time|clock|o'?clock|date|day|today|tonight|tomorrow|yesterday|week|month|year|hours?|minutes?|now|current(?:ly)?|late|early|soon|until|age|old|calendar|remind)\b", ask, re.I):
            note += time.strftime("(It is %H:%M:%S now, %A %-d %B %Y.)\n")
        if extra:
            note += extra + "\n"
        if RECALL is not None:  # "the tent I looked at yesterday": 1 or 2 thousandths of a second
            note += RECALL(request or ask)
        if for_code(ask):
            editor = next((name for name in ("Visual Studio Code", "Cursor", "Xcode") if find_app(name)), "TextEdit")
            note += ("(This is about code. Write the whole of it in ONE type step, with its line breaks and indents: it goes in at once. An editor or a code "
                     "field in front: write it there, and select first what it replaces. Else act([\"open " + editor + "\", \"press cmd+n\", \"type ...\"]). "
                     "Complete and working, no placeholders. Do not save or run it unless they ask.)\n")
        place = writes_here(ask) if _WRITES.match(ask) or _ABOUT_A_TEXT.search(ask) else None
        if place is not None and (has := MAC.paragraphs_here(getattr(D.target(), "pid", None))):
            short = lambda t: (t if len(t) <= 160 else t[:100] + " … " + t[-50:]).replace("\n", " / ")
            note += "(The text the keyboard is in, by paragraphs as select counts them: " + " · ".join(
                f"{n} “{short(t)}”" for n, t in enumerate(has, 1) if len(has) <= 12 or n <= 9 or n > len(has) - 3) + (f" ({len(has)} in all)" if len(has) > 12 else "") + ")\n"
        if place is not None and _WRITES.match(ask):  # (2026-12-24: the haiku for the mail was only spoken)
            note += (f"(The keyboard is in a text of theirs{f', {place!r}' if place else ''}, so what you write belongs there, unless they name another place: act with type and last=true, at the "
                     "place they mean, with line breaks where it has lines. It is about what that text is about: its subject and the product or person in it. A game or page they had open before has "
                     "nothing to do with it. A poem or a list is a paragraph of its own: when text stands there already, your text begins with an empty line, then come its own words at once. "
                     "Do not write it in your answer.)\n")
        note += (where_note() if may_control() else "") + typing_note(ask) if not DRY else ""
        note += BLENDER.scene(request or ask)
        if (window := D.target()) is not None and window.app == "Blender" and "Blender" in note:
            return note  # its window has nothing to read (that took 0.6 s); its things are listed
        if not _POINTS.search(ask) and wants_drawing(ask, *in_front()):
            return note  # "draw me a snowman": what happens to be on screen has nothing to do with it
        if EYES is not None:  # after fast steps the place they opened is in front: judge by what is left
            note = EYES.for_request(out, ask) + note
            if needs_seeing(ask) and getattr(note, "picture", None) is not None:
                if (old := time.time() - note.at) > 2:
                    note += f"(That picture is {old:.0f} s old: it shows who is meant. Where they are now: act with steps [] and picture=true first.)\n"
            elif needs_seeing(ask) and (picture := screen_picture()):
                note = WithPicture.of(note + "(With this comes a picture of the whole screen as it is now. Look where they are in it: the places for act's pen commands, like at 340,120, are pixels of this "
                                      "picture. No screenshot is needed. A label for somebody goes just above their head.)\n", picture)
            elif getattr(EYES, "untold", False) and (picture := screen_picture(1280)):
                note = WithPicture.of(note + "(That window tells nothing about its buttons, so here is a picture of the screen as it is now. Click what you see in it by its words, \"click Play\", or with "
                                      "\"click at X,Y\" in pixels of this picture. No look or screenshot is needed first.)\n", picture)
            elif needs_an_eye(ask) and (picture := screen_picture(1280, icons=True)):
                note = WithPicture.of(note + "(With this comes a picture of the screen: what they mean may be an icon without a name. Those have their number beside them, in red: \"click #12\". "
                                      "For anything else you see, \"click at X,Y\" in pixels of this picture.)\n", picture)
        return note

    def remember(pen: bool, reply: str | None = None) -> None:
        LAST.update(pen=pen, reply=reply or "", at=time.monotonic())

    def handle(request: str, out=print, extra: str = "", fast: bool = True) -> str | None:
        """Do one request; return Haiku's reply, if it gave one.

        The clauses at the start that the grammar knows run at once; Haiku gets the rest, with the
        whole request and what is already done. extra: more for Haiku to know (what you were saying
        around this request, or what it was doing when you changed your mind). fast: False sends all of it to Haiku.
        """
        ANSWER.clear()
        began = time.time()
        steps, done, rest = split_plan(request) if fast else ([], [], [request])
        AHEAD.settle(steps, printer_note)
        ask = request
        if rest and not DRY and not may_control() and (names_blender(request) or wants_drawing(" then ".join(rest), *in_front())):
            return blocked(out)  # (before Blender opens for nothing)
        if rest and not DRY and (names_blender(request) or wants_drawing(" then ".join(rest), *in_front())) \
                and find_app("blender") and not BLENDER.alive():
            try:
                BLENDER.start()  # while Opus thinks of the drawing
            except (LookupError, OSError, subprocess.SubprocessError):
                pass
        before = front_now() if steps and rest else None
        if steps:
            error = run_fast(steps, out)
            if error == STOPPED:
                out("  ⏹ stopped")
                return None
            if error == BLOCKED:
                return blocked(out)
            if ANSWER:
                said = " ".join(ANSWER)
                ANSWER.clear()
                out(f"  💬 {said}")
                if error is None and not rest:
                    haiku.trace = {"steps": [], "ok": True}  # an answer, not a "Done.": say it aloud too
                    remember(False, said)
                    return said
            if error is None and not rest:
                put = [step.data[0] for step in steps if step.kind == "type" and len(step.data[0]) < 3]
                done_fast.append(f"{request} ({put[0]!r} is typed: do not type it again)" if put else request)
                if not all(map(_beside, steps)):  # (louder, scroll: a question Haiku has asked is still open)
                    remember(all(step.kind == "pen" for step in steps))
                elif any(step.kind == "scroll" or re.match(r"next|previous", step.label) for step in steps):
                    LAST["pen"] = False  # something else is seen now: "make it bigger" is not about the drawing
                return None
            if error is None:
                done_fast.extend(done)
                ask = " then ".join(rest)
                if DRY:
                    out(f"  🧠 would ask {haiku.route(ask).NAME}: {ask}")
                    return None
                settle_after_fast(before, at_least=0.8 if steps[-1].kind in ("click", "video") else 0.3)
            else:
                out(f"  ⚡ {error}; asking Claude")
        if DRY:
            out(f"  🧠 would ask {haiku.route(ask).NAME}")
            return None
        def message() -> str:
            text = compose(ask, request, extra, out) + ask
            if stopped_since(began):  # said while the screen was read: nothing was asked yet, so interrupt() had nothing to end
                raise Stopped
            return text
        MAC.SET.clear()
        MAC.remember_switch("")
        LAST_KIND.update(kind="", at=0.0)
        try:
            trace = haiku.ask(message, out, request=ask)
        except Stopped:
            out("  ⏹ stopped")
            return None
        except KeyboardInterrupt:
            haiku.end()
            out("\n  stopped")
            return None
        done_fast.clear()
        if any("blender" in str(s) for s in trace.get("steps") or ()) and (names := drawn_names(ask)):
            try:  # so that "make the snowman dance" is known at once
                BLENDER.ask(timeout=2.0, op="called", names=names)
            except (OSError, ValueError):
                pass
        did = any(str(step).startswith(("act", "blender")) for step in trace.get("steps") or [])  # ("Typed the title.": no answer to write on the screen)
        remember(any(" pen " in f" {str(step)}" for step in (trace.get("steps") or [])[-1:]), None if did and not asks_you(trace.get("reply")) else trace.get("reply"))
        steps_done = trace.get("last_steps") or [""]
        texts = [re.match(r"type (.+?)((?:,? and|,)? (?:press|hit) (?:enter|return))?$", str(step).strip(), re.I | re.S) for step in steps_done]
        last_text = next((m for m in reversed(texts) if m), None)
        if trace.get("ok") and texts[-1] and not texts[-1].group(2) and in_own_words(request, texts[-1].group(1)):
            typed(texts[-1].group(1))  # your next sentence may go on from it
        else:
            if last_text and trace.get("ok"):
                wrote(last_text.group(1), sent=bool(last_text.group(2)))
            if trace.get("tools"):
                TYPED["text"] = ""
        return None if trace.get("stopped") else trace.get("reply") or None

    def ahead(request: str, extra: str = "") -> str:
        return compose(request, extra=extra) + request
    handle.compose = ahead
    handle.since = done_fast  # what Haiku is told with the next request
    handle.ask = lambda request, out=print, extra="": handle(request, out, extra, fast=False)

    if VOICE:
        try:
            WINDOW.run_window(BRIDGE, handle, haiku, notify_to) if APP else live_main(handle, haiku, notify_to)
        finally:
            eyes.close()
        return

    def handle_and_return(request: str) -> None:
        handle(request)
        if not DRY and not STAY:
            D.focus_home()

    print("blackbird · ⚡ instant commands, 🧠 Sonnet 5.6 for the rest, Opus 5.6 for Blender · type 'exit' to quit")
    if ARGS:
        request = " ".join(ARGS)
        print(f"› {request}")
        handle_and_return(request)
    while True:
        try:
            request = input("› ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not request:
            continue
        if request.lower() in {"exit", "quit", "bye", "/exit"}:
            break
        if (again := restart_args(request)) is not None:
            haiku.stop()
            eyes.close()
            start_afresh(again)
        handle_and_return(request)
    haiku.stop()
    eyes.close()


if __name__ == "__main__":
    main()
