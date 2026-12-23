"""Keeps the local language model ready: installs and starts Ollama, downloads the model once."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from jarvis_common.system import NO_WINDOW

WINGET = ["winget", "install", "--id", "Ollama.Ollama", "-e", "--source", "winget", "--silent",
          "--accept-package-agreements", "--accept-source-agreements", "--disable-interactivity"]


class Model:
    def __init__(self, brain, show):
        self._url, self.name, self._context, self._show = brain.local_url.rstrip("/"), brain.local_model, brain.local_context, show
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

    def _program(self) -> str | None:
        app = Path(os.environ.get("LOCALAPPDATA", ""), "Programs", "Ollama", "ollama app.exe")
        return str(app) if app.exists() else shutil.which("ollama")

    def _start(self) -> None:
        program = self._program()
        if not program:
            self._show("Installing Ollama, the program that runs the language model")
            if not shutil.which("winget"):
                raise RuntimeError("Install Ollama from ollama.com/download, I'll do the rest")
            done = subprocess.run(WINGET, capture_output=True, text=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW, timeout=1800)
            program = self._program()
            if not program:
                print(done.stdout[-2000:], done.stderr[-2000:])
                raise RuntimeError("Installing Ollama didn't work. Install it from ollama.com/download, I'll do the rest")
        if not self.running():
            self._show("Starting the language model")
            subprocess.Popen([program] if program.endswith("app.exe") else [program, "serve"], creationflags=NO_WINDOW, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(60):
            if self.running():
                return
            time.sleep(1)
        raise RuntimeError("Ollama doesn't start. Try opening it from the Start menu")

    def _download(self) -> None:
        with self._call("/api/tags") as answer:
            names = {m["name"] for m in json.load(answer)["models"]}
        if self.name in names or f"{self.name}:latest" in names:
            return
        self._show(f"Downloading the language model {self.name}")
        with self._call("/api/pull", {"model": self.name}, timeout=600) as lines:
            for line in lines:
                news = json.loads(line)
                if "error" in news:
                    raise RuntimeError(f"Downloading {self.name} failed: {news['error']}")
                if total := news.get("total"):
                    self._show(f"Downloading the language model {self.name}, {news.get('completed', 0) * 100 // total}% of {total / 1e9:.1f} GB")

    def prepare(self) -> None:
        if not self.running():
            self._start()
        self._download()
        self._show("")
        self.ready.set()

    def look_after(self) -> None:
        """Runs forever: gets the model ready, and brings it back if it stops."""
        while True:
            try:
                self.prepare()
            except (OSError, RuntimeError, ValueError, KeyError, subprocess.SubprocessError) as err:
                self.ready.clear()
                self._show(f"{err}." if isinstance(err, RuntimeError) else f"The language model isn't ready ({err}). Trying again.")
            time.sleep(30)

    def warm_up(self) -> None:
        """Load it into the graphics card while you are still talking. It unloads itself after five idle minutes."""
        def go():
            try:
                self._call("/api/generate", {"model": self.name, "options": {"num_ctx": self._context}}, timeout=120).read()
            except (OSError, ValueError):
                pass
        if self.ready.is_set():
            threading.Thread(target=go, daemon=True).start()
