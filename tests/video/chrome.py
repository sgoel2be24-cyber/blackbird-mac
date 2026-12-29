"""A Chrome of the test's own (empty profile, so your tabs, logins and drawings stay out of it), and a look into its pages."""
import base64, json, os, socket, struct, subprocess, time, urllib.request
from pathlib import Path

BINARY = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"


class Chrome:
    def __init__(self, folder: Path, port: int = 9371) -> None:
        self.folder, self.port, self.proc = folder, port, None

    def flags(self) -> list[str]:
        return [f"--user-data-dir={self.folder / 'profile'}", f"--remote-debugging-port={self.port}", "--no-first-run", "--no-default-browser-check", "--disable-sync",
                "--window-position=0,40", "--window-size=1470,900", "--force-renderer-accessibility", "--disable-features=Translate"]

    def start(self, url: str) -> None:
        shim = self.folder / "bin" / "open"
        shim.parent.mkdir(parents=True, exist_ok=True)
        shim.write_text(f"""#!/bin/zsh
# only for the test: web addresses go to the test's own Chrome
for a in "$@"; do case "$a" in
  http://*|https://*) curl -s -g -X PUT "http://127.0.0.1:{self.port}/json/new?$a" >/dev/null; echo front >> '{self.folder}/front'; exit 0;;
  *"Google Chrome.app") echo front >> '{self.folder}/front'; exit 0;;
esac; done
exec /usr/bin/open "$@"
""")
        shim.chmod(0o755)
        os.environ["PATH"] = f"{shim.parent}:{os.environ['PATH']}"
        self.proc = subprocess.Popen([BINARY, *self.flags(), url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        end = time.monotonic() + 15
        while time.monotonic() < end:
            if self.pages():
                return
            time.sleep(0.1)
        raise RuntimeError("the test's Chrome did not start")

    def pages(self) -> list[dict]:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/json/list", timeout=2) as r:
                return [p for p in json.load(r) if p["type"] == "page"]
        except OSError:
            return []

    def js(self, part_of_url: str, code: str, wait: float = 3.0):
        """What this JavaScript gives in the page whose address has these letters (None: no such page, or it failed)."""
        page = next((p for p in self.pages() if part_of_url in p["url"]), None)
        if page is None:
            return None
        host, path = page["webSocketDebuggerUrl"].removeprefix("ws://").split("/", 1)
        name, port = host.split(":")
        try:
            with socket.create_connection((name, int(port)), timeout=wait) as s:
                s.sendall(f"GET /{path} HTTP/1.1\r\nHost: {host}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: {base64.b64encode(os.urandom(16)).decode()}\r\nSec-WebSocket-Version: 13\r\n\r\n".encode())
                f = s.makefile("rb")
                while f.readline().strip():
                    pass
                body = json.dumps({"id": 1, "method": "Runtime.evaluate", "params": {"expression": code, "returnByValue": True, "awaitPromise": True}}).encode()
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
                            return answer.get("result", {}).get("result", {}).get("value")
        except (OSError, ValueError, struct.error):
            return None

    def stop(self) -> None:
        if self.proc is not None and self.proc.poll() is None:
            self.proc.terminate()  # our own process, with only the test's pages
            try:
                self.proc.wait(8)
            except subprocess.TimeoutExpired:
                self.proc.kill()
