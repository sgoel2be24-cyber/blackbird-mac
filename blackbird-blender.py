"""blackbird's hands inside Blender. Blender runs this file at start (blackbird opens it with --python).

It listens on a socket only you can open (live/blender.sock) for short drawing scripts, and runs them
statement by statement, so the drawing grows on screen while Haiku is still writing it.

The scripts come from a language model that also reads web pages and your screen. So they may draw, and
nothing else: no files, no programs, no network, no Blender settings (see Guard). Python cannot be fenced
in perfectly from the inside; this stops the known ways out, and tests/test_blender.py tries them.
"""

import ast
import json
import math
import os
import queue
import random
import re
import signal
import socket
import sys
import threading
import time
from pathlib import Path

import bmesh
import bpy
from mathutils import Euler, Matrix, Quaternion, Vector
from mathutils.bvhtree import BVHTree

SOCKET = Path(os.environ.get("BLACKBIRD_BLENDER_SOCKET") or Path(__file__).resolve().with_name("live") / "blender.sock")
SLICE = 0.03        # seconds of drawing before Blender gets to show it
TIME_LIMIT = 20.0   # seconds one statement may take

# ---------------------------------------------------------------- what a script may do


class Refused(Exception):
    pass


class Guard:
    MODULES = {"bpy", "bmesh", "math", "mathutils", "random", "colorsys", "itertools", "collections"}
    ATTRIBUTES = {
        # files, programs, settings, other people's code
        "libraries", "texts", "load", "load_new", "save", "save_render", "save_as", "filepath", "filepath_raw", "filepaths",
        "directory", "filename", "files", "write", "read", "open", "unpack", "unpack_all", "pack", "driver_add", "drivers",
        "expression", "preferences", "handlers", "timers", "msgbus", "utils", "path_resolve", "as_module",
        "use_module", "clipboard", "script", "keyconfigs", "register_class", "cache_files", "sounds", "movieclips",
        # ways out of a fenced-in Python
        "mro", "f_back", "f_globals", "f_locals", "f_builtins", "f_code", "with_traceback", "bl_system_properties_get",
    }
    FRAMES = re.compile(r"(?:gi|cr|ag|tb|co)_")
    OPS = {"action", "anim", "armature", "boid", "cloth", "collection", "constraint", "curve", "curves", "font", "geometry",
           "graph", "grease_pencil", "gpencil", "lattice", "marker", "material", "mball", "mesh", "node", "object",
           "paint", "palette", "particle", "pointcloud", "pose", "rigidbody", "scene", "sculpt", "surface", "texture",
           "transform", "uv", "view3d", "world", "ed", "screen"}
    ONLY = {"ed": {"undo", "redo", "undo_push"}, "screen": {"animation_play", "animation_cancel", "frame_jump"}}
    OP_NAMES = re.compile(r"export|import|save|load|open|script|driver|bake|external|python|clipboard|_file|file_", re.I)

    @classmethod
    def name(cls, name) -> str:
        if not isinstance(name, str) or name.startswith("_") or name in cls.ATTRIBUTES or cls.FRAMES.match(name):
            raise Refused(f"{name!r} is not allowed here: only drawing")
        return name

    @classmethod
    def check(cls, tree: ast.AST) -> None:
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute):
                cls.name(node.attr)
            elif isinstance(node, ast.Name) and node.id.startswith("__"):
                cls.name(node.id)
            elif isinstance(node, ast.keyword) and node.arg:
                cls.name(node.arg)
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                for alias in node.names:
                    if isinstance(node, ast.ImportFrom) and alias.name != "*":
                        cls.name(alias.name)
            elif isinstance(node, (ast.ClassDef, ast.Match, ast.AsyncFunctionDef, ast.Await, ast.Global, ast.Nonlocal)):
                raise Refused(f"{type(node).__name__} is not allowed here: only drawing")


def view_context() -> dict:
    """The window, area and region operators need; {} without a screen."""
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.type == "VIEW_3D":
                region = next(r for r in area.regions if r.type == "WINDOW")
                return {"window": window, "screen": window.screen, "area": area, "region": region,
                        "space_data": area.spaces.active}
    return {}


def in_view(run):
    where = view_context()
    if not where:
        return run()
    with bpy.context.temp_override(**{k: where[k] for k in ("window", "area", "region")}):
        return run()


class _OpsModule:
    __slots__ = ("_name",)

    def __init__(self, name):
        self._name = name

    def __getattr__(self, op):
        Guard.name(op)
        only = Guard.ONLY.get(self._name)
        if Guard.OP_NAMES.search(op) or (only is not None and op not in only):
            raise Refused(f"bpy.ops.{self._name}.{op} is not allowed here: only drawing")
        found = getattr(getattr(bpy.ops, self._name), op)

        def call(*args, **kwargs):
            for key in kwargs:
                Guard.name(key)
            return in_view(lambda: found(*args, **kwargs))
        return call


class _Ops:
    __slots__ = ()

    def __getattr__(self, name):
        if name not in Guard.OPS:
            raise Refused(f"bpy.ops.{name} is not allowed here: only drawing")
        return _OpsModule(name)


class _App:
    __slots__ = ()
    version = bpy.app.version


class _Bpy:
    """bpy with only the parts that draw."""
    __slots__ = ()
    ops, app = _Ops(), _App()

    @property
    def data(self):
        return bpy.data

    @property
    def context(self):
        return bpy.context

    @property
    def types(self):
        return bpy.types


SAFE_BPY = _Bpy()


def _import(name, globals=None, locals=None, fromlist=(), level=0):
    if level or name.split(".")[0] not in Guard.MODULES or any(p.startswith("_") for p in name.split(".")):
        raise Refused(f"import {name} is not allowed here: only {', '.join(sorted(Guard.MODULES))}")
    if name.split(".")[0] == "bpy":
        if name != "bpy":
            raise Refused(f"import {name} is not allowed here")
        return SAFE_BPY
    return __import__(name, None, None, fromlist, 0)


def _getattr(thing, name, *default):
    return getattr(thing, Guard.name(name), *default)


def _setattr(thing, name, value):
    setattr(thing, Guard.name(name), value)


def _hasattr(thing, name):
    return hasattr(thing, Guard.name(name))


PRINTED: list[str] = []


def _print(*args, **_):
    if len(PRINTED) < 40:
        PRINTED.append(" ".join(str(a) for a in args)[:300])


BUILTINS = {n: __builtins__[n] if isinstance(__builtins__, dict) else getattr(__builtins__, n) for n in (
    "abs all any bool dict divmod enumerate filter float frozenset int isinstance iter len list map max min next pow "
    "range repr reversed round set slice sorted str sum tuple zip True False None Exception ValueError TypeError KeyError "
    "IndexError AttributeError RuntimeError StopIteration ZeroDivisionError").split()}
BUILTINS |= {"__import__": _import, "getattr": _getattr, "setattr": _setattr, "hasattr": _hasattr, "print": _print}

# ---------------------------------------------------------------- drawing helpers

COLORS = {
    "red": "d42a2a", "orange": "f07c1b", "yellow": "f7cf2b", "gold": "e0a526", "green": "3a9d3f", "lime": "9bd532",
    "dark green": "1f5c2c", "teal": "1f9e94", "cyan": "35c4e0", "sky": "8fd0f5", "sky blue": "8fd0f5", "light blue": "9fd3f5",
    "blue": "2b63d9", "navy": "1c2c5e", "dark blue": "1c2c5e", "purple": "7d3fc4", "violet": "7d3fc4", "magenta": "cf3a9a",
    "pink": "f59ac0", "brown": "7a4a26", "dark brown": "46290f", "wood": "9a6233", "tan": "d2ab7a", "beige": "e8d9b8",
    "skin": "e9b48c", "white": "f5f5f5", "cream": "f6ecd2", "light gray": "c4c7cc", "gray": "85898f", "grey": "85898f",
    "light grey": "c4c7cc", "silver": "c9ccd1", "dark gray": "3e4247", "dark grey": "3e4247", "black": "121214",
    "sand": "e3c98f", "stone": "8d8a84", "brick": "a5452f", "grass": "57a33a", "snow": "f8fbff", "ice": "c9ecfa",
    "water": "2f7fbf", "leaf": "3f9438", "peach": "fbc09a", "maroon": "6e1a24", "bronze": "a8713a", "copper": "b96a3c"}
MATERIALS: dict = {}
MADE: list[str] = []   # names of what this script made, for framing
SHOWN = [False]
VIEW = ["three"]  # the view asked for last: the drawing keeps it while it grows and changes


