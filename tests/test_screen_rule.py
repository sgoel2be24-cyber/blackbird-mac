"""Offline tests: when does the screen go with a request?"""
import importlib.util, sys
from pathlib import Path
from types import SimpleNamespace as W
sys.argv = ["blackbird.py"]
spec = importlib.util.spec_from_file_location("blackbird", str(Path(__file__).resolve().parent.parent / "blackbird.py"))
sd = importlib.util.module_from_spec(spec); spec.loader.exec_module(sd)

hn = W(app="Safari", title="Hacker News")
calc = W(app="Calculator", title="Calculator")
wiki = W(app="Safari", title="Mars - Wikipedia")
chrome_hn = W(app="Google Chrome", title="Hacker News")
gmail = W(app="Google Chrome", title="Inbox (3) - someone@gmail.com - Gmail")
cases = [  # request, window, should the screen go
    ("Work out 17 times 23 in Calculator.", calc, True),
    ("Work out 17 times 23 in Calculator.", hn, False),
    ("In Safari, open the Wikipedia article on Mars, then click its link to the Sun.", hn, False),
    ("In Safari, open the Wikipedia article on Mars, then click its link to the Sun.", wiki, True),
    ("In Chrome, open Hacker News and open the comments of the top story.", hn, False),
    ("In Chrome, open Hacker News and open the comments of the top story.", chrome_hn, True),
    ("In Chrome, open Hacker News and open the comments of the top story.", calc, False),
    ("In Safari, search Wikipedia for Ada Lovelace and open the article about her father.", hn, False),
    ("In Chrome, search YouTube for Kurzgesagt, play the first video, then pause it.", hn, False),
    ("Which version of macOS is this Mac running? Look it up in System Settings.", hn, False),
    ("Open the comments of the top story.", hn, True),
    ("click the second link", hn, True),
    ("summarize this page", wiki, True),
    ("open it in a new tab", hn, True),
    ("go to the next page", hn, True),
    ("reply with thanks to the first email", gmail, True),
    ("open gmail and read my latest email", gmail, True),
    ("open gmail and read my latest email", hn, False),
    ("go to github.com and open my repos", hn, False),
    ("scroll down on this page", hn, True),
    ("search for cats", hn, True),
    ("in this window, click Sign in", calc, True),
    # an email address, words in quotes and a control's name are no places to go to (2026-12-22)
    ("Sign up with the name Alex Doe and the email alex@example.com.", hn, True),
    ("read the code in its tooltip, and type that code into the Code field", hn, True),
    ("type hello into the notes field", hn, True),
    ("click on the Mail button", hn, True),
    ('type "see you on youtube.com" and press enter', hn, True),
    ("open code and make a new file", hn, False),
    ("open notes and write a shopping list", hn, False),
    ("send it from Mail to alex@example.com", hn, False),
    ("go to example.com and click the link", hn, False),
]
bad = 0
for request, window, want in cases:
    got = sd.screen_matters(request, window)
    ok = got == want
    bad += not ok
    print(f"{'✓' if ok else '✗'} {request!r} on {window.app} — {window.title}: "
          f"{'send' if got else 'leave out'} {sd.named_places(request)}")
print(f"\n{len(cases) - bad} passed, {bad} failed")
