"""Always listening, on this computer: wait for "Hey Jarvis", record until you stop, turn it into text.

Until the wake word is heard, sound is only kept for about a second in memory. It is
never saved and never leaves the computer.
"""

from __future__ import annotations

import os
import queue
import re
import threading
import time
from collections import deque

import numpy as np

from .wake import BLOCK, RATE, Speech, WakeWord

SECOND = RATE / BLOCK  # blocks per second
WAKE = re.compile(r"\W*(?:(?:hey|hi|hello|ok|okay|yo|a|hej|hé)\W+)?(?:jarvis|jarvi|javis|travis|jervis|garvis)\b\W*", re.IGNORECASE)


def without_wake_word(text: str) -> str:
    """The recording starts just before the wake word ends, so it is often in the text."""
    return WAKE.sub("", text, count=1).strip() if WAKE.match(text) else text.strip()


class Whisper:
    def __init__(self, model: str, language: str, folder: str | None = None):
        from faster_whisper import WhisperModel

        make = lambda local: WhisperModel(model, device="cpu", compute_type="int8", cpu_threads=min(8, os.cpu_count() or 4), download_root=folder, local_files_only=local)
        try:
            self._model = make(True)  # once it is here, starting up needs no internet
        except Exception:
            self._model = make(False)
        self._language = language or None

    def __call__(self, sound: np.ndarray) -> str:
        segments, _ = self._model.transcribe(sound.astype(np.float32) / 32768, language=self._language, vad_filter=True,
                                             condition_on_previous_text=False, initial_prompt="Hey Jarvis,")
        return " ".join(s.text.strip() for s in segments if s.no_speech_prob < 0.8).strip()


class Ears:
    """Feed it sound blocks with hear(). It calls on_wake(), then on_text(text) or on_nothing()."""

    def __init__(self, transcribe, on_wake, on_text, on_nothing=lambda: None, sensitivity: float = 0.5, pause: float = 0.8, patience: float = 6):
        self._wake, self._speech, self._transcribe = WakeWord(), Speech(), transcribe
        self._on_wake, self._on_text, self._on_nothing = on_wake, on_text, on_nothing
        self._threshold = 1 - min(max(sensitivity, 0.05), 0.95)
        self._pause, self._patience = pause * SECOND, patience * SECOND
        self._before: deque = deque(maxlen=round(1.2 * SECOND))
        self._recording: list | None = None

    @property
    def recording(self) -> bool:
        return self._recording is not None

    def listen(self, before: list = ()) -> None:
        """Start recording now, without the wake word."""
        self._recording, self._talked, self._quiet = list(before), 0, 0
        self._speech.reset()

    def forget(self) -> None:
        self._recording = None
        self._before.clear()
        self._wake.reset()

    def hear(self, block: np.ndarray) -> None:
        if self._recording is None:
            self._before.append(block)
            if self._wake.score(block) >= self._threshold:
                self.listen(self._before)
                self._on_wake()
            return
        self._recording.append(block)
        if self._speech.score(block) > 0.5:
            self._talked, self._quiet = self._talked + 1, 0
        else:
            self._quiet += 1
        said_something = self._talked >= 0.3 * SECOND  # less than that is the end of "Jarvis" itself
        if (said_something and self._quiet >= self._pause) or len(self._recording) >= 30 * SECOND:
            sound = np.concatenate(self._recording)
            self.forget()
            text = without_wake_word(self._transcribe(sound))
            self._on_text(text) if re.search(r"\w", text) else self._on_nothing()
        elif not said_something and self._quiet >= self._patience:
            self.forget()
            self._on_nothing()


BLOCKED = "The microphone is switched off or blocked" + (". Look at Settings > Privacy & security > Microphone" if os.name == "nt" else "")


class Microphone:
    """Sound from the default microphone. Finds it again after a headset is unplugged or the PC wakes up."""

    def __init__(self, on_state=lambda text: None):
        self._blocks: queue.Queue = queue.Queue(maxsize=round(40 * SECOND))
        self._on_state = on_state
        self.muted = threading.Event()

    def _store(self, data, frames, when, status) -> None:
        if not self.muted.is_set():
            try:
                self._blocks.put_nowait(data[:, 0].copy())
            except queue.Full:
                pass

    def drop(self) -> None:
        """Skip what was said while nobody was listening."""
        while not self._blocks.empty():
            self._blocks.get_nowait()

    def __iter__(self):
        import sounddevice

        while True:
            try:
                with sounddevice.InputStream(samplerate=RATE, channels=1, dtype="int16", blocksize=BLOCK, callback=self._store):
                    self._on_state("")
                    silent_since = sound_at = time.monotonic()
                    told = False
                    while time.monotonic() - silent_since < 5:
                        try:
                            block = self._blocks.get(timeout=1)
                        except queue.Empty:
                            if self.muted.is_set():
                                silent_since = time.monotonic()
                            continue
                        silent_since = time.monotonic()
                        if block.any():
                            sound_at = silent_since
                            if told:
                                told = False
                                self._on_state("")
                        elif silent_since - sound_at > 10 and not told:  # a real microphone is never perfectly silent
                            told = True
                            self._on_state(BLOCKED)
                        yield block
            except Exception as err:
                self._on_state(f"No microphone: {err}")
            time.sleep(3)
            sounddevice._terminate()  # the list of devices is only read at start-up
            sounddevice._initialize()
