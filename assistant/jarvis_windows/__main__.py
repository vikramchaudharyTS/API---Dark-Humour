"""pythonw -m jarvis_windows [--background] [--demo]"""

from __future__ import annotations

import argparse
import shutil
import sys
from dataclasses import replace
from pathlib import Path

from jarvis_brain import config as brain_settings
from jarvis_common.system import brain_home
from jarvis_gate import config as settings
from jarvis_gate.store import Store

from . import win


def prepare() -> settings.Config:
    folder = settings.default_data_dir()
    folder.mkdir(parents=True, exist_ok=True)
    if not (folder / "gate.toml").exists():
        shutil.copy(Path(__file__).parent.parent / "config/gate.windows.toml", folder / "gate.toml")
        win.start_at_login(True)
    if sys.stdout is None:
        log = folder / "jarvis.log"
        sys.stdout = sys.stderr = open(log, "w" if log.exists() and log.stat().st_size > 2_000_000 else "a", encoding="utf-8", buffering=1)
    return settings.load(folder)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--background", action="store_true", help="don't open the window")
    parser.add_argument("--demo", action="store_true", help="pretend Telegram and YouTube accounts")
    args = parser.parse_args()
    cfg = prepare()
    running = []
    if not win.first_copy(lambda: running and running[0].open()):
        return
    if args.demo:
        cfg = replace(cfg, demo=True)
    if cfg.mode == "locked" and (problems := settings.lock_problems(cfg)):
        raise SystemExit("I'm not starting, because the lock would not hold:\n\n- " + "\n- ".join(problems))

    from .desktop import Desktop
    from .icon import Icon
    from .window import Window

    desktop = Desktop(cfg, Store(cfg.data_dir / "gate.db"), brain_settings.load(str(brain_home())))
    desktop.icon, desktop.window = Icon(desktop), Window(desktop, cfg.code_dir.parent / "jarvis.ico")
    running.append(desktop)
    desktop.icon.start()
    desktop.start()
    desktop.window.run(show=not args.background or not desktop.gate.pin.is_set())
    desktop.icon.stop()


if __name__ == "__main__":
    try:
        main()
    except SystemExit as err:
        if err.code and not isinstance(err.code, int):
            print(err.code)
            win.message(str(err.code))
        raise
    except Exception as err:
        import traceback

        traceback.print_exc()
        win.message(f"Jarvis stopped: {err}\n\nDetails are in {settings.default_data_dir() / 'jarvis.log'}")
        raise
