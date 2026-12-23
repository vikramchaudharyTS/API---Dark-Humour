"""Small differences between Windows and the rest."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

WINDOWS = os.name == "nt"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # or every helper program flashes a black window


def windows_folder(variable: str, fallback: str) -> Path:
    return Path(os.environ.get(variable) or fallback)


def brain_home() -> Path:
    """Where the Windows installer puts the AI's own folder."""
    return windows_folder("ProgramData", r"C:\ProgramData") / "Jarvis" / "brain"


def end_with_me(process: subprocess.Popen) -> None:
    """Windows: the helper program stops when Jarvis stops, even if Jarvis crashes."""
    if not WINDOWS:
        return
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.restype = wintypes.HANDLE
    kernel.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    if not hasattr(end_with_me, "job"):
        limits = (ctypes.c_byte * 144)()  # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
        ctypes.c_uint32.from_buffer(limits, 16).value = 0x2000  # KILL_ON_JOB_CLOSE
        end_with_me.job = kernel.CreateJobObjectW(None, None)
        if not kernel.SetInformationJobObject(end_with_me.job, 9, limits, len(limits)):
            raise ctypes.WinError(ctypes.get_last_error())
    kernel.AssignProcessToJobObject(end_with_me.job, int(process._handle))
