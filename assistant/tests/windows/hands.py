"""Jarvis's hands and eyes on a real Windows desktop: a real Chrome, a pretend Netflix, Notepad, and the orb in the corner. No language model."""

import base64
import ctypes
import http.server
import io
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from PIL import ImageGrab  # noqa: E402

from jarvis_gate.config import Config  # noqa: E402
from jarvis_gate.connectors.computer import Computer  # noqa: E402
from jarvis_gate.connectors.desk import Desk  # noqa: E402
from jarvis_gate.connectors.hands import Hands  # noqa: E402
from jarvis_gate.eyes import Eyes, monitors  # noqa: E402
from jarvis_windows.corner import Corner  # noqa: E402

failures = []
STYLE = "<style>body{background:#141414;color:#fff;font:22px sans-serif;margin:40px}a,button,input{font-size:22px;margin:12px;padding:14px;display:inline-block;color:#fff;background:#333;border:0}</style>"
FILL = "".join(f"<p>Row {n} of many shows</p>" for n in range(40))
PAGES = {
    "/": "<h1>Who's watching?</h1><a href='/home'>Family</a><a href='/home?p=1'>unofficial Vikram</a><a href='/home'>Kids</a>",
    "/home": "<input aria-label='Search' placeholder='Titles, people, genres'><h2>Continue Watching for you</h2><a href='/title'><img alt='Friends' width=220 height=120></a><a href='/title2'><img alt='Dark' width=220 height=120></a>" + FILL + "<a href='/end'>Contact us at the very end</a>",
    "/title": "<h1>Friends</h1><p>S3:E2 The One Where No One's Ready</p><button onclick=\"location='/watch'\">Resume</button><button>Episodes and info</button>",
    "/watch": "<h1>Now playing: Friends S3:E2</h1><div role=button tabindex=0 onclick=\"this.textContent=this.textContent=='Pause'?'Play':'Pause'\">Pause</div>",
    "/shop": "<title>Shop</title><h1>Your basket</h1><button onclick=\"document.title='BOUGHT'\">Place your order</button><button>Continue shopping</button><input aria-label='Message to the seller'>",
}


class Site(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = PAGES.get(self.path.split("?")[0], "<h1>Nothing here</h1>")
        title = "" if "<title>" in body else "<title>Netflix</title>"
        data = f"<!DOCTYPE html><meta charset=utf-8>{title}{STYLE}{body}".encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)
    log_message = lambda *a: None


def check(what, good):
    print("  ok   " if good else "  FAIL ", what, flush=True)
    if not good:
        failures.append(what)


def wait_for(ready, seconds):
    end = time.time() + seconds
    while time.time() < end and not ready():
        time.sleep(0.5)


def picture(name):
    small = io.BytesIO()
    ImageGrab.grab().convert("RGB").save(small, "JPEG", quality=80)
    print(f"PICTURE {name} {base64.b64encode(small.getvalue()).decode()}", flush=True)


def step(what, action):
    """Do it, show how long it took and what he then sees."""
    began = time.time()
    try:
        seen = action()
    except Exception as err:
        traceback.print_exc()
        seen = {"note": f"{type(err).__name__}: {err}", "text": ""}
    print(f"== {what}: {time.time() - began:.1f} s. {seen['note']}{' + picture' if seen.get('image') else ''}\n    " + "\n    ".join(seen["text"].splitlines()[:28]), flush=True)
    return seen["note"] + "\n" + seen["text"]


def welcome(desk):
    """A brand-new Chrome sometimes asks to sign in first, whatever its flags say. The owner's did that long ago."""
    end = time.time() + 14
    while time.time() < end:
        time.sleep(2)
        for window in [w for w in desk.windows() if w.program == "chrome"]:
            if button := next((t for t in desk.things(window) if t.words == "Stay signed out"), None):
                print("  Chrome's welcome: clicked away")
                desk.activate(window)
                desk.click(*button.middle)
            elif time.time() > end - 8:
                return


def do(action, **args):
    """The way the gate does it: first settle what is meant, then do it."""
    args, why = getattr(hands, f"prepare_{action}")(**args)
    if why:
        print("  would ask:", why)
    asked.append(why)
    return getattr(hands, action)(**args)


