"""The icon near the clock."""

from __future__ import annotations

import threading

import pystray
from pystray import Menu, MenuItem

from . import win
from .picture import picture

COLOURS = {"off": "#6b6b6b", "stopped": "#6b6b6b", "asleep": "#f4f4f4"}
WORDS = {"off": "microphone off", "stopped": "stopped", "asleep": 'say "Hey Jarvis"', "listening": "listening", "hearing": "listening", "thinking": "thinking", "speaking": "speaking"}


class Icon:
    def __init__(self, desktop):
        self._desktop = desktop
        self._icon = pystray.Icon("Jarvis", picture("#f4f4f4"), "Jarvis", Menu(
            MenuItem("Open Jarvis", lambda: desktop.open(), default=True),
            MenuItem("Talk now", lambda: desktop.talk_now(), enabled=lambda item: desktop.talk is not None),
            Menu.SEPARATOR,
            MenuItem("Listen for \"Hey Jarvis\"", lambda: desktop.set_listening(not desktop.listens), checked=lambda item: desktop.listens),
            MenuItem("Start with Windows", lambda: win.start_at_login(not win.starts_at_login()), checked=lambda item: win.starts_at_login()),
            Menu.SEPARATOR,
            MenuItem("Stop everything", lambda: desktop.gate.stop("icon")),
            MenuItem("Quit", lambda: desktop.quit()),
        ))
        self._shown = ()

    def refresh(self) -> None:
        now = self._desktop.live()
        waiting = next((f"{s.name}: {s.doing} {100 * s.done // s.total}%" if s.total else f"{s.name}: {s.doing}" for s in self._desktop.steps if not s.ready), "")
        title, ring = ("Jarvis, " + (now["note"] or waiting or WORDS[now["state"]]))[:127], COLOURS.get(now["state"], "#ff8a3c")
        if (title, ring) != self._shown:
            self._shown, self._icon.title, self._icon.icon = (title, ring), title, picture(ring)

    def notify(self, text: str, title: str) -> None:
        try:
            self._icon.notify(text, title)
        except Exception as err:
            print(f"notification: {err}")

    def start(self) -> None:
        threading.Thread(target=self._icon.run, daemon=True, name="icon").start()

    def stop(self) -> None:
        self._icon.stop()
