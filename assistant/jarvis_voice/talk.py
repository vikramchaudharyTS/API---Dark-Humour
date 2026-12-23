"""The conversation: when to listen, when you are done talking, and when you interrupt.

Asleep, it only waits for "Hey Jarvis". Awake, you just talk, like on the phone, until
nobody has said anything for a while. Until it is awake, sound is only kept for about a
second in memory. Sound is never saved and never leaves the computer.
"""

from __future__ import annotations

import queue
import re
import threading
import time
import traceback
from collections import deque

import numpy as np

from .wake import BLOCK, RATE, Speech, WakeWord

SECOND = RATE / BLOCK  # blocks per second
WAKE = re.compile(r"\W*(?:(?:hey|hi|hello|ok|okay|yo|a|hej|hé)\W+)?(?:jarvis|jarvi|javis|travis|jervis|garvis|charvis)\b\W*", re.IGNORECASE)
NODS = {"mm", "mhm", "mmhmm", "mm hmm", "hmm", "uh huh", "uhhuh", "wow", "ha", "haha", "um", "uh", "oh", "ah"}  # you listening, not interrupting


# With one of these at the end, and no full stop heard, you are looking for the next word.
UNFINISHED = re.compile(r".*(?:,|…|\.\.\.|\b(?:an?|the|to|of|for|with|and|or|but|so|because|if|when|than|as|at|by|from|into|about|my|your|his|her|our|their|um|uh|like))", re.IGNORECASE | re.DOTALL)


def without_wake_word(text: str) -> str:
    """The recording starts just before the wake word ends, so it is often in the text."""
    return WAKE.sub("", text, count=1).strip() if WAKE.match(text) else text.strip()


def _words(text: str) -> list[str]:
    return re.findall(r"\w+", text.casefold().replace("'", ""))


def is_echo(heard: str, saying: str) -> bool:
    """Did it just hear itself?"""
    heard, saying = _words(heard), set(_words(saying))
    return bool(heard) and sum(word in saying for word in heard) >= 0.7 * len(heard)


