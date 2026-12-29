"""Runs inside a background Blender (test_moves.py starts it): twenty-three drawings as Haiku wrote them on 2026-12-22.
Are arms, legs and what belongs together found, and does nothing come off when the figure walks?
Then what was built by hand on 2026-12-23, a snowman between a dog and a pug: each is known by its name, and moves alone.
Then snowmen with other names and other arms, in falling snow, two of them, and none."""
import ast, importlib.util, itertools, math, os, queue, re, sys, bpy
from pathlib import Path
from mathutils import Matrix, Vector

HERE = Path(__file__).resolve().parent


def load(name, file):
    spec = importlib.util.spec_from_file_location(name, str(HERE.parent / file)); module = sys.modules[name] = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    return module


m = load("sky", "blackbird-blender.py")
WANT = {  # arms, legs, how many parts stay behind
    "draw a man on grass": (2, 2, 0), "draw a boy with a ball": (2, 2, 1), "draw a robot": (2, 2, 0), "draw a girl": (2, 2, 0), "draw a horse": (0, 4, 0),
    "draw a man standing on grass": (2, 2, 0), "draw a man with a hat": (2, 2, 0), "draw spiderman": (2, 2, 0), "draw a cat": (0, 4, 0), "draw a chicken": (2, 2, 0),
    "draw an elephant": (None, 4, 0), "draw a snowman with arms": (2, 0, 0), "draw a woman in a red dress": (2, 2, 0), "draw a dinosaur": (0, 2, 0),
    "draw a penguin": (2, 0, 0), "draw a football player": (2, 2, 1),
    "draw a man with a beard": (2, None, 0), "draw a dog": (0, 4, 0), "draw a princess": (None, 0, 0), "draw a boy riding a skateboard": (2, None, 0),
    "draw a spider": (None, None, 0), "draw a man on the grass": (2, 2, 0)}
good = bad = 0


def check(name, ok, detail=""):
    global good, bad
    good, bad = good + bool(ok), bad + (not ok)
    print(("  ✓ " if ok else "  ✗ ") + name + ("" if ok else f"   {str(detail)[:400]}"))


bridge = m.start()
for drawing in re.split(r"\n\n(?=# )", (HERE / "haiku_drawings.txt").read_text().strip()):
    title = drawing.splitlines()[0][2:]
    bridge._begin(); m.clear()
    wrong = next((e for stmt in ast.parse(drawing).body if (e := bridge._one(stmt))), None)
    m.settle_parts(); m.FOUND.clear()
    figs = sorted(m.figures(), key=lambda f: -len(f.solids)); fig = figs[0]
    got = (len(fig.arms), len(fig.legs), sum(len(f.solids) for f in figs[1:]))
    want = WANT[title]
    check(f"{title}: {want[0]} arms, {want[1]} legs", wrong is None and all(w is None or w == g for w, g in zip(want, got)) and fig.head is not None, (wrong, got, fig.head))
    pairs = [(fig.objs[i], fig.objs[u]) for i, u in enumerate(fig.up) if u is not None]
    rest = [m.Solid(a) for a, _ in pairs], [m.Solid(b) for _, b in pairs]
    gaps = [m._apart(a, b) for a, b in zip(*rest)]
    size, off, low = fig.size, 0.0, []
    m.do(fig.objs[0], "walk")
    for k in (7, 19):
        bpy.context.scene.frame_set(k); bpy.context.view_layer.update()
        for (a, b), was in zip(pairs, gaps):
            now = m._apart(m.Solid(a), m.Solid(b))
            if now - was > off: off, who = now - was, (a.name, b.name)
    check("    ... walks, and nothing comes off", off < 0.06 * size, (off, size, off and who))

