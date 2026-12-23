"""Keeps the local language model ready: installs and starts Ollama, downloads the model once."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from jarvis_common.fetch import Part, fetch
from jarvis_common.system import NO_WINDOW, end_with_me

OLLAMA = Part("https://github.com/ollama/ollama/releases/download/v0.40.25/OllamaSetup.exe", "OllamaSetup.exe", 2108669680,
              "60604424688d1f4faf091db6fc83b7c995124f2f5880ef49385108cd8fad2489")
WINGET = ["winget", "install", "--id", "Ollama.Ollama", "-e", "--source", "winget", "--silent",
          "--accept-package-agreements", "--accept-source-agreements", "--disable-interactivity"]


@dataclass
class Step:
    """One thing that has to be ready before the first conversation, as shown in the window."""
    name: str
    doing: str = ""
    done: int = 0
    total: int = 0
    ready: bool = False
    problem: str = ""

    def show(self, doing: str, total: int = 0) -> None:
        self.doing, self.done, self.total, self.problem = doing, 0, total, ""

    def progress(self, done: int) -> None:
        self.done = done


class Model:
    def __init__(self, brain, step: Step, folder: Path):
        self._url, self.name = brain.local_url.rstrip("/"), brain.local_model
        self._step, self._folder = step, folder
        self.ready = threading.Event()

    def _call(self, path: str, body: dict | None = None, timeout: float = 5):
        data = None if body is None else json.dumps(body).encode()
        return urllib.request.urlopen(urllib.request.Request(self._url + path, data, {"Content-Type": "application/json"}), timeout=timeout)

    def running(self) -> bool:
        try:
            with self._call("/api/version"):
                return True
        except OSError:
            return False

    @staticmethod
    def _program() -> str | None:
        program = Path(os.environ.get("LOCALAPPDATA", ""), "Programs", "Ollama", "ollama.exe")
        return str(program) if program.exists() else shutil.which("ollama")

    def _wait(self, seconds: float) -> bool:
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            if self.running():
                return True
            time.sleep(0.5)
        return False

    def _install(self) -> None:
        self._step.show("1 of 2: Ollama, which runs the model", OLLAMA.size)
        if shutil.disk_usage(self._folder).free < 5e9:
            raise RuntimeError("There isn't enough space on your drive. Free up about 15 GB")
        try:
            setup = fetch(OLLAMA, self._folder / "download", self._step.progress)
            self._step.show("1 of 2: installing Ollama")
            subprocess.run([str(setup), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-"], creationflags=NO_WINDOW, timeout=1800)
        except (OSError, subprocess.SubprocessError) as err:
            print(f"Ollama directly: {err}")
        if not self._program() and shutil.which("winget"):
            self._step.show("1 of 2: installing Ollama through Windows")
            subprocess.run(WINGET, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW, timeout=3600)
        if not self._program():
            raise RuntimeError("Installing Ollama didn't work. Install it from ollama.com/download, I'll do the rest")
        shutil.rmtree(self._folder / "download", ignore_errors=True)

    def _start(self) -> None:
        if not self._program():
            self._install()
        if self._wait(6):  # it also starts by itself, after installing and with Windows
            return
        self._step.show("starting")
        program = subprocess.Popen([self._program(), "serve"], creationflags=NO_WINDOW, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        end_with_me(program)
        if not self._wait(60):
            raise RuntimeError("Ollama doesn't start. Try opening it from the Start menu")

    def _download(self) -> None:
        with self._call("/api/tags") as answer:
            names = {m["name"] for m in json.load(answer)["models"]}
        if self.name in names or f"{self.name}:latest" in names:
            return
        self._step.show(f"2 of 2: the model, {self.name}")
        with self._call("/api/pull", {"model": self.name}, timeout=600) as lines:
            for line in lines:
                news = json.loads(line)
                if "error" in news:
                    raise RuntimeError(f"Downloading {self.name} failed: {news['error']}")
                if (total := news.get("total", 0)) >= self._step.total:  # the big file, not the small ones around it
                    self._step.total, self._step.done = total, news.get("completed", 0)
                elif news.get("status", "").startswith("verifying"):
                    self._step.doing = "checking the download"

    def prepare(self) -> None:
        if not self.running():
            self._start()
        self._download()
        self._step.ready, self._step.problem = True, ""
        self.ready.set()

    def look_after(self) -> None:
        """Runs forever: gets the model ready, and brings it back if it stops."""
        while True:
            try:
                self.prepare()
            except (OSError, RuntimeError, ValueError, KeyError, subprocess.SubprocessError) as err:
                print(f"model: {type(err).__name__}: {err}")
                self._step.problem = f"{err}." if isinstance(err, RuntimeError) else "The download stopped. Is the internet working? I'm trying again."
            time.sleep(30 if self.ready.is_set() else 10)
