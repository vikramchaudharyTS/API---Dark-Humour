import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from jarvis_gate import app  # noqa: E402
from jarvis_gate.config import Config  # noqa: E402

PIN = "correct horse"


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    (tmp_path / "home/Movies").mkdir(parents=True)
    return tmp_path / "home"


@pytest.fixture
def config(home):
    return Config(data_dir=home / "gate", workspace=home / "work", readable_roots=[home / "Movies"], demo=True, socket=str(home / "g.sock"),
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
