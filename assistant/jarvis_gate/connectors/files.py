"""Plain file access. The gate has already resolved the path and checked where it is."""

from __future__ import annotations

import os
import shutil
import time
from pathlib import Path

MAX_READ = 400_000


class Files:
    def __init__(self, config):
        self._cfg = config

    def list(self, path: str) -> list[str]:
        entries = sorted(os.scandir(path), key=lambda e: e.name.casefold())
        return [f"{e.name}/" if e.is_dir() else f"{e.name}  ({e.stat(follow_symlinks=False).st_size:,} bytes)" for e in entries[:1000]]

    def read(self, path: str) -> str:
        if os.path.getsize(path) > MAX_READ:
            raise ValueError(f"file is larger than {MAX_READ:,} bytes")
        return Path(path).read_text(encoding="utf-8", errors="replace")

    def write(self, path: str, text: str) -> str:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_name(f".{target.name}.jarvis-tmp")
        temporary.write_text(text, encoding="utf-8")
        if target.exists():
            shutil.copymode(target, temporary)
        os.replace(temporary, target)
        return f"wrote {len(text):,} characters to {path}"

    def trash(self, path: str) -> str:
        if not os.path.lexists(path):
            raise ValueError("nothing there")
        bin_dir = self._cfg.workspace / ".trash"
        bin_dir.mkdir(parents=True, exist_ok=True)
        target = bin_dir / f"{time.strftime('%Y%m%d-%H%M%S')}-{Path(path).name}"
        shutil.move(path, target)
        return f"moved to {target}"
