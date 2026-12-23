"""Starts the real app the way the Start menu does (in test mode), and takes pictures of the screen.
With --installed it is the copy in Program Files, with the Python that comes with it."""

import base64
import ctypes
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

from PIL import ImageGrab

code, installed = Path(__file__).resolve().parents[2], Path(r"C:\Program Files\Jarvis")
if "--installed" not in sys.argv:
    installed = None
sys.path.insert(0, str(installed / "app" if installed else code))
user, failures = ctypes.windll.user32, []


def check(what, good):
    print("  ok   " if good else "  FAIL ", what, flush=True)
    if not good:
        failures.append(what)


def picture(name):
    """Into the log, because that is easier to get at than a file."""
    image = ImageGrab.grab()
    image.save(f"{name}.png")
    small = io.BytesIO()
    image.convert("RGB").save(small, "JPEG", quality=80)
    print(f"PICTURE {name} {base64.b64encode(small.getvalue()).decode()}", flush=True)


def drawn():
    """Something bright inside its window, so the page is there."""
    box = (ctypes.c_long * 4)()
    user.GetWindowRect(ctypes.c_void_p(user.FindWindowW(None, "Jarvis")), box)
    inside = ImageGrab.grab((box[0] + 30, box[1] + 60, box[2] - 30, box[3] - 30)).convert("L")
    return sum(inside.histogram()[120:]) > 1000


def windows():
    titles, text = [], ctypes.create_unicode_buffer(300)
    each = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    user.EnumWindows(each(lambda window, _: user.GetWindowTextW(ctypes.c_void_p(window), text, 300) and user.IsWindowVisible(ctypes.c_void_p(window)) and titles.append(text.value) or True), None)
    return titles


def show(log):
    """Its log, without repeating lines."""
    lines = dict.fromkeys(line for line in log.read_text(encoding="utf-8", errors="replace").splitlines() if line.strip())
    print("\n".join("    " + line[:200] for line in list(lines)[-60:]), flush=True)


def start(pin="", greeted=False):
    work = Path(tempfile.mkdtemp())
    (work / "JarvisGate").mkdir()
    (work / "Jarvis/brain").mkdir(parents=True)
    # the settings file of the first version, to see that an update accepts it
    old = subprocess.run(["git", "show", "e46614b:./config/gate.windows.toml"], cwd=code, capture_output=True, text=True, encoding="utf-8").stdout or (code / "config/gate.windows.toml").read_text(encoding="utf-8")
    (work / "JarvisGate/gate.toml").write_text(old.replace('mode = "locked"', 'mode = "dev"'), encoding="utf-8")
    (work / "Jarvis/brain/brain.toml").write_text('[brain]\nmode = "cloud"\n', encoding="utf-8")
    if pin:
        from jarvis_gate.pin import Pin
        from jarvis_gate.store import Store
        store = Store(work / "JarvisGate/gate.db")
        Pin(store).set(pin)
        store.set("greeted", "2" if greeted else "")
    env = {**os.environ, "LOCALAPPDATA": str(work), "ProgramData": str(work)}
    command = [str(Path(sys.executable).with_name("pythonw.exe")), *(["-I"] if installed else []), "-X", "utf8", "-m", "jarvis_windows", "--demo"]
    return subprocess.Popen(command, cwd=work if installed else code, env=env), command, env, work / "JarvisGate/jarvis.log"


def until(what, seconds):
    end = time.time() + seconds
    while time.time() < end:
        if value := what():
            return value
        time.sleep(0.5)


def answers():
    try:
        urllib.request.urlopen("http://127.0.0.1:8765/api/state")
    except urllib.error.HTTPError as err:
        return json.load(err)
    except OSError:
        return None


print("== first start")
app, command, env, log = start()
reply = until(answers, 60)
check("asks for a first PIN", bool(reply) and reply["setup"] is True)
check("the window opens", until(lambda: "Jarvis" in windows(), 30))
began = time.time()
check("and shows its page", until(drawn, 60))
print(f"         after {time.time() - began:.1f} s")
time.sleep(2)
picture("first")
handle = user.FindWindowW(None, "Jarvis")
user.PostMessageW(ctypes.c_void_p(handle), 0x10, 0, 0)  # the cross
check("the cross hides the window", until(lambda: "Jarvis" not in windows(), 10))
check("and Jarvis keeps running", app.poll() is None)
second = subprocess.Popen(command, cwd=None if installed else code, env=env)  # the Start menu again
second.wait(60)
check("starting it again shows the window", until(lambda: "Jarvis" in windows(), 15) and second.returncode == 0)
show(log)
app.kill()
app.wait()
time.sleep(2)
helpers = subprocess.run(["tasklist", "/FI", "IMAGENAME eq pocket-tts.exe"], capture_output=True, text=True).stdout
check("its helper programs stop with it", "pocket-tts" not in helpers)

print("== with a PIN, everything downloaded")
app, command, env, log = start("correct horse")
check("the window opens and shows its page", until(lambda: "Jarvis" in windows() and drawn(), 60))
time.sleep(4)
picture("getting-ready")
folder = log.parent
from jarvis_brain.gate_client import GateClient  # noqa: E402
from jarvis_gate import config as settings  # noqa: E402
request = urllib.request.Request("http://127.0.0.1:8765/api/login", json.dumps({"pin": "correct horse"}).encode(), {"Content-Type": "application/json"})
with urllib.request.urlopen(request) as answer:
    cookie = answer.headers["Set-Cookie"].split(";")[0]
state = json.load(urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:8765/api/state", headers={"Cookie": cookie})))
check("after updating from the first version he can watch the screens and the webcam", state["eyes"]["screen"] and state["eyes"]["camera"])
os.environ["LOCALAPPDATA"] = str(folder.parent)
mine = settings.load(folder)
actions = {item["action"] for item in GateClient(mine.socket, str(mine.token_file)).call("manifest")}
check("and use the PC", {"pc.open", "pc.look", "pc.click", "pc.type", "pc.folder", "pc.file", "eyes.screen", "eyes.camera", "files.move"} <= actions)
check("the owner's downloads can be read", any(str(p).endswith("Downloads") for p in mine.readable_roots))
report = json.load(urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:8765/api/report", b"{}", {"Cookie": cookie, "Content-Type": "application/json"})))["report"]
check("the report can be copied", "Screens and PC control: on" in report)
print("    report:", report.splitlines()[:8])
check("voice and hearing arrive", until(lambda: (folder / "speech/parakeet-v3/config.json").exists() and (folder / "voice/voice.log").exists(), 420))
print("    files:", [(str(p.relative_to(folder)), p.stat().st_size) for part in ("speech", "voice") for p in (folder / part).rglob("*") if p.is_file()][:20])
time.sleep(12)
picture("ready")
show(log)
check("still running", app.poll() is None)
app.kill()
print("FAILED:" if failures else "ALL GOOD", "; ".join(failures))
sys.exit(len(failures))
