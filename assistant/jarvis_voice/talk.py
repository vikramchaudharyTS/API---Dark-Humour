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


AGREEING = frozenset("yeah yea yep yup yes ya ok okay okey k right sure cool nice great good true exactly alright si haan ha hm hmm mhm mm wow oh ah uh um huh really and so".split())  # said while he talks, it means "go on"

# A cough or a word from the next room sometimes comes out as a few words in a language you don't speak.
ENGLISH = frozenset((
    "a about after again all also am an and any are as at back be because but by can close come could day did do does don dont down find for from get give go good got had has have he hello help her here hey "
    "him his how i if ill im in is it its ive just know let like listen look make me more my need new next no not now of off okay on one open or our out over play please put really right say see send she "
    "should show so some start stop take talk tell thank thanks that thats the their them then there they thing this time to today turn two up us very wait want was watch way we well were what whats when "
    "where which who why will with work would yeah yes you your youre").split())
FOREIGN = frozenset("sim mas não nao sí que pero porque então entao esto esta está para por una uno il lo gli che non perché sono della del le les des est pas oui mais avec je tu und ich nicht ist das der die ein eine nie jest tak se na já co jak".split())
SHORT = 7  # words; nobody mishears a whole sentence into another language


def looks_foreign(text: str) -> bool:
    words = _words(text)
    return 0 < len(words) <= SHORT and not any(w in ENGLISH for w in words) and any(w in FOREIGN or re.search(r"[^\W\d_a-zé]", w) for w in words)


# How long to wait in quiet before deciding you've finished. Silence on its own is a poor judge,
# so these work together with what the words say (below) and the Smart Turn model's score.
QUIET_END = 1.6        # seconds of quiet that normally mean "I'm done", when the turn model is helping
QUIET_END_PLAIN = 0.7  # the same, but shorter, for when there is no turn model to lean on
DONE_SCORE = 0.5       # the turn model's line between "still going" (0) and "finished" (1)
PATIENT = 2.3          # when the words trail off mid-thought, wait up to this long for the rest
PATIENT_REAL = 3.0     # a hard real-time cap on that wait, so it can never hang

# Words that open a question. Start a sentence with one and it almost always is a question,
# so once a short pause confirms it we answer straight away instead of sitting there.
QUESTIONERS = frozenset((
    "what whats which who whos whom whose where wheres when whens why how hows "
    "can could will would shall should may might do does did is are am was were have has"
).split())

# A last word that means you're still mid-thought: a joining word, a preposition, an article,
# a pointer like "my", or a filler like "um". End on one of these and we hold on a little longer.
TRAILING = frozenset((
    "a an the to of for with and or but so because if when then than as at by from into about "
    "my your his her our their this that these those is am are was were "
    "um umm uh uhh er erm hmm like"
).split())


def looks_finished(text: str):
    """Reads the words to guess whether a sentence is complete, so we don't go only by silence.

    True  - it comes to a stop or is a clear question: answer it now.
    False - it trails off mid-thought ("...and", "...my", "um"): wait for the rest.
    None  - can't tell from the words alone; let the pause and the turn model decide.
    """
    stripped = text.strip()
    words = _words(stripped)
    if not words:
        return True  # nothing there to wait for
    if stripped[-1] in ",…" or stripped.endswith("...") or words[-1] in TRAILING:
        return False  # a joining word, a comma or a filler: there's more coming
    if stripped[-1] in ".!?":
        return True  # a full stop, question mark or "!": a finished thought
    if words[0] in QUESTIONERS:
        return True  # "what's the time", "can you open chrome": a question, answer it
    return None  # a plain half-sentence with no clear ending


def without_wake_word(text: str) -> str:
    """The recording starts just before the wake word ends, so it is often in the text."""
    return WAKE.sub("", text, count=1).strip() if WAKE.match(text) else text.strip()


def _words(text: str) -> list[str]:
    return re.findall(r"\w+", text.casefold().replace("'", ""))


# Words that speech recognition makes up from half a sound: the end of "...of France is Paris" came back as "It was France."
FILLERS = {"it", "its", "was", "is", "the", "a", "an", "of", "and", "that", "this", "in", "on", "to", "for", "so", "at", "as"}
ASKS = {"is", "was", "are", "do", "does", "did", "can", "could", "will", "would", "should", "has", "have"}


def is_echo(heard: str, saying: str) -> bool:
    """Did it just hear itself?"""
    heard, saying = _words(heard), set(_words(saying))
    if not heard:
        return False
    same = sum(word in saying for word in heard)
    if same >= 0.7 * len(heard):
        return True
    telling = [word for word in heard if word not in FILLERS]
    return len(heard) <= 5 and heard[0] not in ASKS and bool(telling) and all(word in saying for word in telling)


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
        self._english = 0  # how often you've spoken English so far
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
        needed = 3 if self.mouth.player.total > 3 else 5  # he only holds his breath until it's clear what it was; at first the echo canceller needs a moment to learn the room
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
        done = self._quiet >= (QUIET_END if self._turn else QUIET_END_PLAIN) * SECOND or len(self._recording) > 60 * SECOND
        if not done and self._turn and self._quiet in (3, 8, 14):  # a quick peek at how the sentence sounds
            done = self._turn(np.concatenate(self._recording)) > DONE_SCORE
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

    def _just_noise(self, text: str, named: bool, over: bool) -> bool:
        """Nothing that needs an answer: he goes on with what he was doing."""
        words = _words(text)
        if not words:
            return True
        if over:
            if " ".join(words) in NODS or is_echo(text, self.mouth.saying()):
                return True
            asking = "?" in self.mouth.player.now  # then "yeah" is an answer
            if all(word in AGREEING for word in words) and not asking:
                return True
        if self._english >= 2 and not named and looks_foreign(text):
            print(f"not for me, I think: {len(words)} words that aren't English")
            return True
        self._english += any(word in ENGLISH for word in words)
        return False

    def _superseded(self, number: int) -> bool:
        """You went on talking, so a longer version of this is on its way."""
        with self._deciding:
            self._skipped = self._again and (self._recording is not None or number != self._number)
            return self._skipped

    def _goes_on(self, number: int) -> bool:
        """You seem to be looking for a word: a little more patience than usual."""
        began = time.monotonic()
        while self._recording is None and number == self._number and self._time - self._ended < PATIENT and time.monotonic() - began < PATIENT_REAL:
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
                # have you finished, or are you still thinking? read the words first; when they
                # can't say on their own, let the turn model break the tie before we jump in.
                finished = looks_finished(text)
                if finished is None and self._turn is not None:
                    finished = self._turn(sound) >= DONE_SCORE
                if finished is False and self._goes_on(number):
                    continue
                if self._just_noise(text, named, over):
                    self.mouth.player.paused = False
                    self.expecting = expected
                    if named and not _words(text):
                        self._on_called()
                    continue
                self.mouth.hush()
                self._on_text(text, over or again)
            except Exception:
                traceback.print_exc()
                self.expecting = False
                self.mouth.player.paused = False
