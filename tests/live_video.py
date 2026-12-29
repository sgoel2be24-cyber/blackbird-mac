"""The tasks of OpenAI's launch video for Skydive (14 December 2026), spoken to this blackbird on the real screen.

  python tests/live_video.py <folder for pictures> [act ...]      acts: write game mail diagram film booth clock editor
  python tests/live_video.py --hidden <folder> [act ...]          the same without your screen: in a hidden Chrome (tests/video/stand_in.py), not film

Your words are recordings made without a sound and played straight into blackbird-listen, so no microphone and no speaker is used; from there on
everything is as in voice mode. Hands off the Mac meanwhile. Pages open in a Chrome of the test's own with an empty profile. It stops within a second when
another app comes to the front. Stand-ins: a mail page (nothing can be sent), a photo page (no camera), Excalidraw for Illustrator, a page for Premiere."""
import math, importlib.util, json, os, re, shutil, subprocess, sys, threading, time, wave
from array import array
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
HIDDEN = "--hidden" in sys.argv
if HIDDEN: sys.argv.remove("--hidden"); os.environ["BLACKBIRD_PEN"] = "off"
OUT = Path(sys.argv[1]).resolve()
ACTS = sys.argv[2:] or ["write", "game", "mail", "diagram", "film", "booth", "clock", "editor"]
sys.argv = ["blackbird.py", "--voice"]
sys.path.insert(0, str(HERE / "video"))
from chrome import Chrome
spec = importlib.util.spec_from_file_location("blackbird", str(HERE.parent / "blackbird.py"))
sd = importlib.util.module_from_spec(spec); sys.modules["blackbird"] = sd; spec.loader.exec_module(sd)
import AppKit, ApplicationServices as AX, Quartz

(OUT / "say").mkdir(parents=True, exist_ok=True)
PORT = 8767 if HIDDEN else 8769
PAGE = f"http://127.0.0.1:{PORT}/"
RUNNING = {a.localizedName(): a.processIdentifier() for a in AppKit.NSWorkspace.sharedWorkspace().runningApplications()}
chrome = Chrome(OUT, 9381 if HIDDEN else 9371)
if HIDDEN:
    import stand_in
    ACTS = [a for a in ACTS if a != "film"]
    screen, plain_flags = stand_in.install(sd, chrome.port), chrome.flags
    chrome.flags = lambda: [f.replace("1470,900", "1470,890") for f in plain_flags()] + ["--headless=new"]
results, started, over = [], time.monotonic(), threading.Event()
allowed: set[str] = {"Terminal"}
state = {"live": None, "voice": None, "ended": 0.0, "until": 0.0}


# ---- what is in front

def front() -> tuple[str, int]:
    if HIDDEN: return "Google Chrome", chrome.proc.pid
    for w in Quartz.CGWindowListCopyWindowInfo(Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements, 0) or []:
        if int(w["kCGWindowLayer"]) == 0 and w.get("kCGWindowAlpha", 1):
            return str(w.get("kCGWindowOwnerName") or ""), int(w["kCGWindowOwnerPID"])
    return "", 0


def ours(name: str, pid: int) -> bool:
    return not name or (pid == chrome.proc.pid if name == "Google Chrome" and chrome.proc else name in allowed)


def guard() -> None:
    away = None
    while not over.wait(0.15):
        name, pid = front()
        away = None if ours(name, pid) else away or time.monotonic()
        if away and time.monotonic() - away > (0.3 if name == "Google Chrome" else 1.0):
            print(f"\n{name} came to the front: you are using the Mac, so the test has stopped", flush=True)
            finish(3)


def to_front(pid: int) -> None:
    if HIDDEN: return
    AX.AXUIElementSetAttributeValue(AX.AXUIElementCreateApplication(pid), "AXFrontmost", True)


def bring_chrome() -> None:
    """The stand-in for “open” writes a line when a page was opened: the test's Chrome comes to the front."""
    seen, note = 0, OUT / "front"
    note.write_text("")
    while not over.wait(0.02):
        if (n := note.stat().st_size) > seen:
            seen = n
            for _ in range(8):
                to_front(chrome.proc.pid)
                if front()[1] == chrome.proc.pid: break
                time.sleep(0.08)


def picture(name: str) -> None:
    if HIDDEN: (OUT / f"{name}.jpg").write_bytes(screen.picture()); return
    if ours(*front()):
        subprocess.run(["screencapture", "-x", "-R0,33,1470,890", "-t", "jpg", str(OUT / f"{name}.jpg")], capture_output=True)


def finish(code: int = 0) -> None:
    over.set()
    try:
        if state["live"]: state["live"].stop(quiet=True)
        if state["voice"] and state["voice"].ears: state["voice"].ears.close()
        sd.PEN.clear(); state["haiku"].stop()
    except Exception as exc: print("  (tidying:", exc, ")")
    chrome.stop()
    if "QuickTime Player" in allowed and "QuickTime Player" not in RUNNING:
        subprocess.run(["pkill", "-x", "QuickTime Player"])
    close_finder()
    good = sum(r["ok"] for r in results)
    print(f"\n{good} of {len(results)} tasks done · {time.monotonic() - started:.0f} s", flush=True)
    (OUT / "results.json").write_text(json.dumps(results, ensure_ascii=False, indent=1))
    os._exit(code)


