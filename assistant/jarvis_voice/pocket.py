"""Jarvis's voice: Pocket TTS by Kyutai, running on this computer.

The program (MIT License) comes with the installer. It only answers to this computer. The
model and the voices (CC BY 4.0, https://huggingface.co/kyutai/pocket-tts) are downloaded once.
"""

from __future__ import annotations

import http.client
import os
import socket
import subprocess
import threading
import time
import urllib.parse
import zipfile
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from jarvis_common.fetch import Part, fetch
from jarvis_common.system import NO_WINDOW, end_with_me

RATE = 24_000
_REPO, _REVISION = "kyutai/pocket-tts-without-voice-cloning", "0fc18535ef60b43603130f82832a2b6dbbe6b04b"
_FOLDER = f"hub/models--{_REPO.replace('/', '--')}/snapshots/{_REVISION}/languages/english"


def _part(name: str, size: int, sha256: str) -> Part:
    return Part(f"https://huggingface.co/{_REPO}/resolve/{_REVISION}/languages/english/{name}", name, size, sha256)


PROGRAM = Part("https://github.com/kyutai-labs/pocket-tts/releases/download/v4.0.1/pocket-tts-3.3.0-x86_64-pc-windows-msvc.zip", "pocket-tts.zip", 7914990,
               "98753041f2e65744b989776f87bccb93f1f574a08afe1890c5427ec94cd6309c")
MODEL = (_part("model.safetensors", 219029196, "4c56cbd171c63e8a26ea61f5d48b8a0cd8f3c51f4652c0ab9a19bfcced8c931d"),
         _part("tokenizer.json", 245020, "f498428e1eafee50492f7be13dc9bfafcfc12e508cd0eb1b01c92ecd5d8c6687"))


@dataclass(frozen=True)
class Voice:
    name: str
    about: str
    loudness: float  # as recorded; evened out when playing
    size: int
    sha256: str


VOICES = {
    "charles": Voice("Charles", "British man, southern", 0.074, 6195000, "007c66f069aa3a564139974e5d4e1e1902ae95d91e76963bee64f4309a75cf8f"),
    "paul": Voice("Paul", "British man, Nottingham", 0.092, 6833976, "940ebd4c051aec0a9f7802f5ba36f3265be68029f5ae01c4b1322d50cfb4e03d"),
    "peter_yearsley": Voice("Peter", "British man, storyteller", 0.030, 3639088, "f0eb3f23bb8e2ce5203a27ee4369ebeba07eda564cecebd84ccbdb4d9507cbca"),
    "george": Voice("George", "American man", 0.091, 5900088, "566330f66e20f95efd4fbea1e399e26dd84cf8e3ab1606e0114604e473dbc9fd"),
    "michael": Voice("Michael", "American man", 0.083, 7128888, "9f6538650ed3b664ab847d05244f51f04db22ce7ea00e2b285f51d91d6308ce0"),
    "bill_boerst": Voice("Bill", "American man, storyteller", 0.042, 6539064, "a4510681c5ca6ac978b9fee83fc8a0d6569f7627b380caab0c5d23c53e4c0607"),
    "vera": Voice("Vera", "British woman, southern", 0.103, 6686520, "fe136ebb9c88b65803e73ab8fc04fcc7faaa5aa790559bdab3d2382826eea44a"),
    "fantine": Voice("Fantine", "British woman, Manchester", 0.088, 6440760, "2c3cde0d2324a9bf4d77dc28f9bfb9fe78e8e1f8c29a412f035fb4855b09fda3"),
    "eponine": Voice("Eponine", "Scottish woman", 0.095, 6932280, "ea923ff050147966af1c7ebd0978fd16f099ead813dfcd1fd2f927d709307f50"),
    "jane": Voice("Jane", "American woman", 0.086, 7325496, "f802b7b0ce91578dc5448e1cdf4827695e64a34cc6b2f95989dc335082522887"),
    "eve": Voice("Eve", "American woman", 0.073, 6145848, "4444e6c2671a068ce385bba95fa6dd079e6432e51979ad1bfccd48d618363412"),
}
DEFAULT = "charles"
LOUDNESS = 0.11


def tidy(pieces, gain: float = 1.0, before: float = 0.04, after: float = 0.24):
    """Cuts the silence around a sentence, so it starts at once and the pauses between sentences sound natural."""
    started, held = False, np.zeros(0, np.float32)
    for piece in pieces:
        held = np.concatenate([held, piece * gain])
        loud = np.flatnonzero(np.abs(held) > 0.02)
        if not len(loud):
            if not started:
                held = held[-round(before * RATE):]
            continue
        start = 0 if started else max(0, loud[0] - round(before * RATE))
        started, end = True, loud[-1] + 1
        yield np.tanh(held[start:end])  # tanh: louder without crackling
        held = held[end:]
    if started:
        rest = held[:round(after * RATE)]
        yield rest * np.linspace(1, 0, len(rest), dtype=np.float32) if len(rest) else rest


