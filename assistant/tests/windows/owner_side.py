"""Runs the installed gate as an ordinary user, in locked mode, for check_lock.ps1."""

import threading
import time
from pathlib import Path

from jarvis_gate import config as settings
from jarvis_gate.app import start
from jarvis_gate.pin import Pin
from jarvis_gate.store import Store
from jarvis_windows.__main__ import prepare

cfg = prepare()
cfg.demo = True
print("MODE", cfg.mode, "DATA", cfg.data_dir)
began = time.time()
print("PROBLEMS", settings.lock_problems(cfg), f"checked in {time.time() - began:.1f} s")
store = Store(cfg.data_dir / "gate.db")
Pin(store).set("correct horse")
start(cfg, store)
Path(r"C:\JarvisCheck\ready").touch()
threading.Event().wait(900)
