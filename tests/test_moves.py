"""Movements in Blender, without a window: a figure moves at its joints, whole and on the ground.
Four background Blenders side by side, so that it takes a quarter of the time. Skipped without Blender."""
import json, os, re, socket, subprocess, sys, tempfile, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
BLENDER = "/Applications/Blender.app/Contents/MacOS/Blender"
good = bad = 0


def check(name, ok, detail=""):
    global good, bad
    good, bad = good + bool(ok), bad + (not ok)
    print(("  ✓ " if ok else "  ✗ ") + name + ("" if ok else f"   {str(detail)[:400]}"))


PARTS = 5
if len(sys.argv) < 2 and Path(BLENDER).exists():
    runs = [subprocess.Popen([sys.executable, "-I", __file__, str(k)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) for k in range(1, PARTS + 1)]
    said = [r.communicate(timeout=110)[0] for r in runs]
    print("\n".join(s.rsplit("\n", 2)[0] for s in said))
    sums = [re.search(r"(\d+) passed, (\d+) failed\s*$", s) for s in said]
    good, bad = sum(int(m.group(1)) for m in sums if m), sum(int(m.group(2)) if m else 1 for m in sums)
    print(f"{good} passed, {bad} failed")
    sys.exit(bool(bad))
PART = int(sys.argv[1]) if len(sys.argv) > 1 else 1
if PART == 5:  # figures as Haiku draws them, looked at from inside
    with tempfile.TemporaryDirectory(dir="/tmp") as box:
        said = subprocess.run([BLENDER, "--background", "--factory-startup", "--python-exit-code", "1", "--python", str(Path(__file__).resolve().with_name("figures_in_blender.py"))],
                              env=os.environ | {"BLACKBIRD_BLENDER_SOCKET": f"{box}/b.sock", "BLACKBIRD_DESKTOP": box}, capture_output=True, text=True, timeout=100, stdin=subprocess.DEVNULL)
    print("\n".join(l for l in (said.stdout + said.stderr).splitlines() if re.match(r"  [✓✗]|\d+ passed|\w*Error|  File", l)))
    sys.exit(0)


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
    # ---- movements: whole figures, at their joints
    MAN = """clear()
ground("grass")
body = add("cube", (0, 0, 1.25), (0.7, 0.4, 0.8), "blue", name="Torso")
head = add("sphere", on=body, size=0.42, color="skin", name="Head")
eyes = [add("sphere", to=head, at=(x, -1, 0.15), size=0.07, color="black", name="Eye") for x in (-0.35, 0.35)]
arms = [add("capsule", to=body, at=(x, 0, 0.6), size=(0.17, 0.17, 0.7), color="blue", name="Arm") for x in (-1, 1)]
hands = [add("sphere", to=a, at=(x, 0, 0), size=0.18, color="skin", name="Hand") for a, x in zip(arms, (-1, 1))]
for x in (-0.18, 0.18):
    leg = add("cylinder", (x, 0, 0.45), (0.22, 0.22, 0.8), "navy", name="Leg"); add("cube", (x, -0.06, 0.06), (0.22, 0.38, 0.12), "black", name="Shoe")"""

    DOG_AND_CAR = """clear()
ground("grass")
trunk = add("capsule", (0, 0, 0.75), (0.5, 0.5, 1.3), "brown", turn=(90, 0, 0))
nose = add("sphere", (0, -0.75, 1.15), 0.5, "brown")
for x in (-0.4, 0.4): add("sphere", to=nose, at=(x, -1, 0.4), size=0.08, color="black")
for x in (-0.15, 0.15):
    for y in (-0.42, 0.42): add("cylinder", (x, y, 0.28), (0.14, 0.14, 0.56), "brown")
chassis = add("cube", (5, 0, 0.6), (3, 1.4, 0.5), "red")
for x in (-0.95, 0.95):
    for y in (-0.7, 0.7): add("cylinder", (5 + x, y, 0.32), (0.64, 0.25, 0.64), "black", turn=(90, 0, 0), name="Wheel")"""

    def moments(frames=(1, 8, 17, 30, 41)):
        """Where every part is at some moments, and how low the lowest corner."""
        seen = []
        for k in frames:
            run(f"bpy.context.scene.frame_set({k})")
            got = run("print({o.name: [round(v, 3) for v in o.matrix_world.translation] for o in drawing()})\nprint(min((o.matrix_world @ Vector(c)).z for o in drawing() for c in o.bound_box))")
            seen.append((eval("".join(got["printed"][:1])) if got["ok"] and len(got["printed"][0]) < 300 else parts_at(), float(got["printed"][-1]) if got["ok"] else 9))
        return seen

    def parts_at():
        at = {}
        for part in ("Torso", "Head", "Eye", "Arm", "Arm.001", "Hand", "Hand.001", "Leg", "Leg.001", "Shoe", "Shoe.001"):
            got = run(f"print([round(v, 3) for v in bpy.data.objects[{part!r}].matrix_world.translation])")
            at[part] = eval(got["printed"][0])
        return at

    def far(a, b):
        return sum((x - y) ** 2 for x, y in zip(a, b)) ** 0.5
    run(MAN)
    still = parts_at()
    pairs = [("Arm", "Hand"), ("Arm.001", "Hand.001"), ("Head", "Eye"), ("Leg", "Shoe"), ("Leg.001", "Shoe.001")]
    if PART == 1:
        t0 = time.monotonic()
        got = run('do("him", "dance")')
        check("a dance is there at once", got["ok"] and time.monotonic() - t0 < 0.5, (got, time.monotonic() - t0))
        seen = moments()
        pairs = [("Arm", "Hand"), ("Arm.001", "Hand.001"), ("Head", "Eye"), ("Leg", "Shoe"), ("Leg.001", "Shoe.001")]
        off = max(abs(far(at[a], at[b]) - far(still[a], still[b])) for at, _ in seen for a, b in pairs)
        check("hands stay on the arms, eyes in the head, shoes on the legs", off < 0.01, off)
        check("it really dances", max(far(at["Hand"], still["Hand"]) for at, _ in seen) > 0.4 and max(far(at["Head"], still["Head"]) for at, _ in seen) > 0.05, seen)
        check("and stands on the ground", all(-0.06 < low < 0.3 for _, low in seen), [low for _, low in seen])
        # animals, cars
        run(DOG_AND_CAR)
        ask(op="called", names=["dog", "car"])
        got = run('do("the car", "drive")\nprint(len(figure("the car")), len(figure("the dog")))')
        check("a dog and a car are two figures, known by name", got["ok"] and got["printed"] == ["5 8"], got)
        run("bpy.context.scene.frame_set(1)")
        a = run("print(bpy.data.objects['Wheel'].delta_rotation_euler[:], chassis.delta_location[:])")
        run("bpy.context.scene.frame_set(10)")
        b = run("print(bpy.data.objects['Wheel'].delta_rotation_euler[:], chassis.delta_location[:])")
        check("the wheels turn as it drives", a["ok"] and a["printed"] != b["printed"], (a, b))

    if PART in (2, 3):
        for move in ("walk", "headstand", "kick", "flip", "sit", "breakdance", "wave", "crush")[PART - 2::2]:
            got = run(f'do("him", "{move}")')
            seen = moments((6, 20, 33))
            off = max(abs(far(at[a], at[b]) - far(still[a], still[b])) for at, _ in seen for a, b in pairs)
            check(f"{move}: whole and on the ground" if move != "crush" else "crush: in pieces, on the ground",
                  got["ok"] and (off < 0.01 if move != "crush" else off > 0.05) and all(low > -0.25 for _, low in seen), (got.get("error"), off, seen))
        got = run('stop("him")')
        at = parts_at()
        check("told to stop, it stands as it was drawn", all(far(at[p], still[p]) < 0.002 for p in still), {p: (at[p], still[p]) for p in still if far(at[p], still[p]) >= 0.002})
    if PART == 4:
        # changed while it moves
        run('do("him", "dance")')
        got = run('paint(head, "green")\nprint(sum(1 for o in drawing() if o.get("moves")))')
        check("a new colour does not stop the dance", got["ok"] and got["printed"] == ["12"], got)
        got = run('hat = add("cone", on=head, size=0.4, color="red", name="Hat")')
        gaps = []
        for k in (1, 8, 17, 30, 41):
            run(f"bpy.context.scene.frame_set({k})")
            gaps.append(float(run("print((hat.matrix_world.translation - head.matrix_world.translation).length)")["printed"][0]))
        check("a hat put on it while it dances stays on its head", got["ok"] and max(gaps) - min(gaps) < 0.01, gaps)
        got = run("for e in eyes: animate(e, turn=(0, 0, 360), seconds=1)")
        got = run('print(sorted({a for o in drawing() if o.get("moves") for a in [o["moves"].count("parts") + 10 * o["moves"].count("dance")]}))')
        check("eyes that roll do so while it dances", got["ok"] and got["printed"] == ["[12]"], got)
        # more than one
        ask(op="called", names=["men"])
        got = run('new = another("the man")\nprint(len(new))')
        check("one more, whole, beside it", got["ok"] and got["printed"] == ["13"] and sum(o.startswith("Torso") and "[man]" in o for o in got["objects"]) == 2, got)
        got = run("print(len({o['moved with'] for o in drawing() if o.get('moves')}))")
        check("and it dances along", got["printed"] == ["2"], got)
        for script in ('do("both men", "fight")', 'do(body, "hug", to=new)', 'do(body, "run", around=new)', 'do(body, ["walk", "wave", "flip"], to=(-3, 0))', 'do(body, "jump", to=(-3, 0))',
                       'animate(arms[0], turn=(0, 60, 0), back=True)\nanimate(body, to=(1, 1, 1.25), loop=False)', "for p in drawing(): animate(p, to=p.location + Vector((1, 0, 0)), back=True)",
                       "animate(hat, size=2, seconds=1, back=True)\nanimate(hat, turn=(0, 0, 90), start=1)", 'tempo(2)', 'do("him", "Dancing", speed=0.5)', 'do("them", "back flip")'):
            got = run(script)
            check(script[:60].replace("\n", " / "), got["ok"], got.get("error"))
        got = run("print(Torso.name, len(legs), shoe.name)")
        check("parts' names work like variables", got["ok"] and got["printed"] == ["Torso 4 Shoe"], got)
        got = run('do("the giraffe", "dance")')
        check("nobody is called that", not got["ok"] and "giraffe" in got["error"], got)
        got = run('do("him", "philosophy")')
        check("a movement it does not know is told, with those it knows", not got["ok"] and "headstand" in got["error"], got)
        run("clear()\nball = add('sphere', (0, 0, 1), 1, 'red')\nrest = [ball]")
        got = run("bpy.data.objects.remove(ball)\nadd('cube', on=ball, size=0.3)")
        check("put on a part that was removed: said so, and Blender lives", not got["ok"] and "removed" in got["error"], got)
        got = run("add('cube', on=ball, size=0.3)")
        check("... also in the next request", not got["ok"] and run("print(1)")["ok"], got)
        got = run("ground('grass')\nbody = add('cube', (0, 0, 1.1), (0.6, 0.35, 0.8), 'blue')\nleg = add('cylinder', at=(0.15, 0, -0.5), size=(0.2, 0.2, 0.9), color='navy')\nprint(round(leg.location.z, 2), round(bpy.data.objects['Ground'].location.z, 2))")
        check("a leg under the ground was counted from the body", got["ok"] and got["printed"][0].startswith("0.6 ") and got["printed"][0].endswith("0.0"), got)
        got = run("head = add('sphere', on=body, size=0.45, color='skin')\nhair = add('sphere', on=head, size=0.47, color='brown')\nprint(round(hair.location.z - head.location.z, 2), hair.location.y > head.location.y)")
        check("hair goes over the head, not on top of it", got["ok"] and 0 < float(got["printed"][0].split()[0]) < 0.2 and got["printed"][0].endswith("True"), got)
        got = run("ball2 = add('sphere', on=head, size=0.3)\nprint(round(ball2.location.z - head.location.z, 2))")
        check("a smaller ball rests on top", got["ok"] and float(got["printed"][0]) > 0.3, got)
        got = run("clear()\nbody = add('capsule', (2, 0, 1.15), (0.5, 0.35, 0.8), 'blue')\nhead = add('sphere', on=body, at=(2, 0, 1.75), size=0.4, color='skin')\n"
                  "hair = add('sphere', on=head, at=(2, 0, 1.95), size=(0.42, 0.42, 0.25), color='brown')\nprint(*[round(v, 1) for o in (head, hair) for v in (o.location.x, o.location.z)])")
        check("on= with the full place: it is not counted twice", got["ok"] and got["printed"][0].split()[0] == got["printed"][0].split()[2] == "2.0"
              and 1.6 < float(got["printed"][0].split()[1]) < 1.9 and 1.7 < float(got["printed"][0].split()[3]) < 2.0, got)
        got = run("""clear()
body = add("cube", (0, 0, 1.1), (0.6, 0.35, 0.8), "blue", bevel=0.05)
head = add("sphere", (0, 0, 2.05), 0.35, "tan", on=body)
hair = add("sphere", (0, 0.02, 2.2), 0.38, "brown", bevel=0.02)
eye = add("sphere", (-0.12, -0.33, 2.1), 0.05, "black", to=head)
lamp = add("sphere", (3, 0, 2.05), 0.3, "gold", floating=True)
print(*[round(o.location[i] - head.location[i], 2) for o in (hair, eye) for i in (1, 2)], round(head.location.z, 2), round(lamp.location.z, 2))""")
        at = [float(v) for v in got["printed"][0].split()] if got["ok"] else [9] * 6
        check("the head was let down on the body: hair and eyes went along (Haiku's own script)", 0 <= at[0] < 0.1 and 0.05 < at[1] < 0.25 and at[2] < -0.1 and abs(at[3]) < 0.12 and 1.6 < at[4] < 1.75, got)
        check("... and a lamp at that height did not", at[5] == 2.05, got)
        got = run("head = add('sphere', on=body, size=0.4)\nscarf = add('torus', on=head, at=(0, 0, -0.3), size=(0.4, 0.4, 0.1), color='red')\nbird = add('sphere', on=head, at=(0, 0, 1), size=0.1, floating=True)\n"
                  "print(round(scarf.location.z - head.location.z, 2), round(bird.location.z - head.location.z, 2))")
        check("... but a little lower, or floating, is as asked", got["ok"] and float(got["printed"][0].split()[0]) < 0 and float(got["printed"][0].split()[1]) > 1, got)
        run(MAN); run('do("him", "hug")'); run("stop()"); at = parts_at()
        check("stop: everyone stands as drawn", all(far(at[p], still[p]) < 0.002 for p in still), at)
        run("play()"); run("bpy.context.scene.frame_set(8)"); at = parts_at()
        check("play: it goes on", far(at["Hand"], still["Hand"]) > 0.05, at)
        t0 = time.monotonic()
        got = run('animate(body, turn=(0, 0, 360), seconds=1e12)')
        check("no movement without end", got["ok"] and time.monotonic() - t0 < 5, (got, time.monotonic() - t0))
        got = run("body['moves'] = '{\"no\": 1'\nbody.location.x += 0.1")
        got2 = run('do("them", "dance")')
        check("a broken note about a movement breaks nothing", got2["ok"], (got, got2))
        got = run("clear()\nprint(bpy.context.scene.frame_end, len(bpy.data.actions))")
        check("cleared: nothing left that moves", got["ok"] and got["printed"][0].startswith("250 "), got)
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