class Pocket:
    """Call it with a sentence to get its sound in pieces, as they are made."""

    def __init__(self, program: Path, folder: Path, chosen=lambda: DEFAULT):
        self._program, self._home, self._chosen = program, folder, chosen
        self._files = folder / _FOLDER
        self._process: subprocess.Popen | None = None
        self._port, self._lock = 0, threading.Lock()

    @staticmethod
    def size(voice: str) -> int:
        return sum(part.size for part in MODEL) + VOICES[voice].size

    def _voice_file(self, voice: str, progress=lambda done: None) -> Path:
        info = VOICES[voice]
        return fetch(_part(f"embeddings/{voice}.safetensors", info.size, info.sha256), self._files, progress)

    def prepare(self, progress=lambda done: None) -> None:
        """Download what is missing and start. Raises OSError without internet the first time."""
        done = 0
        for part in MODEL:
            fetch(part, self._files, lambda bytes_, done=done: progress(done + bytes_))
            done += part.size
        self._voice_file(self._chosen(), lambda bytes_: progress(done + bytes_))
        self._start()

    def fetch_all(self) -> None:
        for voice in VOICES:
            self._voice_file(voice)

    def _start(self) -> None:
        with self._lock:
            if self._process and self._process.poll() is None:
                return
            text = Path(__file__).with_name("pocket.yaml").read_text(encoding="utf-8")
            quoted = lambda name: "'" + str(self._files / name).replace("'", "''") + "'"
            settings = self._home / "voice.yaml"
            settings.write_text(text.replace("WEIGHTS", quoted("model.safetensors")).replace("TOKENIZER", quoted("tokenizer.json")), encoding="utf-8")
            with socket.create_server(("127.0.0.1", 0)) as free:
                self._port = free.getsockname()[1]
            log = open(self._home / "voice.log", "wb")
            self._process = subprocess.Popen(
                [str(self._program), "serve", "--host", "127.0.0.1", "--port", str(self._port), "--config", str(settings), "--default-voice", str(self._voice_file(self._chosen()))],
                stdin=subprocess.DEVNULL, stdout=log, stderr=log, creationflags=NO_WINDOW,
                # everything is on disk already, and it must not go looking for updates
                env={**os.environ, "HF_HOME": str(self._home), "HF_HUB_CACHE": str(self._home / "hub"), "HF_ENDPOINT": "http://127.0.0.1:9"})
            end_with_me(self._process)
            for _ in range(600):
                if self._process.poll() is not None:
                    break
                try:
                    link = http.client.HTTPConnection("127.0.0.1", self._port, timeout=2)
                    link.request("GET", "/health")
                    if link.getresponse().status == 200:
                        return
                except OSError:
                    pass
                time.sleep(0.1)
            self.stop()
            raise RuntimeError("the voice doesn't start: " + (self._home / "voice.log").read_text(errors="replace")[-500:])

    def stop(self) -> None:
        if self._process:
            self._process.kill()
            self._process.wait()
            self._process = None

    def __call__(self, text: str, voice: str = ""):
        voice = voice if voice in VOICES else self._chosen()
        yield from tidy(self._speak(text, voice), LOUDNESS / VOICES[voice].loudness)

    def _speak(self, text: str, voice: str):
        self._voice_file(voice)
        form = urllib.parse.urlencode({"text": text, "voice_url": f"hf://{_REPO}/languages/english/embeddings/{voice}.safetensors@{_REVISION}"})
        for attempt in (1, 2):
            self._start()
            link = http.client.HTTPConnection("127.0.0.1", self._port, timeout=60)
            try:
                link.request("POST", "/tts", form, {"Content-Type": "application/x-www-form-urlencoded"})
                answer = link.getresponse()
                break
            except OSError:
                link.close()
                if attempt == 2:
                    raise
                self.stop()
        try:  # leaving early closes the connection, and then it stops working on this sentence
            if answer.status != 200:
                raise RuntimeError(f"voice: {answer.status} {answer.read(300)!r}")
            answer.read(44)
            left = b""
            while data := answer.read1(8192):
                data = left + data
                whole = len(data) // 2 * 2
                left = data[whole:]
                yield np.frombuffer(data[:whole], np.int16).astype(np.float32) / 32768
        finally:
            link.close()


if __name__ == "__main__":  # build.sh: python -m jarvis_voice.pocket FOLDER puts the program there
    import sys

    folder = Path(sys.argv[1])
    package = fetch(PROGRAM, folder)
    with zipfile.ZipFile(package) as files:
        name = next(n for n in files.namelist() if n.endswith("pocket-tts.exe"))
        (folder / "pocket-tts.exe").write_bytes(files.read(name))
        print("inside:", files.namelist())
    package.unlink()