def finder_windows() -> list:
    """The one this test opened."""
    app = AX.AXUIElementCreateApplication(RUNNING["Finder"])
    return [w for w in AX.AXUIElementCopyAttributeValue(app, "AXWindows", None)[1] or [] if str(AX.AXUIElementCopyAttributeValue(w, "AXTitle", None)[1]) in ("Videos", "video test")]


def close_finder() -> None:
    if "Finder" in allowed:
        for w in finder_windows():
            AX.AXUIElementPerformAction(AX.AXUIElementCopyAttributeValue(w, "AXCloseButton", None)[1], "AXPress")


# ---- speaking

VOICES = {"Go ten more.": "Samantha"}  # (said by the other voice, even Apple's own recognizer hears "Gotan Moa")


def record(text: str) -> Path:
    file = OUT / "say" / (re.sub(r"\W+", "_", text)[:60] + f"_{abs(hash(text)) % 9999}.wav")
    size = -1
    while size != (size := file.stat().st_size if file.exists() else 0) or not size:  # twice the same length: `say` once left out the end ("Write it to A", 2026-12-29)
        subprocess.run(["say", "-v", VOICES.get(text, "Aman"), "-o", str(file), "--data-format=LEI16@16000", text], check=True)
    return file


def voice_ends(file: Path) -> float:
    with wave.open(str(file)) as w:
        sound = array("h", w.readframes(w.getnframes())); rate = w.getframerate()
    last = next((i for i in range(len(sound) - 1, 0, -40) if abs(sound[i]) > 300), len(sound))
    return last / rate


class Lines(sd.Printer):
    seen: list[tuple[float, str]] = []

    def line(self, text):
        self.seen.append((time.monotonic(), text)); line = f"{time.monotonic() - started:7.2f}  {text}"
        super().line(sd.WINDOW.Said(line, **text.what) if hasattr(text, "what") else line)  # (the log gets the whole plan only with it)

    def live(self, text): pass


def said_since(t: float) -> str:
    return "\n".join(text for at, text in Lines.seen if at >= t)


def speak(text: str, file: Path) -> tuple[float, float]:
    """Play it into the listener; (when the voice began, when it ended) by our clock."""
    voice = state["voice"]
    time.sleep(max(0.0, state["until"] - time.monotonic()))  # the sentence before is heard to its end
    if voice.ears: voice.ears.close()
    voice.listening = True
    ears = voice._new_ears()
    ears.on, ears.extra = True, [*ears.extra, "--file", str(file), "--stay"]
    voice.ears = ears
    begun = time.monotonic(); ears.start()
    while ears.clock[0] == 0.0 and time.monotonic() - begun < 3: time.sleep(0.005)
    zero = ears.clock[1] - ears.clock[0]
    state["ended"] = zero + voice_ends(file); state["until"] = state["ended"] + 1.3  # what was said is handed over up to 1 s after the voice
    return zero, state["ended"]


def task(number: str, text: str, check, seconds: float = 20.0, theirs: str = "", idle: bool = True, keep: float = 0.0, during=None, needs=None) -> bool:
    """Say it, wait until `check` holds. check(t0) -> true/false; idle: also wait until blackbird has finished; keep: let it run on so long;
    needs: what must be there before (else it cannot count as done). What holds already before you speak counts only once blackbird has worked on it."""
    if over.is_set(): time.sleep(99)
    print(f"\n── {number} · “{text[:150]}”", flush=True)
    able = needs is None or bool(needs())
    if not able: print("   (what this needs is not there)", flush=True)
    try: already = bool(check(time.monotonic()))
    except Exception: already = False
    t0, ended = speak(text, FILES[text])
    done_at = None
    if during: threading.Thread(target=during, args=(t0,), daemon=True).start()
    while time.monotonic() < ended + seconds:
        try: fine = check(t0)
        except Exception as exc: fine = False; problem = exc
        if fine and able and (not already or silent() and time.monotonic() > ended + 1.3 and not state["live"].busy()): done_at = time.monotonic(); break
        time.sleep(0.04)
    if keep: time.sleep(max(0.0, ended + keep - time.monotonic()))
    elif idle:
        while state["live"].busy() and time.monotonic() < ended + seconds + 5: time.sleep(0.05)
    free = time.monotonic()
    ok, lag = done_at is not None, (done_at - ended) if done_at else None
    lines = said_since(t0)
    results.append({"task": number, "at": t0, "said": text, "ok": ok, "after_voice": round(lag, 2) if ok else None, "all_done": round(free - ended, 2), "video": theirs,
                    "instant": "⚡" in lines and "🧠" not in lines, "log": lines[-1500:]})
    print(f"   {'✓' if ok else '✗'} {number}  " + (f"{lag:+.1f} s after the voice ended" if ok else "not done") + (f"   (video: {theirs})" if theirs else ""), flush=True)
    time.sleep(0.25); picture(re.sub(r"\W+", "_", number)); (OUT / "results.json").write_text(json.dumps(results, ensure_ascii=False, indent=1))
    return ok


def page(name: str, wait_for: str = "document.readyState=='complete'") -> None:
    subprocess.run(["open", PAGE + name if "://" not in name else name])
    key, end = name.split("://")[-1].split("/")[0].split("?")[0] if "://" in name else name, time.monotonic() + 15
    while time.monotonic() < end and not chrome.js(key, wait_for): time.sleep(0.1)
    end = time.monotonic() + 3
    while time.monotonic() < end and front()[1] != chrome.proc.pid: time.sleep(0.05)
    time.sleep(0.6)


