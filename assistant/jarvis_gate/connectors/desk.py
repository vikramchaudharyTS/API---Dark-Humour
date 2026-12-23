"""Windows itself, as far as Jarvis's hands need it: the open windows, what is in them, the mouse and the keyboard.

What is in a window comes from Windows' accessibility service (UI Automation), the one screen readers use. It knows the
real name and place of every button, link and field, in apps and in web pages, so nothing has to be guessed from a picture.
"""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as TooLong
from dataclasses import dataclass, field
from pathlib import Path

from ..eyes import monitors, real_pixels

BROWSERS = {"chrome": "chrome.exe", "edge": "msedge.exe", "firefox": "firefox.exe", "brave": "brave.exe", "opera": "opera.exe", "vivaldi": "vivaldi.exe"}
KINDS = {50000: "button", 50002: "checkbox", 50003: "dropdown", 50004: "field", 50005: "link", 50006: "picture", 50007: "item", 50011: "menu item", 50013: "choice", 50015: "slider",
         50016: "spinner", 50019: "tab", 50020: "text", 50024: "item", 50025: "thing", 50026: "group", 50029: "item", 50030: "page", 50031: "button", 50033: "pane", 50034: "heading"}
ALWAYS = {"button", "checkbox", "dropdown", "field", "link", "item", "menu item", "choice", "slider", "spinner", "tab"}  # the others only if they do something
VK = {"enter": 13, "return": 13, "esc": 27, "escape": 27, "tab": 9, "space": 32, "backspace": 8, "delete": 46, "del": 46, "insert": 45, "home": 36, "end": 35, "pageup": 33, "pagedown": 34,
      "page_up": 33, "page_down": 34, "left": 37, "up": 38, "right": 39, "down": 40, "ctrl": 17, "control": 17, "alt": 18, "shift": 16, "win": 0x5B, "windows": 0x5B, "super": 0x5B, "cmd": 0x5B,
      "printscreen": 44, "menu": 93, "capslock": 20, "playpause": 0xB3, "nexttrack": 0xB0, "prevtrack": 0xB1, "volumeup": 0xAF, "volumedown": 0xAE, "volumemute": 0xAD,
      "plus": 0xBB, "minus": 0xBD, **{f"f{n}": 111 + n for n in range(1, 25)}}
EXTENDED = {33, 34, 35, 36, 37, 38, 39, 40, 44, 45, 46, 0x5B, 93, 0xAD, 0xAE, 0xAF, 0xB0, 0xB1, 0xB3}


@dataclass
class Thing:
    """Something on the screen: a button, a link, a field, or just words."""
    kind: str
    words: str
    box: tuple[int, int, int, int]
    value: str = ""
    note: str = ""  # "ticked", "selected", "you're typing here", "greyed out"
    page: bool = False  # part of a web page or document, not of the app around it
    number: int = 0

    @property
    def middle(self) -> tuple[int, int]:
        return (self.box[0] + self.box[2]) // 2, (self.box[1] + self.box[3]) // 2


@dataclass
class Window:
    handle: int
    title: str
    program: str
    kind: str  # Windows' name for this sort of window
    box: tuple[int, int, int, int]
    small: bool = False  # minimised
    extra: list[int] = field(default_factory=list)  # menus and lists it has popped up


class _Mouse(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long), ("data", ctypes.c_uint32), ("flags", ctypes.c_uint32), ("time", ctypes.c_uint32), ("extra", ctypes.c_size_t)]


class _Key(ctypes.Structure):
    _fields_ = [("key", ctypes.c_uint16), ("scan", ctypes.c_uint16), ("flags", ctypes.c_uint32), ("time", ctypes.c_uint32), ("extra", ctypes.c_size_t)]


class _Either(ctypes.Union):
    _fields_ = [("mouse", _Mouse), ("key", _Key)]


class _Input(ctypes.Structure):
    _fields_ = [("kind", ctypes.c_uint32), ("what", _Either)]


