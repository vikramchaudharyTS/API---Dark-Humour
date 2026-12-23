"""The three ways in: the AI's socket, the dashboard, and the Telegram bot."""

import hashlib
import json
import os
import urllib.error
import urllib.request

import pytest

from conftest import PIN, free_port
from jarvis_brain.gate_client import GateClient, GateDown
from jarvis_gate.bot import Bot
from jarvis_gate.dashboard import Dashboard
from jarvis_gate.rpc import Rpc


@pytest.fixture(params=["tcp"] if os.name == "nt" else ["unix", "tcp"])
def client(gate, config, request):
    if request.param == "tcp":
        config.socket = f"tcp:127.0.0.1:{free_port()}"
    rpc = Rpc(gate)
    rpc.start()
    yield GateClient(config.socket, str(config.token_file))
    rpc.stop()


def test_ai_connection_has_no_way_to_approve(gate, client, ask):
    request_id = ask("telegram.send", chat_id=101, text="x")
    for method in ("decide", "approve", "resume", "revoke", "stop", "set", "pin", "_methods", "store", "get"):
        with pytest.raises(RuntimeError, match="unknown method"):
            client.call(method, id=request_id)
    assert client.request("telegram.unread", {})["status"] == "done"
    assert gate.get(request_id)["status"] == "pending"


def test_wrong_token_or_user_gets_nothing(gate, config, client, tmp_path):
    if config.socket.startswith("tcp:"):
        (tmp_path / "bad").write_text("nope")
        bad = GateClient(config.socket, str(tmp_path / "bad"))
    else:
        config.mode, config.agent_uid, bad = "locked", 54321, client  # expects somebody else
    with pytest.raises(GateDown):
        bad.call("manifest")


def test_windows_lock_only_opens_for_the_ais_own_key(gate, config, tmp_path):
    config.mode, config.socket, config.code_dir = "locked", f"tcp:127.0.0.1:{free_port()}", tmp_path / "installed/app"
    config.code_dir.mkdir(parents=True)
    config.key_hash_file.write_text(hashlib.sha256(b"the key").hexdigest())
    for name, text in (("right", "the key"), ("wrong", "guess"), ("hash", config.key_hash_file.read_text())):  # the fingerprint is not the key
        (tmp_path / name).write_text(text)
    rpc = Rpc(gate)
    rpc.start()
    assert not config.token_file.exists()
    assert GateClient(config.socket, str(tmp_path / "right")).call("manifest")
    for bad in ("wrong", "hash"):
        with pytest.raises(GateDown):
            GateClient(config.socket, str(tmp_path / bad)).call("manifest")
    rpc.stop()


# --- dashboard ----------------------------------------------------------------------------

@pytest.fixture
def web(gate, config):
    config.dashboard_port = 0
    panel = Dashboard(gate, [])
    server = panel.start()
    port = server.server_address[1]
    panel.hosts = {f"127.0.0.1:{port}"}

    def call(path, body=None, cookie="", **headers):
        request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", None if body is None else json.dumps(body).encode(),
                                         {"Content-Type": "application/json", "Cookie": cookie, **headers})
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                return response.status, json.loads(response.read() or b"{}") if path != "/" else {}, response.headers.get("Set-Cookie", "").split(";")[0]
        except urllib.error.HTTPError as err:
            return err.code, json.load(err), ""
    yield call
    server.shutdown()


def test_dashboard_needs_the_pin_twice(web, gate, ask, settle, telegram):
    request_id = ask("telegram.send", chat_id=101, text="x")
    assert web("/api/state")[0] == 401
    assert web("/api/decide", {"id": request_id, "approve": True, "pin": PIN})[0] == 401
    assert web("/api/login", {"pin": "wrong!"})[0] == 409
    cookie = web("/api/login", {"pin": PIN})[2]
    assert web("/api/state", cookie=cookie)[1]["pending"][0]["id"] == request_id
    assert web("/api/decide", {"id": request_id, "approve": True}, cookie)[0] == 409  # signed in is not enough
    assert web("/api/decide", {"id": request_id, "approve": True, "pin": PIN}, cookie)[0] == 200
    settle(request_id)
    assert telegram.sent


def test_other_websites_cannot_use_the_dashboard(web):
    cookie = web("/api/login", {"pin": PIN})[2]
    assert web("/api/chat", {"text": "x"}, cookie, Origin="https://evil.example")[0] == 403
    assert web("/api/state", cookie=cookie, Host="evil.example")[0] == 403
    assert web("/api/chat", {"text": "x"}, cookie, **{"Content-Type": "text/plain"})[0] == 415


# --- bot ----------------------------------------------------------------------------------------

@pytest.fixture
def bot(gate):
    bot = Bot(gate)
    bot.calls = []
    bot._call = lambda method, _wait=20, **params: bot.calls.append((method, params)) or {"message_id": 1}
    return bot


def press(bot, data, sender=42, chat=42, kind="private"):
    bot.handle({"callback_query": {"id": "1", "from": {"id": sender}, "data": data, "message": {"message_id": 1, "chat": {"id": chat, "type": kind}}}})


def buttons(bot):
    return [b["text"] for b in bot.calls[-1][1]["reply_markup"]["inline_keyboard"][0]]


def test_only_the_owner_can_press(bot, gate, ask, settle, telegram):
    request_id = ask("telegram.send", chat_id=101, text="x")
    bot.ask(gate.get(request_id))
    assert buttons(bot) == ["✅ Approve", "❌ Deny"]
    press(bot, f"a:{request_id}", sender=7)
    press(bot, f"a:{request_id}", chat=-100, kind="group")
    assert gate.get(request_id)["status"] == "pending"
    press(bot, f"a:{request_id}")
    settle(request_id)
    assert telegram.sent == [(101, "x")]


def test_long_requests_have_no_one_tap_button(bot, gate, ask):
    request_id = ask("shell.run", command="echo hi" + " " * 2900 + "; rm -rf ~" + "#" * 80, )
    row = gate.get(request_id)
    bot.ask({**row, "preview": row["preview"] + "x" * 1000})
    assert buttons(bot) == ["❌ Deny"]
    gate.store.run("UPDATE requests SET preview=preview||?", "x" * 1000)
    press(bot, f"a:{request_id}")
    assert gate.get(request_id)["status"] == "pending"


def test_chat_and_stop_from_the_phone(bot, gate):
    say = lambda text, sender=42: bot.handle({"message": {"text": text, "from": {"id": sender}, "chat": {"id": sender, "type": "private"}}})
    say("stranger here", 7)
    say("what's new?")
    assert gate.next_event(0)["text"] == "what's new?"
    assert gate.next_event(0) is None
    say("/stop")
    assert gate.paused
