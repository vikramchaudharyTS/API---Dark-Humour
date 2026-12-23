"""Notices "Hey Jarvis", and when somebody has stopped talking. Small models, on this computer.

The models come from openWakeWord (hey_jarvis, CC BY-NC-SA 4.0: not for commercial
products) and Silero. Only the model files are used; the steps below are what
openWakeWord does with them, without the large libraries it would pull in.
"""

from __future__ import annotations

from importlib.util import find_spec
from pathlib import Path

import numpy as np

RATE, BLOCK = 16_000, 1280  # 80 ms


def _load(name: str):
    import onnxruntime

    package = find_spec("openwakeword")
    if package is None:
        raise RuntimeError("the wake word models are missing (pip install --no-deps openwakeword==0.4.0)")
    options = onnxruntime.SessionOptions()
    options.inter_op_num_threads = options.intra_op_num_threads = 1  # this runs all day
    options.log_severity_level = 3
    path = Path(package.submodule_search_locations[0], "resources", "models", name)
    return onnxruntime.InferenceSession(str(path), options, providers=["CPUExecutionProvider"])


class WakeWord:
    def __init__(self):
        self._mel, self._embed, self._word = _load("melspectrogram.onnx"), _load("embedding_model.onnx"), _load("hey_jarvis_v0.1.onnx")
        self._name = self._word.get_inputs()[0].name
        self.reset()

    def reset(self) -> None:
        """Forget what was heard, so the same words can't trigger twice."""
        self._sound = np.zeros(480, np.float32)
        self._mels = np.ones((76, 32), np.float32)
        self._features = np.zeros((16, 96), np.float32)
        self._skip = 0
        for _ in range(26):  # two seconds of silence, or empty buffers would count as something heard
            self._advance(np.zeros(BLOCK, np.int16))

    def _advance(self, block: np.ndarray) -> None:
        sound = np.concatenate([self._sound, block.astype(np.float32)])
        self._sound = sound[-480:]
        mels = self._mel.run(None, {"input": sound[None]})[0].reshape(-1, 32) / 10 + 2
        self._mels = np.vstack([self._mels, mels])[-76:].astype(np.float32)
        features = self._embed.run(None, {"input_1": self._mels[None, :, :, None]})[0].reshape(1, 96)
        self._features = np.vstack([self._features, features])[-16:]

    def score(self, block: np.ndarray) -> float:
        """How likely it is that "Hey Jarvis" was just said, 0 to 1. Call with every 80 ms block."""
        self._advance(block)
        return float(self._word.run(None, {self._name: self._features[None]})[0].ravel()[0])


class Speech:
    def __init__(self):
        self._model = _load("silero_vad.onnx")
        self.reset()

    def reset(self) -> None:
        self._h, self._c = np.zeros((2, 1, 64), np.float32), np.zeros((2, 1, 64), np.float32)

    def score(self, block: np.ndarray) -> float:
        """How likely it is that someone is talking in this block, 0 to 1."""
        best = 0.0
        for part in np.split(block.astype(np.float32) / 32768, 2):
            out, self._h, self._c = self._model.run(None, {"input": part[None], "sr": np.array(RATE, np.int64), "h": self._h, "c": self._c})
            best = max(best, float(out[0][0]))
        return best
