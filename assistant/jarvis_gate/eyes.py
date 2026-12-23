"""Jarvis's eyes: a live view of the main screen, the second screen or the webcam.

Once the owner has allowed it, the view stays on until they say stop, until the permission runs out,
or until "Stop everything". Pictures only exist in memory: the newest one and a few from the last
minute, so Jarvis can also see what just happened. Nothing is recorded.
"""

from __future__ import annotations

import base64
import ctypes
import io
import threading
import time
from collections import deque

from jarvis_common.system import WINDOWS

SHARP, SMALL = 1600, 640  # longest edge in pixels: the picture of right now, and the earlier ones
NAMES = {"primary": "main screen", "secondary": "second screen", "camera": "webcam"}


def monitors() -> list[dict]:
    """Every screen from left to right, in real pixels: all of it ("rect"), and the part without the taskbar ("work")."""
    if not WINDOWS:
        return []
    user = ctypes.windll.user32
    real_pixels()

    class Info(ctypes.Structure):
        _fields_ = [("size", ctypes.c_uint32), ("monitor", ctypes.c_long * 4), ("work", ctypes.c_long * 4), ("flags", ctypes.c_uint32)]
    screens: list[dict] = []

    def each(handle, _context, _rect, _data):
        info = Info(size=ctypes.sizeof(Info))
        user.GetMonitorInfoW(ctypes.c_void_p(handle), ctypes.byref(info))
        screens.append({"rect": tuple(info.monitor), "work": tuple(info.work), "primary": bool(info.flags & 1)})
        return True
    user.EnumDisplayMonitors(None, None, ctypes.WINFUNCTYPE(ctypes.c_bool, *[ctypes.c_void_p] * 4)(each), None)
    return sorted(screens, key=lambda s: s["rect"][0])


def real_pixels() -> None:
    """Without this, Windows tells this thread made-up sizes for screens with a different zoom level."""
    try:
        ctypes.windll.user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
    except AttributeError:  # Windows older than 2016
        ctypes.windll.user32.SetProcessDPIAware()


def _locked() -> bool:
    if not WINDOWS:
        return False
    desktop = ctypes.windll.user32.OpenInputDesktop(0, False, 0x0100)
    if desktop:
        ctypes.windll.user32.CloseDesktop(desktop)
    return not desktop


class ScreenView:
    """What is on one screen."""
    every = 1.0

    def __init__(self, which: str):
        self.which, self._area = which, None

    def open(self) -> None:
        screens = monitors()
        chosen = next((s for s in screens if s["primary"] == (self.which == "primary")), None)
        if chosen is None and (screens or self.which == "secondary"):
            raise RuntimeError("Windows only shows me one screen. Is the second one switched on and connected?")
        self._area = chosen and chosen["rect"]

    def grab(self):
        from PIL import ImageGrab

        if self._area is None:
            return ImageGrab.grab().convert("RGB")
        real_pixels()
        return ImageGrab.grab(self._area, all_screens=True).convert("RGB")

    def close(self) -> None:
        pass


class CameraView:
    """What the webcam sees."""
    every = 0.2
    NOTHING = ("I can't get a picture from your webcam. Another app may be using it, the privacy shutter or the camera key may be closed, "
               "or Windows blocks it: Settings, Privacy and security, Camera, let desktop apps access your camera.")

    def __init__(self, devices=(0, 1, 2)):
        self._devices, self._camera = devices, None

    def open(self) -> None:
        try:
            import cv2
        except ImportError:
            raise RuntimeError("the part that reads the webcam is missing; installing Jarvis again fixes that") from None
        self._cv2 = cv2
        quiet = getattr(cv2, "setLogLevel", None) or getattr(getattr(getattr(cv2, "utils", None), "logging", None), "setLogLevel", None)  # it moved between versions
        if quiet:
            quiet(0)
        for device in self._devices:
            for driver in (cv2.CAP_DSHOW, cv2.CAP_MSMF) if WINDOWS else (cv2.CAP_ANY,):  # the first opens in a second, the second knows more cameras
                camera = cv2.VideoCapture(device, driver)
                if camera.isOpened():
                    camera.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
                    camera.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
                    if self._sees(camera):
                        self._camera = camera
                        return
                camera.release()
        raise RuntimeError(self.NOTHING)

    @staticmethod
    def _sees(camera) -> bool:
        """Cameras start dark, and a virtual one that isn't running, or a closed shutter, stays black."""
        for _ in range(25):
            got, frame = camera.read()
            if got and frame is not None and frame.max() > 40:
                return True
            time.sleep(0.04)
        return False

    def grab(self):
        from PIL import Image

        got, frame = self._camera.read()
        if not got or frame is None:
            raise RuntimeError(self.NOTHING)
        return Image.fromarray(self._cv2.cvtColor(frame, self._cv2.COLOR_BGR2RGB))

    def close(self) -> None:
        if self._camera is not None:
            self._camera.release()


def fit(image, longest: int):
    scale = longest / max(image.size)
    return image if scale >= 1 else image.resize((max(1, round(image.width * scale)), max(1, round(image.height * scale))))


def jpeg(image, longest: int, quality: int = 85) -> dict:
    buffer = io.BytesIO()
    fit(image, longest).save(buffer, "JPEG", quality=quality)
    return {"image": base64.b64encode(buffer.getvalue()).decode(), "media_type": "image/jpeg"}


