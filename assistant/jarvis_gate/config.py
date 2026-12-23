"""Owner's settings. Lives in the gate's private data folder, unreadable by the AI's user."""

from __future__ import annotations

import os
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from jarvis_common.system import WINDOWS, windows_folder

TELEGRAM_SERVICE = 777000  # sends login codes; reading it would let anyone take the account


def default_data_dir() -> Path:
    if override := os.environ.get("JARVIS_GATE_DIR"):
        return Path(override).expanduser()
    if sys.platform == "darwin":
        return Path.home() / "Library/Application Support/JarvisGate"
    if WINDOWS:
        return windows_folder("LOCALAPPDATA", str(Path.home() / "AppData/Local")) / "JarvisGate"
    return Path.home() / ".jarvis-gate"


@dataclass
class Config:
    data_dir: Path
    code_dir: Path = Path(__file__).resolve().parent.parent
    mode: str = "dev"
    agent_uid: int | None = None
    socket: str = ""
    workspace: Path = field(default_factory=lambda: Path.home() / "JarvisWorkspace")
    readable_roots: list[Path] = field(default_factory=list)
    always_ask: frozenset[str] = frozenset()
    dashboard_port: int = 8765
    dashboard_hosts: list[str] = field(default_factory=list)
    approval_minutes: int = 60
    bot_token: str = ""
    owner_telegram_id: int = 0
    telegram_api_id: int = 0
    telegram_api_hash: str = ""
    telegram_enabled: bool = False
    youtube_enabled: bool = False
    youtube_audited: bool = False
    screen_enabled: bool = False
    phone_enabled: bool = False
    camera_enabled: bool = False
    phone_serial: str = ""
    whisper_model: str = "small"
    brave_api_key: str = ""
    voice_enabled: bool = True
    voice_name: str = ""
    voice_hearing: str = "auto"
    voice_model: str = "small"
    voice_language: str = ""
    voice_sensitivity: float = 0.5
    voice_speak: bool = True
    voice_when_locked: bool = True
    voice_keep_awake: bool = True
    demo: bool = False

    @property
    def bot_id(self) -> int:
        head = self.bot_token.split(":")[0]
        return int(head) if head.isdigit() else 0

    @property
    def blocked_chats(self) -> frozenset[int]:
        return frozenset({TELEGRAM_SERVICE, self.bot_id} - {0})

    @property
    def token_file(self) -> Path:
        return self.data_dir / "brain-token"

    @property
    def key_hash_file(self) -> Path:
        """Windows, locked mode: fingerprint of the key that only the AI's account can read."""
        return self.code_dir.parent / "brain-key.sha256"


def load(data_dir: Path | None = None) -> Config:
    data_dir = data_dir or default_data_dir()
    path = data_dir / "gate.toml"
    raw = tomllib.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else {}
    cfg = Config(data_dir=data_dir)
    gate = raw.pop("gate", {})
    simple = {"mode": str, "agent_uid": int, "socket": str, "dashboard_port": int, "approval_minutes": int}
    for key, kind in simple.items():
        if key in gate:
            setattr(cfg, key, kind(gate.pop(key)))
    cfg.dashboard_hosts = [str(h) for h in gate.pop("dashboard_hosts", [])]
    cfg.always_ask = frozenset(gate.pop("always_ask", []))
    if "workspace" in gate:
        cfg.workspace = Path(gate.pop("workspace")).expanduser()
    cfg.readable_roots = [Path(p).expanduser() for p in gate.pop("readable_folders", [])]
    sections = {
        "bot": {"token": "bot_token", "owner_id": "owner_telegram_id"},
        "telegram": {"enabled": "telegram_enabled", "api_id": "telegram_api_id", "api_hash": "telegram_api_hash"},
        "youtube": {"enabled": "youtube_enabled", "audited": "youtube_audited"},
        "screen": {"enabled": "screen_enabled"},
        "phone": {"enabled": "phone_enabled", "serial": "phone_serial"},
        "camera": {"enabled": "camera_enabled"},
        "video": {"whisper_model": "whisper_model"},
        "web": {"brave_api_key": "brave_api_key"},
        "voice": {"enabled": "voice_enabled", "voice": "voice_name", "hearing": "voice_hearing", "model": "voice_model", "language": "voice_language", "sensitivity": "voice_sensitivity",
                  "speak": "voice_speak", "when_locked": "voice_when_locked", "keep_awake": "voice_keep_awake"},
    }
    unknown = [f"gate.{k}" for k in gate]
    for section, fields in sections.items():
        for key, value in raw.pop(section, {}).items():
            if key in fields:
                if type(value) is not type(getattr(cfg, fields[key])):
                    raise SystemExit(f"gate.toml: {section}.{key} has the wrong type")
                setattr(cfg, fields[key], value)
            else:
                unknown.append(f"{section}.{key}")
    unknown += list(raw)
    if unknown:  # a typo in a security setting must not be silently ignored
        raise SystemExit(f"gate.toml has settings I don't know: {', '.join(unknown)}")
    if cfg.mode not in ("dev", "locked"):
        raise SystemExit("gate.mode must be 'dev' or 'locked'")
    if not cfg.socket:
        cfg.socket = "tcp:127.0.0.1:8764" if WINDOWS else str(data_dir / "gate.sock")
    return cfg


def lock_problems(cfg: Config) -> list[str]:
    """Reasons the lock would not actually hold. Empty means it does."""
    problems = []
    if WINDOWS:
        from .winlock import problems as windows_problems

        return windows_problems(cfg)
    if cfg.socket.startswith("tcp:"):
        return ["locked mode needs macOS or Linux and a Unix socket"]
    if cfg.agent_uid is None:
        problems.append("gate.agent_uid is not set, so the gate can't tell who is calling")
    elif cfg.agent_uid == os.getuid():
        problems.append("the AI runs as the same user as the gate, so it could edit the gate")
    elif cfg.agent_uid == 0:
        problems.append("the AI runs as root")
    roots = [cfg.code_dir] + ([Path(sys.prefix)] if sys.prefix != sys.base_prefix else [])  # our code and its libraries
    for path in {p for root in roots for p in (root, *root.parents, *root.rglob("*"))}:
        info = os.lstat(path)
        if info.st_uid == cfg.agent_uid:
            problems.append(f"{path} is owned by the AI's user")
        elif info.st_mode & 0o022 and not (info.st_mode & 0o1000) and not path.is_symlink():
            problems.append(f"{path} is writable by other users")
    if cfg.data_dir.exists() and os.stat(cfg.data_dir).st_mode & 0o077:
        problems.append(f"{cfg.data_dir} is readable by other users (chmod 700 it)")
    return problems[:10]