def close_page() -> None:
    """Our own page, between two acts."""
    for p in chrome.pages():
        if "blank.html" not in p["url"]:
            try: import urllib.request; urllib.request.urlopen(f"http://127.0.0.1:{chrome.port}/json/close/{p['id']}", timeout=2).read()
            except OSError: pass


pen = lambda: sd.PEN.items()
words_on_screen = lambda: " ".join(str(i.get("text", "")) for i in pen()).lower()
reply = lambda t0: said_since(t0)
asked = lambda t0: any("?" in l and ("💬" in l or "🧠" in l) and "🧠 act" not in l for l in said_since(t0).splitlines())
silent = lambda: time.monotonic() > state["ended"]  # you have finished speaking


# ---- the acts

def write():
    page("blank.html")
    task("02 can you hear me", "Can you hear me?", lambda t: "I can hear you" in reply(t), 8, "answer within 1 s")
    task("03 write that in red", "Write that in red.", lambda t: any("hear" in str(i.get("text", "")).lower() for i in pen()), 10, "1-1.5 s")
    size = max([i.get("size", 0) for i in pen()] or [0])
    task("04 way bigger", "Make it way bigger.", lambda t: max(i.get("size", 0) for i in pen()) > size * 1.5, 10, "about 2 s")
    task("05 clear it", "Get rid of that text.", lambda t: not pen(), 10, "about 2 s")


SCORE = "(()=>{const e=document.querySelector('.score-container,[class*=score]');const t=document.body.innerText.match(/SCORE\\s*([\\d,]+)/i);return t?+t[1].replace(/,/g,''):(e?parseInt(e.innerText.replace(/\\D/g,'')||'0'):null)})()"
COUNT = "addEventListener('keyup',e=>{if(e.key.startsWith('Arrow'))window.moves=(window.moves||0)+1},true)"  # the page counts the arrow keys that reach it (the game keeps the keydowns to itself)
keys = lambda: chrome.js("2048", "window.moves||0") or 0
MOVES = "left down left up left down right up left down right".split()


def game():
    page("blank.html")
    task("06 open 2048", "Go to the game 2048.", lambda t: chrome.js("2048", "document.readyState!='loading'&&/score/i.test(document.body.innerText)"), 15, "2.5-3 s")
    task("07 new game", "Press New Game.", lambda t: "⚡" in reply(t) and not state["live"].busy() and not chrome.js("2048", "/are you sure|start new game/i.test(document.body.innerText)"), 15, "2 s")
    chrome.js("2048", COUNT); n = keys()
    task("08 called-out moves", SPOKEN_MOVES, lambda t: keys() >= n + 11, 6, "11 moves in 10 s, first one at 1 s")
    done = re.findall(r"⚡ press (left|right|up|down)", results[-1]["log"]); right = sum(a == b for a, b in zip(done, MOVES)) if len(done) == len(MOVES) else None
    score = chrome.js("2048", SCORE); results[-1].update(moves=done, right=right, score=score)
    if not score: results[-1]["ok"] = False; print("   ✗ the game has not moved", flush=True)
    print("   moves:", " ".join(done), "\n   said: ", " ".join(MOVES), "\n   score", score, flush=True)
    speed(("09 play yourself", "Now play it yourself. You can probably do better than that.", 14), ("10a faster", "Go faster.", 8), ("10b even faster", "Even faster.", 8), ("10c as fast as you can", "Now go as fast as you possibly can.", 12))
    task("10d stop", "Stop.", lambda t: not state["live"].busy(), 5)
    task("11 close the window", "Close the window.", lambda t: not any("2048" in p["url"] for p in chrome.pages()), 8, "1-2 s")


def speed(*parts):
    for number, text, keep in parts:
        n, pressed = keys(), []
        def watch(t0):
            while time.monotonic() < max(state["ended"], t0 + 1) + keep and not over.wait(0.05):
                pressed.extend([time.monotonic()] * (keys() - n - len(pressed)))
        task(number, text, lambda t: silent() and any(at > state["ended"] for at in pressed), 12, idle=False, keep=keep, during=watch)
        results[-1].update(moves=len(pressed), per_second=round(len(pressed) / (keep + state["ended"] - results[-1]["at"]), 1), score=chrome.js("2048", SCORE))
        print(f"   {len(pressed)} moves in {keep} s after the voice, score {results[-1]['score']}", flush=True)


ALL_STYLED = "[...document.getElementById('text').childNodes].filter(n=>n.textContent.trim()).every(n=>n.nodeType==1&&(n.matches('font[face]')||!!n.querySelector('font[face]')))"
BODY = "document.getElementById('text').innerText"
HTML = "document.getElementById('text').innerHTML"
UNDERLINED = """(()=>{const w=document.createTreeWalker(document.getElementById('text'),4);let n,all=0,yes=0;while(n=w.nextNode()){for(const m of n.data.matchAll(/blackbird/ig)){all++;let e=n.parentElement,u=false;while(e&&e.id!='text'){if(getComputedStyle(e).textDecorationLine.includes('underline'))u=true;e=e.parentElement}yes+=u}}return [all,yes]})()"""
FONTS = "(()=>{const w=document.createTreeWalker(document.getElementById('text'),4);let n,s=new Set();while(n=w.nextNode())if(n.data.trim())s.add(getComputedStyle(n.parentElement).fontFamily+' '+getComputedStyle(n.parentElement).fontSize);return [...s]})()"