def _gist(image) -> bytes:
    return image.convert("L").resize((64, 36), 4).tobytes()  # 4: average the pixels, so one blinking cursor doesn't count


def differs(before: bytes, after: bytes) -> bool:
    return sum(abs(a - b) > 12 for a, b in zip(before, after)) >= 3


class _Look:
    """One view that is on. Everything that touches the camera happens in this one thread."""

    def __init__(self, source: str, view, allowed, ended):
        self.source, self.since, self._view, self._allowed, self._ended = source, time.time(), view, allowed, ended
        self.changes, self.problem = 0, ""
        self._now, self._gist, self._earlier = None, b"", deque(maxlen=8)  # (when, small picture, its gist)
        self._ready, self._over, self._lock = threading.Event(), threading.Event(), threading.Lock()
        threading.Thread(target=self._run, daemon=True, name=f"eyes: {source}").start()

    def wait(self) -> None:
        if not self._ready.wait(40):
            self.close()
            raise RuntimeError(f"your {NAMES[self.source]} doesn't answer")
        if self.problem:
            raise RuntimeError(self.problem)

    def _run(self) -> None:
        try:
            self._view.open()
            misses = 0
            while not self._over.is_set() and self._allowed():
                try:
                    self._take(self._view.grab())
                    misses = 0
                    self._ready.set()
                except (OSError, RuntimeError):  # the PC is locked, a screen was unplugged, another app took the camera
                    misses += 1
                    if _locked():
                        misses = 0  # it goes on where it was once the owner is back
                    if misses * self._view.every > 20:
                        raise
                self._over.wait(self._view.every)
        except Exception as err:
            self.problem = str(err)
        finally:
            self._view.close()
            self._over.set()
            self._ready.set()
            self._ended(self)

    def _take(self, image) -> None:
        gist, now = _gist(image), time.time()
        with self._lock:
            if differs(self._gist, gist) or not self._gist:
                self.changes, self._gist = self.changes + 1, gist
            gap = 1.0 if self.source == "camera" else 3.0
            if not self._earlier or now - self._earlier[-1][0] >= gap and (self.source == "camera" or differs(self._earlier[-1][2], gist)):
                self._earlier.append((now, fit(image, SMALL), gist))
            self._now = image

    def look(self) -> dict:
        """This very moment, and what it looked like shortly before."""
        if self.source != "camera":  # a screen can be read at any time, so don't show one that's a second old
            try:
                self._take(self._view.grab())
            except (OSError, RuntimeError):
                pass
        with self._lock:
            image, gist, now = self._now, self._gist, time.time()
            if self.source == "camera":
                earlier = [e for e in self._earlier if 0.8 < now - e[0] < 6][-3:]
            else:
                earlier = [e for e in self._earlier if 1.5 < now - e[0] < 90 and differs(e[2], gist)][-2:]
        return {"pictures": [{**jpeg(e[1], SMALL, 75), "ago": round(now - e[0], 1)} for e in earlier] + [{**jpeg(image, SHARP), "ago": 0}]}

    def preview(self) -> bytes:
        with self._lock:
            return base64.b64decode(jpeg(self._now, 500, 70)["image"])

    @property
    def on(self) -> bool:
        return not self._over.is_set()

    def close(self) -> None:
        self._over.set()


class Eyes:
    """allowed(source): whether a standing permission covers it right now. on_change(source or "") hears every change."""

    def __init__(self, allowed=lambda source: False, on_change=lambda source: None, views=None):
        self._views = views or {"primary": lambda: ScreenView("primary"), "secondary": lambda: ScreenView("secondary"), "camera": CameraView}
        self.allowed, self.on_change = allowed, on_change
        self._look: _Look | None = None
        self._starting = threading.Lock()

    @property
    def source(self) -> str:
        look = self._look
        return look.source if look and look.on else ""

    def start(self, source: str) -> dict:
        with self._starting:
            if self.source != source:
                # Allowed for a while: it ends when that does. Allowed once: it stays on until the owner stops it.
                lease = (lambda: self.allowed(source)) if self.allowed(source) else (lambda: True)
                old, new = self._look, _Look(source, self._views[source](), lease, self._gone)
                new.wait()  # the old view stays on if this one doesn't work
                self._look = new
                if old:
                    old.close()
                self.on_change(source)
            picture = self._look.look()["pictures"][-1]
        return {**picture, "note": f"You're watching the {NAMES[source]} live now. This is what it shows; from now on you see it with everything the owner says."}

    def _gone(self, look: _Look) -> None:
        if look is self._look:
            self._look = None
            self.on_change("")

    def screen(self, which: str) -> dict:
        return self.start(which)

    def camera(self) -> dict:
        return self.start("camera")

    def stop(self) -> str:
        look, self._look = self._look, None
        if look is None:
            return "You weren't watching anything."
        look.close()
        self.on_change("")
        return f"Stopped watching the {NAMES[look.source]}."

    def preview(self) -> bytes | None:
        """A small picture for the owner's window, so they can check what he sees."""
        look = self._look
        return look.preview() if look and look.on else None

    def state(self, pictures: bool = True) -> dict | None:
        """What the eyes see, or None when they're closed."""
        look = self._look
        if look is None or not look.on:
            return None
        return {"source": look.source, "where": NAMES[look.source], "since": look.since, "changes": look.changes, **(look.look() if pictures else {})}
