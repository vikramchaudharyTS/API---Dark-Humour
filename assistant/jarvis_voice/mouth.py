"""Speaks with the voice built into the system. One thing at a time, and it can be hushed."""

from __future__ import annotations

import queue
import re
import shutil
import subprocess
import sys
import threading
import time


def for_speaking(text: str, limit: int = 900) -> str:
    text = re.sub(r"https?://\S+", "a link", text)
    text = re.sub(r"[*_`#>|]+", " ", text)
    if len(text) > limit:
        cut = text[:limit]
        text = cut[:max(cut.rfind(". "), cut.rfind("\n"), limit // 2) + 1] + " The rest is on your screen."
    return text.strip()


class Mouth:
    def __init__(self, on_finished=lambda text: None):
        self._texts: queue.Queue = queue.Queue()
        self._hush = threading.Event()
        self._on_finished = on_finished
        self.speaking = False
        threading.Thread(target=self._run, daemon=True, name="mouth").start()

    def say(self, text: str) -> None:
        if text := for_speaking(text):
            self.speaking = True
            self._texts.put(text)

    def hush(self) -> None:
        while not self._texts.empty():
            self._texts.get_nowait()
        self._hush.set()

    def _run(self) -> None:
        speak = None
        while True:
            text = self._texts.get()
            self._hush.clear()
            try:
                speak = speak or _voice()
                speak(text, self._hush)
            except Exception as err:
                print(f"could not speak: {err}")
                speak = None
            if self._texts.empty():
                self.speaking = False
                if not self._hush.is_set():
                    self._on_finished(text)


def _voice(file: str = ""):
    """A function that says something out loud (or into a sound file, to test it without speakers)."""
    if sys.platform == "win32":
        import comtypes
        import comtypes.client

        comtypes.CoInitialize()
        voice = comtypes.client.CreateObject("SAPI.SpVoice", dynamic=True)
        if file:
            out = comtypes.client.CreateObject("SAPI.SpFileStream", dynamic=True)
            out.Open(file, 3)
            voice.AudioOutputStream = out

        def speak(text, hush):
            voice.Speak(text, 1 | 16)  # in the background, plain text
            while not voice.WaitUntilDone(80):
                if hush.is_set():
                    voice.Speak("", 1 | 2)  # drop what is left
                    return
        return speak

    program = ["say", "--"] if sys.platform == "darwin" else ["espeak-ng", "--"]
    if not shutil.which(program[0]):
        raise RuntimeError(f"{program[0]} is not installed")

    def speak(text, hush):
        process = subprocess.Popen([*program, text])
        while process.poll() is None:
            if hush.is_set():
                process.terminate()
            time.sleep(0.05)
    return speak