# ---------------------------------------------------------------- built by hand: Body, Chest, Head, ArmR ... and nothing called snowman
SNOWMAN = """sphere Body size 2 2 1.8 at 0 0 .85
sphere Chest size 1.45 1.45 1.35 at 0 0 2.15
sphere Head size 1.05 1.05 1 at 0 0 3.15
cone Nose size .16 .16 .6 turn 90 0 0 at 0 -.77 3.13
sphere EyeR size .13 .08 .14 at .19 -.47 3.3
mirror EyeL
sphere MouthA size .07 .06 .07 at 0 -.46 2.89
sphere MouthB size .07 .06 .07 at .11 -.46 2.92
mirror MouthC
sphere MouthD size .07 .06 .07 at .21 -.44 2.98
mirror MouthE
sphere ButtonA size .14 .09 .14 at 0 -.68 2.45
copy ButtonB at 0 -.73 2.15
copy ButtonC at 0 -.68 1.85
torus Scarf size 1.05 1.05 .26 at 0 0 2.72
cube ScarfTail size .24 .1 .75 turn -12 0 8 at .3 -.66 2.4
cylinder Hat size .8 .8 .75 at 0 0 3.9
cylinder Brim size 1.25 1.25 .07 at 0 0 3.54
cylinder Band size .85 .85 .14 at 0 0 3.65
cylinder ArmR size .08 .08 1.1 turn 0 60 0 at 1.1 0 2.55
mirror ArmL
cylinder TwigR size .05 .05 .35 turn 0 15 0 at 1.5 0 2.92
mirror TwigL
cylinder TwigLowR size .05 .05 .32 turn 0 95 0 at 1.6 0 2.79
mirror TwigLowL
cylinder Snow size 5 5 .15 at 0 0 -.05
text MerryChristmas size 5 1 .2 turn 90 0 0 at 0 6 3
sphere LeafR size .15 .05 .42 turn 0 55 0 at .19 -.47 3.87
mirror LeafL
sphere LeafLowR size .13 .05 .34 turn 0 105 0 at .18 -.48 3.7
mirror LeafLowL
sphere LeafTop size .13 .05 .36 at 0 -.46 3.95
sphere BerryA size .12 .12 .12 at 0 -.52 3.82
sphere BerryB size .12 .12 .12 at .08 -.52 3.72
mirror BerryC
sphere Knot size .09 .08 .09 at 0 -.54 3.63
sphere BowR size .2 .07 .12 turn 0 -20 0 at .12 -.53 3.63
mirror BowL"""
DOG = """soft DogBody size .56 1.25 .6 at 1.75 .05 .74
cylinder DogNeck size .34 .34 .5 turn 30 0 0 at 1.75 -.48 1.05
sphere DogHead size .56 .54 .52 at 1.75 -.62 1.32
sphere DogMuzzle size .32 .4 .25 at 1.75 -.9 1.23
sphere DogNose size .13 .09 .09 at 1.75 -1.09 1.29
sphere DogTongue size .1 .06 .18 at 1.75 -1.03 1.09
sphere DogEyeR size .08 .06 .1 at 1.87 -.86 1.41
copy DogEyeL at 1.63 -.86 1.41
sphere DogEarR size .13 .24 .42 turn 0 -15 0 at 2.03 -.6 1.27
sphere DogEarL size .13 .24 .42 turn 0 15 0 at 1.47 -.6 1.27
torus DogCollar size .46 .46 .12 turn 30 0 0 at 1.75 -.5 1.08
sphere DogTag size .1 .05 .1 at 1.75 -.75 .98
cylinder DogLegA size .17 .17 .6 at 1.91 -.35 .34
copy DogLegB at 1.59 -.35 .34
copy DogLegC at 1.91 .42 .34
copy DogLegD at 1.59 .42 .34
sphere DogPawA size .22 .3 .15 at 1.91 -.4 .09
copy DogPawB at 1.59 -.4 .09
copy DogPawC at 1.91 .37 .09
copy DogPawD at 1.59 .37 .09
sphere DogTail size .14 .14 .6 turn -35 0 0 at 1.75 .72 1.05"""
PUG = """sphere PugBody size .62 .95 .56 at -1.7 .08 .52
sphere PugChest size .58 .5 .58 at -1.7 -.24 .58
sphere PugHead size .66 .56 .58 at -1.7 -.46 .98
sphere PugMask size .44 .24 .32 at -1.7 -.68 .9
sphere PugJowlR size .2 .18 .2 at -1.61 -.75 .84
copy PugJowlL at -1.79 -.75 .84
sphere PugNose size .12 .08 .08 at -1.7 -.83 .94
sphere PugTongue size .09 .05 .13 at -1.7 -.81 .76
sphere PugEyeR size .15 .1 .15 at -1.53 -.69 1.04
copy PugEyeL at -1.87 -.69 1.04
sphere PugGlintR size .04 .03 .04 at -1.51 -.74 1.07
copy PugGlintL at -1.85 -.74 1.07
torus PugWrinkleA size .3 .12 .05 turn 75 0 0 at -1.7 -.69 1.12
copy PugWrinkleB at -1.7 -.65 1.18
sphere PugEarR size .1 .2 .25 turn 0 -35 0 at -1.42 -.5 1.14
sphere PugEarL size .1 .2 .25 turn 0 35 0 at -1.98 -.5 1.14
torus PugCollar size .54 .5 .1 turn 25 0 0 at -1.7 -.36 .76
sphere PugTag size .1 .05 .1 at -1.7 -.62 .64
cylinder PugLegA size .17 .17 .4 at -1.52 -.28 .23
copy PugLegB at -1.88 -.28 .23
copy PugLegC at -1.52 .36 .23
copy PugLegD at -1.88 .36 .23
sphere PugPawA size .2 .26 .13 at -1.52 -.33 .08
copy PugPawB at -1.88 -.33 .08
copy PugPawC at -1.52 .31 .08
copy PugPawD at -1.88 .31 .08
torus PugTail size .3 .3 .12 turn 0 90 0 at -1.7 .52 .8
sphere PugTailTip size .11 .12 .11 at -1.66 .5 .8"""
SHAPES = {"sphere": bpy.ops.mesh.primitive_uv_sphere_add, "cube": bpy.ops.mesh.primitive_cube_add, "soft": bpy.ops.mesh.primitive_cube_add, "cone": bpy.ops.mesh.primitive_cone_add,
          "cylinder": bpy.ops.mesh.primitive_cylinder_add, "torus": bpy.ops.mesh.primitive_torus_add, "text": bpy.ops.object.text_add}
