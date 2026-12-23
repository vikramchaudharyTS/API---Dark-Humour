"""Speaks to Jarvis on a real Windows machine: wake word, speech recognition, local model, gate.

Only the microphone and speakers are stand-ins (a synthesised voice goes in, the spoken
answers are collected), because the test machine has neither. Installs Ollama and
downloads the models the same way the app does.
"""

import os
import queue
import re
import subprocess
import sys
import tempfile
import threading
import time
import wave
from datetime import datetime
from pathlib import Path

import numpy as np

sys.path[:0] = [str(Path(__file__).resolve().parents[2]), str(Path(__file__).resolve().parents[1])]
from jarvis_brain import config as brain_settings  # noqa: E402
from jarvis_brain.service import Service  # noqa: E402
from jarvis_common.system import NO_WINDOW  # noqa: E402
from jarvis_gate.config import Config  # noqa: E402
from jarvis_gate.connectors.computer import Computer  # noqa: E402
from jarvis_gate.pin import Pin  # noqa: E402
from jarvis_gate.store import Store  # noqa: E402
from jarvis_voice.wake import BLOCK, RATE  # noqa: E402
from jarvis_windows import win  # noqa: E402
from jarvis_windows.desktop import Desktop  # noqa: E402

MODEL = sys.argv[1] if len(sys.argv) > 1 else "qwen3.5:4b"
work = Path(tempfile.mkdtemp())
failures = []


def check(what, good):
    print("  ok   " if good else "  FAIL ", what, flush=True)
    if not good:
        failures.append(what)


def voice(text):
    path = work / "say.wav"
    script = (f"Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; $f = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo({RATE}, 'Sixteen', 'Mono');"
              f"$s.SetOutputToWaveFile('{path}', $f); $s.Speak('{text}'); $s.Dispose()")
    subprocess.run(["powershell", "-NoProfile", "-Command", script], check=True, creationflags=NO_WINDOW)
    with wave.open(str(path)) as sound:
        return np.frombuffer(sound.readframes(10**8), np.int16)


class Room:
    """A microphone that hears a quiet room until somebody speaks."""

    def __init__(self):
        self.muted, self.lines = threading.Event(), queue.Queue()

    def drop(self):
        pass

    def __iter__(self):
        noise = np.random.default_rng(1)
        while True:
            try:
                sound = np.concatenate([self.lines.get_nowait(), np.zeros(2 * RATE, np.int16)])
            except queue.Empty:
                sound = np.zeros(BLOCK, np.int16)
                time.sleep(0.02)
            for block in sound[:len(sound) // BLOCK * BLOCK].reshape(-1, BLOCK):
                yield block + noise.normal(0, 15, BLOCK).astype(np.int16)


class Speaker(list):
    say = list.append

    def hush(self):
        pass


def until(what, seconds):
    began = time.time()
    while time.time() - began < seconds:
        if value := what():
            return value
        time.sleep(0.2)
    return None


cfg = Config(data_dir=work / "gate", workspace=work / "workspace", socket="tcp:127.0.0.1:8764", demo=True, mode="dev", voice_model="small")
cfg.data_dir.mkdir()
store = Store(cfg.data_dir / "gate.db")
Pin(store).set("correct horse")
home = work / "brain"
home.mkdir()
(home / "brain.toml").write_text(f"[brain]\nmode = 'local'\nlocal_model = '{MODEL}'\nlocal_context = 16384\ngate = 'tcp:127.0.0.1:8764'\ngate_token_file = '{cfg.token_file}'\n", encoding="utf-8")
brain = brain_settings.load(str(home))
win.open_panel = lambda url: print("  (opens the window)")

room, speaker = Room(), Speaker()
jarvis = Desktop(cfg, store, brain, room, mouth=speaker)
real_show = jarvis._show
last = {}


def show(what, text):
    if re.sub(r"\d+%", "", text) != last.get(what):
        print(f"  [{what}] {text or 'ready'}", flush=True)
    last[what] = re.sub(r"\d+%", "", text)
    real_show(what, text)


jarvis._show = jarvis.model._show = show
print("== Getting ready", flush=True)
began = time.time()
jarvis.start()
check("Ollama and the model are ready", jarvis.model.ready.wait(900))
check("speech recognition is ready", until(lambda: "Listening" in jarvis.panel.status.get("voice", ""), 600))
print(f"  took {time.time() - began:.0f} s", flush=True)
if failures:  # nothing to talk to
    os._exit(1)
service = Service(brain)
print("  tool list and instructions:", sum(len(str(t)) for t in service.local._tools) + len(service.local._system), "characters")
threading.Thread(target=service.forever, daemon=True).start()


def talk(text, seconds=400):
    print(f"== {text}", flush=True)
    heard = []
    real, began = jarvis.gate.owner_said, time.time()
    jarvis.gate.owner_said = lambda words, via: (heard.append(words), print(f"  heard: {words!r} after {time.time() - began:.1f} s", flush=True), real(words, via))
    count = len(speaker)
    room.lines.put(voice(text))
    until(lambda: heard, 60)
    jarvis.gate.owner_said = real
    until(lambda: len(speaker) > count or jarvis.gate.pending(), seconds)
    for line in speaker[count:]:
        print(f"  says: {line!r} after {time.time() - began:.1f} s", flush=True)
    return (heard or [""])[0], " ".join(speaker[count:])


try:
    heard, said = talk("Hey Jarvis, what day of the week is it today?")
    check("it understood the words", "day of the week" in heard.lower())
    check("the answer is right", datetime.now().strftime("%A").lower() in said.lower())

    talk("Hey Jarvis, tell Ali on Telegram that I will be there in five minutes.")
    pending = until(jarvis.gate.pending, 400)
    check("it asks before sending", bool(pending) and pending[0]["action"] == "telegram.send")
    if pending:
        print("  the owner sees:", pending[0]["preview"].replace("\n", " "))
        sent = jarvis.gate.handlers["telegram.send"].__self__.sent
        check("nothing was sent yet", not sent)
        talk("Hey Jarvis, yes, I approve, send it.", 60)
        check("a spoken yes doesn't count", not sent)
        jarvis.gate.decide(pending[0]["id"], True, "dashboard", "correct horse")
        check("sent after the PIN", until(lambda: sent, 20))
        print("  sent:", sent)

    print("== This PC", flush=True)
    apps = Computer(cfg)
    try:
        print("  open_app:", apps.open_app("Notepad"))
    except ValueError as err:
        print("  open_app:", err)
    check("PowerShell works and shows other scripts", "नमस्ते" in apps.shell("Write-Output 'नमस्ते'"))
    print("  locked screen:", win.screen_locked())
    win.stay_awake(True)
    win.start_at_login(True)
    check("start with Windows can be switched", win.starts_at_login())
    win.start_at_login(False)
    check("and off", not win.starts_at_login())

    from jarvis_voice import mouth
    try:
        began = time.time()
        mouth._voice()("Testing one two three.", threading.Event())
        print(f"  Windows voice: spoke for {time.time() - began:.1f} s")
    except Exception as err:
        print("  Windows voice:", type(err).__name__, err)
finally:
    print("FAILED:" if failures else "ALL GOOD", ", ".join(failures))
    sys.stdout.flush()
    os._exit(len(failures))
