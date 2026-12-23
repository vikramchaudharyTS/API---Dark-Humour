"""Microphone and speakers as one: Jarvis's own voice is taken out of what it hears.

Without that it would hear itself through the laptop's speakers and answer itself, and
you could not interrupt it. The echo canceller is WebRTC's, the one browsers use for calls.
"""

from __future__ import annotations

import os
import queue
import threading
import time
from collections import deque

import numpy as np

from .wake import BLOCK, RATE

OUT, VOICE = 48_000, 24_000  # what the speakers get, what voices make
TICK = OUT // 100  # everything happens in steps of 10 ms
BLOCKED = "Windows is blocking the microphone. Turn it on under Settings, Privacy & security, Microphone" if os.name == "nt" else "The microphone is switched off or blocked"


class Echo:
    """far(): what the speakers play. near(): what the microphone hears, cleaned."""

    def __init__(self):
        try:
            from livekit import rtc

            self._rtc = rtc
            self._filter = rtc.AudioProcessingModule(echo_cancellation=True, noise_suppression=False, high_pass_filter=True, auto_gain_control=False)
        except Exception as err:  # better to talk without it than not at all
            print(f"no echo cancelling: {err}")
            self._filter = None

    def far(self, sound: np.ndarray) -> None:
        if self._filter:
            self._filter.process_reverse_stream(self._rtc.AudioFrame(bytearray(sound.tobytes()), OUT, 1, len(sound)))

    def near(self, sound: np.ndarray, delay: int = 100) -> np.ndarray:
        if not self._filter:
            return sound
        frame = self._rtc.AudioFrame(bytearray(sound.tobytes()), RATE, 1, len(sound))
        self._filter.set_stream_delay_ms(delay)
        self._filter.process_stream(frame)
        return np.frombuffer(frame.data, np.int16).copy()


class Upsampler:
    """24 kHz to 48 kHz, piece by piece without clicks."""
    _TAPS = np.sinc((np.arange(63) - 31) / 2) * np.hamming(63)

    def __init__(self):
        self._tail = np.zeros(62, np.float32)

    def __call__(self, sound: np.ndarray) -> np.ndarray:
        wide = np.zeros(len(sound) * 2, np.float32)
        wide[::2] = sound
        wide = np.concatenate([self._tail, wide])
        self._tail = wide[-62:]
        return np.convolve(wide, self._TAPS, "valid").astype(np.float32)


class Player:
    """The queue in front of the speakers. Knows which sentence is being heard right now."""

    def __init__(self):
        self._lock, self._queue, self._raise = threading.Lock(), deque(), Upsampler()
        self._volume, self._ducked, self.paused = 1.0, 0, False
        self._over = 0
        self.now, self.heard = "", []  # the sentence being played, and those before it in this answer
        self._chime = np.zeros(0, np.float32)
        self.level, self.total = 0.0, 0.0  # loudness 0 to 1, and seconds of voice played since the start

    def sentence(self, text: str) -> None:
        with self._lock:
            self._queue.append(text)

    def put(self, sound: np.ndarray) -> None:
        sound = self._raise(sound)
        with self._lock:
            self._queue.append(sound)

    @property
    def seconds(self) -> float:
        with self._lock:
            return sum(len(item) for item in self._queue if not isinstance(item, str)) / OUT

    def chime(self) -> None:
        """A soft double tone: I'm listening."""
        t = np.arange(round(0.16 * OUT)) / OUT
        tone = lambda hz: np.sin(2 * np.pi * hz * t) * np.minimum(t / 0.008, 1) * np.exp(-t * 22)
        sound = np.zeros(round(0.25 * OUT))
        sound[:len(t)] += tone(660)
        sound[-len(t):] += tone(990)
        self._chime = (sound * 0.14).astype(np.float32)

    def duck(self) -> None:
        """Speak softly for half a second, to find out whether somebody is talking."""
        self._ducked = 48

    def clear(self) -> str:
        """Stop talking. Returns what was heard of it."""
        with self._lock:
            self._queue.clear()
            heard, self.now, self.heard = [*self.heard, self.now], "", []
            self.paused = False
            self._raise = Upsampler()
        return " ".join(heard).strip()

    def frame(self) -> np.ndarray:
        """The next 10 ms for the speakers."""
        out, filled = np.zeros(TICK, np.float32), 0
        self._ducked -= self._ducked > 0
        target = 0.0 if self.paused else 0.2 if self._ducked else 1.0
        if not (self.paused and self._volume == 0):
            with self._lock:
                while filled < TICK and self._queue:
                    item = self._queue.popleft()
                    if isinstance(item, str):
                        if self.now:
                            self.heard.append(self.now)
                        self.now = item
                        continue
                    self._over = 0
                    part = item[:TICK - filled]
                    out[filled:filled + len(part)] = part
                    filled += len(part)
                    if len(part) < len(item):
                        self._queue.appendleft(item[len(part):])
                self._over += not self._queue
                if self._over == 40 and self.now:  # nothing new for 0.4 s: that was the end of it
                    self.heard, self.now = [*self.heard, self.now], ""
        if self._volume != target:  # glide, or it clicks
            step = float(np.clip(target - self._volume, -0.25, 0.1))
            out *= np.linspace(self._volume, self._volume + step, TICK, dtype=np.float32)
            self._volume = round(self._volume + step, 6)
        else:
            out *= self._volume
        if len(self._chime):
            part, self._chime = self._chime[:TICK], self._chime[TICK:]
            out[:len(part)] += part
        self.total += filled / OUT
        self.level = max(float(np.sqrt(np.mean(out * out))) * 4, self.level * 0.85)
        return out


