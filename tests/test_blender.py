"""Blender drawing, without a window: starts its own Blender in the background and draws through the bridge.
Nothing on screen; nothing is saved outside a temporary folder. Skipped when Blender is not installed."""
import json, os, socket, subprocess, sys, tempfile, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
BLENDER = "/Applications/Blender.app/Contents/MacOS/Blender"
good = bad = 0


def check(name, ok, detail=""):
    global good, bad
    good, bad = good + bool(ok), bad + (not ok)
    print(("  ✓ " if ok else "  ✗ ") + name + ("" if ok else f"   {str(detail)[:400]}"))


if not Path(BLENDER).exists():
    print("Blender is not installed: skipped\n0 passed, 0 failed")
    sys.exit(0)

box = Path(tempfile.mkdtemp(prefix="sky", dir="/tmp"))
env = os.environ | {"BLACKBIRD_BLENDER_SOCKET": str(box / "b.sock"), "BLACKBIRD_BLENDER_LOOP": "75", "BLACKBIRD_DESKTOP": str(box)}
proc = subprocess.Popen([BLENDER, "--background", "--factory-startup", "--python", str(HERE.parent / "blackbird-blender.py")],
                        env=env, stdin=subprocess.DEVNULL, stdout=open(box / "log", "w"), stderr=subprocess.STDOUT)
t0 = time.monotonic()
while not (box / "b.sock").exists() and time.monotonic() - t0 < 30:
    time.sleep(0.05)
conn = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
conn.connect(str(box / "b.sock"))
lines = conn.makefile("r")


def ask(**what):
    conn.sendall((json.dumps(what) + "\n").encode())
    return json.loads(lines.readline()) if what["op"] != "part" else None


def run(code):
    return ask(op="run", code=code)


