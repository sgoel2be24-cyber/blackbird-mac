"""A stand-in for the screen: a hidden Chrome that blackbird clicks, types and reads in, so that the tasks can be tried while the Mac is locked or in
use. Everything else is real: hearing, cutting into parts, the quick commands, Haiku and its tools. (tests/live_video.py --hidden)

Loaded by the test (install), and once more as blackbird's MCP server (python stand_in.py --mcp)."""
import base64, importlib.util, io, json, os, re, socket, struct, sys, threading, time, urllib.request, zlib
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
WIDE, HIGH, PID = 1470, 890, 424242


class Page:
    """The page in front of that Chrome, by its debugging port."""

    def __init__(self, port: int) -> None:
        self.port = port

    def front(self) -> dict | None:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/json/list", timeout=2) as r:
                return next((p for p in json.load(r) if p["type"] == "page"), None)
        except OSError:
            return None

    def call(self, method: str, wait: float = 6.0, **params):
        page = self.front()
        if page is None:
            return {}
        host, path = page["webSocketDebuggerUrl"].removeprefix("ws://").split("/", 1)
        name, port = host.split(":")
        with socket.create_connection((name, int(port)), timeout=wait) as s:
            s.sendall(f"GET /{path} HTTP/1.1\r\nHost: {host}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: {base64.b64encode(os.urandom(16)).decode()}\r\nSec-WebSocket-Version: 13\r\n\r\n".encode())
            f = s.makefile("rb")
            while f.readline().strip():
                pass
            body = json.dumps({"id": 1, "method": method, "params": params}).encode()
            mask, n = os.urandom(4), len(body)
            head = bytes([0x81]) + (bytes([0x80 | n]) if n < 126 else bytes([0x80 | 126]) + struct.pack(">H", n) if n < 65536 else bytes([0x80 | 127]) + struct.pack(">Q", n))
            s.sendall(head + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(body)))
            data = b""
            while True:
                a, b = f.read(2)
                n = b & 127
                n = struct.unpack(">H", f.read(2))[0] if n == 126 else struct.unpack(">Q", f.read(8))[0] if n == 127 else n
                data += f.read(n)
                if a & 0x80:
                    answer, data = json.loads(data), b""
                    if answer.get("id") == 1:
                        return answer.get("result", {})

    def js(self, code: str):
        return self.call("Runtime.evaluate", expression=code, returnByValue=True, awaitPromise=True, userGesture=True).get("result", {}).get("value")

    def close(self) -> None:
        if page := self.front():
            urllib.request.urlopen(f"http://127.0.0.1:{self.port}/json/close/{page['id']}", timeout=2).read()

    def picture(self, kind: str = "jpeg") -> bytes:
        return base64.b64decode(self.call("Page.captureScreenshot", format=kind).get("data") or "")


