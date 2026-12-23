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
        found = sorted(((e.stat(follow_symlinks=False), e) for e in os.scandir(path)), key=lambda pair: -pair[0].st_mtime)
        found = [(s, e) for s, e in found if not getattr(s, "st_file_attributes", 0) & 0x6 and not e.name.endswith((".crdownload", ".part"))]  # hidden files, and downloads that aren't finished
        size = lambda n: f"{n / 1e9:.1f} GB" if n >= 1e9 else f"{n / 1e6:.1f} MB" if n >= 1e6 else f"{max(1, round(n / 1e3))} KB"
        lines = [f"{e.name}{'/' if e.is_dir() else ''}  ({time.strftime('%Y-%m-%d %H:%M', time.localtime(s.st_mtime))}{'' if e.is_dir() else ', ' + size(s.st_size)})" for s, e in found[:1000]]
        return [f"{len(found)} in {path}, the newest first:", *lines]

    def read(self, path: str) -> str:
        if os.path.getsize(path) > MAX_READ:
            raise ValueError(f"file is larger than {MAX_READ:,} bytes")
        return Path(path).read_text(encoding="utf-8", errors="replace")

    def image(self, path: str) -> dict:
        """Load an image file (a screenshot, a photo) so the model can actually see it. Big ones are
        shrunk to a size the model reads well; it comes back in the same shape as a screenshot."""
        import base64
        import io

        from PIL import Image
        if os.path.getsize(path) > 40_000_000:
            raise ValueError("image file is too big")
        with Image.open(path) as opened:
            picture = opened.convert("RGB")
        longest = max(picture.size)
        if longest > 1366:  # keep it clear enough to read, small enough not to fill the model's memory
            picture = picture.resize((round(picture.width * 1366 / longest), round(picture.height * 1366 / longest)))
        buffer = io.BytesIO()
        picture.save(buffer, "JPEG", quality=80)
        return {"image": base64.b64encode(buffer.getvalue()).decode(), "media_type": "image/jpeg", "note": Path(path).name}

    def write(self, path: str, text: str) -> str:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_name(f".{target.name}.jarvis-tmp")
        temporary.write_text(text, encoding="utf-8")
        if target.exists():
            shutil.copymode(target, temporary)
        os.replace(temporary, target)
        return f"wrote {len(text):,} characters to {path}"

    def move(self, moves: list[dict]) -> str:
        done, trouble = 0, []
        for move in moves:
            start, end = Path(move["from"]), Path(move["to"])
            if end.is_dir() and end != start:
                end = end / start.name
            try:
                if not os.path.lexists(start):
                    raise ValueError("it isn't there")
                if os.path.lexists(end) and not (str(start).casefold() == str(end).casefold()):
                    raise ValueError("there is already something with that name")
                end.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(start, end)
                done += 1
            except (OSError, ValueError) as err:
                trouble.append(f"{start.name}: {err}")
        return f"Moved {done} of {len(moves)}." + (" These stayed where they were:\n" + "\n".join(trouble[:50]) if trouble else "")

    def trash(self, path: str) -> str:
        if not os.path.lexists(path):
            raise ValueError("nothing there")
        bin_dir = self._cfg.workspace / ".trash"
        bin_dir.mkdir(parents=True, exist_ok=True)
        target = bin_dir / f"{time.strftime('%Y%m%d-%H%M%S')}-{Path(path).name}"
        shutil.move(path, target)
        return f"moved to {target}"