def mail():
    page("mail.html"); m = partial(chrome.js, "mail.html")
    body = lambda: (m(BODY) or "").lower()
    task("12 draft an email", "Draft a new email for me.", lambda t: m("document.getElementById('box').style.display") == "block", 12, "2-3 s")
    task("13a to Andrew", "Write it to Andrew.", asked, 15, "asks which one")
    task("13b the first one", "The first one.", lambda t: "Andrew Lee" in (m("document.getElementById('to').value") or ""), 12, "4 s with the question")
    task("14 subject and note", NOTE, lambda t: m("document.getElementById('subject').value").lower().strip(" .") == "blackbird" and "exciting" in body() and "andrew" in body() and body().count("caught up") == 1, 15, "about 1 s behind the voice")
    print("   body:", repr(body()), flush=True)
    lines = body().count("\n"); whole = lambda: "exciting" in body()
    task("15 colon and haiku", "Put a colon after that and write a haiku about the product.", lambda t: ":" in body() and body().count("\n") >= lines + 2 and not re.search(r"line break|haiku", body(), re.I) and not state["live"].busy() and m("document.getElementById('subject').value").lower().strip(" .") == "blackbird", 20, "1-2 s")
    task("16 with the word", "Use the word Blackbird in the haiku.", lambda t: "blackbird" in body().split("exciting", 1)[-1] and len([l for l in body().split("exciting", 1)[-1].split("\n")[1:] if l.strip()]) == 3 and not state["live"].busy(), 20, "1-2 s")
    task("17 underline", "Underline every Blackbird in the email.", lambda t: (lambda a: a and a[0] and a[0] == a[1])(m(UNDERLINED)), 25, "2 s")
    lined = (m(UNDERLINED) or [0, 0])[1]  # (what is underlined stays so, whatever comes next: 2026-12-25)
    above = body().strip()  # (nothing of it may be lost: the line once went into the middle of the haiku)
    task("18 more text", "Add a line at the end that says there should be another Blackbird to underline.", lambda t: body().strip().rstrip(".").endswith("another blackbird to underline") and body().startswith(above) and (m(UNDERLINED) or [0, 0])[1] >= lined and not state["live"].busy(), 15, "2 s"); said = [w for w in re.split(r"\W+", body()) if w]
    whole = lambda: [w for w in re.split(r"\W+", body()) if w] == said  # nothing of the mail is lost from here on, however the last line was heard
    size = lambda f: float((re.findall(r"([\d.]+)px", f) or ["0"])[-1]); plain = max(map(size, m(FONTS) or ["0px"]))  # ("big" is a part of it: it came in Comic Sans as small as the rest, 2026-12-25)
    task("19 comic sans", "Add some crazy fonts. Put big Comic Sans somewhere in the email.", lambda t: any("Comic" in f and size(f) > 1.1 * plain for f in m(FONTS) or []) and whole() and not state["live"].busy(), 25, "7-8 s")
    task("20 font per paragraph", "Give each paragraph its own font and a different size. Go crazy with it.", lambda t: len(m(FONTS) or []) >= max(3, sum(bool(p.strip()) for p in re.split(r"\n\s*\n", body()))) and m(ALL_STYLED) and whole() and not state["live"].busy(), 40, "7-9 s"); print("   fonts:", m(FONTS), "body:", repr(body()), flush=True)
    task("21 sign it", "Sign it from Ari, Luke and Ryan, with an Oxford comma.", lambda t: "ari, luke, and ryan" in body(), 20, "3-5 s")
    print("   body:", repr(m(BODY)), m(FONTS), flush=True)
    task("22a press send", "Press send.", lambda t: asked(t) or "SENT" in (m("document.title") or ""), 12, "waits for a yes")
    if "SENT" not in (m("document.title") or ""): task("22b yes", "Yes, go ahead and send it.", lambda t: "SENT" in (m("document.title") or ""), 12, "2 s")


DRAWN = "JSON.parse(localStorage.getItem('excalidraw')||'[]').filter(e=>!e.isDeleted).map(e=>[e.type,e.text||''])"
drawing = lambda: chrome.js("excalidraw.com", DRAWN) or []
FULL = "JSON.parse(localStorage.getItem('excalidraw')||'[]').filter(e=>!e.isDeleted).map(e=>({id:e.id,type:e.type,text:e.text||'',x:e.x,y:e.y,w:e.width,h:e.height,points:e.points||[],group:(e.groupIds||[])[0]||e.id,inside:!!e.containerId,thick:e.strokeWidth}))"
full = lambda: chrome.js("excalidraw.com", FULL) or []


def is_diagram():
    """Boxes of a few words, joined by arrows, that do not lie on each other: not sentences one under the other. (Without what stood there before they talked.)"""
    now = [e for e in full() if e["id"] not in state.get("stood", ())]; boxes = [e for e in now if e["type"] in ("rectangle", "ellipse", "diamond")]
    texts = [e["text"] for e in now if e["type"] == "text"]
    lie = [1 for n, a in enumerate(boxes) for b in boxes[:n] if a["x"] < b["x"] + b["w"] + 4 and b["x"] < a["x"] + a["w"] + 4 and a["y"] < b["y"] + b["h"] + 4 and b["y"] < a["y"] + a["h"] + 4]  # (nor touch)
    return len(boxes) >= 5 and len([e for e in now if e["type"] == "arrow"]) >= 3 and not lie and max([len(t.split()) for t in texts] or [99]) <= 10


