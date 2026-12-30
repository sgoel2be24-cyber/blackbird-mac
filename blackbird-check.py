"""What holds blackbird back on this Mac? Each thing it can do without, but worse, was silent until 2026-12-30: the better speech model missing, an app that
macOS keeps shut, Haiku standing in for Sonnet. On a second Mac all you saw was that it is slower and understands less.

Settings shows one line for this Mac, and what is wrong below it; `blackbird --check` prints all of it. Only numbers and names of apps, nothing you said."""

import ctypes
import json
import os
import platform
import socket
import statistics
import subprocess
import time
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
KEPT = HERE / "live" / "check.json"  # what the running blackbird found, for --check in a Terminal
SHUT: dict[str, list[float]] = {}  # app -> when macOS did not let blackbird read it
BUSY = -25204  # it did not answer in time: perhaps it only has much to do


def system(name: str, kind: Any = ctypes.c_int) -> int:
    """A number from macOS itself (sysctl)."""
    value = kind()
    size = ctypes.c_size_t(ctypes.sizeof(value))
    try:
        return int(value.value) if ctypes.CDLL(None).sysctlbyname(name.encode(), ctypes.byref(value), ctypes.byref(size), None, 0) == 0 else 0
    except (OSError, AttributeError):
        return 0


def low_power() -> bool:
    try:
        from Foundation import NSProcessInfo
        return bool(NSProcessInfo.processInfo().isLowPowerModeEnabled())
    except (ImportError, AttributeError):
        return False


def answer_of(pid: int) -> int:
    """What macOS says when blackbird asks this app for the simplest thing there is: 0 is an answer."""
    try:
        import ApplicationServices as ax
        app = ax.AXUIElementCreateApplication(pid)
        ax.AXUIElementSetMessagingTimeout(app, 0.4)
        return int(ax.AXUIElementCopyAttributeValue(app, "AXRole", None)[0])
    except (ImportError, AttributeError, TypeError, ValueError):
        return 0


def asked(app: str, pid: int, told: bool, answer=answer_of) -> None:
    """A window of this app was read. told: it said what is in it. When not, is it macOS that keeps the app shut? (Since macOS 27.3 you allow
    blackbird single apps, and it is told "allowed" all the same.)"""
    if told:
        SHUT.pop(app, None)
        return
    code = answer(pid)
    if code == 0:
        SHUT.pop(app, None)
    else:
        SHUT[app] = (SHUT.get(app, []) + [time.time()] * (1 if code == BUSY else 3))[-3:]


def shut() -> list[str]:
    return [app for app, times in SHUT.items() if len(times) >= 3]


def usual(rows: list[dict[str, Any]], most: int = 20) -> tuple[float, int]:
    """How long the last requests took that Claude did: the middle one, and how many there were."""
    took = [float(r["seconds"]) for r in rows if r.get("who") in ("Sonnet", "Haiku") and r.get("ok") and r.get("seconds") and not r.get("stopped")][-most:]
    return (round(statistics.median(took), 1), len(took)) if took else (0.0, 0)


def hears_with(S: dict[str, Any]) -> str:
    return "Cohere" if S["cohere_ready"]() and S["HEAR_BIN"].exists() else "Whisper" if S["whisper_ready"]() else "Apple"


def wrong(S: dict[str, Any], settings: dict[str, Any], minds: Any = None) -> list[dict[str, str]]:
    """What holds it back now, the worst first: what it is about, a sentence, and the button that helps."""
    found = []
    if apps := shut():
        found.append({"id": "shut", "name": "Reading " + (apps[0] if len(apps) == 1 else "apps"), "button": "Fix",
                      "text": f"macOS does not let Blackbird read {' and '.join(apps[:2])}. Fix opens the list: press ⓘ beside Blackbird and choose At Any Time."})
    if settings.get("voice") and settings.get("whisper") and not S["cohere_ready"]():
        found.append({"id": "hearing", "name": "Hearing", "button": "Get it", "text": f"Its best speech model is missing, so it mishears more. {'0.5' if S['whisper_ready']() else '1.1'} GB."})
    until = float(getattr(minds, "down_until", 0.0) or 0.0) - time.monotonic()
    if settings.get("smart") and until > 0:
        found.append({"id": "mind", "name": "Thinking", "button": "", "text": f"Sonnet is not available now, so the simpler Haiku does the work. Tries again at {time.strftime('%H:%M', time.localtime(time.time() + until))}."})
    if low_power():
        found.append({"id": "power", "name": "Low Power Mode", "button": "", "text": "It makes this Mac slower. System Settings, Battery."})
    if system("kern.memorystatus_vm_pressure_level") >= 2:
        found.append({"id": "memory", "name": "Memory", "button": "", "text": "This Mac is short of it. Close what you do not need."})
    return found


