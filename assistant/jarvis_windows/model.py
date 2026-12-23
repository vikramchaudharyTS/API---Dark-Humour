"""Keeps Jarvis's own brain ready: downloads the language model once and runs it, here on this PC.

The engine is llama.cpp's server (MIT License); it comes with the installer and only answers to this
computer. The model files (Qwen3.5, Apache-2.0, https://huggingface.co/Qwen) are downloaded once. Nothing
leaves the machine. Any other server that speaks the "chat completions" language could stand in for this.
"""

from __future__ import annotations

import http.client
import shutil
import subprocess
import threading
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from jarvis_common.fetch import Part, fetch
from jarvis_common.system import NO_WINDOW, end_with_me

# The engine: one small Windows build that uses the graphics card through Vulkan (any make) and
# falls back to the processor when there is none. It ships inside the installer.
ENGINE = Part("https://github.com/ggml-org/llama.cpp/releases/download/b13368/llama-b13368-bin-win-vulkan-x64.zip",
              "engine.zip", 30696248, "77549767d85ad0fa04d8c5823394baad7b24ee032e2f444b065c65d51e125a07")

_HF = "https://huggingface.co/{repo}/resolve/{rev}/{name}"


def _part(repo: str, rev: str, name: str, size: int, sha256: str) -> Part:
    return Part(_HF.format(repo=repo, rev=rev, name=name), name, size, sha256)


@dataclass(frozen=True)
class Brain:
    """One language model: the weights and, for looking at pictures, the vision part."""
    label: str
    weights: Part
    vision: Part


_QWEN4 = ("unsloth/Qwen3.5-4B-GGUF", "e87f176479d0855a907a41277aca2f8ee7a09523")
_QWEN9 = ("unsloth/Qwen3.5-9B-GGUF", "3885219b6810b007914f3a7950a8d1b469d598a5")
_QWEN27 = ("unsloth/Qwen3.5-27B-GGUF", "3221f178a6b842d04f1fb42f1c413534adcc0a6a")