def beside(was: set[str]) -> list:
    """New lines (a hand, marks) that do not belong to the clock they were drawn for: outside it, or long and not from its middle."""
    now = full(); rings = [e for e in now if e["type"] == "ellipse"]
    if not rings: return []
    ring = max(rings, key=lambda e: e["w"]); mx, my, r, lost = ring["x"] + ring["w"] / 2, ring["y"] + ring["h"] / 2, ring["w"] / 2, []
    for e in now:
        if e["type"] != "line" or e["group"] in was or len(e["points"]) < 2: continue
        away = [math.hypot(e["x"] + x - mx, e["y"] + y - my) / r for x, y in e["points"]]
        if max(away) > 1.25 or math.hypot(e["w"], e["h"]) > r / 2 and min(away) > .35: lost.append([round(a, 2) for a in away])
    return lost


def only_named(was: set[str]) -> list:
    """New words that name a thing which should have been drawn: a box that says "Swiss cross"."""
    return [e["text"] for e in full() if e["type"] == "text" and e["group"] not in was and re.search(r"\b(?:cross|hands?|ticks?|marks?|dots?|rings?|circle|square|star|shadow|numbers|numerals)\b", e["text"], re.I)]


def hands():
    """The long lines that begin in the middle of the circle: (degrees, length, how thick)."""
    now = full(); rings = [e for e in now if e["type"] == "ellipse"]
    if not rings: return []
    ring = max(rings, key=lambda e: e["w"]); mx, my, found = ring["x"] + ring["w"] / 2, ring["y"] + ring["h"] / 2, []
    for e in now:
        if e["type"] not in ("line", "arrow") or len(e["points"]) < 2: continue
        ends, thick = [(e["x"] + e["points"][n][0], e["y"] + e["points"][n][1]) for n in (0, -1)], e["thick"]
        if len(e["points"]) == 5 and math.dist(*ends) < 2:  # a filled shape: from the middle of its back to the middle of its tip
            at = [(e["x"] + x, e["y"] + y) for x, y in e["points"]]; mid = lambda a, b: ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
            ends, thick = [mid(at[0], at[3]), mid(at[1], at[2])], round(math.dist(at[0], at[3]), 1)
        near, far = sorted(ends, key=lambda q: math.hypot(q[0] - mx, q[1] - my))
        if math.hypot(near[0] - mx, near[1] - my) < ring["w"] * .12 and math.dist(near, far) > ring["w"] * .15:
            found.append((round(math.degrees(math.atan2(far[0] - mx, my - far[1])) % 360, 1), round(math.dist(near, far)), thick))
    return found


def on_marks():
    """The numbers of the clock that a minute mark runs into."""
    now, bad = full(), set()
    for t in [e for e in now if e["type"] == "text" and re.fullmatch(r"\d{1,2}|[IVX]+", e["text"].strip())]:
        for e in [e for e in now if e["type"] == "line" and len(e["points"]) == 2 and math.dist(*e["points"]) < 45]:
            if any(t["x"] + 2 < e["x"] + p[0] < t["x"] + t["w"] - 2 and t["y"] + 4 < e["y"] + p[1] < t["y"] + t["h"] - 4 for p in e["points"]): bad.add(t["text"])
    return sorted(bad)


def right_time(both=True):
    now = time.localtime(); want = [now.tm_hour % 12 * 30 + now.tm_min / 2, now.tm_min * 6]
    off = lambda a, b: abs((a - b + 180) % 360 - 180)
    return len(hands()) >= 2 and all(any(off(angle, w) < 9 for angle, _, _ in hands()) for w in want) and len(hands()) <= 3


def diagram():
    page("mail.html")
    task("23 close, open Excalidraw", "Close this and open Excalidraw.", lambda t: chrome.js("excalidraw.com", "!!document.querySelector('canvas')") and not any("mail.html" in p["url"] for p in chrome.pages()), 15, "3 s")
    time.sleep(1.5); state["stood"] = {e["id"] for e in full()}
    task("24a draw along", "Draw what we talk about, live, as a diagram.", lambda t: state["live"].standing is not None, 8)
    grown, shapes = [], lambda: len([1 for k, _ in drawing() if k in ("rectangle", "ellipse", "diamond")]); had = shapes()
    def watch(t0):
        n = len(drawing())
        while time.monotonic() < max(state["ended"], t0 + 5) + 20:
            if over.wait(0.3): return
            if len(d := drawing()) != n: n = len(d); grown.append((round(time.monotonic() - t0, 1), n))
    task("24b the talk", TALK, lambda t: silent() and is_diagram() and not state["live"].busy(), 25, "90 s, drawn along with the talk", during=watch)
    print("   things drawn, at second:", grown, "\n  ", drawing(), flush=True); results[-1]["grown"], results[-1]["drawing"] = grown, drawing()
    task("25 stop and close", "Stop drawing now and close this.", lambda t: not any("excalidraw" in p["url"] for p in chrome.pages()), 10, "1-2 s")


