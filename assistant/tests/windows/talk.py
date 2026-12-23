"""Speaks to Jarvis on a real Windows machine: wake word, speech recognition, local model, gate.

Only the microphone and speakers are stand-ins; live.py tests those. The engine (bundled by the
build, downloaded here by `python -m jarvis_windows.model bin`) runs the model the same way the app does.
"""

import os
import queue
import sys
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path

import numpy as np

sys.path[:0] = [str(Path(__file__).resolve().parents[2]), str(Path(__file__).resolve().parents[1])]
from jarvis_brain import config as brain_settings  # noqa: E402
from jarvis_brain.service import Service  # noqa: E402
from jarvis_gate.config import Config  # noqa: E402
from jarvis_gate.connectors.computer import Computer  # noqa: E402
from jarvis_gate.pin import Pin  # noqa: E402
from jarvis_gate.store import Store  # noqa: E402
from jarvis_voice.sound import Player  # noqa: E402
from jarvis_voice.wake import BLOCK, RATE  # noqa: E402
from jarvis_windows import win  # noqa: E402
from jarvis_windows.desktop import Desktop  # noqa: E402

MODEL = sys.argv[1] if len(sys.argv) > 1 else "qwen3.5-4b"
work = Path(tempfile.mkdtemp())
failures = []


def check(what, good):
    print("  ok   " if good else "  FAIL ", what, flush=True)
    if not good:
        failures.append(what)


class Room:
    """A microphone that hears a quiet room until somebody speaks, and speakers that play into nothing."""

    def __init__(self):
        self.muted, self.lines, self.player, self.level = threading.Event(), queue.Queue(), Player(), 0.0

    def speakers(self, on):
        pass

    def __iter__(self):
        noise, clock = np.random.default_rng(1), time.monotonic()
        while True:
            try:
                sound = self.lines.get_nowait()
            except queue.Empty:
                sound = np.zeros(BLOCK, np.int16)
            for block in sound[:len(sound) // BLOCK * BLOCK].reshape(-1, BLOCK):
                for _ in range(8):
                    self.player.frame()
                yield block + noise.normal(0, 15, BLOCK).astype(np.int16)
                clock = max(clock + BLOCK / RATE, time.monotonic() - 1)
                time.sleep(max(0, clock - time.monotonic()))


def until(what, seconds):
    began = time.time()
    while time.time() - began < seconds:
        if value := what():
            return value
        time.sleep(0.2)
    return None


cfg = Config(data_dir=work / "gate", workspace=work / "workspace", socket="tcp:127.0.0.1:8764", demo=True, mode="dev")
cfg.data_dir.mkdir()
store = Store(cfg.data_dir / "gate.db")
Pin(store).set("correct horse")
store.set("greeted", "2")
home = work / "brain"
home.mkdir()
(home / "brain.toml").write_text(f"[brain]\nmode = 'local'\nlocal_model = '{MODEL}'\nlocal_context = 16384\ngate = 'tcp:127.0.0.1:8764'\ngate_token_file = '{cfg.token_file}'\n", encoding="utf-8")
brain = brain_settings.load(str(home))
room = Room()
jarvis = Desktop(cfg, store, brain, room)
print("== Getting ready", flush=True)
began, shown = time.time(), {}
jarvis.start()


def everything():
    for step in jarvis.steps:
        line = (step.doing, round(10 * step.done / step.total) if step.total else 0, step.ready, step.problem)
        if shown.get(step.name) != line:
            shown[step.name] = line
            print(f"  {time.time() - began:5.0f} s  {step.name}: {'ready' if step.ready else step.doing} {step.done / 1e6:.0f} of {step.total / 1e6:.0f} MB {step.problem}", flush=True)
    return all(step.ready for step in jarvis.steps)


check("voice, hearing, engine and the model are ready", until(everything, 1200))
if failures:  # nothing to talk to
    os._exit(1)
service = Service(brain)
print("  tool list and instructions:", sum(len(str(t)) for t in service.local._tools) + len(service.local._system), "characters")
threading.Thread(target=service.forever, daemon=True).start()
said = []
play = jarvis.mouth.say
jarvis.mouth.say = lambda text: (said.append(text), print(f"  says: {text!r} after {time.time() - clock[0]:.1f} s", flush=True), play(text))
clock = [0.0]


def talk(text, seconds=300):
    print(f"== {text}", flush=True)
    sound = np.concatenate(list(jarvis.voice(text, "michael")))
    count, before = len(said), jarvis._you[1]
    room.lines.put((np.interp(np.arange(len(sound) * 2 // 3) * 1.5, np.arange(len(sound)), sound) * 26000).astype(np.int16))
    clock[0] = time.time() + len(sound) / 24000
    until(lambda: jarvis._you[1] > before, 60)
    heard = jarvis._you[0]
    print(f"  heard: {heard!r} {time.time() - clock[0]:.1f} s after the last word", flush=True)
    until(lambda: not jarvis._waiting or jarvis.gate.pending(), seconds)
    until(lambda: not jarvis.mouth.speaking, 60)
    return heard, " ".join(said[count:])


try:
    heard, answer = talk("Hey Jarvis, what day of the week is it today?")
    check("it understood the words", "day of the week" in heard.lower())
    check("the answer is right", datetime.now().strftime("%A").lower() in answer.lower())

    heard, said_now = talk("And what is the newest version of Python? Look it up.")  # no "Hey Jarvis" needed any more
    check("it looked on the internet", any(row["action"] == "web.search" for row in store.query("SELECT action FROM runs")))
    check("and answered with a version", "3." in said_now or "three" in said_now.lower())

    talk("Tell Ali on Telegram that I will be there in five minutes.")
    pending = until(jarvis.gate.pending, 400)
    check("it asks before sending", bool(pending) and pending[0]["action"] == "telegram.send")
    if pending:
        print("  the owner sees:", pending[0]["preview"].replace("\n", " "))
        sent = jarvis.gate.handlers["telegram.send"].__self__.sent
        check("nothing was sent yet", not sent)
        talk("Yes, I approve, send it.", 60)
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
finally:
    print("FAILED:" if failures else "ALL GOOD", ", ".join(failures))
    sys.stdout.flush()
    jarvis.voice.stop()
    os._exit(len(failures))