READ = r"""(()=>{const out=[],shown=e=>{const r=e.getBoundingClientRect(),s=getComputedStyle(e);return r.width>1&&r.height>1&&s.visibility!='hidden'&&s.display!='none'&&+s.opacity>.05&&r.bottom>0&&r.top<innerHeight&&r.right>0&&r.left<innerWidth};
const role=e=>{const t=e.tagName,r=e.getAttribute('role');if(r=='button'||t=='BUTTON')return'button';if(t=='A'&&e.href)return'link';if(t=='INPUT')return({checkbox:'checkbox',radio:'radio',range:'slider',button:'button',submit:'button',color:'other'})[e.type]||'textbox';
if(t=='TEXTAREA'||r=='textbox')return'textbox';if(t=='SELECT')return'combobox';if(/^(tab|menuitem|switch|checkbox|radio|slider|link)$/.test(r||''))return r;if(r=='option')return'listitem';if(e.isContentEditable&&!(e.parentElement&&e.parentElement.isContentEditable))return'textbox';return null};
const name=(e,r)=>(e.getAttribute('aria-label')||(e.labels&&e.labels[0]&&e.labels[0].innerText)||e.placeholder||e.title||(r=='textbox'||r=='combobox'?'':e.innerText)||'').trim().replace(/\s+/g,' ').slice(0,200);
const walk=(e,inside)=>{if(out.length>300||!e.tagName||/^(SCRIPT|STYLE|NOSCRIPT|OPTION)$/.test(e.tagName))return;const r=role(e),b=e.getBoundingClientRect(),box=[b.x|0,b.y|0,b.width|0,b.height|0];
if(r&&shown(e)){const v=r=='combobox'?(e.selectedOptions[0]||{}).text:r=='textbox'?(e.value??e.innerText):null;out.push({role:r,name:name(e,r),value:v||null,box,enabled:!e.disabled,focused:document.activeElement==e,checked:e.checked??null});const own=(e.innerText||'').trim();if(e.getAttribute('aria-label')&&own&&own.length<9&&r=='button')out.push({role:'text',name:own,value:null,box,enabled:true,focused:false,checked:null});if(r!='textbox')inside=true;else return}
else if(!inside&&shown(e)){const t=[...e.childNodes].filter(n=>n.nodeType==3).map(n=>n.data).join(' ').trim().replace(/\s+/g,' ');if(t)out.push({role:'text',name:t.slice(0,300),value:null,box,enabled:true,focused:false,checked:null})}
for(const c of e.children)walk(c,inside);if(e.shadowRoot)for(const c of e.shadowRoot.children)walk(c,inside)};walk(document.body,false);return {title:document.title||location.host+location.pathname,elements:out}})()"""
# what the keys do in a text, by Chrome's own names
MOVES = {"cmd+down": "MoveToEndOfDocument", "cmd+up": "MoveToBeginningOfDocument", "cmd+shift+down": "MoveToEndOfDocumentAndModifySelection", "cmd+shift+up": "MoveToBeginningOfDocumentAndModifySelection",
         "cmd+left": "MoveToLeftEndOfLine", "cmd+right": "MoveToRightEndOfLine", "cmd+shift+left": "MoveToLeftEndOfLineAndModifySelection", "cmd+shift+right": "MoveToRightEndOfLineAndModifySelection",
         "alt+left": "MoveWordLeft", "alt+right": "MoveWordRight", "alt+shift+left": "MoveWordLeftAndModifySelection", "alt+shift+right": "MoveWordRightAndModifySelection",
         "left": "MoveLeft", "right": "MoveRight", "up": "MoveUp", "down": "MoveDown", "shift+left": "MoveLeftAndModifySelection", "shift+right": "MoveRightAndModifySelection",
         "shift+up": "MoveUpAndModifySelection", "shift+down": "MoveDownAndModifySelection", "end": "MoveToEndOfLine", "home": "MoveToBeginningOfLine", "cmd+a": "SelectAll", "cmd+z": "Undo",
         "backspace": "DeleteBackward", "alt+backspace": "DeleteWordBackward", "cmd+backspace": "DeleteToBeginningOfLine", "cmd+u": "ToggleUnderline", "cmd+b": "ToggleBold", "cmd+i": "ToggleItalic"}
KEYS = {"enter": ("Enter", 13), "return": ("Enter", 13), "tab": ("Tab", 9), "esc": ("Escape", 27), "escape": ("Escape", 27), "backspace": ("Backspace", 8), "delete": ("Backspace", 8), "space": (" ", 32),
        "left": ("ArrowLeft", 37), "up": ("ArrowUp", 38), "right": ("ArrowRight", 39), "down": ("ArrowDown", 40), "home": ("Home", 36), "end": ("End", 35), "pageup": ("PageUp", 33), "pagedown": ("PageDown", 34)}
