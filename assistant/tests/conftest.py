import os
import socket
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from jarvis_brain import local  # noqa: E402
from jarvis_gate import app  # noqa: E402
from jarvis_gate.config import Config  # noqa: E402

PIN = "correct horse"
local.PATIENCE = 0  # no model is ever just starting here


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "home"))  # the same thing on Windows
    (tmp_path / "home/Movies").mkdir(parents=True)
    return tmp_path / "home"


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


@pytest.fixture
def config(home):
    return Config(data_dir=home / "gate", workspace=home / "work", readable_roots=[home / "Movies"], demo=True, socket=f"tcp:127.0.0.1:{free_port()}" if os.name == "nt" else str(home / "g.sock"),
                  bot_token="555:SECRET", owner_telegram_id=42)


@pytest.fixture
def gate(config):
    gate = app.build(config)
    gate.pin.set(PIN)
    return gate


@pytest.fixture
def telegram(gate):
    return gate.handlers["telegram.send"].__self__


@pytest.fixture
def ask(gate):
    """Make a request that has to wait, and return its id."""
    def go(action, **args):
        outcome = gate.request(action, args, wait=0)
        assert outcome["status"] == "pending", outcome
        return outcome["id"]
    return go


@pytest.fixture
def settle(gate):
    """Wait for an approved request to finish."""
    def go(request_id):
        outcome = gate.wait(request_id, 20)
        assert outcome["status"] != "pending"
        return outcome
    return go
