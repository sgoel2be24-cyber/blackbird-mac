"""Noticing when blackbird got you wrong: the first step of getting better while you use it.

Most of what goes wrong does not fail: blackbird did something, only not what you meant, and you say it again or correct it right after. So this looks at what you do next.

It keeps no words, only when a request was and what was the matter with it, in live/noticed.json next to the history: on this
Mac only. No model is asked and nothing waits for it: a look takes well under a thousandth of a second, after the answer is there.

Loaded by blackbird-window.py."""

from __future__ import annotations

import json
import re
import threading
from collections import Counter
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Callable

SOON = 45.0    # seconds after a request within which what you say next may be about how it went
AT_ONCE = 0.5  # sooner than this you had said it before that one was over: it was waiting its turn
SLOW = 1.5     # longer than this is a wait you feel
OFTEN = 3      # so many times the same slow request: worth being made quick

# wrong: you said so. fine: you said it was not. The others are what blackbird noticed
SIGNS = ("wrong", "fine", "again", "corrected", "failed", "slow")

_FILLERS = set("a an the please just can could would will you now ok okay so well and then i want need to me my hey uh um like it "
               "that this there for of up do let lets s".split())
_NUMBERS = set("zero one two three four five six seven eight nine ten eleven twelve first second third fourth fifth sixth seventh eighth "
               "ninth tenth last twenty thirty forty fifty sixty seventy eighty ninety hundred half quarter".split())
# said again because you want it again, or some more of it (the second kind: only when there is nothing else in the sentence)
_STEPS = set("scroll next previous again another more less further back forward forwards louder quieter volume brightness brighter darker "
             "zoom skip undo redo bigger smaller larger higher lower faster slower left right down continue repeat rewind".split())
_SHORT_STEPS = set("tab tabs close delete pause play stop enter return space escape yes no yeah hello hi thanks thank ok okay mute unmute "
                   "refresh reload new close open video song music window page message".split())
_CORRECTS = re.compile(
    r"(?:no|nope|nah)\b(?! (?:problem|worries|need|thanks?|thank you|more\b|that s (?:fine|ok|it|all|good)))(?: \w+)+"
    r"|(?:no )?(?:not (?:that|this|there|here|what|the|like)|wrong\b|i (?:said|meant|did ?n.?t (?:say|mean|ask|want)|asked (?:for|you))"
    r"|(?:that|this|it)(?: ?s| is| was) (?:wrong|not (?:right|it|what|the|that|correct)))\b.*"
    r"|undo (?:that|it|this)", re.I)


def words(text: str) -> list[str]:
    return re.sub(r"[^\w\s]", " ", re.sub(r"['’]", "", text.lower())).split()


def alike(one: str, other: str) -> float:
    return SequenceMatcher(None, one, other, autojunk=False).ratio()


def said_again(first: str, second: str) -> bool:
    """Is the second the first once more: the same words, words that sound like them, or the same said more exactly?"""
    one, two = words(first), words(second)
    if not one or not two or set(two) & _STEPS or set(two) <= _SHORT_STEPS | _FILLERS:
        return False
    if one == two:
        return True
    if two[:len(one)] == one and two[len(one)] in ("and", "then"):  # "open Notes", "open Notes and write a list": it goes on from there
        return False
    one, two = Counter(w for w in one if w not in _FILLERS), Counter(w for w in two if w not in _FILLERS)
    same, gone, new = one & two, one - two, two - one
    if not same:
        return False
    if any(w in _NUMBERS or w[0].isdigit() for w in [*gone, *new]):  # the second video, then the third
        return False
    if not gone or not new:  # more exactly, or in short. (One word alone says too little: "open")
        return sum(same.values()) >= 2 and sum(new.values()) <= 4 or not gone and not new
    return alike("".join(gone.elements()), "".join(new.elements())) >= 0.6  # "open clod", "open Claude"


def corrects(text: str) -> bool:
    return bool(_CORRECTS.fullmatch(" ".join(re.sub(r"[^\w\s]", " ", text.lower()).split())))


_AWAY = re.compile(r"\bhit your\b.{0,40}\blimit|\blimit is reached|Claude cannot be reached|Claude is not answering", re.I | re.S)