WORDS = r"""(words,nth,what)=>{const t=document.activeElement&&document.activeElement.isContentEditable?document.activeElement:[...document.querySelectorAll('[contenteditable=true]')].sort((a,b)=>b.innerText.length-a.innerText.length)[0];if(!t)return 0;t.focus();
const r=new RegExp(words.trim().split(/\s+/).map(w=>w.replace(/[^\w]/g,'\\$&')).join('\\s*'),'ig'),all=[];const w=document.createTreeWalker(t,4);let n;while(n=w.nextNode())for(const m of n.data.matchAll(r))all.push([n,m.index,m[0].length]);
const pick=(n,a,l)=>{const s=getSelection(),g=document.createRange();g.setStart(n,a);g.setEnd(n,a+l);s.removeAllRanges();s.addRange(g)};
if(what){for(let i=0;;i++){const w=document.createTreeWalker(t,4);let n,k=0,hit=null;while(n=w.nextNode())for(const m of n.data.matchAll(r))if(k++==i)hit=[n,m.index,m[0].length];if(!hit)break;pick(...hit);if(!document.queryCommandState(what))document.execCommand(what)}getSelection().collapseToEnd();return all.length}
if(nth>all.length||!all.length)return 0;pick(...all[nth>0?nth-1:all.length-1]);return all.length}"""
PARAGRAPH = r"""(nth,single)=>{const t=document.activeElement&&document.activeElement.isContentEditable?document.activeElement:document.querySelector('[contenteditable=true]');t.focus();let lines=[],cur=[],gap=false;
const add=l=>{l.gap=gap;gap=false;lines.push(l)};
const go=n=>{if(n.nodeType==3){if(n.data.trim())cur.push(n)}else if(n.tagName=='BR'){if(cur.length)add(cur);else gap=true;cur=[]}else{const block=/^(DIV|P|LI|H\d)$/.test(n.tagName);if(block&&cur.length){add(cur);cur=[]}for(const c of n.childNodes)go(c);if(block&&cur.length){add(cur);cur=[]}}};
for(const c of t.childNodes)go(c);if(cur.length)add(cur);if(!single&&lines.some((l,n)=>n&&l.gap))lines=lines.reduce((all,l,n)=>{if(!n||l.gap)all.push([...l]);else all[all.length-1].push(...l);return all},[]);const l=lines[nth>0?nth-1:lines.length-1];if(!l)return 0;const s=getSelection(),g=document.createRange();g.setStart(l[0],0);g.setEnd(l[l.length-1],l[l.length-1].data.length);s.removeAllRanges();s.addRange(g);return lines.length}"""
CHOOSE = r"""(item,where)=>{const p=s=>(s||'').toLowerCase().replace(/[^\w]+/g,' ').trim(),l=[...document.querySelectorAll('select')],e=l.find(e=>p(e.getAttribute('aria-label'))==p(where))||l.find(e=>p(e.getAttribute('aria-label')).includes(p(where)));if(!e)return'no list';
const o=[...e.options].find(o=>p(o.text)==p(item))||[...e.options].find(o=>p(o.text).startsWith(p(item)));if(!o)return'no item (there is: '+[...e.options].map(o=>o.text).join(', ')+')';e.focus();e.value=o.value;e.dispatchEvent(new Event('input',{bubbles:true}));e.dispatchEvent(new Event('change',{bubbles:true}));return'ok'}"""


class Hands:
    """Mouse and keyboard of the hidden page."""
    cursor_speed = 0.0
    stop = SimpleNamespace(stopped=False)

    def __init__(self, page: Page) -> None:
        self.page = page

    def mouse(self, kind: str, x: float, y: float, clicks: int = 1, button: str = "left", held: bool = False, flags: int = 0) -> None:
        self.page.call("Input.dispatchMouseEvent", type=kind, x=x, y=y, clickCount=clicks, button=button if kind != "mouseMoved" or held else "none", buttons=1 if held or kind == "mousePressed" else 0, modifiers=flags)

    def click(self, x: int, y: int, button: str = "left", double: bool = False) -> None:
        self.mouse("mouseMoved", x, y)
        for n in range(1, 3 if double else 2):
            self.mouse("mousePressed", x, y, n, button)
            self.mouse("mouseReleased", x, y, n, button)

    def move(self, x: int, y: int) -> None:
        self.mouse("mouseMoved", x, y)

    def type_text(self, text: str) -> None:
        self.page.call("Input.insertText", text=text)

    def scroll(self, direction: str, amount: int = 5) -> None:
        dx, dy = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}[direction]
        self.page.call("Input.dispatchMouseEvent", type="mouseWheel", x=WIDE / 2, y=HIGH / 2, deltaX=dx * amount * 60, deltaY=dy * amount * 60)

    def press_keys(self, keys) -> None:
        keys = [{"command": "cmd", "option": "alt", "control": "ctrl", "return": "enter", "escape": "esc"}.get(k.lower(), k.lower()) for k in keys]
        if keys == ["cmd", "w"]:
            return self.page.close()
        if keys == ["cmd", "t"]:
            urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{self.page.port}/json/new?about:blank", method="PUT"), timeout=2).read(); return
        if keys == ["cmd", "r"]:
            self.page.call("Page.reload"); return
        *held, key = keys
        flags = sum({"alt": 1, "ctrl": 2, "cmd": 4, "shift": 8}.get(k, 0) for k in held)
        order = [k for k in ("cmd", "ctrl", "alt", "shift") if k in held]
        name, code = KEYS.get(key, (key.upper() if "shift" in held and len(key) == 1 else key, ord(key.upper()) if len(key) == 1 else 0))
        event = {"key": name, "code": name if key in KEYS else (f"Key{key.upper()}" if key.isalpha() and len(key) == 1 else f"Digit{key}" if key.isdigit() else {"=": "Equal", "-": "Minus", "+": "Equal", ",": "Comma", ".": "Period", "/": "Slash"}.get(key, "")), "windowsVirtualKeyCode": code, "modifiers": flags}
        if command := MOVES.get("+".join([*order, key])):
            event["commands"] = [command]
        written = "\r" if name == "Enter" else name if len(name) == 1 and not flags & 7 else ""
        self.page.call("Input.dispatchKeyEvent", type="keyDown" if written else "rawKeyDown", **event, **({"text": written} if written else {}))
        self.page.call("Input.dispatchKeyEvent", type="keyUp", **{k: v for k, v in event.items() if k != "commands"})


