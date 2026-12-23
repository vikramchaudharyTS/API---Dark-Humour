"""Keeps Jarvis's own brain ready: downloads the language model once and runs it, here on this PC.

The engine is llama.cpp's server (MIT License); it comes with the installer and only answers to this
computer. The model files (Qwen3.5, Apache-2.0, https://huggingface.co/Qwen) are downloaded once. Nothing
leaves the machine. Any other server that speaks the "chat completions" language could stand in for this.
"""

from __future__ import annotations

import http.client
import json
import re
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
SMALLER = {"qwen3.5-27b": "qwen3.5-9b", "qwen3.5-9b": "qwen3.5-4b"}
QUICK = 14  # words (well, tokens) per second; slower than this feels like waiting
ROOM = 1700  # MB the engine needs next to the model: the conversation, room to look at pictures, and what Windows itself uses
TROUBLE = ("failed to process mtmd chunk", "out of memory", "OutOfDeviceMemory", "failed to allocate", "DeviceLost")


def graphics_cards(listing: str) -> list[tuple[str, str, int]]:
    """(what the engine calls it, its name, MB of memory) from the engine's own list, the fastest first."""
    cards = [(d, name.strip(), int(total)) for d, name, total in re.findall(r"^\s*(\w+\d+): (.+?) \((\d+) MiB,", listing, re.MULTILINE)]
    built_in = lambda name: not re.search(r"nvidia|geforce|rtx|radeon (?:rx|pro)|\barc\b.*\d{3}", name, re.IGNORECASE)  # it borrows ordinary memory, so its size says little
    return sorted(cards, key=lambda card: (built_in(card[1]), -card[2]))


def fits(name: str, memory: int) -> str:
    """This model, or the largest smaller one that fits on the card whole. Half on the card is slower than small."""
    while name in SMALLER and (MODELS[name].weights.size + MODELS[name].vision.size) / 1e6 * 0.954 + ROOM > memory:
        name = SMALLER[name]
    return name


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
        wanted = brain.local_model.replace(":", "-")  # older settings say qwen3.5:9b
        self._use(wanted if wanted in MODELS else DEFAULT)
        self.card, self.speed = "", 0.0  # the graphics card it runs on, and tokens per second
        self._device, self._checked, self._trouble = "", False, 0
        self._home = (Path(folder) / "model") if folder else Path(".")
        self._engine = Path(engine) if engine else Path(__file__).resolve().parents[1] / "bin" / "engine" / "llama-server.exe"
        url = urlsplit((brain.local_url or "http://127.0.0.1:8779").rstrip("/"))
        self._port = url.port or 8779
        self._process: subprocess.Popen | None = None
        self._lock = threading.Lock()
        self.ready = threading.Event()

    def _use(self, key: str) -> None:
        self._key, self._files = key, MODELS[key]
        self.name = self._files.label

    # --- which model suits this PC ------------------------------------------------------
    def _choose(self) -> None:
        """The setting is the most it may use. What fits on the graphics card, and how fast it really was, decides."""
        if self._checked or not self._engine.exists():
            return
        self._checked = True
        try:
            done = subprocess.run([str(self._engine), "--list-devices"], capture_output=True, text=True, errors="replace", cwd=str(self._engine.parent), creationflags=NO_WINDOW, timeout=60, stdin=subprocess.DEVNULL)
            cards = graphics_cards(done.stdout + done.stderr)
        except (OSError, subprocess.SubprocessError) as err:
            print(f"model: {err}")
            cards = []
        self._device, self.card, memory = cards[0] if cards else ("", "", 0)
        key = fits(self._key, memory)
        try:
            known = json.loads((self._home / "speed.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            known = {}
        while known.get("card") == self.card and key in known.get("slow", []) and key in SMALLER:
            key = SMALLER[key]
        print(f"model: {self.card or 'no graphics card'}, {memory} MB: {key} (setting: {self._key})")
        self._use(key)

    def _measure(self) -> None:
        """How fast does it answer here?"""
        link = http.client.HTTPConnection("127.0.0.1", self._port, timeout=300)
        try:
            link.request("POST", "/v1/chat/completions", json.dumps({"messages": [{"role": "user", "content": "Count from one to thirty in words."}], "max_tokens": 60, "id_slot": 1, "chat_template_kwargs": {"enable_thinking": False}}), {"Content-Type": "application/json"})
            timings = json.loads(link.getresponse().read()).get("timings") or {}
            self.speed = round(float(timings.get("predicted_per_second") or 0), 1)
        except (OSError, ValueError, http.client.HTTPException) as err:
            print(f"model: couldn't measure the speed: {err}")
        finally:
            link.close()
        print(f"model: {self.name}, {self.speed} tokens per second")

    def _step_down(self, why: str) -> bool:
        """Go on with a smaller model, and remember that for this graphics card."""
        if self._key not in SMALLER:
            return False
        file = self._home / "speed.json"
        file.parent.mkdir(parents=True, exist_ok=True)
        try:
            known = json.loads(file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            known = {}
        slow = known.get("slow", []) if known.get("card") == self.card else []
        file.write_text(json.dumps({"card": self.card, "slow": sorted({*slow, self._key})}), encoding="utf-8")
        print(f"model: {self._key} {why}; going on with {SMALLER[self._key]}")
        self._use(SMALLER[self._key])
        return True

    def stop(self) -> None:
        with self._lock:
            if self._process and self._process.poll() is None:
                self._process.kill()
                self._process.wait(20)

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
                "--no-slots", "-fit", "on", "-fitt", "512", "-ngl", "auto", "--image-max-tokens", "1500",
                # two conversations at a time: the one with you, and his own thoughts, so those don't push yours out of its memory
                "--parallel", "2", "--kv-unified", "--checkpoint-min-step", "256", "--cache-ram", "1024",
                *(["--device", self._device] if self._device else [])]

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
            self._trouble = 0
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
            self._choose()
            swap = False
            while True:
                weights, vision = self._download()
                if swap:
                    self.stop()
                try:
                    self._start(weights, vision)
                except RuntimeError:
                    if self._process is None or self._process.poll() is None or not self._step_down("doesn't start"):
                        raise
                    continue
                self._measure()
                self._trouble = self._complaints()  # finding out what fits can go wrong a few times at the start; that's fine
                if not (self.card and 0 < self.speed < QUICK and self._step_down("is too slow here")):
                    break
                swap = True  # he can already talk with this one while the quicker one is downloading
                self.ready.set()
        self._step.ready, self._step.problem = True, ""
        self.ready.set()

    def look_after(self) -> None:
        """Runs forever: gets the model ready, and brings it back if it stops."""
        while True:
            try:
                if self.ready.is_set():
                    self._listen_for_trouble()
                self.prepare()
            except (OSError, RuntimeError, ValueError) as err:
                print(f"model: {type(err).__name__}: {err}")
                self._step.problem = f"{err}." if isinstance(err, RuntimeError) else "The download stopped. Is the internet working? I'm trying again."
            time.sleep(2 if self.ready.is_set() else 10)

    def _complaints(self) -> int:
        try:
            log = (self._home / "brain-engine.log").read_text(encoding="utf-8", errors="replace")
        except OSError:
            return 0
        return sum(log.count(words) for words in TROUBLE)

    def _listen_for_trouble(self) -> None:
        """Pictures need a lot of graphics memory at once. If there isn't enough, a smaller model is better than one that keeps failing."""
        found = self._complaints()
        if found > self._trouble and self._process and self._step_down("ran out of graphics memory"):
            self._step.ready = False
            self.stop()
        self._trouble = found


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