made: list = []


def by_hand(steps):
    """What the hands leave behind: plain parts under these names; mirror is ctrl M, with a scale below zero."""
    for line in steps.splitlines():
        kind, name, *rest = line.split()
        three = lambda word: [float(v) for v in rest[rest.index(word) + 1:][:3]]
        if kind in SHAPES:
            SHAPES[kind](); obj = bpy.context.object
            if kind == "soft": obj.modifiers.new("Soft", "SUBSURF").levels = 2
            bpy.context.view_layer.update(); obj.dimensions = [v if v else 1 for v in three("size")]
            turned = Matrix()
            for axis, by in zip("XYZ", three("turn") if "turn" in rest else ()): turned = Matrix.Rotation(math.radians(by), 4, axis) @ turned
            obj.rotation_euler, obj.location = turned.to_euler(), three("at")
        else:
            old, obj = obj, obj.copy(); bpy.context.collection.objects.link(obj)
            if kind == "copy": obj.location = three("at")
            else: bpy.context.view_layer.update(); obj.matrix_world = Matrix.Diagonal((-1, 1, 1, 1)) @ old.matrix_world
        obj.name = name; made.append(name)
        bpy.context.view_layer.update()
    ask(op="made", names=made)


def ask(code=None, op="run", **what):
    """One request through the bridge, as over its socket."""
    answer = queue.Queue()
    bridge.inbox.put(({"op": op, "code": code, **what}, answer))
    while answer.empty(): bridge.tick()
    return answer.get()


def moving():
    return {o.name for o in bpy.context.scene.objects if o.get("moves")}


def places(names):
    """Where the parts are at a few moments (a corner, or a turn about its own middle would not count)."""
    seen = []
    for k in (1, 4, 9, 14, 21):
        bpy.context.scene.frame_set(k); bpy.context.view_layer.update()
        seen.append({n: bpy.data.objects[n].matrix_world @ Vector(bpy.data.objects[n].bound_box[6]) for n in names})
    return seen


def goes(names, drawn=False):
    """How far each of them gets from the first moment, or from where it was drawn (a dog holds its paw up)."""
    seen = places(names)
    return {n: max((at[n] - (stood if drawn else seen[0])[n]).length for at in seen) for n in names}


H = load("blackbird_hands", "blackbird-hands.py")
hands = H.Hands.__new__(H.Hands)
hands.made, hands.code, hands.ask, hands.mode = made, ask, ask, lambda **_: None  # only its last step is wanted here: the words of "make Man wave"


def by_step(*words):
    try: hands.do_make(list(words)); return {"ok": True}
    except H.Trouble as exc: return {"ok": False, "error": str(exc)}


