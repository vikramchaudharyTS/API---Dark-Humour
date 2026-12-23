from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from jarvis_common.system import WINDOWS

DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


@dataclass
class Schedule:
    at: str
    prompt: str
    days: tuple[str, ...] = DAYS

    def __post_init__(self):
        hour, _, minute = self.at.partition(":")
        if not (hour.isdigit() and minute.isdigit() and int(hour) < 24 and int(minute) < 60 and len(self.at) == 5):
            raise SystemExit(f"schedule time must look like 09:05, not {self.at!r}")
        self.days = tuple(self.days)
        if set(self.days) - set(DAYS):
            raise SystemExit(f"schedule days must be from {DAYS}")


@dataclass
class Config:
    home: Path
    name: str = "Jarvis"
    personality: str = "Direct, quick and dry-witted. Talk like a capable friend, not a help desk."
    mode: str = "hybrid"  # hybrid | cloud | local
    cloud_model: str = "claude-opus-5-6"
    cloud_effort: str = "medium"
    local_model: str = "qwen3.5-9b"  # one of jarvis_windows.model.MODELS
    local_url: str = "http://127.0.0.1:8779"
    local_context: int = 32768
    local_thinking: bool = False  # slower, sometimes smarter
    gate: str = ""
    gate_token_file: str = ""
    telegram_watch: str = "off"  # off | notify | reply
    telegram_reply_to: list[int] = field(default_factory=list)
    telegram_about: str = ""
    schedules: list[Schedule] = field(default_factory=list)


def load(home: str = "") -> Config:
    home = Path(home or os.environ.get("JARVIS_BRAIN_DIR", "~/.jarvis-brain")).expanduser()
    home.mkdir(parents=True, exist_ok=True, mode=0o700)
    cfg = Config(home=home)
    path = home / "brain.toml"
    raw = tomllib.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else {}
    schedules = raw.pop("schedule", [])
    telegram = raw.pop("telegram", {})
    values = {**raw.pop("brain", {}), **{f"telegram_{k}": v for k, v in telegram.items()}}
    for key, value in values.items():
        if key == "home" or not hasattr(cfg, key):
            raise SystemExit(f"brain.toml has a setting I don't know: {key}")
        setattr(cfg, key, value)
    if raw:
        raise SystemExit(f"brain.toml has sections I don't know: {', '.join(raw)}")
    if cfg.mode not in ("hybrid", "cloud", "local"):
        raise SystemExit("brain.mode must be hybrid, cloud or local")
    if cfg.telegram_watch not in ("off", "notify", "reply"):
        raise SystemExit("telegram.watch must be off, notify or reply")
    cfg.schedules = [Schedule(**s) for s in schedules]
    if not cfg.gate:
        from jarvis_gate.config import default_data_dir

        cfg.gate = "tcp:127.0.0.1:8764" if WINDOWS else str(default_data_dir() / "gate.sock")
        cfg.gate_token_file = str(default_data_dir() / "brain-token")
    return cfg
