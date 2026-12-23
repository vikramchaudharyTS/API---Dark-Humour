"""Says things out loud, sentence by sentence. Can be interrupted at any moment."""

from __future__ import annotations

import queue
import re
import threading

from jarvis_brain.sentences import Sentences

_SAY = ((re.compile(r"https?://\S+"), "a link"), (re.compile(r"[*_`#>|~]+"), " "), (re.compile(r"(?<=\d)\s*°\s*C\b"), " degrees"), (re.compile(r"(?<=\d)\s*°\s*F\b"), " degrees Fahrenheit"),
        (re.compile(r"(?<=\d)\s*°"), " degrees"), (re.compile(r"(?<=\d)\s*%"), " percent"), (re.compile(r"\$\s?(\d[\d,]*)\.(\d\d)\b"), r"\1 dollars and \2 cents"),
        (re.compile(r"\$\s?(\d[\d,]*(?:\.\d+)?)(\s(?:thousand|million|billion|trillion))?"), r"\1\2 dollars"), (re.compile(r"€\s?(\d[\d,.]*\d|\d)"), r"\1 euros"), (re.compile(r"£\s?(\d[\d,.]*\d|\d)"), r"\1 pounds"),
        (re.compile(r"(?<=\d)\s?km/h\b"), " kilometres an hour"), (re.compile(r"(?<=\d)\s?mph\b"), " miles an hour"), (re.compile(r"\b(\d{1,2}):00\s?(am|pm)\b", re.I), r"\1 \2"),
        (re.compile(r"(?<=\d),(?=\d{3}\b)"), ""), (re.compile(r"\s&\s"), " and "), (re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F\u200D]"), ""), (re.compile(r"\s+"), " "))


def for_speaking(text: str) -> str:
    for pattern, words in _SAY:
        text = pattern.sub(words, text)
    return text.strip()


class Mouth:
    """voice(text) returns pieces of sound (24 kHz, float32); player plays them."""

    def __init__(self, voice, player):
        self.voice, self.player = voice, player
        self._texts: queue.Queue = queue.Queue()
        self._round = 0  # goes up when it is told to be quiet, so older sentences are dropped
        self._busy = 0
        self._lock = threading.Lock()
        self._quiet = threading.Event()
        threading.Thread(target=self._run, daemon=True, name="mouth").start()

    @property
    def speaking(self) -> bool:
        return self._busy > 0 or self.player.seconds > 0

    def say(self, text: str) -> None:
        cutter = Sentences(0)
        for sentence in cutter.add(text) + cutter.rest():
            with self._lock:
                self._busy += 1
                self._texts.put((self._round, sentence))

    def hush(self) -> str:
        """Stop right now. Returns what was said until here."""
        with self._lock:
            self._round += 1
        return self.player.clear()

    def saying(self) -> str:
        """The words around this moment, to recognise its own echo."""
        return " ".join([*self.player.heard[-2:], self.player.now])

    def _run(self) -> None:
        while True:
            turn, sentence = self._texts.get()
            try:
                if turn == self._round and (words := for_speaking(sentence)) and re.search(r"\w", words):
                    first = True
                    for sound in self.voice(words):
                        with self._lock:
                            if turn != self._round:
                                break
                            if first:
                                self.player.sentence(sentence)
                                first = False
                            self.player.put(sound)
            except Exception as err:
                print(f"could not say it: {type(err).__name__}: {err}")
            finally:
                with self._lock:
                    self._busy -= 1
