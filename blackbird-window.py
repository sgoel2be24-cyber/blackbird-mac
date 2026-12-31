"""blackbird's own window (Blackbird.app), the Python side.

Panel: what every blackbird process does so that the panel is never in the way of its keys and clicks.
Bridge: blackbird.py --app talks to the panel in lines of JSON: what happens goes out, what you do in the panel comes in.
Bar: the small bar under the menu bar that is there instead of the panel while blackbird listens and works, and the animation (glow).
build_app: blackbird --install-app.

Loaded by blackbird.py; S is that file's namespace, as in blackbird-mac.py."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import math
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

S: dict[str, Any] = {}  # blackbird.py's names
HERE = Path(__file__).resolve().parent
APP = Path.home() / "Applications" / "Blackbird.app"
APP_ID = "local.blackbird.app"
SOURCE = HERE / "blackbird-app.swift"
SETTINGS = HERE / "settings.json"


class Said(str):
    """A line for the Terminal that also says what it is, for the panel."""

    def __new__(cls, line_: str, /, **what: Any) -> "Said":
        line = super().__new__(cls, line_)
        line.what = what
        return line


# ---------------------------------------------------------------- never in the way


class Panel:
    """Where the panel is, from live/window.json, which the app rewrites whenever that changes. Without the app this
    costs a few millionths of a second."""

    def __init__(self) -> None:
        self.stamp, self.seen, self.sock = 0, {}, None
        self.passed = -1e9

    @property
    def folder(self) -> Path:
        return S["LIVE_DIR"]

    def state(self) -> dict[str, Any]:
        path = self.folder / "window.json"
        try:
            stamp = os.stat(path)
            mark = (stamp.st_mtime_ns, stamp.st_ino)
            if mark != self.stamp:
                self.seen, self.stamp = json.loads(path.read_text()), mark
            os.kill(int(self.seen["pid"]), 0)
            return self.seen if self.seen.get("shown") else {}
        except (OSError, ValueError, KeyError):
            return {}

    def tell(self, word: str) -> bool:
        try:
            if self.sock is None:
                self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
            self.sock.sendto(word.encode(), str(self.folder / "window.sock"))
            return True
        except OSError:
            return False

    def _wait(self, check, seconds: float) -> bool:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if check(self.state()):
                return True
            time.sleep(0.002)
        return False

    def give_way(self) -> bool:
        """Before keys: the panel hands the keyboard back to the app in front. Nothing is typed into the panel."""
        if not self.state().get("key"):
            return True
        if self.tell("yield") and self._wait(lambda now: not now.get("key"), 0.4):
            time.sleep(0.01)  # the app in front has it a moment later
            return True
        raise RuntimeError("blackbird's window kept the keyboard, so nothing was typed")

    def let_through(self, x: float, y: float) -> None:
        """Before the mouse goes there: a click on the panel's place reaches what is under it."""
        now = self.state()
        if not now:
            return
        left, top, width, height = now["box"]
        if not (left - 2 <= x <= left + width + 2 and top - 2 <= y <= top + height + 2):
            return
        if now.get("pass") and time.monotonic() - self.passed < 0.3:
            return
        self.tell("pass")
        self.passed = time.monotonic()
        if not now.get("pass"):
            self._wait(lambda state: not state or state.get("pass"), 0.2)
            time.sleep(0.015)  # until the window server knows


def polite(actuator: Any, panel: Panel) -> Any:
    """The same mouse and keyboard, asking the panel to let it through first."""
    if getattr(actuator, "asks_first", False):
        return actuator

    def pointer() -> tuple[float, float]:
        import Quartz
        at = Quartz.CGEventGetLocation(Quartz.CGEventCreate(None))
        return at.x, at.y
    places = {"move": lambda x, y, *more, **named: [(x, y)], "drag": lambda start, end, *more, **named: [start, end],
              "scroll": lambda *more, **named: [pointer()]}  # (every click moves there first)

    def asking(do, where):
        def done(*what, **named):
            for place in where(*what, **named):
                panel.let_through(*place)
            return do(*what, **named)
        return done
    for name, where in places.items():
        if hasattr(actuator, name):
            setattr(actuator, name, asking(getattr(actuator, name), where))
    actuator.asks_first = True
    return actuator


# ---------------------------------------------------------------- settings, saved commands, history

# popup: the talk key shows the window. bar: the small bar shows what blackbird hears and does (off: nothing on the screen but the menu bar's icon).
# answers: a question from blackbird, the answer to yours, or what went wrong shows for a few seconds. better: notice what went wrong (blackbird-notice.py).
# memory: a new conversation is told where you left off (blackbird-memory.py)
DEFAULTS = {"speak": False, "voice": True, "whisper": True, "autohide": True, "popup": False, "bar": False, "answers": True, "saved": [],
            "better": True, "memory": True, "glow": True, "glow_shape": "veil", "glow_color": "mist", "glow_spot": "corner", "glow_motion": "lively", "smart": True,
            "repair": False}
# repair: once a day, while nobody needs the Mac, it looks for the cause of what went wrong (blackbird-repair.py). What it finds waits for your click
# smart: Sonnet 5.6 thinks; off: Haiku 5.5, which uses less of your Claude plan's limit
# glow: the animation that floats over your windows while blackbird listens and works, and what you can choose about it
CHOICES = {"glow_shape": ("veil", "drift", "dune"), "glow_color": ("moon", "mist", "sage", "dawn", "lilac", "lagoon"), "glow_spot": ("corner", "top", "bottom"),
           "glow_motion": ("gentle", "lively", "strong")}


def settings() -> dict[str, Any]:
    try:
        stored = json.loads(SETTINGS.read_text())
        return DEFAULTS | {k: v for k, v in stored.items() if k in DEFAULTS and isinstance(v, type(DEFAULTS[k])) and v in CHOICES.get(k, (v,))}
    except (OSError, ValueError):
        return dict(DEFAULTS)


def keep(path: Path, text: str) -> None:
    """Write a file whole or not at all, for your eyes only."""
    new = path.with_suffix(".new")
    new.touch(mode=0o600)
    new.write_text(text, encoding="utf-8")
    new.replace(path)


def clean_saved(entries: Any) -> list[dict[str, str]]:
    """The saved commands: a name and one request per line."""
    found = []
    for entry in entries if isinstance(entries, list) else []:
        name, text = str(entry.get("name", "")).strip()[:60], str(entry.get("text", "")).strip()[:4000]
        if text:
            found.append({"name": name or text.splitlines()[0][:60], "text": text})
    return found[:200]


def bare_name(text: str) -> str:
    text = re.sub(r"[^\w\s]", " ", text.lower())
    return " ".join(re.sub(r"^\s*(?:please )?(?:run|start|do|play)\s+(?:my |the )?", "", text).split())


def saved_lines(text: str, saved: list[dict[str, str]]) -> list[str] | None:
    """The requests of the saved command with this name: "movie night", "run movie night"."""
    exact = " ".join(re.sub(r"[^\w\s]", " ", text.lower()).split())
    for entry in saved:
        name = " ".join(re.sub(r"[^\w\s]", " ", entry["name"].lower()).split())
        if name and name in (exact, bare_name(text)):
            return [line.strip() for line in entry["text"].splitlines() if line.strip()]
    return None