class Desk:
    """Everything happens in one thread of its own, because Windows ties these services to a thread."""

    def __init__(self):
        self._pool: ThreadPoolExecutor | None = None
        self._automation = None

    def _do(self, what, *args, seconds: float = 25):
        if self._pool is None:
            self._pool = ThreadPoolExecutor(1, "hands", self._begin)
        try:
            return self._pool.submit(what, *args).result(seconds)
        except TooLong:
            self._pool, self._automation = None, None  # that thread is stuck on an app that doesn't answer; go on with a new one
            raise RuntimeError("the app in front doesn't answer") from None

    def _begin(self) -> None:
        real_pixels()
        self._user = ctypes.WinDLL("user32", use_last_error=True)
        self._user.WindowFromPoint.restype = self._user.GetForegroundWindow.restype = self._user.GetAncestor.restype = ctypes.c_void_p
        self._user.VkKeyScanW.argtypes, self._user.VkKeyScanW.restype = [ctypes.c_wchar], ctypes.c_short

    # --- windows ---------------------------------------------------------------------------
    def windows(self) -> list[Window]:
        """The windows a person would call open, the one in front first. Jarvis's own aren't in it."""
        return self._do(self._windows)

    def _windows(self) -> list[Window]:
        user, dwm, kernel = self._user, ctypes.WinDLL("dwmapi"), ctypes.WinDLL("kernel32")
        kernel.OpenProcess.restype, kernel.CloseHandle.argtypes = ctypes.c_void_p, [ctypes.c_void_p]
        kernel.QueryFullProcessImageNameW.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_wchar_p, ctypes.c_void_p]
        found, popups, names = [], [], {}
        text, cloaked, box = ctypes.create_unicode_buffer(400), ctypes.c_uint32(), (ctypes.c_long * 4)()

        def program(process: int) -> str:
            if process not in names:
                handle, path = kernel.OpenProcess(0x1000, False, process), ctypes.create_unicode_buffer(600)
                if handle:
                    kernel.QueryFullProcessImageNameW(handle, 0, path, ctypes.byref(ctypes.c_uint32(600)))
                    kernel.CloseHandle(handle)
                names[process] = Path(path.value).stem.casefold()
            return names[process]

        def each(handle, _):
            window = ctypes.c_void_p(handle)
            if not user.IsWindowVisible(window):
                return True
            dwm.DwmGetWindowAttribute(window, 14, ctypes.byref(cloaked), 4)
            process = ctypes.c_uint32()
            user.GetWindowThreadProcessId(window, ctypes.byref(process))
            if cloaked.value or process.value == os.getpid():
                return True
            user.GetClassNameW(window, text, 400)
            kind = text.value
            user.GetWindowTextW(window, text, 400)
            title = text.value
            if dwm.DwmGetWindowAttribute(window, 9, box, 16):  # what you see of it, without the invisible edge
                user.GetWindowRect(window, box)
            style = user.GetWindowLongW(window, -20)
            if kind in ("Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd") or box[2] - box[0] < 2:
                return True
            if not title or kind == "#32768" or style & 0x80 and not style & 0x40000:
                popups.append((handle, process.value))
                return True
            window = Window(handle, title, program(process.value), kind, tuple(box), bool(user.IsIconic(window)))
            if not found:
                window.extra = [popup for popup, owner in popups if owner == process.value or program(owner) == window.program]
            found.append(window)
            return True
        user.EnumWindows(ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)(each), None)
        return sorted(found, key=lambda w: w.small)

    def activate(self, window: Window) -> None:
        self._do(self._activate, window.handle)

    def _activate(self, handle: int) -> None:
        user, window = self._user, ctypes.c_void_p(handle)
        if user.GetForegroundWindow() == handle:
            return
        if user.IsIconic(window):
            user.ShowWindow(window, 9)
        user.keybd_event(0x12, 0, 0, 0)  # Windows only lets the program in front do this, unless a key was just pressed
        user.SetForegroundWindow(window)
        user.keybd_event(0x12, 0, 2, 0)
        for _ in range(20):
            if user.GetForegroundWindow() == handle:
                time.sleep(0.1)
                return
            time.sleep(0.05)

    def arrange(self, window: Window, do: str, screen: str = "") -> None:
        self._do(self._arrange, window.handle, do, screen)

    def _arrange(self, handle: int, do: str, screen: str) -> None:
        user, window = self._user, ctypes.c_void_p(handle)
        if screen:
            screens = monitors()
            chosen = next((s for s in screens if s["primary"] == (screen == "primary")), None)
            if chosen is None:
                raise RuntimeError("Windows only shows me one screen. Is the second one switched on and connected?")
            left, top, right, bottom = chosen["work"]
            user.ShowWindow(window, 9)  # a maximised window won't budge
            user.MoveWindow(window, left + 40, top + 40, (right - left) * 4 // 5, (bottom - top) * 4 // 5, True)
            user.ShowWindow(window, 3)
        elif do == "close":
            user.PostMessageW(window, 0x10, 0, 0)
        elif do in ("maximize", "minimize"):
            user.ShowWindow(window, 3 if do == "maximize" else 6)
        if do != "minimize" and do != "close":
            self._activate(handle)

    def picture(self, box):
        from PIL import ImageGrab

        def grab():
            screens = [s["rect"] for s in monitors()]
            edge = (min(s[0] for s in screens), min(s[1] for s in screens), max(s[2] for s in screens), max(s[3] for s in screens))
            area = (max(box[0], edge[0]), max(box[1], edge[1]), min(box[2], edge[2]), min(box[3], edge[3]))
            return ImageGrab.grab(area, all_screens=True).convert("RGB"), area
        return self._do(grab)

    # --- what is in a window ------------------------------------------------------------------
    def _uia(self):
        """Windows' accessibility service, and the list of what to ask it for each thing."""
        if self._automation is None:
            sys.coinit_flags = 0  # comtypes reads this while it loads
            import comtypes
            import comtypes.client

            comtypes.CoInitializeEx(0)
            comtypes.client.gen_dir = None  # keep what it generates in memory
            module = comtypes.client.GetModule("UIAutomationCore.dll")
            try:
                service = comtypes.CoCreateInstance(comtypes.GUID("{E22AD333-B25F-460C-83D0-0581107395C9}"), module.IUIAutomation2)
                service.ConnectionTimeout, service.TransactionTimeout = 2000, 8000  # don't hang on an app that hangs
            except (OSError, comtypes.COMError):
                service = comtypes.CoCreateInstance(comtypes.GUID("{FF48DBA4-60EF-4201-AA87-54103EEF594E}"), module.IUIAutomation)
            ask = service.CreateCacheRequest()
            for number in (30001, 30003, 30005, 30008, 30009, 30010, 30019, 30031, 30045, 30079, 30086):  # place, kind, name, has the keyboard, can have it, usable, password, does something, text, selected, ticked
                ask.AddProperty(number)
            ask.AutomationElementMode = 0  # only the answers, which makes it one question instead of thousands
            shown = service.CreateAndCondition(service.ControlViewCondition, service.CreatePropertyCondition(30022, False))
            self._automation = module, service, ask, shown, comtypes.COMError
        return self._automation

    def things(self, window: Window) -> list[Thing]:
        """Everything visible in it, in the order it is built up."""
        return self._do(self._things, window)

    def _things(self, window: Window) -> list[Thing]:
        for wait in (0.4, 0.6, 1.0, 1.5, 0):  # a browser only starts describing its pages when somebody asks for the first time
            found, empty = [], False
            for handle in (*window.extra, window.handle):
                more, unread = self._read(handle)
                found, empty = found + more, empty or unread
            if not empty or not wait:
                return found
            time.sleep(wait)
        return found

    def _read(self, handle: int) -> tuple[list[Thing], bool]:
        _, service, ask, shown, com_error = self._uia()
        try:
            every = service.ElementFromHandle(ctypes.c_void_p(handle)).FindAllBuildCache(4, shown, ask)
            count = min(every.Length, 6000)
        except (com_error, OSError, ValueError):  # it was closed in the meantime
            return [], False
        found, pages = [], []
        for index in range(count):
            element = every.GetElement(index)
            value = lambda number: element.GetCachedPropertyValue(number)
            kind = KINDS.get(value(30003), "")
            left, top, wide, high = (round(v) for v in (value(30001) or (0, 0, 0, 0)))
            if kind == "page" and wide > 60 and high > 60:
                pages.append((left, top, left + wide, top + high))
            does = kind in ALWAYS or bool(value(30031)) or bool(value(30009)) and kind not in ("page", "pane", "group", "text", "")
            if not kind or wide < 3 or high < 3 or not (does or kind in ("text", "heading", "page")):
                continue
            words = " ".join((value(30005) or "").split())
            typed = value(30045) if kind in ("field", "dropdown", "slider", "spinner") else ""
            typed = "(hidden)" if value(30019) and typed else str(typed) if isinstance(typed, (str, int, float)) and typed else ""
            note = "greyed out" if not value(30010) else "you're typing here" if value(30008) and kind == "field" else "ticked" if value(30086) == 1 and kind == "checkbox" else "selected" if value(30079) is True else ""
            kind = kind if kind in ALWAYS or not does else "button"
            if words or typed or kind == "field":
                found.append(Thing(kind, words[:300], (left, top, left + wide, top + high), " ".join(typed.split())[:300], note))
        for thing in found:
            thing.page = thing.kind != "page" and any(p[0] - 2 <= thing.box[0] and p[1] - 2 <= thing.box[1] and thing.box[2] <= p[2] + 40 and thing.box[3] <= p[3] + 2000 for p in pages)
        return [t for t in found if t.kind != "page"], bool(pages) and not any(t.page for t in found)

    def tabs(self, window: Window) -> list[Thing]:
        """The tabs of a browser window, also when it is minimised or behind something else."""
        def look():
            _, service, ask, _, com_error = self._uia()
            try:
                every = service.ElementFromHandle(ctypes.c_void_p(window.handle)).FindAllBuildCache(4, service.CreatePropertyCondition(30003, 50019), ask)
                found = [every.GetElement(i) for i in range(min(every.Length, 400))]
                value = lambda element, number: element.GetCachedPropertyValue(number)
                return [Thing("tab", " ".join((value(e, 30005) or "").split())[:300], tuple(round(v) for v in (r[0], r[1], r[0] + r[2], r[1] + r[3])), note="selected" if value(e, 30079) is True else "")
                        for e in found for r in [value(e, 30001) or (0, 0, 0, 0)]]
            except (com_error, OSError, ValueError):
                return []
        return self._do(look)

    def at(self, x: int, y: int) -> Thing | None:
        """What is at this place."""
        def look():
            module, service, _, _, com_error = self._uia()
            try:
                element = service.ElementFromPoint(module.tagPOINT(x, y))
                for _ in range(4):  # words and pictures are often inside the button they belong to
                    kind = KINDS.get(element.CurrentControlType, "")
                    if kind in ALWAYS:
                        break
                    parent = service.ControlViewWalker.GetParentElement(element)
                    if not parent or KINDS.get(parent.CurrentControlType) in ("page", "pane", None):
                        break
                    element = parent
                box = element.CurrentBoundingRectangle
                return Thing(KINDS.get(element.CurrentControlType, "thing"), " ".join((element.CurrentName or "").split())[:300], (box.left, box.top, box.right, box.bottom))
            except (com_error, OSError, ValueError):
                return None
        return self._do(look)

    def focused(self) -> Thing | None:
        """What typing goes to."""
        def look():
            _, service, _, _, com_error = self._uia()
            try:
                element = service.GetFocusedElement()
                box = element.CurrentBoundingRectangle
                return Thing(KINDS.get(element.CurrentControlType, "thing"), " ".join((element.CurrentName or "").split())[:300], (box.left, box.top, box.right, box.bottom))
            except (com_error, OSError, ValueError):
                return None
        return self._do(look)

    # --- mouse and keyboard ----------------------------------------------------------------------
    def _send(self, *inputs: _Input) -> None:
        block = (_Input * len(inputs))(*inputs)
        if self._user.SendInput(len(inputs), block, ctypes.sizeof(_Input)) != len(inputs):
            raise RuntimeError("Windows didn't let me do that. The app in front may be running as administrator.")

    def _mouse(self, flags: int, data: int = 0) -> None:
        self._send(_Input(0, _Either(mouse=_Mouse(0, 0, data & 0xFFFFFFFF, flags, 0, 0))))

    def _key(self, key: int = 0, scan: int = 0, up: bool = False) -> None:
        self._send(_Input(1, _Either(key=_Key(key, scan, (4 if scan else 1 if key in EXTENDED else 0) | (2 if up else 0), 0, 0))))

    def _move(self, x: int, y: int) -> None:
        here = (ctypes.c_long * 2)()
        self._user.GetCursorPos(here)
        for step in range(1, 9):  # a quick glide, so the owner sees where he goes
            self._user.SetCursorPos(here[0] + (x - here[0]) * step // 8, here[1] + (y - here[1]) * step // 8)
            time.sleep(0.008)
        time.sleep(0.05)

    def click(self, x: int, y: int, how: str = "left") -> None:
        down = {"right": 8, "middle": 32}.get(how, 2)

        def press():
            self._move(x, y)
            for _ in range(2 if how == "double" else 1):
                self._mouse(down)
                time.sleep(0.03)
                self._mouse(down * 2)
                time.sleep(0.05)
        self._do(press)

    def drag(self, start: tuple[int, int], end: tuple[int, int]) -> None:
        def pull():
            self._move(*start)
            self._mouse(2)
            time.sleep(0.1)
            for step in range(1, 21):
                self._user.SetCursorPos(start[0] + (end[0] - start[0]) * step // 20, start[1] + (end[1] - start[1]) * step // 20)
                time.sleep(0.015)
            time.sleep(0.1)
            self._mouse(4)
        self._do(pull)

    def scroll(self, x: int, y: int, direction: str, notches: int) -> None:
        def turn():
            self._move(x, y)
            for _ in range(notches):
                self._mouse(0x800 if direction in ("up", "down") else 0x1000, 120 if direction in ("up", "right") else -120)
                time.sleep(0.02)
        self._do(turn)

    def type(self, text: str) -> None:
        def write():
            for letter in text.replace("\r\n", "\n"):
                if letter in "\n\t":
                    code = 13 if letter == "\n" else 9
                    self._key(code)
                    self._key(code, up=True)
                else:
                    raw = letter.encode("utf-16-le")
                    for unit in (int.from_bytes(raw[i:i + 2], "little") for i in range(0, len(raw), 2)):  # emoji are two
                        self._key(scan=unit)
                        self._key(scan=unit, up=True)
                time.sleep(0.004)
        self._do(write, seconds=120)

    def keys(self, names: list[str]) -> None:
        """All together, like ctrl+t."""
        def press():
            codes = []
            for name in names:
                code = VK.get(name) or (self._user.VkKeyScanW(name) if len(name) == 1 else -1)
                if code == -1:
                    raise ValueError(f"there is no key called {name}")
                codes += [16] if len(name) == 1 and code & 0x100 and 16 not in codes else []
                codes.append(code & 0xFF)
            for code in codes:
                self._key(code)
            time.sleep(0.04)
            for code in reversed(codes):
                self._key(code, up=True)
        self._do(press)

    # --- opening ------------------------------------------------------------------------------------
    @staticmethod
    def browse(url: str, browser: str = "") -> str:
        """Open an address, in the browser the owner named. Returns the browser's name, "" for the usual one."""
        import winreg

        if not browser:
            os.startfile(url)
            return ""
        name = next((n for n in BROWSERS if n in browser.casefold()), "")
        if not name:
            raise ValueError(f"I don't know a browser called {browser}")
        for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                path = winreg.QueryValue(root, rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{BROWSERS[name]}").strip('"')
            except OSError:
                continue
            if os.path.isfile(path):
                subprocess.Popen([path, url], close_fds=True)
                return name.title()
        raise ValueError(f"{name.title()} isn't installed on this PC")