def _open(kind, which: str, **settings):
    """WASAPI first (quick), then whatever Windows offers."""
    import sounddevice

    for api in sounddevice.query_hostapis():
        device = api[f"default_{which}_device"]
        if "WASAPI" in api["name"] and device >= 0:
            try:
                stream = kind(device=device, extra_settings=sounddevice.WasapiSettings(auto_convert=True), **settings)
                stream.start()
                return stream
            except sounddevice.PortAudioError as err:
                print(f"{which} through WASAPI: {err}")
    stream = kind(**settings)
    stream.start()
    return stream


class Room:
    """Iterate over it for what is heard, in blocks of 80 ms. player is its voice."""

    def __init__(self, on_problem=lambda text: None, devices=lambda: None):
        self.player, self.echo, self.muted = Player(), Echo(), threading.Event()
        self.level = 0.0  # loudness of the microphone, 0 to 1
        self._blocks: queue.Queue = queue.Queue(maxsize=round(30 * RATE / BLOCK))
        self._on_problem, self._devices = on_problem, devices
        self._parts, self._output, self._delay, self._speakers = [], None, 100, False

    # --- speakers ------------------------------------------------------------------------
    def _play(self, data, frames, when, status) -> None:
        for at in range(0, frames, TICK):
            sound = self.player.frame()
            data[at:at + TICK] = sound[:, None]
            self.echo.far((np.clip(sound, -1, 1) * 32767).astype(np.int16))

    def speakers(self, on: bool) -> None:
        """Only open while there is a conversation, so other programs and headsets aren't disturbed all day."""
        self._speakers = on

    def _match(self, on: bool) -> None:
        import sounddevice

        if on and self._output is None:
            try:
                self._output = _open(sounddevice.OutputStream, "output", samplerate=OUT, channels=2, dtype="float32", blocksize=TICK * 2, latency=0.08, callback=self._play)
            except Exception as err:
                print(f"speakers: {type(err).__name__}: {err}")
                self._on_problem("I can't find any speakers")
                self._speakers = False
        elif not on and self._output is not None:
            output, self._output = self._output, None
            output.close()

    # --- microphone ------------------------------------------------------------------------
    def _listen(self, data, frames, when, status) -> None:
        sound = data[:, 0]
        if self._output is not None:
            sound = np.concatenate([self.echo.near(part, self._delay) for part in sound.reshape(-1, RATE // 100)])
        self.level = max(min(float(np.sqrt(np.mean((sound / 32768.0) ** 2))) * 12, 1.0), self.level * 0.85)
        self._parts.append(sound.copy())
        if len(self._parts) * frames >= BLOCK:
            block, self._parts = np.concatenate(self._parts), []
            try:
                self._blocks.put_nowait((block, bool(data.any())))
            except queue.Full:
                pass

    def __iter__(self):
        import sounddevice

        if os.name == "nt":
            import ctypes

            ctypes.windll.ole32.CoInitializeEx(None, 0)  # WASAPI wants this in the thread that opens the streams
        while True:
            while self.muted.is_set():  # really closed, so Windows shows that nobody is listening
                self.level = 0.0
                self._match(self._speakers)
                time.sleep(0.05)
            devices = self._devices()
            try:
                microphone = _open(sounddevice.InputStream, "input", samplerate=RATE, channels=1, dtype="int16", blocksize=RATE // 50, latency="low", callback=self._listen)
                try:
                    self._delay = min(round((microphone.latency + 0.08) * 1000), 400)
                    self._on_problem("")
                    yield from self._while_working(devices)
                finally:
                    microphone.close()
            except Exception as err:
                print(f"microphone: {type(err).__name__}: {err}")
                try:  # when Windows forbids it, the microphone is on the list but can't be opened
                    there = any(device["max_input_channels"] for device in sounddevice.query_devices())
                except sounddevice.PortAudioError:
                    there = False
                self._on_problem(BLOCKED if there else "I can't find a microphone")
                time.sleep(2)
            if not self.muted.is_set():
                self._match(False)
                sounddevice._terminate()  # the list of devices is only read at the start
                sounddevice._initialize()

    def _while_working(self, devices):
        """Until the microphone goes silent, or you plug in a headset."""
        last = sound = checked = time.monotonic()
        blocked = False
        while (now := time.monotonic()) - last < 4:
            self._match(self._speakers)
            if now - checked > 3 and not self.player.seconds:
                checked = now
                if self._devices() != devices:
                    return
            try:
                block, alive = self._blocks.get(timeout=1)
            except queue.Empty:
                continue
            last = now
            if self.muted.is_set():
                return
            if alive:
                sound = now
            if blocked != (now - sound > 8):  # a real microphone is never perfectly silent
                blocked = not blocked
                self._on_problem(BLOCKED if blocked else "")
            yield block
