"""Jarvis's own window. The part of Edge that draws web pages is built into Windows, so there are no tabs,
no address bar, and no browser extensions that could watch you type your PIN."""

from __future__ import annotations

import ctypes
import threading
import traceback
from pathlib import Path

from . import win

BACKGROUND = "#0a0909"


class Window:
    def __init__(self, desktop, icon: Path | None = None):
        self._desktop, self._icon = desktop, icon
        self._window, self._quitting = None, threading.Event()
        self.visible = False

    def run(self, show: bool) -> None:
        """Needs the main thread. Returns when Jarvis quits."""
        try:
            import webview

            webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Jarvis.Desktop")
            left, top, free_width, free_height = win.free_space()
            width, height = min(1080, free_width - 20), min(780, free_height - 20)
            self._window = webview.create_window("Jarvis", self._desktop.url(), width=width, height=height, x=left + (free_width - width) // 2, y=top + (free_height - height) // 2, min_size=(420, min(560, height)), hidden=not show, background_color=BACKGROUND)
            self._window.events.closing += self._closing
            self._window.events.shown += self._colour
            self.visible = show
            webview.start(icon=str(self._icon) if self._icon and self._icon.exists() else None)
        except Exception:
            traceback.print_exc()
            self._window = None
            if show:
                self.show()
            self._quitting.wait()

    def show(self) -> None:
        if self._window is None:
            return win.open_panel(self._desktop.url(), self._desktop.cfg.data_dir / "window")
        self.visible = True
        self._window.show()
        self._window.restore()
        win.to_front(self._window.native.Handle.ToInt64())

    def _closing(self) -> bool | None:
        """The cross only hides it. Jarvis keeps listening; "Quit" is in the menu of the icon near the clock."""
        if self._quitting.is_set():
            return None
        self.visible = False
        threading.Thread(target=self._window.hide, daemon=True).start()
        return False

    def _colour(self) -> None:
        """The title bar gets the colour of the page (Windows 11; older versions ignore it)."""
        handle = ctypes.c_void_p(self._window.native.Handle.ToInt64())
        for attribute, value in ((20, 1), (35, 0x0009090A), (36, 0x00929BA3)):
            ctypes.windll.dwmapi.DwmSetWindowAttribute(handle, attribute, ctypes.byref(ctypes.c_int(value)), 4)

    def quit(self) -> None:
        self._quitting.set()
        if self._window:
            self._window.destroy()