ask("clear()"); by_hand(SNOWMAN); by_hand(DOG); by_hand(PUG)
man, dog, pug = ({n for n in made if n not in ("Snow", "MerryChristmas") and n[:3] in some} for some in ({n[:3] for n in made} - {"Dog", "Pug"}, {"Dog"}, {"Pug"}))
stood = places(made)[0]
fig = {f.objs[0].name: f for f in m.figures()}
check("by hand: a snowman, a dog and a pug side by side are three figures, with their tags and the tip of the tail",
      [set(fig[n].names) if n in fig else None for n in ("Body", "DogBody", "PugBody")] == [man, dog, pug], {n: sorted(f.names) for n, f in fig.items()})
check("    ... the snowman's face is its head, not the brim of its hat", fig["Body"].objs[fig["Body"].head].name == "Head", fig["Body"].objs[fig["Body"].head].name)
check("    ... the pug has four legs, and its chest is none", sorted(fig["PugBody"].objs[g.i].name for g in fig["PugBody"].legs) == [f"PugLeg{c}" for c in "ABCD"], [fig["PugBody"].objs[g.i].name for g in fig["PugBody"].legs])
check("    ... a mirrored arm is not inside out", m.Solid(bpy.data.objects["ArmL"]).away(Vector((0, 0, 9))) > 5)
for how, wave in (("make the snowman wave", lambda: ask("do('the snowman', 'wave')")), ("the step: make Man wave", lambda: by_step("Man", "wave")), ("the step: make Snowman wave", lambda: by_step("Snowman", "wave"))):
    got = wave(); who = moving(); far = goes(made)
    check(f"{how}: its arm waves, and nobody else moves", got["ok"] and who == man and max(far["TwigL"], far["TwigR"]) > 0.3 and max(far[n] for n in made if n not in man) < 1e-4,
          (got, len(who), far["TwigL"], far["TwigR"]))
    ask("stop()"); m.HELD.clear()
for who, its in (("the snowman", man), ("the dog", dog), ("the pug", pug)):
    for move in ("dance", "jump", "walk", "wave"):
        got = ask(f"do({who!r}, {move!r})"); now = moving(); far = goes(sorted(its), drawn=True)
        end = ask(f"stop({who!r})"); back = places(sorted(its))[2]
        check(f"{who}: {move}, alone, and stops", got["ok"] and now == its and max(far.values()) > 0.1 and end["ok"] and not moving() and all((back[n] - stood[n]).length < 2e-3 for n in its),
              (got.get("error"), end.get("error"), len(now), max(far.values())))
got = [ask("do('the snowman', 'dance')"), ask("do('the dog', 'walk')"), ask("do('the pug', 'jump')")]; all_three = moving(); ask("stop('the dog')")
check("all three at once, and one of them told to stop", all(g["ok"] for g in got) and all_three == man | dog | pug and moving() == man | pug, (got, len(all_three), len(moving())))
ask("stop()"); m.HELD.clear()
ask("do('the snowman', 'bow')"); low = []
for k in (20, 36, 50):
    bpy.context.scene.frame_set(k); bpy.context.view_layer.update(); low.append(m.Solid(bpy.data.objects["Body"]).low.z)
check("a snowman that bows does not sink into the snow", min(low) > -0.15, low)
ask("stop()"); m.HELD.clear()
for who, want in (("the doggy", dog), ("both dogs", dog | pug), ("the golden retriever", dog), ("the snow man", man), ("the snowman's hand", man), ("everyone", man | dog | pug)):
    got = ask(f"do({who!r}, 'wave')")
    check(f"{who}: {('Body' in want) + ('DogBody' in want) + ('PugBody' in want)} of the three", got["ok"] and moving() == want, (got.get("error"), len(moving())))
    ask("stop()"); m.HELD.clear()
got = ask("do('the giraffe', 'dance')"), by_step("Robot", "wave"), ask("do('the hat', 'spin')"), ask("resize(figure('the scarf of the snowman'), 2)")
check("who is not there: said in plain words, with those who are", not any(g["ok"] for g in got) and not moving()
      and "there is no giraffe here; there are: a snowman (Body), a dog, a pug" in got[0]["error"] and "there is no robot here" in got[1]["error"] and "there is no hat here" in got[2]["error"], got)
