"""What somebody means (2026-12-29): the tab they are on, where the words to type or to search for end, icons that have no name.
Made-up pages and windows; nothing here touches the screen or asks Claude."""
import importlib.util, json, shutil, sys, tempfile, time, types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEMP = Path(tempfile.mkdtemp(prefix="skcx", dir="/tmp")); HOME = TEMP / "s"
shutil.copytree(ROOT, HOME, ignore=shutil.ignore_patterns("live", "whisper", "cohere", ".git", "*.log", "settings.json", "__pycache__", "*.bak-*"))
sys.argv = ["blackbird.py"]
spec = importlib.util.spec_from_file_location("blackbird", str(HOME / "blackbird.py"))
sd = importlib.util.module_from_spec(spec); spec.loader.exec_module(sd)
from localdive.perception.windows import Window
sd.may_control = lambda: True
ok = fail = 0


def check(name, cond, more=""):
    global ok, fail
    ok += bool(cond); fail += (not cond)
    print(("✓ " if cond else "✗ ") + name + (f"   {more}" if more != "" and not cond else ""))


# ---- a made-up Mac: one window in front, others behind it, a page with an address
MAC = types.SimpleNamespace(front=None, behind=[], url="", elements=[])
def window(app="Google Chrome", title="Some shop", pid=7, id=1, box=(0, 0, 1200, 900)): return Window(id, title=title, app=app, pid=pid, box=box)
def el(role, name, box=(40, 40, 200, 30), id=0, value=None, visible=True): return types.SimpleNamespace(id=id, role=role, name=name, value=value, visible=visible, enabled=True, focused=False, checked=False, selected=False, box=box,
                                                                                                  center=(box[0] + box[2] // 2, box[1] + box[3] // 2))
Desktop = type(sd.D)
Desktop.target = lambda self, *a, **k: MAC.front
Desktop.snapshot = lambda self, *a, **k: types.SimpleNamespace(app=MAC.front.app, window=MAC.front.title, note="", elements=MAC.elements)
Desktop.windows = property(lambda self: types.SimpleNamespace(windows=lambda: [MAC.front, *MAC.behind], activate=lambda w: raised.append(w.id)))
raised, opened, loaded, pressed = [], [], [], []
Desktop.actuator = property(lambda self: types.SimpleNamespace(press_keys=lambda k: pressed.append(k), type_text=lambda t: pressed.append(t), click=lambda *a: pressed.append(a)))  # never the real keyboard or mouse
sd.MAC.place_now = lambda: {"app": MAC.front.app, "title": MAC.front.title, "url": MAC.url}
sd._open = lambda target, app=None: opened.append(target)
sd.load_here = lambda w, url: loaded.append(url)
def at(url, title="Some page", app="Google Chrome", elements=()): MAC.front, MAC.url, MAC.elements, MAC.behind = window(app, title), url, list(elements), []; opened.clear(); loaded.clear()

# ---- is this address on the site in front? By its real address, not by what its title says
for url, there, same in [
    ("https://github.com/nora-b?tab=repositories", "https://github.com/nora-b", True), ("https://www.flipkart.com/viewcart", "https://www.flipkart.com/sony/p/1", True), ("https://flipkart.com", "https://www.flipkart.com/", True),
    ("https://m.youtube.com/x", "https://www.youtube.com/", True), ("https://en.wikipedia.org/wiki/Mars", "https://de.wikipedia.org/wiki/Mars", True), ("https://www.amazon.co.uk/cart", "https://www.amazon.co.uk/s?k=x", True),
    ("https://mail.google.com", "https://docs.google.com/document/1", False), ("https://www.google.com/search?q=x", "https://mail.google.com/", False), ("https://www.bbc.co.uk", "https://www.amazon.co.uk", False),
    ("https://youtube.com", "https://github.com", False), ("https://music.youtube.com", "https://www.youtube.com", False), ("https://www.amazon.com", "https://www.amazon.in", False)]:
    check(f"{url} with {there} in front: {'the same tab' if same else 'its own tab'}", sd.same_site(url, "nora-b (Nora Berg)", there) == same)
check("without an address the title decides, as before", sd.same_site("https://github.com/x", "x · GitHub") or not sd.same_site("https://github.com/x", "Mars - Wikipedia"))
check("the parts of an address", [sd.site_host(u) for u in ("https://www.flipkart.com/a", "mail.google.com", "https://news.bbc.co.uk")] == [("flipkart.com", ""), ("google.com", "mail"), ("bbc.co.uk", "news")])
at("https://github.com/nora-b", "nora-b (Nora Berg)")
sd.run_step(sd.parse("open https://github.com/nora-b?tab=repositories")[0], sd.Run(), False)
check("another page of the site in front loads in its tab", loaded and not opened, (loaded, opened))
at("https://www.dailypaper.example/cats", "Why cats purr"); sd.run_step(sd.parse("open youtube")[0], sd.Run(), False)
check("another site opens in a tab of its own", opened and not loaded, (loaded, opened))

# ---- the tab opened last, told to Claude
sd.opened_last("https://www.youtube.com/", "Google Chrome")
at("https://www.youtube.com/watch?v=1", "Bridges - YouTube"); note = sd.where_note()
check("Claude knows where the page in front is", "https://www.youtube.com/watch?v=1" in note and "in front" in note, note)
MAC.front, MAC.behind, MAC.url = window("Notes", "Shopping", 9, 3), [window(title="Bridges - YouTube")], ""; note = sd.where_note()
check("... and which tab “that tab” is, with another app in front of it", "Not in front now" in note and "youtube.com" in note and 'open Google Chrome' in note and "nothing is opened anew" in note, note)
MAC.behind = []; check("... not when its window is gone", sd.where_note() == "", sd.where_note())
kept = json.loads((sd.LIVE_DIR / "opened.json").read_text()); (sd.LIVE_DIR / "opened.json").write_text(json.dumps(kept | {"at": time.time() - 4000})); MAC.behind = [window()]
check("... nor an hour later", sd.where_note() == "")

# ---- a search on a site blackbird has no address for: its own field
FIELD = [el("textbox", "Address and search bar", (200, 10, 700, 30)), el("textbox", "Search for Products, Brands and More", (300, 80, 500, 36)), el("link", "Cart")]
did = []; sd._search_in = lambda field, words: did.append((field.name, words))
def search(said, **k):
    did.clear(); step = (sd.split_plan(said)[0] or sd.parse(said))[0]
    if step.kind != "search": return f"not a search: {step.label}"
    try: sd.run_step(step, sd.Run(), False)
    except LookupError as e: return str(e)
    return ""
for said in ("search for headphones in that tab", "search headphones there", "okay now search headphones on this site", "search headphones here", "search for headphones in the same tab"):
    at("https://www.flipkart.com/", "Online Shopping Site", elements=FIELD); said = sd.bare_command(said); why = search(said)
    check(f"{said!r}: in the shop's own field, no tab", did == [("Search for Products, Brands and More", "headphones")] and not opened and not loaded and not why, (did, opened, why))
at("https://www.flipkart.com/", "Online Shopping Site", elements=FIELD); why = search("search for headphones")
check("without “there” Claude decides: this page or the whole web", not did and not opened and "a search of its own" in why and "google" in why, (did, opened, why))
at("https://www.dailypaper.example/cats", "Why cats purr", elements=[el("link", "Subscribe")]); why = search("search for the weather in Delhi")
check("a page without a search field: Google, at once", not why and opened and "google.com/search" in opened[0], (why, opened))
at("https://www.youtube.com/", "YouTube", elements=[el("combobox", "Search")]); why = search("search messi there")
check("a site it knows: its results, in the same tab", not did and loaded and "youtube.com/results" in loaded[0] and "there" not in loaded[0], (did, loaded))
at("https://www.google.com/", "Google", elements=[el("combobox", "Search")]); why = search("search for shoes"); check("Google itself in front: as before", not did and not why and (opened or loaded), (did, why))
at("https://www.flipkart.com/", "Online Shopping Site", elements=FIELD); step = sd.parse("search for shoes")[0]; step.own_tab = True; sd.run_step(step, sd.Run(), False)
check("asked for in a new tab: there", opened and not did, (opened, did))
at("https://www.flipkart.com/", "Online Shopping Site", elements=FIELD)
check("“near here” is no place on the page", not sd.parse("search for restaurants near here")[0].pointed and sd.parse("search shoes here")[0].pointed)
check("“in that tab search for …” is a search there, at once", (p := sd.split_plan("in that tab search for messi"))[0] and p[0][0].kind == "search" and p[0][0].pointed and p[0][0].data == "messi", p)
MAC.front, MAC.url = window("Notes", "Shopping", 9, 3), ""; check("... with another app in front, Claude finds the tab", sd.split_plan("in that tab search for messi")[2] and sd.split_plan("now search messi there")[2])

# ---- where the words end
at("https://www.google.com/", "Google")
def plan(said): steps, done, rest = sd.split_plan(said); return [str(s.data[0]) if s.kind == "type" else str(s.data) for s in steps], rest
for said, words in [("search for the weather in Delhi okay stop", "weather in delhi"), ("search for the weather in Delhi, okay that's it", "weather in delhi"), ("search for red shoes and then stop", "red shoes"),
                    ("type hello how are you, okay that's enough", "hello how are you"), ("type hello how are you. Stop typing.", "hello how are you"), ("type I'm on my way okay done", "I'm on my way")]:
    got, rest = plan(said); check(f"{said!r}: {words!r}, at once", len(got) == 1 and words in got[0].lower().replace("i'm", "I'm") + got[0] and not rest and not any(w in got[0].lower() for w in ("okay", "stop", "enough", "done")), (got, rest))
for said in ("search for wireless earbuds under 2000 rupees and sort them by price", "search for headphones and stop when you find sony", "type hello how are you okay that's all now send it", "type I will be late today, okay send",
             "type good morning everyone no wait delete that", "type hello how are you that's it", "type running shoes in the search box and then click the first result", "search for it on youtube", "search for something cheaper",
             "type my name is Nora full stop"):
    got, rest = plan(said); check(f"{said!r}: Claude hears all of it", not got and rest, (got, rest))
for said, words in [("search for how to open and close a window with the keyboard", "how to open and close a window with the keyboard"), ("type the meeting is at 5 and tell him to bring the laptop", "the meeting is at 5 and tell him to bring the laptop"),
                    ("type stop", "stop"), ("type he said stop and we did", "he said stop and we did"), ("search for don't stop me now", "don't stop me now"), ("type that's it", "that's it"), ("search for the last stop", "the last stop"),
                    ("type I can't stop typing", "I can't stop typing"), ("search for bus stop there and back", "bus stop there and back"), ("search for tell me why", "tell me why"), ("search for another one bites the dust", "another one bites the dust"), ("search for anything goes", "anything goes"), ("search for this is america", "this is america")]:
    got, rest = plan(said); check(f"{said!r}: every word belongs to it", got and got[0].lower() == words.lower() or not got and rest, (got, rest))
for title in ("wish you were here", "I'll be there", "is anybody there", "restaurants near here", "how to get there"):
    check(f"{title!r} keeps its last word", sd._query(title).lower() == title.lower(), sd._query(title))
check("... and most of these at once", sum(bool(plan(s)[0]) for s in ("type stop", "type he said stop and we did", "search for the last stop", "type the meeting is at 5 and tell him to bring the laptop", "search for how to open and close a window")) == 5)

# ---- while you dictate
for front in ("Notes", "Claude"):
    MAC.front, MAC.url = window(front, front, 9, 3), ""
    def parts(said): return [(p.kind, p.text) for p in sd.spoken_parts(said)]
    for said in ("Okay that's enough.", "Okay done.", "Alright, that's all.", "Blackbird, stop typing.", "Okay, that's it for now.", "That's enough typing."):
        got = parts(f"Type I want a page for my shop. {said}"); check(f"{front}: {said!r} ends it and is not typed", got == [("type", "Type I want a page for my shop")], got)
    for said in ("It should have a cart.", *["Make the buttons blue."] * (front == "Claude"), "That's it.", "Thank you.", "No, not like that.", "I'm done with the first part.", "That is enough for ten people.", "Stop the timer when the game ends.", "Why did you leave?"):
        got = parts(f"Type I want a page for my shop. {said}"); check(f"{front}: {said!r} is more of the text", len(got) == 1 and got[0][1].endswith(said), got)
    for said in ("Why did you type that?", "I didn't say that.", "Don't type this.", "That's not what I said.", "You typed that twice."):
        got = parts(f"Type hello Sam. {said}"); check(f"{front}: {said!r}: Claude judges", [k for k, _ in got] == ["type", "model"], got)
    got = parts("Type hello Sam. Can you remove the last word?"); check(f"{front}: “remove the last word” is done, not typed", len(got) == 2 and got[1][0] == "fast", got)
MAC.front = window("Notes", "Notes", 9, 3); got = parts("Type hello Sam. Now search for flights to Goa."); check("“Now search for …” is a request", len(got) == 2 and "flights" in got[1][1], got)
MAC.front = window("Claude", "Claude", 9, 3); got = parts("Type hello Sam. Now search for flights to Goa."); check("... but to an assistant it is what you want of it", len(got) == 1, got)
sd.TYPED.update(text="Hello Sam, see you at ate", at=time.monotonic(), app="Notes"); note = sd.typing_note("that's not what I said")
check("Claude is told what stands there", "see you at ate" in note and "Notes" in note, note)
check("... only when it is about that", sd.typing_note("open safari") == ""); sd.TYPED["at"] -= 200; check("... and not much later", sd.typing_note("that's not what I said") == "")
front = sd.D.target; sd.D.__class__.target, kept = (lambda *a, **k: type("W", (), {"app": "Notes", "pid": 1})()), sd.D.__class__.target
sd.typed("See you there at ate"); sd.TYPED["text"] = ""; note = sd.typing_note("Why did you type that?")  # (a click came after it)
check("“Why did you type that?” two clicks later: Claude is told what, where, and to put it right without asking", "See you there at ate" in note and "Notes" in note and "without asking" in note and "Enter" not in note, note)
check("... nothing is said of it for any other request", sd.typing_note("open safari") == "" and sd.typing_note("click the second one") == "")
sd.wrote("hello Sam", sent=True); note = sd.typing_note("I didn't say that"); check("... what was sent is told as sent", "'hello Sam'" in note and "pressed Enter" in note, note)
sd.WROTE["at"] -= 700; check("... and after ten minutes it is forgotten", sd.typing_note("Why did you type that?") == ""); sd.D.__class__.target = kept

# ---- icons that have a name, though not the one people use
def page(*names): return [el("button", n, (40, 40 * i, 36, 36), i) for i, n in enumerate(names, 1)]
for said, names, wanted in [
    ("the gear", ["Settings", "Search", "Gears of War"], "Settings"), ("the three lines", ["Main menu", "Search"], "Main menu"), ("hamburger menu", ["Open navigation menu", "Home"], "Open navigation menu"), ("three dots", ["More actions", "Share"], "More actions"),
    ("the heart icon", ["Add to Wishlist", "Add to cart"], "Add to Wishlist"), ("bell", ["Notifications", "Create"], "Notifications"), ("the bell icon", ["3 new notifications", "Create"], "3 new notifications"), ("the bin", ["Delete", "Archive"], "Delete"),
    ("paper plane", ["Send message", "Attach"], "Send message"), ("the little paper plane", ["Send (⌘Enter)", "Attach"], "Send (⌘Enter)"), ("magnifying glass", ["Search", "Cart"], "Search"), ("pencil icon", ["Edit profile", "Stars"], "Edit profile"),
    ("my profile picture", ["Account menu", "Notifications"], "Account menu"), ("paperclip", ["Attach files", "Send"], "Attach files"), ("the microphone", ["Search with your voice", "Search"], "Search with your voice"), ("the funnel", ["Search filters", "Search"], "Search filters"),
    ("thumbs up", ["like this video along with 4,102 other people", "Dislike this video"], "like this video along with 4,102 other people"), ("the star", ["Not starred", "Snooze"], "Not starred"), ("the house", ["Homepage", "Overview"], "Homepage")]:
    spot = sd._best_match(said, page(*names)); check(f"{said!r} is {wanted!r}", spot is not None and spot.name == wanted, spot)
check("... or a name that begins with it", sd._best_match("the star", page("Star 40", "Fork 3")).name == "Star 40" and sd._best_match("click the emoji", page("Emoji picker")) is None and sd._best_match("emoji", page("Emoji picker", "Send")).name == "Emoji picker")
check("called just so: that one", sd._best_match("the star", page("Star", "Add to favourites")).name == "Star")
for said, names in [("the gear", ["Gears of War", "Camping gear"]), ("the heart icon", ["Queen of Hearts, book", "Cart"]), ("three dots", ["More actions", "More options"]), ("the bin", ["Bing", "Robin"])]:
    check(f"{said!r} among {names}: nobody guesses", sd._best_match(said, page(*names)) is None, sd._best_match(said, page(*names)))
for said in ("compose", "sign in", "the second video", "star wars", "heart of darkness", "bell peppers", "pen shop", "plane tickets", "back"):
    check(f"{said!r} is no icon's looks", sd.icon_called(said) is None)

# ---- icons without any name
bar = [el("textbox", "Search", (300, 20, 400, 36), 1), el("button", "", (720, 20, 36, 36), 2), el("button", "", (780, 20, 36, 36), 3), el("button", "Sign in", (840, 20, 80, 36), 4), el("text", "Hello", (40, 400, 80, 20), 5)]
MAC.front, MAC.url = window(), "https://a.example/"
text, ids = sd._look(types.SimpleNamespace(app="Google Chrome", window="x", note="", elements=bar)); rows = [l for l in text.splitlines() if "(no name" in l]
check("the list says where a nameless one is", len(rows) == 2 and 'right of "Search"' in rows[0] and 'left of "Sign in"' in rows[1] and "an icon" in rows[0], text)
check("... and nothing of the kind about the others", not any("no name" in l for l in text.splitlines() if "Sign in" in l and l not in rows or "Hello" in l))
sd.publish_look(ids); check("the nameless are known by number", len(sd.nameless()) == 2, sd.nameless())
from PIL import Image
image = Image.new("RGB", (600, 450), (255, 255, 255)); n = sd.number_icons(image, 0.5, (0, 0), 1.0); marked = sum(p == (255, 0, 90) for p in image.get_flattened_data())
check("the picture has their numbers beside them", n == 2 and marked > 100, (n, marked)); check("... and nothing over the icon itself", image.getpixel((369, 19)) == (255, 255, 255))
check("a control off the picture is left out", sd.number_icons(Image.new("RGB", (100, 100)), 0.5, (0, 0), 1.0) == 0)
def seen(*els): sd.publish_look({i: e for i, e in enumerate(els, 1)})
named, mute = [el("button", n) for n in ("Reply", "Archive", "Delete", "Settings", "Snooze")], [el("button", "", (40 * i, 20, 36, 36)) for i in range(1, 7)]
for said, screen, wanted in [("click the gear", mute[:1] + named[:4], True), ("click on the blue icon", mute[:1] + named, True), ("open the archive", mute[:1] + named, False), ("share this photo", mute, True), ("what does it say", named, False), ("click the gear", named, False),
                             ("press the lightning bolt", mute[:1] + named, True), ("reply to it", mute[:1] + named, False), ("tell me a joke", named, False)]:
    seen(*screen); check(f"{said!r} with {sum(not e.name for e in screen)} of {len(screen)} without a name: {'a picture goes along' if wanted else 'no picture'}", sd.needs_an_eye(said) == wanted)
t = time.perf_counter(); seen(*mute, *named * 30); [sd.needs_an_eye("click the lightning bolt") for _ in range(20)]; took = (time.perf_counter() - t) / 20
check("deciding that takes no time", took < 0.02, f"{took * 1000:.1f} ms")

# ---- a tab in another window
GONE = []; tabs = {1: [("Inbox", "a", True)], 2: [("Bridges - YouTube", "b", False), ("Mars", "c", True)]}
sd.MAC.tabs = lambda w=None: tabs[(w or MAC.front).id]; sd.MAC.press = lambda element: GONE.append(element); sd.MAC.target = lambda: MAC.front
MAC.front, MAC.behind = window(title="Inbox"), [window("Notes", "Shopping", 9, 3), window(title="Mars", id=2)]
sd.MAC.to_tab("youtube"); check("“the YouTube tab” in the window behind: that window comes, and the tab", raised == [2] and GONE == ["b"], (raised, GONE))
raised.clear(); GONE.clear(); sd.MAC.to_tab("mars"); check("... already the one shown there: only the window", raised == [2] and not GONE, (raised, GONE))
went = []; sd._open = lambda target, app=None: went.append((target, app))  # (nothing is opened by a test)
try: sd.MAC.to_tab("holiday plans"); check("no such tab anywhere", False)
except LookupError as e: check("no such tab anywhere is said, with those there are", "holiday plans" in str(e) and "Inbox" in str(e) and "Bridges" in str(e) and went == [], (e, went))
sd.MAC.to_tab("Reddit"); check("a well-known site that is open nowhere is opened", went == [("https://www.reddit.com", MAC.front.app)], went)
raised.clear(); GONE.clear(); tabs[2] = [("nora-b/garden: plants - GitHub", "d", False), ("Mars", "c", True)]; sd.MAC.to_tab("get hub"); check("misheard: “the get hub tab”", raised == [2] and GONE == ["d"], (raised, GONE))
check("... not when two come that close, nor something short", sd.MAC.pick_tab("get hub", [("a - GitHub", 1, False), ("b - GitHub", 2, False)]) is None and sd.MAC.pick_tab("mail", [("Mall", 1, False)]) is None)

shutil.rmtree(TEMP, ignore_errors=True)
print(f"\n{ok} right, {fail} wrong")
sys.exit(1 if fail else 0)