class Desk:
    """In the place of blackbird's Desktop."""

    def __init__(self, page: Page) -> None:
        self.page, self.actuator = page, Hands(page)
        self.known_high = 0
        self.last_look, self.last_look_pid, self.last_look_t, self.last_input_t, self.last_shot, self.web_tree_on = {}, 0, 0.0, 0.0, None, set()
        self.windows = SimpleNamespace(windows=lambda: [w] if (w := self.target()) else [], _marked=lambda: [(w, False)] if (w := self.target()) else [], target=self.target, activate=lambda w: None)
        self.runtime = SimpleNamespace(get_actuator=lambda: self.actuator, windows=self.windows)
        self.reader = SimpleNamespace(on_page=9)
        self.seen = SimpleNamespace(on_page=9, numbers=[])

    def high(self) -> int:
        if not self.known_high:  # (a hidden window keeps some of its height for bars nobody sees)
            self.known_high = int(self.page.js("innerHeight") or 0)
        return self.known_high or HIGH

    def target(self):
        page = self.page.front()
        if page is None:
            return None
        title = page.get("title") or page["url"].split("://")[-1]
        return SimpleNamespace(id=zlib.crc32(page["id"].encode()) % 10**6, pid=PID, app="Google Chrome", title=title, box=(0, 0, WIDE, self.high()), focused=True, launcher=False, own=False)

    def snapshot(self, max_elements: int = 3000, timeout_s: float = 2.0, window=None):
        from localdive.a11y.types import Element, Snapshot
        read = self.page.js(READ) or {"title": "", "elements": []}
        return Snapshot("Google Chrome", read["title"], tuple(Element(i + 1, e["role"], e["name"], e["value"], tuple(e["box"]), e["enabled"], e["focused"], e["checked"]) for i, e in enumerate(read["elements"])), "stand-in")

    def focus_target(self) -> None: pass
    def focus_home(self) -> bool: return True
    def home_focused(self) -> bool: return False
    def only_panels_before(self, window) -> bool: return False
    def ensure_web_tree(self, window) -> str: return ""