try:
    check("the socket is yours alone", (box / "b.sock").stat().st_mode & 0o077 == 0, oct((box / "b.sock").stat().st_mode))
    check("answers", ask(op="ping")["ok"])
    check("knows an untouched start scene", ask(op="scene")["start"])

    # ---- ways out that must stay shut
    for name, code in {
        "import os": "import os", "import subprocess": "import subprocess", "from os import system": "from os import system",
        "open a file": "open('/etc/passwd')", "eval": "eval('1')", "exec": "exec('1')", "__import__": "__import__('os')",
        "builtins": "__builtins__", "dunder class": "().__class__", "globals of a helper": "add.__globals__",
        "module loader": "math.__loader__", "private module": "random._os", "from-import dunder": "from math import __loader__",
        "from-import private": "from random import _os", "submodule": "import collections._sys",
        "getattr dunder": "getattr(add, '__glo' + 'bals__')", "setattr dunder": "setattr(add, '__code__', 1)",
        "generator frame": "g = (x for x in [1])\ng.gi_frame", "traceback frame": "try:\n    1/0\nexcept Exception as e:\n    e.__traceback__",
        "class": "class A: pass", "match on attributes": "match add:\n    case object(__globals__=g): pass",
        "bpy.utils": "bpy.utils.execfile('/tmp/x.py')", "bpy.app.handlers": "bpy.app.handlers", "bpy.app.timers": "bpy.app.timers.register(play)",
        "preferences": "bpy.context.preferences", "libraries": "bpy.data.libraries.load('/tmp/x.blend')", "text blocks": "bpy.data.texts.new('x')",
        "image load": "bpy.data.images.load('/etc/hosts')", "image save": "bpy.data.images.new('x', 8, 8).save()",
        "driver": "add('cube').driver_add('location')", "ops.wm": "bpy.ops.wm.quit_blender()", "ops.wm by getattr": "getattr(bpy.ops, 'wm').quit_blender()",
        "ops.script": "bpy.ops.script.python_file_run(filepath='/tmp/x.py')", "ops.text": "bpy.ops.text.run_script()",
        "ops.preferences": "bpy.ops.preferences.addon_enable(module='x')", "ops.export": "bpy.ops.export_scene.gltf(filepath='/tmp/x')",
        "ops render to file": "bpy.ops.render.render(write_still=True)", "hidden filepath": "bpy.ops.object.select_all(**{'filepath': '/tmp/x'})",
        "render path": "bpy.context.scene.render.filepath = '/tmp/x'", "clipboard": "bpy.context.window_manager.clipboard",
        "path_resolve": "bpy.data.path_resolve('texts')", "import bpy.utils": "import bpy.utils", "real bpy through mathutils": "import mathutils.__init__",
        "format frame is only text": "x = '{0.__class__}'.format(1)\nx.__class__",
    }.items():
        got = run(code)
        check(f"refused: {name}", not got["ok"] and any(w in got["error"] for w in ("not allowed", "not defined")), got)
    check("refused scripts took nothing away; only the start scene's cube and lamp are gone", [o.split(" (")[0] for o in ask(op="scene")["objects"]] == ["Camera"], ask(op="scene"))
    run('light("point", (2, 2, 2))'); run('add("cube", (0, 0), 1)')
    check("a lamp you have stays", any("(light)" in o for o in ask(op="scene")["objects"]), ask(op="scene"))
    run("clear()")

    # ---- drawing
    got = run("""
body = add("sphere", size=2, color="snow", name="Body")
middle = add("sphere", size=1.4, color="snow", on=body, name="Middle")
head = add("sphere", size=1, color="snow", on=middle, name="Head")
move([middle], by=(0, 0, -0.25)); move([head], by=(0, 0, -0.4))
for x in (-0.18, 0.18):
    add("sphere", (x, -0.45, 3.35), 0.12, "black", name="Eye")
add("cone", (0, -0.7, 3.2), (0.15, 0.15, 0.5), "orange", turn=(90, 0, 0), name="Nose")
""")
    names = [o.split(" (")[0] for o in got.get("objects", [])]
    check("a snowman", got["ok"] and {"Body", "Middle", "Head", "Eye", "Eye.001", "Nose"} <= set(names), got)
    check("rests on the ground", any(o.startswith("Body") and "0.0, 1.0)" in o for o in got["objects"]), got["objects"])
    check("the start cube is gone", "Cube" not in names, names)
    got = run("move(head, by=(0, 0, 1))\npaint('Body', 'red')\nprint(round(find('head').location.z, 1))")
    check("remembers names between requests", got["ok"] and got["printed"], got)
    got = run('for kind in ("ball", "box", "tube", "ring", "egg"): add(kind, size=0.2, name="Other")\nremove(*[o for o in drawing() if o.name.startswith("Other")])')
    check("other words for a shape: ball, box, tube", got["ok"], got)
    got = run('x = add("cube")\nadd("blob")\nadd("cone")')
    check("a mistake names its line and what is done", not got["ok"] and "line 2" in got["error"] and got["done"] == 1 and "cube sphere" in got["error"], got)
    got = run("def f(:\n  pass")
    check("a typing mistake is explained", not got["ok"] and "line 1" in got["error"], got)
    for kind in "cube sphere cylinder cone pyramid torus dome capsule roof plane circle monkey".split():
        got = run(f"clear()\no = add('{kind}', at=(1, 2), size=(2, 3, 1))\nprint(tuple(round(v, 1) for v in o.dimensions), round(o.location.x, 1))")
        want = "(2.0, 3.0, 0.0)" if kind in ("plane", "circle") else "(2.0, 3.0, 1.0)"
        check(f"{kind}: the size asked for", got["ok"] and got["printed"][0].startswith(want), got)
    got = run("""clear()
v = lathe([(0, 0), (0.6, 0), (0.8, 0.8), (0.3, 1.5), (0.5, 2)], color="teal", wall=0.05)
shape([(-1, 0), (1, 0), (0, 1.5)], "red", at=(3, 0, 0))
line([(0, 0, 0), (1, 0, 1), (2, 0, 0)], "blue", 0.1)
text("Hi", (0, 0, 3), color="gold", metal=1, rough=0.2)
a = add("cube", (6, 0), 2); b = add("cylinder", (6, 0, 1), (1, 1, 3)); cut(a, b)
c = copy(a, by=(3, 0, 0)); turn(c, 45); resize(c, 0.5)
animate(c, turn=(0, 0, 360), seconds=3)
light("sun"); sky("sky"); ground("grass"); camera()
import bmesh
from mathutils import Vector as V
m = bpy.data.meshes.new("raw"); print(len(a.data.vertices))
bpy.ops.mesh.primitive_cube_add(size=1, location=(0, 5, 0))""")
    check("vase, outline, line, text, carving, copy, animation, light, sky, plain bpy", got["ok"] and int(got["printed"][0]) > 50, got)

    got = run("""clear()
shape([(-8, 0), (8, 0), (8, 9), (-8, 9)], "orange", at=(0, 0, 0)); show(view="front")""")
    got = run("""shape([(-1, 1), (1, 1), (0, 4)], "white", at=(0, -0.2, 0)); cam = camera(); bpy.context.view_layer.update()
print([round(v, 1) for v in cam.matrix_world.to_3x3() @ Vector((0, 0, 1))], any(o.type == "LIGHT" for o in bpy.context.scene.objects))""")
    check("a flat picture stays seen from the front", got["ok"] and got["printed"][0].replace("-0.0", "0.0").startswith("[0.0, -1.0, 0.0]"), got)
    got = run("""clear(); add("cube", (0, 0), (0.2, 4, 1)); show(view="side"); print([round(v) for v in camera().rotation_euler.to_matrix() @ Vector((0, 0, 1))])
clear(); add("cube", (0, 0), (4, 0.2, 1)); show(view="side"); print([round(v) for v in camera().rotation_euler.to_matrix() @ Vector((0, 0, 1))])""")
    check("from the side: where it is widest", got["ok"] and got["printed"][0] == "[-1, 0, 0]" and got["printed"][1] == "[0, -1, 0]", got)

    got = run("""clear()
tall = add("cylinder", (0, 0, 5), (1, 1, 10), name="Tall")
cam = camera(); bpy.context.view_layer.update()
back = cam.matrix_world.inverted()
seen = [back @ (tall.matrix_world @ Vector(c)) for c in tall.bound_box]
r = bpy.context.scene.render; half = math.tan(cam.data.angle / 2)
print(max(max(abs(p.x / -p.z) / half, abs(p.y / -p.z) / (half * r.resolution_y / r.resolution_x)) for p in seen))""")
    check("the camera shows all of a tall drawing, and it fills the picture", got["ok"] and 0.85 < float(got["printed"][0]) <= 1.0, got)

    got = run("""clear()
head = add("sphere", (0, 0, 2), 1, name="Head2")
eye = add("sphere", to=head, at=(-0.4, -1, 0.3), size=0.1, name="Eye2")
nose = add("cone", to=head, at=(0, -1, 0), size=(0.1, 0.1, 0.4), name="Nose2")
print(round((eye.location - head.location).length, 2), round(eye.location.x, 2), eye.location.y < 0)
print(round(nose.location.y, 2), [round(v, 2) for v in nose.matrix_world.to_3x3() @ Vector((0, 0, 1))])
wheel = add("cylinder", (5, 0, 1), (0.6, 0.2, 0.6), turn=(90, 0, 0)); print([round(v, 2) for v in wheel.dimensions])""")
    check("parts stick to a surface, noses point out, wheels are round", got["ok"] and 0.5 <= float(got["printed"][0].split()[0]) <= 0.55 and got["printed"][0].endswith("True")
          and eval(got["printed"][1].split(" ", 1)[1])[1] < -0.9 and got["printed"][2] == "[0.6, 0.6, 0.2]", got)
    got = run("""clear()
base = add("sphere", (0, 0, 0.6), 1.2, name="Base"); mid = add("sphere", (0, 0, 1.8), 0.85, name="Mid"); hat = add("cylinder", (0, 0, 2.5), (0.6, 0.6, 0.3), name="Hat")
cloud = add("sphere", (3, 0, 6), 1, name="Cloud"); tree = add("cone", (4, 0), 2, name="Tree"); bird = add("cube", (0, 0, 2.9), 0.2, name="Bird", floating=True)""")
    got = run("print([round(find(n).location.z, 2) for n in ('Base', 'Mid', 'Hat', 'Cloud', 'Tree', 'Bird')])")
    z = eval(got["printed"][0])
    check("small gaps close, clouds and birds stay up", z[0] == 0.6 and 1.4 < z[1] < 1.63 and z[2] < 2.25 and z[3] == 6 and z[4] == 1 and z[5] == 2.9, z)

    got = run("""clear()
a = add("cube", (0, 0), 2, name="Low"); b = add("cube", on=a, size=1, name="High"); resize([a, b], 2)
print([round(v, 2) for v in (a.location.z, b.location.z, a.dimensions.x, b.dimensions.x)]); resize(drawing(), 0.5); print(round(b.location.z, 2), len(drawing()))""")
    check("several things grow as one", got["ok"] and got["printed"] == ["[2.0, 5.0, 4.0, 2.0]", "2.5 2"], got)

    # ---- written live
    run("clear()")
    whole = 'a = add("cube", name="One")\nfor i in range(2):\n    add("sphere", (i, 0), name="Two")\nadd("cone", name="Three")'
    ask(op="part", id=1, code=whole[:40])
    time.sleep(0.2)
    first = [o.split(" (")[0] for o in ask(op="scene")["objects"]]
    ask(op="part", id=1, code=whole[:70])
    time.sleep(0.2)
    then = [o.split(" (")[0] for o in ask(op="scene")["objects"]]
    check("the first thing shows while the rest is written", "One" in first and "Two" not in first, first)
    check("a loop waits until it is finished", "Two" not in then, then)
    got = run(whole)
    names = [o.split(" (")[0] for o in got["objects"]]
    check("nothing is drawn twice", got["ok"] and got["done"] == 3 and sum(n.startswith("One") for n in names) == 1 and sum(n.startswith("Two") for n in names) == 2, got)
    ask(op="part", id=1, code=whole + "\n")
    time.sleep(0.2)
    names = [o.split(" (")[0] for o in ask(op="scene")["objects"]]
    check("a late piece changes nothing", sum(n.startswith("One") for n in names) == 1, names)
    got = run('add("cube", name="Again")'); got = run('add("cube", name="Again")')
    check("asking twice draws twice", sum(o.startswith("Again") for o in got["objects"]) == 2, got["objects"])

    # ---- files: only new ones on the Desktop
    got = run('clear()\nadd("monkey", size=2, color="gold")\nsave("../../evil/name")')
    got2 = run('save("../../evil/name")')
    saved = sorted(p.name for p in box.glob("*.blend"))
    check("saves only on the Desktop, never over a file", got["ok"] and got2["ok"] and saved == ["evilname 2.blend", "evilname.blend"], (got, saved))
finally:
    conn.close()
    proc.terminate()
    proc.wait(10)
    import shutil
    if bad:
        print("log:", (box / "log").read_text()[-1500:])
    shutil.rmtree(box, ignore_errors=True)
print(f"{good} passed, {bad} failed")
sys.exit(bool(bad))