def state(S: dict[str, Any], settings: dict[str, Any], minds: Any = None, rows: list[dict[str, Any]] = ()) -> dict[str, Any]:
    middle, count = usual(list(rows))
    mind = getattr(getattr(minds, "haiku", None), "NAME", "") or ("Sonnet" if settings.get("smart") else "Haiku")
    line = [f"hears with {hears_with(S)}"] * bool(settings.get("voice")) + [f"thinks with {mind}"] + [f"about {middle:g} s"] * (count >= 5)
    return {"line": ", ".join(line), "wrong": wrong(S, settings, minds)}


def keep(now: dict[str, Any]) -> None:
    try:
        KEPT.parent.mkdir(exist_ok=True)
        KEPT.write_text(json.dumps(now | {"at": time.time(), "shut": shut()}, ensure_ascii=False))
    except OSError:
        pass


def way_to_claude(tries: int = 3) -> float:
    """Seconds to reach it over your line, the best of three; 0: out of reach."""
    best = 0.0
    for _ in range(tries):
        t0 = time.monotonic()
        try:
            socket.create_connection(("api.anthropic.com", 443), 3).close()
        except OSError:
            continue
        best = min(best or 9.0, time.monotonic() - t0)
    return best


def get_hearing(python: str, say=lambda text: None) -> str:
    """Download and build the speech models you asked for. "" when they are there, else why not."""
    for flag, size in (("--install-whisper", "0.6 GB"), ("--install-cohere", "0.5 GB")):
        say(f"Getting {size}")
        try:
            ran = subprocess.run([python, "-I", str(HERE / "blackbird.py"), flag], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=3600, cwd=str(Path.home()))
        except (OSError, subprocess.SubprocessError) as exc:
            return str(exc)[:200]
        if ran.returncode != 0:
            return ((ran.stderr.strip() or ran.stdout.strip() or "it did not work").splitlines()[-1])[:200]
    return ""


def report(S: dict[str, Any], settings: dict[str, Any], rows: list[dict[str, Any]], updates: Any) -> int:
    """blackbird --check"""
    try:
        now = json.loads(KEPT.read_text())
    except (OSError, ValueError):
        now = {}
    print("Blackbird on this Mac")
    chip = subprocess.run(["/usr/sbin/sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True, text=True).stdout.strip()
    print(f"  Mac        {chip}, {round(system('hw.memsize', ctypes.c_uint64) / 2**30)} GB, macOS {platform.mac_ver()[0]}")
    newer = ""
    if updates.possible():
        try:
            updates.fetch()
            waiting = [line for line in updates.git("log", "--format=%s", "HEAD..@{u}").splitlines() if line]
            newer = f", {len(waiting)} newer waiting: blackbird --update" if waiting else ", the newest"
        except Exception as exc:  # (no line, no GitHub: all the rest can still be told)
            newer = f", cannot tell whether there is a newer one: {exc}"
    print(f"  Version    {updates.version() or 'unknown'}{newer}")
    print(f"  Hearing    {hears_with(S)}" + ("" if settings.get("whisper") else ", \"Hear me better\" is off"))
    print(f"  Thinking   {'Sonnet' if settings.get('smart') else 'Haiku, because Think harder is off'}")
    for who in ("Sonnet", "Haiku", "Opus"):
        middle, count = usual([r | {"who": "Sonnet"} for r in rows if r.get("who") == who])
        if count:
            print(f"  {who:<10} {middle:g} s for a request, the middle of the last {count}")
    failed = [r for r in rows[-100:] if "ok" in r]
    if failed:
        print(f"  Went wrong {sum(not r['ok'] for r in failed)} of the last {len(failed)}")
    way = way_to_claude()
    print(f"  Claude     {f'{way * 1000:.0f} ms away' if way else 'out of reach'}")
    found = wrong(S, settings) + [w for w in now.get("wrong", ()) if w["id"] in ("shut", "mind") and time.time() - now.get("at", 0) < 86400]
    print("\n" + ("\n".join(f"  ✗ {w['name']}: {w['text']}" for w in found) if found else "  ✓ nothing holds it back"))
    return 1 if found else 0