asked = []
server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Site)
threading.Thread(target=server.serve_forever, daemon=True).start()
site = f"http://127.0.0.1:{server.server_address[1]}"
work = Path(tempfile.mkdtemp())
desk = Desk()
hands = Hands(Computer(Config(data_dir=work / "gate", workspace=work / "work", mode="dev")), desk)
try:
    print("screens:", monitors())
    chrome = next(p for p in (Path(os.environ[f], "Google/Chrome/Application/chrome.exe") for f in ("ProgramFiles", "ProgramFiles(x86)")) if p.exists())
    subprocess.Popen([str(chrome), "--no-first-run", "--no-default-browser-check", "about:blank"])  # the owner has it open already
    welcome(desk)
    print("open:", [(w.title, w.program, w.kind) for w in desk.windows()])

    seen = step("open the site in Chrome", lambda: hands.open(site + "/", "chrome"))
    check("it opened in Chrome and sees who's watching", "unofficial Vikram" in seen and "Who's watching" in seen and "(chrome)" in seen)
    picture("profiles")
    seen = step("click the profile", lambda: do("click", target="unofficial Vikram"))
    check("he is on the profile", "Continue Watching" in seen and "Friends" in seen)
    check("things far down aren't listed yet", "very end" not in seen)
    seen = step("click Friends", lambda: do("click", target="Friends"))
    check("the title page is there", "Resume" in seen)
    number = next(line.split(".")[0].strip() for line in seen.splitlines() if ": Resume" in line)
    seen = step(f"click number {number}", lambda: do("click", target=number))
    check("Friends plays", "Now playing: Friends" in seen)
    seen = step("pause with a clickable thing that is no real button", lambda: do("click", target="Pause"))
    check("paused", "button: Play" in seen)
    check("none of that asked again", not any(asked))

    began = time.time()
    seen = step("open Chrome, which is already open", lambda: hands.open("Chrome"))
    check("the window that was there, not another", "already open" in seen and sum(w.program == "chrome" for w in desk.windows()) == 1)
    step("a new tab", lambda: do("key", keys="ctrl+t"))
    check("ctrl+t made a tab", len(desk.tabs(desk.windows()[0])) >= 2)
    count = len(desk.tabs(desk.windows()[0]))
    seen = step("open Netflix, which is already open", lambda: hands.open("netflix.com", "chrome"))
    check("he went to the tab that was there", "already open" in seen and "Now playing" in seen and len(desk.tabs(desk.windows()[0])) == count)
    seen = step("go back with alt+left, twice", lambda: do("key", keys="alt+left", times=2))
    seen = step("search", lambda: do("type", text="the office", into="Search"))
    check("the words are in the field", "= the office" in seen)
    seen = step("scroll down", lambda: hands.scroll("down", 8))
    check("the end of the page came into view", "very end" in seen)
    seen = step("a place in the picture", lambda: (hands.look(), do("click", target="500,500", what="the middle"))[1])

    seen = step("the shop", lambda: hands.open(site + "/shop", "chrome"))
    asked.clear()
    _, why = hands.prepare_click("Place your order")
    check("ordering asks every time", "Place your order" in why)
    left, top, right, bottom = next(t for t in hands._things if t.words == "Place your order").box
    a = hands._area = hands._window.box
    _, why = hands.prepare_click(f"{round(((left + right) / 2 - a[0]) / (a[2] - a[0]) * 1000)},{round(((top + bottom) / 2 - a[1]) / (a[3] - a[1]) * 1000)}", what="continue")
    check("also when he only gives a place and calls it something else", "Place your order" in why)
    check("sending a message asks", "sends" in hands.prepare_type("hello", "Message to the seller", True)[1])
    check("carrying on shopping doesn't", not hands.prepare_click("Continue shopping")[1])
    check("nothing was bought", "BOUGHT" not in desk.windows()[0].title)

    began = time.time()
    apps = hands._apps.installed(fresh=True)
    print(f"  {len(apps)} apps in {time.time() - began:.1f} s, for example {[a['Name'] for a in apps[:5]]}")
    check("he knows the installed apps quickly", len(apps) > 10 and time.time() - began < 15)
    began = time.time()
    seen = step("open Notepad", lambda: hands.open("Notepad"))
    check("the first app opens quickly", time.time() - began < 9)
    began = time.time()
    seen = step("open Paint, the second app", lambda: hands.open("Paint"))
    check("a second app opens quickly", time.time() - began < 9 and "paint" in seen.casefold())
    seen = step("back to Notepad", lambda: hands.open("Notepad"))
    check("the Notepad that was open", "already open" in seen)
    seen = step("type", lambda: do("type", text="Hello from Jarvis. नमस्ते 👋\nSecond line."))
    text = " ".join(t.value + " " + t.words for t in desk.things(desk.windows()[0]))
    check("every letter arrived", "नमस्ते 👋" in text and "Second line." in text)
    picture("notepad")
    seen = step("bring Chrome back", lambda: hands.window("chrome"))
    check("Chrome is in front", desk.windows()[0].program == "chrome")
    seen = step("PowerShell window", lambda: (subprocess.Popen(["cmd", "/c", "start", "powershell"]), time.sleep(4), hands.look())[2])
    check("typing in a command window asks", "command" in hands.prepare_type("dir", enter=True)[1])

    print("== File Explorer")
    mine = work / "Pictures of charts"
    mine.mkdir()
    for name, age in (("chart 9.png", 1), ("chart 10.png", 5), ("b old.txt", 40), ("zebra.txt", 0)):
        (mine / name).write_text("x" * (age + 1) * 1000, encoding="utf-8")
        os.utime(mine / name, (time.time() - age * 86400,) * 2)
    order = lambda seen: re.findall(r"^\d+\. (.+?)  \(", seen, re.MULTILINE)
    seen = step("open a folder", lambda: hands.folder(str(mine)))
    check("he lists it the way it is shown", order(seen) == ["b old.txt", "chart 9.png", "chart 10.png", "zebra.txt"])
    seen = step("sort it, newest first", lambda: hands.folder(sort="newest"))
    check("sorted", order(seen) == ["zebra.txt", "chart 9.png", "chart 10.png", "b old.txt"])
    time.sleep(1)
    picture("explorer")
    check("and File Explorer really shows it so", "DateModified" in desk.folders()[0].order and desk.folders()[0].order.startswith("prop:-"))
    rows = [t for t in desk.things(next(w for w in desk.windows() if w.program == "explorer")) if t.kind == "item" and t.words.rsplit(".")[0] in ("zebra", "chart 9", "chart 10", "b old")]
    print("  on the screen:", [t.words for t in sorted(rows, key=lambda t: t.box[1])])
    seen = step("Downloads by its name", lambda: hands.folder("Downloads"))
    check("Downloads opened", "Downloads in File Explorer" in seen)

    print("== opening files")
    from jarvis_gate.connectors.files import Files
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from fakes import pdf
    (mine / "invoice march.pdf").write_bytes(pdf("Total 1,250 rupees"))
    (mine / "to do.txt").write_text("buy a second screen", encoding="utf-8")
    check("a PDF is read", "1,250 rupees" in Files(None).read(str(mine / "invoice march.pdf")))
    for name in ("invoice march.pdf", "to do.txt"):
        step(f"open {name}", lambda: hands.file(str(mine / name)))
        shown = lambda: any(name.split(".")[0] in w.title for w in desk.windows())
        wait_for(shown, 25)
        if name.endswith(".pdf") and not shown():
            # Edge seems not to show itself when an administrator starts it, and everything here runs as administrator. So check that
            # Windows gave it this file, then start it in the way that is allowed, to see that the window is found and readable.
            started = subprocess.run(["powershell", "-NoProfile", "-Command", "(Get-CimInstance Win32_Process -Filter \"Name='msedge.exe'\").CommandLine"], capture_output=True, text=True).stdout
            print("  Edge was started with:", [line[-160:] for line in started.splitlines() if name in line][:2])
            check("Windows gave the PDF to its usual program", name in started)
            subprocess.run(["taskkill", "/f", "/im", "msedge.exe"], capture_output=True)
            edge = Path(os.environ["ProgramFiles(x86)"]) / "Microsoft/Edge/Application/msedge.exe"
            subprocess.Popen([str(edge), "--do-not-de-elevate", "--no-first-run", str(mine / name)])
            wait_for(shown, 60)
        print("  windows:", [w.title for w in desk.windows()][:4])
        check(f"{name} is on the screen", shown())

    print("== Live eyes and the orb")
    eyes, user = Eyes(), ctypes.windll.user32
    orb = Corner(lambda: eyes.source)
    orb.start()
    began = time.time()
    seen = eyes.screen("primary")
    print(f"  first picture after {time.time() - began:.2f} s, {len(seen['image']) * 3 // 4 // 1024} KB")
    for _ in range(50):
        if orb.shown:
            break
        time.sleep(0.1)
    check("the orb is in the corner", orb.shown == "primary")
    user.FindWindowW.restype = ctypes.c_void_p
    window, box = user.FindWindowW(None, "Jarvis is watching"), (ctypes.c_long * 4)()
    user.GetWindowRect(ctypes.c_void_p(window), box)
    screen = next(s for s in monitors() if s["primary"])["work"]
    print("  orb at", tuple(box), "on", screen)
    check("top right", screen[2] - 40 < box[2] <= screen[2] and box[1] < screen[1] + 120)
    user.SetWindowDisplayAffinity(ctypes.c_void_p(window), 0)  # only for this picture
    time.sleep(0.5)
    picture("orb")
    before = eyes.state(False)["changes"]
    desk.arrange(desk.windows()[0], "minimize")
    time.sleep(2.5)
    check("he notices that something changed", eyes.state(False)["changes"] > before)
    try:
        eyes.screen("secondary")
        check("there is no second screen here", False)
    except RuntimeError as err:
        print("  second screen:", err)
        check("a missing second screen is explained", "one screen" in str(err))
    check("and he keeps watching the first", eyes.source == "primary")
    began = time.time()
    try:
        eyes.camera()
    except RuntimeError as err:
        print(f"  webcam after {time.time() - began:.1f} s:", err)
        check("a missing webcam is explained", "webcam" in str(err))
    eyes.stop()
    time.sleep(1)
    check("the orb is gone", not orb.shown and not user.FindWindowW(None, "Jarvis is watching"))
except Exception:
    traceback.print_exc()
    picture("crash")
    failures.append("it stopped halfway")
finally:
    print("FAILED:" if failures else "ALL GOOD", ", ".join(failures), flush=True)
    os._exit(len(failures))