def rgb(color):
    """A colour name, "#rrggbb", or (r, g, b) from 0 to 1 → linear r, g, b, as Blender wants it."""
    if isinstance(color, str):
        text = color.strip().lower().lstrip("#").replace("_", " ")
        text = COLORS.get(text, text)
        if not re.fullmatch(r"[0-9a-f]{6}", text):
            known = next((COLORS[w] for w in reversed(text.split()) if w in COLORS), COLORS["gray"])
            text = known
        color = [int(text[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    r, g, b = [float(c) for c in color[:3]]
    return tuple(c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in (r, g, b))


def material(color="gray", metal=0.0, rough=0.5, glow=0.0, glass=False):
    key = (str(color), float(metal), float(rough), float(glow), bool(glass))
    found = MATERIALS.get(key)
    try:
        if found is not None and found.name:
            return found
    except ReferenceError:
        pass  # deleted since
    mat = bpy.data.materials.new(f"{color}"[:40])
    linear = (*rgb(color), 1.0)
    shader = next((n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
    values = {"Base Color": linear, "Metallic": float(metal), "Roughness": 0.02 if glass else float(rough),
              "Transmission Weight": 1.0 if glass else 0.0, "Emission Color": linear, "Emission Strength": float(glow)}
    for name, value in values.items():
        if shader is not None and name in shader.inputs:
            shader.inputs[name].default_value = value
    mat.diffuse_color = (*linear[:3], 0.35 if glass else 1.0)  # what the plain (instant) view shows
    mat.metallic, mat.roughness = float(metal), float(rough)
    MATERIALS[key] = mat
    return mat


def _things(thing):
    return [t for x in thing for t in _things(x)] if isinstance(thing, (list, tuple)) else [find(thing)]


def paint(thing, color="gray", **look):
    for obj in _things(thing):
        obj.data.materials.clear()
        obj.data.materials.append(material(color, **look))
    return thing


def find(name):
    """An object by (part of) its name; an object is returned as it is."""
    if not isinstance(name, str):
        if isinstance(name, bpy.types.Object):
            try:
                name.name
            except ReferenceError:  # (keeping such a one on another object crashes Blender itself)
                raise LookupError("that part is not there any more: it was removed") from None
        return name
    exact = bpy.data.objects.get(name)
    if exact is not None:
        return exact
    low = name.lower()
    for obj in reversed(list(bpy.context.scene.objects)):
        if low in obj.name.lower():
            return obj
    raise ValueError(f"nothing here is called {name!r}; there is: {', '.join(o.name for o in bpy.context.scene.objects)[:300]}")


def _turned(turn):
    if isinstance(turn, (int, float)):
        turn = (0, 0, turn)
    return tuple(math.radians(a) for a in turn)


def _box(objs):
    """Smallest and largest corner of these objects, in the world."""
    bpy.context.view_layer.update()
    corners = [o.matrix_world @ Vector(c) for o in objs for c in o.bound_box]
    if not corners:
        return Vector((-1, -1, 0)), Vector((1, 1, 2))
    return (Vector(min(c[i] for c in corners) for i in range(3)), Vector(max(c[i] for c in corners) for i in range(3)))


MEANT: dict = {}  # name → (the place it was given, the place it got), for this request


def _along(at, size=0.0):
    """A place counted from the ground, next to a thing that did not get the place it was given (a head let down
    on its body): what is drawn around it goes along, or the hair stays behind up in the air."""
    at = Vector(at)
    for name, (meant, got) in MEANT.items():
        obj = bpy.data.objects.get(name)
        if obj is not None:
            half = Vector(obj.dimensions) / 2
            if all(abs(at[i] - meant[i]) <= half[i] + size / 2 for i in range(3)):
                return at + got - meant
    return at


def _shift(obj, at, low, high):
    """How far from the middle of the top of the thing under it. Haiku also gives the place itself, counted from
    the ground: added to that top, a man's head floated a metre and a half above him (live, 2026-12-22)."""
    if at is None:
        return Vector((0, 0, 0))
    by, middle, half = Vector((*at, 0)[:3]), (low + high) / 2, (high - low) / 2
    counted = by.z > 0.6 * half.z and not obj.get("floating")
    for i in (0, 1):
        away = by[i] - middle[i]
        if abs(away) < abs(by[i]) if counted else abs(by[i]) > half[i] >= abs(away):
            by[i] = away
    if counted:
        by.z = 0
        MEANT[obj.name] = Vector(at), None
    return by


def _place(obj, at, on, turn):
    """Rest on the ground (or on another object) unless a full position is given."""
    obj.rotation_euler = _turned(turn)
    if at is not None and len(at) == 3 and on is None:
        obj.location = at if obj.get("floating") or not MEANT else _along(at, 0.8 * min(obj.dimensions))
        if at[2] < 0:
            _above_ground(obj)
        return obj
    x, y = (at[0], at[1]) if at is not None else (0, 0)
    floor = 0.0
    if on is not None:
        low, high = _box([find(on)])
        by = _shift(obj, at, low, high)
        x, y, floor = by.x + (low.x + high.x) / 2, by.y + (low.y + high.y) / 2, high.z + by.z
    obj.location = (x, y, 0)
    low, _ = _box([obj])
    obj.location = (x, y, floor - low.z)
    if obj.name in MEANT:
        MEANT[obj.name] = MEANT[obj.name][0], obj.location.copy()
    return obj


def _above_ground(obj):
    """Wholly under the ground it cannot be seen: then its place was counted from the middle of the body
    (one drawing in six: the body with a height, the legs at -0.5)."""
    ground = [o for o in bpy.context.scene.objects if o.name.startswith("Ground")]
    low, high = _box([obj])
    if not ground or obj in ground or high.z > 0.02:
        return
    others = [(o, *_box([o])) for o in (bpy.data.objects.get(n) for n in MADE) if o is not None and o not in (obj, *ground) and o.type == "MESH"]
    others = [(o, a, b) for o, a, b in others if a.z > -0.02]
    if others:
        _, a, b = max(others, key=lambda e: (e[2] - e[1]).length)
        if low.z + (a.z + b.z) / 2 > -0.15 * (high.z - low.z) - 0.1:
            obj.location += (a + b) / 2


def _wraps(obj, head, kind, at):
    """Hair, a hood, a helmet: a ball a little wider than the head it is put on goes over it, a bit up and
    back, so that the face stays free. (On top of it, it was a second ball floating above the man.)"""
    (low, high), (a, b) = _box([head]), _box([obj])
    span, mine = high - low, b - a
    if not all(1.005 * span[i] < mine[i] < 1.35 * span[i] for i in (0, 1)) or not 0.7 < span.x / max(span.y, 1e-6) < 1.4 or span.z > 1.6 * span.x:
        return False
    mid = (low + high) / 2
    x, y, _ = _shift(obj, at, low, high)
    y = max(y, 0.14 * span.y + (mine.y - span.y) / 2)
    z = mid.z + 0.16 * span.z + max(0.0, 0.5 * (span.z - mine.z)) if kind == "sphere" else mid.z + 0.06 * span.z
    obj.location = (mid.x + x, mid.y + y, z)
    if kind == "dome":
        low, _ = _box([obj])
        obj.location.z += mid.z + 0.06 * span.z - low.z
    return True


def _tree(obj):
    """The surface of an object as Blender shows it, in world coordinates."""
    seen = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
    try:
        mesh = seen.to_mesh()
    except RuntimeError:
        return None, []
    if mesh is None or not mesh.polygons:
        seen.to_mesh_clear()
        return None, []
    points = [obj.matrix_world @ v.co for v in mesh.vertices]
    way = -1 if obj.matrix_world.determinant() < 0 else 1  # mirrored (ctrl M, the left arm for the right one): inside out, all was "inside" it
    tree = BVHTree.FromPolygons(points, [tuple(p.vertices)[::way] for p in mesh.polygons])
    seen.to_mesh_clear()
    return tree, points


POINTING = {"cone", "cylinder", "capsule", "pyramid", "lathe"}


def _stick(obj, to, at, turned, kind):
    """Put it on the surface of another object. at: where, as seen from outside, each from -1 to 1 of that
    object: (0, -1, 0) is the middle of its front, (-0.4, -1, 0.3) left and a bit up on the front."""
    target = find(to)
    bpy.context.view_layer.update()
    low, high = _box([target])
    middle, half = (low + high) / 2, (high - low) / 2
    at = Vector((*at, 0)[:3]) if at is not None else Vector((0, 0, 1))
    span = high - low
    if max(map(abs, at)) > 1.3:  # not -1 to 1 but a place counted from the ground, if that is near the thing
        meant, got = MEANT.get(target.name, (middle, middle))
        spot = at + got - meant
        if all(abs(spot[i] - middle[i]) <= 2.2 * half[i] + 0.5 * obj.dimensions.length for i in range(3)):
            at = Vector((max(-1.0, min(1.0, (spot[i] - middle[i]) / max(half[i], 1e-6))) for i in range(3)))
    if kind in ("sphere", "cube", "capsule") and abs(at.x) < 0.3 and abs(at.y) < 0.3 and at.z < -0.8 and target.get("joined") is not None:
        flat = 0 if span.x > span.y else 1
        if span[flat] > 1.9 * max(span[1 - flat], span.z):  # a hand "at the bottom" of an arm that points sideways: at its end
            a, b = _box([target["joined"]])
            at = Vector((0, 0, 0))
            at[flat] = 1.0 if middle[flat] >= (a[flat] + b[flat]) / 2 else -1.0
    spot = middle + Vector(a * h for a, h in zip(at, half))
    axis = max(range(3), key=lambda i: abs(at[i]))
    if axis == 2 and kind in ("cylinder", "capsule") and 0 < at[2] < 0.75 and abs(at[0]) >= 0.4 and abs(at[1]) < 0.3:
        axis = 0  # at=(0.5, 0, 0.6): an arm, at the side (it stood on the shoulder)
    way = Vector((0, 0, 0))
    way[axis] = math.copysign(1.0, at[axis] or 1)
    tree, _ = _tree(target)
    normal = way
    if tree is not None:
        away = spot.copy()
        away[axis] = middle[axis] + way[axis] * (half[axis] * 2 + 1)
        hit, out, _, _ = tree.ray_cast(away, -way)
        if hit is None:
            hit, out, _, _ = tree.find_nearest(spot)
        if hit is not None:
            spot, normal = hit, out if out.dot(hit - middle) >= 0 else -out
    if not turned and kind in POINTING:
        obj.rotation_euler = normal.to_track_quat("Z", "Y").to_euler()
    bpy.context.view_layer.update()
    reach = max((obj.matrix_world.to_3x3() @ Vector(c)).dot(normal) for c in obj.bound_box)
    obj.location = spot + normal * reach * (0.85 if kind in POINTING else 0.35)
    return obj


def settle_parts():
    """Close the small gaps between parts that were meant to touch: a language model is good at what belongs
    where, and bad at adding up heights (its first snowman's hat floated above the head)."""
    objs = [o for o in (bpy.data.objects.get(n) for n in MADE) if o is not None and o.type in {"MESH", "CURVE", "FONT"}
            and not o.name.startswith("Ground") and not o.get("floating")]
    if not 1 < len(objs) <= 160:
        return 0
    bpy.context.view_layer.update()
    data = {}
    for o in objs:
        tree, points = _tree(o)
        if tree is not None:
            low, high = _box([o])
            data[o.name] = (tree, points[::max(1, len(points) // 160)], low, high, (high - low).length)

    def box_gap(a, b):
        return math.sqrt(sum(max(0.0, data[a][2][i] - data[b][3][i], data[b][2][i] - data[a][3][i]) ** 2 for i in range(3)))

    def gap(a, b):
        """(distance, vector that brings a to b); 0 when they touch or one is inside the other."""
        if data[a][0].overlap(data[b][0]):
            return 0.0, Vector()
        best = (1e9, Vector())
        for one, two, sign in ((a, b, 1), (b, a, -1)):
            for p in data[one][1]:
                hit, out, _, far = data[two][0].find_nearest(p)
                if hit is not None and far < best[0]:
                    best = (far, (hit - p) * sign)
        inside = all(data[b][2][i] <= data[a][2][i] and data[a][3][i] <= data[b][3][i] for i in range(3)) or \
            all(data[a][2][i] <= data[b][2][i] and data[b][3][i] <= data[a][3][i] for i in range(3))
        return (0.0, Vector()) if inside else best

    names = list(data)
    group = {n: n for n in names}

    def root(n):
        while group[n] != n:
            n = group[n]
        return n

    close = 0.004 * max(d[4] for d in data.values())
    for i, a in enumerate(names):
        for b in names[:i]:
            if root(a) != root(b) and box_gap(a, b) <= close and gap(a, b)[0] <= close:
                group[root(a)] = root(b)
    groups: dict = {}
    for n in names:
        groups.setdefault(root(n), []).append(n)
    size = {g: max(data[n][4] for n in ns) for g, ns in groups.items()}
    standing = [g for g, ns in groups.items() if min(data[n][2].z for n in ns) <= 0.03 * size[g]]
    settled = set(standing or [max(groups, key=size.get)])
    loose, moved = [g for g in groups if g not in settled], 0
    while loose:
        found = None
        for g in loose:
            for n in groups[g]:
                for s in settled:
                    for m in groups[s]:
                        allowed = max(0.4 * data[m][4], 0.8 * size[g])
                        if box_gap(n, m) > allowed or (found and box_gap(n, m) >= found[0]):
                            continue
                        far, by = gap(n, m)
                        if far <= allowed and (found is None or far < found[0]):
                            found = (far, by, g, n, m)
        if found is None:
            break
        far, by, g, n, m = found
        # ... and a little into it: balls need more of that than boxes (an elephant sank 0.3 into its legs)
        balls = [data[e][4] for e in (n, m) if bpy.data.objects[e].get("round")]
        into = 0.12 * min(balls) if len(balls) == 2 else 0.08 * balls[0] if balls else 0.02 * min(data[n][4], data[m][4])
        by = by * (1 + into / max(by.length, 1e-6)) if by.length else by
        def near(a, some):
            return min((box_gap(n, m) for n in groups[a] for s in some for m in groups[s]), default=1e9)
        along, more = {g}, True
        while more:  # the arms and the head of a body that is let down on its legs
            new = {h for h in loose if h not in along and near(h, along) <= 0.6 * max(size[h], size[g]) and near(h, along) < near(h, settled)}
            along, more = along | new, bool(new)
        together = [n for h in along for n in groups[h]]
        for n in together:
            obj = bpy.data.objects[n]
            if obj.animation_data is None and not (obj.parent and obj.parent.name in together):
                obj.matrix_world = Matrix.Translation(by) @ obj.matrix_world
        bpy.context.view_layer.update()
        for n in together:
            tree, points = _tree(bpy.data.objects[n])
            low, high = _box([bpy.data.objects[n]])
            data[n] = (tree, points[::max(1, len(points) // 160)], low, high, data[n][4])
        moved += 1
        settled.add(g)
        loose.remove(g)
    return moved


def _put(data, name, parent=None):
    obj = bpy.data.objects.new(name, data)
    bpy.context.scene.collection.objects.link(obj)
    obj["blackbird"] = True
    if parent is not None:
        bpy.context.view_layer.update()
        obj.parent = find(parent)
        obj.matrix_parent_inverse = obj.parent.matrix_world.inverted()
    MADE.append(obj.name)
    return obj


KINDS = {"box": "cube", "block": "cube", "ball": "sphere", "uv_sphere": "sphere", "ico": "sphere", "tube": "cylinder",
         "disc": "circle", "disk": "circle", "ring": "torus", "donut": "torus", "suzanne": "monkey", "prism": "roof",
         "wedge": "roof", "hemisphere": "dome", "half sphere": "dome", "square": "plane", "pill": "capsule", "egg": "sphere"}


def _solid(kind, sides, thick, top):
    bm = bmesh.new()
    sides = int(sides or 48)
    if kind == "cube":
        bmesh.ops.create_cube(bm, size=1)
    elif kind in ("sphere", "dome", "capsule"):
        bmesh.ops.create_uvsphere(bm, u_segments=48, v_segments=24, radius=0.5)
        if kind == "dome":
            cut = bmesh.ops.bisect_plane(bm, geom=bm.verts[:] + bm.edges[:] + bm.faces[:], plane_co=(0, 0, 0),
                                         plane_no=(0, 0, 1), clear_inner=True)
            bmesh.ops.holes_fill(bm, edges=[e for e in cut["geom_cut"] if isinstance(e, bmesh.types.BMEdge)], sides=0)
        elif kind == "capsule":
            for v in bm.verts:
                v.co.z += 0.5 if v.co.z > 0.001 else -0.5 if v.co.z < -0.001 else 0
    elif kind in ("cylinder", "cone"):
        r2 = 0.5 * top if top is not None else 0.5 if kind == "cylinder" else 0.0
        bmesh.ops.create_cone(bm, cap_ends=True, segments=sides, radius1=0.5, radius2=r2, depth=1)
    elif kind == "pyramid":
        bmesh.ops.create_cone(bm, cap_ends=True, segments=4, radius1=math.sqrt(0.5), radius2=0, depth=1)
        bmesh.ops.rotate(bm, verts=bm.verts, matrix=Matrix.Rotation(math.pi / 4, 3, "Z"))
    elif kind == "plane":
        bmesh.ops.create_grid(bm, x_segments=1, y_segments=1, size=0.5)
    elif kind == "circle":
        bmesh.ops.create_circle(bm, cap_ends=True, segments=sides, radius=0.5)
    elif kind == "monkey":
        bmesh.ops.create_monkey(bm)
        bmesh.ops.subdivide_edges(bm, edges=bm.edges, cuts=1, use_grid_fill=True, smooth=1.0)
    elif kind == "roof":  # a triangle along y: a gable roof
        v = [bm.verts.new(c) for c in ((-.5, -.5, -.5), (.5, -.5, -.5), (0, -.5, .5), (-.5, .5, -.5), (.5, .5, -.5), (0, .5, .5))]
        for face in ((0, 1, 2), (5, 4, 3), (0, 3, 4, 1), (1, 4, 5, 2), (2, 5, 3, 0)):
            bm.faces.new([v[i] for i in face])
    elif kind == "torus":
        r, big = 0.5 * thick, 0.5 - 0.5 * thick
        rings = [[bm.verts.new(((big + r * math.cos(b)) * math.cos(a), (big + r * math.cos(b)) * math.sin(a), r * math.sin(b)))
                  for b in (2 * math.pi * j / 20 for j in range(20))] for a in (2 * math.pi * i / 56 for i in range(56))]
        for i in range(56):
            for j in range(20):
                bm.faces.new((rings[i][j], rings[(i + 1) % 56][j], rings[(i + 1) % 56][(j + 1) % 20], rings[i][(j + 1) % 20]))
    else:
        bm.free()
        raise ValueError(f"no shape called {kind!r}; there are cube sphere cylinder cone pyramid torus dome capsule roof "
                         "plane circle monkey, and lathe() shape() line() text()")
    return bm


def _finish(bm, name, parent, color, look, smooth, bevel):
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    mesh.polygons.foreach_set("use_smooth", [bool(smooth)] * len(mesh.polygons))
    if smooth:
        mesh.set_sharp_from_angle(angle=math.radians(40))
    mesh.materials.append(material(color or "light gray", **look))
    obj = _put(mesh, name, parent)
    if bevel:
        rounding = obj.modifiers.new("Rounded", "BEVEL")
        rounding.width, rounding.segments, rounding.limit_method = float(bevel), 4, "ANGLE"
    return obj


def add(kind="cube", at=None, size=1, color=None, turn=(0, 0, 0), name=None, on=None, parent=None, smooth=True, bevel=0,
        sides=None, thick=0.3, top=None, to=None, floating=False, **look):
    """One solid. size: its width, or (width, depth, height). at: its centre (x, y, z), or (x, y) to rest on
    the ground. on: rest on top of that object instead. to: stick to that object's surface (see _stick)."""
    kind = kind.lower().strip()
    kind = KINDS.get(kind, kind)
    bm = _solid(kind, sides, thick, top)
    span = [max(v.co[i] for v in bm.verts) - min(v.co[i] for v in bm.verts) for i in range(3)]
    if isinstance(size, (int, float)):
        factor = [size / max(span)] * 3 if kind in ("monkey", "torus", "capsule") else [size] * 3
    else:
        size = tuple(size) + (1,) * (3 - len(size))
        if kind in ("cylinder", "cone") and any(_turned(turn)) and size[2] in size[:2] and size[0] != size[1]:
            # a wheel, given as it stands in the end: the two equal numbers are its roundness
            size = (size[2], size[2], size[1] if size[0] == size[2] else size[0])
        factor = [s / full if full > 1e-6 else 1 for s, full in zip(size, span)]
    bmesh.ops.scale(bm, vec=factor, verts=bm.verts)
    if kind in ("cube", "pyramid", "roof", "plane"):
        smooth = bool(bevel)
    obj = _finish(bm, name or kind.capitalize(), None, color, look, smooth, bevel)
    obj["round"] = kind in ("sphere", "dome", "capsule", "torus", "monkey")
    if floating:
        obj["floating"] = True
    if to is not None or on is not None:
        obj["joined"] = find(to if to is not None else on)
    if to is not None:
        obj.rotation_euler = _turned(turn)
        _stick(obj, to, at, any(_turned(turn)), kind)
    elif on is not None and kind in ("sphere", "dome") and _wraps(obj, find(on), kind, at):
        MEANT.pop(obj.name, None)
    else:
        _place(obj, at, on, turn)
    if parent is not None:
        _join_to(obj, parent)
    return obj


def _join_to(obj, parent):
    bpy.context.view_layer.update()
    obj.parent = find(parent)
    obj.matrix_parent_inverse = obj.parent.matrix_world.inverted()


def lathe(profile, at=None, color=None, turn=(0, 0, 0), name="Lathe", on=None, parent=None, wall=0, to=None, floating=False, **look):
    """Spin an outline [(radius, height), ...], bottom to top, around the upright axis: vases, cups, rockets."""
    bm, steps = bmesh.new(), 56
    rings = []
    for r, z in profile:
        rings.append([bm.verts.new((0, 0, z))] if abs(r) < 1e-5 else
                     [bm.verts.new((r * math.cos(2 * math.pi * i / steps), r * math.sin(2 * math.pi * i / steps), z)) for i in range(steps)])
    for a, b in zip(rings, rings[1:]):
        for i in range(steps):
            j = (i + 1) % steps
            quad = [a[i % len(a)], a[j % len(a)], b[j % len(b)], b[i % len(b)]]
            corners = list(dict.fromkeys(quad))
            if len(corners) >= 3:
                bm.faces.new(corners)
    if not wall:
        for ring in (rings[0], rings[-1]):
            if len(ring) > 1:
                bm.faces.new(ring)
    obj = _finish(bm, name, None, color, look, True, 0)
    if wall:
        thick = obj.modifiers.new("Wall", "SOLIDIFY")
        thick.thickness = float(wall)
    if floating:
        obj["floating"] = True
    if to is not None or on is not None:
        obj["joined"] = find(to if to is not None else on)
    if to is not None:
        obj.rotation_euler = _turned(turn)
        _stick(obj, to, at, any(_turned(turn)), "lathe")
    else:
        _place(obj, at, on, turn)
    if parent is not None:
        _join_to(obj, parent)
    return obj


def _points(points):
    return [Vector((p[0], 0, p[1])) if len(p) == 2 else Vector(p) for p in points]


def _curve(name, points, closed, smooth):
    curve = bpy.data.curves.new(name, "CURVE")
    curve.dimensions, curve.resolution_u = "3D", 16
    if smooth and len(points) > 2:
        spline = curve.splines.new("BEZIER")
        spline.bezier_points.add(len(points) - 1)
        for p, co in zip(spline.bezier_points, points):
            p.co, p.handle_left_type, p.handle_right_type = co, "AUTO", "AUTO"
    else:
        spline = curve.splines.new("POLY")
        spline.points.add(len(points) - 1)
        for p, co in zip(spline.points, points):
            p.co = (*co, 1)
    spline.use_cyclic_u = bool(closed)
    return curve


def line(points, color="black", width=0.06, closed=False, smooth=True, name="Line", at=(0, 0, 0), turn=(0, 0, 0), parent=None, **look):
    """A round line through points (x, y, z); (x, z) points draw on the upright front plane."""
    curve = _curve(name, _points(points), closed, smooth)
    curve.bevel_depth, curve.bevel_resolution, curve.use_fill_caps = width / 2, 6, True
    curve.materials.append(material(color, **look))
    obj = _put(curve, name)
    obj.location, obj.rotation_euler = at, _turned(turn)
    if parent is not None:
        _join_to(obj, parent)
    return obj


def shape(points, color="gray", depth=0.1, at=(0, 0, 0), turn=(0, 0, 0), smooth=False, name="Shape", bevel=0, parent=None, **look):
    """A filled flat outline [(x, z), ...] standing upright, facing the front, depth thick."""
    curve = _curve(name, [Vector((p[0], p[-1], 0)) for p in points], True, smooth)
    curve.dimensions, curve.fill_mode = "2D", "BOTH"
    curve.extrude, curve.bevel_depth = depth / 2, bevel
    curve.materials.append(material(color, **look))
    obj = _put(curve, name)
    obj.location = at
    obj.rotation_euler = (Euler(_turned(turn)).to_matrix() @ Matrix.Rotation(math.pi / 2, 3, "X")).to_euler()
    if parent is not None:
        _join_to(obj, parent)
    return obj


def text(words, at=(0, 0, 1), size=1, color="white", depth=0.1, turn=(0, 0, 0), name="Text", parent=None, **look):
    font = bpy.data.curves.new(name, "FONT")
    font.body, font.size, font.extrude, font.align_x, font.align_y = str(words), size, depth / 2, "CENTER", "CENTER"
    font.materials.append(material(color, **look))
    obj = _put(font, name)
    obj.location = at
    obj.rotation_euler = (Euler(_turned(turn)).to_matrix() @ Matrix.Rotation(math.pi / 2, 3, "X")).to_euler()
    if parent is not None:
        _join_to(obj, parent)
    return obj


def move(thing, to=None, by=None):
    objs = _things(thing)
    if to is not None and len(objs) > 1:  # as one: they used to end up on top of each other
        low, high = _box(objs)
        by = Vector((*to, low.z)[:3]) - Vector(((low.x + high.x) / 2, (low.y + high.y) / 2, low.z if len(to) < 3 else (low.z + high.z) / 2)) + Vector(by or (0, 0, 0))
        to = None
    if len(objs) > 1:
        _as_one(objs, Matrix.Translation(by or (0, 0, 0)))
        return thing
    for obj in objs:
        if to is not None:
            obj.location = to if len(to) == 3 else (*to, obj.location.z)
        if by is not None:
            obj.location = Vector(obj.location) + Vector(by)
    return thing


def _as_one(objs, change):
    """Apply a change to several things as if they were one, about the middle of their underside."""
    low, high = _box(objs)
    foot = Matrix.Translation(((low.x + high.x) / 2, (low.y + high.y) / 2, low.z))
    whole = foot @ change @ foot.inverted()
    inside = set(objs)
    for obj in objs:
        if obj.parent not in inside:
            obj.matrix_world = whole @ obj.matrix_world
    bpy.context.view_layer.update()


def turn(thing, by):
    objs = _things(thing)
    if len(objs) > 1:
        _as_one(objs, Euler(_turned(by)).to_matrix().to_4x4())
        return thing
    for obj in objs:
        obj.rotation_euler = [a + b for a, b in zip(obj.rotation_euler, _turned(by))]
    return thing


def resize(thing, by):
    """Bigger or smaller, standing where it stands; several things as one."""
    by = (by, by, by) if isinstance(by, (int, float)) else tuple(by)
    _as_one(_things(thing), Matrix.Diagonal((*by, 1)))
    return thing


def drawing():
    """Everything blackbird drew, but the ground."""
    return [o for o in bpy.context.scene.objects if o.get("blackbird") and o.type != "LIGHT" and not o.name.startswith("Ground")]


def copy(thing, at=None, by=None):
    """One more of it; of a list, one more of all, still joined as they are."""
    if isinstance(thing, (list, tuple)):
        new = _copies(_things(thing), by or (0, 0, 0))
        return move(new, to=at) if at is not None else new
    obj = find(thing)
    new = _copies([obj])[0]
    if at is not None:
        new.location = at if len(at) == 3 else (*at, obj.location.z)
    if by is not None:
        new.location = Vector(obj.location) + Vector(by)
    return new


def cut(thing, tool):
    """Carve one solid out of another; the carving tool disappears."""
    obj, other = find(thing), find(tool)
    carve = obj.modifiers.new("Cut", "BOOLEAN")
    carve.operation, carve.object, carve.solver = "DIFFERENCE", other, "EXACT"
    bpy.context.view_layer.update()
    mesh = bpy.data.meshes.new_from_object(obj.evaluated_get(bpy.context.evaluated_depsgraph_get()))
    obj.modifiers.clear()
    obj.data = mesh
    remove(other)
    return obj


def remove(*things):
    for obj in _things(list(things)):
        if obj.name in MADE:
            MADE.remove(obj.name)
        bpy.data.objects.remove(obj, do_unlink=True)


def clear():
    """Remove what blackbird drew; what you made yourself stays."""
    remove(*[o for o in bpy.context.scene.objects if o.get("blackbird")])
    MADE.clear()
    PAUSED.clear()
    LATEST.clear()
    VIEW[0] = "three"
    if "blackbird end" in bpy.context.scene:  # nothing moves any more
        play(False)
        bpy.context.scene.frame_end = bpy.context.scene["blackbird end"]
        del bpy.context.scene["blackbird end"]


def ground(color="grass", size=30):
    return add("plane", at=(0, 0, -0.001), size=(size, size, 1), color=color, name="Ground", rough=0.9)


def sky(color="sky", strength=1.0):
    world = bpy.context.scene.world or bpy.data.worlds.new("World")
    bpy.context.scene.world = world
    back = next((n for n in world.node_tree.nodes if n.type == "BACKGROUND"), None) if world.node_tree else None
    if back is not None:
        back.inputs[0].default_value, back.inputs[1].default_value = (*rgb(color), 1), strength
    world.color = rgb(color)


def light(kind="sun", at=(4, -4, 6), power=None, color="white", size=1):
    kind = {"lamp": "POINT", "bulb": "POINT"}.get(kind.lower(), kind.upper())
    data = bpy.data.lights.new(kind.capitalize(), kind if kind in ("SUN", "POINT", "SPOT", "AREA") else "POINT")
    data.energy, data.color = power or (3 if data.type == "SUN" else 600), rgb(color)
    if data.type != "SUN":
        data.shadow_soft_size = size
    obj = _put(data, kind.capitalize() + " light")
    MADE.remove(obj.name)
    obj.location = at
    obj.rotation_euler = (Vector((0, 0, 0)) - Vector(at)).to_track_quat("-Z", "Y").to_euler()
    return obj


def _animate_alone(obj, to, turn, size, seconds, back, start, loop):
    """For what is not part of a figure: a lamp, the camera, the ground."""
    scene, fps = bpy.context.scene, bpy.context.scene.render.fps
    first, end = round(start * fps) + 1, round((start + seconds) * fps) + 1
    obj.rotation_mode = "XYZ"
    for path, value in (("location", to and Vector((*to, obj.location.z)[:3])), ("rotation_euler", turn and [a + b for a, b in zip(obj.rotation_euler, _turned(turn))]),
                        ("scale", size and (Vector(obj.scale) * size if isinstance(size, (int, float)) else size))):
        if not value:
            continue
        was = list(getattr(obj, path))
        obj.keyframe_insert(path, frame=first)
        setattr(obj, path, value)
        obj.keyframe_insert(path, frame=(first + end) // 2 if back else end)
        setattr(obj, path, was)
        if back:
            obj.keyframe_insert(path, frame=end)
    for curve in _fcurves(obj.animation_data.action, obj.animation_data) if obj.animation_data else ():
        for key in curve.keyframe_points:
            key.interpolation = "SINE" if back else "LINEAR"
            key.easing = "EASE_IN_OUT"
        if loop and not any(m.type == "CYCLES" for m in curve.modifiers):
            curve.modifiers.new("CYCLES")
    scene.frame_end = max(scene.frame_end, end - 1)
    play()


def _fcurves(action, animation):
    if action is None:
        return []
    if hasattr(action, "fcurves"):
        return list(action.fcurves)
    return [c for layer in action.layers for strip in layer.strips for bag in strip.channelbags for c in bag.fcurves]


HELD: list[dict] = []  # the movements stop() took off: play() goes on with them


def play(on=True):
    if on and HELD:
        PAUSED[:0], HELD[:] = HELD[:], []
        _resume()
    where = view_context()
    if where and bool(where["screen"].is_animation_playing) != bool(on):
        in_view(lambda: bpy.ops.screen.animation_play())


def stop(thing=None):
    """Everything stands as it was drawn (play() goes on); stop(a figure): only that one."""
    if thing is not None:
        _still()
        _drop(_figs(thing))
        return
    play(False)
    _still()
    if PAUSED:
        HELD[:], PAUSED[:] = PAUSED[:], []
    bpy.context.scene.frame_set(1)


# ---------------------------------------------------------------- movements
#
# A figure is what hangs together: a snowman, a man, a car. do(figure, "dance") finds its body, head, arms,
# legs and wheels, and turns them at their joints, so that a hand goes where its arm goes. (Haiku used to
# write each movement itself: 2 to 10 s a time, and hands flew off the arms.) A movement is written to
# Blender's delta channels, which come on top of an object's own place and turn: without it, the drawing
# is as it was.

UP = Vector((0, 0, 1))
PAUSED: list[dict] = []  # movements taken off while a script changes the drawing, see _still
LATEST: list[str] = []   # the figure spoken of last: "it"


class Solid:
    """One part as it stands: its surface, some of its points and its box."""

    def __init__(self, obj):
        self.obj = obj
        self.tree, points = _tree(obj)
        self.points = points[::max(1, len(points) // 120)] or [obj.matrix_world.translation.copy()]
        self.low = Vector(min(p[i] for p in points or self.points) for i in range(3))
        self.high = Vector(max(p[i] for p in points or self.points) for i in range(3))
        self.mid, self.span = (self.low + self.high) / 2, self.high - self.low
        self.size = max(self.span.length, 1e-4)
        self.volume = self.span.x * self.span.y * self.span.z
        if obj.type == "CURVE":  # a thin line has a big box
            self.volume = min(self.volume, self.size * (2 * obj.data.bevel_depth) ** 2)
        ends = [f(self.points, key=lambda p: p[a]) for a in range(3) for f in (min, max)]
        self.feet = ends + self.points[::max(1, len(self.points) // 8)]

    def away(self, point):
        """How far a point is from the surface; 0 inside."""
        hit, normal, _, far = self.tree.find_nearest(point) if self.tree else (self.mid, UP, 0, (point - self.mid).length)
        return 0.0 if hit is None or (point - hit).dot(normal) < 0 else far

    def gap(self, other):
        """How far the surfaces are apart."""
        return min(*map(self.away, other.points), *map(other.away, self.points))

    def touches(self, other, close):
        if self.tree is None or other.tree is None:
            return False
        return bool(self.tree.overlap(other.tree)) or min(map(self.away, other.points)) <= close or min(map(other.away, self.points)) <= close


def _apart(a, b):
    return math.sqrt(sum(max(0.0, a.low[i] - b.high[i], b.low[i] - a.high[i]) ** 2 for i in range(3)))


class Limb:
    """An arm, a leg, a tail: it turns at `at` and points along `way`."""

    def __init__(self, fig, i):
        part, on = fig.solids[i], fig.solids[fig.up[i]]
        far = [(on.away(p), p) for p in part.points]
        least = min(d for d, _ in far)
        near = [p for d, p in far if d <= least + 0.06 * part.size]
        at = sum(near, Vector()) / len(near)
        if max((p - at).length for p in near) > 0.45 * part.size:  # it hangs along the body: turn at its top
            at = self._top(part)
        elif part.span.z > 0.5 * part.size and at.z < part.mid.z and on.away(top := self._top(part)) < 0.35 * part.size and top.z <= on.high.z + 0.2 * part.size:
            at = top
        out = sorted((p for j in fig.under[i] for p in fig.solids[j].points), key=lambda p: (p - at).length)
        out = out[-max(1, len(out) // 6):]
        self.i, self.at, self.tip = i, at, sum(out, Vector()) / len(out)
        self.long = max((self.tip - at).length, 1e-4)
        self.way = (self.tip - at) / self.long
        self.side = self.beat = 1

    @staticmethod
    def _top(part):
        top = [p for p in part.points if p.z >= part.high.z - 0.08 * part.size]
        return sum(top, Vector()) / len(top)


class Figure:
    def __init__(self, solids, links):
        root = max(range(len(solids)), key=lambda i: solids[i].volume)
        order, up, todo = [root], {root: None}, [root]
        while todo:
            i = todo.pop(0)
            for j in links[i]:
                if j not in up:
                    up[j] = i
                    order.append(j)
                    todo.append(j)
        new = {i: n for n, i in enumerate(order)}
        self.solids = [solids[i] for i in order]
        self.up = [None if up[i] is None else new[up[i]] for i in order]
        self.objs = [s.obj for s in self.solids]
        self.names = {o.name for o in self.objs}
        self.kids = [[j for j, u in enumerate(self.up) if u == i] for i in range(len(order))]
        self.under = [[i] for i in range(len(order))]
        for i in reversed(range(1, len(order))):
            self.under[self.up[i]] += self.under[i]
        self.low = Vector(min(s.low[i] for s in self.solids) for i in range(3))
        self.high = Vector(max(s.high[i] for s in self.solids) for i in range(3))
        self.tall, body = max(self.high.z - self.low.z, 1e-3), self.solids[0]
        self.size = max(self.tall, 0.5 * max(self.high.x - self.low.x, self.high.y - self.low.y))
        self.mid = Vector((body.mid.x, body.mid.y, (self.low.z + self.high.z) / 2))
        self.other = None
        self.room = max(self.high.x - self.low.x, self.high.y - self.low.y) / 2
        slants = [Vector((x, y, z)) for x in (-1, 0, 1) for y in (-1, 0, 1) for z in (-1, 0, 1) if abs(x) + abs(y) + abs(z) > 1]
        for s in self.solids:
            if s.size > 0.3 * self.size:  # a snowman that bows stands on the slant of its ball: without it, it sank 0.3 m
                s.feet = s.feet + [max(s.points, key=way.dot) for way in slants]
        self._body()
        self._wheels()
        self._limbs()

    def _body(self):
        def next_to(i, above):
            s, found = self.solids[i], []
            for j in self.kids[i]:
                k = self.solids[j]
                inline = all(abs(k.mid[a] - s.mid[a]) <= 0.35 * max(s.span[a], 0.3 * s.span.z) for a in (0, 1))
                volume = sum(self.solids[n].volume for n in self.under[j])
                if inline and volume >= 0.04 * s.volume and (k.mid.z > s.mid.z + 0.25 * s.span.z if above else
                                                             k.mid.z < s.mid.z and k.low.z > self.low.z + 0.1 * self.tall and self.kids[j]):
                    found.append((volume, j))
            return max(found)[1] if found else None
        self.core, self.hips = [0], []
        while (i := next_to(self.core[-1], True)) is not None:
            self.core.append(i)
        i = 0
        while (i := next_to(i, False)) is not None:
            self.hips.append(i)
        for i in self.kids[0]:  # the chest before a pug's belly: it was a leg, and the two front legs hung on it
            on_ground = [j for j in self.kids[i] if min(self.solids[k].low.z for k in self.under[j]) <= self.low.z + 0.06 * self.tall]
            if i not in (*self.core, *self.hips) and self.solids[i].volume >= 0.25 * self.solids[0].volume and len(on_ground) > 1 \
                    and self.solids[i].low.z > self.low.z + 0.1 * self.tall:
                self.hips.append(i)
        faces = [i for i, s in enumerate(self.solids) if i and s.size >= 0.12 * self.size
                 and sum(self.solids[j].size < 0.4 * s.size for j in self.kids[i]) >= 2]
        round_ = [i for i in faces if self.solids[i].span.z > 0.15 * max(self.solids[i].span)]  # the brim of a hat with a twig on it is no face (a gingerbread man's is flat, but stands)
        self.head = max(round_, key=lambda i: self.solids[i].mid.z) if round_ else \
            next((i for i in reversed(self.core[1:]) if self.solids[i].size >= 0.12 * self.size), None if not faces else max(faces, key=lambda i: self.solids[i].mid.z))
        self.front = Vector((0, -1, 0))
        if self.head is not None and self.head not in self.core:  # an animal looks where its head is
            off = self.solids[self.head].mid - self.solids[0].mid
            a = 0 if abs(off.x) > abs(off.y) else 1
            if abs(off[a]) > 0.25 * self.solids[0].span[a]:
                self.front = Vector((math.copysign(1, off.x), 0, 0)) if a == 0 else Vector((0, math.copysign(1, off.y), 0))

    def _wheels(self):
        self.wheels = []
        for i, s in enumerate(self.solids):
            if not i or s.low.z > self.low.z + 0.06 * self.tall:
                continue
            box = [Vector(c) for c in s.obj.bound_box]
            turn = s.obj.matrix_world.to_3x3()
            sides = [(turn @ Vector([(box[6] - box[0])[a] if a == b else 0 for b in range(3)])) for a in range(3)]
            sides.sort(key=lambda v: v.length)
            thin, wide, widest = sides
            if wide.length > 0.88 * widest.length and thin.length < 0.75 * wide.length and thin.length > 1e-5 \
                    and abs(thin.normalized().z) < 0.2 and widest.length > 0.1 * self.tall and not self._foot(i):
                self.wheels.append((i, s.mid, widest.length / 2))
        if len(self.wheels) < 2:
            self.wheels = []
            return
        s = self.solids[self.wheels[0][0]]
        a = 0 if s.span.x < s.span.y else 1  # the axle
        if a == 1:
            self.front = Vector((1, 0, 0))

    def _twins(self):
        """Left and right are the same kind: an arm on one side and a "tail" on the other are two arms."""
        limbs = self.legs + self.arms + self.tails
        kind = {limb.i: k for k, some in enumerate((self.legs, self.arms, self.tails)) for limb in some}
        for n, a in enumerate(limbs):
            for b in limbs[:n]:
                here, there = a.at - self.mid, b.at - self.mid
                side = here.dot(self.right)
                if abs(side) > 0.03 * self.size and abs(side + there.dot(self.right)) < 0.08 * self.size \
                        and abs((here - there).dot(self.front)) < 0.08 * self.size and abs(here.z - there.z) < 0.08 * self.tall \
                        and 0.8 < self.solids[a.i].size / self.solids[b.i].size < 1.25:
                    kind[a.i] = kind[b.i] = 0 if 0 in (kind[a.i], kind[b.i]) else 1
        self.legs, self.arms, self.tails = ([limb for limb in limbs if kind[limb.i] == k] for k in range(3))

    def _foot(self, i):
        return self.up[i] is not None and self.solids[self.up[i]].volume < 0.02 * self.solids[0].volume

    def _limbs(self):
        self.right = self.front.cross(UP)
        self.arms, self.legs, self.tails = [], [], []
        body = {*self.core, *self.hips} - ({self.head} if self.head else set())
        rolls = {i for i, _, _ in self.wheels}
        above = set()
        n = self.head
        while n is not None:
            above.add(n)
            n = self.up[n]
        for i in range(1, len(self.solids)):
            if self.up[i] not in body or i in body or i in rolls or i in above:
                continue
            limb = Limb(self, i)
            low = min(self.solids[j].low.z for j in self.under[i])
            thick = min(sorted(self.solids[i].span)[1], sorted(self.objs[i].dimensions)[1])  # (a tail that slants fills a wide box)
            if limb.long < 0.13 * self.size:
                continue
            on = self.solids[self.up[i]]
            floor = 0.0 if -0.2 * self.tall < self.low.z < 0 else self.low.z
            if low <= floor + 0.06 * self.tall and limb.at.z >= self.low.z + 0.12 * self.tall and limb.way.z < -0.5 \
                    and self.solids[0].low.z > self.low.z + 0.08 * self.tall:
                self.legs.append(limb)
            elif abs((limb.tip - on.mid).dot(self.right)) > 0.4 * sum(abs(self.right[a]) * on.span[a] for a in (0, 1)) \
                    and limb.at.z > self.low.z + 0.25 * self.tall:
                self.arms.append(limb)
            elif limb.long > 1.6 * thick:
                self.tails.append(limb)
        self._twins()
        for limb in self.arms + self.legs:
            limb.side = 1 if (limb.tip - self.mid).dot(self.right) >= 0 else -1
            limb.beat = limb.side
        if len(self.legs) >= 4:  # four legs step crosswise
            for leg in self.legs:
                leg.beat = leg.side * (1 if (leg.at - self.mid).dot(self.front) >= 0 else -1)
        self.limbed = bool(self.arms or self.legs or self.head is not None)


def _drawn():
    seen = [o for o in bpy.context.scene.objects if o.type in {"MESH", "CURVE", "FONT"} and not o.name.startswith("Ground") and not o.hide_viewport]
    return [o for o in seen if o.get("blackbird")] or seen


FOUND: list = []  # the figures as found last; emptied when the drawing changes


def _gather(solids, groups, links, firm):
    """Legs and hands drawn a little apart from their figure: they walked off without them. What belongs has a
    twin: a part just like it on the figure, or one on the other side of it (the ball beside a boy has none).
    Or it is small and all but touches it: the tag on a dog's collar."""
    def alike(a, b):
        return all(abs(x - y) <= 0.04 * max(x, y, 1e-4) for x, y in zip(sorted(a.span), sorted(b.span)))

    def twins(a, b, mid, size):
        """The same on the two sides of a body."""
        return abs(a.mid.z - b.mid.z) < 0.03 * size and any(abs(a.mid[k] + b.mid[k] - 2 * mid[k]) < 0.06 * size and abs(a.mid[1 - k] - b.mid[1 - k]) < 0.06 * size for k in (0, 1)) and alike(a, b)

    def lowest(g):
        return min(solids[i].low.z for i in groups[g])

    def is_limb(g):
        """An arm with a mitten and fingers has four parts and more, and is no figure: it has a twin, all but touches the body, and hangs in the air or is under it."""
        for big, size in bodies.items():
            part, body = biggest[g], biggest[big]
            if part.volume < 0.1 * body.volume and any(twins(part, s, body.mid, size) for o, ms in groups.items() if o != g for s in (solids[i] for i in ms)) \
                    and (lowest(g) > lowest(big) + 0.1 * size or all(body.low[a] < part.mid[a] < body.high[a] for a in (0, 1))) \
                    and min(_apart(solids[i], solids[j]) for i in groups[g] for j in groups[big]) <= 0.08 * size:
                return True
        return False
    biggest = {g: max((solids[i] for i in ms), key=lambda s: s.volume) for g, ms in groups.items()}
    bodies = {}
    for g, ms in groups.items():
        if len(ms) >= 4:
            low = Vector(min(solids[i].low[a] for i in ms) for a in range(3))
            bodies[g] = (Vector(max(solids[i].high[a] for i in ms) for a in range(3)) - low).length
    bodies = {g: size for g, size in bodies.items() if not is_limb(g)}
    form = {g: tuple(round(v, 2) for v in sorted(biggest[g].span)) for g in groups if g not in bodies}
    crowd = {g for g in form if list(form.values()).count(form[g]) > 16}  # falling snow: one flake on the hat, and all the others came along as its kin

    def belongs(g, big):
        """(how far apart, does it all but touch) for a part that is one of that figure's, else None."""
        part, body, size, mid = biggest[g], biggest[big], bodies[big], biggest[big].mid
        if part.volume >= 0.3 * body.volume or (far := min(_apart(solids[i], solids[j]) for i in groups[g] for j in groups[big])) > 0.3 * size:
            return None
        kin = g not in crowd and any(alike(part, solids[j]) for j in groups[big])
        pair = g not in crowd and any(o != g and o not in bodies and twins(part, biggest[o], mid, size) for o in groups)
        close = 0.02 * size
        hangs = part.volume < 0.03 * body.volume and any(_apart(solids[i], solids[j]) <= close and solids[i].touches(solids[j], close) for i in groups[g] for j in groups[big])
        return (far, hangs) if hangs or kin or pair and far <= 0.15 * size else None
    for big in bodies:
        for g in groups:
            # Empty: a figure before this one took it. With a second and a third figure in the drawing that was
            # "min() iterable argument is empty", and none of them could move any more (2026-12-23).
            if g in bodies or not groups[g] or not (mine := belongs(g, big)):
                continue
            if any((other := belongs(g, o)) and other[0] < mine[0] for o in bodies if o != big):
                continue  # the dog's leg, not the snowman's

            def rank(e):
                a, b = solids[e[0]], solids[e[1]]
                space = _apart(a, b)
                if mine[1] and space <= 0.02 * bodies[big]:  # by its surface: the tag hangs on the collar, not on the head above it
                    space = a.gap(b)
                return space + (0.1 * bodies[big] if alike(a, b) else 0)
            i, j = min(((i, j) for i in groups[g] for j in groups[big]), key=rank)
            links[i].append(j)
            links[j].append(i)
            firm[frozenset((i, j))] = -1.0
            groups[big] = groups[big] + groups[g]
            groups[g] = []


def _rehang(solids, members, links, firm):
    """An arm whose hand rests on a leg hung on that leg, and swung with it. What touches the body itself, and
    hangs on it only by way of something smaller, belongs to the body: the loosest contact on that way is cut."""
    if len(members) < 4:
        return
    body = max(members, key=lambda i: solids[i].volume)
    for _ in range(len(members)):
        up, todo = {body: None}, [body]
        for i in todo:
            for j in links[i]:
                if j not in up:
                    up[j] = i
                    todo.append(j)
        for i in todo[1:]:
            way = [i]
            while way[-1] != body:
                way.append(up[way[-1]])
            size = solids[i].size
            if len(way) < 3 or min(solids[j].size for j in way[1:-1]) > 0.75 * size or size < 0.1 * solids[body].size:
                continue
            if _apart(solids[i], solids[body]) > 0.06 * size or not solids[i].touches(solids[body], 0.06 * size):
                continue
            a, b = max(zip(way, way[1:]), key=lambda e: firm.get(frozenset(e), 0.0))
            if firm.get(frozenset((a, b)), 0.0) < 0:
                continue  # all of it was put there on purpose
            links[a].remove(b)
            links[b].remove(a)
            links[i].append(body)
            links[body].append(i)
            firm[frozenset((i, body))] = 0.0
            break
        else:
            break
    long = {}  # the ends of what is long and thin
    for i in members:
        box = [Vector(c) for c in solids[i].obj.bound_box]
        place = solids[i].obj.matrix_world
        sides = sorted((((place.to_3x3() @ Vector([(box[6] - box[0])[a] if a == b else 0 for b in range(3)])), a) for a in range(3)), key=lambda e: e[0].length)
        if sides[2][0].length > 1.9 * sides[1][0].length:
            mid = place @ ((box[0] + box[6]) / 2)
            long[i] = (mid - sides[2][0] / 2, mid + sides[2][0] / 2)
    up, todo = {body: None}, [body]
    for i in todo:
        for j in links[i]:
            if j not in up:
                up[j] = i
                todo.append(j)
    for i in todo[1:]:
        on, part = up[i], solids[i]
        if i in long or firm.get(frozenset((i, on)), 0.0) < 0:
            continue
        near = lambda k: min((end - part.mid).length for end in long[k])
        if on in long and near(on) <= 0.75 * part.size:
            continue
        for k in sorted(long, key=near):
            if near(k) > 0.75 * part.size:
                break
            chain = k
            while chain not in (None, i):
                chain = up[chain]
            if chain is None and k != body and solids[k].size > 1.3 * part.size and solids[k].touches(part, 0.06 * part.size):
                links[i].remove(on)
                links[on].remove(i)
                links[i].append(k)
                links[k].append(i)
                up[i] = k
                break


def figures():
    """Everything drawn, as figures: what touches or was stuck together belongs together."""
    if FOUND:
        return FOUND
    bpy.context.view_layer.update()
    solids = [Solid(o) for o in _drawn()[-300:]]
    tallest = max((s.high.z for s in solids), default=0)
    flat = [s for s in solids if s.span.z <= 0.15 * max(s.span.x, s.span.y) and s.low.z <= 0.05 * tallest]
    widest = max((s.span.x * s.span.y for s in solids if s not in flat), default=1e9)
    solids = [s for s in solids if s not in flat or s.span.x * s.span.y < 1.5 * widest]  # a slab they all stand on would make them one
    where = {s.obj.name: i for i, s in enumerate(solids)}
    group, links = list(range(len(solids))), [[] for _ in solids]

    def root(i):
        while group[i] != i:
            i = group[i]
        return i

    def tie(i, j):
        if root(i) != root(j):
            group[root(i)] = root(j)
            links[i].append(j)
            links[j].append(i)
    copies: dict = {}
    for s in solids:
        if s.obj.get("from") is not None:
            copies.setdefault(s.obj["from"].name, []).append(s)
    for i, s in enumerate(solids):  # what was put on or stuck to something
        for on in (s.obj.get("joined"), s.obj.parent):
            if on is None:
                continue
            may = ([solids[where[on.name]]] if on.name in where else []) + copies.get(on.name, [])
            if may:
                best = min(may, key=lambda o: _apart(s, o))
                if _apart(s, best) <= 0.3 * max(s.size, best.size):
                    tie(i, where[best.obj.name])
    pairs, firm = [], {frozenset((i, j)): -1.0 for i in range(len(solids)) for j in links[i]}
    for i, a in enumerate(solids):
        for j in range(i):
            b = solids[j]
            close = 0.012 * max(a.size, b.size)
            if root(i) != root(j) and _apart(a, b) <= close:
                small, big = (a, b) if a.size < b.size else (b, a)
                pairs.append((big.away(small.mid) / small.size, i, j, close))
    pairs_by = {(i, j): far for far, i, j, _ in pairs}
    for _, i, j, close in sorted(pairs):
        if root(i) == root(j):
            continue
        sides = [[solids[k] for k in range(len(solids)) if root(k) == root(e)] for e in (i, j)]
        if min(map(len, sides)) >= 4:  # two figures side by side, holding hands or not
            one, two = (sum(s.volume for s in side) for side in sides)
            low = [min(s.low.z for s in side) for side in sides]
            if min(one, two) > 0.3 * max(one, two) and abs(low[0] - low[1]) < 0.1 * tallest:
                box = [[f(s_[k] for s_ in ([p.low for p in side] if f is min else [p.high for p in side])) for f in (min, max) for k in range(3)] for side in sides]
                shared = math.prod(max(0.0, min(box[0][k + 3], box[1][k + 3]) - max(box[0][k], box[1][k])) for k in range(3))
                if shared < 0.25 * min(math.prod(b_[k + 3] - b_[k] for k in range(3)) for b_ in box):  # more than that: a spider's two halves
                    continue
        if solids[i].touches(solids[j], close):
            tie(i, j)
            firm[frozenset((i, j))] = pairs_by[(i, j)]
    groups: dict = {}
    for i in range(len(solids)):
        groups.setdefault(root(i), []).append(i)
    if len(solids) <= 200:
        _gather(solids, groups, links, firm)
        groups = {g: ms for g, ms in groups.items() if ms}
    for members in groups.values():
        _rehang(solids, members, links, firm)
    found = []
    for members in groups.values():
        new = {i: n for n, i in enumerate(members)}
        found.append(Figure([solids[i] for i in members], [[new[j] for j in links[i]] for i in members]))
    FOUND[:] = found
    return found


ANYONE = {"man", "guy", "person", "character", "human"}
PEOPLE = ANYONE | {"boy", "girl", "woman", "robot", "kid", "child"}
GENERIC = PEOPLE | {"figure", "one", "thing", "drawing", "model", "body"}
PLURAL = {"men": "man", "women": "woman", "snowmen": "snowman", "people": "person", "wolves": "wolf", "fish": "fish", "children": "child", "mice": "mouse", "geese": "goose", "buses": "bus"}
ALSO = {word: kind for kind, words in {  # what else one may be called: the doggy, both dogs (one of them is a pug)
    "dog": "doggy doggie puppy pup hound pug poodle retriever labrador bulldog beagle husky dachshund corgi chihuahua terrier shepherd dalmatian",
    "cat": "kitty kitten pussycat", "horse": "pony foal stallion mare", "rabbit": "bunny hare", "cow": "bull calf ox", "deer": "reindeer elk moose stag", "car": "automobile"}.items() for word in words.split()}
BEASTS = {"dog", "cat", "horse", "cow", "sheep", "goat", "pig", "lion", "tiger", "bear", "wolf", "fox", "deer", "elephant", "giraffe", "zebra", "camel", "donkey", "mouse", "rabbit"}
VEHICLES = {"car", "truck", "bus", "van", "lorry", "taxi", "jeep", "tractor", "wagon", "train", "cart", "vehicle"}
KNOWN = BEASTS | VEHICLES | PEOPLE | set(ALSO.values()) | {"snowman", "santa", "elf", "angel", "doll", "teddy", "monkey", "penguin", "bird", "duck", "goose", "chicken", "chick", "owl", "frog", "turtle", "spider",
                                                           "dinosaur", "dragon", "unicorn", "tree", "flower", "house", "chair", "table", "bed", "sofa", "bench", "stool", "lamp"}
PARTS = {"body", "head", "arm", "leg", "hand", "foot", "eye", "ear", "wheel", "part", "left", "right", "front", "back", "cube", "sphere", "cylinder", "cone", "torus", "line", "shape", "snow",
         "ball", "box", "icosphere", "capsule", "dome", "circle", "curve", "lathe", "object", "mesh"}


def _one_of(word):
    word = word.lower().strip()
    return PLURAL.get(word) or (word[:-3] + "y" if word.endswith("ies") else word[:-2] if re.search("(?:x|ch|sh|ss)es$", word) else
                                word[:-1] if word.endswith("s") and not word.endswith(("ss", "us")) else word)  # (the foxes; the bus)


def _words(name):
    """DogLegA, dog_leg.001 → dog, leg, a"""
    return [w.lower() for w in re.split(r"[\W\d_]+|(?<=[^\W\d_A-Z])(?=[A-Z])", name) if w]


def _says(name, word):
    """SnowManHat says snow, man, hat and snowman."""
    words = _words(name)
    return any("".join(words[i:j]) == word for i in range(len(words)) for j in range(i + 1, len(words) + 1))


def _mostly(fig, word):
    """Do most of its parts say so, and not only the small ones? A snowman with twelve pieces of coal is no coal."""
    say = [s.volume for s in fig.solids if _says(s.obj.name, word)]
    return len(say) * 2 > len(fig.solids) and sum(say) >= 0.05 * sum(s.volume for s in fig.solids)


def _called_so(fig):
    """What a figure is called: as it was asked for, or as most of its parts are (DogBody, DogLeg); None if nobody said."""
    if told := next((o["is"] for o in fig.objs if o.get("is")), None):
        return told
    if len(fig.objs) == 1:
        return " ".join(_words(fig.objs[0].name)) or None
    words = [w for o in fig.objs for w in dict.fromkeys(_words(o.name)) if len(w) > 1 and w not in PARTS]
    word = max(dict.fromkeys(words), key=words.count, default=None)
    return word if word and _mostly(fig, word) else None


def _is_snowman(fig):
    """Balls on top of each other, the lowest the largest, and no legs."""
    balls = [fig.solids[i] for i in fig.core[:2]]
    return len(balls) == 2 and not fig.legs and not fig.wheels and all(min(b.span) > 0.7 * max(b.span) for b in balls) and balls[1].volume < balls[0].volume


def _looks_like(fig, word):
    """Built by hand it is Body, Chest, Head, ArmR ...: nobody told its name, but one sees what it is. The same when
    the name says nothing of that (Frosty, Rex, BigBody); a penguin is no snowman, and a horse no dog."""
    name = ALSO.get(name := _called_so(fig), name)
    unknown = name not in KNOWN
    if word == "snowman":
        return (unknown or name in ANYONE) and _is_snowman(fig)
    if word in {"animal", "pet"}:
        return name in BEASTS or unknown and len(fig.legs) >= 4
    if word in PEOPLE:  # a snowman is also a man, but no girl; a dog is neither
        upright = not fig.wheels and len(fig.legs) < 4 and fig.head is not None
        return upright and (unknown or name in PEOPLE or name.endswith("man") if word in ANYONE else unknown and not _is_snowman(fig))
    return unknown and (word in BEASTS and len(fig.legs) >= 4 or word in VEHICLES and bool(fig.wheels))


def _all_there(figs):
    """a snowman (Body), a dog, 2 × pug: said when someone asks for one that is not there."""
    names = []
    for f in figs:
        name = _called_so(f)
        names.append(name or f"{'snowman' if _is_snowman(f) else 'figure'} ({f.objs[0].name})")
    count = {n: names.count(n) for n in names}
    return ("there are: " if len(names) > 1 else "there is: ") + ", ".join(f"{k} × {n}" if k > 1 else f"{'an' if n[0] in 'aeiou' else 'a'} {n}" for n, k in list(count.items())[:12])


def _who_is(word, figs, alive, many):
    """The figures of that name; many: "the dogs", also the one that is a pug."""
    kind = ALSO.get(word, word)
    named = [f for f in figs if any(o.get("is") == word for o in f.objs)] or [f for f in figs if _mostly(f, word)]
    if many or not named:
        alike = [f for f in figs if ALSO.get(name := _called_so(f), name) == kind]
        named = [f for f in figs if f in named or f in alike] if many else [f for f in alike if _called_so(f) == kind] or alike
    if not named and word in GENERIC and len(alive) == 1:
        return alive
    if not named or many and len(named) == 1 and kind not in PEOPLE:  # (both snowmen, and only one of them has a name)
        alike = named + [f for f in alive if f not in named and _looks_like(f, kind)]
        named = alike if len(alike) == 1 or many or kind == "snowman" else []  # (of two snowmen the newest, as when they have names)
    return named


def _meant(who="it", can=None):
    """The figures someone means by it, them, both or the snowman."""
    figs = figures()
    if not figs:
        raise LookupError("nothing is drawn")
    who = re.sub(r"^(?:both|all|the|my|your|our|two|of|each|every|these|those|this|that)\s+(?=\w)", "", str(who or "it").lower().strip())
    who = re.sub(r"^(?:(?:of|the|two|three|four|these|those)\s+)+(?=\w)", "", who)
    who = re.sub(r"(?<=\w)(?:['’]s?|s)\s+(?:left |right )?(?:hands?|arms?|paws?|legs?|foot|feet|head)$", "", who) or "it"
    most = max(f.solids[0].volume for f in figs)
    alive = [f for f in figs if f.limbed or f.wheels] or [f for f in figs if f.solids[0].volume >= 0.02 * most]
    if can == "drive":
        alive = [f for f in figs if f.wheels] or alive
    several = who in {"two", "three", "four", "them", "they", "both", "all", "everyone", "everybody", "everything", "these", "those"}
    if not several and who not in {"it", "him", "her", "he", "she", "this", "that", "one"}:
        last = who if re.search(r"['’]|\b(?:of|on|in|with|from|for|by|near)\b", who) else who.split()[-1]
        for name in dict.fromkeys((who, who.replace(" ", ""), last)):  # the snow man, the big dog; not the scarf of the snowman
            word = _one_of(name)
            if named := _who_is(word, figs, alive, word != name):
                return named if word != name or len(named) == 1 else [_newest(named)]
        raise LookupError(f"there is no {_one_of(who)} here; {_all_there(alive)}")
    if several:
        return alive
    return [f for f in alive if LATEST and LATEST[0] in f.names][:1] or [_newest(alive)]


def _newest(figs):
    return max(figs, key=lambda f: max(bpy.context.scene.objects.find(n) for n in f.names))


def figure(thing="it"):
    """All parts of the figure that this part belongs to, or of "it", "them", "the snowman"."""
    if isinstance(thing, str) and bpy.data.objects.get(thing) is None:
        return [o for f in _meant(thing) for o in f.objs]
    names = {o.name for o in _things(thing)}
    return [o for f in figures() if names & f.names for o in f.objs]


def _figs(thing, can=None):
    if thing is None or (isinstance(thing, str) and bpy.data.objects.get(thing) is None):
        return _meant(thing, can)
    names = {o.name for o in _things(thing)}
    found = [f for f in figures() if names & f.names]
    if not found:
        raise LookupError("that is not a figure that can move")
    return found


class Pose:
    """One moment of a movement: what the whole does and how far each joint is turned."""

    def __init__(self, fig):
        self.fig, self.whole, self.air = fig, Matrix(), 0.0
        self.joint: dict = {}
        self.loose: dict = {}
        self.free = False  # does not stand on the ground

    def slide(self, by):
        self.whole = Matrix.Translation(by) @ self.whole

    def roll(self, axis, degrees, at=None):
        self.whole = _about(at or self.fig.mid, axis, degrees) @ self.whole

    def spin(self, degrees):
        self.roll(UP, degrees)

    def tip(self, degrees):
        """Forward (or back)."""
        self.roll(self.fig.right, -degrees)

    def face(self, way):
        f = self.fig.front
        self.spin(math.degrees(math.atan2(f.x * way.y - f.y * way.x, f.x * way.x + f.y * way.y)))

    def bend(self, i, axis, degrees, at=None):
        if at is None:
            at = Limb(self.fig, i).at if i not in self.fig.pivots else self.fig.pivots[i]
            self.fig.pivots[i] = at
        self.joint[i] = _about(at, axis, degrees) @ self.joint.get(i, Matrix())

    def swing(self, leg, degrees):
        """The leg forward (or back)."""
        self.bend(leg.i, self.fig.right, degrees, leg.at)

    def reach(self, arm, up=0.0, ahead=0.0):
        """Point the arm: up from -90 (hanging) to 90 (high), ahead from 0 (to the side) to 90 (forward)."""
        side = self.fig.right * arm.side
        up, ahead = math.radians(up), math.radians(ahead)
        flat = side * math.cos(ahead) + self.fig.front * math.sin(ahead)
        turn = side.rotation_difference(flat * math.cos(up) + UP * math.sin(up)) @ arm.way.rotation_difference(side)
        self.joint[arm.i] = Matrix.Translation(arm.at) @ turn.to_matrix().to_4x4() @ Matrix.Translation(-arm.at)

    def solve(self):
        """Where every part has gone, as a matrix that takes it there from where it stands."""
        fig, went = self.fig, []
        for i, up in enumerate(fig.up):
            went.append((self.whole if up is None else went[up]) @ self.joint.get(i, Matrix()))
        for i, m in self.loose.items():
            went[i] = m
        if not self.loose and not self.free:
            low = min((went[i] @ p).z for i, s in enumerate(fig.solids) for p in s.feet)
            lift = Matrix.Translation((0, 0, fig.low.z + self.air - low))
            went = [lift @ m for m in went]
        return went


def _about(at, axis, degrees):
    return Matrix.Translation(at) @ Matrix.Rotation(math.radians(degrees), 4, axis) @ Matrix.Translation(-at)


def _ease(x):
    x = min(1.0, max(0.0, x))
    return x * x * (3 - 2 * x)


MOVES: dict = {}


def _movement(seconds, again=0.0):
    """seconds: how long it takes. again: it is done once, and starts over only after so many seconds."""
    def keep(f):
        MOVES[f.__name__.strip("_")] = (f, seconds, again)
        return f
    return keep


@_movement(2)
def dance(fig, p, u, o):
    w = 2 * math.pi * u
    stiff = not fig.arms and not fig.legs and len(fig.core) < 2
    p.air = fig.tall * (0.16 if stiff else 0.05) * (1 - math.cos(2 * w)) / 2
    p.roll(fig.front, (13 if stiff else 5) * math.sin(w), fig.mid * Vector((1, 1, 0)) + UP * fig.low.z)
    p.spin(28 * math.sin(w))
    p.slide(fig.right * 0.08 * fig.size * math.sin(w))
    for k, i in enumerate(fig.core[1:]):
        p.bend(i, fig.front, (9 if fig.solids[i].size > 0.1 * fig.size else 0) * math.sin(w + 0.7 * k))
    for arm in fig.arms:
        p.reach(arm, 22 + 50 * math.sin(2 * w) * arm.side, 25 + 20 * math.cos(w))
    for leg in fig.legs:
        p.swing(leg, 32 * max(0.0, math.sin(2 * w) * leg.beat))
    for tail in fig.tails:
        p.bend(tail.i, UP, 25 * math.sin(2 * w), tail.at)


@_movement(2)
def breakdance(fig, p, u, o):
    w = 2 * math.pi * u
    for leg in fig.legs:
        p.swing(leg, 38 * math.sin(2 * w) * leg.beat)
        p.bend(leg.i, fig.front, -30 * leg.side, leg.at)
    for arm in fig.arms:
        p.reach(arm, 48 + 8 * math.sin(2 * w))
    p.roll(fig.right, 180)
    p.roll(fig.front, 10 * math.sin(w))
    p.spin(720 * u)


@_movement(1.5, again=12)
def headstand(fig, p, u, o):
    for arm in fig.arms:
        p.reach(arm, arm_rest(fig, arm) + (52 - arm_rest(fig, arm)) * _ease(1.5 * u))
    for leg in fig.legs:
        p.bend(leg.i, fig.front, -16 * leg.side * math.sin(math.pi * u), leg.at)
    p.tip(180 * _ease(u))


@_movement(1.5, again=12)
def handstand(fig, p, u, o):
    for arm in fig.arms:
        p.reach(arm, arm_rest(fig, arm) + (84 - arm_rest(fig, arm)) * _ease(2 * u))
    p.tip(180 * _ease(u))


def arm_rest(fig, arm):
    return math.degrees(math.asin(max(-1, min(1, arm.way.z))))


@_movement(1)
def jump(fig, p, u, o):
    up = max(0.0, math.sin(2 * math.pi * (u - 0.12) / 1.5)) if u > 0.12 else 0.0
    p.air = 0.42 * fig.tall * up
    for arm in fig.arms:
        p.reach(arm, -45 + 105 * up, 15)
    for leg in fig.legs:
        p.swing(leg, 22 * up * leg.beat)


@_movement(1.6)
def flip(fig, p, u, o):
    v = min(1.0, max(0.0, (u - 0.18) / 0.64))
    p.air = 0.9 * fig.tall * 4 * v * (1 - v)
    for arm in fig.arms:
        p.reach(arm, -40 + 90 * math.sin(math.pi * u), 30)
    for leg in fig.legs:
        p.swing(leg, 55 * math.sin(math.pi * v))
    p.tip((-360 if o.get("back") else 360) * (v - math.sin(2 * math.pi * v) / (4 * math.pi)))


@_movement(4)
def cartwheel(fig, p, u, o):
    out = _ease(2 * u) if u < 0.5 else 1 - _ease(2 * u - 1)
    for arm in fig.arms:
        p.reach(arm, 60)
    for leg in fig.legs:
        p.bend(leg.i, fig.front, -30 * leg.side, leg.at)
    p.roll(fig.front, 360 * out)
    p.slide(fig.right * fig.tall * 1.2 * (out - 0.5))


@_movement(2)
def spin(fig, p, u, o):
    for arm in fig.arms:
        p.reach(arm, 12)
    p.spin(360 * u)


def _path(fig, p, u, o, wide):
    """Round in a circle, round something, or to a place."""
    if to := o.get("to"):
        way = Vector((to[0], to[1], 0)) - Vector((fig.mid.x, fig.mid.y, 0))
        if way.length > 1e-3:
            p.face(way.normalized())
            p.slide(way * min(1.0, u))
        return
    a, r = 2 * math.pi * u, wide * fig.size
    if o.get("around"):
        x, y, r = o["around"]
        p.slide((x - fig.mid.x, y - fig.mid.y, 0))
    p.face(Vector((-math.sin(a), math.cos(a), 0)))
    p.slide(Vector((math.cos(a) * r, math.sin(a) * r, 0)))


def _gait(fig, p, u, o, steps, stride, wide, lean=0, arms=26):
    w = 2 * math.pi * u * steps
    going = 1.0 if not o.get("to") else min(1.0, 8 * u, 8 * (1 - u))
    for leg in fig.legs:
        p.swing(leg, stride * going * math.sin(w) * leg.beat)
    for arm in fig.arms:
        p.reach(arm, -78)
        p.bend(arm.i, fig.right, -arms * going * math.sin(w) * arm.side, arm.at)
    if not fig.legs:  # it hops or waddles along
        p.air = 0.06 * fig.tall * abs(math.sin(w))
        p.roll(fig.front, 7 * going * math.sin(w))
    if fig.head is not None and fig.head not in fig.core:
        p.bend(fig.head, fig.right, 4 * math.sin(2 * w))
    for tail in fig.tails:
        p.bend(tail.i, UP, 20 * math.sin(w), tail.at)
    p.tip(lean * going)
    _path(fig, p, u, o, wide)


@_movement(6)
def walk(fig, p, u, o):
    _gait(fig, p, u, o, o.get("steps", 6), 27, 0.5)


@_movement(4)
def run(fig, p, u, o):
    _gait(fig, p, u, o, o.get("steps", 8), 46, 0.8, lean=9, arms=50)


@_movement(6)
def drive(fig, p, u, o):
    length = Vector((o["to"][0] - fig.mid.x, o["to"][1] - fig.mid.y)).length if o.get("to") else \
        2 * math.pi * (o["around"][2] if o.get("around") else 0.9 * fig.size)
    for i, at, r in fig.wheels:
        turns = length / (2 * math.pi * r)
        p.bend(i, UP.cross(fig.front), 360 * (turns if o.get("to") else round(turns)) * min(1.0, u), at)
    _path(fig, p, u, o, 0.9)


@_movement(1)
def wave(fig, p, u, o):
    w = 2 * math.pi * u
    side = -1 if o.get("side") == "left" else 1
    arm = max((a for a in fig.arms if a.side == side), key=lambda a: a.long, default=None) or next(iter(fig.arms), None)
    if arm is not None:
        p.reach(arm, 58 + 24 * math.sin(2 * w), 8)
        if o.get("side") == "both":
            for other in fig.arms:
                p.reach(other, 58 + 24 * math.sin(2 * w), 8)
    elif len(fig.legs) >= 4:  # a dog gives its paw
        paw = max(fig.legs, key=lambda g: (g.at - fig.mid).dot(fig.front) * 2 + g.side * side * 0.1 * fig.size)
        p.swing(paw, 80 + 16 * math.sin(2 * w))
    else:
        p.roll(fig.front, 14 * math.sin(w), Vector((fig.mid.x, fig.mid.y, fig.low.z)))
    if fig.head is not None:
        p.bend(fig.head, fig.front, 5 * math.sin(w))


@_movement(0.6, again=60)
def raise_(fig, p, u, o):
    for arm in _which(fig, o):
        p.reach(arm, arm_rest(fig, arm) + (80 - arm_rest(fig, arm)) * _ease(u))


@_movement(0.6, again=60)
def lower(fig, p, u, o):
    for arm in fig.arms if not o.get("side") else _which(fig, o):
        p.reach(arm, arm_rest(fig, arm) + (-80 - arm_rest(fig, arm)) * _ease(u))


@_movement(0.6, again=60)
def point(fig, p, u, o):
    for arm in _which(fig, o):
        p.reach(arm, arm_rest(fig, arm) * (1 - _ease(u)), 80 * _ease(u))


def _which(fig, o):
    side = {"left": (-1,), "both": (1, -1)}.get(o.get("side"), (1,))
    return [a for a in fig.arms if a.side in side] or fig.arms[:1]


@_movement(1)
def clap(fig, p, u, o):
    shut = (1 - math.cos(4 * math.pi * u)) / 2
    for arm in fig.arms:
        p.reach(arm, 8, 48 + 36 * shut)
    if not fig.arms:
        dance(fig, p, u, o)


@_movement(1.5)
def kick(fig, p, u, o):
    a = -30 * math.sin(math.pi * u / 0.3) if u < 0.3 else 85 * math.sin(math.pi * (u - 0.3) / 0.5) if u < 0.8 else 0
    side = -1 if o.get("side") == "left" else 1
    for leg in [g for g in fig.legs if g.side == side][:1]:
        p.swing(leg, a)
    for arm in fig.arms:
        p.reach(arm, -25, -a * 0.4 * arm.side * side)
    p.tip(-a * (0.12 if fig.legs else 0.5))


@_movement(1)
def punch(fig, p, u, o):
    w = 2 * math.pi * u
    for arm in fig.arms:
        p.reach(arm, 4, 52 + 36 * math.sin(w) * arm.side)
    for leg in fig.legs:
        p.swing(leg, 12 * leg.beat)
    p.spin(18 * math.sin(w))


@_movement(2)
def fight(fig, p, u, o):
    w = 2 * math.pi * u
    if fig.other is None:
        return punch(fig, p, 2 * u % 1.0, o)
    turn = 1 if o.get("first") else -1  # one hits while the other ducks back
    hit = max(0.0, math.sin(w) * turn)
    hurt = max(0.0, -math.sin(w) * turn)
    for arm in fig.arms:
        p.reach(arm, 6 - 30 * hurt, 45 + 42 * hit * (1 if math.sin(3 * w) * arm.side > 0 else 0.2))
    for leg in fig.legs:
        p.swing(leg, (14 + 40 * max(0.0, hit - 0.8) * 5 * (leg.beat > 0)) * leg.beat)
    p.tip(12 * hit - 24 * hurt)
    _meet(fig, p, 0.75 + 0.12 * hurt - 0.1 * hit)


@_movement(3)
def hug(fig, p, u, o):
    w = 2 * math.pi * u
    for arm in fig.arms:
        p.reach(arm, 6, 72)
    p.roll(fig.front, 5 * math.sin(w))
    if fig.other is not None:
        _meet(fig, p, 0.42)


def _meet(fig, p, room):
    """Face the other one, that close: room is a share of an arm's reach beyond the bodies."""
    way = Vector((fig.other.mid.x - fig.mid.x, fig.other.mid.y - fig.mid.y, 0))
    far = max(way.length, 1e-3)
    p.face(way / far)
    deep = sum(max(f.solids[i].span.y for i in f.core[:2]) for f in (fig, fig.other)) / 2
    arm = max((a.long for a in fig.arms + fig.other.arms), default=0.2 * fig.size)
    p.slide(way / far * max(0.0, far - deep - arm * 1.3 * room) / 2)


@_movement(1.2)
def nod(fig, p, u, o):
    a = 20 * (1 - math.cos(4 * math.pi * u)) / 2
    p.bend(fig.head, fig.right, -a) if fig.head is not None else p.tip(a / 2)


@_movement(1.2)
def no(fig, p, u, o):
    a = 32 * math.sin(2 * math.pi * u)
    p.bend(fig.head, UP, a) if fig.head is not None else p.spin(a)


@_movement(0.5)
def shake(fig, p, u, o):
    w = 2 * math.pi * u
    p.roll(fig.front, 6 * math.sin(2 * w))
    p.slide(fig.right * 0.03 * fig.size * math.sin(2 * w + 1))
    for arm in fig.arms:
        p.reach(arm, 15 + 20 * math.sin(2 * w) * arm.side, 20)


@_movement(3)
def bow(fig, p, u, o):
    a = 42 * _ease(2.5 * (1 - abs(2 * u - 1)))
    for leg in fig.legs:
        p.swing(leg, a)
    for arm in fig.arms:
        p.reach(arm, -80)
    p.tip(a)


@_movement(0.9, again=60)
def sit(fig, p, u, o):
    for leg in fig.legs:
        p.swing(leg, 86 * _ease(u))
        p.bend(leg.i, UP, 8 * leg.side * _ease(u), leg.at)


@_movement(1.2, again=60)
def lie(fig, p, u, o):
    p.tip(-90 * _ease(u))


@_movement(1.1, again=30)
def fall(fig, p, u, o):
    a = 90 * min(1.0, (u / 0.7) ** 2) - 9 * math.sin(math.pi * max(0.0, u - 0.7) / 0.3)
    for arm in fig.arms:
        p.reach(arm, arm_rest(fig, arm) * (1 - u) + 50 * u, 40 * math.sin(math.pi * u))
    p.tip(-a if o.get("back") else a)


@_movement(1.8, again=60)
def crush(fig, p, u, o):
    """Into its parts: they fly apart and come to lie on the ground."""
    t = 1.8 * u
    pull = 9.8 * max(0.35, fig.tall / 2)
    for i, s in enumerate(fig.solids):
        luck = random.Random(f"{i} {len(fig.solids)}")
        out = Vector((s.mid.x - fig.mid.x, s.mid.y - fig.mid.y, 0)) / fig.size
        a = luck.uniform(0, 2 * math.pi)
        v = (out + Vector((math.cos(a), math.sin(a), 0)) * luck.uniform(0.25, 0.7)) * fig.size * 0.9
        rise = luck.uniform(0.6, 1.7) * fig.tall
        if i not in fig.lying:
            box = max(range(3), key=lambda k: s.span[k])
            long = Vector([1.0 if k == box else 0.0 for k in range(3)])
            b = luck.uniform(0, 2 * math.pi)
            flat = long.rotation_difference(Vector((math.cos(b), math.sin(b), 0)))
            fig.lying[i] = (flat, s.mid.z + min((flat @ (q - s.mid)).z for q in s.points))
        flat, low = fig.lying[i]
        drop = low - fig.low.z  # how much further down than where it is now
        lands = (rise + math.sqrt(max(0.0, rise * rise + 2 * pull * drop))) / pull
        at = min(t, lands)
        turn = Quaternion().slerp(flat, at / lands)
        by = v * at + UP * (rise * at - pull / 2 * at * at if t < lands else -drop)
        p.loose[i] = Matrix.Translation(s.mid + by) @ turn.to_matrix().to_4x4() @ Matrix.Translation(-s.mid)


@_movement(1.8, again=60)
def assemble(fig, p, u, o):
    if u < 1:
        crush(fig, p, 1 - _ease(u), o)


@_movement(4)
def fly(fig, p, u, o):
    w = 2 * math.pi * u
    for arm in fig.arms:
        p.reach(arm, 32 * math.sin(4 * w))
    for leg in fig.legs:
        p.swing(leg, -25 + 6 * math.sin(2 * w) * leg.beat)
    if fig.legs and len(fig.core) > 1 and len(fig.legs) < 4:
        p.tip(40)
    p.air = fig.tall * (0.5 + 0.07 * math.sin(2 * w))
    _path(fig, p, u, o, 0.8)


@_movement(4)
def takeoff(fig, p, u, o):
    t = 4 * u
    if t < 1:
        p.slide(fig.right * 0.012 * fig.size * math.sin(16 * math.pi * t))
    p.air = fig.tall * 0.55 * max(0.0, t - 1) ** 2


@_movement(2)
def swing(fig, p, u, o):
    p.free = True
    p.roll(fig.front, 24 * math.sin(2 * math.pi * u), Vector((fig.mid.x, fig.mid.y, fig.high.z)))


@_movement(2)
def rock(fig, p, u, o):
    p.roll(fig.front, 13 * math.sin(2 * math.pi * u))


@_movement(3)
def roll(fig, p, u, o):
    far = 1.2 * fig.size * math.sin(2 * math.pi * u)
    p.roll(fig.front, -math.degrees(far / (fig.tall / 2)))
    p.slide(fig.right * -far)


SAME = {"dancing": "dance", "disco": "dance", "groove": "dance", "breakdancing": "breakdance", "headspin": "breakdance", "head stand": "headstand",
        "hand stand": "handstand", "hop": "jump", "bounce": "jump", "backflip": "flip", "somersault": "flip", "frontflip": "flip", "turn": "spin",
        "twirl": "spin", "rotate": "spin", "march": "walk", "stroll": "walk", "jog": "run", "sprint": "run", "race": "drive", "greet": "wave",
        "say hello": "wave", "say hi": "wave", "applaud": "clap", "box": "punch", "wrestle": "fight", "cuddle": "hug", "nod yes": "nod",
        "shake head": "no", "say yes": "nod", "say no": "no", "tremble": "shake", "shiver": "shake", "wiggle": "shake", "vibrate": "shake",
        "sit down": "sit", "lie down": "lie", "sleep": "lie", "die": "fall", "faint": "fall", "collapse": "fall", "trip": "fall", "topple": "fall",
        "crash": "crush", "break": "crush", "shatter": "crush", "explode": "crush", "smash": "crush", "destroy": "crush", "burst": "crush",
        "fall apart": "crush", "reassemble": "assemble", "rebuild": "assemble", "repair": "assemble", "fix": "assemble", "hover": "fly",
        "float": "fly", "flap": "fly", "launch": "takeoff", "take off": "takeoff", "blast off": "takeoff", "sway": "rock", "raise hand": "raise", "hand up": "raise", "hands up": "raise", "arms up": "raise", "hands down": "lower", "arms down": "lower"}


TRAVELS = {"walk", "run", "drive", "fly"}
HOPS = {"jump", "flip", "cartwheel", "roll", "spin"}  # these get there by doing it, again and again


def _move_called(what):
    word = re.sub(r"[_\s-]+", " ", str(what).lower()).strip()
    for w in (word, re.sub(r"ing$", "", word), re.sub(r"ing$", "e", word), re.sub(r"(.)\1ing$", r"\1", word), word.replace(" ", "")):
        if w in MOVES or w in SAME:
            return SAME.get(w, w)
    raise ValueError(f"no movement is called {what!r}; there is: {', '.join(MOVES)}")


def _beside(where, figs, fig):
    """A place, or the place next to a thing (and that thing)."""
    if not isinstance(where, (str, bpy.types.Object, list)) and len(where) >= 2 and all(isinstance(v, (int, float)) for v in where):
        return [float(v) for v in tuple(where)[:2]], None
    rest = [f for f in figures() if f not in figs]
    if isinstance(where, str) and where.lower().strip() in {"it", "him", "her", "them", "he", "she", "this", "that", "the other", "the other one"}:
        found = [f for f in rest if f.limbed or f.wheels] or rest
        found = [_newest(found)] if found else []
    else:
        found = [f for f in _figs(where) if f not in figs]
    if not found:
        raise LookupError(f"there is nothing else here called {where!r}")
    other = found[0]
    way = Vector((other.mid.x - fig.mid.x, other.mid.y - fig.mid.y, 0))
    stop = Vector((other.mid.x, other.mid.y, 0)) - (way.normalized() if way.length else Vector((0, 1, 0))) * (other.room + 0.6 * fig.room)
    return [stop.x, stop.y], other


def do(thing=None, what="dance", to=None, around=None, side=None, speed=1.0, back=False):
    """Let a whole figure do something it knows (see MOVES). thing: any of its parts, or "it", "them", "the snowman".
    what: one movement, or a list of them, one after another."""
    words = [str(w).lower() for w in (what if isinstance(what, (list, tuple)) else [what])][:12]
    moves = [_move_called(w) for w in words]
    figs = _figs(thing, moves[0])
    if to is not None and len(moves) == 1 and moves[0] not in TRAVELS | HOPS:
        if moves[0] in ("fight", "hug") and (other := _beside(to, figs, figs[0])[1]) is not None:
            figs, to = figs[:1] + [other], None
        else:  # go there first
            words, moves = ["walk", *words], ["walk", *moves]
    _drop(figs)
    for n, fig in enumerate(figs):
        acts = []
        for word, move in zip(words, moves):
            act = {"do": move, "speed": max(0.1, min(10.0, float(speed))), "script": SCRIPT[0]}
            if to is not None and (move in TRAVELS or len(moves) == 1):
                act["to"] = _beside(to, figs, fig)[0]
            elif to is not None:
                goal = _beside(to, figs, fig)[0]
                act["facing"] = [goal[0] - fig.mid.x, goal[1] - fig.mid.y]
            if around is not None and move in TRAVELS:
                at, other = _beside(around, figs, fig)
                act["around"] = [*at, 1.5 * fig.size] if other is None else [other.mid.x, other.mid.y, 1.15 * (other.room + max(fig.room, 0.3 * fig.size))]
            if side in ("left", "right", "both"):
                act["side"] = side
            if back or "back" in word:
                act["back"] = True
            if move in ("fight", "hug") and len(figs) > 1 and to is None:
                k = n ^ 1 if n ^ 1 < len(figs) else n - 1
                act["with"], act["first"] = figs[k].objs[0].name, n % 2 == 0
            acts.append(act)
        PAUSED.append({"acts": acts, "names": sorted(fig.names)})
    LATEST[:] = [figs[-1].objs[0].name]
    BEGIN[0] = True
    return thing


def animate(thing, to=None, turn=None, size=None, seconds=2.0, back=False, start=0.0, loop=True):
    """Move a part to a place, turn it by degrees or grow it, with all that hangs on it. back: and return. loop: again and again."""
    objs, figs, todo = _things(thing), figures(), []
    seconds, start = max(0.05, min(60.0, float(seconds))), max(0.0, min(60.0, float(start)))
    for obj in objs:
        if not any(obj.name in f.names for f in figs):  # a lamp, the camera, the ground
            _animate_alone(obj, to, turn, size, seconds, back, start, loop)
    for fig in figs:
        mine = [i for i, o in enumerate(fig.objs) if o in objs]
        tops = [i for i in mine if not any(i != j and i in fig.under[j] for j in mine)]
        groups: list[list[int]] = []
        for i in tops:  # blades that meet in the middle turn as one, two eyes each by itself
            meets = [g for g in groups if any(_apart(fig.solids[i], fig.solids[j]) <= 0.05 * fig.solids[i].size for j in g)]
            groups = [g for g in groups if g not in meets] + [[i, *(j for g in meets for j in g)]]
        todo += [(fig, g) for g in groups]
    for fig, group in todo:
        acts = _acts(fig)
        names = sorted(fig.objs[i].name for i in group)
        acts = [a for a in acts if a.get("parts") != names or (start > 0 and a.get("script") == SCRIPT[0])]
        if 0 in group:  # the whole of it: this replaces what it did before
            acts = [a for a in acts if a.get("script") == SCRIPT[0]]
        act = {"parts": names, "seconds": seconds, "back": bool(back), "start": start, "loop": bool(loop), "script": SCRIPT[0]}
        if to is not None:
            low, high = _box([fig.objs[j] for i in group for j in fig.under[i]])
            here = fig.objs[group[0]].matrix_world.translation if len(objs) == 1 else (low + high) / 2
            goal = Vector((*to, here.z)[:3])
            for a in acts:
                if a.get("parts") == names and a.get("by") and not a["back"]:
                    here = here + Vector(a["by"])
            act["by"] = list(goal - here)
        if turn is not None:
            act["turn"] = [float(a) for a in ((0, 0, turn) if isinstance(turn, (int, float)) else turn)]
        if size is not None:
            act["size"] = [float(v) for v in ((size,) * 3 if isinstance(size, (int, float)) else size)]
        same = ("by", "turn", "size", "seconds", "back", "start")
        at = min(group)
        up, twin = fig.up[at], False
        while up is not None:  # every part told the same, one by one: the whole does it once
            twin = twin or any(fig.objs[up].name in a.get("parts", ()) and all(_near(a.get(k), act.get(k)) for k in same) for a in acts)
            up = fig.up[up]
        if not twin:
            _drop([fig])
            PAUSED.append({"acts": acts + [act], "names": sorted(fig.names)})
    BEGIN[0] = True
    return thing


def _near(a, b):
    if isinstance(a, list) and isinstance(b, list):
        return all(abs(x - y) < 1e-3 for x, y in zip(a, b))
    return a == b


SCRIPT = [0]     # which script this is: start= counts from the others of the same one
BEGIN = [False]  # a movement was asked for: play from the start


def _told(note) -> list[dict]:
    """The movements noted on an object; none when the note is not one of ours."""
    try:
        acts = json.loads(note)
        return [a for a in acts if (a["do"] in MOVES if "do" in a else a["parts"] and a["seconds"] > 0 and a["start"] >= 0 and {"back", "loop"} <= a.keys())]
    except (TypeError, ValueError, KeyError, AttributeError):
        return []


def _acts(fig):
    """What this figure is doing (also while it is paused)."""
    for was in PAUSED:
        if fig.names & set(was["names"]):
            return list(was["acts"])
    for o in fig.objs:
        if o.get("moves"):
            return _told(o["moves"])
    return []


def _drop(figs):
    for fig in figs:
        for kept in (PAUSED, HELD):
            kept[:] = [was for was in kept if not fig.names & set(was["names"])]
        for o in fig.objs:
            _strip(o)


def _strip(obj):
    """Take the movement off: it stands as it was drawn."""
    if "moves" not in obj:
        return
    del obj["moves"]
    data = obj.animation_data
    if data and data.action:
        for bag in _bags(data.action):
            for curve in [c for c in bag.fcurves if c.data_path.startswith("delta_")]:
                bag.fcurves.remove(curve)
        if not _fcurves(data.action, data):
            action = data.action
            obj.animation_data_clear()
            if not action.users:
                bpy.data.actions.remove(action)
    obj.delta_location, obj.delta_rotation_euler, obj.delta_scale = (0, 0, 0), (0, 0, 0), (1, 1, 1)


def _still():
    """Before the drawing is changed: everything stands, or a hat put on a dancing head lands beside it."""
    groups: dict = {}
    for o in bpy.context.scene.objects:
        if o.get("moves"):
            groups.setdefault((o["moves"], o.get("moved with")), []).append(o)
    for (acts, _), objs in groups.items():
        if told := _told(acts):
            PAUSED.append({"acts": told, "names": [o.name for o in objs]})
        for o in objs:
            _strip(o)
    if groups:
        bpy.context.view_layer.update()


def _resume():
    """After it: they go on, with what is new on them."""
    if not PAUSED:
        return
    todo, figs, new = PAUSED[:], figures(), BEGIN[0]
    PAUSED.clear()
    BEGIN[0] = False
    for was in todo:
        names = set(was["names"])
        fig = max(figs, key=lambda f: len(names & f.names), default=None)
        if fig is None or not names & fig.names or fig.objs[0].get("moves"):
            continue
        fig.other = next((f for act in was["acts"] for f in figs if act.get("with") in f.names), None)
        _bake(fig, was["acts"])
    _timeline(new)


def _bags(action):
    if hasattr(action, "layers"):
        return [bag for layer in action.layers for strip in layer.strips for bag in strip.channelbags]
    return [action]


def _channel(obj, path, index):
    data = obj.animation_data or obj.animation_data_create()
    if data.action is None:
        data.action = bpy.data.actions.new(f"{obj.name} moves")
    if hasattr(data.action, "fcurve_ensure_for_datablock"):
        return data.action.fcurve_ensure_for_datablock(obj, path, index=index)
    return data.action.fcurves.find(path, index=index) or data.action.fcurves.new(path, index=index)


def _bake(fig, acts):
    """Write a figure's movements down, frame by frame."""
    scene = bpy.context.scene
    fps = scene.render.fps / scene.render.fps_base
    fig.pivots, fig.lying = {}, {}
    runs, turns, chained = [], [], any(a.get("start") for a in acts)
    end = max((a["start"] + a["seconds"] for a in acts if "parts" in a), default=0)
    once = 0.0
    for a in acts:
        if "do" in a:
            seconds, again = MOVES[a["do"]][1:]
            if a.get("around"):
                far = 2 * math.pi * a["around"][2] / fig.size
                seconds = max(2, min(14, round(far / {"run": 1.8, "drive": 1.5, "fly": 1.2}.get(a["do"], 0.8))))
                a["steps"] = seconds * {"run": 2}.get(a["do"], 1)
            elif a.get("to") and a["do"] in HOPS:
                far = Vector((a["to"][0] - fig.mid.x, a["to"][1] - fig.mid.y)).length / fig.size
                a["hops"] = max(1, min(8, round(far / 1.2)))
                seconds, again = seconds * a["hops"], 30.0
            elif a.get("to"):  # as far as it goes, then it stands there
                far = Vector((a["to"][0] - fig.mid.x, a["to"][1] - fig.mid.y)).length / fig.size
                seconds = max(1.0, min(12.0, far / {"run": 1.8, "drive": 1.5, "fly": 1.2}.get(a["do"], 0.8)))
                a["steps"], again = max(1, round(seconds * {"run": 2}.get(a["do"], 1))), 30.0
            once = max(once, again)
            runs.append((max(2, round(seconds / a.get("speed", 1) * fps)), bool(again)))
            turns.append(len(runs) - 1)
        else:
            again = not a["loop"]
            once = max(once, 30.0 if again else 0.0)
            runs.append((max(2, round((end if chained else a["seconds"]) * fps)), again))
    held = any(again for _, again in runs)
    n = max(k for k, _ in runs) if held else min(math.lcm(*(k for k, _ in runs)), 600)
    when, gone = {}, Vector((0, 0, 0))
    if len(turns) > 1:  # one after another, each for a few seconds, and then again from the first
        n = 0
        for r in turns:
            long, again = runs[r]
            much = long * max(1, round(2.4 * fps / long)) if not again else long + round(0.8 * fps)
            when[r] = (n, n + much, gone.copy())
            if acts[r].get("to"):
                gone = Vector((acts[r]["to"][0] - fig.mid.x, acts[r]["to"][1] - fig.mid.y, 0))
            n += much
        held, once = False, 0.0
    index = {o.name: i for i, o in enumerate(fig.objs)}
    inner = []
    for o in fig.objs:  # an object that hangs on another in Blender moves in its space
        inner.append((o.parent.matrix_world @ o.matrix_parent_inverse).inverted() if o.parent else None)
    rows: list[list] = [[] for _ in fig.objs]
    for o in fig.objs:
        if o.rotation_mode in {"QUATERNION", "AXIS_ANGLE"}:
            o.rotation_mode = "XYZ"
    turned: list = [None] * len(fig.objs)
    n = min(n, 1500)
    step = max(1, math.ceil(n * len(fig.objs) / 40000))
    keys = [*range(0, n, step), n]
    for k in keys:
        pose = Pose(fig)
        for r, (a, (long, again)) in enumerate(zip(acts, runs)):
            if "do" in a:
                since, till, off = when.get(r, (0, n + 1, None))
                if since <= k < till or (r == turns[-1] and k >= till):
                    u = min(1.0, (k - since) / long) if again else ((k - since) % long) / long
                    hops = a.get("hops")
                    MOVES[a["do"]][0](fig, pose, u if not hops else (u * hops) % 1.0 if u < 1 else 0.0, a)
                    if a.get("facing") and any(a["facing"]):
                        pose.face(Vector((*a["facing"], 0)).normalized())
                    if hops:
                        pose.slide(Vector((a["to"][0] - fig.mid.x, a["to"][1] - fig.mid.y, 0)) * u)
                    if off is not None:
                        pose.slide(off)
        whole = pose.whole
        for a, (long, again) in zip(acts, runs):
            if "do" in a:
                continue
            u = min(1.0, k / long) if again else (k % long) / long
            u = min(1.0, max(0.0, (u * end - a["start"]) / a["seconds"])) if chained else u
            much = (1 - math.cos(2 * math.pi * u)) / 2 if a["back"] else _ease(u) if again or chained else u
            group = [index[m] for m in a["parts"] if m in index]
            if not group:
                continue
            full = any(abs(t) >= 359 for t in a.get("turn", ()))
            key = ("joint", *group)
            if key not in fig.pivots:
                low = Vector(min(fig.solids[i].low[c] for i in group) for c in range(3))
                high = Vector(max(fig.solids[i].high[c] for i in group) for c in range(3))
                fig.pivots[key] = Limb(fig, group[0]).at if len(group) == 1 and group[0] and not full and "turn" in a else (low + high) / 2
            at = fig.pivots[key]
            m = Matrix.Translation(Vector(a.get("by", (0, 0, 0))) * much + at)
            m = m @ Euler([math.radians(t * much) for t in a.get("turn", (0, 0, 0))]).to_matrix().to_4x4()
            m = m @ Matrix.Diagonal((*(1 + (s - 1) * much for s in a.get("size", (1, 1, 1))), 1)) @ Matrix.Translation(-at)
            for i in group:
                pose.joint[i] = m @ pose.joint.get(i, Matrix())
        pose.free = pose.free or not any("do" in a for a in acts)
        pose.whole = whole
        went = pose.solve()
        for i, o in enumerate(fig.objs):
            m = went[i]
            if o.parent is not None:
                up = index.get(o.parent.name)
                m = inner[i] @ ((went[up].inverted() @ m) if up is not None else m) @ inner[i].inverted()
            by, turn, scale = m.decompose()
            place = m @ o.location - o.location
            angle = turn.to_euler("XYZ", turned[i]) if turned[i] else turn.to_euler("XYZ")
            turned[i] = angle
            rows[i].append((*place, *angle, *scale))
    where = [("delta_location", 0), ("delta_location", 1), ("delta_location", 2), ("delta_rotation_euler", 0), ("delta_rotation_euler", 1),
             ("delta_rotation_euler", 2), ("delta_scale", 0), ("delta_scale", 1), ("delta_scale", 2)]
    told = json.dumps(acts)
    for o, row in zip(fig.objs, rows):
        o["moves"], o["moved with"] = told, fig.objs[0].name
        for c, (path, axis) in enumerate(where):
            values = [r[c] for r in row]
            if max(values) - min(values) < 1e-6:
                getattr(o, path)[axis] = values[0]
                continue
            curve = _channel(o, path, axis)
            curve.keyframe_points.clear() if len(curve.keyframe_points) else None
            curve.keyframe_points.add(len(keys))
            curve.keyframe_points.foreach_set("co", [v for k, value in zip(keys, values) for v in (k + 1, value)])
            curve.keyframe_points.foreach_set("interpolation", [1] * len(keys))
            curve.update()
            if not held:
                curve.modifiers.new("CYCLES")
    fig.objs[0]["frames"] = [0 if held else n, round(once * fps)]


def _timeline(first=False):
    """Long enough for all that moves; and play it."""
    scene = bpy.context.scene
    loops, once = [1], 0
    for o in scene.objects:
        if o.get("moves") and o.get("frames"):
            n, again = o["frames"]
            loops.append(max(1, n))
            once = max(once, again)
    if "blackbird end" not in scene:
        scene["blackbird end"] = scene.frame_end
    whole = math.lcm(*loops)
    whole = whole if whole <= 1440 else max(loops)
    scene.frame_start = 1
    scene.frame_end = max(2, whole if not once else math.ceil(once / whole) * whole if whole > 1 else once)
    if first:
        scene.frame_set(1)
        play()


def tempo(by, thing="them"):
    """Faster (2) or slower (0.5) than now."""
    figs = [f for f in _figs(thing) if _acts(f)]
    if not figs:
        raise LookupError("nothing moves")
    for fig in figs:
        acts = _acts(fig)
        for a in acts:
            if "do" in a:
                a["speed"] = max(0.1, min(10.0, a.get("speed", 1) * by))
            else:
                a["seconds"], a["start"] = min(60.0, max(0.05, a["seconds"] / by)), min(60.0, a["start"] / by)
        _drop([fig])
        PAUSED.append({"acts": acts, "names": sorted(fig.names)})


def closer(by=1.5):
    """The view nearer to it (or, below 1, further away)."""
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.type == "VIEW_3D":
                area.spaces.active.region_3d.view_distance /= max(0.05, by)
                area.tag_redraw()


def another(thing=None, count=1):
    """The same figure once more, beside the others, doing what they do."""
    figs = _figs(thing)
    fig, made = figs[-1], []
    row = [f for f in figures() if f.limbed == fig.limbed and abs(f.mid.y - fig.mid.y) < fig.size]
    right = max(f.high.x for f in row)
    for _ in range(max(1, min(20, int(count)))):
        by = Vector((right + 0.18 * fig.size - fig.low.x, 0, 0))
        new = _copies(fig.objs, by)
        right = right + 0.18 * fig.size + fig.high.x - fig.low.x
        if acts := _acts(fig):
            PAUSED.append({"acts": acts, "names": [o.name for o in new]})
        made += new
    LATEST[:] = [made[-1].name]
    return made


def _copies(objs, by=(0, 0, 0)):
    twin = {}
    for obj in objs:
        new = twin[obj.name] = obj.copy()
        new.data = obj.data.copy() if obj.data else None
        if new.animation_data and new.animation_data.action:
            new.animation_data.action = new.animation_data.action.copy()
        bpy.context.scene.collection.objects.link(new)
        new["blackbird"], new["from"] = True, obj
        MADE.append(new.name)
    for obj in objs:
        new = twin[obj.name]
        if (on := obj.get("joined")) is not None and on.name in twin:
            new["joined"] = twin[on.name]
        if obj.parent is not None and obj.parent.name in twin:
            new.parent = twin[obj.parent.name]
            new.matrix_parent_inverse = obj.matrix_parent_inverse.copy()
        else:
            new.location = Vector(obj.location) + Vector(by)
    return list(twin.values())


# What Haiku writes when it takes one thing for a list: arms + hand, [*parts] + hat (2 of its 11 movements ended there).
bpy.types.Object.__add__ = lambda a, b: [a, *(b if isinstance(b, (list, tuple)) else [b])]
bpy.types.Object.__radd__ = lambda a, b: [*(b if isinstance(b, (list, tuple)) else [b]), a]


VIEWS = {"three": (64, 0, 35), "front": (90, 0, 0), "back": (90, 0, 180), "right": (90, 0, 90), "left": (90, 0, -90),
         "top": (0, 0, 0), "low": (80, 0, 30), "high": (40, 0, 35), "last": (64, 0, 35)}


def show(*things, view="three", zoom=1.0):
    """Look at these things (or at all that is drawn) in the 3D view, in colour."""
    SHOWN[0] = True
    objs = _things(list(things)) if things else [o for o in bpy.context.scene.objects if o.type not in {"CAMERA", "LIGHT"}
                                                and o.visible_get() and not o.name.startswith("Ground")]
    objs = [o for o in objs if o is not None]
    low, high = _box(objs) if objs else (Vector((-2, -2, 0)), Vector((2, 2, 3)))
    view = str(view).lower()
    if view == "side":  # where it is widest: a bicycle drawn from left to right is seen from the front
        view = "front" if high.x - low.x >= high.y - low.y else "left"
    VIEW[0] = view = view if view in VIEWS else "three"
    angles = VIEWS["last"] = VIEWS[view]
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.type != "VIEW_3D":
                continue
            space, region = area.spaces.active, area.spaces.active.region_3d
            region.view_rotation = Euler([math.radians(a) for a in angles]).to_quaternion()
            region.view_perspective = "PERSP" if view in ("three", "low", "high") else "ORTHO"
            region.view_location = (low + high) / 2
            region.view_distance = max((high - low).length, 0.5) * 1.35 / max(zoom, 0.05)
            space.shading.type = "MATERIAL"
            space.shading.use_scene_world = False
            area.tag_redraw()


def camera(at=None, look_at=None):
    """Point the camera (for render) at the drawing, or from a place at a place."""
    scene = bpy.context.scene
    cam = scene.camera
    if cam is None:
        cam = bpy.data.objects.new("Camera", bpy.data.cameras.new("Camera"))
        scene.collection.objects.link(cam)
        scene.camera = cam
    objs = [o for o in scene.objects if o.type not in {"CAMERA", "LIGHT"} and not o.name.startswith("Ground")]
    low, high = _box(objs)
    middle = Vector(look_at) if look_at is not None else (low + high) / 2
    away = Euler([math.radians(a) for a in VIEWS["last"]]).to_matrix() @ Vector((0, 0, 1))
    fit = at is None
    if fit:
        at = middle + away * max((high - low).length, 0.5) * 1.75
    cam.location = at
    cam.rotation_euler = (middle - Vector(at)).to_track_quat("-Z", "Y").to_euler()
    cam.data.clip_end = max(cam.data.clip_end, 1000)
    if fit and objs:  # as near as shows all of it, with a small margin
        bpy.context.view_layer.update()
        corners = [c for o in objs for corner in o.bound_box for c in o.matrix_world @ Vector(corner)]
        place, _ = cam.camera_fit_coords(bpy.context.evaluated_depsgraph_get(), corners)
        cam.location = middle + (place - middle) * 1.08
    return cam


def close_render_windows():
    """The window a render opened hides the drawing: close it when the next drawing begins."""
    if bpy.app.is_job_running("RENDER"):
        return
    for window in list(bpy.context.window_manager.windows)[1:]:
        if window.screen.is_temporary and all(a.type == "IMAGE_EDITOR" for a in window.screen.areas):
            with bpy.context.temp_override(window=window):
                bpy.ops.wm.window_close()


def _free_name(name, ending):
    """A new file on the Desktop; never one that is there already."""
    base = re.sub(r"[^\w -]+", "", str(name)).strip()[:60] or "drawing"
    folder = Path(os.environ.get("BLACKBIRD_DESKTOP") or Path.home() / "Desktop")
    for n in range(1, 1000):
        path = folder / f"{base}{'' if n == 1 else f' {n}'}{ending}"
        if not path.exists():
            return path
    raise ValueError("too many files with this name")


def render(name=None):
    """Render a finished picture. With a name it is saved on the Desktop as a PNG."""
    _resume()
    scene = bpy.context.scene
    cam = camera()
    if not any(o.type == "LIGHT" for o in scene.objects):  # from over the camera's left shoulder, and some from all round
        bpy.context.view_layer.update()
        turn_ = cam.matrix_world.to_3x3()
        light("sun", at=turn_ @ Vector((-0.5, 0.6, 1)), power=2.2)
        back = next((n for n in scene.world.node_tree.nodes if n.type == "BACKGROUND"), None) if scene.world and scene.world.node_tree else None
        if back is None or max(back.inputs[0].default_value[:3]) < 0.06:  # Blender's own dark grey
            sky((0.62, 0.68, 0.74), 0.5)
    if name is None and view_context():
        in_view(lambda: bpy.ops.render.render("INVOKE_DEFAULT"))
        return "rendering in a window"
    path = _free_name(name or "drawing", ".png")
    was, scene.render.filepath = scene.render.filepath, str(path)
    scene.render.image_settings.file_format = "PNG"
    try:
        bpy.ops.render.render(write_still=True)
    finally:
        scene.render.filepath = was
    _print(f"saved {path.name} on the Desktop")


def save(name="drawing"):
    path = _free_name(name, ".blend")
    bpy.ops.wm.save_as_mainfile(filepath=str(path), copy=False)
    _print(f"saved {path.name} on the Desktop")


HELPERS = {f.__name__: f for f in (add, lathe, line, shape, text, paint, find, move, turn, resize, copy, cut, remove, clear, drawing, ground,
                                   sky, light, animate, do, tempo, closer, figure, another, play, stop, show, camera, render, save)}
HELPERS |= {"bpy": SAFE_BPY, "bmesh": bmesh, "math": math, "random": random, "Vector": Vector, "Matrix": Matrix, "Euler": Euler,
            "Quaternion": Quaternion, "sin": math.sin, "cos": math.cos, "pi": math.pi, "radians": math.radians, "sqrt": math.sqrt}

# ---------------------------------------------------------------- running scripts

NAMES: dict = {}  # what the scripts called their things, kept from one request to the next
CALLED: dict = {}  # ... and which objects those were, by name: after an undo or a delete the old ones must not be touched


def _note_names():
    CALLED.clear()
    for name, value in NAMES.items():
        if name in HELPERS or name.startswith("__"):
            continue
        try:
            if isinstance(value, bpy.types.Object):
                CALLED[name] = value.name
            elif isinstance(value, (list, tuple)) and value and all(isinstance(v, bpy.types.Object) for v in value):
                CALLED[name] = [v.name for v in value]
        except ReferenceError:
            CALLED[name] = None


def _bind_names():
    for name, was in CALLED.items():
        now = [bpy.data.objects[n] for n in was if n in bpy.data.objects] if isinstance(was, list) else bpy.data.objects.get(was) if was else None
        if now:
            NAMES[name] = now
        else:
            NAMES.pop(name, None)


def scene_list(limit=40) -> list[str]:
    bpy.context.view_layer.update()
    found = []
    for obj in bpy.context.scene.objects:
        moves = obj.get("moves")
        at = obj.location if moves and obj.parent is None else obj.matrix_world.translation  # where it stands, not where the dance has it
        at, size = [round(v, 2) for v in at], [round(v, 2) for v in obj.dimensions]
        mats = [m.name for m in getattr(obj.data, "materials", None) or [] if m]
        found.append(f"{obj.name} ({obj.type.lower()}) at {tuple(at)}" + (f" size {tuple(size)}" if obj.type in {"MESH", "CURVE", "FONT"} else "")
                     + (f" {mats[0]}" if mats else "") + (f" [{obj['is']}]" if obj.get("is") else "")
                     + (" does " + "+".join(a.get("do", "own move") for a in _told(moves)) if moves and obj.get("frames") else ""))
    return found[-limit:]


def untouched_start() -> bool:
    """Is this Blender's own start scene, with the grey cube, and nothing of yours?"""
    names = {o.name for o in bpy.context.scene.objects}
    cube = bpy.data.objects.get("Cube")
    return (not bpy.data.filepath and names <= {"Camera", "Cube", "Light"} and cube is not None and not cube.get("blackbird")
            and cube.type == "MESH" and len(cube.data.vertices) == 8 and cube.location.length < 1e-6 and (cube.scale - Vector((1, 1, 1))).length < 1e-6 and not cube.modifiers
            and all(abs(abs(c) - 1) < 1e-6 for v in cube.data.vertices for c in v.co))


# ---------------------------------------------------------------- eyes for the hands (blackbird-hands.py)
#
# Building is done by hand: blackbird presses Blender's keys and clicks its buttons. This part only looks, and answers
# where things are on the screen and whether a key press did its work. It changes nothing.

HANDS_AT = [-1e9]  # when the hands last asked: they are quick, so the timer runs faster for a while


def _hand_view():
    """(window, area, region, RegionView3D) of the biggest 3D view."""
    found = [(w, a) for w in bpy.context.window_manager.windows for a in w.screen.areas if a.type == "VIEW_3D"]
    if not found:
        return None
    window, area = max(found, key=lambda wa: wa[1].width * wa[1].height)
    return window, area, next(r for r in area.regions if r.type == "WINDOW"), area.spaces.active.region_3d


def _free(area, region, x, y) -> bool:
    """Is this pixel (of the window) the 3D view itself, not a toolbar or button over it?"""
    unit = bpy.context.preferences.system.ui_scale * 20
    if not (region.x + unit < x < region.x + region.width - unit and region.y + unit < y < region.y + region.height - unit):
        return False
    if x > region.x + region.width - 5.2 * unit and y > region.y + region.height - 14 * unit:  # the axes and the zoom buttons
        return False
    return not any(r is not region and r.type != "WINDOW" and r.width > 1 and r.height > 1
                   and r.x - 4 <= x <= r.x + r.width + 4 and r.y - 4 <= y <= r.y + r.height + 4 for r in area.regions)


def _to_pixel(area, region, rv3d, co):
    from bpy_extras.view3d_utils import location_3d_to_region_2d
    at = location_3d_to_region_2d(region, rv3d, co)
    if at is None:
        return None
    x, y = region.x + at.x, region.y + at.y
    return (x, y) if _free(area, region, x, y) else None


def _seen_at(region, rv3d, x, y):
    """The object in front at this pixel, and where it is hit."""
    from bpy_extras.view3d_utils import region_2d_to_origin_3d, region_2d_to_vector_3d
    at = (x - region.x, y - region.y)
    hit, where, _, _, obj, _ = bpy.context.scene.ray_cast(bpy.context.evaluated_depsgraph_get(), region_2d_to_origin_3d(region, rv3d, at),
                                                          region_2d_to_vector_3d(region, rv3d, at))
    return (obj.name, where) if hit else (None, None)


def _spots_on(obj):
    """Places on a thing: the middles of its faces, and halfway from there to their corners."""
    seen = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
    mesh, m = seen.data, seen.matrix_world
    faces = [mesh.polygons[i] for i in range(0, len(mesh.polygons), max(1, len(mesh.polygons) // 70))]
    for f in faces:
        yield m @ f.center
    for f in faces if len(faces) < 40 else ():
        for v in f.vertices[:4]:
            yield m @ ((f.center + mesh.vertices[v].co) / 2)


def _aim_object(name):
    """A pixel where a click takes this object: it is in front there, and all around that place too."""
    area, region, rv3d = _hand_view()[1:]
    obj = bpy.data.objects.get(name)
    if obj is None:
        return None
    if obj.type != "MESH":
        return _to_pixel(area, region, rv3d, obj.matrix_world.translation)
    best, most = None, 0
    for co in _spots_on(obj):
        at = _to_pixel(area, region, rv3d, co)
        if at is None or _seen_at(region, rv3d, *at)[0] != name:
            continue
        good = 1
        for far in (6, 12, 20):
            ring = sum(_seen_at(region, rv3d, at[0] + dx * far, at[1] + dy * far)[0] == name for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1), (0.7, 0.7), (-0.7, 0.7), (0.7, -0.7), (-0.7, -0.7)))
            good += ring
            if ring < 8:
                break
        if good > most:
            best, most = at, good
            if good == 25:
                break
    return best


def _line_of(window, name, off):
    """Where this thing's name stands in the list of all things (the outliner)."""
    area = next((a for a in window.screen.areas if a.type == "OUTLINER"), None)
    thing = bpy.data.objects.get(name)
    if area is None or thing is None or area.spaces.active.display_mode != "VIEW_LAYER":
        return None
    natural = lambda o: [(0, int(p)) if p.isdigit() else (1, p) for p in re.split(r"(\d+)", o.name.lower()) if p]
    order, above = [], 1
    for group in [bpy.context.scene.collection, *bpy.context.scene.collection.children]:
        above += group != bpy.context.scene.collection
        order += [o.name for o in sorted((o for o in group.objects if o.parent is None), key=natural)]
        if name in order:
            break
    else:
        return None
    region = next(r for r in area.regions if r.type == "WINDOW")
    unit = bpy.context.preferences.system.ui_scale * 20
    x, y = region.view2d.view_to_region(5.5 * unit, -(order.index(name) + above + off + 0.55) * unit, clip=False)
    return {"at": [region.x + min(x, region.width * 0.6), region.y + y], "order": order,
            "box": [region.x, region.y + unit * 0.6, region.x + region.width, region.y + region.height - unit * 0.3]}


def _seen_from(name):
    """The views in which this thing is not hidden behind others."""
    obj, found = bpy.data.objects.get(name), []
    if obj is None or obj.type != "MESH":
        return []
    spots, graph = list(_spots_on(obj))[:120], bpy.context.evaluated_depsgraph_get()
    for view, way in {"three": (0.433, -0.75, 0.5), **SIDES}.items():
        way = Vector(way)
        clear = sum(bpy.context.scene.ray_cast(graph, co + way * 1000, -way)[4] == obj for co in spots)
        if clear:
            found.append((clear, view))
    return [view for _, view in sorted(found, reverse=True)]


SIDES = {"top": (0, 0, 1), "bottom": (0, 0, -1), "front": (0, -1, 0), "back": (0, 1, 0), "left": (-1, 0, 0), "right": (1, 0, 0)}


def _elements(kind):
    """The faces, edges or corners of what is being edited: (element, its middle in the world, its direction)."""
    obj = bpy.context.edit_object
    mesh, m = bmesh.from_edit_mesh(obj.data), obj.matrix_world
    turned = m.to_3x3().inverted_safe().transposed()
    if kind == "face":
        return mesh, [(f, m @ f.calc_center_median(), (turned @ f.normal).normalized()) for f in mesh.faces if not f.hide]
    if kind == "edge":
        return mesh, [(e, m @ ((e.verts[0].co + e.verts[1].co) / 2), None) for e in mesh.edges if not e.hide]
    return mesh, [(v, m @ v.co, None) for v in mesh.verts if not v.hide]


def _aim_element(kind, where):
    """where: a side ("top"), or a place in the world: the nearest one is meant."""
    area, region, rv3d = _hand_view()[1:]
    mesh, found = _elements(kind)
    if not found:
        return {"error": f"there is no {kind} here"}
    if isinstance(where, str):
        side = Vector(SIDES[where])
        facing = [f for f in found if f[2] is None or f[2].dot(side) > 0.55] or found
        edge = max(f[1].dot(side) for f in facing)
        facing = [f for f in facing if f[1].dot(side) > edge - 1e-3]
        size = (lambda e: e.calc_area()) if kind == "face" else (lambda e: 0)
        pick = max(facing, key=lambda f: size(f[0]))
    else:
        pick = min(found, key=lambda f: (f[1] - Vector(where)).length)
    spot = _to_pixel(area, region, rv3d, pick[1])
    return {"at": [round(v, 4) for v in pick[1]], "pixel": spot, "picked": bool(pick[0].select), "seen": spot is not None and _in_sight(mesh, region, rv3d, spot, pick[1]),
            "side": max(SIDES, key=lambda s: pick[2].dot(Vector(SIDES[s]))) if pick[2] is not None else None}


def _in_sight(mesh, region, rv3d, spot, place) -> bool:
    """Is this place of the thing being edited in front there, not behind its other faces?"""
    from bpy_extras.view3d_utils import region_2d_to_origin_3d, region_2d_to_vector_3d
    obj = bpy.context.edit_object
    at, back = (spot[0] - region.x, spot[1] - region.y), obj.matrix_world.inverted_safe()
    start, way = region_2d_to_origin_3d(region, rv3d, at), region_2d_to_vector_3d(region, rv3d, at)
    if not rv3d.is_perspective:
        start = start - way * 1000
    hit = BVHTree.FromBMesh(mesh).ray_cast(back @ start, (back.to_3x3() @ way).normalized())[0]
    return hit is None or ((obj.matrix_world @ hit) - place).length < 0.03 * max(obj.dimensions) + 1e-3


def _row(fixed) -> dict:
    """The corners at these coordinates (None: any), and the box round them on the screen."""
    area, region, rv3d = _hand_view()[1:]
    mesh, found = _elements("corner")
    mesh.verts.index_update()
    corners = [(v, at) for v, at, _ in found]
    near = 0.02 * max(max(bpy.context.edit_object.dimensions), 0.05)
    for slack in (0.002, near):
        hit = [(v, at) for v, at in corners if all(f is None or abs(at[i] - f) <= slack for i, f in enumerate(fixed))]
        if hit:
            break
    found = {"count": len(hit), "picked": sum(v.select for v, _ in hit)}
    if not hit:
        found |= {axis: sorted({round(at[i], 2) for _, at in corners})[:14] for i, axis in enumerate("xyz")}
        return found
    spots = [_to_pixel(area, region, rv3d, at) for _, at in hit]
    if None not in spots:
        x0, y0, x1, y1 = found["box"] = [min(s[0] for s in spots), min(s[1] for s in spots), max(s[0] for s in spots), max(s[1] for s in spots)]
        ours, room = {v.index for v, _ in hit}, 99.0
        for v, at in corners:  # how far the nearest other corner is from that box
            if v.index not in ours and (spot := _to_pixel(area, region, rv3d, at)) is not None:
                room = min(room, max(x0 - spot[0], spot[0] - x1, y0 - spot[1], spot[1] - y1, 0.0))
        found["room"] = room
    return found


def _facing(rv3d) -> str | None:
    """The side the view looks at straight on."""
    way = rv3d.view_rotation @ Vector((0, 0, 1))
    return next((name for name, axis in SIDES.items() if way.dot(Vector(axis)) > 0.9999), None)


def _aim_cut(axis, at):
    """An edge that runs along this axis past the place of the cut: the pointer goes there for ctrl+R."""
    area, region, rv3d = _hand_view()[1:]
    obj = bpy.context.edit_object
    mesh, m, n = bmesh.from_edit_mesh(obj.data), obj.matrix_world, "xyz".index(axis)
    best, most, wrong = None, -1.0, 0
    for e in mesh.edges:
        a, b = (m @ v.co for v in e.verts)
        along = abs((b - a).normalized()[n]) if (b - a).length > 1e-6 else 0
        if along < 0.7 or len(e.link_faces) != 2 or any(len(f.verts) != 4 for f in e.link_faces):
            continue
        low, high = sorted((a[n], b[n]))
        if at is not None and not low + 1e-4 < at < high - 1e-4:
            wrong += 1
            continue
        middle = (a + b) / 2
        spot = _to_pixel(area, region, rv3d, middle)
        if spot is None:
            continue
        in_front = _in_sight(mesh, region, rv3d, spot, middle)
        value = along + (2 if in_front else 0) + (high - low) / (max(obj.dimensions) + 1e-6)
        if value > most:
            best, most = {"pixel": spot, "seen": in_front}, value
    return best or {"error": f"no edge runs along {axis}" + (f" past {at:g}" if at is not None else "") + " between two four-sided faces"}


def _hex(linear) -> str:
    return "#" + "".join(f"{round(255 * (12.92 * c if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055)):02x}" for c in (min(1, max(0, v)) for v in linear[:3]))


def _parts_called(phrase) -> list:
    """"the hat", "his arms": the part of that name, or the pair (Arm, ArmR). Is it built of several (Hat, HatBrim),
    Opus is asked instead."""
    noun = re.sub(r"^(?:the|its|his|her|their|my|this|that|both) ", "", phrase.lower()).replace(" ", "")
    found = []
    for noun in (noun, noun.removesuffix("s")):
        for o in _drawn():
            if re.fullmatch(rf"{re.escape(noun)}(?:[LR]|Left|Right|\d|\.\d+)*", o.name[:len(noun)].lower() + o.name[len(noun):]):
                found.append(o)
            elif o.name.lower().startswith(noun) and o.name[len(noun):len(noun) + 1].isupper():
                return []
        if found:
            break
    return found


def hands_look(ask) -> dict:
    """What the hands ask between two moves."""
    HANDS_AT[0] = time.monotonic()
    view = _hand_view()
    if view is None:
        return {"ok": False, "error": "Blender shows no 3D view: click its Layout tab first"}
    window, area, region, rv3d = view
    context, tools = bpy.context, bpy.context.scene.tool_settings
    if ask.get("settle", True):
        context.view_layer.update()
    act, system = context.view_layer.objects.active, context.preferences.system
    space = area.spaces.active
    seen = {"ok": True, "mode": "EDIT" if context.mode == "EDIT_MESH" else context.mode, "count": len(context.scene.objects),
            "active": act.name if act else None, "selected": sorted(o.name for o in context.view_layer.objects if o.select_get()),
            "view": [region.x, region.y, region.width, region.height], "unit": system.ui_scale * 20,
            "window": [side * (system.pixel_size if window.width * system.pixel_size >= region.x + region.width else 1) for side in (window.width, window.height)], "pid": os.getpid(), "shading": space.shading.type, "xray": bool(space.shading.show_xray),
            "looks": [round(v, 4) for row in rv3d.view_matrix for v in row], "cursor": [round(v, 4) for v in context.scene.cursor.location],
            "snap": tools.use_snap, "proportional": tools.use_proportional_edit_objects if context.mode == "OBJECT" else tools.use_proportional_edit,
            "faces": list(tools.mesh_select_mode), "ops": len(context.window_manager.operators), "pivot": tools.transform_pivot_point,
            "axes": context.scene.transform_orientation_slots[0].type, "facing": _facing(rv3d),
            "flat": rv3d.view_perspective == "ORTHO"}
    spot = next(((x, y) for y in (0.5, 0.35, 0.65) for x in (0.5, 0.4, 0.6) if _free(area, region, region.x + region.width * x, region.y + region.height * y)), (0.5, 0.5))
    seen["middle"] = [region.x + region.width * spot[0], region.y + region.height * spot[1]]
    panel = next((a for a in window.screen.areas if a.type == "PROPERTIES"), None)
    if panel is not None:
        r = next(r for r in panel.regions if r.type == "WINDOW")
        seen["panel"] = {"box": [r.x, r.y, r.width, r.height], "tab": panel.spaces.active.context,
                         "down": round(max(0.0, r.view2d.region_to_view(0, 0)[1] * -1 - r.height), 1)}
        seen["panel"]["top"] = r.view2d.region_to_view(0, r.height)[1]
    if act is not None:
        seen["at"], seen["scale"] = [round(v, 5) for v in act.matrix_world.translation], [round(v, 5) for v in act.scale]
        seen["turn"] = [round(math.degrees(v), 3) for v in act.rotation_euler]
        seen["size"] = [round(v, 5) for v in act.dimensions]
        low, high = _box([act])
        seen["span"], seen["type"] = [round(v, 5) for v in high - low], act.type
        seen["modifiers"] = [m.type for m in act.modifiers]
        seen["slots"], seen["slot"] = [s.material.name if s.material else None for s in act.material_slots], act.active_material_index
        seen["materials"] = [m.name for m in bpy.data.materials]
        mine = [s.material for s in act.material_slots]
        seen["all_same"] = all([s.material for s in o.material_slots][:len(mine)] == mine for o in context.view_layer.objects if o.select_get() and hasattr(o.data, "materials"))
        mat = act.active_material
        seen["material"] = None
        if mat is not None:
            shader = next((n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None) if mat.node_tree else None
            seen["material"] = {"name": mat.name, "users": mat.users}
            if shader is not None:
                get = lambda n: shader.inputs[n].default_value
                seen["material"] |= {"color": _hex(get("Base Color")), "metal": round(get("Metallic"), 3), "rough": round(get("Roughness"), 3),
                                     "alpha": round(get("Alpha"), 3), "glow": round(get("Emission Strength"), 3), "glows": _hex(get("Emission Color"))}
        if context.mode == "EDIT_MESH":
            mesh = bmesh.from_edit_mesh(act.data)
            picked = [v for v in mesh.verts if v.select]
            seen["picked_slots"] = sorted({f.material_index for f in mesh.faces if f.select})
            seen["mesh"] = [len(mesh.verts), len(mesh.edges), len(mesh.faces)]
            seen["picked"] = [len(picked), sum(e.select for e in mesh.edges), sum(f.select for f in mesh.faces)]
            places = [act.matrix_world @ v.co for v in picked]
            seen["middle_of_picked"] = [round(v, 5) for v in sum(places, Vector()) / len(places)] if places else None
            seen["span_of_picked"] = [round(max(p[i] for p in places) - min(p[i] for p in places), 5) for i in range(3)] if places else None
            seen["sum"] = round(sum(v.co.x * 3 + v.co.y * 5 + v.co.z * 7 for v in mesh.verts), 4)
        elif act.type == "MESH":
            seen["smooth"] = bool(act.data.polygons) and act.data.polygons[0].use_smooth
    if ask.get("names"):
        seen["names"] = [o.name for o in context.scene.objects]
        seen["start"], made = untouched_start(), set(ask.get("made") or [])
        seen["mine"] = seen["start"] or all(o.get("blackbird") or o.name in made or o.type in {"CAMERA", "LIGHT"} for o in context.scene.objects)
        seen["ours"] = [o.name for o in context.scene.objects if o.get("blackbird") or o.name in made]
        seen["moving"] = any(o.get("moves") for o in context.scene.objects)
        seen["far"] = _out_of_view(area, region, rv3d)
    if ask.get("who"):  # "the hat", "it": which things are meant
        try:
            meant = figure(ask["who"])
        except LookupError as exc:
            if not (meant := _parts_called(ask["who"])):
                return {"ok": False, "error": str(exc)}
        seen["who"], seen["who_moves"] = [o.name for o in meant], any(o.get("moves") for o in meant)
    if ask.get("room"):  # of all that is selected: where it stands, and how far beside it (and others in its row) the next one goes
        picked = [o for o in context.view_layer.objects if o.select_get()]
        if picked:
            low, high = _box(picked)
            names, size = {o.name for o in picked}, max(high - low)
            row = [f for f in figures() if abs(f.mid.y - (low.y + high.y) / 2) < size or names & f.names]
            seen["floor"], seen["beside"] = round(low.z, 5), round(max([high.x, *(f.high.x for f in row)]) + 0.18 * size - low.x, 4)
    if ask.get("color"):
        seen["hex"] = _hex(rgb(ask["color"]))
    if ask.get("object"):
        seen["pixel"] = _aim_object(ask["object"])
        if ask.get("middle") and (hidden := bpy.data.objects.get(ask["object"])) is not None:
            seen["centre"] = _to_pixel(area, region, rv3d, sum((hidden.matrix_world @ Vector(c) for c in hidden.bound_box), Vector()) / 8)
        if ask.get("views"):
            seen["views"] = _seen_from(ask["object"])
    if ask.get("line"):
        seen["line"] = _line_of(window, ask["line"], ask.get("off") or 0)
    if ask.get("element") and context.mode == "EDIT_MESH":
        seen["aim"] = _aim_element(ask["element"], ask["where"])
    if ask.get("row") and context.mode == "EDIT_MESH":
        seen["row"] = _row(ask["row"])
    if ask.get("cut") and context.mode == "EDIT_MESH":
        seen["aim"] = _aim_cut(ask["cut"], ask.get("place"))
    return seen


def _out_of_view(area, region, rv3d) -> bool:
    """Is part of the drawing outside the view, or the drawing small in it?"""
    objs = [o for o in bpy.context.scene.objects if o.type not in {"CAMERA", "LIGHT"} and not GROUNDS.match(o.name)]
    if not objs:
        return False
    low, high = _box(objs)
    spots = [_to_pixel(area, region, rv3d, (x, y, z)) for x in (low.x, high.x) for y in (low.y, high.y) for z in (low.z, high.z)]
    if None in spots:
        return True
    return max(max(s[0] for s in spots) - min(s[0] for s in spots), max(s[1] for s in spots) - min(s[1] for s in spots)) < 0.3 * min(region.width, region.height)


GROUNDS = re.compile(r"(?:ground|floor|road|street|sea|water|grass|lawn|snow ?field|sky|backdrop)\b", re.I)


def hands_made(names, known) -> None:
    """These were built by hand for the person: movements, "make it bigger" and "clear" know them from now on.
    known: all there ever were, for undo (cmd Z) takes the mark away with the rest."""
    known |= {obj.session_uid for name in names if (obj := bpy.data.objects.get(name)) is not None}
    for obj in bpy.context.scene.objects:
        if obj.session_uid in known and not obj.get("blackbird"):
            obj["blackbird"] = True
    FOUND.clear()


def hands_events(events) -> None:
    """Only for tests, in a Blender opened with --enable-event-simulate: there the keys come through here."""
    window = _hand_view()[0]
    for e in events:
        window.event_simulate(**e)


class Job:
    """One script: the statements run so far, and what became of them."""

    def __init__(self):
        self.done: list[str] = []     # ast dumps of the statements that ran
        self.todo: list = []
        self.error = None
        self.final = None             # the connection waiting for the result
        self.at = time.monotonic()
        self.began = None
        self.ran_s = 0.0


def statements(code: str, whole: bool):
    """The finished statements of a script (all of them when it is whole)."""
    if whole:
        return ast.parse(code).body
    *lines, coming = code.split("\n")  # the last line is still being written
    while lines:
        try:
            found = ast.parse("\n".join(lines)).body
        except SyntaxError:
            coming = lines.pop()
            continue
        goes_on = not coming or coming[0] in " \t#" or re.match(r"e|f(?:i|$)", coming)  # else, except, finally
        if found and hasattr(found[-1], "body") and goes_on:
            found.pop()  # a loop whose body may not be finished
        return found
    return []


# What a statement may call without the figures having to stand still for it.
QUIET = {"paint", "show", "closer", "play", "stop", "sky", "light", "ground", "print", "render", "save", "range", "find", "clear",
         "len", "round", "min", "max", "sum", "abs", "sorted", "list", "tuple", "str", "enumerate", "zip", "drawing"}
READS = {"get", "count", "append", "extend", "items", "keys", "values", "index", "join", "split", "startswith", "endswith", "lower"}


def _leaves_alone(stmt) -> tuple[bool, bool]:
    """(nothing moves or measures the drawing, nothing changes it either)"""
    calls, other = set(), False
    for node in ast.walk(stmt):
        if isinstance(node, ast.Call):
            if not (isinstance(node.func, ast.Attribute) and node.func.attr in READS):
                calls.add(node.func.id if isinstance(node.func, ast.Name) else "")
        elif isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Store):
            other = True
    return not other and calls <= QUIET, not other and calls <= QUIET | {"do", "tempo", "animate", "figure"}


class Bridge:
    def __init__(self):
        self.inbox: queue.Queue = queue.Queue()
        self.job: Job | None = None
        self.last: Job | None = None
        self.quit = False
        self.made: set = set()  # what the last script made
        self.tagged: set = set()

    # -- the socket (its own thread; Blender itself is only touched in tick)
    def listen(self) -> None:
        SOCKET.parent.mkdir(exist_ok=True)
        try:
            SOCKET.unlink()
        except FileNotFoundError:
            pass
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        was = os.umask(0o177)
        try:
            server.bind(str(SOCKET))
        finally:
            os.umask(was)
        server.listen(8)
        self.server = server
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self) -> None:
        while not self.quit:
            try:
                conn, _ = self.server.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(conn,), daemon=True).start()

    def _serve(self, conn) -> None:
        with conn:
            for raw in conn.makefile("r", encoding="utf-8"):
                try:
                    ask = json.loads(raw)
                except ValueError:
                    return
                if ask.get("op") == "part":  # a script still being written: no answer
                    self.inbox.put((ask, None))
                    continue
                answer: queue.Queue = queue.Queue()
                self.inbox.put((ask, answer))
                try:
                    reply = answer.get(timeout=180)
                except queue.Empty:
                    reply = {"ok": False, "error": "Blender did not answer"}
                try:
                    conn.sendall((json.dumps(reply) + "\n").encode())
                except OSError:
                    return

    # -- on Blender's own thread
    def tick(self) -> float:
        try:
            self._take()
            self._work()
            if PAUSED and (self.job is None or time.monotonic() - self.job.at > 3):
                _resume()  # the script that made them pause was given up
        except Exception as exc:  # never let the timer die, nor try the same again and again
            print("blackbird bridge:", exc, file=sys.stderr)
            job, self.job = self.job, None
            PAUSED.clear()
            FOUND.clear()
            if job is not None and job.final is not None:
                job.final.put({"ok": False, "done": len(job.done), "error": f"{type(exc).__name__}: {exc}"})
        return 0.0 if self.job and self.job.todo else 0.002 if time.monotonic() - HANDS_AT[0] < 1.5 else 0.02

    def _take(self) -> None:
        while True:
            try:
                ask, answer = self.inbox.get_nowait()
            except queue.Empty:
                return
            op = ask.get("op")
            if op == "part":
                self._part(ask)
            elif op == "run":
                self._run(ask, answer)
            elif op == "scene":
                answer.put({"ok": True, "objects": scene_list(), "file": bpy.data.filepath, "start": untouched_start()})
            elif op == "called":
                self._called(ask)
                answer.put({"ok": True})
            elif op == "hands":
                try:
                    answer.put(hands_look(ask))
                except Exception as exc:
                    answer.put({"ok": False, "error": f"{type(exc).__name__}: {exc}"})
            elif op == "made":
                hands_made(ask.get("names") or [], self.tagged)
                self.made = set(ask.get("names") or [])
                answer.put({"ok": True})
            elif op == "events" and bpy.app.use_event_simulate:
                hands_events(ask["list"])
                answer.put({"ok": True})
            elif op == "shot" and bpy.app.use_event_simulate:
                bpy.ops.screen.screenshot(filepath=ask["path"])
                answer.put({"ok": True})
            elif op == "ping":
                answer.put({"ok": True, "version": bpy.app.version_string, "pid": os.getpid(), "hands": True})
            else:
                answer.put({"ok": False, "error": f"unknown op {op!r}"})

    def _part(self, ask) -> None:
        stmts = statements(ask.get("code", ""), whole=False)
        dumps = [ast.dump(s) for s in stmts]
        last = self.last
        if last and time.monotonic() - last.at < 3 and dumps == last.done[:len(dumps)]:
            return  # arrived after the whole script had run
        job = self.job
        known = job.done + [ast.dump(s) for s in job.todo] if job else []
        if job is None or ask.get("id") != getattr(job, "id", None):
            if job is not None and job.todo:
                return
            job = self.job = Job()
            job.id, known = ask.get("id"), []
            self._begin()
        if job.error is None and dumps[:len(known)] == known:
            job.todo += stmts[len(known):]
            job.at = time.monotonic()

    def _run(self, ask, answer) -> None:
        try:
            stmts = statements(ask.get("code", ""), whole=True)
        except SyntaxError as exc:
            answer.put({"ok": False, "done": 0, "error": f"line {exc.lineno}: {exc.msg}"})
            return
        dumps = [ast.dump(s) for s in stmts]
        job = self.job
        known = job.done + [ast.dump(s) for s in job.todo] if job else []
        if job is None or job.final is not None or time.monotonic() - job.at > 90 or dumps[:len(known)] != known:
            job, known = Job(), []
            self.job = job
            self._begin()
        if job.error is None:
            job.todo += stmts[len(known):]
        job.final = answer
        job.at = time.monotonic()

    def _called(self, ask) -> None:
        """What was asked for has been drawn: remember that this is "the snowman"."""
        words = [_one_of(str(w))[:40] for w in ask.get("names", [])[:8]]
        order = bpy.context.scene.objects
        figs = sorted((f for f in figures() if f.names & self.made and not any(o.get("is") for o in f.objs)), key=lambda f: min(order.find(n) for n in f.names))
        alive = [f for f in figs if f.limbed or f.wheels] or figs
        for fig, word in zip(alive, words if len(words) == len(alive) else words[:1] * len(alive) if len(set(words)) == 1 else ()):  # (asked for three times in one breath, it is still one doggy)
            for obj in fig.objs:
                obj["is"] = word

    def _begin(self) -> None:
        SCRIPT[0] += 1
        MEANT.clear()
        FOUND.clear()  # after an undo the old objects are gone
        _bind_names()
        PRINTED.clear()
        MADE.clear()
        SHOWN[0] = False
        close_render_windows()
        if untouched_start():
            for name in ("Cube", "Light"):  # the lamp stands behind most drawings: render() lights them itself
                if (thing := bpy.data.objects.get(name)) is not None:
                    bpy.data.objects.remove(thing, do_unlink=True)
            bpy.context.scene.view_settings.view_transform = "Standard"  # colours as named, not film-like greys

    def _work(self) -> None:
        job = self.job
        if job is None:
            return
        began, some = time.monotonic(), bool(job.todo)
        while job.todo and job.error is None and time.monotonic() - began < SLICE:
            stmt = job.todo[0]
            t0 = time.monotonic()
            job.error = self._one(stmt)
            job.ran_s += time.monotonic() - t0
            job.todo.pop(0)
            if job.error is None:
                job.done.append(ast.dump(stmt))
        if job.error is not None:
            job.todo.clear()
        if job.final is not None and not job.todo and job.done:
            try:
                settle_parts()
                some = True
            except Exception as exc:  # only a finishing touch
                print("blackbird bridge: settling:", exc, file=sys.stderr)
        if some and not SHOWN[0] and any(n in bpy.data.objects for n in MADE):
            show(view=VIEW[0])
            SHOWN[0] = False  # keep the whole drawing in view while it grows
        if job.final is not None and not job.todo:
            if MADE:
                self.made = set(MADE)
                FOUND.clear()
                if not BEGIN[0]:
                    LATEST.clear()  # "it" is now what was drawn last
            try:
                _resume()
            except Exception as exc:
                PAUSED.clear()
                job.error = job.error or f"the movement: {type(exc).__name__}: {exc}"
        for window in bpy.context.window_manager.windows if some else ():
            for area in window.screen.areas:
                area.tag_redraw()
        if job.final is not None and not job.todo:
            if job.done:
                try:
                    in_view(lambda: bpy.ops.ed.undo_push(message="blackbird drawing"))  # cmd+z takes back one drawing
                except Exception:
                    pass
            reply = {"ok": job.error is None, "done": len(job.done), "ms": round(job.ran_s * 1000), "front": "Blender",
                     "objects": scene_list()}
            if PRINTED:
                reply["printed"] = PRINTED[:]
            if job.error is not None:
                reply["error"] = job.error + f" (the {len(job.done)} statements before it are done: do not repeat them)"
            job.final.put(reply)
            job.at = time.monotonic()
            self.last, self.job = job, None

    def _names(self, stmt) -> None:
        """Haiku sees the parts' names in the list and writes them like variables: man_torso, wheels."""
        for node in ast.walk(stmt):
            if not isinstance(node, ast.Name) or node.id in NAMES or node.id in BUILTINS or not isinstance(node.ctx, ast.Load):
                continue
            plain = lambda s: re.sub(r"[\W_]+", " ", re.sub(r"\.\d+$", "", s)).lower().strip()
            word = plain(node.id)
            same = [o for o in bpy.context.scene.objects if plain(o.name) == word]
            if same:
                NAMES[node.id] = same[0]
            elif same := [o for o in bpy.context.scene.objects if plain(o.name) == _one_of(word)]:
                NAMES[node.id] = same

    def _one(self, stmt) -> str | None:
        def too_long(*_):
            raise TimeoutError(f"took over {TIME_LIMIT:.0f} s")
        try:
            Guard.check(stmt)
            code = compile(ast.Module([stmt], []), "drawing", "exec")
        except (Refused, SyntaxError, ValueError) as exc:
            return f"line {getattr(stmt, 'lineno', '?')}: {exc}"
        NAMES.update(HELPERS)
        NAMES["__builtins__"] = BUILTINS
        self._names(stmt)
        there = {o.name for o in bpy.data.objects}
        quiet, same = _leaves_alone(stmt)
        if not quiet:
            _still()
        if not same:
            FOUND.clear()
        old = signal.signal(signal.SIGALRM, too_long)
        signal.setitimer(signal.ITIMER_REAL, TIME_LIMIT)
        try:
            exec(code, NAMES)
        except Exception as exc:
            return f"line {stmt.lineno}: {type(exc).__name__}: {exc}"
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0)
            signal.signal(signal.SIGALRM, old)
            _note_names()
            for obj in bpy.context.scene.objects:  # also what plain bpy made is blackbird's: clear() takes it away
                if obj.name not in there and not obj.get("blackbird") and obj.type != "CAMERA":
                    obj["blackbird"] = True
                    if obj.type != "LIGHT" and obj.name not in MADE:
                        MADE.append(obj.name)
        return None

    def close(self) -> None:
        self.quit = True
        try:
            self.server.close()
            SOCKET.unlink()
        except OSError:
            pass


def start() -> Bridge:
    bridge = Bridge()
    bridge.listen()
    if bpy.app.background:
        return bridge
    view = bpy.context.preferences.view
    splash = view.show_splash
    view.show_splash = False  # only for this start: the drawing should not hide behind it

    def restore():
        view.show_splash = splash
        return None
    bpy.app.timers.register(restore, first_interval=2.0)
    bpy.app.timers.register(bridge.tick, persistent=True)
    import atexit
    atexit.register(bridge.close)
    return bridge


if __name__ == "__main__":
    BRIDGE = start()
    if bpy.app.background and os.environ.get("BLACKBIRD_BLENDER_LOOP"):  # for tests, without a window
        until = time.monotonic() + float(os.environ["BLACKBIRD_BLENDER_LOOP"])
        while time.monotonic() < until:
            time.sleep(BRIDGE.tick())
        BRIDGE.close()
