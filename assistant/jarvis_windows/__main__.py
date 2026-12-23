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


# What older versions put in gate.toml, and what it is now. Installing over an old version keeps that file, so
# without this the screen and the webcam would stay switched off forever. Lines you changed yourself don't match.
OLD_SETTINGS = (
    ("[screen]                          # mouse, keyboard and screenshots on this computer\nenabled = false\n",
     "[screen]                          # let Jarvis watch your screens live, and use the mouse and keyboard\nenabled = true\n"),
    ('readable_folders = ["~/Videos"]   # Jarvis can read here, never write\n',
     'readable_folders = ["~/Videos", "~/Downloads", "~/Desktop", "~/Pictures"]   # Jarvis can read here, never write\n'),
    ('readable_folders = ["~/Videos", "~/Downloads"]   # Jarvis can read here, never write\n',
     'readable_folders = ["~/Videos", "~/Downloads", "~/Desktop", "~/Pictures"]   # Jarvis can read here, never write\n'),
    ("use the mouse and keyboard (he asks first)\n", "use the mouse and keyboard\n"), ("through the webcam live (he asks first)\n", "through the webcam live\n"),
)
CAMERA = "\n[camera]                          # let Jarvis watch through the webcam live\nenabled = true\n"


def upgraded(text: str) -> str:
    for old, new in OLD_SETTINGS:
        text = text.replace(old, new)
    return text if any(line.strip().startswith("[camera]") for line in text.splitlines()) else text.rstrip("\n") + "\n" + CAMERA


def prepare() -> settings.Config:
    folder = settings.default_data_dir()
    folder.mkdir(parents=True, exist_ok=True)
    if not (folder / "gate.toml").exists():
        shutil.copy(Path(__file__).parent.parent / "config/gate.windows.toml", folder / "gate.toml")
        win.start_at_login(True)
    toml = folder / "gate.toml"
    before = toml.read_text(encoding="utf-8-sig")
    if (after := upgraded(before)) != before:
        toml.write_text(after, encoding="utf-8")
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