check("a name is heard also in the middle of a part's name", m._says("OldSnowManHat.001", "snowman") and m._says("dog_leg", "dog") and not m._says("Dogma", "dog"))
for n in ("DogLegA", "DogPawA"): bpy.data.objects[n].location.z -= 0.13  # one leg that does not quite reach the body
ask(op="made", names=made)
got = ask("do('the snowman', 'wave')"); who = moving(); ask("stop()"); m.HELD.clear()
check("a loose leg on one of three figures: the others still move (it was: min() iterable argument is empty)", got["ok"] and who == man, (got, len(who)))
got = by_step("Dog", "walk"); check("    ... and it walks with its dog", got["ok"] and moving() == dog, (got, sorted(dog - moving())))
ask("stop()"); m.HELD.clear()
ask("clear()"); made.clear(); by_hand(SNOWMAN); ask(op="called", names=["snowman"]); by_hand(DOG); ask(op="called", names=["doggy"] * 3)
check("asked for three times in one breath, it is still one doggy", [bpy.data.objects[n].get("is") for n in ("Body", "DogBody")] == ["snowman", "doggy"], [bpy.data.objects[n].get("is") for n in ("Body", "DogBody")])
got = by_step("Man", "wave"); check("    ... and Man is the snowman, also when it was asked for by that name", got["ok"] and moving() == man, (got, len(moving())))

# ---------------------------------------------------------------- the same with other names, other shapes, and nothing at all
ALONE = "\n".join(l for l in SNOWMAN.splitlines() if l.split()[1] not in ("Snow", "MerryChristmas"))


def fresh(steps="", called=lambda name: name):
    ask("clear()"); made.clear(); m.HELD.clear()
    by_hand("\n".join(" ".join([kind, called(name), *rest]) for kind, name, *rest in map(str.split, steps.splitlines())))
    return drawn()


def drawn():
    """All that makes up the drawing."""
    bpy.context.scene.frame_set(1); bpy.context.view_layer.update()
    return {o.name: (*(round(v, 5) for row in o.matrix_world for v in row), *o.location, *o.rotation_euler, *o.scale, *o.delta_location, *o.delta_rotation_euler, *o.delta_scale,
                     o.get("moves"), o.animation_data and o.animation_data.action, hash(tuple(v.co[:] for v in o.data.vertices)) if o.type == "MESH" else 0) for o in bpy.context.scene.objects}


def without(*names):
    return "\n".join(l for l in ALONE.splitlines() if not l.split()[1].startswith(names))


def told(who, move="wave"):
    """(who moves, how far each gets, what went wrong); then it stands still again."""
    got = ask(f"do({who!r}, {move!r})"); who, far = moving(), goes(made) if made else {}
    ask("stop()"); m.HELD.clear()
    return who, far, got.get("error", "")


number = itertools.count()
for style, called in (("Snowman.Head", lambda n: "Snowman." + n), ("body_1", lambda n: n.lower() + "_1"), ("SnowmanHead", lambda n: "Snowman" + n), ("ManHead", lambda n: "Man" + n), ("Icosphere.007", lambda n: f"Icosphere.{next(number):03}"), ("FrostyHead", lambda n: "Frosty" + n)):
    fresh(ALONE, called); got = [told("the snowman"), told("Man")]
    check(f"parts called like {style}: it is the snowman, and Man", all(who == set(made) for who, _, _ in got), [(len(who), wrong) for who, _, wrong in got])
fresh(without("Mouth", "Button", "Eye", "Leaf", "Berry", "Knot", "Bow", "Twig", "Band", "Scarf") + "\n" + "\n".join(f"sphere Coal{k} size .09 .09 .09 at {(k % 9 - 4) * .08:.2f} {-.47 if k < 9 else -.7} {2.95 if k < 9 else 1.6 + .1 * k:.2f}" for k in range(12)))
who, _, wrong = told("the snowman"); check("most of its parts are coal: still a snowman", who == set(made), wrong)
was = fresh(without("Arm", "Twig")); who, far, wrong = told("the snowman"); check("without arms: it rocks, all of it", who == set(made) and max(far.values()) > 0.2, (wrong, len(who)))
check("    ... and stands as drawn after it", drawn() == was)
was, acts = fresh(ALONE), len(bpy.data.actions); got = [ask("do('the snowman', 'wave')")["ok"], ask("do('the snowman', 'wave')")["ok"], ask("stop()")["ok"], ask("stop('the snowman')")["ok"]]
check("wave, wave again, stop, stop again: the drawing is what it was, and nothing is left of it", all(got) and drawn() == was and len(bpy.data.actions) == acts, (got, [n for n in was if drawn().get(n) != was[n]], len(bpy.data.actions)))
fresh(without("Arm", "Twig") + "\n" + "\n".join(
    f"cylinder Arm{c} size .08 .08 .9 turn 0 {60 * s} 0 at {1.2 * s} 0 2.55\nsphere Mitten{c} size .25 .25 .25 at {1.6 * s} 0 2.78\n" + "\n".join(f"cylinder Finger{c}{k} size .05 .05 .3 turn 0 {(10 + 35 * k) * s} 0 at {(1.66 + .04 * k) * s:.2f} 0 {2.95 - .08 * k:.2f}" for k in range(3))
    for c, s in (("R", 1), ("L", -1))))
