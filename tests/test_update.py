"""Newer versions (blackbird-update.py): looking, installing, and putting the old one back. With git repositories made for it in a temporary folder; GitHub is not asked."""
import importlib.util, json, os, shutil, subprocess, sys, tempfile, threading, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ["BLACKBIRD_PEN"] = "off"
spec = importlib.util.spec_from_file_location("blackbird_update", str(ROOT / "blackbird-update.py")); U = importlib.util.module_from_spec(spec); spec.loader.exec_module(U)
good = bad = 0


def check(name, ok, more=""):
    global good, bad
    good, bad = good + bool(ok), bad + (not ok)
    print(("✓ " if ok else "✗ ") + name + ("" if ok else f"   {more}"), flush=True)


T = Path(tempfile.mkdtemp(prefix="updates"))
ENV = os.environ | {"GIT_AUTHOR_NAME": "Nora", "GIT_COMMITTER_NAME": "Nora", "GIT_AUTHOR_EMAIL": "nora@example.com", "GIT_COMMITTER_EMAIL": "nora@example.com",
                    "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_AUTHOR_DATE": "2026-12-29T12:00:00", "GIT_COMMITTER_DATE": "2026-12-29T12:00:00"}


def git(where, *args):
    return subprocess.run(["git", "-C", str(where), *args], check=True, capture_output=True, text=True, env=ENV).stdout.strip()


def commit(where, says, **files):
    for name, text in files.items():
        (where / name.replace("_", ".")).write_text(text)
    git(where, "add", "-A"); git(where, "commit", "-qm", says); git(where, "push", "-q", "origin", "main")


maker, hub, here = T / "maker", T / "hub.git", T / "here"
subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(hub)], check=True); subprocess.run(["git", "init", "-q", "-b", "main", str(maker)], check=True)
git(maker, "remote", "add", "origin", str(hub)); commit(maker, "The first", code_py="1\n", words_txt="# names\nGotham Chess\n", _gitignore="live/\nsettings.json\n")
subprocess.run(["git", "clone", "-q", str(hub), str(here)], check=True)
(here / "live").mkdir(); (here / "live" / "history.jsonl").write_text("mine\n"); (here / "settings.json").write_text("{}")
told, tried, fine = [], [], {"ok": True, "app": False}
make = lambda: U.Updates(here, lambda **s: told.append(s), lambda old: (tried.append((old, (here / "code.py").read_text())), dict(fine))[1])
head = lambda: git(here, "rev-parse", "HEAD")

u = make()
check("this copy can be updated", u.possible())
check("the version is the day it was made", u.version() == "29 December" + ("" if time.localtime().tm_year == 2026 else " 2026"), u.version())
check("nothing new: by itself it says nothing", not u.look() and told == [], told)
check("... but when you ask", not u.look(asked=True) and [t["doing"] for t in told] == ["looking", ""] and told[-1]["note"] == "Up to date", told)
told.clear(); check("nothing to install: all stays", u.install() is None and told[-1]["note"] == "Up to date" and tried == [], told)

commit(maker, "Closes tabs faster", code_py="2\n"); commit(maker, "Hears “open” better", code_py="3\n"); told.clear(); old = head()
check("a new one is found, and said once with what is new", u.look() and told == [{"version": u.version(), "new": ["Hears “open” better", "Closes tabs faster"], "doing": "", "note": ""}], told)
check("looking changes nothing", head() == old and (here / "code.py").read_text() == "1\n")
told.clear(); done = u.install()
check("installed on your click", done == {"ok": True, "app": False} and (here / "code.py").read_text() == "3\n" and head() == git(maker, "rev-parse", "HEAD"), (done, told))
check("... after the new one has tried itself", tried == [(old, "3\n")], tried)
check("it says Updating, then starts again", [t["doing"] for t in told] == ["updating", "restarting"] and told[-1]["new"] == [], told)
check("a page that loads again meanwhile does not start it again", u.state()["doing"] == "" and u.state()["note"] == "Updated", u.state())
check("what is yours stays", (here / "live" / "history.jsonl").read_text() == "mine\n" and (here / "settings.json").read_text() == "{}")
check("the next start says so, once", make().state()["note"] == "Updated" and make().state()["note"] == "")

commit(maker, "A bad one", code_py="broken\n"); fine = {}; told.clear(); old = head(); u = make(); done = u.install()
check("one that does not run is taken back", done is None and head() == old and (here / "code.py").read_text() == "3\n" and told[-1]["note"] == U.OLD_ONE and told[-1]["doing"] == "", (done, told))
check("... and nothing is left that says it was updated", make().state()["note"] == "" and git(here, "status", "--porcelain") == "", git(here, "status", "--porcelain"))
u = make(); check("it can be tried again", u.look() and u.new == ["A bad one"], u.new)

fine = {"ok": True, "app": True}; mine = "# names\nGotham Chess\nVeritasium\n"; (here / "words.txt").write_text(mine)
commit(maker, "Good again", code_py="4\n", words_txt="# other names\nGotham Chess\nMKBHD\n"); told.clear(); done = u.install()
check("your own names stay, also when the new version has others", done and (here / "words.txt").read_text() == mine and (here / "code.py").read_text() == "4\n", (done, told, (here / "words.txt").read_text()))
check("another app: it is closed and opened", told[-1]["doing"] == "reopening", told[-1])
fine = {}; commit(maker, "Bad", code_py="5\n"); told.clear(); u.install()
check("... they stay when the new version is taken back, too", (here / "words.txt").read_text() == mine and (here / "code.py").read_text() == "4\n" and told[-1]["note"] == U.OLD_ONE, told)

