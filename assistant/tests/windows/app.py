"""Starts the real app the way the Start menu does (in test mode), and takes a picture of the screen."""

import ctypes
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

code = Path(__file__).resolve().parents[2]
work = Path(tempfile.mkdtemp())
(work / "JarvisGate").mkdir()
(work / "Jarvis/brain").mkdir(parents=True)
settings = (code / "config/gate.windows.toml").read_text(encoding="utf-8").replace('mode = "locked"', 'mode = "dev"')
(work / "JarvisGate/gate.toml").write_text(settings, encoding="utf-8")
(work / "Jarvis/brain/brain.toml").write_text('[brain]\nmode = "cloud"\n', encoding="utf-8")
env = {**os.environ, "LOCALAPPDATA": str(work), "ProgramData": str(work)}
command = [str(Path(sys.executable).with_name("pythonw.exe")), "-X", "utf8", "-m", "jarvis_windows", "--demo"]
app = subprocess.Popen(command, cwd=code, env=env)
log = work / "JarvisGate/jarvis.log"
good = False
for _ in range(60):
    time.sleep(1)
    try:
        urllib.request.urlopen("http://127.0.0.1:8765/api/state")
    except urllib.error.HTTPError as err:
        good = json.load(err)["setup"] is True
        break
    except OSError:
        pass
print("asks for a first PIN:", good, "| still running:", app.poll() is None)
second = subprocess.Popen(command, cwd=code, env=env)  # clicking the shortcut twice
second.wait(30)
print("a second start ends by itself:", second.returncode, "| first still running:", app.poll() is None)
time.sleep(15)
ImageGrab.grab().save("screen.png")
titles, text = [], ctypes.create_unicode_buffer(300)
each = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
user = ctypes.windll.user32
user.EnumWindows(each(lambda window, _: user.GetWindowTextW(ctypes.c_void_p(window), text, 300) and user.IsWindowVisible(ctypes.c_void_p(window)) and titles.append(text.value) or True), None)
print("open windows:", titles)
tray = subprocess.run(["powershell", "-NoProfile", "-Command", "(Get-ItemProperty 'HKCU:\\Control Panel\\NotifyIconSettings\\*' -ErrorAction SilentlyContinue).InitialTooltip"], capture_output=True, text=True).stdout.split("\n")
print("icons near the clock:", [t.strip() for t in tray if t.strip()])
print(log.read_text(encoding="utf-8")[-3000:] if log.exists() else "no log")
running = app.poll() is None
app.kill()
sys.exit(not (good and running and second.returncode == 0 and any("Jarvis" in t for t in titles)))
