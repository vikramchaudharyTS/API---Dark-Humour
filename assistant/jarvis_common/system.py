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