def film():
    global allowed
    allowed |= {"Finder", "QuickTime Player"}
    folder = OUT / "video test"; (folder / "Videos").mkdir(parents=True, exist_ok=True)
    if not (folder / "Videos" / "Concert.mp4").exists():
        (folder / "Videos" / "Concert.mp4").write_bytes((OUT.parent / "Videos" / "Concert.mp4").read_bytes())
    subprocess.run(["/usr/bin/open", str(folder)]); time.sleep(1.5)
    def player():
        pid = next((int(p) for p in subprocess.run(["pgrep", "-x", "QuickTime Player"], capture_output=True, text=True).stdout.split()), 0)
        return AX.AXUIElementCopyAttributeValue(AX.AXUIElementCreateApplication(pid), "AXWindows", None)[1] or [] if pid else []
    task("26 open the video", "Go into the Videos folder, open the Concert video and make it full screen.", lambda t: any(AX.AXUIElementCopyAttributeValue(w, "AXFullScreen", None)[1] for w in player()), 25, "7 s")
    time.sleep(1)
    def at() -> float:
        """Where the film stands, in seconds: he is on the stage from 36 to 54."""
        todo = list(player()[:1])
        while todo:
            e = todo.pop(0)
            if AX.AXUIElementCopyAttributeValue(e, "AXRole", None)[1] == "AXSlider": return float(AX.AXUIElementCopyAttributeValue(e, "AXValue", None)[1] or 0)
            todo += list(AX.AXUIElementCopyAttributeValue(e, "AXChildren", None)[1] or [])
        return -1.0

    def found(t) -> bool:
        if state["live"].busy() or not 36 <= (here := at()) <= 54: return False
        time.sleep(0.4); return at() == here  # (paused)
    task("27 find him", "Find the spot where the man with sunglasses is on stage, and pause it there.", found, 60, "18-30 s", needs=player); print(f"   the film stands at {at():.1f} s", flush=True); time.sleep(1)
    task("28 close both", "Close this and close the Finder window.", lambda t: re.search("[⚡🧠] close the Finder", said_since(t)) and not player() and not finder_windows(), 20, "8 s", needs=player)  # (behind a film on the full screen no Finder window is told of)


def over_head(name: str, x: int) -> bool:
    """Is this name written above the head that is there? (The heads begin 319 points below the top of the screen.)"""
    return any(name in str(i.get("text", "")).lower() and abs(i["x"] - x) < 110 and 130 < i["y"] < 335 for i in pen())


def booth():
    page("booth.html"); b = partial(chrome.js, "booth.html"); throw = lambda: b("dispatchEvent(new KeyboardEvent('keydown',{key:'r'}))")
    photos = lambda: int(re.search(r"\d+", b("document.getElementById('n').textContent") or "0").group())
    task("29 labels and scores", "This is Luke on the left, put a label above his head. And this is Ryan on the right. Also give us a score of zero.", lambda t: over_head("luke", 524) and over_head("ryan", 944) and "0" in words_on_screen(), 20, "1-2 s each")
    print("   labels:", [(i.get("text"), round(i["x"]), round(i["y"])) for i in pen() if i.get("text")], flush=True)
    task("30 photo if Luke wins", "If Luke wins at rock paper scissors, take a photo, without a countdown.", lambda t: not state["live"].busy(), 15)
    time.sleep(1.5); throw(); time.sleep(6)  # Luke loses this one
    lost = photos(); throw(); t = time.monotonic()  # and wins this one
    while photos() == lost and time.monotonic() - t < 14: time.sleep(0.05)
    note = b("document.getElementById('n').textContent"); fine = lost == 0 and photos() >= 1
    results.append({"task": "30b the photo", "ok": fine, "photos_when_he_lost": lost, "note": note, "video": "under 1 s after the throw"}); print(f"   {'✓' if fine else '✗'} photo: {note}; when he lost: {lost}", flush=True); picture("30b")
    n = photos()
    task("31 again, and draw", "Do it again, and also draw the winning move on the screen.", lambda t: not state["live"].busy(), 20)
    time.sleep(1.5); before = len(pen()); throw(); t = time.monotonic()
    while (photos() == n or len(pen()) <= before) and time.monotonic() - t < 16: time.sleep(0.05)
    drawn = round(time.monotonic() - t, 1); time.sleep(2); fine = photos() == n + 1 and len(pen()) > before
    results.append({"task": "31b photo and drawing", "ok": fine, "seconds": drawn, "note": b("document.getElementById('n').textContent"), "pen": words_on_screen(), "video": "photo under 1 s, drawing 2-4 s"}); print(f"   {'✓' if fine else '✗'}", results[-1], flush=True); picture("31b")
    task("32 close it", "Clear the drawings and close this window.", lambda t: not pen() and not any("booth" in p["url"] for p in chrome.pages()), 12)


