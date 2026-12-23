"""Which files Jarvis may touch. Every path is fully resolved first, so '..' and
symlinks can't be used to walk out of an allowed folder."""

from __future__ import annotations

import os
import re
from enum import Enum
from fnmatch import fnmatch
from pathlib import Path

from jarvis_common.schema import SchemaError
from jarvis_common.system import WINDOWS


class Zone(Enum):
    WORKSPACE = "workspace"
    READABLE = "readable"
    OTHER = "other"
    PROTECTED = "protected"


# Relative to the owner's home. Refused even with approval through the file tools.
PROTECTED_HOME = (
    ".ssh", ".gnupg", ".aws", ".config/gcloud", ".config/anthropic", ".kube", ".docker", ".netrc", ".password-store",
    "Library/Keychains", "Library/Cookies", "Library/Application Support/Google/Chrome",
    "Library/Application Support/Firefox", "Library/Application Support/Telegram Desktop",
    "Library/Group Containers", "Library/Safari", "Library/LaunchAgents",
    ".config/google-chrome", ".mozilla",
    *(("AppData",) if WINDOWS else ()),  # browsers, saved passwords, Telegram, what starts at login
)


def _reject_windows_tricks(path: str) -> None:
    # Even looking at \\\\server\\share makes Windows send that server your login, so this comes before any file access.
    if path.replace("/", "\\").startswith("\\\\"):
        raise SchemaError("network and device paths aren't allowed")
    if ":" in os.path.splitdrive(path)[1]:
        raise SchemaError("':' can only follow the drive letter")


def _moved(path: Path) -> Path:
    """Windows often keeps the desktop, documents and pictures in OneDrive. People still call it their desktop."""
    home = Path.home()
    try:
        first = path.relative_to(home).parts[:1]
    except ValueError:
        return path
    if first and first[0].casefold() in ("desktop", "documents", "pictures") and not (home / first[0]).exists() and (home / "OneDrive" / first[0]).is_dir():
        return home / "OneDrive" / path.relative_to(home)
    return path


def resolve(path: str, config) -> Path:
    if WINDOWS:
        _reject_windows_tricks(path)
    expanded = _moved(Path(os.path.expanduser(path)))
    if not expanded.is_absolute():
        expanded = config.workspace / expanded
    return Path(os.path.realpath(expanded))


def _inside(path: Path, root: Path) -> bool:
    # macOS disks ignore case by default, so ~/.SSH is ~/.ssh.
    a, b = str(path).casefold(), str(Path(os.path.realpath(root))).casefold()
    return a == b or a.startswith(b.rstrip(os.sep) + os.sep)


def zone(path: Path, config) -> Zone:
    protected = [config.data_dir, config.code_dir, *(Path.home() / p for p in PROTECTED_HOME)]
    if any(_inside(path, p) for p in protected) or path.name.casefold().startswith(".env"):
        return Zone.PROTECTED
    if _inside(path, config.workspace):
        return Zone.WORKSPACE
    if any(_inside(path, _moved(root)) for root in config.readable_roots):
        return Zone.READABLE
    return Zone.OTHER


_SECRET = re.compile(r"pass(?:word|wd|code|phrase)|\bpins?\b|(?:seed|recovery|backup|private|secret|api|access)[ _-]?(?:phrase|codes?|keys?|words)|credential|\bsecrets?\b|^id_(?:rsa|dsa|ecdsa|ed25519)|"
                     r"\.(?:kdbx?|pem|key|pfx|p12|ppk|ovpn|wallet|keystore|jks)$", re.IGNORECASE)


def secretive(path: Path) -> bool:
    """A list of passwords or a key, going by its name."""
    return bool(_SECRET.search(path.name.replace("_", " ") if not path.name.startswith("id_") else path.name))


def new_note(path: Path) -> bool:
    """A new, harmless text file in one of the owner's own folders: writing it changes nothing they have."""
    home = Path(os.path.realpath(Path.home()))
    return (path.suffix.casefold() in (".txt", ".md", ".csv", ".srt", ".vtt") and _inside(path, home) and not path.exists() and path.parent.is_dir()
            and not any(part.startswith(".") for part in path.relative_to(home).parts))


def contains_protected(path: Path, config) -> bool:
    protected = [config.data_dir, config.code_dir, *(Path.home() / p for p in PROTECTED_HOME)]
    return any(_inside(Path(os.path.realpath(p)), path) for p in protected)


