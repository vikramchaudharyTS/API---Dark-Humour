"""Downloads big files once: continues where it stopped, checks the fingerprint, and reports progress."""

from __future__ import annotations

import hashlib
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Part:
    url: str
    name: str
    size: int
    sha256: str


def fetch(part: Part, folder: Path, progress=lambda done: None) -> Path:
    """The finished file. progress(bytes so far) is called about four times a second."""
    target = folder / part.name
    if target.exists() and target.stat().st_size == part.size:  # checked when it was downloaded
        progress(part.size)
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(target.name + ".part")
    for attempt in range(6):
        have = partial.stat().st_size if partial.exists() else 0
        try:
            if have < part.size:
                request = urllib.request.Request(part.url, headers={"User-Agent": "Jarvis", **({"Range": f"bytes={have}-"} if have else {})})
                with urllib.request.urlopen(request, timeout=30) as answer, open(partial, "ab" if answer.status == 206 else "wb") as out:
                    have, told = out.tell(), 0.0
                    while block := answer.read(1 << 18):
                        out.write(block)
                        have += len(block)
                        if time.monotonic() - told > 0.25:
                            told = time.monotonic()
                            progress(have)
            with open(partial, "rb") as stream:
                right = hashlib.file_digest(stream, "sha256").hexdigest() == part.sha256
            if right:
                partial.replace(target)
                progress(part.size)
                return target
            if have >= part.size:
                partial.unlink()  # damaged: start over
        except (OSError, urllib.error.URLError) as err:
            if attempt == 5:
                raise OSError(f"downloading {part.name} failed: {err}") from err
            time.sleep(2 ** attempt)
    raise OSError(f"downloading {part.name} failed: it keeps arriving damaged")
