"""The window's page in any browser, with a real blackbird behind it that only says what it would do (--dry-run):
python tests/window_page.py, then open http://localhost:8757. For looking at the page without the app; everything stays on this Mac."""
import http.server, json, os, queue, subprocess, sys, threading
from pathlib import Path

ROOT, PORT = Path(__file__).resolve().parent.parent, int(os.environ.get("PORT") or 8757)
SHIM = b"""window.webkit={messageHandlers:{sky:{postMessage:m=>fetch('/send',{method:'POST',body:JSON.stringify(m)})}}};
new EventSource('/events').onmessage=e=>{const go=()=>window.sky?sky.event(JSON.parse(e.data)):setTimeout(go,20);go()};"""
TYPES = {".html": "text/html", ".js": "text/javascript", ".css": "text/css"}
proc = subprocess.Popen([sys.executable, "-I", str(ROOT / "blackbird.py"), "--app", "--dry-run"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
seen, lock = [], threading.Condition()


def emit(line):
    with lock:
        seen.append(line)
        lock.notify_all()


def read():
    for line in proc.stdout:
        emit(line.strip())


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/events":
            self.send_response(200); self.send_header("Content-Type", "text/event-stream"); self.end_headers()
            at = len(seen)
            for first in ({"kind": "mode", "full": "small" not in self.headers.get("Referer", "")}, {"kind": "backend", "up": True}, {"kind": "ready"},
                          {"kind": "permissions", "accessibility": True, "screen": True, "microphone": True}):
                self.wfile.write(f"data: {json.dumps(first)}\n\n".encode())
            proc.stdin.write('{"do":"hello"}\n')
            try:
                while True:
                    with lock:
                        lock.wait_for(lambda: len(seen) > at, 5)
                        lines, at = seen[at:], len(seen)
                    self.wfile.write("".join(f"data: {line}\n\n" for line in lines).encode() or b": still here\n\n"); self.wfile.flush()
            except OSError:
                return
        if path == "/shim.js":
            return self.answer(SHIM, ".js")
        file = ROOT / "window" / (Path(path).name or "index.html")
        if not file.is_file():
            return self.send_error(404)
        data = file.read_bytes()
        if file.suffix == ".html":  # the page allows only its own scripts, so the stand-in for the app comes as one
            data = data.replace(b"img-src 'self'", b"img-src 'self'; connect-src 'self'").replace(b'<script src="app.js"', b'<script src="shim.js"></script>\n<script src="app.js"')
        self.answer(data, file.suffix)

    def answer(self, data, kind):
        self.send_response(200); self.send_header("Content-Type", TYPES.get(kind, "text/plain")); self.send_header("Cache-Control", "no-store"); self.end_headers(); self.wfile.write(data)

    def do_POST(self):
        message = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        if self.path == "/pretend":  # events a dry run does not have: tests send them here
            emit(json.dumps(message))
        elif message.get("app") == "full":
            emit(json.dumps({"kind": "mode", "full": message["on"]}))
        elif "do" in message:
            proc.stdin.write(json.dumps(message) + "\n")
        self.answer(b"", ".js")


threading.Thread(target=read, daemon=True).start()
print(f"http://localhost:{PORT}  (?small for the small window)", flush=True)
try:
    http.server.ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
finally:
    proc.stdin.close()