who, far, wrong = told("the snowman"); check("arms with mittens and fingers, 10 cm off the body: they are its arms and wave", who == set(made) and max(far["MittenL"], far["MittenR"]) > 0.3, (wrong, sorted(set(made) - who)))
fresh(ALONE); one = set(made); by_hand("\n".join(f"sphere Flake{k} size .07 .07 .07 at {-3 + .85 * (k % 8):.2f} {-1.4 + .7 * (k // 8 % 5):.2f} {.4 + 1.3 * (k // 40) + .31 * (k * 7 % 13):.2f}" for k in range(80)))
who, _, wrong = told("the snowman"); check("snow is falling: the snowman waves, and the flakes stay in the air", one <= who and len(who - one) < 12, (wrong, len(one - who), len(who - one)))
fresh(ALONE); one = set(made); by_hand("\n".join(" ".join(w[:1] + ["Big" + w[1]] + w[2:-3] + [str(float(w[-3]) + 6)] + w[-2:]) if w[0] != "mirror" else "" for w in map(str.split, without("Arm", "Twig", "Mouth", "Leaf", "Berry", "Bow").splitlines())).replace("\n\n", "\n"))
got = told("the snowman"), told("both snowmen"); check("two snowmen, Body and BigBody: the newest, or both", got[0][0] == set(made) - one and got[1][0] == set(made), [(len(who), wrong) for who, _, wrong in got])
for n in one: bpy.data.objects[n].name = "Snowman" + n
made[:] = [("Snowman" if n in one else "") + n for n in made]; ask(op="made", names=made)
got = told("both snowmen"), told("the snowman"); check("    ... also when only one of them has a name", got[0][0] == set(made) and got[1][0] == {"Snowman" + n for n in one}, [(len(who), wrong) for who, _, wrong in got])
fresh("""cylinder Trunk size .8 .8 .07 turn 90 0 0 at 0 0 1
cylinder Face size .6 .6 .07 turn 90 0 0 at 0 0 1.65
sphere EyeA size .06 .04 .06 at -.1 -.045 1.7
sphere EyeB size .06 .04 .06 at .1 -.045 1.7
cube LegA size .25 .1 .6 at -.2 0 .35
cube LegB size .25 .1 .6 at .2 0 .35
cube Cap size .35 .1 .4 at 0 0 2.1"""); cookie = m.figures()[0]; check("a flat gingerbread man: its face is its head, not its cap", cookie.objs[cookie.head].name == "Face", cookie.objs[cookie.head].name)
fresh("cube BusBody size 4 1.6 1.4 at 0 0 1.1\n" + "\n".join(f"cylinder BusWheel{x}{y} size .6 .6 .25 turn 90 0 0 at {(x - .5) * 2.6} {(y - .5) * 1.6} .3" for x in (0, 1) for y in (0, 1)))
who, _, wrong = told("the bus", "drive"); check("the bus is no bu", who == set(made) and m._one_of("foxes") == "fox" and m._one_of("horses") == "horse", wrong)
fresh(DOG); one = set(made); by_hand(PUG); got = told("the animals"), told("all three"); check("the animals: the dog and the pug", all(who == set(made) for who, _, _ in got), [(len(who), wrong) for who, _, wrong in got])
fresh()
for what, make in (("nothing is drawn", None), ("only the ground", "ground('snow')"), ("only a plane", "bpy.ops.mesh.primitive_plane_add(size=20)")):
    if make: ask(make)
    was = drawn(); got = [ask(f"{act}('the snowman'{more})") for act, more in (("do", ", 'wave'"), ("stop", ""))]
    check(f"{what}: said so, and nothing changes", not any(g["ok"] for g in got) and all(re.search("nothing is drawn|there is no snowman here", g["error"]) for g in got) and ask("stop()")["ok"] and drawn() == was, got)
    ask("clear()")
print(f"{good} passed, {bad} failed"); sys.stdout.flush(); os._exit(0)
