"""Have you finished, or are you just thinking? Listens to how the sentence ends, not only for silence.

Model: Smart Turn v3.2 by Daily (BSD 2-Clause). The sound features below follow the numpy
version in Pipecat (Copyright (c) 2024-2026 Daily, BSD 2-Clause), which follows
WhisperFeatureExtractor in Hugging Face Transformers (Apache 2.0).
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

from jarvis_common.fetch import Part

RATE, WINDOW = 16_000, 8 * 16_000
MODEL = Part("https://raw.githubusercontent.com/pipecat-ai/pipecat/79d4974f20d433e450063cc600987af67b2082d0/src/pipecat/audio/turn/smart_turn/data/smart-turn-v3.2-cpu.onnx",
             "smart-turn-v3.2.onnx", 8679182, "2bb026316b14a660486a75b1733cd3fbab8c2fd0314dc9af7be49f8cca967e4f")


def _mel_filters() -> np.ndarray:
    step = np.log(6.4) / 27
    to_mel = lambda hz: 3 * hz / 200 if hz < 1000 else 15 + np.log(hz / 1000) / step
    mels = np.linspace(0, to_mel(8000), 82)
    edges = np.where(mels < 15, 200 * mels / 3, 1000 * np.exp(step * (mels - 15)))
    slopes = edges[None] - np.linspace(0, 8000, 201)[:, None]
    gaps = np.diff(edges)
    filters = np.maximum(0, np.minimum(-slopes[:, :-2] / gaps[:-1], slopes[:, 2:] / gaps[1:]))
    return filters * (2 / (edges[2:] - edges[:-2]))


_FILTERS, _HANN = _mel_filters(), np.hanning(401)[:-1]


def features(sound: np.ndarray) -> np.ndarray:
    """The last 8 seconds of 16 kHz sound (int16) as an 80 x 800 picture of its pitch over time."""
    x = sound[-WINDOW:].astype(np.float32) / 32768
    x = np.concatenate([np.zeros(WINDOW - len(x), np.float32), x])
    x = (x - x.mean()) / np.sqrt(x.var() + 1e-7)
    frames = np.lib.stride_tricks.sliding_window_view(np.pad(x.astype(np.float64), 200, mode="reflect"), 400)[::160]
    power = np.abs(np.fft.rfft(frames * _HANN, axis=-1)) ** 2
    log = np.log10(np.maximum(1e-10, _FILTERS.T @ power.T))[:, :-1]
    return ((np.maximum(log, log.max() - 8) + 4) / 4).astype(np.float32)


class Turn:
    def __init__(self, path: Path):
        import onnxruntime

        options = onnxruntime.SessionOptions()
        options.inter_op_num_threads, options.intra_op_num_threads, options.log_severity_level = 1, 2, 3
        self._model = onnxruntime.InferenceSession(str(path), options, providers=["CPUExecutionProvider"])
        self._name = self._model.get_inputs()[0].name

    def __call__(self, sound: np.ndarray) -> float:
        """How likely it is that the speaker is done, 0 to 1."""
        return float(self._model.run(None, {self._name: features(sound)[None]})[0].ravel()[0])
