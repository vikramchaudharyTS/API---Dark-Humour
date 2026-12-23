"""The icon near the clock."""

from __future__ import annotations

import pystray
from pystray import Menu, MenuItem

from . import win
from .picture import picture


class Icon:
    def __init__(self, desktop):
        self._desktop = desktop
        listening = lambda item: not desktop.mic.muted.is_set()
        self._icon = pystray.Icon("Jarvis", picture("#f4f4f4"), "Jarvis", Menu(
            MenuItem("Open Jarvis", lambda: desktop.open(), default=True),
            MenuItem("Talk now", lambda: desktop.talk_now(), enabled=listening),
            Menu.SEPARATOR,
            MenuItem("Listen for \"Hey Jarvis\"", lambda: desktop.set_listening(desktop.mic.muted.is_set()), checked=listening),
            MenuItem("Start with Windows", lambda: win.start_at_login(not win.starts_at_login()), checked=lambda item: win.starts_at_login()),
            Menu.SEPARATOR,
            MenuItem("Stop everything", lambda: desktop.gate.stop("icon")),
            MenuItem("Quit", lambda: self._icon.stop()),
        ))
        self._ring = "#f4f4f4"

    def refresh(self) -> None:
        texts = [t for t in self._desktop.panel.status.values() if t]
        self._icon.title = ("Jarvis: " + ". ".join(texts))[:127]
        ring = "#e4002b" if "I'm listening" in texts else "#6b6b6b" if self._desktop.mic.muted.is_set() else "#f4f4f4"
        if ring != self._ring:
            self._ring, self._icon.icon = ring, picture(ring)

    def notify(self, text: str, title: str) -> None:
        self._icon.notify(text, title)

    def run(self) -> None:
        self._icon.run()