MODELS = {
    "qwen3.5-4b": Brain("Qwen 4B", _part(*_QWEN4, "Qwen3.5-4B-UD-Q4_K_XL.gguf", 2912109728, "b252c5610a42ca82d20fe2a12813e9d069eed89292907e26c783eeb0bc961bc7"),
                        _part(*_QWEN4, "mmproj-F16.gguf", 672423616, "cd88edcf8d031894960bb0c9c5b9b7e1fea6ebee02b9f7ce925a00d12891f864")),
    "qwen3.5-9b": Brain("Qwen 9B", _part(*_QWEN9, "Qwen3.5-9B-UD-Q4_K_XL.gguf", 5966095584, "6f5d30666c2d8ae16a306e616d95341dcf3cc46810df84d7e6f5a7d1e4c1b293"),
                        _part(*_QWEN9, "mmproj-F16.gguf", 918166080, "f70dc3509053962b0d0d3ee8a7eacebf5d60aa560cad78254ae8698516ae029f")),
    "qwen3.5-27b": Brain("Qwen 27B", _part(*_QWEN27, "Qwen3.5-27B-UD-Q4_K_XL.gguf", 17621125024, "13cb6228344898afa50d963c02ae0d991ae25094eea8837db8d0e452e91c5888"),
                         _part(*_QWEN27, "mmproj-F16.gguf", 927607040, "458bc46d8f275866fde5d88c9c554d9d462a6e8e3a028090d9850e17ab6a1217")),
}
DEFAULT = "qwen3.5-9b"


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
    """Downloads the model into the data folder, then runs the engine on it and keeps it alive."""

    def __init__(self, brain, step: Step, folder: Path | None, engine: str | Path = ""):
        self._cfg, self._step = brain, step
        self._files = MODELS.get(brain.local_model.replace(":", "-"), MODELS[DEFAULT])  # older settings say qwen3.5:9b
        self.name = self._files.label
        self._home = (Path(folder) / "model") if folder else Path(".")
        self._engine = Path(engine) if engine else Path(__file__).resolve().parents[1] / "bin" / "engine" / "llama-server.exe"
        url = urlsplit((brain.local_url or "http://127.0.0.1:8779").rstrip("/"))
        self._port = url.port or 8779
        self._process: subprocess.Popen | None = None
        self._lock = threading.Lock()
        self.ready = threading.Event()

    # --- the running engine ----------------------------------------------------------
    def _health(self, timeout: float = 4) -> int:
        link = http.client.HTTPConnection("127.0.0.1", self._port, timeout=timeout)
        try:
            link.request("GET", "/health")
            return link.getresponse().status
        finally:
            link.close()

    def running(self) -> bool:
        try:
            return self._health() == 200
        except OSError:
            return False

    def _command(self, weights: Path, vision: Path) -> list[str]:
        return [str(self._engine), "--model", str(weights), "--mmproj", str(vision), "--host", "127.0.0.1",
                "--port", str(self._port), "--ctx-size", str(self._cfg.local_context), "--jinja", "--no-webui",
                "--no-slots", "--no-warmup", "-fit", "on", "-ngl", "auto"]

    # --- getting ready ----------------------------------------------------------------
    def _download(self) -> tuple[Path, Path]:
        total = self._files.weights.size + self._files.vision.size
        if self._home.parent.exists() and shutil.disk_usage(self._home.parent).free < total + 3e9:
            raise RuntimeError(f"There isn't enough space on your drive. Free up about {round((total + 3e9) / 1e9)} GB")
        self._step.show(f"my brain, {self.name}", total)
        done, paths = 0, []
        for part in (self._files.weights, self._files.vision):
            paths.append(fetch(part, self._home, lambda got, base=done: self._step.progress(base + got)))
            done += part.size
        return paths[0], paths[1]

    def _start(self, weights: Path, vision: Path) -> None:
        with self._lock:
            if self.running():
                return
            if not self._engine.exists():
                raise RuntimeError("my engine is missing; reinstalling Jarvis fixes this")
            self._step.show("starting")
            log = open(self._home / "brain-engine.log", "wb")
            self._process = subprocess.Popen(self._command(weights, vision), cwd=str(self._engine.parent),
                                             stdin=subprocess.DEVNULL, stdout=log, stderr=log, creationflags=NO_WINDOW)
            end_with_me(self._process)
            for _ in range(2400):  # loading a large model into the graphics card can take a few minutes
                if self._process.poll() is not None:
                    raise RuntimeError("my brain stopped while starting: " + (self._home / "brain-engine.log").read_text(errors="replace")[-400:])
                if self.running():
                    return
                time.sleep(0.5)
            raise RuntimeError("my brain is taking too long to start")

    def prepare(self) -> None:
        if not self.running():
            weights, vision = self._download()
            self._start(weights, vision)
        self._step.ready, self._step.problem = True, ""
        self.ready.set()

    def look_after(self) -> None:
        """Runs forever: gets the model ready, and brings it back if it stops."""
        while True:
            try:
                self.prepare()
            except (OSError, RuntimeError, ValueError) as err:
                print(f"model: {type(err).__name__}: {err}")
                self._step.problem = f"{err}." if isinstance(err, RuntimeError) else "The download stopped. Is the internet working? I'm trying again."
            time.sleep(30 if self.ready.is_set() else 10)


if __name__ == "__main__":  # build.sh / CI: python -m jarvis_windows.model FOLDER puts the engine in FOLDER/engine
    import sys

    into = Path(sys.argv[1]) / "engine"
    into.mkdir(parents=True, exist_ok=True)
    package = fetch(ENGINE, into.parent)
    with zipfile.ZipFile(package) as files:
        for name in files.namelist():
            if not name.endswith("/"):
                (into / Path(name).name).write_bytes(files.read(name))
    package.unlink()
    print("engine:", len(list(into.iterdir())), "files in", into)