def install(sd, port: int):
    page = Page(port)
    desk = sd.D = Desk(page)
    M, moved = sd.MAC, {"t": time.time(), "picture": b""}

    def shot(max_side: int):
        from PIL import Image
        from localdive.perception.screen import downscale
        if not (data := page.picture()):
            return None
        image = Image.open(io.BytesIO(data)).convert("RGB")
        image, factor = downscale(image, max_side)
        desk.last_shot = (factor, (0, 0), 1.0)
        return image, factor, (0, 0), 1.0
    active = lambda code: bool(page.js(f"(()=>{{const e=document.activeElement;return !!e&&({code})}})()"))
    field = "e.isContentEditable||e.tagName=='TEXTAREA'||e.tagName=='INPUT'&&!/^(button|checkbox|radio|range|color|submit)$/.test(e.type)"
    sd.live_shot, sd.may_control, sd.screen_locked, sd.focused_pid, sd.wait_keyboard = shot, lambda: True, lambda: False, lambda: PID, lambda *a: True
    for name in ("mac_notification", "prepare_browsers", "warm_reader", "read_spot"):
        setattr(sd, name, lambda *a, **k: None)
    sd._locate_by_picture = lambda *a, **k: {"ok": False, "error": "nothing like that is on the page"}
    sd.LIVE = SimpleNamespace(alive=lambda: True, quiet=lambda pid, s: time.time() - moved["t"] >= s or True, changed_since=lambda pid, t: True, app=lambda pid: {}, get=lambda: {"screen": True})
    M.dialog = M.cover = lambda *a, **k: None
    M.view, M.close_panel, M.tooltip, M.menu_open, M.quitting, M.read_ahead = lambda: "", lambda: False, lambda *a: "", lambda pid: False, lambda: False, lambda *a: None
    M.in_text_field, M.in_a_field = lambda: active(field), lambda pid: active(field)
    M.in_message_body = lambda: active("e.isContentEditable")
    M.in_search_field = lambda: active("e.type=='search'||/search/i.test(e.placeholder||e.ariaLabel||'')")
    M.number_there = lambda *a: M._figures(page.js("(e=>e&&e.tagName=='INPUT'?e.value:'')(document.activeElement)"))  # ("00:00" too, like the real one)
    M.number_fields = lambda: [(M.plain(e.name), e) for e in desk.snapshot().elements if e.visible and e.role == "textbox"]
    M.number_field = lambda name: next((e for e in desk.snapshot().elements if e.visible and e.role == "textbox" and M.plain(e.name) == M.plain(name)), None)

    was: dict = {}  # (going back to the number before, much simpler than the real one)
    M.put_back = lambda low: [sd.Step("put it back", lambda: number(was["name"], was["value"]))] if was and re.search(r"\bgo back$|^undo", low) else None
    M.before_cursor = lambda: page.js("(()=>{const e=document.activeElement,s=getSelection();if(e&&e.value!==undefined)return e.value[(e.selectionStart||0)-1]||null;"
                                      "return s.isCollapsed&&s.anchorNode&&s.anchorNode.nodeType==3?s.anchorNode.data[s.anchorOffset-1]||null:null})()")

    M.stands_there = lambda text: page.js("(()=>{const e=document.activeElement,s=getSelection();if(!s.rangeCount||!s.isCollapsed)return '';if(e&&e.value!==undefined)return e.value.slice(0,e.selectionStart||0);"
                                          "const r=s.getRangeAt(0).cloneRange();r.setStart(e,0);return r.toString()})()").replace("\u00a0", " ").endswith(text)

    def number(name: str, value: str, by: bool = False) -> None:
        if name:
            if (e := M.number_field(name)) is None: raise LookupError(f"no field {name!r}")
            desk.actuator.click(*e.center)
        was.update(name=name, value=page.js("document.activeElement.value"))
        if by: value = f"{float(was['value']) + float(value):g}"
        for keys in (["cmd", "a"], value, ["tab"], ["shift", "tab"]): desk.actuator.type_text(keys) if isinstance(keys, str) else desk.actuator.press_keys(keys)
    M.set_number, M.keys_arrived, M.all_selected = number, lambda *a: None, lambda *a: None
    M.begins_there = lambda text: page.js(f"(e=>e&&e.tagName=='INPUT'&&e.value.trim().length>2&&e.selectionEnd-e.selectionStart<e.value.length&&{json.dumps(text.strip().lower())}.startsWith(e.value.trim().toLowerCase()))(document.activeElement)") is True
    M.select_all = lambda: desk.actuator.press_keys(["cmd", "a"])
    M.known_menus, M.held_keys = lambda pid: [], lambda: 0

    def flags(keys: int) -> int:
        return sum(bit for mask, bit in ((1 << 19, 1), (1 << 18, 2), (1 << 20, 4), (1 << 17, 8)) if keys & mask)
    held = [False]

    def mouse(what: str, x: float, y: float, clicks: int = 1, right: bool = False, flags_: int = 0, **k) -> None:
        kind = {"move": "mouseMoved", "drag": "mouseMoved", "down": "mousePressed", "up": "mouseReleased"}[what]
        held[0] = what in ("down", "drag")
        desk.actuator.mouse(kind, x, y, clicks, "right" if right else "left", what == "drag", flags(k.get("flags", flags_)))
    M.mouse = mouse

    def words(said: str, nth: int = 1) -> None:
        if not page.js(f"({WORDS})({json.dumps(said)},{nth},'')"):
            raise LookupError("that is in no text field here")

    def style(said: str, key: str) -> None:
        if not page.js(f"({WORDS})({json.dumps(said)},1,{json.dumps({'u': 'underline', 'b': 'bold', 'i': 'italic'}[key])})"):
            raise LookupError("that is in no text field here")
        desk.actuator.press_keys(["cmd", "down"])  # as the real one does

    def paragraph(nth: int, lines: bool = False) -> None:
        if not page.js(f"({PARAGRAPH})({nth},{json.dumps(lines)})"):
            raise LookupError("this text has fewer paragraphs")

    def choose(item: str, where: str) -> None:
        if (said := page.js(f"({CHOOSE})({json.dumps(item)},{json.dumps(where)})")) != "ok":
            raise LookupError(f"{said} for {item!r} in {where!r}")
    M.writing_place = lambda pid=None: "Message body" if active("e.isContentEditable") else None
    M.paragraphs_here = lambda pid=None: (lambda t: [t[a:b] for a, b in M._paragraphs(t)])(page.js("document.activeElement.isContentEditable?document.activeElement.innerText:''") or "")  # counted as select counts them
    M.gap_here = lambda pid=None: M._gap(page.js("document.activeElement.isContentEditable?document.activeElement.innerText:''") or "", lasting=False)
    M.select_words, M.style_words, M.select_paragraph, M.choose = words, style, paragraph, choose

    def paste(text: str) -> None:
        if "excalidraw" in (desk.target().title or "").lower() or "excalidraw" in (page.front() or {}).get("url", ""):
            page.js("(()=>{const d=new DataTransfer();d.setData('text/plain'," + json.dumps(text) + ");document.dispatchEvent(new ClipboardEvent('paste',{clipboardData:d,bubbles:true,cancelable:true}))})()")
        else:
            page.js(f"document.execCommand('insertText',false,{json.dumps(text)})")
    sd.paste_text = paste

    def no(*a, **k):
        raise LookupError("not in this test")
    M.quit_app = M.close_finder = sd.BLENDER.start = no
    sd.BLENDER.scene = lambda *a: ""

    class Eyes(sd.Eyes):
        def start(self) -> bool:
            self.proc = object(); self.status.update(ax=True, screen=True)
            threading.Thread(target=self._watch, daemon=True).start()
            return True

        def close(self) -> None: self.proc = None
        def tell(self, command: str) -> None: pass
        def fresh(self): return None

        def _watch(self) -> None:
            while self.proc is not None:
                time.sleep(0.12)
                if sd.WATCHES_DIR.exists() and any(sd.WATCHES_DIR.glob("*.json")):
                    if (data := page.picture()) != moved["picture"]:
                        moved.update(t=time.time(), picture=data)
                        self.frames.append((time.time(), 0.2, [(0, 0, WIDE, HIGH)]))
                        for listener in list(self.listeners): listener({"e": "frame"})
    sd.Eyes = Eyes
    sd.MCP_CONFIG = json.dumps({"mcpServers": {"blackbird": {"command": sys.executable, "args": ["-I", str(Path(__file__).resolve()), "--mcp", str(port)], "env": {"BLACKBIRD_MAIN": str(os.getpid()), "BLACKBIRD_PEN": "off"}}}})
    return page


if __name__ == "__main__" and "--mcp" in sys.argv:
    port = int(sys.argv[-1])
    sys.argv = ["blackbird.py", "--mcp"]
    spec = importlib.util.spec_from_file_location("blackbird", str(HERE.parent.parent / "blackbird.py"))
    sd = importlib.util.module_from_spec(spec); sys.modules["blackbird"] = sd; spec.loader.exec_module(sd)
    install(sd, port)
    sd.main()
