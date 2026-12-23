"""Small Windows things: start at login, one copy at a time, stay awake, locked screen, windows and sounds."""

from __future__ import annotations

import ctypes
import math
import os
import struct
import subprocess
import sys
import wave
from pathlib import Path

RUN_KEY, NAME = r"Software\Microsoft\Windows\CurrentVersion\Run", "Jarvis"


def message(text: str) -> None:
    ctypes.windll.user32.MessageBoxW(None, text, "Jarvis", 0x40010)


def first_copy() -> bool:
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    first_copy.handle = kernel.CreateMutexW(None, False, "Local\\JarvisDesktop")
    return ctypes.get_last_error() != 183


def starts_at_login() -> bool:
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            return bool(winreg.QueryValueEx(key, NAME)[0])
    except OSError:
        return False


def start_at_login(on: bool) -> None:
    import winreg

    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
        if on:
            program = Path(sys.executable).with_name("pythonw.exe")
            winreg.SetValueEx(key, NAME, 0, winreg.REG_SZ, f'"{program}" -I -X utf8 -m jarvis_windows --background')
        else:
            try:
                winreg.DeleteValue(key, NAME)
            except OSError:
                pass


def screen_locked() -> bool:
    user = ctypes.windll.user32
    desktop = user.OpenInputDesktop(0, False, 0x0100)
    if desktop:
        user.CloseDesktop(desktop)
    return not desktop


def stay_awake(on: bool) -> None:
    """While plugged in, don't fall asleep on its own. The screen may still turn off. Lasts as long as the calling thread."""
    class Power(ctypes.Structure):
        _fields_ = [("plugged_in", ctypes.c_ubyte), ("rest", ctypes.c_ubyte * 11)]
    power = Power()
    ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(power))
    ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | (0x1 if on and power.plugged_in == 1 else 0))


def open_panel(url: str) -> None:
    """In Edge's app mode it looks like a program instead of a browser tab."""
    for folder in ("ProgramFiles(x86)", "ProgramFiles"):
        edge = Path(os.environ.get(folder, "C:\\"), "Microsoft", "Edge", "Application", "msedge.exe")
        if edge.exists():
            subprocess.Popen([str(edge), f"--app={url}"])
            return
    os.startfile(url)


class Chimes:
    def __init__(self, folder: Path):
        self._folder = folder
        for name, tones in {"listening": (660, 990), "done": (660,), "nothing": (440, 330)}.items():
            frames = b"".join(struct.pack("<h", int(6000 * math.sin(2 * math.pi * tone * i / 22050) * min(1, i / 200, (1800 - i) / 400)))
                              for tone in tones for i in range(1800))
            with wave.open(str(folder / f"{name}.wav"), "wb") as out:
                out.setparams((1, 2, 22050, 0, "NONE", ""))
                out.writeframes(frames)

    def play(self, name: str) -> None:
        import winsound

        try:
            winsound.PlaySound(str(self._folder / f"{name}.wav"), winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
        except RuntimeError:  # no speakers
            pass
