"""Small Windows things: start at login, one copy at a time, stay awake, locked screen, windows, sound devices."""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import threading
from pathlib import Path

RUN_KEY, NAME = r"Software\Microsoft\Windows\CurrentVersion\Run", "Jarvis"


def message(text: str) -> None:
    ctypes.windll.user32.MessageBoxW(None, text, "Jarvis", 0x40010)


def first_copy(when_started_again) -> bool:
    """False if Jarvis is already running. That one is then asked to show its window."""
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.restype = kernel.CreateEventW.restype = ctypes.c_void_p
    kernel.WaitForSingleObject.argtypes, kernel.SetEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint32], [ctypes.c_void_p]
    first_copy.handle = kernel.CreateMutexW(None, False, "Local\\JarvisDesktop")
    first = ctypes.get_last_error() != 183
    knock = kernel.CreateEventW(None, False, False, "Local\\JarvisShow")

    def wait():
        while kernel.WaitForSingleObject(knock, 0xFFFFFFFF) == 0:
            when_started_again()
    if first:
        threading.Thread(target=wait, daemon=True, name="door").start()
    else:
        ctypes.windll.user32.AllowSetForegroundWindow(-1)
        kernel.SetEvent(knock)
    return first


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


def open_panel(url: str, profile: Path) -> None:
    """The fallback for the window: Edge without tabs, and with a profile of its own, so without your extensions."""
    for folder in ("ProgramFiles(x86)", "ProgramFiles"):
        edge = Path(os.environ.get(folder, "C:\\"), "Microsoft", "Edge", "Application", "msedge.exe")
        if edge.exists():
            subprocess.Popen([str(edge), f"--app={url}", f"--user-data-dir={profile}", "--no-first-run", "--disable-extensions"])
            return
    os.startfile(url)


def to_front(handle: int) -> None:
    """Windows only lets the program in front do this, unless it looks like a key was pressed."""
    user, handle = ctypes.windll.user32, ctypes.c_void_p(handle)
    user.keybd_event(0x12, 0, 0, 0)
    user.SetForegroundWindow(handle)
    user.keybd_event(0x12, 0, 2, 0)


def free_space() -> tuple[int, int, int, int]:
    """Left, top, width and height of the screen without the taskbar, in the units that windows are measured in."""
    area = (ctypes.c_long * 4)()
    ctypes.windll.user32.SetProcessDPIAware()
    ctypes.windll.user32.SystemParametersInfoW(0x30, 0, area, 0)
    scale = ctypes.windll.user32.GetDpiForSystem() / 96
    return tuple(int(value / scale) for value in (area[0], area[1], area[2] - area[0], area[3] - area[1]))


def default_devices() -> tuple[str, str]:
    """Which speakers and microphone Windows uses right now, to follow when you plug in a headset."""
    found = ["", ""]

    def look():  # in a thread of its own, because the sound library may have set this one up differently
        sys.coinit_flags = 0  # comtypes reads this while it loads
        import comtypes
        from comtypes import COMMETHOD, GUID, HRESULT, IUnknown

        class Device(IUnknown):
            _iid_ = GUID("{D666063F-1587-4E43-81F1-B948E807363F}")
            _methods_ = [COMMETHOD([], HRESULT, "Activate"), COMMETHOD([], HRESULT, "OpenPropertyStore"),
                         COMMETHOD([], HRESULT, "GetId", (["out"], ctypes.POINTER(ctypes.c_wchar_p), "id"))]

        class Devices(IUnknown):
            _iid_ = GUID("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
            _methods_ = [COMMETHOD([], HRESULT, "EnumAudioEndpoints"),
                         COMMETHOD([], HRESULT, "GetDefaultAudioEndpoint", (["in"], ctypes.c_int, "flow"), (["in"], ctypes.c_int, "role"), (["out"], ctypes.POINTER(ctypes.POINTER(Device)), "device"))]

        comtypes.CoInitializeEx(0)
        try:
            devices = comtypes.CoCreateInstance(GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}"), Devices)
            for flow in (0, 1):
                try:
                    found[flow] = devices.GetDefaultAudioEndpoint(flow, 0).GetId()
                except (OSError, comtypes.COMError):  # none at all
                    pass
            del devices
        finally:
            comtypes.CoUninitialize()
    if os.name == "nt":
        thread = threading.Thread(target=look, name="devices")
        thread.start()
        thread.join(5)
    return found[0], found[1]
