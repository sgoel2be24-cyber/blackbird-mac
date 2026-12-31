"""Newer versions of blackbird. Looks on GitHub now and then whether there is one; nothing is installed until you click Update (or
run `blackbird --update`). Then it fetches the new version, lets that build what it needs and try itself, and only then starts
again. When the new one does not run on this Mac, the old one is put back.

Your settings, history, notes and models are not part of the version: they stay as they are. So do your names in words.txt."""

import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable

HERE = Path(__file__).resolve().parent
YOURS = "words.txt"  # part of the version, and you may change it: your names win
EVERY = 6 * 3600.0
BY_HAND = "This copy was changed by hand, so I left it alone."
OLD_ONE = "The new version does not run on this Mac. You keep the one you have."
MARK = "Blackbird-Repair: "  # in the message of a commit that is a repair blackbird made to itself (blackbird-repair.py), installed on this Mac only


class Trouble(Exception):
    """What to tell you."""


class Updates:
    """tell(**state) shows how it stands: the version you have, what is new, what it is doing, and a word about the last try."""

    def __init__(self, home: Path = HERE, tell: Callable[..., None] = lambda **_: None, try_it: Callable[[str], dict[str, Any]] | None = None) -> None:
        self.home, self.tell = home, tell
        self.try_it = try_it or self._try
        self.lock = threading.Lock()  # one thing at a time
        self.new: list[str] = []
        self.doing = self.note = ""
        self.done = home / "live" / "updated"  # left behind for the next start, which says so
        if self.done.exists():
            self.done.unlink(missing_ok=True)
            self.note = "Updated"

    # ---- git

    def git(self, *args: str, seconds: float = 60.0) -> str:
        env = os.environ | {"GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0", "LC_ALL": "C",
                            "PATH": f"{Path.home()}/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"}
        try:
            ran = subprocess.run(["/usr/bin/git", "-C", str(self.home), *args], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=seconds, env=env)
        except subprocess.TimeoutExpired:
            raise Trouble("GitHub does not answer.") from None
        except OSError as exc:
            raise Trouble(str(exc)) from None
        if ran.returncode != 0:
            raise Trouble((ran.stderr.strip() or ran.stdout.strip() or "git failed").splitlines()[-1])
        return ran.stdout.strip()

    def possible(self) -> bool:
        """Did this copy come from GitHub, and does it follow a branch there?"""
        try:
            return (self.home / ".git").exists() and bool(self.git("rev-parse", "--abbrev-ref", "@{u}"))
        except Trouble:
            return False

    def fetch(self) -> None:
        try:
            self.git("fetch", "--quiet", seconds=45.0)
        except Trouble as exc:
            why = str(exc).lower()
            if any(word in why for word in ("could not read username", "authentication", "not found", "403", "401", "access denied")):
                raise Trouble("GitHub does not let this Mac in. In Terminal: gh auth login") from None
            raise Trouble("GitHub is out of reach.") from None

    # ---- how it stands

    def version(self) -> str:
        """The day this version was made: "29 December"."""
        try:
            made = time.strptime(self.git("log", "-1", "--format=%cd", "--date=short"), "%Y-%m-%d")
        except (Trouble, ValueError):
            return ""
        return f"{made.tm_mday} {time.strftime('%B', made)}" + (f" {made.tm_year}" if made.tm_year != time.localtime().tm_year else "")

    def state(self) -> dict[str, Any]:
        return {"version": self.version(), "new": self.new[:3], "doing": self.doing, "note": self.note}

    def show(self, doing: str = "", note: str = "") -> None:
        self.doing, self.note = doing, note
        self.tell(**self.state())

    def look(self, asked: bool = False) -> bool:
        """Is there a newer one? Says only then something by itself; when you asked, also that there is none, or why it cannot tell."""
        if not self.lock.acquire(blocking=False):
            return False
        try:
            if asked:
                self.show("looking")
            self.fetch()
            self.new = [line for line in self.git("log", "--format=%s", "HEAD..@{u}").splitlines() if line]
            if asked or self.new:
                self.show(note="" if self.new else "Up to date")
            return bool(self.new)
        except Trouble as exc:
            if asked:
                self.show(note=str(exc))
            return False
        finally:
            self.lock.release()

    def keep_looking(self, first: float = 20.0) -> None:
        time.sleep(first)
        while True:
            self.look()
            time.sleep(EVERY)

    # ---- the new one

    def _try(self, old: str) -> dict[str, Any]:
        """The new version itself builds its helpers and says whether it runs (settle, below)."""
        try:
            ran = subprocess.run([sys.executable, "-I", str(self.home / "blackbird.py"), "--after-update", old], stdin=subprocess.DEVNULL,
                                 capture_output=True, text=True, timeout=900, cwd=str(Path.home()))
            last = json.loads((ran.stdout.strip().splitlines() or ["{}"])[-1])
        except (OSError, ValueError, subprocess.SubprocessError):
            return {}
        return last if ran.returncode == 0 and isinstance(last, dict) else {}

    # ---- repairs it made to itself: each is a commit of its own on top of the version from GitHub

    def repairs(self) -> list[tuple[str, str]]:
        """(commit, its number) of those that are in place, the oldest first."""
        return [(r["commit"], r["id"]) for r in self.repaired()]

    def repaired(self) -> list[dict[str, Any]]:
        """The same with when and what, for the window. Without a number: a commit that is no repair."""
        found = []
        for entry in self.git("log", "--reverse", "--format=%H%x1f%ct%x1f%B%x1e", "@{u}..HEAD").split("\x1e"):
            if entry.strip():
                commit, t, text = entry.strip().split("\x1f")
                found.append({"commit": commit, "t": int(t), "what": text.splitlines()[0].removeprefix("Repaired: "), "id": text.partition(MARK)[2].split()[0] if MARK in text else ""})
        return found

    def _as(self, *args: str) -> str:
        return self.git("-c", "user.name=Blackbird", "-c", "user.email=repair@blackbird.invalid", "-c", "commit.gpgsign=false", *args)

    def _put_back_on(self, repairs: list[tuple[str, str]]) -> list[str]:
        """The repairs on top of what is there now. One that no longer fits, or is part of the new version already, is left out: their numbers."""
        left = []
        for commit, number in repairs:
            try:
                self._as("cherry-pick", commit)
            except Trouble:
                left.append(number)
                try:
                    self.git("cherry-pick", "--abort")
                except Trouble:
                    self.git("reset", "--quiet", "--hard", "HEAD")
        return left

    def _change(self, doing: str, change: Callable[[], None], done: str, free: Callable[[], bool]) -> dict[str, Any] | None:
        """Something else than a new version: tried like one, and put back when it does not run."""
        if not self.lock.acquire(blocking=False):
            return None
        old, mine, words, begun = "", None, self.home / YOURS, False
        try:
            self.show(doing)
            old = self.git("rev-parse", "HEAD")
            changed = [name.strip() for name in self.git("diff", "--name-only", "HEAD").splitlines()]
            if [name for name in changed if name != YOURS]:
                raise Trouble(BY_HAND)
            while not free():
                time.sleep(0.2)
            begun = True
            if changed:
                mine = words.read_bytes()
                self.git("checkout", "--quiet", "HEAD", "--", YOURS)
            change()
            if mine is not None:
                words.write_bytes(mine)
            tried = self.try_it(old)
            if not tried.get("ok"):
                raise Trouble("It does not run on this Mac, so all is as it was.")
            while not free():
                time.sleep(0.2)
            self.show("restarting")
            self.doing, self.note = "", done
            return tried
        except (Trouble, OSError) as exc:
            if begun:  # (before that nothing was touched, so nothing of yours is put back)
                try:
                    self.git("reset", "--quiet", "--hard", old)
                except Trouble:
                    pass
            if mine is not None:
                words.write_bytes(mine)
            self.show(note=str(exc))
            return None
        finally:
            self.lock.release()

    def put_in(self, patch: Path, number: str, what: str, free: Callable[[], bool] = lambda: True) -> dict[str, Any] | None:
        """You clicked Install under a repair."""
        def change() -> None:
            try:
                self.git("apply", "--index", "--3way", str(patch))
            except Trouble:
                raise Trouble("Blackbird has changed since, so this repair no longer fits.") from None
            self._as("commit", "--quiet", "-m", f"Repaired: {what}", "-m", MARK + number)
        return self._change("repairing", change, "Repaired", free)

    def take_out(self, number: str, free: Callable[[], bool] = lambda: True) -> dict[str, Any] | None:
        """You clicked Take back: the repairs after it stay."""
        def change() -> None:
            mine = self.repairs()
            if number not in [n for _, n in mine] or not all(n for _, n in mine):
                raise Trouble("It is not there any more.")
            at = [n for _, n in mine].index(number)
            self.git("reset", "--quiet", "--hard", f"{mine[at][0]}~1")
            if self._put_back_on(mine[at + 1:]):
                raise Trouble("A later repair needs it. Take that back first.")
        return self._change("repairing", change, "Taken back", free)

    def install(self, free: Callable[[], bool] = lambda: True) -> dict[str, Any] | None:
        """Get the new version and put it in place. The answer says what is to be started again; None: all is as it was, and the note says why."""
        if not self.lock.acquire(blocking=False):
            return None
        old, mine, words = "", None, self.home / YOURS
        try:
            self.show("updating")
            self.fetch()
            old = self.git("rev-parse", "HEAD")
            mine_too = self.repairs()
            if not self.git("rev-list", "HEAD..@{u}"):
                self.new = []
                self.show(note="Up to date")
                return None
            changed = [name.strip() for name in self.git("diff", "--name-only", "HEAD").splitlines()]
            if [name for name in changed if name != YOURS] or not all(number for _, number in mine_too):
                raise Trouble(BY_HAND)
            while not free():  # what you have asked for is done first
                time.sleep(0.2)
            if changed:
                mine = words.read_bytes()
                self.git("checkout", "--quiet", "HEAD", "--", YOURS)
            if mine_too:
                self.git("reset", "--quiet", "--hard", "@{u}")
                self._put_back_on(mine_too)
            else:
                self.git("merge", "--quiet", "--ff-only", "@{u}")
            if mine is not None:
                words.write_bytes(mine)
            tried = self.try_it(old)
            if not tried.get("ok") and mine_too:  # perhaps one of its own repairs does not go with it: the new version matters more
                self.git("reset", "--quiet", "--hard", "@{u}")
                if mine is not None:
                    words.write_bytes(mine)
                tried = self.try_it(old)
            if not tried.get("ok"):
                raise Trouble(OLD_ONE)
            self.new = []
            self.done.parent.mkdir(exist_ok=True)
            self.done.touch()
            while not free():
                time.sleep(0.2)
            self.show("reopening" if tried.get("app") else "restarting")
            self.doing, self.note = "", "Updated"  # said once: a page that loads again before the restart must not restart again
            return tried
        except (Trouble, OSError) as exc:
            if old:
                try:
                    if self.git("rev-parse", "HEAD") != old:
                        self.git("reset", "--quiet", "--hard", old)
                except Trouble:
                    pass
            if mine is not None:
                words.write_bytes(mine)
            self.show(note=str(exc))
            return None
        finally:
            self.lock.release()