fine = {"ok": True}; (here / "code.py").write_text("by hand\n"); told.clear(); n = len(tried); u.install()
check("a copy changed by hand is left alone", told[-1]["note"] == U.BY_HAND and (here / "code.py").read_text() == "by hand\n" and len(tried) == n, told)
git(here, "checkout", "-q", "code.py"); git(here, "commit", "-q", "--allow-empty", "-m", "mine"); told.clear(); old = head(); u.install()
check("... and one with a version of its own", told[-1]["note"] == U.BY_HAND and head() == old and (here / "words.txt").read_text() == mine, told)
git(here, "reset", "-q", "--soft", "HEAD~1")

told.clear(); busy = [True]; got = []; threading.Thread(target=lambda: got.append(u.install(lambda: not busy[0])), daemon=True).start(); end = time.time() + 20
while not told and time.time() < end: time.sleep(0.05)
time.sleep(0.8)
check("what you asked for is done first", got == [] and (here / "code.py").read_text() == "4\n" and told[-1]["doing"] == "updating", (got, told))
check("two clicks are one", u.install() is None and not u.look(asked=True) and len(told) == 1, told)
busy[0] = False; end = time.time() + 20
while not got and time.time() < end: time.sleep(0.05)
check("... then it goes on", got and got[0] and (here / "code.py").read_text() == "5\n", got)

git(here, "remote", "set-url", "origin", str(T / "gone.git")); told.clear()
check("no way to GitHub: silent by itself", not u.look() and told == [], told)
u.look(asked=True); check("... said when you ask", told[-1]["note"].startswith("GitHub") and told[-1]["doing"] == "", told)
told.clear(); old = head(); u.install(); check("... and installing leaves all as it is", head() == old and told[-1]["note"].startswith("GitHub"), told)
plain = T / "plain"; plain.mkdir(); check("a copy that is not from GitHub has no button", not U.Updates(plain).possible())

# the window
sys.argv = ["blackbird.py"]; spec = importlib.util.spec_from_file_location("blackbird", str(ROOT / "blackbird.py")); sd = importlib.util.module_from_spec(spec); spec.loader.exec_module(sd)
import types
asked, opened, W = [], [], sd.WINDOW
window = types.SimpleNamespace(live=types.SimpleNamespace(busy=lambda: False), voice=None, updates=types.SimpleNamespace(look=lambda a: asked.append(("look", a)), install=lambda free: asked.append(("install", free())) or answer))
window.update = lambda: W.Bridge.update(window); was, W.subprocess = W.subprocess, types.SimpleNamespace(Popen=lambda args, **kw: opened.append(args), DEVNULL=-3)
for answer in ({"ok": True, "app": False}, {"ok": True, "app": True}, None): W.Bridge.do(window, {"do": "update"}); time.sleep(0.1)
W.Bridge.do(window, {"do": "look_for_update"}); time.sleep(0.1); W.subprocess = was
check("Update and Check in the window do that", asked == [("install", True)] * 3 + [("look", True)], asked)
check("the app is opened again only when it is another one", len(opened) == 1 and str(os.getppid()) in opened[0][2] and opened[0][3].endswith("Blackbird.app"), opened)

# the real thing: this version, updated to one with another line in it, which builds and tries itself
real, hub2, there = T / "real", T / "hub2.git", T / "there"
names = [p for p in ROOT.iterdir() if p.suffix in {".py", ".swift", ".cpp", ".plist", ".txt", ".md"} or p.name in {"bin", "window", ".gitignore"}]
real.mkdir()
for p in names: (shutil.copytree if p.is_dir() else shutil.copy2)(p, real / p.name)
subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(hub2)], check=True); subprocess.run(["git", "init", "-q", "-b", "main", str(real)], check=True)
git(real, "remote", "add", "origin", str(hub2)); commit(real, "This one"); subprocess.run(["git", "clone", "-q", str(hub2), str(there)], check=True); (there / "live").mkdir()
bar = real / "blackbird-bar.swift"; bar.write_text(bar.read_text() + "\n// a newer one\n"); commit(real, "A newer bar"); told.clear()
u = U.Updates(there, lambda **s: told.append(s)); t = time.time(); done = u.install()
check(f"the real program updates itself ({time.time() - t:.0f} s)", done == {"ok": True, "app": False} and told[-1]["doing"] == "restarting" and all((there / f"blackbird-{n}").exists() for n in ("bar", "keys", "watch", "pen", "read", "listen")), (done, told))
main = real / "blackbird.py"; main.write_text(main.read_text().replace("def main() -> None:", "def main() -> None\n", 1)); commit(real, "Typo"); old = git(there, "rev-parse", "HEAD"); told.clear()
check("one with a mistake in it never starts", u.install() is None and git(there, "rev-parse", "HEAD") == old and told[-1]["note"] == U.OLD_ONE, told)
ran = subprocess.run([sys.executable, "-I", str(there / "blackbird.py"), "--update"], capture_output=True, text=True, timeout=200, stdin=subprocess.DEVNULL)
check("`blackbird --update` in Terminal says so, too", ran.returncode == 1 and U.OLD_ONE in ran.stdout, (ran.returncode, ran.stdout[-300:], ran.stderr[-300:]))
main.write_text(main.read_text().replace("def main() -> None\n", "def main() -> None:", 1)); commit(real, "Repaired")
ran = subprocess.run([sys.executable, "-I", str(there / "blackbird.py"), "--update"], capture_output=True, text=True, timeout=200, stdin=subprocess.DEVNULL)
check("... and the repaired one is installed", ran.returncode == 0 and "✓ Updated" in ran.stdout and git(there, "log", "-1", "--format=%s") == "Repaired", (ran.stdout[-300:], ran.stderr[-300:]))
shutil.rmtree(T, ignore_errors=True)
print(f"{good} ok, {bad} wrong"); sys.exit(bad > 0)