def similar(path: Path) -> Path:
    """The file that was meant when there is none with exactly this name: people leave out the ending, or a dash."""
    key = lambda name: "".join(c for c in name.casefold() if c.isalnum())
    try:
        files = [f for f in path.parent.iterdir() if f.is_file() and not f.name.startswith(("~$", ".")) and f.suffix.casefold() not in (".crdownload", ".part", ".tmp")] if key(path.name) else []
        for fits in (lambda f: key(f.name) == key(path.name), lambda f: key(f.stem) == key(path.name) or key(f.stem) == key(path.stem),
                     lambda f: len(key(path.stem)) > 3 and key(path.stem) in key(f.stem)):
            if found := [f for f in files if fits(f)]:
                return Path(os.path.realpath(max(found, key=lambda f: f.stat().st_mtime)))
    except OSError:
        pass
    return path


def _fitting(path: Path, config, leave: list[Path]) -> list[Path]:
    """The files a pattern like *.pdf stands for, so the owner sees and approves each of them by name."""
    if "*" not in str(path):
        return [path]
    if "*" in str(path.parent):
        raise SchemaError("a * can only be in the last part of a path")
    pattern = path.name.replace("[", "[[]").replace("?", "[?]")
    found = path.parent.iterdir() if path.parent.is_dir() else ()
    return sorted(resolve(str(f), config) for f in found if fnmatch(f.name, pattern) and not f.name.startswith(".") and f.name.casefold() != "desktop.ini" and f not in leave)


def _some(found: list) -> list:
    if not found:
        raise SchemaError("no file fits that; files_list shows what there is")
    if len(found) > 500:
        raise SchemaError(f"that's {len(found)} files; do at most 500 at a time")
    return found


def _meant(said: str, path: Path, action: str, config) -> Path:
    """There is nothing at that path. People, and small models, leave out the folder or the ending."""
    alone = not set("/\\") & set(said.strip())
    if action == "files.list":
        folder = resolve(f"~/{said.strip()}", config) if alone else path
        return folder if folder.is_dir() else path
    for place in [path, *((resolve(str(root / said.strip()), config) for root in config.readable_roots) if alone else ())]:
        if place.exists() or (place := similar(place)).exists():
            return place
    return path


def raw_paths(action: str, args: dict) -> list[str]:
    if action == "files.move":
        return [move[end] for move in args["moves"] for end in ("from", "to")]
    if action == "files.trash":
        return args["paths"]
    if action.startswith("files.") or action == "pc.file":
        return [args["path"]]
    if action.startswith("video."):
        return [args["file"]]
    if action == "youtube.upload":
        return [video["file"] for video in args["videos"]]
    return []


def paths_in(action: str, args: dict) -> list[Path]:
    """Resolved paths used by a request (relative ones are filled in by the gate first)."""
    return [Path(os.path.realpath(os.path.expanduser(p))) for p in raw_paths(action, args)]


def absolutise(action: str, args: dict, config) -> dict:
    """Return args with every path replaced by its fully resolved absolute form, so what
    the owner reads in the approval is exactly what will be used."""
    if action == "files.move":
        ends = [resolve(move["to"], config) for move in args["moves"]]
        moves = []
        for move, end in zip(args["moves"], ends):
            start = resolve(move["from"], config)
            into = "*" in start.name or move["to"].endswith(("/", "\\")) or start.suffix and not end.suffix  # "to" is a folder, also when it isn't there yet
            moves += [{"from": str(file), "to": str(end / file.name if into else end)} for file in _fitting(start, config, ends)]
        return {"moves": _some(moves)}
    if action == "files.trash":
        return {"paths": _some([str(file) for path in args["paths"] for file in _fitting(resolve(path, config), config, [])])}
    if action.startswith("files.") or action == "pc.file":
        path = resolve(args["path"], config)
        if action in ("files.read", "files.image", "files.list", "pc.file") and not path.exists():
            path = _meant(args["path"], path, action, config)
        return {**args, "path": str(path)}
    if action.startswith("video."):
        path = resolve(args["file"], config)
        return {**args, "file": str(path if path.exists() else similar(path))}
    if action == "youtube.upload":
        return {**args, "videos": [{**v, "file": str(resolve(v["file"], config))} for v in args["videos"]]}
    return args
