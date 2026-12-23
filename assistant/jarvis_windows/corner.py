"""The orb in the top right corner of whatever Jarvis is watching, so you always see that he is, and where.

It floats above everything, clicks go straight through it, and it isn't in the pictures he sees himself.
"""

from __future__ import annotations

import ctypes
import math
import threading
import time
import traceback
from functools import lru_cache

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

from jarvis_common.system import WINDOWS
from jarvis_gate.eyes import monitors, real_pixels

LABELS = {"primary": "Watching", "secondary": "Watching", "camera": "Webcam on"}
STEPS, SPEED = 30, 1 / 15  # pictures in one breath, and seconds between them


@lru_cache(maxsize=4 * STEPS)
def orb(label: str, step: int, lively: bool, scale: float = 1.0) -> Image.Image:
    """One moment of the breathing orb, with a small label to its left."""
    size, big = round(64 * scale), 4
    breath = 0.5 + 0.5 * math.sin(2 * math.pi * step / STEPS)
    side = size * big
    light = Image.new("L", (side, side), 0)
    draw, middle, radius = ImageDraw.Draw(light), side / 2, side * (0.235 + (0.035 if lively else 0.015) * breath)
    draw.ellipse([middle - radius, middle - radius, middle + radius, middle + radius], outline=255, width=round(side * 0.045))
    draw.ellipse([middle - radius * .42, middle - radius * .42, middle + radius * .42, middle + radius * .42], fill=255)
    haze = light.filter(ImageFilter.GaussianBlur(side * 0.07)).point(lambda v: min(255, round(v * (1.5 + 1.1 * breath))))
    alpha = ImageChops.lighter(light, haze).resize((size, size), Image.LANCZOS)
    dark = Image.new("L", (side, side), 0)
    ImageDraw.Draw(dark).ellipse([side * .16, side * .16, side * .84, side * .84], fill=150)
    dark = dark.filter(ImageFilter.GaussianBlur(side * 0.05)).resize((size, size), Image.LANCZOS)

    try:
        font = ImageFont.truetype("segoeui.ttf" if WINDOWS else "DejaVuSans.ttf", round(13 * scale))
    except OSError:
        font = ImageFont.load_default(round(13 * scale))
    wide = round(font.getlength(label))
    pad, high = round(11 * scale), round(26 * scale)
    pill = wide + 2 * pad
    image = Image.new("RGBA", (pill + size, size), (0, 0, 0, 0))
    plate = Image.new("L", (pill * big, high * big), 0)
    ImageDraw.Draw(plate).rounded_rectangle([0, 0, pill * big - 1, high * big - 1], high * big / 2, fill=200)
    image.paste((14, 13, 13), (0, (size - high) // 2), plate.resize((pill, high), Image.LANCZOS))
    ImageDraw.Draw(image).text((pad, size / 2), label, font=font, fill=(244, 240, 236, 255), anchor="lm")
    ball = Image.new("RGBA", (size, size), (14, 13, 13, 0))
    ball.putalpha(dark)
    glow = Image.new("RGBA", (size, size), (255, 138, 60, 0))
    glow.putalpha(alpha)
    ball.alpha_composite(glow)
    image.alpha_composite(ball, (pill, 0))
    return image


def place(source: str, screens: list[dict], size: tuple[int, int], scale: float) -> tuple[int, int]:
    """Top right on the watched screen, just below where windows have their close button. The webcam shows on the main screen."""
    screen = next((s for s in screens if s["primary"] != (source == "secondary")), screens[0])
    left, top, right, bottom = screen["work"]
    return right - size[0] - round(10 * scale), top + round(40 * scale)


class Corner:
    """watching(): "primary", "secondary", "camera" or "". lively(): he is listening, thinking or talking."""

    def __init__(self, watching, lively=lambda: False):
        self._watching, self._lively = watching, lively
        self.shown = ""

    def start(self) -> None:
        if WINDOWS:
            threading.Thread(target=self._run, daemon=True, name="corner").start()

    def _run(self) -> None:
        while True:
            try:
                while not self._watching():
                    time.sleep(0.2)
                self._float()
            except Exception:
                traceback.print_exc()
                time.sleep(10)
            finally:
                self.shown = ""

    def _float(self) -> None:
        pointer = ctypes.c_void_p
        user, gdi = ctypes.WinDLL("user32", use_last_error=True), ctypes.WinDLL("gdi32", use_last_error=True)
        for library, name, result, given in (
                (user, "CreateWindowExW", pointer, [ctypes.c_uint32, ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint32, *[ctypes.c_int] * 4, *[pointer] * 4]),
                (user, "GetDC", pointer, [pointer]), (user, "ReleaseDC", ctypes.c_int, [pointer] * 2), (user, "DestroyWindow", ctypes.c_int, [pointer]),
                (user, "ShowWindow", ctypes.c_int, [pointer, ctypes.c_int]), (user, "SetWindowDisplayAffinity", ctypes.c_int, [pointer, ctypes.c_uint32]),
                (user, "SetWindowPos", ctypes.c_int, [pointer, pointer, *[ctypes.c_int] * 4, ctypes.c_uint32]),
                (user, "PeekMessageW", ctypes.c_int, [pointer, pointer, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32]), (user, "DispatchMessageW", pointer, [pointer]),
                (user, "UpdateLayeredWindow", ctypes.c_int, [pointer, pointer, pointer, pointer, pointer, pointer, ctypes.c_uint32, pointer, ctypes.c_uint32]),
                (gdi, "CreateCompatibleDC", pointer, [pointer]), (gdi, "DeleteDC", ctypes.c_int, [pointer]), (gdi, "DeleteObject", ctypes.c_int, [pointer]),
                (gdi, "SelectObject", pointer, [pointer] * 2), (gdi, "CreateDIBSection", pointer, [pointer, pointer, ctypes.c_uint32, pointer, pointer, ctypes.c_uint32])):
            function = getattr(library, name)
            function.restype, function.argtypes = result, given
        real_pixels()
        # layered, clicks go through, always on top, not in Alt+Tab, never takes the keyboard
        window = user.CreateWindowExW(0x80000 | 0x20 | 0x8 | 0x80 | 0x8000000, "Static", "Jarvis is watching", 0x80000000, 0, 0, 1, 1, None, None, None, None)
        if not window:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            user.SetWindowDisplayAffinity(window, 0x11)  # not in screenshots, so it never covers what he looks at
            message, step, checked, screens, source = ctypes.create_string_buffer(64), 0, 0.0, [], ""
            while True:
                now = self._watching()
                if not now:
                    return
                if now != source or time.monotonic() - checked > 2:  # screens come and go
                    source, checked, screens = now, time.monotonic(), monitors()
                    user.SetWindowPos(window, pointer(-1), 0, 0, 0, 0, 0x1 | 0x2 | 0x10)  # above windows that also want to be on top
                    scale = user.GetDpiForSystem() / 96
                if screens:
                    image = orb(LABELS[source], step % STEPS, self._lively(), scale)
                    self._paint(user, gdi, window, image, place(source, screens, image.size, scale))
                    if self.shown != source:
                        user.ShowWindow(window, 4)  # without taking the focus
                        self.shown = source
                while user.PeekMessageW(message, None, 0, 0, 1):
                    user.DispatchMessageW(message)
                step += 1
                time.sleep(SPEED)
        finally:
            user.DestroyWindow(window)

    @staticmethod
    def _paint(user, gdi, window, image, at) -> None:
        pixels = np.asarray(image, np.uint16)
        alpha = pixels[..., 3:]
        colours = (pixels[..., 2::-1] * alpha // 255).astype(np.uint8)  # Windows wants blue first, already mixed with the transparency
        data = np.concatenate([colours, alpha.astype(np.uint8)], 2).tobytes()
        width, height = image.size
        header = (ctypes.c_int32 * 10)(40, width, -height, 1 | 32 << 16)
        bits, screen = ctypes.c_void_p(), user.GetDC(None)
        memory = gdi.CreateCompatibleDC(screen)
        bitmap = gdi.CreateDIBSection(memory, header, 0, ctypes.byref(bits), None, 0)
        try:
            if not bitmap:
                raise ctypes.WinError(ctypes.get_last_error())
            ctypes.memmove(bits, data, len(data))
            before = gdi.SelectObject(memory, bitmap)
            done = user.UpdateLayeredWindow(window, screen, (ctypes.c_int32 * 2)(*at), (ctypes.c_int32 * 2)(width, height), memory, (ctypes.c_int32 * 2)(0, 0), 0,
                                            (ctypes.c_ubyte * 4)(0, 0, 255, 1), 2)
            gdi.SelectObject(memory, before)
            if not done:
                raise ctypes.WinError(ctypes.get_last_error())
        finally:
            gdi.DeleteObject(bitmap)
            gdi.DeleteDC(memory)
            user.ReleaseDC(None, screen)
