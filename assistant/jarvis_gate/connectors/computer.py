"""This computer: apps, commands, Shortcuts and AppleScript on a Mac, and the screen itself."""

from __future__ import annotations

import base64
import ctypes
import io
import csv
import json
import math
import os
import shutil
import signal
import subprocess
import sys
import time
import types

from jarvis_common.system import NO_WINDOW, WINDOWS

from ..eyes import monitors

MAX_OUTPUT = 30_000
SCREEN_LONG_EDGE = 1366  # what the model sees; clicks are scaled back up


_ENVIRONMENT = ("PATH", "HOME", "USER", "LANG", "TMPDIR", "SHELL") if not WINDOWS else (
    "PATH", "PATHEXT", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "USERPROFILE", "USERNAME", "USERDOMAIN", "HOMEDRIVE", "HOMEPATH", "APPDATA",
    "LOCALAPPDATA", "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMW6432", "COMMONPROGRAMFILES", "PUBLIC", "TEMP", "TMP", "PSMODULEPATH", "OS",
    "COMPUTERNAME", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE")


def _group(process):
    """Returns a function that stops the program and everything it started, even after it has ended itself."""
    if WINDOWS:
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateJobObjectW.restype = ctypes.c_void_p
        kernel.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        kernel.TerminateJobObject.argtypes = [ctypes.c_void_p, ctypes.c_uint]
        kernel.CloseHandle.argtypes = [ctypes.c_void_p]
        job = kernel.CreateJobObjectW(None, None)
        if not job or not kernel.AssignProcessToJobObject(job, int(process._handle)):
            process.kill()
            raise ctypes.WinError(ctypes.get_last_error())
        return lambda: (kernel.TerminateJobObject(job, 1), kernel.CloseHandle(job))

    def end():
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
    return end


def _capture(args: list[str], timeout: int = 60, text_in: str | None = None) -> str:
    """Run a program and its children, and make sure none of them outlive it."""
    env = {k: os.environ[k] for k in _ENVIRONMENT if k in os.environ}
    process = subprocess.Popen(args, stdin=subprocess.PIPE if text_in is not None else subprocess.DEVNULL, stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", start_new_session=True,
                               env=env, cwd=os.path.expanduser("~"), creationflags=NO_WINDOW)
    end = _group(process)
    try:
        output, _ = process.communicate(text_in, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"stopped after {timeout} seconds") from None
    finally:
        end()
    if len(output) > MAX_OUTPUT:
        output = output[:MAX_OUTPUT] + f"\n… cut, {len(output):,} characters in total"
    if process.returncode:
        raise RuntimeError(f"exit code {process.returncode}\n{output}")
    return output or "(no output)"


def sandbox_profile(config) -> str:
    """macOS: even an approved command can't read the gate's keys or touch its code."""
    quote = lambda path: '"' + str(path).replace("\\", "\\\\").replace('"', '\\"') + '"'
    return (f"(version 1)(allow default)(deny file-read* file-write* (subpath {quote(config.data_dir)}))"
            f"(deny file-write* (subpath {quote(config.code_dir)}))")


def powershell(command: str) -> list[str]:
    script = "$ProgressPreference='SilentlyContinue'; [Console]::OutputEncoding=[Text.Encoding]::UTF8; " + command
    return ["powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive", "-EncodedCommand", base64.b64encode(script.encode("utf-16-le")).decode()]


def _memory() -> str:
    class Memory(ctypes.Structure):
        _fields_ = [("length", ctypes.c_uint32), ("load", ctypes.c_uint32), *((name, ctypes.c_uint64) for name in ("total", "free", "total_page", "free_page", "total_virtual", "free_virtual", "extended"))]
    now = Memory(length=ctypes.sizeof(Memory))
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(now))
    return f"Memory: {(now.total - now.free) / 2**30:.1f} of {now.total / 2**30:.1f} GB in use"