class Talk:
    """Feed it 80 ms blocks with hear(). It calls on_text(text, interrupted) from a thread of its own."""

    def __init__(self, transcribe, mouth, on_text, on_called=lambda: None, on_wake=lambda: None, turn=None, sensitivity: float = 0.5, idle: float = 30):
        self._wake, self._speech, self._turn = WakeWord(), Speech(), turn
        self._transcribe, self.mouth = transcribe, mouth
        self._on_text, self._on_called, self._on_wake = on_text, on_called, on_wake
        self._threshold = 1 - min(max(sensitivity, 0.05), 0.95)
        self.idle = idle  # seconds of silence after which it goes back to sleep
        self.awake = False
        self.expecting = False  # you said something and the answer isn't finished
        self._recording: list | None = None
        self._before: deque = deque(maxlen=round(1.2 * SECOND))
        self._scores: deque = deque(maxlen=6)
        self._time = self._active = self._ended = 0.0
        self._last_sound, self._number, self._again = None, 0, False
        self._skipped, self._deciding = False, threading.Lock()
        self._jobs: queue.Queue = queue.Queue()
        threading.Thread(target=self._understand, daemon=True, name="understanding").start()

    @property
    def state(self) -> str:
        if self._recording is not None and (self._talked or self._named):
            return "hearing"
        if self.mouth.speaking:
            return "speaking"
        if self.expecting:
            return "thinking"
        return "listening" if self.awake else "asleep"

    def start(self) -> None:
        """Listen without the wake word."""
        self.awake, self._active = True, self._time

    def sleep(self) -> None:
        self.awake, self._recording = False, None
        self._before.clear()
        self._wake.reset()

    def answered(self) -> None:
        """The answer is complete (it may still be speaking)."""
        self.expecting = False
        self._active = self._time

    # --- every 80 ms -----------------------------------------------------------------------
    def hear(self, block: np.ndarray) -> None:
        self._time += BLOCK / RATE
        speaking = self.mouth.speaking
        if self._recording is not None:
            return self._record(block)
        self._before.append(block)
        called = self._wake.score(block) >= self._threshold
        if called:
            self._wake.reset()
            self.mouth.hush() if speaking else None
            self.awake = True
            self._begin(named=True)
            return self._on_wake()
        if not self.awake:
            return
        score = self._speech.score(block)
        self._scores.append(score)
        if speaking:
            self._active = self._time
            self._notice_interruption(score)
        elif score > 0.5 and len(self._scores) > 1 and self._scores[-2] > 0.5:
            self._begin()
        elif self.expecting:
            self._active = self._time
        elif self._time - self._active > self.idle:
            self.sleep()

    def _notice_interruption(self, score: float) -> None:
        if score > 0.3:
            self.mouth.player.duck()
        needed = 3 if self.mouth.player.total > 3 else 5  # the echo canceller needs a moment to learn the room
        if sum(s > 0.5 for s in self._scores) >= needed:
            self._begin(over=True)
            self.mouth.player.paused = True

    def _begin(self, named: bool = False, over: bool = False) -> None:
        self._recording = list(self._before)[-(15 if named else 8):]
        self._named, self._over, self._expected = named, over, self.expecting
        self._talked, self._quiet = 0 if named else 2, 0
        self._again = False
        thinking = self.expecting and (not over or self.mouth.player.paused)  # paused: it is still working out what you said
        if thinking and self._last_sound is not None and self._time - self._ended < 2.5:
            self._recording = [self._last_sound, *self._recording]  # you weren't finished after all
            self._again = True
        self._before.clear()
        self._scores.clear()

    def _record(self, block: np.ndarray) -> None:
        self._recording.append(block)
        if self._speech.score(block) > 0.5:
            self._talked, self._quiet = self._talked + 1, 0
        else:
            self._quiet += 1
        if self._talked < 3:  # the end of "Jarvis" itself, a cough or a click
            if self._quiet > (0.9 * SECOND if self._named else 0.5 * SECOND):
                with self._deciding:
                    lost = self._again and self._skipped
                    self._recording = self._recording if lost else None
                self._active = self._time
                if lost:  # that was hardly anything, but what you said before it still counts
                    self._pass_on()
                elif self._over:
                    self.mouth.player.paused = False
                elif self._named:
                    self._speech.reset()
                    self._on_called()
            return
        done = self._quiet >= (1.6 if self._turn else 0.7) * SECOND or len(self._recording) > 60 * SECOND
        if not done and self._turn and self._quiet in (3, 8, 14):
            done = self._turn(np.concatenate(self._recording)) > 0.5
        if done:
            self._pass_on()

    def _pass_on(self) -> None:
        with self._deciding:
            self._last_sound, self._recording = np.concatenate(self._recording), None
            self._ended = self._active = self._time
            self.expecting, self._skipped = True, False
            self._number += 1
        self._speech.reset()
        self._jobs.put((self._number, self._last_sound, self._named, self._over, self._again, self._expected))

    def _superseded(self, number: int) -> bool:
        """You went on talking, so a longer version of this is on its way."""
        with self._deciding:
            self._skipped = self._again and (self._recording is not None or number != self._number)
            return self._skipped

    def _goes_on(self, number: int) -> bool:
        """You seem to be looking for a word: a little more patience than usual."""
        began = time.monotonic()
        while self._recording is None and number == self._number and self._time - self._ended < 1.6 and time.monotonic() - began < 3:
            time.sleep(0.02)
        return self._superseded(number)

    # --- in its own thread, because it takes a moment --------------------------------------------
    def _understand(self) -> None:
        while True:
            number, sound, named, over, again, expected = self._jobs.get()
            try:
                text = without_wake_word(self._transcribe(sound))
                if self._superseded(number):
                    continue
                if UNFINISHED.fullmatch(text) and self._goes_on(number):
                    continue
                words = _words(text)
                if not words or over and (" ".join(words) in NODS or is_echo(text, self.mouth.saying())):
                    self.mouth.player.paused = False
                    self.expecting = expected
                    if named and not words:
                        self._on_called()
                    continue
                self.mouth.hush()
                self._on_text(text, over or again)
            except Exception:
                traceback.print_exc()
                self.expecting = False
                self.mouth.player.paused = False
