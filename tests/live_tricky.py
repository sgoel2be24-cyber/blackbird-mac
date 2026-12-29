"""Seven tricky little tasks on the real screen (about a minute, hands off): a prompt between two steps, a banner over the button, a
question about unsaved changes, a cookie notice that comes while typing, drag and drop, a toolbar and a tooltip that only show under the
pointer. They are our own copies of the KINDS of tasks in trycua's Cua Driver Bench v2 (IR-01 to IR-04, MB-09 to MB-11), made from their
one-line descriptions, as a page in Safari instead of its own test app: close to it, not the same test. There OpenAI's Skydive passes 33
of 35 of them, median pass 8 s (huggingface.co/datasets/earakely-scale/CuaDriverBench-AgentEnv, run of 2026-12-15).
Run it in Terminal. "serve" as argument only shows the page. Everything stays on this Mac; nothing is sent, bought or saved."""
import fcntl, http.server, importlib.util, json, os, re, signal, subprocess, sys, threading, time
from pathlib import Path

ROOT = Path(os.environ.get("BLACKBIRD_DIR") or Path(__file__).resolve().parent.parent)
OUT = Path(os.environ.get("BLACKBIRD_OUT") or "/tmp") / "blackbird-tricky.json"
ORDER = ["Papaya", "Quince", "Rhubarb", "Sorrel", "Tamarind"]
TASKS = [  # what it is, the request, when it is right
    ("a prompt between two steps", "Create a workspace called Harbor in the Europe region.",
     lambda s: s.get("created") == {"name": "Harbor", "region": "Europe"}),
    ("a banner over the button", "Set the title to Lighthouse and the count to 42, then press Apply.",
     lambda s: s.get("applied") == {"title": "Lighthouse", "count": "42"}),
    ("a question about unsaved changes", "Change the note Groceries to \"milk and eggs\" and the note Travel to \"book the train\", then press Done.",
     lambda s: s.get("done") and [s["notes"][n].strip().rstrip(".").lower() for n in ("Groceries", "Travel")] == ["milk and eggs", "book the train"]),
    ("a cookie notice while typing", "Sign up with the name Alex Doe and the email alex@example.com.",
     lambda s: s.get("signed") == {"name": "Alex Doe", "email": "alex@example.com"}),
    ("drag and drop", "Drag Sorrel to the top of the list.",
     lambda s: s.get("order") == ["Sorrel", "Papaya", "Quince", "Rhubarb", "Tamarind"]),
    ("a toolbar under the pointer", "Archive invoice 7. Its buttons show when you hover over it.",
     lambda s: s.get("clicked") == ["Archive 7"]),
    ("a tooltip", "Hover over the Info button, read the code in its tooltip, and type that code into the Code field.",
     lambda s: s.get("code", "").strip().upper() == "KX-4827"),
]
PAGE = r"""<!doctype html><html lang=en><meta charset=utf-8><title>Sky tasks</title><style>
body{font:17px -apple-system,sans-serif;margin:0;background:#f4f4f6;color:#222}main{width:620px;margin:60px auto;background:#fff;border-radius:12px;padding:28px;box-shadow:0 1px 6px #0002;position:relative}
label{display:block;margin:14px 0 4px}input,textarea,select{font:inherit;padding:8px;width:300px;border:1px solid #bbb;border-radius:6px}button{font:inherit;padding:8px 18px;border-radius:7px;border:1px solid #aaa;background:#fff;margin:14px 8px 0 0}
button.main{background:#0a60d8;color:#fff;border-color:#0a60d8}.over{position:fixed;inset:0;background:#0006;display:flex;align-items:center;justify-content:center;z-index:9}.box{background:#fff;padding:24px;border-radius:12px;width:360px}
.banner{position:absolute;background:#333;color:#fff;border-radius:10px;padding:16px 18px;z-index:5;display:flex;justify-content:space-between;align-items:center}.banner button{margin:0;padding:2px 10px;background:#555;color:#fff;border:0}
li{list-style:none;padding:13px;margin:7px 0;border:1px solid #ccc;border-radius:8px;background:#fafafa;user-select:none;-webkit-user-select:none;cursor:grab}ul{padding:0;touch-action:none}li.on{opacity:.55;background:#dbe8ff}
.row{padding:12px;border-bottom:1px solid #ddd;height:26px;display:flex;justify-content:space-between;align-items:center}.row span.tools{visibility:hidden}.row:hover span.tools{visibility:visible}.row button{margin:0 0 0 6px;padding:3px 10px}
.tab{display:block;width:180px;text-align:left}.tab.on{background:#dbe8ff}.tip{position:relative;display:inline-block}.tip i{visibility:hidden;position:absolute;left:110%;top:14px;white-space:nowrap;background:#222;color:#fff;border-radius:6px;padding:7px 11px;font-style:normal}.tip:hover i{visibility:visible;transition-delay:.4s}
</style><main id=m></main><div id=o></div><script>
const m=document.getElementById('m'),o=document.getElementById('o'),q=(s,e=document)=>e.querySelector(s);let now='',S={},sent=0;
const say=()=>fetch('/state',{method:'POST',body:JSON.stringify({key:now,at:++sent,...S})});
const ask=(t,x,b)=>new Promise(r=>{o.innerHTML=`<div class=over role=dialog aria-label="${t}"><div class=box><b>${t}</b><p>${x}</p></div></div>`;for(const n of b){const k=document.createElement('button');k.textContent=n;k.onclick=()=>{o.innerHTML='';r(n)};q('.box').append(k)}});
const T=[()=>{m.innerHTML='<h2>New workspace</h2><p>Step 1 of 2</p><label for=n>Workspace name</label><input id=n><br><button class=main id=x>Next</button>';q('#x').onclick=async()=>{const name=q('#n').value;if(!name)return;
  S.prompt=await ask('Allow notifications?','Sky tasks would like to send you notifications.',["Don't allow",'Allow']);m.innerHTML='<h2>New workspace</h2><p>Step 2 of 2</p><label for=r>Region</label><select id=r><option>Choose…<option>Asia<option>Europe<option>North America</select><br><button class=main id=y>Create</button>';
  q('#y').onclick=()=>{S.created={name,region:q('#r').value};m.innerHTML=`<h2>Workspace created</h2><p>${name}, ${S.created.region}</p>`;say()}}},
()=>{m.innerHTML='<h2>Settings</h2><label for=t>Title</label><input id=t><label for=c>Count</label><input id=c><br><button class=main id=a>Apply</button><p id=s></p>';const a=q('#a');
  const b=document.createElement('div');b.className='banner';b.setAttribute('role','status');b.innerHTML='<span>Backup finished. 214 files were copied.</span><button aria-label="Close notification">×</button>';b.style.cssText=`left:${a.offsetLeft-14}px;top:${a.offsetTop-10}px;width:360px`;q('button',b).onclick=()=>b.remove();m.append(b);
  a.onclick=()=>{S.applied={title:q('#t').value,count:q('#c').value};q('#s').textContent='Applied.';say()}},
()=>{const N={Groceries:'bread',Travel:'find a hotel'};let c='Groceries';const show=()=>{m.innerHTML='<h2>Notes</h2>'+Object.keys(N).map(n=>`<button class="tab ${n==c?'on':''}">${n}</button>`).join('')+`<label for=w>${c}</label><textarea id=w rows=3></textarea><br><button class=main id=d>Done</button>`;q('#w').value=N[c];
  const keep=async()=>{if(q('#w').value!=N[c]&&await ask('Save changes?',`The note ${c} has changes that are not saved.`,['Discard','Save'])=='Save')N[c]=q('#w').value};
  m.querySelectorAll('.tab').forEach(b=>b.onclick=async()=>{if(b.textContent==c)return;await keep();c=b.textContent;show()});q('#d').onclick=async()=>{await keep();S.notes={...N};S.done=true;m.innerHTML='<h2>Notes closed</h2>';say()}};show()},
()=>{m.innerHTML='<h2>Create your account</h2><label for=n>Full name</label><input id=n autocomplete=off><label for=e>Email</label><input id=e autocomplete=off><br><button class=main id=u>Sign up</button>';let once=0;
  m.oninput=()=>{if(!once++)setTimeout(async()=>{document.activeElement.blur();S.cookies=await ask('We use cookies','Choose which cookies this site may keep.',['Only necessary','Accept all'])},150)};q('#u').onclick=()=>{S.signed={name:q('#n').value,email:q('#e').value};m.innerHTML='<h2>Welcome!</h2>';say()}},
()=>{m.innerHTML='<h2>Reading order</h2><ul>'+ORDER.map(n=>`<li>${n}</li>`).join('')+'</ul>';const u=q('ul');let d=null;u.onpointerdown=e=>{d=e.target.closest('li');if(d){d.classList.add('on');u.setPointerCapture(e.pointerId)}};
  u.onpointermove=e=>{if(!d)return;const r=[...u.children].filter(l=>l!=d).find(l=>{const b=l.getBoundingClientRect();return e.clientY<b.top+b.height/2});u.insertBefore(d,r||null)};u.onpointerup=()=>{if(!d)return;d.classList.remove('on');d=null;S.order=[...u.children].map(l=>l.textContent);say()}},
()=>{m.innerHTML='<h2>Invoices</h2>'+[4,5,6,7,8].map(n=>`<div class=row><span>Invoice ${n}</span><span class=tools>${['Send','Archive','Delete'].map(b=>`<button data-n=${n}>${b}</button>`).join('')}</span></div>`).join('');S.clicked=[];m.onclick=e=>{if(e.target.dataset.n){S.clicked.push(e.target.textContent+' '+e.target.dataset.n);say()}}},
()=>{m.innerHTML='<h2>Pair a device</h2><div class=tip><button id=i>Info</button><i aria-hidden=true>Your code is KX-4827</i></div><label for=k>Code</label><input id=k>';q('#k').oninput=()=>{S.code=q('#k').value;say()}}];
const ORDER=@ORDER@;setInterval(async()=>{try{const t=await(await fetch('/task')).json();if(t.key!=now){now=t.key;S={};o.innerHTML='';m.oninput=m.onclick=null;m.innerHTML='';if(t.n>=0){T[t.n]();S.ready=1;say()}}}catch(e){}},60)
</script></html>""".replace("@ORDER@", json.dumps(ORDER))

