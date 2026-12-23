"""The Windows app's logic, with stand-ins for the microphone, speakers and icon."""

import http.server
import json
import threading
import time
import urllib.error
import urllib.request
from types import SimpleNamespace

import pytest

pytest.importorskip("onnxruntime")

from conftest import PIN, free_port  # noqa: E402
from jarvis_gate.store import Store  # noqa: E402
from jarvis_windows import setup, win  # noqa: E402
from jarvis_windows.desktop import Desktop  # noqa: E402
from jarvis_windows.model import Model  # noqa: E402


class Said(list):
    say = list.append

    def hush(self):
        self.append("(hush)")


@pytest.fixture
def desktop(config, monkeypatch):
    config.dashboard_port, opened = free_port(), []
    config.bot_token = ""  # or it would really call Telegram
    config.data_dir.mkdir()
    monkeypatch.setattr(win, "open_panel", opened.append)
    made = Desktop(config, Store(config.data_dir / "gate.db"), SimpleNamespace(mode="cloud"), SimpleNamespace(muted=threading.Event(), drop=lambda: None),
                   str, Said(), SimpleNamespace(play=lambda name: None))
    made.opened = opened
    return made


def post(desktop, path, **body):
    request = urllib.request.Request(f"http://127.0.0.1:{desktop.cfg.dashboard_port}{path}", json.dumps(body).encode(), {"Content-Type": "application/json"})
    try:
        return urllib.request.urlopen(request).status
    except urllib.error.HTTPError as err:
        return err.code


def soon(check):
    for _ in range(50):
        if check():
            return True
        time.sleep(0.05)
    return False


def test_only_the_app_can_choose_the_first_pin(desktop):
    code = desktop.url().split("setup=")[1]
    assert post(desktop, "/api/setup", code="", pin="attacker1") == 409
    assert post(desktop, "/api/setup", code="guess", pin="attacker1") == 409
    assert not desktop.gate.pin.is_set()
    assert post(desktop, "/api/setup", code=code, pin="12") == 400  # too short
    assert post(desktop, "/api/setup", code=code, pin=PIN) == 200
    assert post(desktop, "/api/setup", code=code, pin="attacker1") == 409 and desktop.gate.pin.check(PIN)
    assert "setup" not in desktop.url()


def test_what_you_say_reaches_jarvis_and_the_answer_is_spoken(desktop):
    desktop._heard("Open the garage")
    event = desktop.gate.next_event(1)
    assert (event["kind"], event["text"], event["via"]) == ("owner_message", "Open the garage", "voice")
    desktop.gate.say("Done.")
    assert soon(lambda: "Done." in desktop.mouth)
    desktop.gate.owner_said("typed", "dashboard")
    desktop.gate.say("Only on screen.")
    time.sleep(0.2)
    assert "Only on screen." not in desktop.mouth


def test_permission_is_asked_on_screen_and_never_taken_by_voice(desktop):
    desktop.gate.pin.set(PIN)
    desktop._heard("Tell Ali I'm coming")
    request_id = desktop.gate.request("telegram.send", {"chat_id": 101, "text": "Coming"}, wait=0)["id"]
    assert soon(lambda: desktop.opened) and any("permission" in t for t in desktop.mouth)
    for words in ("yes", "approve", "I approve", "yes send it", PIN):
        desktop._heard(words)
    assert desktop.gate.get(request_id)["status"] == "pending"


def test_stop_words(desktop):
    desktop._heard("Never mind.")
    assert desktop.gate.next_event(0) is None and not desktop.gate.paused
    desktop._heard("Stop everything!")
    assert desktop.gate.paused
    desktop._heard("Open Chrome")
    assert "stopped" in desktop.mouth[-1]


def test_it_listens_again_after_asking_you_something(desktop):
    desktop._heard("Send a message")
    desktop._finished_speaking("Sure.")
    assert not desktop._now.is_set()
    desktop._finished_speaking("Who should get it?")
    assert desktop._now.is_set()


def test_model_is_downloaded_once():
    asked, have = [], []

    class Ollama(http.server.BaseHTTPRequestHandler):
        def answer(self, *lines):
            data = b"".join(json.dumps(line).encode() + b"\n" for line in lines)
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            self.answer({"version": "1"} if self.path == "/api/version" else {"models": [{"name": n} for n in have]})

        def do_POST(self):
            asked.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            have.append("tiny:1b")
            self.answer({"status": "pulling"}, {"status": "pulling", "total": 2_000_000_000, "completed": 860_000_000}, {"status": "success"})
        log_message = lambda *a: None

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Ollama)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    shown = []
    model = Model(SimpleNamespace(local_url=f"http://127.0.0.1:{server.server_address[1]}", local_model="tiny:1b", local_context=4096), shown.append)
    model.prepare()
    model.prepare()
    assert asked == [{"model": "tiny:1b"}] and model.ready.is_set()
    assert "Downloading the language model tiny:1b, 43% of 2.0 GB" in shown and shown[-1] == ""


def test_model_choice_fits_the_graphics_card():
    assert [setup.choose_model(mb)[0] for mb in (0, 6144, 8188, 12282, 16376, 24564)] == ["qwen3.5:4b", "qwen3.5:4b", "qwen3.5:9b", "qwen3.5:9b", "qwen3.5:9b", "qwen3.5:27b"]


def test_settings_the_installer_writes_can_be_read(tmp_path, monkeypatch):
    from jarvis_brain import config as brain
    from jarvis_gate import config as gate

    home = tmp_path / "brain"
    home.mkdir()
    (home / "brain.toml").write_text(setup.brain_toml("qwen3.5:9b", 16384, home), encoding="utf-8")
    loaded = brain.load(str(home))
    assert (loaded.mode, loaded.local_model, loaded.gate_token_file) == ("local", "qwen3.5:9b", str(home / "gate.key"))
    source = gate.Config(data_dir=tmp_path).code_dir / "config/gate.windows.toml"
    (tmp_path / "gate.toml").write_bytes(source.read_bytes())
    assert gate.load(tmp_path).mode == "locked"