def _start_menu() -> list[dict]:
    """The same as Get-StartApps in PowerShell, but without waiting for PowerShell."""
    if not WINDOWS:
        return []
    try:
        import comtypes.client

        comtypes.CoInitialize()
        try:
            items = comtypes.client.CreateObject("Shell.Application", dynamic=True).NameSpace("shell:AppsFolder").Items()
            return [{"Name": item.Name, "AppID": item.Path} for item in (items.Item(n) for n in range(items.Count))]
        finally:
            items = None
            comtypes.CoUninitialize()
    except Exception as err:
        print(f"start menu: {type(err).__name__}: {err}")
        return []


def pick_app(name: str, apps: list[dict]) -> dict:
    """The installed app the owner means: the exact name, else the only one that starts with or contains it."""
    wanted = name.casefold().strip()
    for fits in (str.__eq__, str.startswith, str.__contains__):
        found = {a["AppID"]: a for a in apps if fits(a["Name"].casefold(), wanted)}
        if len(found) == 1:
            return next(iter(found.values()))
        if found:
            raise ValueError("several apps match, use one exact name: " + ", ".join(sorted(a["Name"] for a in found.values())[:10]))
    raise ValueError(f"no installed app is called {name!r}")


def running_image(app: dict) -> str | None:
    """The program name to look for when deciding if an app is already running — but only when the
    Start entry actually points at a real .exe. Store apps and shortcuts tell us nothing dependable,
    so we return None and never pretend to know something is "already open" when we can't truly tell."""
    tail = str(app.get("AppID", "")).replace("/", "\\").rsplit("\\", 1)[-1]
    return tail[:-4].casefold() if tail.casefold().endswith(".exe") else None


WINDOW_WORDS = ("next", "left", "right", "primary", "secondary")


def pick_monitor(where: str, monitors: list[dict], current: int) -> int:
    """Which screen to move the active window to. `monitors` is ordered left-to-right and each one
    carries a "primary" flag; `current` is the index of the screen the window sits on right now.
    Kept pure so the choosing can be tested without any real Win32 underneath it."""
    where = where.casefold().strip()
    if where == "primary":  # the main screen, wherever Windows decided to put it
        return next((i for i, m in enumerate(monitors) if m.get("primary")), 0)
    if where == "secondary":  # the first screen that isn't the main one — the "other" monitor
        return next((i for i, m in enumerate(monitors) if not m.get("primary")), current)
    if where == "next":  # step round the ring; on a two-screen desk this is simply "the other one"
        return (current + 1) % len(monitors)
    if where == "left":  # the neighbour to the left, staying put if we're already at the edge
        return max(0, current - 1)
    if where == "right":
        return min(len(monitors) - 1, current + 1)
    raise ValueError("where must be one of " + ", ".join(WINDOW_WORDS))