def settle(old: str, S: dict[str, Any]) -> int:
    """Run by the new version, before anything uses it: build the helpers, try the simplest things, renew the app and the shortcut's helper if
    their source is another one. The last line says how it went."""
    updates = Updates(tell=lambda **_: None)
    try:
        changed = set(updates.git("diff", "--name-only", old, "HEAD").splitlines())
    except Trouble:
        changed = set()
    helpers = [S["swift_binary"](HERE / f"blackbird-{name}.swift", HERE / f"blackbird-{name}") for name in ("bar", "keys", "watch", "pen", "read")]
    helpers.append(S["listen_binary"]())
    if S["cohere_ready"]():
        helpers.append(S["hear_binary"]())
    runs = all(helpers) and bool(S["plan"]("open notes")) and all((HERE / "window" / name).exists() for name in ("index.html", "app.js", "style.css"))
    app = False
    if runs and "blackbird-app.swift" in changed and S["WINDOW"].APP.exists():
        app = runs = S["WINDOW"].build_app(say=lambda *_: None) == 0
    if runs and "blackbird-keys.swift" in changed and S["AGENT_PLIST"].exists():
        runs = S["install_hotkey"]() == 0
    print("\n" + json.dumps({"ok": runs, "app": app}))
    return 0 if runs else 1
