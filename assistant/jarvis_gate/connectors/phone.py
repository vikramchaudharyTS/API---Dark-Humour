"""An Android phone through adb (USB or Wi-Fi debugging, which the owner turns on)."""

from __future__ import annotations

import base64
import re
import shlex
import struct
import subprocess

from jarvis_common.system import NO_WINDOW, WINDOWS

KEYS = {"home": 3, "back": 4, "recents": 187, "enter": 66, "power": 26, "volume_up": 24, "volume_down": 25}


class Phone:
    def __init__(self, serial: str = "", adb: str = "adb"):
        self._base = [adb, *(["-s", serial] if serial else [])]

    def _adb(self, *args: str) -> bytes:
        try:
            done = subprocess.run([*self._base, *args], capture_output=True, timeout=30, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
        except FileNotFoundError:
            raise RuntimeError("adb is not installed (" + ("winget install Google.PlatformTools" if WINDOWS else "brew install android-platform-tools") + ")") from None
        if done.returncode:
            raise RuntimeError((done.stderr or done.stdout).decode(errors="replace")[:500])
        return done.stdout

    def _shell(self, *words: object) -> bytes:
        # adb joins its arguments and hands them to a shell on the phone, so quote every one
        return self._adb("shell", " ".join(shlex.quote(str(w)) for w in words))

    def screenshot(self) -> dict:
        data = self._adb("exec-out", "screencap", "-p")
        if data[:8] != b"\x89PNG\r\n\x1a\n":
            raise RuntimeError("the phone didn't return a picture (is it unlocked and authorised?)")
        width, height = struct.unpack(">II", data[16:24])
        return {"image": base64.b64encode(data).decode(), "media_type": "image/png", "note": f"{width}x{height}"}

    def tap(self, x: int, y: int) -> str:
        self._shell("input", "tap", x, y)
        return "OK"

    def swipe(self, x1: int, y1: int, x2: int, y2: int) -> str:
        self._shell("input", "swipe", x1, y1, x2, y2, 300)
        return "OK"

    def type(self, text: str) -> str:
        if not re.fullmatch(r"[\x20-\x7e]+", text):
            raise ValueError("adb can only type plain ASCII on one line")
        self._shell("input", "text", text.replace(" ", "%s"))
        return "OK"

    def key(self, key: str) -> str:
        self._shell("input", "keyevent", KEYS[key])
        return "OK"

    def open_app(self, package: str) -> str:
        if not re.fullmatch(r"[A-Za-z][\w]*(\.[A-Za-z][\w]*)+", package):
            raise ValueError("not a package name")
        self._shell("monkey", "-p", package, "-c", "android.intent.category.LAUNCHER", 1)
        return f"opened {package}"