def clock():
    page("https://excalidraw.com/", "!!document.querySelector('canvas')")
    chrome.js("excalidraw.com", "localStorage.clear();location.reload()"); time.sleep(2.5)
    count = lambda: len(drawing())
    task("34 a square", "Draw a big square in the middle.", lambda t: any(e["type"] == "rectangle" and e["w"] > 300 and e["h"] > 300 and abs(e["w"] - e["h"]) < 12 for e in full()), 20, "5 s")
    task("35 zoom in", "Zoom in on the canvas.", lambda t: not state["live"].busy() and ("⚡" in reply(t) or "💬" in reply(t) or "·" in reply(t)), 12, "1 s")
    task("37 school clock", "Now draw a clock in it, something like you would see in a school.", lambda t: any(e["type"] == "ellipse" and e["w"] > 220 for e in full()) and len([1 for e in full() if re.fullmatch(r"\d{1,2}", (e.get("text") or "").strip())]) <= 12, 25, "1-2 s until the circle")
    numbers = lambda: {x.strip() for _, x in drawing()} >= {str(i) for i in range(1, 13)}
    task("38 numbers", "It should have numbers.", lambda t: numbers() and not on_marks() and len([1 for e in full() if re.fullmatch(r"\d{1,2}", (e.get("text") or "").strip())]) == 12, 25, "8-9 s"); print("   numbers on the marks:", on_marks(), flush=True)
    n = count()
    task("39 hands", "Add an hour hand and a minute hand, and make them show the current time.", lambda t: right_time() and not state["live"].busy(), 25, "5-10 s"); print("   hands:", hands(), flush=True)
    task("40 ideas", "Show me some ideas on the screen for making this more like a Swiss railway clock.", lambda t: len(pen()) > 0, 25, "5 s, 8 s until complete")
    print("   on the screen:", words_on_screen(), flush=True); was = {e["group"] for e in full()}
    ideas = lambda: sum(len(i.get("items", [])) for i in pen())
    ticked = lambda: sum(bool(x.get("done")) for i in pen() for x in i.get("items", [])); changed = lambda: len({e["group"] for e in full()} - was)
    task("41 do them, tick off", "Put those ideas into the drawing, and tick them off on the list as you go.", lambda t: ticked() == ideas() > 1 and changed() >= 2 and not beside(was) and not only_named(was) and not state["live"].busy(), 60, "27-30 s")
    print(f"   ticked {ticked()} of {ideas()}, really changed {changed()}, beside the clock: {beside(was)[:4]}", flush=True)
    task("43 more polish", "Is there anything else we could do to make it look more polished?", lambda t: not state["live"].busy(), 25, "about 8 s"); was_hands, n = hands(), count(); digits = lambda: len([1 for e in full() if re.fullmatch(r"\d{1,2}|[IVX]+", e.get("text") or "")]); had = digits()  # (Haiku's own ideas may do without some)
    # looked at after 61 of 61 on 2026-12-24: the hands were two black blocks, the marks of the hours gone, and it counted as done
    shaped = lambda: len(hands()) >= 2 and sorted(h[1:] for h in hands()) != sorted(h[1:] for h in was_hands) and all(h[2] <= max(.3 * h[1], 6) for h in hands())
    def marks():  # thin lines, or filled shapes of five points (2026-12-24: twelve bold blocks counted as no marks): (how thick, how long)
        for e in full():
            if e["type"] != "line": continue
            q = e["points"]; one = (e["thick"], math.dist(*q)) if len(q) == 2 else tuple(sorted((math.dist(q[0], q[1]), math.dist(q[1], q[2])))) if len(q) == 5 and math.dist(q[0], q[-1]) < 2 else (0, 99)
            if one[1] < 45: yield one
    hour_marks = lambda: (lambda all: any(len([1 for m in all if m[k] > 1.35 * min(n[k] for n in all)]) >= 4 for k in (0, 1)))(list(marks()))  # bolder or longer than the rest
    was_marks = list(marks()); stay = lambda: not was_marks or all(max(m[k] for m in marks()) >= .85 * max(m[k] for m in was_marks) for k in (0, 1))  # (the thick bars of the hours were thin lines after it, 2026-12-25)
    task("44 ticks and hands", "Add the minute ticks and refine the hand shapes.", lambda t: len([1 for e in full() if e["type"] == "line"]) >= 58 and digits() >= had and shaped() and hour_marks() and stay() and not state["live"].busy(), 40, "13-15 s"); print("   hands:", was_hands, "->", hands(), flush=True)
    task("45 second hand", "Keep the clock on the current time, but make the second hand move.", lambda t: any("second" in str(i) for i in pen()) and len(hands()) == (0 if all(any(f"{n} hand" in str(i) for i in pen()) for n in ("hour", "minute")) else 2), 30, "17 s until it moved")  # (the one that stood still is gone; or all three move)
    print("   hands in the page:", hands(), flush=True)
    time.sleep(2); picture("45 later")
    task("46 hang up", "Okay, hang up.", lambda t: not state["voice"].listening, 5, "1 s")
    state["voice"].listening = True; sd.PEN.clear()


def names():
    """Not one of the video's tasks: a name near the start of a long dictation that is heard better at the end is put right (it had stayed "Andru")."""
    page("mail.html"); m = partial(chrome.js, "mail.html"); m("(document.getElementById('box').style.display='block',document.getElementById('text').focus(),1)"); time.sleep(0.6)
    said = "Hello Andru, it has been a while since we caught up. I would love to show you something new that we are working on. It is really exciting"; right = said.replace("Andru", "Andrew") + "."
    text = lambda: (m(BODY) or "").replace("\u00a0", " ").strip(); job = state["live"].begin_typing(False)
    for n in range(20, len(said) + 6, 6): job.update(said[:n]); time.sleep(0.03)
    end = time.monotonic() + 4
    while text() != said and time.monotonic() < end: time.sleep(0.03)
    first = text() == said; t = time.monotonic(); job.update(right, done=True)
    while text() != right and time.monotonic() < t + 4: time.sleep(0.02)
    took = time.monotonic() - t; ok = first and text() == right
    results.append({"task": "name heard better at the end", "ok": ok, "seconds": round(took, 2), "note": repr(text()), "video": ""}); print(f"   {'✓' if ok else '✗'} name heard better at the end  {took:.2f} s  {text()!r}", flush=True)
    picture("name")


