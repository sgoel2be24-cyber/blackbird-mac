"""What a test of a repair stands on: blackbird without a microphone, without Claude and without a screen. See blackbird-repair.py."""
import importlib.util, os, sys, tempfile, time, types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ["BLACKBIRD_PEN"] = "off"
sys.argv = ["blackbird.py"]
_spec = importlib.util.spec_from_file_location("blackbird", str(ROOT / "blackbird.py"))
sd = importlib.util.module_from_spec(_spec); _spec.loader.exec_module(sd)
sd.LIVE_DIR = Path(tempfile.mkdtemp(prefix="skr", dir="/tmp"))
sd.may_control = lambda: True
_count = [0, 0]


def check(name, condition, more=""):
    _count[not condition] += 1
    print(("✓ " if condition else "✗ ") + name + (f"   {more}" if more != "" and not condition else ""))


class Element:
    def __init__(self, role, name, x=100, y=100):
        self.role, self.name, self.value, self.visible, self.enabled, self.box, self.center = role, name, "", True, True, (x, y, 100, 20), (x + 50, y + 10)


front = types.SimpleNamespace(app="Google Chrome", title="Tents", pid=7, id=1, bundle="", box=(0, 0, 1200, 800), focused=True, own=False, launcher=False)
_screen, _real = [], sd.D


class Desk:
    actuator = types.SimpleNamespace(press_keys=lambda keys: None, click=lambda *a: None, type_text=lambda text: None)
    def __getattr__(self, name): return getattr(_real, name)
    def target(self): return front
    def snapshot(self, *a, **k): return types.SimpleNamespace(elements=list(_screen), note="", window=front.title, app=front.app)


sd.D = Desk()
sd.in_front = lambda: (front.app, front.title)


def on_screen(*names, role="button"):
    _screen[:] = [Element(role, name, 100, 100 + 30 * n) for n, name in enumerate(names)]


def does(said, app="Google Chrome", title="Tents"):
    """What is done at once for these words, as it is shown; [] when any of it goes to Claude."""
    front.app, front.title = app, title
    steps, _, rest = sd.split_plan(sd.fix_heard(said))
    return [] if rest else [step.label for step in steps]


def done():
    print(f"\n{_count[0]} right, {_count[1]} wrong"); sys.stdout.flush()
    os._exit(bool(_count[1] or not _count[0]))