def away(record: dict[str, Any]) -> bool:
    """Claude could not be had: no internet, or your plan's limit. That is no mistake of blackbird's."""
    return bool(record.get("away") or _AWAY.search(str(record.get("reply") or "")))


class Noticed:
    """Which requests went wrong, by the time they began."""

    def __init__(self, path: Path, asks: Callable[[str], bool], skips: Callable[[str], bool]) -> None:
        self.path, self.asks, self.skips, self.lock = path, asks, skips, threading.Lock()
        self.signs: dict[float, str] = {}
        self.before: dict[str, Any] | None = None       # the request before this one
        self.slow: dict[str, list[float]] = {}          # when each slow request was made
        try:
            stored = json.loads(path.read_text(encoding="utf-8"))
            self.signs = {float(t): sign for t, sign in stored.items() if sign in SIGNS}
            self.new = False
        except (OSError, ValueError, AttributeError, TypeError):
            self.new = True

    def look_back(self, history: list[dict[str, Any]]) -> None:
        """At the start: what was before, and the first time also what can be seen in it."""
        with self.lock:
            gone = [record["t"] for record in history if self.signs.get(record.get("t")) in ("failed", "slow") and away(record)]
            for t in gone:  # (marked before 2026-12-31)
                del self.signs[t]
            for record in history:
                found = self._look(record)
                if self.new:
                    self._take(record, found)
            if self.new and self.signs or gone:
                self._save()
            self.new = False

    def after(self, record: dict[str, Any]) -> dict[float, str]:
        """A request is over. What it says about itself, and about the one before it."""
        with self.lock:
            changed = self._take(record, self._look(record))
            if changed:
                self._save()
            return changed

    def _take(self, record: dict[str, Any], found: dict[float, str]) -> dict[float, str]:
        """What is new in it. What you said yourself stays, and of a slow request only the latest time is marked."""
        changed = {t: sign for t, sign in found.items() if self.signs.get(t) in (None, "slow")}
        if "slow" in changed.values():
            changed |= {t: "" for t in self.slow[self._key(record)][:-1] if self.signs.get(t) == "slow"}
        for t, sign in changed.items():
            if sign:
                self.signs[t] = sign
            else:
                del self.signs[t]
        return changed

    def _look(self, record: dict[str, Any]) -> dict[float, str]:
        try:
            began, text, took = float(record["t"]), str(record["text"]), float(record.get("seconds") or 0)
        except (KeyError, TypeError, ValueError):
            return {}
        if self.skips(text):  # a piece of what you are still telling
            return {}
        found: dict[float, str] = {}
        last, self.before = self.before, record
        if last is not None and not record.get("meant") and not last.get("stopped"):
            ended = float(last["t"]) + float(last.get("seconds") or 0)
            if AT_ONCE <= began - ended < SOON and not self.asks(str(last.get("reply") or "")):
                if corrects(text):
                    found[float(last["t"])] = "corrected"
                elif said_again(str(last["text"]), text):
                    found[float(last["t"])] = "again"
        if away(record):
            return found
        if not record.get("ok", True) and not record.get("stopped"):
            found[began] = "failed"
        elif took > SLOW and record.get("who") in ("Haiku", "Sonnet"):
            times = self.slow.setdefault(self._key(record), [])
            times.append(began)
            if len(times) >= OFTEN:
                found[began] = "slow"
        return found

    @staticmethod
    def _key(record: dict[str, Any]) -> str:
        return " ".join(w for w in words(str(record["text"])) if w not in _FILLERS)

    def mark(self, t: float, wrong: bool) -> None:
        """You say yourself how it was."""
        with self.lock:
            self.signs[float(t)] = "wrong" if wrong else "fine"
            self._save()

    def on(self, history: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """The history with its signs, for the window."""
        return [record | {"sign": sign} if (sign := self.signs.get(record.get("t"))) else record for record in history]

    def clear(self) -> None:
        with self.lock:
            self.signs, self.before, self.slow, self.new = {}, None, {}, False
            self.path.unlink(missing_ok=True)

    def _save(self) -> None:
        self.path.parent.mkdir(exist_ok=True)
        new = self.path.with_suffix(".new")
        new.touch(mode=0o600)
        new.write_text(json.dumps({repr(t): sign for t, sign in self.signs.items()}), encoding="utf-8")
        new.replace(self.path)
