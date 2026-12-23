"""Plain file access. The gate has already resolved the path and checked where it is."""

from __future__ import annotations

import os
import re
import shutil
import time
import zipfile
from pathlib import Path

from . import documents

MAX_READ = 400_000
PICTURES = {".png", ".jpg", ".jpeg", ".jfif", ".avif", ".gif", ".bmp", ".webp", ".tif", ".tiff", ".ico"}
PLAYS = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v", ".mp3", ".wav", ".m4a", ".flac", ".ogg", ".aac"}


class Files:
    def __init__(self, config):
        self._cfg = config

    def list(self, path: str) -> list[str]:
        found = sorted(((e.stat(follow_symlinks=False), e) for e in os.scandir(path)), key=lambda pair: -pair[0].st_mtime)
        found = [(s, e) for s, e in found if not getattr(s, "st_file_attributes", 0) & 0x6]  # hidden files
        busy = [e.name for _, e in found if e.name.endswith((".crdownload", ".part"))]
        found = [(s, e) for s, e in found if e.name not in busy]
        size = lambda n: f"{n / 1e9:.1f} GB" if n >= 1e9 else f"{n / 1e6:.1f} MB" if n >= 1e6 else f"{max(1, round(n / 1e3))} KB"
        lines = [f"{e.name}{'/' if e.is_dir() else ''}  ({time.strftime('%Y-%m-%d %H:%M', time.localtime(s.st_mtime))}{'' if e.is_dir() else ', ' + size(s.st_size)})" for s, e in found[:1000]]
        return [f"{len(found)} in {path}, the newest first:", *([f"Still downloading: {', '.join(busy[:10])}"] if busy else []), *lines]

    def read(self, path: str) -> str | dict:
        """What is in it, whatever kind of file it is: the words of a document, or the picture itself."""
        kind = Path(path).suffix.casefold()
        if os.path.isdir(path):
            raise ValueError("that's a folder; files_list shows what's in it")
        if kind in PICTURES:
            return self.image(path)
        if kind in PLAYS:
            raise ValueError("that's a video or sound: video_probe and video_transcribe tell what's in it, pc_file plays it for the owner")
        if kind in documents.DOCUMENTS:
            if os.path.getsize(path) > 100_000_000:
                raise ValueError("this file is too big to read")
            text = documents.words(path)
            if kind == ".pdf" and len(re.sub(r"\[page \d+ of \d+\]\s*", "", text)) < 200 and (scan := documents.scan(path)):  # a scanner's own stamp doesn't count
                return {**self._show(scan, "This looks like a scan. Here is its first page."), "text": f"{Path(path).name}\n{text}".strip()}
            if text:
                return text
            raise ValueError("there are no words in it that can be read; open it with pc_file and look at the screen")
        if kind == ".zip":
            with zipfile.ZipFile(path) as file:
                return "In this zip file:\n" + "\n".join(file.namelist()[:500])
        with open(path, "rb") as file:
            start = file.read(MAX_READ + 1)
        rest = "\n… the rest is left out" if len(start) > MAX_READ else ""
        if start[:2] in (b"\xff\xfe", b"\xfe\xff"):
            return start[:MAX_READ].decode("utf-16", errors="replace") + rest
        if b"\0" in start[:8000]:
            raise ValueError(f"this {kind[1:].upper() or 'file'} isn't text, so there is nothing to read in it; pc_file opens it on the screen")
        try:
            return start[:MAX_READ].decode("utf-8-sig") + rest
        except UnicodeDecodeError as err:  # cut in the middle of a letter, or written by an older program
            return start[:MAX_READ].decode("utf-8-sig" if rest and err.start > MAX_READ - 4 else "cp1252", errors="replace") + rest

    def image(self, path: str) -> dict:
        """Load an image file (a screenshot, a photo) so the model can actually see it. Big ones are
        shrunk to a size the model reads well; it comes back in the same shape as a screenshot."""
        from PIL import Image
        if os.path.getsize(path) > 40_000_000:
            raise ValueError("image file is too big")
        try:
            with Image.open(path) as opened:
                return {**self._show(opened, "Here is the picture."), "text": Path(path).name}  # its name is a stranger's words too
        except (OSError, SyntaxError, Image.DecompressionBombError):
            raise ValueError("this picture can't be read; pc_file opens it on the screen") from None

    @staticmethod
    def _show(opened, note: str) -> dict:
        import base64
        import io

        from PIL import Image, ImageOps

        picture = ImageOps.exif_transpose(opened)  # phones save photos on their side, with a note about it
        if picture.mode in ("RGBA", "LA", "PA") or "transparency" in picture.info:
            picture = picture.convert("RGBA")
            picture = Image.alpha_composite(Image.new("RGBA", picture.size, "white"), picture)
        picture = picture.convert("RGB")
        longest = max(picture.size)
        if longest > 1366:  # keep it clear enough to read, small enough not to fill the model's memory
            picture = picture.resize((max(1, round(picture.width * 1366 / longest)), max(1, round(picture.height * 1366 / longest))))
        buffer = io.BytesIO()
        picture.save(buffer, "JPEG", quality=80)
        return {"image": base64.b64encode(buffer.getvalue()).decode(), "media_type": "image/jpeg", "note": note}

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

    def trash(self, paths: list[str]) -> str:
        bin_dir = self._cfg.workspace / ".trash" / time.strftime("%Y%m%d-%H%M%S")
        trouble = []
        for path in paths:
            try:
                if not os.path.lexists(path):
                    raise ValueError("it isn't there")
                bin_dir.mkdir(parents=True, exist_ok=True)
                target, number = bin_dir / Path(path).name, 1
                while os.path.lexists(target):  # the same name from two folders
                    number += 1
                    target = bin_dir / f"{number} {Path(path).name}"
                shutil.move(path, target)
            except (OSError, ValueError) as err:
                trouble.append(f"{Path(path).name}: {err}")
        if len(trouble) == len(paths):
            raise ValueError("nothing was moved. " + "; ".join(trouble[:20]))
        return f"Moved {len(paths) - len(trouble)} of {len(paths)} to {bin_dir}." + (" These stayed where they were:\n" + "\n".join(trouble[:50]) if trouble else "")