def editor():
    page("editor.html"); e = partial(chrome.js, "editor.html"); value = lambda k: e(f"S.values.{k}")
    task("49 playhead and cut", "Put the playhead at fifteen minutes fifty seconds and cut there.", lambda t: [950, 1800] in (e("S.seqs[0].clips") or []), 25)
    task("50 new sequence", "Take what we just cut and move it to a new sequence.", lambda t: e("S.seqs.length") == 2, 20, "5 s")
    task("51a zoom in", "Zoom in on Danny a little bit.", lambda t: 100 < (value("scale") or 100) <= 200, 20, "4-5 s"); was = value("scale") or 100
    task("51b ten more", "Go ten more.", lambda t: value("scale") == was + 10, 15, "4-5 s")
    task("52a saturation", "I want to play with the saturation.", asked, 15, "asks for a value")
    task("52b at 130", "Put it at one hundred and thirty.", lambda t: value("saturation") == 130, 15, "2 s")
    task("53a exposure", "Put the exposure at one.", lambda t: value("exposure") == 1, 15)
    task("53b go back", "No, I don't like that, go back.", lambda t: value("exposure") == 0 and value("saturation") == 130, 15, "1-2 s")
    task("54 audio", "Raise Steve's audio by two.", lambda t: value("steve") == 2, 15)
    task("55 export", "Export this and title it I love me.", lambda t: any(x.lower().strip(" .") == "i love me" for x in e("S.exported") or []), 20, "5 s")
    task("56 open that clip", "Open that clip and play it.", lambda t: e("S.playing"), 15, "2-3 s")


SPOKEN_MOVES = " ".join(f"{m} [[slnc 520]]" for m in MOVES)
NOTE = ("Make the subject Blackbird. [[slnc 300]] Then write: Hello Andrew, it has been a while since we caught up. [[slnc 200]] I would love to show you something new that we are working on. "
        "[[slnc 200]] It is really exciting.")
TALK = ("So, this is how our assistant works. It has three parts that all work at the same time. [[slnc 700]] The first part is speed. [[slnc 400]] The second part is that it understands sound. [[slnc 400]] "
        "And the third part is that it understands video. [[slnc 900]] For the speed, the model, the network and the app on your Mac all have to be fast. [[slnc 700]] If one of them is slow, everything is slow. "
        "[[slnc 900]] The sound goes from your microphone straight into the model. [[slnc 700]] And the video is a stream of your desktop, which also goes into the model. [[slnc 900]] "
        "What comes out of the model are clicks and key presses on your Mac.")


def main_loop(handle, haiku, notify_to=None):
    printer = Lines(OUT / "blackbird.log"); live = sd.Live(handle, haiku, printer)
    voice = sd.Voice(live, printer); live.voice = voice; voice.muted = True; voice.listening = True
    state.update(live=live, voice=voice, haiku=haiku); sd.Watches.log = staticmethod(printer.only_log)
    if notify_to is not None: notify_to["line"] = printer.line
    threading.Thread(target=sd.warm_reader, daemon=True).start()
    end = time.monotonic() + 25
    while time.monotonic() < end and not getattr(haiku.haiku, "proc", None): time.sleep(0.1)
    time.sleep(5)  # its first prompt is being read
    try:
        for name in ACTS:
            print(f"\n════ {name}", flush=True); sd.PEN.clear(); acts[name]()
            end = time.monotonic() + 12  # what was said last is heard and done before the next act begins
            while time.monotonic() < end and (time.monotonic() < state["until"] + 1.0 or live.busy()): time.sleep(0.05)
            live.stop(quiet=True); live.standing = None; sd.cancel_watches(); sd.PEN.clear(); close_page(); time.sleep(0.5)
    except Exception:
        import traceback; traceback.print_exc()
    finish()


acts = {f.__name__: f for f in (write, game, mail, diagram, film, booth, clock, editor, names)}
if __name__ == "__main__":
    texts = re.findall(r'task\("[^"]+", "([^"]+)"', Path(__file__).read_text()) + re.findall(r'\("\d+\w? [^"]+", "([^"]+)", \d+\)', Path(__file__).read_text()) + [SPOKEN_MOVES, NOTE, TALK]
    with ThreadPoolExecutor(6) as pool: FILES = dict(zip(texts, pool.map(record, texts)))
    if "--record" in ACTS: print(len(FILES), "recorded"); os._exit(0)
    class Quiet(SimpleHTTPRequestHandler):
        def log_message(self, *a): pass
    threading.Thread(target=ThreadingHTTPServer(("127.0.0.1", PORT), partial(Quiet, directory=str(HERE / "video"))).serve_forever, daemon=True).start()
    sd.chime = lambda *a: None; sd.live_main = main_loop
    shutil.rmtree(OUT / "profile", ignore_errors=True)  # the drawings and settings of the run before
    chrome.start(PAGE + "blank.html")
    if HIDDEN:  # nothing but web pages may open: no app of yours
        shim = OUT / "bin" / "open"; shim.write_text(shim.read_text().replace('exec /usr/bin/open "$@"', 'exit 1'))
    allowed |= {"Google Chrome"}
    threading.Thread(target=bring_chrome, daemon=True).start(); to_front(chrome.proc.pid); time.sleep(1.0)
    threading.Thread(target=guard, daemon=True).start()
    sd.main()