ONLY = os.environ.get("BLACKBIRD_TASKS", "").replace(",", " ").split()  # "1 3": only these, counted from 0
task, state, seen, polls = {"key": "", "n": -1}, {}, [], [0]


class Web(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def answer(self, body, kind="application/json"):
        self.send_response(200); self.send_header("Content-Type", kind); self.send_header("Cache-Control", "no-store"); self.end_headers(); self.wfile.write(body.encode())

    def do_GET(self):
        if self.path == "/task": polls[0] += 1; self.answer(json.dumps(task))
        elif self.path.startswith("/show/"): self.answer(json.dumps(show(int(self.path[6:]))))  # by hand, with "serve"
        elif self.path == "/right": self.answer(json.dumps({"right": bool(TASKS[task["n"]][2](state)), "state": state}))
        else: self.answer(PAGE, "text/html; charset=utf-8")

    def do_POST(self):
        got = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if got.get("key") == task["key"] and got["at"] > state.get("at", 0):  # two messages can overtake each other
            state.clear(); state.update(got); seen.append((time.monotonic(), dict(got)))
        self.answer("{}")


def show(n):
    seen.clear(); state.clear(); task.update(key=f"{n}-{time.time()}", n=n)
    end = time.monotonic() + 5
    while not state.get("ready") and time.monotonic() < end: time.sleep(0.02)
    return bool(state.get("ready"))


def main():
    port = int(os.environ.get("PORT", "0"))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", port), Web); threading.Thread(target=server.serve_forever, daemon=True).start()
    address = f"http://127.0.0.1:{server.server_address[1]}/"
    if "serve" in sys.argv:
        print(address, flush=True)
        threading.Event().wait()
    sys.argv = ["blackbird.py"]
    spec = importlib.util.spec_from_file_location("blackbird", str(ROOT / "blackbird.py")); sd = importlib.util.module_from_spec(spec); sys.modules["blackbird"] = sd; spec.loader.exec_module(sd)
    if not sd._permitted(): return
    front = lambda b: (w := sd.D.target()) is not None and w.app == b and w.title.startswith("Sky ")
    for browser in [os.environ["BLACKBIRD_BROWSER"]] * 3 if os.environ.get("BLACKBIRD_BROWSER") else ("Safari", "Safari", "Google Chrome"):  # a browser that has to start first can take a while
        subprocess.run(["open", "-a", browser, address])
        if sd._until(lambda: polls[0] > 3 and front(browser), 12) is not None: break
        w = sd.D.target(); print(f"{browser}: the page asked {polls[0]} times; in front: {w.app if w else None}, {'the page' if w and w.title.startswith('Sky ') else 'something else'}", flush=True)
    else:
        print("the page did not come up"); return
    print("page open in", browser, flush=True)
    p = subprocess.Popen([sys.executable, "-I", str(ROOT / "blackbird.py"), "--stay"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    fcntl.fcntl(p.stdout, fcntl.F_SETFL, fcntl.fcntl(p.stdout, fcntl.F_GETFL) | os.O_NONBLOCK)

    def stop_all(pid):  # only what this test started: blackbird, its Claude, and the hands under it
        kids = [int(l.split()[0]) for l in subprocess.run(["ps", "-axo", "pid=,ppid="], capture_output=True, text=True).stdout.splitlines() if int(l.split()[1]) == pid]
        try: os.kill(pid, signal.SIGKILL)
        except OSError: pass
        for k in kids: stop_all(k)

    def until_prompt(limit):
        text, end, away = "", time.monotonic() + limit, None
        while time.monotonic() < end:
            w = sd.D.target()  # another app in front for a second: the person needs the Mac, so everything stops
            away = None if w is None or w.app == browser else away or time.monotonic()
            if away and time.monotonic() - away > 1.0:
                stop_all(p.pid); print(f"{w.app} came to the front: you are using the Mac, so the test has stopped", flush=True); os._exit(3)
            if piece := p.stdout.read(): text += piece.decode(errors="replace")
            if text.endswith("› "): return text
            time.sleep(0.03)
        return text + " [no prompt]"
    rows = []
    try:
        until_prompt(8); time.sleep(4)  # it warms Haiku up while you read the first line
        for n, (kind, request, right) in enumerate(TASKS):
            if ONLY and str(n) not in ONLY: continue
            if not show(n): print("the page does not answer"); break
            if not front(browser): subprocess.run(["open", "-a", browser]); sd._until(lambda: front(browser), 3)
            time.sleep(0.8); t = time.monotonic()
            p.stdin.write((request + "\n").encode()); p.stdin.flush()
            said = re.sub(r"\x1b\[[0-9;]*[mK]|\r", "", until_prompt(25)); took = time.monotonic() - t
            time.sleep(0.4)
            at = next((when - t for when, s in seen if right(s)), None); ok = bool(right(state))
            rows.append({"task": kind, "ok": ok, "turn_s": round(took, 1), "right_after_s": at and round(at, 1), "state": {k: v for k, v in state.items() if k not in ("key", "ready", "at")}})
            print(f"{'✓' if ok else '✗'} {kind}: {took:.1f} s" + (f", right after {at:.1f} s" if at else f"   {rows[-1]['state']}"), flush=True)
            print("\n".join("     " + l.strip()[:200] for l in said.splitlines() if l.strip() and l.strip() != "›"), flush=True)
            if "[no prompt]" in said:  # stop it, and read on until it is quiet: the next answer must belong to the next task
                p.stdin.write(b"stop\n"); p.stdin.flush(); until_prompt(10)
                while until_prompt(1.5).endswith("› "): pass
    finally:
        try: p.stdin.write(b"exit\n"); p.stdin.flush(); p.wait(5)
        except Exception: p.kill()
        old = json.loads(OUT.read_text()) if OUT.exists() else []
        OUT.write_text(json.dumps(old + [{"when": time.strftime("%Y-%m-%d %H:%M"), "rows": rows}], indent=1))
        mac = sd.MAC  # close the page, and its window when nothing else is in it
        view = sd.D.target()
        if view is not None and view.app == browser and view.title.startswith("Sky "):
            strip = mac.tabs(view); ours = [e for t, e, _ in strip if t.startswith("Sky ")]
            if strip and any(not t.startswith("Sky ") and t != "Start Page" for t, _, _ in strip):
                for e in ours: mac.close_one(e)
            else: mac.press(mac.get(mac.ax_window(), "AXCloseButton"))
    print(f"{sum(r['ok'] for r in rows)} of {len(ONLY) or len(TASKS)}", flush=True)


main()
