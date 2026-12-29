"""bin/setup on a Mac whose tools from Apple are missing, too old or fine. In a home folder made for it, with stand-ins for Apple's programs; nothing is installed."""
import os, shutil, subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
good = bad = 0


def check(name, ok, more=""):
    global good, bad
    good, bad = good + bool(ok), bad + (not ok)
    print(("✓ " if ok else "✗ ") + name + ("" if ok else f"   {more}"), flush=True)


def setup(*options, tools="/Library/Developer/CommandLineTools", swift=0, macos="27.0", groups="staff admin"):
    home = Path(tempfile.mkdtemp(prefix="setup")); here = home / ".local/share/blackbird"; programs = home / ".local/bin"
    (here / "bin").mkdir(parents=True); programs.mkdir(parents=True); shutil.copy2(ROOT / "bin/setup", here / "bin/setup")
    for name, does in {"sw_vers": f"echo {macos}", "id": f"echo {groups}", "xcode-select": f'[ "$1" = -p ] || {{ echo "$@" >> {home}/asked; exit 0; }}; ' + (f"echo {tools}" if tools else "exit 2"),
                       "swiftc": f"echo swiftc >> {home}/asked; exit {swift}", "curl": f"echo curl >> {home}/asked; exit 1", "claude": "exit 1", "uv": f"echo uv >> {home}/asked; exit 1"}.items():
        (programs / name).write_text(f"#!/bin/sh\n{does}\n"); (programs / name).chmod(0o755)
    ran = subprocess.run(["/bin/zsh", "-f", str(here / "bin/setup"), *options], capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL,
                         env={"HOME": str(home), "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "TERM": "dumb"})
    asked = (home / "asked").read_text().split("\n")[:-1] if (home / "asked").exists() else []; shutil.rmtree(home, ignore_errors=True)
    return ran.returncode, ran.stdout + ran.stderr, asked


NEW = "sudo rm -rf /Library/Developer/CommandLineTools && xcode-select --install"
code, said, asked = setup(swift=1)
check("tools from an older macOS: it stops, with the line that gets new ones", code == 1 and "from an older macOS" in said and NEW in said, said)
check("... before anything is downloaded", asked == ["swiftc"], asked)
code, said, asked = setup("--check", swift=1); check("... --check says so, too", code == 1 and NEW in said and asked == ["swiftc"], said)
code, said, asked = setup(swift=1, groups="staff everyone"); check("not an administrator: an administrator has to do it", code == 1 and "only an administrator" in said and "Users & Groups" in said and NEW in said and asked == ["swiftc"], said)
code, said, asked = setup("--check", groups="staff com.apple.administrators"); check("... said at the start, also when the tools are fine", "not an administrator" in said and "✓ Apple's command line tools" in said, said)
code, said, asked = setup(swift=1, tools="/Applications/Xcode.app/Contents/Developer")
check("an old Xcode: the App Store, and nothing is removed", code == 1 and "App Store" in said and "sudo" not in said, said)
code, said, asked = setup(tools=""); check("none at all: macOS is asked for them", code == 1 and "are missing" in said and asked == ["--install"], (said, asked))
code, said, asked = setup("--check"); check("new ones: it goes on", "not an administrator" not in said and "✓ Apple's command line tools" in said and "older macOS" not in said and "missing. Run" in said, said)
code, said, asked = setup(macos="14.6"); check("macOS 14: that comes first", code == 1 and "needs macOS 26" in said and asked == [], (said, asked))
print(f"{good} ok, {bad} wrong"); sys.exit(bad > 0)
