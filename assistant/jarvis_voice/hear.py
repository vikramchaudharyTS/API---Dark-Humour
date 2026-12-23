"""Speech to text on this computer: Parakeet for European languages, Whisper for the rest.

Parakeet TDT 0.6b v3 by NVIDIA (CC BY 4.0), converted by Ilya Stupakov (onnx-asr, MIT).
It is quicker than Whisper and makes fewer mistakes in everything it knows.
"""

from __future__ import annotations

import os
from pathlib import Path

import numpy as np

from jarvis_common.fetch import Part, fetch

RATE = 16_000
KNOWS = {"", "bg", "hr", "cs", "da", "nl", "en", "et", "fi", "fr", "de", "el", "hu", "it", "lv", "lt", "mt", "pl", "pt", "ro", "sk", "sl", "es", "sv", "ru", "uk"}
_AT = "https://huggingface.co/istupakov/parakeet-tdt-0.6b-v3-onnx/resolve/14bad591109f9512ad41f964d38c55b3c5d4a67e/"
FILES = tuple(Part(_AT + name, name, size, sha256) for name, size, sha256 in (
    ("encoder-model.int8.onnx", 636386400, "9aae7296cc0207f48dab8f983a8a359ec21cf7bdc224d0e70af1a817681cc441"),
    ("decoder_joint-model.int8.onnx", 23543873, "4a4a463225c6fb65618ce2d26b4a38e825a372a170b7dcbc1cd23a3e6d6dc5b0"),
    ("vocab.txt", 93939, "d58544679ea4bc6ac563d1f545eb7d474bd6cfa467f0a6e2c1dc1c7d37e3c35d"),
    ("config.json", 221, "eaab520009b972fb278a2ecdadb80661031aac7d14cda8b23b6a89eefe1ddd1c"),
))
SIZE = sum(part.size for part in FILES)


class Parakeet:
    def __init__(self, folder: Path, progress=lambda done: None):
        import onnx_asr
        import onnxruntime

        done = 0
        for part in FILES:
            fetch(part, folder, lambda bytes_, done=done: progress(done + bytes_))
            done += part.size
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads, options.log_severity_level = min(6, os.cpu_count() or 4), 3
        self._model = onnx_asr.load_model("nemo-parakeet-tdt-0.6b-v3", folder, quantization="int8", sess_options=options, providers=["CPUExecutionProvider"])
        self(np.zeros(RATE, np.int16))  # the first time is slow, so get it over with

    def __call__(self, sound: np.ndarray) -> str:
        quiet = np.zeros(RATE // 5, np.float32)  # words right at the edge get lost otherwise
        return self._model.recognize(np.concatenate([quiet, sound.astype(np.float32) / 32768, quiet]), sample_rate=RATE).strip()


def listener(cfg, progress=lambda done: None):
    """What the settings ask for: [voice] hearing and language in gate.toml."""
    if cfg.voice_hearing == "parakeet" or cfg.voice_hearing == "auto" and cfg.voice_language in KNOWS:
        return Parakeet(cfg.data_dir / "speech" / "parakeet-v3", progress)
    from .ears import Whisper

    return Whisper(cfg.voice_model, cfg.voice_language, str(cfg.data_dir / "speech"))