class Computer:
    def __init__(self, config):
        self._cfg = config
        self._apps: list[dict] = []

    def installed(self, fresh: bool = False) -> list[dict]:
        """What the Start menu knows, Store apps included. Asking Windows takes seconds, so it is remembered."""
        kept = self._cfg.data_dir / "apps.json"
        if not fresh and not self._apps:
            try:
                self._apps = json.loads(kept.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                pass
        if fresh or not self._apps:
            found = _start_menu() or json.loads(_capture(powershell("ConvertTo-Json -Compress @(Get-StartApps | Select-Object Name, AppID)")))
            self._apps = found if isinstance(found, list) else [found]
            try:
                kept.write_text(json.dumps(self._apps), encoding="utf-8")
            except OSError:
                pass
        return self._apps

    def _pick(self, name: str) -> dict:
        try:
            return pick_app(name, self.installed())
        except ValueError:  # it may be new
            return pick_app(name, self.installed(fresh=True))

    def open_app(self, name: str) -> str:
        """Start an app by name and say truthfully what happened. It never claims success when the app
        can't be found, and never says it was "already open" unless a running program really matches —
        the old bug was a cheerful "already open" for an app that was in fact closed."""
        if name.startswith("-"):
            raise ValueError("not an app name")
        if not WINDOWS:  # macOS: "open -a" starts it or brings it forward, and errors on an unknown name
            _capture(["open", "-a", name])
            return f"Opened {name}."
        app = self._pick(name)  # raises a clear ValueError if nothing (or too much) matches
        image = running_image(app)  # the .exe we could look for, or None when the Start entry won't say
        already = bool(image) and image in self._running()  # only check processes when we have a name to match
        # shell:AppsFolder starts a desktop or Store app, and focuses one that is already up.
        subprocess.Popen(["explorer.exe", "shell:AppsFolder\\" + app["AppID"]])
        return f"{app['Name']} is already open, so I brought it to the front." if already else f"Opened {app['Name']}."

    def open_url(self, url: str) -> str:
        """Open a web address in whichever browser is the owner's default."""
        if not url.startswith(("https://", "http://")):
            raise ValueError("only http(s) addresses")
        if WINDOWS:
            os.startfile(url)
        else:
            _capture(["open", url] if sys.platform == "darwin" else ["xdg-open", url])
        return f"Opened {url}."

    def open_url_in(self, url: str, app: str) -> str:
        """Open a web address in a browser the owner names, even when it isn't the default one — so
        "continue my episode in Chrome" works. The browser is matched the same forgiving way as open_app."""
        if not url.startswith(("https://", "http://")):
            raise ValueError("only http(s) addresses")
        if not WINDOWS:  # macOS: hand the page straight to that app
            _capture(["open", "-a", app, url])
            return f"Opened {url} in {app}."
        chosen = self._pick(app)  # a clear ValueError if that browser isn't installed
        # Launch the chosen browser's Start entry with the address as an argument, so the page opens in it.
        subprocess.Popen(["explorer.exe", "shell:AppsFolder\\" + chosen["AppID"], url])
        return f"Opened {url} in {chosen['Name']}."

    def _running(self) -> set[str]:
        """Lowercased names of the programs running right now, so "already open" is a fact, not a guess."""
        return {row[0].casefold().removesuffix(".exe") for row in csv.reader(_capture(["tasklist", "/fo", "csv", "/nh"]).splitlines()) if row}

    def status(self) -> str:
        lines = [_memory()] if WINDOWS else []
        for drive in os.listdrives() if WINDOWS else ["/"]:
            try:
                disk = shutil.disk_usage(drive)
                lines.append(f"Disk {drive.rstrip(chr(92))} {disk.free / 1e9:.0f} GB free of {disk.total / 1e9:.0f} GB")
            except OSError:  # an empty card reader
                continue
        used: dict[str, int] = {}
        for row in csv.reader(_capture(["tasklist", "/fo", "csv", "/nh"]).splitlines()) if WINDOWS else ():
            if len(row) > 4:  # the last one is like "123,456 K", with whatever this country puts between the thousands
                name = row[0].removesuffix(".exe")
                used[name] = used.get(name, 0) + int("".join(c for c in row[4] if c.isdigit()) or 0)
        most = sorted(used.items(), key=lambda pair: -pair[1])[:12]
        return "\n".join([*lines, *(["Using the most memory:"] if most else []), *(f"{name}: {size / 1e6:.1f} GB" if size > 1e6 else f"{name}: {size / 1e3:.0f} MB" for name, size in most)])

    def _monitors(self) -> list[dict]:
        return monitors()

    def move_window(self, where: str = "next") -> str:
        """Move the active (foreground) window onto another monitor and size it to that screen's work area.
        `where` is one of next / left / right / primary / secondary. This is a Windows-only trick."""
        if where.casefold().strip() not in WINDOW_WORDS:  # fail the same way on every platform
            raise ValueError("where must be one of " + ", ".join(WINDOW_WORDS))
        if not WINDOWS:
            return "Moving a window between monitors only works on Windows."
        screens = self._monitors()
        if len(screens) < 2:
            return "There's only one monitor, so there's nowhere else to put the window."
        user = ctypes.windll.user32
        user.GetForegroundWindow.restype = ctypes.c_void_p  # an HWND is pointer-wide, don't let it truncate
        window = user.GetForegroundWindow()
        if not window:
            raise RuntimeError("there's no active window to move")
        box = (ctypes.c_long * 4)()  # the window's rectangle, to tell which screen it's on now
        user.GetWindowRect(ctypes.c_void_p(window), box)
        middle = ((box[0] + box[2]) // 2, (box[1] + box[3]) // 2)
        here = next((i for i, s in enumerate(screens) if s["rect"][0] <= middle[0] < s["rect"][2] and s["rect"][1] <= middle[1] < s["rect"][3]), 0)
        left, top, right, bottom = screens[pick_monitor(where, screens, here)]["work"]
        user.ShowWindow(ctypes.c_void_p(window), 9)  # SW_RESTORE first, or a maximised window won't budge
        user.MoveWindow(ctypes.c_void_p(window), left, top, right - left, bottom - top, True)
        return f"Moved the active window to the {where} monitor."

    def shell(self, command: str, timeout: int = 60) -> str:
        args = powershell(command) if WINDOWS else ["/bin/sh", "-c", command]
        if sys.platform == "darwin":
            args = ["sandbox-exec", "-p", sandbox_profile(self._cfg), *args]
        return _capture(args, timeout)


class Mac:
    def list_shortcuts(self) -> list[str]:
        return _capture(["shortcuts", "list"]).splitlines()

    def run_shortcut(self, name: str, input: str = "") -> str:
        if name not in self.list_shortcuts():
            raise ValueError("no shortcut with exactly that name")
        return _capture(["shortcuts", "run", name, *(["-i", "-"] if input else [])], 120, input or None)

    def applescript(self, script: str) -> str:
        return _capture(["osascript", "-"], 120, script)


_KEYS = {"return": "enter", "page_up": "pageup", "page_down": "pagedown", "backspace": "backspace", "escape": "esc"}


class Screen:
    """Executes Claude's computer-toolset actions. Coordinates arrive in screenshot pixels."""

    def __init__(self):
        # pyautogui loads an unused helper that exits the whole program when Tk is missing,
        # which is normal for Homebrew's Python. A stand-in keeps the gate alive.
        sys.modules.setdefault("mouseinfo", types.ModuleType("mouseinfo")).MouseInfoWindow = None
        import pyautogui  # needs a display, so only loaded when screen control is on

        self._gui = pyautogui
        pyautogui.PAUSE = 0.05  # FAILSAFE stays on: slam the mouse into a corner to abort

    def _size(self) -> tuple[int, int, float]:
        width, height = self._gui.size()
        return width, height, min(1.0, SCREEN_LONG_EDGE / max(width, height))

    def _point(self, coordinate):
        if coordinate is None:
            return None
        width, height, scale = self._size()
        x, y = coordinate
        if x > width * scale or y > height * scale:
            raise ValueError("coordinate is outside the screenshot")
        return min(round(x / scale), width - 1), min(round(y / scale), height - 1)

    def _keys(self, combo: str) -> list[str]:
        meta = "command" if sys.platform == "darwin" else "win"
        names = {**_KEYS, "super": meta, "cmd": meta, "meta": meta, "control": "ctrl"}
        keys = [names.get(part.casefold(), part.casefold()) for part in (combo.split("+") if combo != "+" else ["+"])]
        for key in keys:
            if key not in self._gui.KEYBOARD_KEYS:
                raise ValueError(f"unknown key: {key}")
        return keys

    def _holding(self, combo, action) -> None:
        keys = self._keys(combo) if combo else []
        for key in keys:
            self._gui.keyDown(key)
        try:
            action()
        finally:
            for key in reversed(keys):
                self._gui.keyUp(key)

    @staticmethod
    def _grab():
        from PIL import ImageGrab

        return ImageGrab.grab()

    @staticmethod
    def _png(image) -> dict:
        buffer = io.BytesIO()
        image.convert("RGB").save(buffer, "PNG", optimize=True)
        return {"image": base64.b64encode(buffer.getvalue()).decode(), "media_type": "image/png"}

    def screenshot(self) -> dict:
        width, height, scale = self._size()
        return self._png(self._grab().resize((round(width * scale), round(height * scale))))

    def zoom(self, region) -> dict:
        x0, y0, x1, y1 = region
        width, height, scale = self._size()
        if not (x0 < x1 <= math.ceil(width * scale) and y0 < y1 <= math.ceil(height * scale)):
            raise ValueError("bad region")
        image = self._grab()
        ratio = image.width / (width * scale)  # Retina captures have more pixels than points
        crop = image.crop([round(v * ratio) for v in region])
        factor = SCREEN_LONG_EDGE / max(crop.size)
        return self._png(crop.resize((max(1, round(crop.width * factor)), max(1, round(crop.height * factor)))))

    def _click(self, coordinate, text, button="left", clicks=1) -> str:
        point = self._point(coordinate) or (None, None)
        self._holding(text, lambda: self._gui.click(*point, clicks=clicks, interval=0.08, button=button))
        return "OK"

    def left_click(self, coordinate=None, text=""):
        return self._click(coordinate, text)

    def right_click(self, coordinate=None, text=""):
        return self._click(coordinate, text, "right")

    def middle_click(self, coordinate=None, text=""):
        return self._click(coordinate, text, "middle")

    def double_click(self, coordinate=None, text=""):
        return self._click(coordinate, text, clicks=2)

    def triple_click(self, coordinate=None, text=""):
        return self._click(coordinate, text, clicks=3)

    def left_click_drag(self, start_coordinate, coordinate, text=""):
        start, end = self._point(start_coordinate), self._point(coordinate)

        def drag():
            self._gui.moveTo(*start)
            self._gui.dragTo(*end, duration=0.4, button="left")
        self._holding(text, drag)
        return "OK"

    def left_mouse_down(self):
        self._gui.mouseDown()
        return "OK"

    def left_mouse_up(self):
        self._gui.mouseUp()
        return "OK"

    def mouse_move(self, coordinate):
        self._gui.moveTo(*self._point(coordinate))
        return "OK"

    def cursor_position(self):
        scale, position = self._size()[2], self._gui.position()
        return f"X={round(position[0] * scale)}, Y={round(position[1] * scale)}"

    def scroll(self, scroll_direction, scroll_amount, coordinate=None, text=""):
        if coordinate is not None:
            self._gui.moveTo(*self._point(coordinate))
        amount = scroll_amount if scroll_direction in ("up", "right") else -scroll_amount
        turn = self._gui.scroll if scroll_direction in ("up", "down") else self._gui.hscroll
        self._holding(text, lambda: turn(amount))
        return "OK"

    def type(self, text):
        if text.isascii():
            self._gui.write(text, interval=0.01)
            return "OK"
        if sys.platform != "darwin":
            raise ValueError("only plain ASCII text can be typed on this system")
        # Key events can't produce emoji or most scripts, so paste, then restore the clipboard.
        before = subprocess.run(["pbpaste"], capture_output=True).stdout
        subprocess.run(["pbcopy"], input=text.encode(), check=True)
        self._gui.hotkey("command", "v")
        time.sleep(0.3)
        subprocess.run(["pbcopy"], input=before)
        return "OK"

    def key(self, text, repeat=1):
        keys = self._keys(text)
        for _ in range(repeat):
            self._gui.hotkey(*keys)
        return "OK"

    def hold_key(self, text, duration):
        self._holding(text, lambda: time.sleep(duration))
        return "OK"

    def wait(self, duration):
        time.sleep(duration)
        return "OK"