def _load(name: str):
    spec = importlib.util.spec_from_file_location(f"blackbird_{name}", HERE / f"blackbird-{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


NOTICE, MEMORY, LEARN, UPDATE, CHECK, REPAIR = _load("notice"), _load("memory"), _load("learn"), _load("update"), _load("check"), _load("repair")
History, HISTORY_MOST = MEMORY.History, MEMORY.SHOWN


# ---------------------------------------------------------------- what the lines mean

_COLOUR = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_MARKS = {"⏹": "stopped", "✗": "error", "🔑": "signed_out", "💬": "answer"}
_SILENT = ("›", "🔈", "🎙 listening", "🎙 not listening")  # shown in another way
_FAILED = re.compile(r"(?:Haiku|Sonnet|Opus) (?:error:|stopped unexpectedly)|[✋⏸] ")  # what went wrong, without a ✗
_DEAF = re.compile(r"(?:the )?microphone (?:problem:|sends only silence)|could not listen again|listening stopped for good")  # only you can put that right
_HEARS = ("microphone back", "listening again")


def meaning(line: str) -> dict[str, Any] | None:
    """What a printed line is, for lines that do not say it themselves; None when the panel shows it another way."""
    plain = _COLOUR.sub("", line).replace("\r", "").strip("\n")
    text = plain.strip()
    if text.startswith("🎙") and not plain.startswith("🎙"):  # about the microphone (what you say has no space before the 🎙)
        about = text[1:].strip()
        if _DEAF.match(about) and S["AppleEars"].GONE not in about:  # (that one is started again at once)
            return {"kind": "problem", "text": about.replace("Type blackbird --voice", "Open Blackbird again")}
        if about in _HEARS:
            return {"kind": "note", "text": about}
    if not text or text.startswith(_SILENT) or plain.startswith("🎙"):
        return None
    if _FAILED.match(text):
        return {"kind": "error", "text": re.sub(r"^[✋⏸]\s*", "", text)}
    if m := re.match(r"(\d+(?:\.\d+)?)s\s+(⚡|🧠|👁)\s*(.*)", text, re.S):
        if re.match(r"(?:Opus: )?⏹", m.group(3)):
            return {"kind": "stopped", "text": "stopped"}
        return {"kind": {"⚡": "step", "🧠": "says", "👁": "screen"}[m.group(2)], "at": float(m.group(1)), "text": m.group(3),
                **({"who": "instant"} if m.group(2) == "⚡" else {})}
    for mark, kind in _MARKS.items():
        if text.startswith(mark):
            return {"kind": kind, "text": text[len(mark):].strip()}
    return {"kind": "note", "text": re.sub(r"^[^\w“\"'(]+", "", text) or text}


def reason(why: str) -> str:
    """Why something did not work, in a few words: without the command and what is meant for Haiku only."""
    text = re.sub(r"""^(["']).*?\1 (?:failed: |not done, )""", "", why.strip(), flags=re.S)
    text = re.split(r"\.\s+(?=[A-Z])|\n", text)[0]
    return text if len(text) < 160 else text[:158].rpartition(" ")[0] + " …"


# ---------------------------------------------------------------- in one or two words

# Every message is as short as its hello ("Nora", not "Your name is Nora."). What Claude says is kept short by what it is
# told (SYSTEM); what blackbird says itself is written out in the log and for Claude, and shown and spoken like this. The first that fits counts.
_BRIEF: list[tuple[re.Pattern[str], str]] = [(re.compile(form, re.S), short) for form, short in (
    # answers
    (r"(\d+) percent, (charging|plugged in)\.", r"\1%, \2"),
    (r"(\d+) percent, on battery(?:, about 0 hours (\d+) minutes left)\.", r"\1%, \2 min left"),
    (r"(\d+) percent, on battery(?:, about (\d+) hours \d+ minutes left)\.", r"\1%, \2 h left"),
    (r"(\d+) percent, on battery\.", r"\1%"),
    (r"This Mac shows no battery\.", "No battery"),
    (r"Nothing can be divided by zero\.", "Not possible"),
    (r"Desktop (\d+) of (\d+)\.", r"\1 of \2"),
    (r"Timer set for (.+?)\.", r"\1"),
    (r"I'll remind you ((?:in|at) .+?)\.", r"\1"),
    (r"I'll remind you (every .+?), for the next 8 hours\.", r"\1"),
    (r"(.+) left\.", r"\1 left"),
    (r"No (timer|reminder) is (?:running|set)\.", r"No \1"),
    (r"The (timer|reminder) is off\.", r"\1 off"),
    (r"(\d+ (?:timer|reminder)s) are off\.", r"\1 off"),
    (r"Reminder: (.+?)\.?", r"\1"),
    (r"Your timer is done: (.+?)\.?", r"Time's up: \1"),
    (r"You asked me to remind you now\.", "Reminder"),
    (r"Copied a screenshot\.", "Copied"),
    (r"Saved a screenshot on your Desktop\.", "Saved"),
    (r"Choose the area; .*", "Choose the area"),
    # what it remembers
    (r"I'll remember: .* I won't remind you by myself, .*", "Noted, no reminder"),
    (r"I'll remember: .*", "Noted"),
    (r"I know that already\.", "I know"),
    (r"Forgotten: .*", "Forgotten"),
    (r"That was forgotten already\.", "Already forgotten"),
    (r"I don't keep passwords, .*", "Not kept: no passwords"),
    (r"That I don't keep: .*", "I do what you ask"),
    (r"Remembering is switched off in Settings\.", "Memory is off"),
    (r"Nothing yet\. .*", "Nothing yet"),
    (r"Nothing new\. .*", "Nothing new"),
    (r"I'm looking for the cause\. .*", "Repairing"),
    (r"A repair is ready\. .*", "Repair ready"),
    (r"This copy did not come from GitHub, so I can't repair it\.", "Can't repair this copy"),
    (r"I couldn't ask Haiku just now\. .*", "Try again later"),
    (r"You told me:\n(.*?)\nI learned by myself:\n(.*)", r"\1\n\2"),
    (r"(?:You told me|I learned by myself):\n(.*)", r"\1"),
    (r"I learned:\n(.*)\nIt stands in Saved, with Forget\.", r"\1"),
    # questions
    (r"I didn't catch that\. Say it once more\?", "Once more?"),
    (r"Shall I press (.+)\?", r"\1?"),
    # there is nothing to do
    (r"It is like that already\.|.+ is at the (?:top|bottom) already\.", "Already done"),
    (r"There are only (\d+ (?:desktops|tabs))\.", r"Only \1"),
    (r"This is the last desktop on that side\.|There is no desktop on that side\.", "Last desktop"),
    (r"No window of this app is minimized\.", "None minimized"),
    (r"No Finder window is open here\.", "No Finder window"),
    (r"(.+) is not running\.", r"\1 isn't open"),
    (r".+ is as it was before\.", "Undone"),
    (r"This display's brightness cannot be changed from here\.", "Can't change it"),
    (r"macOS does not let me switch Bluetooth\. .*", "Switch it here"),
    (r"That would close blackbird itself\. .*", "Say “exit”"),
    (r"I looked at \d+ places in the film and did not find that\.", "Not found"),
    (r"I did not .*", "Didn't work"),
    (r"(?:It's|It is|That's) ((?:(?![.!?]\s).)+)\.", r"\1"),  # (last: what comes before says more about some of these)
    # what only you can put right: the window has the button or tells more
    (r"I can't click or type yet, .*", "Not allowed yet: press Fix"),
    (r"I can do that while I listen: .*", "Turn listening on first"),
    (r"Claude(?: Code)? is signed out.*", "Signed out"),
    (r"Claude cannot be reached: .*", "No internet"),
    (r"Claude's limit is reached until (.+)\.", r"Limit until \1"),
    (r"Claude's limit is reached\.", "Limit reached"),
    (r"Claude is not answering: it is too busy.*", "Claude is busy"),
    (r"Claude is not answering.*", "Claude isn't answering"),
    (r"Not done either, say it again .*", "Say it again later"),
    (r"(?:the )?microphone sends only silence.*", "The microphone is silent"),
    (r"(?:the )?microphone problem: .*|could not listen again.*|listening stopped for good.*", "Check the microphone"),
)]
_WRONG: list[tuple[re.Pattern[str], str]] = [(re.compile(form, re.S), short) for form, short in (  # why something did not work
    (r"could not find (?:the )?(['\"])(.{1,24})\1.*", r"No “\2” here"),
    (r"(['\"])(.{1,24})\1 is no longer on screen.*|(['\"]).+\3 is no longer on screen.*", "It's gone"),
    (r"(['\"]?)([^“].{0,23})\1 is greyed out.*", r"“\2” is greyed out"),
    (r"(?:nothing was clicked: .+ is covered by|nothing was typed: this came up:) .*", "Something is in the way"),
    (r"no tab here is called .*", "No such tab"),
    (r"there is no app called (['\"])(.{1,24})\1.*", r"No app “\2”"),
    (r"there is no app or known site called (['\"])(.{1,24})\1.*", r"Can't find “\2”"),
    (r".+ did not get the keyboard, .*|the keyboard is in no .*|that is in no text field here", "Click the text first"),
    (r"this Blender was opened (?:before|without) .*", "Quit Blender, ask again"),
    (r"no window (?:is )?in front", "No window here"),
    (r"no answer for .*|its session ended", "No answer"),
    (r"(?:Haiku|Sonnet|Opus) error: .*(?:overloaded|busy|\b5[02]\d\b).*", "Claude is busy"),
    (r"(?:Haiku|Sonnet|Opus) (?:error: |stopped unexpectedly).*", "Ask again"),
    (r"Paused, .*", "Paused: say “go on”"),
    (r"you went to another app, .*", "Stopped: you switched apps"),
)]
_WRAPPED = re.compile(r"(?:Your|The|This) (?:(?!is\b|are\b)[\w'’-]+ ){1,4}(?:is|are) ([^,;:.?!]{1,40})[.!]?")


def _capital(said: str) -> str:
    return said if re.match(r"\S+@\S|\w+\.\w", said) else said[:1].upper() + said[1:]  # (an address stays as it is written)


def brief(text: str | None, wrong: bool = False, asked: bool = False) -> str:
    """What blackbird says, as short as a greeting: "It's 4:10 PM." is "4:10 PM". wrong: why something did not work; when that has no short form,
    only that (the window keeps the reason). asked: you know what it is about ("Your name is Nora."), unlike "The download is done."."""
    said = (text or "").strip()
    found = next((m.expand(short) for forms in ((_BRIEF, _WRONG) if wrong else (_BRIEF,)) for form, short in forms if (m := form.fullmatch(said))), None)
    if found is not None:
        said = found
    elif asked and (m := _WRAPPED.fullmatch(said)):
        said = m.group(1)
    elif wrong and len(said.split()) > 7:  # the first clause of it, or nothing but that
        said = re.split(r", (?:so|and|because|but)\b|[:;] |[.!?] ", said)[0]
        said = said if len(said.split()) <= 7 else "Didn't work"
    if "\n" not in said and not re.search(r"[.!?…]\s+\S", said) and not re.search(r"(?:\.\w|\b[A-Za-z])\.$", said):  # one sentence needs no full stop ("5 p.m." and "…" stay)
        said = said.rstrip(".")
    return _capital(said)


# What Claude replies, on the screen: SYSTEM asks for one to three words, and after a piece of work it still wrote 9 to 27 (2026-12-29:
# "the message showing should be minimum"). So it is cut here, whatever comes. The window keeps all of it.
_FEW, _WHY = 5, 8
_WANTS_WORDS = re.compile(r"\b(?:jokes?|story|poem|haiku|song|riddle|translat\w+|read (?:it|this|that|me|out|aloud)|read\b.*\b(?:to me|aloud|out loud)|say\b.*\bin \w+|in (?:spanish|french|german|hindi|"
                          r"italian|english)|spell|quote|lists?|summar\w+|recipe|in (?:detail|full)|details?|tell me more|longer|word for word)\b", re.I)
_OPEN_QUESTION = re.compile(r"(?:.*\band )?(?:what|which|who|whom|whose|where|when|how|why)\b|.*\bor\b", re.I)
_SMALL = re.compile(r"\b(?:the|a|an|this|that|your|my|please|now|again|then|open|current|existing)\s+", re.I)
_PAUSE = re.compile(r"\s*(?:[,;:(–—]|\s-\s)\s*|\s+(?=(?:and|or|but|because|which|so|while|since|when|as|if|unless|with|to|in|on|for|from|by|at|until|before|after|of|than)\b)")
_SENTENCE = re.compile(r"(?<=[a-z0-9)\"”][.!?])(?<!\bDr\.)(?<!\bMr\.)(?<!\bMs\.)(?<!\bMrs\.)(?<!\bSt\.)(?<!\bNo\.)(?<!\bvs\.)\s+(?=[A-Z\"“])")


def _cut(text: str, most: int) -> str:
    """The first sentence of it, at most so many words, ending where one would pause; "…" when that leaves something out."""
    if len(text.split()) <= most:
        return text
    first = _SENTENCE.split(text)[0]
    if 2 <= len(first.split()) <= most:
        return first
    heads = [first[:m.start()] for m in _PAUSE.finditer(first) if 2 <= len(first[:m.start()].split()) <= most]
    return (heads[-1] if heads else " ".join(first.split()[:most]).rstrip(",;:")) + "…"


def question_in(reply: str) -> str:
    """The last question of a reply, without what stands around it."""
    found = re.findall(r"[^.!?\n]*(?:[.!?](?=\w)[^.!?\n]*)*\?", reply)
    return re.sub(r"^(?:(?:so|and|but|okay|ok|sorry|sure|great|also|or)[,\s]+)+", "", found[-1].strip(), flags=re.I) if found else ""


_GRAVE = re.compile(r"\b(?:delet|eras|remov|discard|empt(?:y|ies)|throw|trash|send|sent|post|publish|buy|pay|order|purchas|transfer|overwrit|replac)\w*", re.I)


def _ask(reply: str) -> str:
    """ "The To field now has nora@… Should I use that, and what should the subject and message say?" is "Subject and message?".
    What your yes is about stays: "This is not saved. Close it?" is "Not saved. Close it?", and "Delete the files and empty the Trash?" says both."""
    asks = question_in(reply)
    before = re.sub(r"^(?:this|that|it|the \w+)(?: is|['’]s)? ", "", reply.partition(asks)[0].strip(), flags=re.I).rstrip(".!: ")
    if 0 < len(before.split()) <= 2 and len(asks.split()) <= 3:
        return f"{_capital(before)}. {_capital(asks)}"
    if m := re.search(r":\s+([^:]+\bor\b[^:]+|\S+(?: \S+){0,3})\?$", asks):  # "Which one do you mean: Nora Berg or Nora Lind?"
        asks = m.group(1) + "?"
    if len(asks.split()) > 4:
        asks = asks.rstrip("?").strip()
        if len(asks.split()) > _FEW and (m := re.search(r"([\w@.'’-]+) or (?:(?:in|to|with|for|from|the|a) )*([\w@.'’-]+(?: [\w@.'’-]+)?)$", asks)):  # "... open the page in Safari or in Chrome?"
            asks = f"{m.group(1)} or {m.group(2)}"
        elif m := re.fullmatch(r"(?:.*\band )?what (?:should|shall|would you like|do you want) (.+?) (?:to )?(?:say|be|read|contain)", asks, re.I):
            asks = m.group(1)
        elif m := re.fullmatch(r"(?:.*, )?(?:should|shall|can|may) i (?:also |now |just )?(.+)|(?:.*, )?(?:(?:do|did|would) you (?:want|like|mean)|want|like)(?: me)?(?: to)? (.+)|(?:.*, )?is it (?:ok|okay|fine) (?:if i|to) (.+)", asks, re.I):
            asks = next(g for g in m.groups() if g)
        if len(asks.split()) > _FEW:
            asks = re.split(r"\s*[,;:(–—]\s*", asks)[0] or asks
        asks = _SMALL.sub("", asks) if len(asks.split()) > 3 else re.sub(r"^(?:the|a|an) ", "", asks, flags=re.I)
        short = _cut(asks, _FEW).rstrip("….")
        if len(_GRAVE.findall(asks)) > len(_GRAVE.findall(short)):  # what is left out would delete or send something too
            short = _cut(asks, _WHY)
        asks = short + "?"
    return _capital(asks)


def least(reply: str | None, request: str = "", ok: bool = True, did: bool = False) -> str:
    """What of a reply is shown on the screen: as few words as carry it. All of it only when its words were asked for (a joke, a translation)."""
    said = brief(reply, asked=True)
    if len(said.split()) <= 4 and "\n" not in said and ": " not in said or _WANTS_WORDS.search(request):
        return said
    if question_in(said) and S["asks_you"](said):
        return _ask(said)
    if m := re.search(r"\b(?:can['’]?t|cannot|could(?:n['’]?t| not)|won['’]?t|(?:is|was|are|were)(?:n['’]?t| not) able to|there(?:['’]s| is| are) no|no such|failed to)\b[^.!?;:,\n]*", said, re.I) if did or not ok else None:
        what = re.sub(r"^there(?:['’]s| is| are) ", "", m.group(0), flags=re.I)
        what = _SMALL.sub("", what) if len(what.split()) > _FEW else what
        return _cut(_capital(what), _FEW)
    if not ok:
        return "Didn't work"
    if re.match(r"\W*(?:why|how come)\b", request, re.I) and (m := re.search(r"\bbecause (?!of\b)(.+)", said, re.S)):
        said = m.group(1)[:1].upper() + m.group(1)[1:]
    wants = S["_QUESTION"].match(S["bare_command"](request)) or S["_ASKS_TOO"].search(request)  # ("open the mail and tell me what he wants")
    return _cut(" ".join(said.split()), _FEW if did and not wants else _WHY)


# ---------------------------------------------------------------- the small bar


class Card:
    """One thing to read in the bar."""

    def __init__(self, text: str, lamp: str = "", buttons: list[str] | None = None, until: float = 0.0, matters: bool = False) -> None:
        self.text, self.lamp, self.buttons, self.until = text, lamp, buttons or [], until
        self.matters = matters         # you have to see it: a question, an answer, what went wrong
        self.full = text               # before it was made short
        self.queued: list[Any] = []    # what was waiting for its turn when it came up
        self.saying = -1e9             # until then a request is of the sentence you were in the middle of when it came up
        self.since = time.monotonic()


class Loudness:
    """How loud you are just now, from 0 (nobody speaks) to 1, by what is quiet and what is loud on this microphone. Measured on
    30 recordings: pauses -43 to -38 dB, speech -30 to -18; as the root it had been 0.3 in a pause and 0.8 in a word."""

    def __init__(self) -> None:
        self.quiet, self.loud, self.at = -42.0, -22.0, time.monotonic()

    def __call__(self, rms: float, seconds: float | None = None) -> float:
        now = time.monotonic()
        seconds, self.at = min(0.25, now - self.at) if seconds is None else seconds, now
        if rms < 1e-5:  # not a quiet room but no sound at all, as while the microphone starts: nothing to learn from
            return 0.0
        db = max(-60.0, 20 * math.log10(rms))
        quick = 1 - math.exp(-seconds / 0.15)
        self.quiet += (db - self.quiet) * quick if db < self.quiet else min(db - self.quiet, 2.0 * seconds)  # (a fan becomes quiet after a while)
        self.loud += (db - self.loud) * quick if db > self.loud else -2.0 * seconds
        self.loud = max(self.loud, self.quiet + 16)
        return round(min(1.0, max(0.0, (db - self.quiet - 4) / (self.loud - self.quiet - 4))), 3)


class Bar:
    """What blackbird has to say, so that its window need not be there while you work: a word or two next to the animation, in
    its color and with no box. With
    "Show my words in a small bar" switched on it is one line under the menu bar instead (blackbird-bar), with every step; clicks go through that while
    blackbird works, and otherwise open the window."""

    SOURCE = HERE / "blackbird-bar.swift"
    DOING = {"look": "Looks at the window", "screenshot": "Takes a picture of the screen"}

    def __init__(self, bridge: "Bridge") -> None:
        self.bridge, self.proc, self.pid = bridge, None, 0
        self.lock, self.wake = threading.Lock(), threading.Event()
        self.sent: dict[str, Any] = {"shown": False, "glow": ""}
        self.tries = 0.0                          # until then the animation is there because you are choosing how it looks
        self.demo = False                         # ... how strongly it moves with your voice: with a pretended one
        self.moved = 0.0                          # how loud it was when the animation was last told
        self.under: bool | None = None            # is it dark where the animation floats? (None: as the Mac's own look)
        self.asked_eyes: Any = None
        self.loudness = Loudness()
        self.hearing = ""                         # your words so far
        self.talking = False                      # you are in the middle of a sentence
        self.began = 0.0                          # when you began to say the last one
        self.work: tuple[str, str] | None = None  # what is being done, and by whom
        self.worked = self.listened = 0.0
        self.waits = False                        # nothing has been done about it yet
        self.trouble = ""
        self.cards: list[Card] = []               # what there is to read, the newest last

    @property
    def card(self) -> tuple[str, str, list[str], float]:
        """All there is to read just now, as one: text, lamp, buttons, until when. A question comes last, next to its buttons."""
        there = [c for c in self.cards if c.until > time.monotonic()]
        if not there:
            return "", "", [], 0.0
        asks = next((c for c in there if c.buttons), None)
        room = max(30, (150 - len(asks.text)) // (len(there) - 1)) if asks and len(there) > 1 else 600  # (the bar has four lines: all of the question has to be there)
        texts = [c.text if c is asks or len(c.text) <= room else c.text[:room].rpartition(" ")[0] + " …" for c in sorted(there, key=lambda c: bool(c.buttons))]
        return (" · " if self.bridge.settings["bar"] else "\n").join(texts), there[-1].lamp, next((c.buttons for c in there if c.buttons), []), max(c.until for c in there)

    @card.setter
    def card(self, what: tuple[str, str, list[str], float]) -> None:
        self.cards = [Card(*what)] if what[0] else []

    def clear(self) -> None:
        """You have read it, or want none of it."""
        self.cards = []
        self.wake.set()

    def start(self) -> bool:
        choice = os.environ.get("BLACKBIRD_BAR", "")  # off, or another program (the tests)
        if choice.lower() in {"0", "off", "no"} or S["DRY"] and not choice:
            return False
        binary = Path(choice) if choice else S["swift_binary"](self.SOURCE, self.SOURCE.with_suffix(""))
        if binary is None:
            return False
        try:
            self.proc = subprocess.Popen([str(binary)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                         text=True, bufsize=1, start_new_session=True)
        except OSError:
            return False
        self.pid = self.proc.pid
        threading.Thread(target=self._pressed, daemon=True).start()
        threading.Thread(target=self._draw, daemon=True).start()
        return True

    def works(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def tell(self, **what: Any) -> None:
        with self.lock:
            try:
                self.proc.stdin.write(json.dumps(what, ensure_ascii=False) + "\n")
                self.proc.stdin.flush()
            except (OSError, ValueError, AttributeError):
                pass

    def _pressed(self) -> None:
        for line in self.proc.stdout:
            try:
                said = json.loads(line)
                name = said.get("press")
            except (ValueError, AttributeError):
                continue
            if "at" in said:
                self._floats(said["at"])
            if name:
                self.bridge.ask(name)
            elif name == "":
                self.bridge.emit("show", keys=True)
                self.clear()

    # the animation

    def _floats(self, at: list[int]) -> None:
        """It is there now (or, with nothing, gone): the screen watcher says how light it is underneath."""
        eyes = S.get("EYES")
        if eyes is None:
            return
        if eyes is not self.asked_eyes:
            self.asked_eyes = eyes
            eyes.listeners.append(self._ground)
        eyes.tell(" ".join(["ground", *(str(int(n)) for n in at)]))

    def _ground(self, event: dict[str, Any]) -> None:
        if event.get("e") == "ground":
            light = float(event.get("light") or 0)
            now = light < 0.5 if self.under is None or abs(light - 0.5) > 0.06 else self.under  # (not back and forth over something grey)
            if now != self.under:
                self.under = now
                self.wake.set()

    def glow(self) -> dict[str, Any]:
        """While you talk and blackbird works, when its window is not there. This is all there is on the screen, unless you want the bar."""
        chosen, live, voice, state = self.bridge.settings, self.bridge.live, self.bridge.voice, ""
        if tries := time.monotonic() < self.tries:
            state = "listen" if self.demo else "work"
        elif chosen["glow"] and not PANEL_STATE():
            state = "work" if live is not None and live.busy() or voice and voice.speaking else "listen" if voice and voice.listening else ""
        if not state:
            return {"glow": ""}
        return {"glow": state, "dark": self.under, "demo": tries and self.demo, **{name[5:]: chosen[name] for name in CHOICES}}

    def show(self, text: str, lamp: str = "", seconds: float = 0.0, buttons: list[str] | None = None, matters: bool = False) -> None:
        """Something to read, for as long as that takes. matters: also when nothing else of blackbird is on the screen, and no
        remark takes its place before its time is over. What came up before it and still has to be read stays with it, each for its
        own time: a question that waits, and one or two others."""
        now, full, text = time.monotonic(), text, brief(text, wrong=lamp == "bad")
        there = [c for c in self.cards if c.matters and c.until > now]
        if there and not matters:
            return
        there = [c for c in there if c.text != text and not (buttons and c.buttons)]
        asks, others = [c for c in there if c.buttons], [c for c in there if not c.buttons]
        others = others[len(asks) - 2:]
        long = len(" · ".join([c.text for c in others] + [text]))
        card = Card(text, lamp, buttons, now + (seconds or min(14.0, max(2.5, 1.0 + long / 14))), matters)
        card.full = full
        card.queued = [job[0] for job in list(getattr(self.bridge.live, "waiting", ()))]
        card.saying = now + 5 if self.talking else -1e9
        self.cards = [*asks, *others, card]
        self.wake.set()

    def _goes_on(self, card: Card, text: str, further: bool) -> bool:
        """Is this request you going on after the card? Not the next part of the same paragraph (further), nor what was waiting or half
        said before the card came up, nor what you go on telling while blackbird draws along."""
        from localdive.voice.commands import yes_or_no

        job = getattr(self.bridge.live, "job", None)
        for n, waited in enumerate(card.queued):
            if waited == text or waited is job:  # (dictated text is another text by now)
                del card.queued[:n + 1]
                return False
        said = time.monotonic() - (time.time() - getattr(job, "since", time.time()))  # (what is typed along: when you began to say it)
        if (further and self.began < card.since or said < card.saying) and yes_or_no(text) is None:  # (a sentence begun after it is your answer)
            return False
        return not text.startswith(S["PIECE"])

    def take(self, kind: str, what: dict[str, Any]) -> None:
        """The same events as the window gets."""
        turn = what.get("turn")
        if kind == "level":
            voice = what["voice"] if "voice" in what else self.loudness(what["value"])
            # (also while it works: you go on talking then. Not while it speaks: that would be its own voice)
            shows = self.sent.get("lamp") == "listening" and self.sent["shown"]
            if (shows or self.sent["glow"] and not getattr(self.bridge.voice, "speaking", False)) and (shows or voice or self.moved):  # (silence is told once, not twenty times a second)
                self.moved = voice
                self.tell(level=round(min(1.0, what["value"] ** 0.5 * 3.2), 3), voice=voice)
            return
        if kind == "hearing":
            was, now, self.hearing, self.talking = self.talking, time.monotonic(), what["text"], bool(what["text"])
            if self.talking and not was:
                self.began = now
            for card in self.cards:
                if was and now < card.saying:  # still the same sentence; at its end its request comes at once, or not at all
                    card.saying = now + (5 if self.talking else 0.5)
        elif kind == "begin":
            self.hearing, self.trouble = "", ""
            if further := what["text"] in (parts := getattr(self.bridge.live, "parts", ())):
                parts.remove(what["text"])
            if not S["greets"](what["text"]):  # (a question that waits still does)
                self.cards = [c for c in self.cards if c.matters and not self._goes_on(c, what["text"], further)]
            self.work, self.worked, self.waits = (what["text"], "instant"), time.monotonic(), True
            if self.sent["shown"] and not self.sent.get("through"):
                self.sent["through"] = True
                self.tell(through=True)  # before the first click
        elif kind == "step" and turn:
            self.waits = False
            doing, tool = what.get("text", ""), what.get("tool")
            doing = self.DOING.get(tool) or (f"Builds in Blender ({doing})" if tool == "blender" else "Done" if doing == "that was all" else doing)
            doing = " ".join(doing.split())
            doing = doing if len(doing) < 110 else doing[:108] + "…"
            self.work = (("Opus: " if what.get("who") == "Opus" else "") + doing[:1].upper() + doing[1:], what.get("who") or "instant")
        elif kind == "says" and turn:
            self.work, self.waits = (what["text"], what.get("who") or ("Opus" if "Opus" in what["text"][:6] else "Haiku")), False
        elif kind == "screen" and turn:
            self.work = ("Reads the screen", (self.work or ("", "Haiku"))[1])
        elif kind == "stopped" and not turn:  # you said stop, or no
            self.clear()
        elif kind == "error":
            self.trouble = what["text"]
            if not turn:
                self.show(what["text"], "bad", matters=True)
        elif kind == "note" and not turn or kind == "problem":
            if what["text"] in _HEARS:  # it works again
                self.cards = [c for c in self.cards if not _DEAF.match(c.full)]
            self.show(what["text"], "bad" if kind == "problem" else "", matters=kind == "problem")
        elif kind == "end":
            others = list(self.bridge.open.values())  # (a quick one was done while Haiku works on another)
            self.work, reply = (others[-1]["text"], "Haiku") if others else None, what.get("short") or what["reply"] or self.trouble or what.get("why")
            if what["stopped"]:
                self.clear()  # nor is anything from before still to be read
                self.show("Stopped", "", 1.2)
            elif what.get("hello") and what["reply"]:
                self.show(what["reply"], "", 1.6, matters=True)
            elif S["asks_you"](what["reply"]):
                self.show(reply, what["who"], 25.0, None if _OPEN_QUESTION.match(question_in(what["reply"])) else ["Yes", "No"], matters=True)
            elif reply or not what["ok"]:
                self.show(reply or "Didn't work", "good" if what["ok"] else "bad", matters=what.get("matters", True))
            else:
                self.show(f"Done in {what['seconds']:.1f} s", "good", 1.3)
        elif kind != "state":
            return
        self.wake.set()

    def face(self) -> dict[str, Any]:
        """What the bar looks like now: nothing at all while you talk and blackbird works, unless you want to see that."""
        now, live, voice = time.monotonic(), self.bridge.live, self.bridge.voice
        if not self.bridge.quiet() or PANEL_STATE():
            return {"shown": False}
        if self.work and now - self.worked > 1 and live is not None and not live.busy():
            self.work = None
        if not (voice and voice.listening):
            self.hearing, self.listened = "", 0.0
        elif not self.listened:
            self.listened = now
        for card in self.cards:
            if card.until > now and voice and voice.speaking:
                card.until = max(card.until, now + 1.0)
        text, lamp, buttons, until = self.card
        if not self.bridge.settings["bar"]:
            shows = until > now and any(c.matters for c in self.cards) and self.bridge.settings["answers"]
            chosen = self.bridge.settings
            return self._look(text, lamp, buttons, through=self.work is not None) | {"plain": True, "alone": not chosen["glow"], "dark": self.under,
                "color": chosen["glow_color"], "spot": chosen["glow_spot"]} if shows else {"shown": False}
        if self.hearing:
            return self._look(self.hearing if len(self.hearing) < 170 else "…" + self.hearing[-168:].partition(" ")[2], "listening", soft=True)
        if self.work:
            thinks = self.waits and now - self.worked > 0.3 and self.bridge.haiku is not None  # no instant step: a model is at it
            who = self.bridge.haiku.now.NAME if thinks else self.work[1]
            return self._look(self.work[0], "Haiku" if who == "Sonnet" else who)  # (one lamp for both)
        if until > now:
            return self._look(text, lamp, buttons, through=False)
        if self.listened:
            ready = voice.ears or voice.listener
            return self._look("The microphone is starting" if not ready else "Listening" if now - self.listened < 2 else "", "listening", through=False)
        return {"shown": False}

    @staticmethod
    def _look(text: str, lamp: str, buttons: list[str] | None = None, soft: bool = False, through: bool = True) -> dict[str, Any]:
        text = "\n".join(" ".join(line.split()) for line in text.splitlines())[:600]
        return {"text": text, "lamp": lamp, "soft": soft, "buttons": buttons or [], "through": through, "shown": True, "plain": False}

    def draw(self) -> None:
        face = self.face() | self.glow()
        if news := {k: v for k, v in face.items() if self.sent.get(k) != v}:
            self.sent.update(news)
            self.tell(**news)

    def _draw(self) -> None:
        while self.works():
            until = self.card[3] - time.monotonic()
            self.wake.wait(min(until, 0.25) if until > 0 else 0.25 if self.sent["shown"] or self.sent["glow"] else 1.0)
            self.wake.clear()
            time.sleep(0.012)  # what comes together is drawn once
            try:
                with S["swept"]():
                    self.draw()
            except Exception:
                time.sleep(0.2)


def PANEL_STATE() -> dict[str, Any]:
    return S["PANEL"].state()


# ---------------------------------------------------------------- blackbird.py --app


class Bridge:
    """Both directions between blackbird and its panel."""

    missed = 0  # how often in a row it could not draw along what you were telling
    updates: Any = None  # looks for newer versions
    checked: dict[str, Any] = {}  # what holds blackbird back on this Mac (blackbird-check.py)
    getting = got = ""  # the speech models are on their way, and how that went

    book: Any = None  # what it repairs in itself (blackbird-repair.py)

    def __init__(self) -> None:
        self.lock = threading.Lock()
        out = os.dup(1)
        os.dup2(2, 1)  # whatever else prints, in any library, does not get between the lines of JSON
        self.pipe = os.fdopen(out, "w", encoding="utf-8")
        self.shown = False       # was the panel there when you pressed the talk key?
        self.turns = threading.local()
        self.open: dict[int, dict[str, Any]] = {}  # requests under way
        self.count = 0
        self.past = History(S["LIVE_DIR"] / "history.jsonl")
        self.settings = settings()
        self.noticed = NOTICE.Noticed(S["LIVE_DIR"] / "noticed.json", S["asks_you"], lambda text: text.startswith(S["PIECE"]))
        self.noticed.look_back(self.past.all())
        self.place: dict[str, str] = {}  # where you were after the last request
        S["BEFORE"], S["RECALL"] = self.before, self.recall
        self.notes = MEMORY.Notes(S["LIVE_DIR"] / "notes.json")
        self.notes.sites = S["SITES"]
        self.learned = self.notes.also = LEARN.make(S["LIVE_DIR"] / "learned.json", MEMORY)
        self.learning = threading.Lock()
        self.shown_notes = self.everything_known()
        self.news: list[list[Any]] = []  # what this conversation does not know of them yet: [the line, how many requests it still goes along with]
        self.asked = False       # was the last thing it said a question?
        S["NOTES"] = self
        threading.Thread(target=self.past.make_search, args=(S["PIECE"],), daemon=True).start()
        self.meant = ""          # what you asked for once more with a click: no sign that it went wrong
        self.live: Any = None
        self.updates = UPDATE.Updates(tell=self.tell_update)
        self.book, self.mending = REPAIR.Book(S["LIVE_DIR"] / "repair"), None  # what it repairs in itself, and the round that is under way
        self.shown_repair: dict[str, Any] = {}
        self.voice: Any = None
        self.haiku: Any = None
        self.asked_for = ("", 0)  # the text being written, for the preview
        self.preview_wake = threading.Event()
        self.bar = Bar(self)
        self.bar.start()
        sys.stdout = _Stray(self)

    def emit(self, kind: str, **what: Any) -> None:
        line = json.dumps({"kind": kind, **what}, ensure_ascii=False)
        with self.lock:
            try:
                self.pipe.write(line + "\n")
                self.pipe.flush()
            except (OSError, ValueError):
                pass  # the app has gone: its end of our input closes too
        self.bar.take(kind, what)

    # the window or the bar

    def quiet(self) -> bool:
        """Does the window stay closed while you talk and blackbird works?"""
        return not self.settings["popup"] and self.bar.works()

    def needs_window(self) -> bool:
        """Something only the window can put right: a permission."""
        return not S["DRY"] and not S["may_control"]()

    def talk(self, down: bool) -> None:
        """The talk key (fn tapped twice): listen, or stop listening. The window has its own (see toggle)."""
        voice, shown = self.voice, bool(PANEL_STATE())
        if not self.quiet() or not self.settings["voice"] or self.needs_window():
            if down and not shown:
                self.emit("show", keys=True)
            self.do({"do": "key", "down": down, "shown": shown})
            return
        self.shown = True  # (a press while listening stops it, window or not)
        (voice.key_down if down else voice.key_up)()
        self.bar.wake.set()

    def toggle(self) -> None:
        """The window's key (right Shift tapped twice): the window comes, to write in, or goes. Listening stays as it is. (A third
        tap of fn would not do: two of them turn listening on and off.)"""
        self.emit("hide") if PANEL_STATE() else self.emit("show", keys=True)

    def step_aside(self) -> None:
        """blackbird is about to work on the screen: its window goes, the bar goes on."""
        if self.quiet() and PANEL_STATE() and not self.needs_window():
            self.emit("hide")
            S["PANEL"]._wait(lambda now: not now, 0.2)

    # requests

    def follow(self, live: Any) -> None:
        """Each request of Live is shown here. Its "stop" takes away what there is to read, also when nothing runs."""
        self.live, live.on_begin, live.on_end = live, self.begin, self.end
        end_all = live.stop

        def stop(quiet: bool = False) -> None:
            live.parts.clear()  # (what was still to come will not)
            if not quiet:
                self.bar.clear()
            end_all(quiet)
        live.stop = stop

    def begin(self, text: str, spoken: bool = False) -> None:
        self.count += 1
        self.turns.id = self.count
        self.open[self.count] = {"t": time.time(), "text": text, "t0": time.monotonic(), "steps": [], "who": "instant", "ok": True}
        if text == self.meant:
            self.open[self.count]["meant"], self.meant = True, ""
        self.emit("begin", id=self.count, text=text, spoken=spoken)

    def end(self, reply: str | None) -> None:
        turn = getattr(self.turns, "id", None)
        self.turns.id = None
        record = self.open.pop(turn, None)
        if record is None:
            return
        seconds, asks, failed = round(time.monotonic() - record.pop("t0"), 2), S["asks_you"](reply), record.pop("failed", "")
        along, clean = record["text"].startswith(S["PIECE"]), record["ok"]
        self.asked = asks
        record["ok"] = ok = clean and (asks or not failed)  # (a question is no failure)
        self.missed = self.missed + (not ok) if along and (not ok or set(record["steps"]) <= {"that was all"}) else 0
        did = ["act"] if set(record.pop("tools", ())) - {"look", "screenshot", "recall", "remember"} else []
        # an answer, not "I opened it": that you see for yourself. Nor a word about what is drawn along while you talk
        # (one piece that could not be drawn is put right by the next; two in a row are not)
        matters = not ok and not (along and clean and self.missed < 2) or asks or bool(record.get("answer")) or not along \
            and S["worth_saying"](reply or "", record["text"], {"steps": did, "ok": ok})
        record.update(seconds=seconds, reply=reply or record.pop("answer", "") or "")
        record.pop("answer", None)
        meant, why = record.pop("meant", False), reason(record.pop("why", "") or failed)
        if not ok and why and not record.get("away"):
            record["why"] = why  # (what is repaired by itself has to know it)
        hello = bool(S["greets"](record["text"])) and not record["steps"]
        if hello or not self.settings["memory"]:  # (a greeting is nothing to come back to)
            record["off"] = True
        short = least(record["reply"], record["text"], ok, bool(did))
        self.shorts = {record["reply"]: short}  # (what is said aloud is the same)
        self.emit("end", id=turn, t=record["t"], reply=brief(record["reply"], asked=True), short=short, seconds=seconds, ok=record["ok"], who=record["who"], hello=hello,
                  stopped=record.get("stopped", False), matters=matters, why=reason(failed) if not ok else "")
        try:
            self.past.add(record)
            if self.settings["better"] and not hello:
                for t, sign in self.noticed.after(record | {"meant": meant}).items():
                    self.emit("noticed", t=t, sign=sign)
                    if sign in ("corrected", "failed"):
                        self.unlearn(t)
            self.show_notes()
        except OSError:
            pass
        if self.settings["memory"] and not S["DRY"] and not hello:
            threading.Thread(target=self.note_place, args=(turn, record["t"]), daemon=True).start()

    def note_place(self, turn: int, t: float) -> None:
        """Where you are after a request, for "open that page again" tomorrow: a moment later, when the page has its title. Nothing waits for it."""
        time.sleep(1.2)
        if self.count != turn or self.live is not None and self.live.current is not None:
            return  # the next one is at work already: it will tell
        try:
            place = S["MAC"].place_now()
            if place and place != self.place:
                self.place = place
                self.past.where(t, place)
        except Exception:
            pass  # (a window that has just gone)

    def before(self) -> str:
        """What a new conversation is told first."""
        if not self.settings["memory"]:
            return ""
        return self.notes.tell() + self.learned.tell() + MEMORY.left_off(self.past.going_on(), time.time(), S["PIECE"])

    # what you told it to remember

    def command(self, clause: str) -> tuple[str, Any] | None:
        """ "Remember that …", "forget …", "what do you know about me?": (what it is called, what does it and says so). Everything less plain is Claude's."""
        what, which = self.notes.meant(clause, time.time())
        if not what:
            return None
        if not self.settings["memory"]:
            return "remember", lambda: "Remembering is switched off in Settings."
        if what == "tell":
            return "what I know about you", self.notes.answer
        if what == "learned":
            return "what I learned", lambda: self.learned.answer() or "Nothing yet. I look once a day, while you're away. Say “learn now” and I do it at once."
        if what == "learn":
            return "learn from what you said", self.learn_now
        if what == "repair":
            return "repair what went wrong", self.repair_now
        if what == "drop":
            return f"forget “{which['text']}”", lambda: self.unnote(which["t"])

        def keep() -> str:
            place = None
            if MEMORY._OF_HERE.search(which):  # "this is my usual playlist"
                place = MEMORY.clean_place(S["MAC"].place_now())
                if not place.get("url") and not place.get("file"):
                    raise LookupError("nothing in front to come back to")
            told = self.notes.keep(which, time.time(), place)
            if told.startswith("I'll remember"):
                self.news.append([f"They have just told you to remember: “{which}”" + (f" (in front: {MEMORY._place(place)})" if place else "") + ". It is no yes to buying, sending or deleting", 3])
            self.show_notes()
            return told
        return f"remember “{which}”", keep

    def concerns(self, clause: str) -> bool:
        return self.settings["memory"] and self.notes.concerns(clause)

    def browser(self, address: str) -> str:
        return self.notes.browser(address) if self.settings["memory"] else ""

    # what it learns by itself

    def phrase(self, clause: str, first: bool) -> list[str]:
        """The quick commands for a short request it has seen Claude do the same way, twice or more."""
        if not self.settings["memory"]:
            return []
        app = S["_front_app"]() if first else ""
        return self.learned.phrase(clause, app, app in S["BROWSER_APPS"])

    def put_right(self, text: str) -> str:
        return self.learned.put_right(text) if self.settings["memory"] else text

    def names(self) -> list[str]:
        """The names it learned, for the speech recognition."""
        return [t["means"] for t in self.learned.things() if t["kind"] == "word"] if self.settings["memory"] else []

    def unlearn(self, t: float) -> None:
        """You said that this request went wrong: what it had learned for it goes, and does not come back."""
        text = next((e["text"] for e in reversed(self.past.all()) if e["t"] == t), "")
        if self.learned.went_wrong(t, text):
            self.show_notes()

    def nobody_needs_it(self) -> bool:
        """The Mac is plugged in, untouched for ten minutes, and nothing runs or listens."""
        import Quartz

        if self.live.busy() or getattr(self.voice, "listening", False) or Quartz.CGEventSourceSecondsSinceLastEventType(Quartz.kCGEventSourceStateCombinedSessionState, 0xFFFFFFFF) < 600:
            return False
        try:
            return "AC Power" in subprocess.run(["pmset", "-g", "ps"], capture_output=True, text=True, timeout=5).stdout
        except (OSError, subprocess.SubprocessError):
            return False

    def learn(self) -> list[dict[str, Any]] | None:
        """One round: words and phrases here, for the habits one short question to Haiku. Returns what is new; None when there was no answer."""
        with self.learning:
            now, cleared = time.time(), self.past.cleared
            asked, signs = LEARN.material(self.past.lines(), now, S["PIECE"]), dict(self.noticed.signs)
            found = []
            if self.settings["better"]:
                quick = lambda text: bool(S["plan"](text)) or any(f" {w['heard']} " in f" {' '.join(LEARN.plain(text))} " for w in found)
                known = lambda name: bool(S["find_app"](name)) or name in S["SITES"] or name in (w.lower() for w in S["_own_words"]())
                found += LEARN.misheard(asked, signs, known)
                found += LEARN.phrases(asked, signs, quick, S["asks_you"], lambda app: app.lower() in S["BROWSER_APPS"])
            text, numbers = LEARN.question(asked, signs)
            answer = S["one_answer"](LEARN.ASK, text) if len(numbers) >= 10 else "NONE"
            if cleared != self.past.cleared or not self.settings["memory"]:
                return []
            new = self.learned.add(found + LEARN.habits(answer, numbers), now, [n["text"] for n in self.notes.all()])
            self.show_notes()
            return new if answer.strip() or new else None

    def learn_now(self) -> str:
        new = self.learn()
        if new is None:
            return "I couldn't ask Haiku just now. Try again later."
        return "I learned:\n" + "\n".join(f"{LEARN.says(t).rstrip('.')}." for t in new) + "\nIt stands in Saved, with Forget." if new else "Nothing new. I have to see a thing twice, a habit three times."

    def repair_now(self) -> str:
        if not self.updates.possible():
            return "This copy did not come from GitHub, so I can't repair it."
        if self.book.read().get("ready"):
            return "A repair is ready. It waits in History, under What went wrong."
        threading.Thread(target=self.mend, daemon=True).start()
        return "I'm looking for the cause. It takes some minutes, and I'll tell you."

    def learn_by_itself(self) -> None:
        """Once a day, when nobody needs the Mac."""
        while True:
            time.sleep(120)
            last = self.learned.last_round()
            if self.settings["memory"] and time.time() - last > 20 * 3600 and any(e["t"] > last for e in self.past.all()) and self.nobody_needs_it():
                try:
                    self.learn()
                except Exception as error:  # (tomorrow again)
                    print(f"learning: {type(error).__name__}: {error}", file=sys.stderr, flush=True)
                    self.learned.add([], time.time(), [])

    def everything_known(self) -> list[dict[str, Any]]:
        """The one list: what you told it, and what it learned."""
        return sorted([{"t": n["t"], "text": n["text"], "place": (n.get("where") or {}).get("title", "")} for n in self.notes.all()]
                      + [{"t": t["t"], "text": LEARN.says(t), "place": LEARN.why(t), "learned": True} for t in self.learned.things()], key=lambda n: n["t"])

    def unnote(self, t: float) -> str:
        if gone := self.learned.drop([t]):
            if gone[0]["kind"] == "habit":
                self.news.append([f"They have just made you forget: “{gone[0]['text']}”. Do not go by it any more", 3])
            self.show_notes()
            return f"Forgotten: {LEARN.says(gone[0]).rstrip('.')}."
        gone = self.notes.drop([t])
        for note in gone:
            self.news = [n for n in self.news if note["text"].lower() not in n[0].lower()]
            self.news.append([f"They have just made you forget: “{note['text']}”. Do not go by it any more", 3])
        self.show_notes()
        return f"Forgotten: {MEMORY._sentence(gone[0]['text'])}" if gone else "That was forgotten already."

    def show_notes(self, all_of_it: bool = False) -> None:
        """The list in the window, when it has changed: by you, or by Claude for you."""
        notes, before = self.everything_known(), self.shown_notes
        self.shown_notes = notes
        there = {n["t"] for n in notes}
        for note in before:
            if note["t"] not in there and not note.get("learned"):
                self.past.forgot(note["t"])
        if all_of_it or notes != before:
            self.emit("notes", list=notes)

    def recall(self, question: str) -> str:
        """What goes along with this request: what is new in the notes, and what your history has for it, when it is about before."""
        past = self.past.past
        if not self.settings["memory"]:
            return ""
        try:
            along = "".join(f"({line}.)\n" for line, _ in self.news) + self.notes.besides(question)
            self.news = [[line, left - 1] for line, left in self.news if left > 1]
            self.notes.allow(question.removeprefix(S["PIECE"]), time.time(), answers=self.asked)
            return along + (MEMORY.with_question(past.tell(question.removeprefix(S["PIECE"]), time.time())) if past is not None else "")
        except Exception as exc:  # (a question is never to fail for this)
            print(f"  the search in the history failed: {exc}", file=sys.stderr)
            return ""

    def sum_up_days(self) -> None:
        """Each day that is over in one sentence, for "what did I do last week": one short question to Haiku a day, while nothing runs."""
        time.sleep(90)
        for _ in range(3):  # (no answer: three times, then not before the next start)
            while True:
                if not self.settings["memory"] or self.live.busy() or time.monotonic() - max(self.haiku.last_asked, 0) < 60:
                    time.sleep(60)
                    continue
                days = MEMORY.days_open(self.past.lines(), time.time(), S["PIECE"])
                if not days:
                    time.sleep(1800)
                    continue
                cleared = self.past.cleared
                found = MEMORY.sums(S["one_answer"](MEMORY.SUMS, "\n\n".join(f"{day}\n{said}" for day, said in days.items())), days)
                if cleared != self.past.cleared or not self.settings["memory"]:
                    continue
                for day, text in found.items():
                    self.past.day(day, text)
                if found:
                    self.emit("days", **self.days())
                if set(found) != set(days):
                    break
            time.sleep(1800)

    def days(self) -> dict[str, Any]:
        return {"days": dict(self.past.past.days) if self.past.past else {}}

    def line(self, text: str) -> None:
        """A line that blackbird prints."""
        if "⏹ no longer" in text:  # "stop drawing"
            self.bar.clear()
        what = getattr(text, "what", None) or meaning(text)
        if what is None:
            return
        turn = getattr(self.turns, "id", None)
        record = self.open.get(turn)
        if record is not None:
            kind = what["kind"]
            if kind == "step":
                record["steps"].append(what.get("text", ""))
                record.setdefault("tools", []).append(what.get("tool", "act"))
                if what.get("tool", "act") in ("act", "blender") and what.get("text") != "that was all":
                    self.step_aside()
            if what.get("who") not in (None, "instant"):
                record["who"] = what["who"]
            if kind == "answer":
                record["answer"] = what["text"]
            elif kind == "stopped":
                record["stopped"] = True
            elif kind in ("error", "blocked"):
                record["ok"] = False
                if what.get("away"):  # Claude cannot be had now: nothing that blackbird could learn from
                    record["away"] = True
                else:
                    record["why"] = what.get("text", "")
            elif kind == "result":  # (a later one that is good puts it right)
                why = what.get("why") or ""
                record["failed"] = "" if why.startswith(("came up: ", "Stopped: ")) else why
        if "🧹" in text:
            self.past.over()
            self.emit("renewed")
            return
        if what["kind"] in ("blocked", "signed_out"):
            self.emit("show")  # it has the button that puts this right
        if what["kind"] in ("answer", "says"):  # (as its end will show it: the window tells by that that it is the same)
            what = what | {"text": brief(what["text"], asked=True)}
        self.emit(what["kind"], turn=turn, **{k: v for k, v in what.items() if k != "kind"})

    # state

    def state(self) -> dict[str, Any]:
        live, voice = self.live, self.voice
        # (listening without "voice": the microphone is still starting, or waits for you to allow it)
        return {"listening": bool(voice and voice.listening), "speaking": bool(voice and voice.speaking),
                "busy": bool(live and live.current is not None), "waiting": len(live.waiting) if live else 0,
                "voice": bool(voice and (voice.ears or voice.listener)), "engine": voice.engine if voice else "",
                "quiet": self.quiet()}

    def watch_state(self) -> None:
        was, watched = None, None
        while True:
            now = self.state()
            if now != was:
                was = now
                self.emit("state", **now)
            with S["swept"]():
                watches = [S["watch_card"](w) for w in S["list_watches"]()]
            if watches != watched:
                watched = watches
                self.emit("watches", list=watches)
            time.sleep(0.08)

    # what you write, before you send it

    def preview(self) -> None:
        """Under the text field: what blackbird would do with this at once, and whether a model is needed."""
        while True:
            self.preview_wake.wait()
            self.preview_wake.clear()
            text, n = self.asked_for
            if not text.strip():
                continue
            try:
                lines = saved_lines(text, self.settings["saved"])
                if lines is not None:
                    self.emit("preview", n=n, steps=lines, rest=[], who="", saved=True)
                    continue
                steps, _, rest = S["split_plan"](text)
                more = " then ".join(rest)
                opens = next((s for s in reversed(steps) if s.kind in ("open", "url", "search")), None)
                if opens is not None:  # then the rest is about that, not about what is in front now
                    who = "Opus" if S["for_opus"](more, str(opens.data) if opens.kind == "open" else "") else self.haiku.haiku.NAME
                else:
                    who = self.haiku.route(more).NAME
                who = who if rest else ""
                self.emit("preview", n=n, steps=[s.label for s in steps], rest=rest, who=who, saved=False)
            except Exception:
                self.emit("preview", n=n, steps=[], rest=[text], who="Haiku", saved=False)

    # what comes from the panel

    def ask(self, text: str) -> None:
        text = text.strip()
        if not text:
            return
        if text.lower() in {"exit", "quit", "bye", "/exit"}:
            self.emit("hide")
            return
        for line in saved_lines(text, self.settings["saved"]) or [text]:
            self.live.submit(line)

    def set(self, name: str, value: Any) -> None:
        if name not in DEFAULTS or name == "saved" or (value not in CHOICES[name] if name in CHOICES else not isinstance(value, bool)):
            return
        self.settings[name] = value
        self.save()
        if name.startswith("glow"):  # so that you see what you have chosen, where it will be
            self.bar.demo = name == "glow_motion"
            self.bar.tries = time.monotonic() + (6 if self.bar.demo else 4) if self.settings["glow"] else 0.0
            self.bar.wake.set()
        if name == "smart" and hasattr(self.haiku, "think_with"):
            threading.Thread(target=lambda: (self.haiku.think_with(value), self.haiku.warm(True)), daemon=True).start()
        if name == "speak" and self.voice is not None:
            self.voice.let_speak(value)

    def save(self) -> None:
        keep(SETTINGS, json.dumps(self.settings, ensure_ascii=False, indent=1))
        self.emit("settings", **self.settings)

    def hello(self) -> None:
        """The page has loaded: everything it shows."""
        self.emit("settings", **self.settings)
        self.emit("history", list=[e | {"reply": brief(e["reply"], asked=True), "short": least(e["reply"], e.get("text", ""), e.get("ok", True), bool(e.get("steps")))} if e.get("reply") else e for e in self.noticed.on(self.past.all())])
        self.emit("days", **self.days())
        self.show_notes(all_of_it=True)
        self.emit("words", text=self.words())
        self.emit("state", **self.state())
        if self.updates and self.updates.possible():
            self.emit("update", **self.updates.state())
            threading.Thread(target=self.show_repair, args=(True,), daemon=True).start()
        if self.checked:
            self.emit("check", **self.checked)
        self.emit("watches", list=[S["watch_card"](w) for w in S["list_watches"]()])

    @staticmethod
    def words(new: str | None = None) -> str:
        """The names in words.txt, without its comments, which stay when you change the names."""
        path = HERE / "words.txt"
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except OSError:
            lines = []
        if new is not None:
            lines = [line for line in lines if line.startswith("#")] + [line.strip() for line in new.splitlines() if line.strip()]
            keep(path, "\n".join(lines) + "\n")
        return "\n".join(line for line in lines if line.strip() and not line.startswith("#"))

    def do(self, message: dict[str, Any]) -> None:
        what = message.get("do")
        live, voice = self.live, self.voice
        if what == "ask":
            self.meant = str(message.get("text", "")).strip() if message.get("again") else ""
            self.ask(str(message.get("text", "")))
        elif what == "wrong":  # you say how it was: the button next to Again
            self.noticed.mark(float(message["t"]), bool(message.get("on")))
            self.emit("noticed", t=float(message["t"]), sign="wrong" if message.get("on") else "")
        elif what == "stop":
            if live.busy() or (voice and voice.speaking):
                live.stop()
            else:
                live.submit("stop")
        elif what == "new":
            live.submit("start over")
        elif what == "key" and voice is not None:
            down = bool(message.get("down"))
            self.shown = bool(message.get("shown"))
            if self.quiet() and self.settings["voice"] and not self.shown and not self.needs_window():
                self.shown = True  # the app has just started with the talk key, and shows its window
                self.emit("hide")
            if not self.settings["voice"]:  # without the microphone the key only shows and hides the window
                if self.shown and down:
                    self.emit("hide")
                return
            (voice.key_down if down else voice.key_up)()
        elif what == "listen" and voice is not None:  # the button
            if bool(message.get("on")) != voice.listening:
                self.shown = voice.listening
                voice.key_down()
                voice.by_press = False
        elif what == "preview":
            self.asked_for = (str(message.get("text", "")), int(message.get("n", 0)))
            self.preview_wake.set()
        elif what == "hello":
            self.hello()
        elif what == "set":
            self.set(str(message.get("name")), message.get("value"))
        elif what == "saved":
            self.settings["saved"] = clean_saved(message.get("list"))
            self.save()
        elif what == "words":
            self.emit("words", text=self.words(str(message.get("text", ""))))
        elif what == "unwatch":
            S["cancel_watches"](str(message.get("id") or "all"))
        elif what == "find":  # all of the history, not only what the window shows
            text = str(message.get("text", "")).strip()
            self.emit("found", text=text, list=self.noticed.on(self.past.having(text)))
        elif what == "forget":
            self.past.clear()
            self.noticed.clear()
            self.learned.clear()
            if self.book and self.book.path.exists():
                self.book.change(tried={}, note="")  # (they are known by your words)
                (self.book.folder / "last.txt").unlink(missing_ok=True)
            self.show_notes()
            self.place = {}
            threading.Thread(target=self.forget_talk, daemon=True).start()
            self.emit("history", list=[])
            self.emit("days", days={})
        elif what == "unnote":
            self.unnote(float(message["t"]))
        elif what == "look_for_update":
            threading.Thread(target=self.updates.look, args=(True,), daemon=True).start()
        elif what == "update":
            threading.Thread(target=self.update, daemon=True).start()
        elif what in ("repair", "repair_stop", "repair_install", "repair_drop", "repair_back"):
            threading.Thread(target=self.repair, args=(what[7:], str(message.get("id") or "")), daemon=True).start()
        elif what == "check":
            threading.Thread(target=self.check, daemon=True).start()
        elif what == "fix":
            threading.Thread(target=self.fix, args=(str(message.get("what")),), daemon=True).start()
        elif what == "ask_again":  # the Fix button
            name = str(message.get("what"))
            clear_old_answer(name)
            self.emit("ask_again", what=name)

    def update(self) -> None:
        """You clicked Update. The page then has all of it started again; when the app itself is another one, it is closed and opened."""
        done = self.updates.install(lambda: not self.live.busy())
        if done and done.get("app"):
            subprocess.Popen(["/bin/sh", "-c", f'while kill -0 {os.getppid()} 2>/dev/null; do sleep 0.2; done; open "$0"', str(APP)],
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)

    # repairing itself

    def repair(self, what: str, number: str = "") -> None:
        """The buttons: "" Repair, "stop", "install", "drop" (Not now), "back" (Take back)."""
        free = lambda: not self.live.busy()
        if what == "":
            self.mend()
        elif what == "stop":
            (self.book.folder / "stop").touch()
        elif what == "drop":
            self.book.change(ready=None)
        elif what == "back":
            self.updates.take_out(number, free)
        elif ready := self.book.read().get("ready"):
            patch = self.book.folder / f"{ready['id']}.patch"
            if self.updates.put_in(patch, ready["id"], ready["what"], free) is None and self.updates.note != UPDATE.BY_HAND:
                self.book.change(ready=None)  # (it fits no more: the note says so)
        self.show_repair()

    def mend(self, by_itself: bool = False) -> None:
        """One round, in a process of its own. Returns when it is over; the window sees how it goes."""
        if self.mending is not None and self.mending.poll() is None or not self.updates.possible():
            return
        self.book.change(doing="Starting", note="")
        self.mending = subprocess.Popen([sys.executable, "-I", str(HERE / "blackbird.py"), "--repair", *(["by-itself"] if by_itself else [])],
                                        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        while self.mending.poll() is None:
            self.show_repair()
            time.sleep(0.4)
        if self.book.read().get("doing"):
            self.book.change(doing="", note="It broke off")
        self.show_repair()
        if ready := self.book.read().get("ready"):
            self.mention(f"repair {ready['id']}", "Repair ready")

    def show_repair(self, all_of_it: bool = False) -> None:
        """For the window: what is being done, what waits for your click, what is in place, and how the week went."""
        try:
            state, done = self.book.read(), [r for r in self.updates.repaired() if r["id"]]
        except UPDATE.Trouble:
            return
        lines, signs, now = self.past.lines(), dict(self.noticed.signs), time.time()
        ready = state.get("ready")
        if ready and ready["id"] in {r["id"] for r in done}:
            ready = None
            self.book.change(ready=None)
        works = self.mending is not None and self.mending.poll() is None
        faults = [] if works or ready else REPAIR.problems(LEARN.material(lines, now, S["PIECE"]), signs, LEARN, state.get("tried") or {}, now)
        shows = {"doing": state.get("doing", "") if works else "", "note": state.get("note", ""), "ready": ready and {k: ready[k] for k in ("id", "what", "tests", "requests")}, "faults": len(faults),
                 "done": [{k: r[k] for k in ("id", "what", "t")} for r in done], "week": REPAIR.week(lines, signs, now),
                 "worse": done[-1]["id"] if done and REPAIR.got_worse(lines, signs, done[-1]["t"], now) else ""}
        if all_of_it or shows != self.shown_repair:
            self.shown_repair = shows
            self.emit("repair", **shows)

    def repair_by_itself(self) -> None:
        """Once a day, when nobody needs the Mac: only if you have switched it on, and not while one waits for your click."""
        while True:
            time.sleep(300)
            try:
                state = self.book.read()
                if self.settings["repair"] and self.settings["better"] and not state.get("ready") and time.time() - float(state.get("last") or 0) > 20 * 3600 and not self.learning.locked() and self.nobody_needs_it():
                    if REPAIR.problems(LEARN.material(self.past.lines(), time.time(), S["PIECE"]), dict(self.noticed.signs), LEARN, state.get("tried") or {}, time.time()):
                        self.mend(by_itself=True)
                self.show_repair()
            except Exception as error:
                print(f"repairing: {type(error).__name__}: {error}", file=sys.stderr, flush=True)

    # what holds it back on this Mac

    def tell_update(self, **state: Any) -> None:
        self.emit("update", **state)
        if state["new"] and not state["doing"]:
            self.mention(f"update {state['new'][0]}", "Update ready")

    def mention(self, key: str, text: str) -> None:
        """Two words on the screen, once for each thing: the window that says it is mostly closed (until 2026-12-30 nobody saw that there was a newer version)."""
        path = S["LIVE_DIR"] / "mentioned.json"
        try:
            before = [str(k) for k in json.loads(path.read_text())]
        except (OSError, ValueError, TypeError):
            before = []
        if key in before or PANEL_STATE():
            return
        keep(path, json.dumps([*before[-40:], key], ensure_ascii=False))
        self.bar.show(text, matters=True)

    def check(self) -> None:
        now = CHECK.state(S, self.settings, self.haiku, self.past.all()) | {"getting": self.getting, "got": self.got}
        if now == self.checked:
            return
        self.checked = now
        CHECK.keep(now)
        self.emit("check", **now)
        for thing in now["wrong"]:
            if thing["id"] == "shut":
                self.mention(f"shut {thing['name']}", f"Can’t read {CHECK.shut()[0]}")
            elif thing["id"] == "hearing" and not self.getting:
                self.mention("hearing", "Hearing needs a download")

    def keep_checking(self, first: float = 12.0, every: float = 30.0) -> None:
        time.sleep(first)
        while True:
            if self.live is None or self.live.current is None:  # (nothing you asked for waits for it)
                with S["swept"]():
                    self.check()
            time.sleep(every)

    def fix(self, what: str) -> None:
        if what == "shut":
            subprocess.run(["/usr/bin/open", "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility"], capture_output=True, timeout=10)
            CHECK.SHUT.clear()  # looked at afresh
        elif what == "hearing" and not self.getting:
            def say(text: str) -> None:
                self.getting = text
                self.check()
            self.got = ""
            say("Getting it")
            why = CHECK.get_hearing(sys.executable, say)
            self.getting, self.got = "", why or "done"
            self.check()

    def forget_talk(self) -> None:
        """Clear history: what Claude still knows of it goes too, as soon as nothing runs."""
        while self.live.busy():
            time.sleep(0.2)
        self.haiku.renew()

    def read(self) -> None:
        for line in sys.stdin:
            try:
                message = json.loads(line)
            except ValueError:
                continue
            if isinstance(message, dict):
                try:
                    with S["swept"]():
                        self.do(message)
                except Exception as exc:
                    self.emit("problem", text=str(exc))


class _Stray:
    """sys.stdout while the panel is there: printed lines go to it as notes."""

    def __init__(self, bridge: Bridge) -> None:
        self.bridge, self.rest = bridge, ""

    def write(self, text: str) -> int:
        self.rest += text
        *lines, self.rest = self.rest.split("\n")
        for line in lines:
            self.bridge.line(line)
        return len(text)

    def flush(self) -> None:
        pass

    def isatty(self) -> bool:
        return False


def run_window(bridge: Bridge, handle, haiku: Any, notify_to: dict[str, Any]) -> None:
    """The panel's version of live_main."""
    Printer, Voice = S["Printer"], S["Voice"]

    class PanelPrinter(Printer):
        def line(self, text: str) -> None:
            bridge.line(text)
            self.only_log(_COLOUR.sub("", text))

        def live(self, text: str) -> None:
            bridge.emit("hearing", text=text)

        def clear(self) -> None:
            bridge.emit("hearing", text="")

    class PanelVoice(Voice):
        def _heard(self, kind: str, value: Any) -> None:
            if kind == "level" and self.listening:  # (twenty a second: the page needs them only while it is there)
                what = {"value": round(float(value), 4), "voice": bridge.bar.loudness(float(value))}
                bridge.emit("level", **what) if PANEL_STATE() else bridge.bar.take("level", what)
            super()._heard(kind, value)

        def say(self, text: str) -> None:
            super().say(getattr(bridge, "shorts", {}).get(text) or brief(text))

    printer = PanelPrinter(HERE / "blackbird-voice.log")
    printer.only_log(f"\nblackbird window session {time.strftime('%Y-%m-%d %H:%M')}")
    live = S["Live"](handle, haiku, printer)
    bridge.follow(live)
    bridge.haiku = haiku
    voice = PanelVoice(live, printer)
    voice.key, voice.muted = True, not bridge.settings["speak"]  # (the app has the talk key)
    bridge.voice = live.voice = voice

    def notice(text: str) -> None:  # something you asked to be told
        if not bridge.quiet():
            bridge.emit("show")
        printer.line(text)
        bridge.bar.show((meaning(text) or {"text": text})["text"], matters=True)
    notify_to["line"] = notice
    notify_to["say"] = lambda message: None if live.busy() else voice.say(message)

    def start_voice() -> None:
        try:
            voice.start()
            printer.only_log(f"engine: {voice.engine}")
            if voice.listening and isinstance(voice.ears, S["WhisperEars"]):
                voice.ears.turn_on()  # you pressed the key while it was loading
        except Exception as exc:
            bridge.emit("no_voice", text=str(exc))
            bridge.emit("show")
    if bridge.settings["voice"] and not S["DRY"]:
        threading.Thread(target=start_voice, daemon=True).start()
    threading.Thread(target=bridge.watch_state, daemon=True).start()
    threading.Thread(target=bridge.preview, daemon=True).start()
    threading.Thread(target=S["warm_reader"], daemon=True).start()
    S["stay_warm"](haiku, live)
    if (eyes := S.get("EYES")) is not None:
        eyes.needed = lambda: bool(PANEL_STATE()) or live.busy()
    if not S["DRY"]:
        threading.Thread(target=bridge.sum_up_days, daemon=True).start()
        threading.Thread(target=bridge.learn_by_itself, daemon=True).start()
        threading.Thread(target=bridge.keep_checking, daemon=True).start()
        if bridge.updates.possible():
            threading.Thread(target=bridge.updates.keep_looking, daemon=True).start()
            threading.Thread(target=bridge.repair_by_itself, daemon=True).start()
    bridge.emit("ready")
    bridge.hello()
    keys = S["TalkSocket"](lambda: bridge.talk(True), lambda: bridge.talk(False), bridge.toggle) if bridge.bar.works() else None  # (else the app has it)
    try:
        bridge.read()  # until the app closes our input
    finally:
        if keys is not None:
            keys.close()
        live.stop(quiet=True)
        voice.close()
        haiku.stop()


# ---------------------------------------------------------------- repairing itself


def repair_round(by_itself: bool = False, say=lambda text: print(text, flush=True)) -> int:
    """One round in a process of its own, started by the window. By itself: it ends when you come back to the Mac."""
    import Quartz

    folder, parent, began = S["LIVE_DIR"] / "repair", os.getppid(), time.time()
    stop, looked = folder / "stop", [0.0, False]

    def over() -> bool:
        if time.monotonic() - looked[0] > 0.5:
            back = by_itself and Quartz.CGEventSourceSecondsSinceLastEventType(Quartz.kCGEventSourceStateCombinedSessionState, 0xFFFFFFFF) < 3
            looked[:] = time.monotonic(), back or os.getppid() != parent or stop.exists() and stop.stat().st_mtime > began
        return looked[1]
    LEARN.make(S["LIVE_DIR"] / "learned.json", MEMORY)
    asked = LEARN.material(History(S["LIVE_DIR"] / "history.jsonl").lines(), began, S["PIECE"])
    noticed = NOTICE.Noticed(S["LIVE_DIR"] / "noticed.json", S["asks_you"], lambda text: text.startswith(S["PIECE"]))
    ready = REPAIR.Round(HERE, asked, dict(noticed.signs), LEARN, over, say).go()
    say(f"✓ {ready['what']}" if ready else REPAIR.Book(folder).read().get("note") or "Nothing to repair")
    return 0


# ---------------------------------------------------------------- building the app


def info() -> dict[str, Any]:
    return {
        "CFBundleIdentifier": APP_ID, "CFBundleName": "Blackbird", "CFBundleDisplayName": "Blackbird", "CFBundleExecutable": "Blackbird",
        "CFBundleIconFile": "Blackbird", "CFBundlePackageType": "APPL", "CFBundleShortVersionString": "1.0", "CFBundleVersion": "1",
        "LSMinimumSystemVersion": "14.0", "LSUIElement": True, "NSHighResolutionCapable": True,
        "NSMicrophoneUsageDescription": "Blackbird listens for your spoken commands. The sound stays on this Mac.",
        "NSAppleEventsUsageDescription": "Blackbird works your apps for you.",
    }


def clear_old_answer(what: str) -> bool:
    """Take Blackbird's own entry out of macOS's list, right before it asks again. macOS ties your answer to the exact app file: after
    a rebuild the old switch still looks on and does nothing (2026-12-23). Only while it is not allowed, so nothing is lost."""
    import Quartz
    allowed = {"accessibility": S["may_control"], "screen": Quartz.CGPreflightScreenCaptureAccess}.get(what)
    if allowed is None or allowed():
        return False
    service = {"accessibility": "Accessibility", "screen": "ScreenCapture"}[what]
    return subprocess.run(["/usr/bin/tccutil", "reset", service, APP_ID], capture_output=True, timeout=5).returncode == 0


def build_app(app: Path = APP, say=print) -> int:
    """Build Blackbird.app when it is missing or its source has changed. An unchanged app is left alone: macOS ties the
    permissions to the exact file."""
    import plistlib

    mark = hashlib.sha256(SOURCE.read_bytes() + json.dumps(info(), sort_keys=True).encode()).hexdigest()
    stamp = app / "Contents" / "Resources" / "source.sha256"
    try:
        if stamp.read_text().strip() == mark and (app / "Contents" / "MacOS" / "Blackbird").exists():
            say(f"✓ {app} is up to date")
            return 0
    except OSError:
        pass
    replaced = app.exists()
    new = app.with_name("Blackbird.new.app")
    shutil.rmtree(new, ignore_errors=True)
    contents, resources = new / "Contents", new / "Contents" / "Resources"
    (contents / "MacOS").mkdir(parents=True)
    resources.mkdir()
    binary = contents / "MacOS" / "Blackbird"
    built = subprocess.run(["swiftc", "-O", "-swift-version", "5", "-parse-as-library", "-o", str(binary), str(SOURCE)],
                           capture_output=True, text=True, timeout=300)
    if built.returncode != 0:
        shutil.rmtree(new, ignore_errors=True)
        say("Blackbird.app could not be built (it needs Xcode's command line tools: xcode-select --install)\n" + built.stderr[-800:])
        return 1
    (contents / "Info.plist").write_bytes(plistlib.dumps(info()))
    icons = resources / "Blackbird.iconset"
    icons.mkdir()
    big = resources / "big.png"
    subprocess.run([str(binary), "--icon", str(big)], check=True, timeout=30)
    for side in (16, 32, 128, 256, 512):
        for factor in (1, 2):
            name = f"icon_{side}x{side}{'@2x' if factor == 2 else ''}.png"
            subprocess.run(["sips", "-z", str(side * factor), str(side * factor), str(big), "--out", str(icons / name)],
                           capture_output=True, check=True, timeout=30)
    subprocess.run(["iconutil", "-c", "icns", "-o", str(resources / "Blackbird.icns"), str(icons)], check=True, timeout=30)
    shutil.rmtree(icons)
    big.unlink()
    (resources / "source.sha256").write_text(mark + "\n")
    subprocess.run(["codesign", "--force", "--sign", "-", "--identifier", APP_ID, str(new)], check=True, capture_output=True, timeout=60)
    if replaced:
        shutil.rmtree(app)
    new.rename(app)
    say(f"✓ built {app}")
    if replaced:
        say("  macOS sees a changed app, so it needs your permissions again: open Blackbird and press Fix")
    return 0
