"""The Windows app's logic, with stand-ins for the microphone, speakers and icon."""

import hashlib
import http.server
import json
import threading
import time
import urllib.error
import urllib.request
from types import SimpleNamespace

import numpy as np
import pytest

pytest.importorskip("onnxruntime")

from conftest import PIN, free_port  # noqa: E402
from jarvis_common.fetch import Part, fetch  # noqa: E402
from jarvis_gate.store import Store  # noqa: E402
from jarvis_voice.pocket import tidy  # noqa: E402
from jarvis_voice.sound import Player  # noqa: E402
from jarvis_voice.talk import Talk  # noqa: E402
from jarvis_windows import model, setup, win  # noqa: E402
from jarvis_windows.desktop import Desktop  # noqa: E402
from jarvis_windows.model import Model, Step  # noqa: E402


class Quiet:
    """No microphone and no speakers, but everything in between."""

    def __init__(self):
        self.player, self.muted, self.level = Player(), threading.Event(), 0.0
        self.said = []

    def speakers(self, on): pass

    def __iter__(self):
        return iter(())


@pytest.fixture
def desktop(config, monkeypatch):
    config.dashboard_port = free_port()
    config.bot_token = ""  # or it would really call Telegram
    config.data_dir.mkdir()
    room = Quiet()
    monkeypatch.setattr(win, "starts_at_login", lambda: True)

    def voice(text):
        room.said.append(text)
        yield np.zeros(2400, np.float32)
    made = Desktop(config, Store(config.data_dir / "gate.db"), SimpleNamespace(mode="cloud"), room, lambda sound: "", voice)
    made.window = SimpleNamespace(shown=[], visible=False, show=lambda: made.window.shown.append(1))
    made.talk = Talk(lambda sound: "", made.mouth, made._heard)
    made.said = room.said
    return made


def post(desktop, path, cookie="", **body):
    request = urllib.request.Request(f"http://127.0.0.1:{desktop.cfg.dashboard_port}{path}", json.dumps(body).encode(), {"Content-Type": "application/json", "Cookie": cookie})
    try:
        return urllib.request.urlopen(request).status
    except urllib.error.HTTPError as err:
        return err.code


def enter(desktop):
    return "jarvis=" + desktop.panel.enter(desktop.url().split("key=")[1])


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
    desktop._heard("Open the garage", False)
    event = desktop.gate.next_event(1)
    assert (event["kind"], event["text"], event["via"], event["turn"]) == ("owner_message", "Open the garage", "voice", 0)
    assert desktop.live()["state"] == "thinking" and desktop.live()["you"][0] == "Open the garage"
    assert desktop.gate.part("Done.", 0)
    desktop.gate.say("Done.", spoken=True)
    assert soon(lambda: desktop.said) and soon(lambda: not desktop._waiting) and desktop.said == ["Done."]
    desktop.gate.say("New message from Ali.")  # not spoken yet
    assert soon(lambda: desktop.said == ["Done.", "New message from Ali."])


def test_a_missing_brain_is_noticed(desktop):
    desktop._heard("Hello?", False)
    desktop._notice_silence()
    assert desktop._waiting and not desktop.said
    desktop._last_talk -= 60
    desktop._notice_silence()
    assert not desktop._waiting and soon(lambda: desktop.said) and "isn't answering" in desktop.said[0]


def test_typed_questions_are_answered_out_loud_too(desktop):
    desktop.gate.pin.set(PIN)
    cookie = enter(desktop)
    assert post(desktop, "/api/chat", cookie, text="Hi") == 200 and desktop.live()["state"] == "thinking"
    assert desktop.gate.part("Hello.", desktop.gate.turn) and soon(lambda: desktop.said == ["Hello."])
    assert post(desktop, "/api/talk", cookie, do="speak") == 200 and not desktop.speaks
    desktop.gate.part("Quietly.", desktop.gate.turn)
    time.sleep(0.1)
    assert desktop.said == ["Hello."]


def test_interrupting_stops_the_old_answer(desktop):
    desktop._heard("Tell me a long story", False)
    assert desktop.gate.part("Once upon a time.", 0)
    desktop._heard("No, a short one", True)
    assert not desktop.gate.part("There was a king.", 0) and desktop.gate.part("Fine.", 1)


def test_permission_is_asked_on_screen_and_never_taken_by_voice(desktop):
    desktop.gate.pin.set(PIN)
    desktop._heard("Tell Ali I'm coming", False)
    request_id = desktop.gate.request("telegram.send", {"chat_id": 101, "text": "Coming"}, wait=0)["id"]
    assert soon(lambda: desktop.window.shown) and soon(lambda: any("permission" in t for t in desktop.said))
    for words in ("yes", "approve", "I approve", "yes send it", PIN):
        desktop._heard(words, False)
    assert desktop.gate.get(request_id)["status"] == "pending"
    cookie = enter(desktop)  # the window signs in by itself, but that is not a permission
    assert post(desktop, "/api/decide", cookie, id=request_id, approve=True) == 409
    assert desktop.gate.get(request_id)["status"] == "pending"


def test_only_the_apps_own_window_gets_in_without_the_pin(desktop):
    desktop.gate.pin.set(PIN)
    assert post(desktop, "/api/enter", key="") == 409 and post(desktop, "/api/enter", key="guess") == 409
    key = desktop.url().split("key=")[1]
    assert post(desktop, "/api/enter", key=key) == 200
    assert post(desktop, "/api/enter", key=key) == 409  # only once
    assert post(desktop, "/api/talk", do="mic") == 401


def test_what_happens_is_shown_live(desktop):
    desktop.gate.pin.set(PIN)
    request = urllib.request.Request(f"http://127.0.0.1:{desktop.cfg.dashboard_port}/api/live", headers={"Cookie": enter(desktop)})
    with urllib.request.urlopen(request, timeout=5) as lines:
        assert json.loads(lines.readline()[6:])["state"] == "asleep"
        lines.readline()
        desktop._heard("Hello", False)
        assert json.loads(lines.readline()[6:])["state"] == "thinking"


def test_stop_words(desktop):
    desktop._heard("Never mind.", False)
    assert desktop.gate.next_event(0) is None and not desktop.gate.paused
    desktop.talk.start()
    desktop._heard("That's all, thanks.", False)
    assert desktop.live()["state"] in ("speaking", "asleep") and not desktop.talk.awake
    desktop._heard("Stop everything!", False)
    assert desktop.gate.paused and desktop.live()["state"] == "stopped"
    desktop._heard("Open Chrome", False)
    assert soon(lambda: "I'm stopped." in desktop.said)


def test_shut_up_means_silence_until_let_back_in(desktop):
    desktop.talk.start()
    desktop._heard("Shut the fuck up.", False)
    quiet = list(desktop.said)
    desktop._heard("What time is it?", False)  # still muted: he stays silent and doesn't even think
    assert desktop.said == quiet and desktop.gate.next_event(0) is None
    desktop._heard("Okay, go ahead.", False)  # let back in
    desktop._heard("What time is it now?", False)
    assert desktop.gate.next_event(0) is not None  # now he takes the question


def test_first_words(desktop):
    desktop._first_words()
    assert not desktop.said  # no PIN yet
    desktop.gate.pin.set(PIN)
    desktop.steps[0].ready = True
    desktop._first_words(), desktop._first_words()
    assert soon(lambda: "This is my voice." in desktop.said) and desktop.said.count("This is my voice.") == 1
    desktop.steps[1].ready = True
    desktop._first_words(), desktop._first_words()
    assert desktop.gate.next_event(1)["kind"] == "hello" and desktop.gate.next_event(0) is None


def test_the_microphone_closes_when_you_switch_it_off(desktop):
    desktop.set_listening(False)
    assert desktop.room.muted.is_set() and desktop.live()["state"] == "off"
    desktop.talk_now()  # but the button in the window still starts a conversation
    desktop._mute_if_wanted()
    assert not desktop.room.muted.is_set() and desktop.live()["state"] == "listening"


def test_it_says_so_while_the_brain_is_downloading(desktop):
    desktop.steps.append(Step("Brain", done=43, total=100))
    desktop.model = SimpleNamespace(ready=threading.Event())
    desktop._heard("What's the weather?", False)
    assert soon(lambda: "It's at 43 percent." in desktop.said) and desktop.gate.next_event(0) is None


def test_model_is_downloaded_once(tmp_path, monkeypatch):
    from jarvis_windows import model as model_mod
    pulled, up = [], {"running": False}

    def fake_fetch(part, home, progress):  # stand in for the real downloader
        progress(part.size)  # report it all arrived
        (home / part.name).parent.mkdir(parents=True, exist_ok=True)
        (home / part.name).write_bytes(b"x")
        pulled.append(part.name)
        return home / part.name

    monkeypatch.setattr(model_mod, "fetch", fake_fetch)
    monkeypatch.setattr(model_mod.shutil, "disk_usage", lambda path: SimpleNamespace(free=10**13))
    monkeypatch.setattr(Model, "running", lambda self: up["running"])
    monkeypatch.setattr(Model, "_start", lambda self, weights, vision: up.update(running=True))  # don't launch a real engine
    step = Step("Brain")
    model = Model(SimpleNamespace(local_url="http://127.0.0.1:8779", local_model="qwen3.5-4b", local_context=16384), step, tmp_path)
    model.prepare()
    model.prepare()  # already running, so nothing is fetched again
    assert pulled == ["Qwen3.5-4B-UD-Q4_K_XL.gguf", "mmproj-F16.gguf"] and model.ready.is_set() and step.ready
    assert (step.done, step.total) == (2912109728 + 672423616, 2912109728 + 672423616)


def test_downloads_continue_and_are_checked(tmp_path):
    data, seen = bytes(range(256)) * 4000, []

    class Site(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append(self.headers.get("Range"))
            start = int((self.headers.get("Range") or "bytes=0-")[6:-1])
            self.send_response(206 if start else 200)
            self.send_header("Content-Length", str(len(data) - start))
            self.end_headers()
            self.wfile.write(data[start:start + 300_000] if len(seen) == 1 else data[start:])  # the first time, the line drops
        log_message = lambda *a: None
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Site)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    part = Part(f"http://127.0.0.1:{server.server_address[1]}/x", "sub/x.bin", len(data), hashlib.sha256(data).hexdigest())
    steps = []
    assert fetch(part, tmp_path, steps.append).read_bytes() == data and steps[-1] == len(data)
    assert seen[0] is None and seen[1].startswith("bytes=") and len(seen) == 2
    fetch(part, tmp_path)
    assert len(seen) == 2  # it is here already
    (tmp_path / "sub/x.bin").unlink()
    (tmp_path / "sub/x.bin.part").write_bytes(b"x" * len(data))  # something else entirely
    assert fetch(part, tmp_path).read_bytes() == data


def test_silence_around_a_sentence_is_cut():
    quiet, loud = np.zeros(7200, np.float32), np.full(2400, 0.2, np.float32)
    pieces = list(tidy(np.array_split(np.concatenate([quiet, loud, quiet, loud, quiet, quiet]), 18), 2))
    sound = np.concatenate(pieces)
    assert abs(len(sound) - (960 + 2400 + 7200 + 2400 + 5760)) < 10 and 0.36 < sound.max() < 0.4 and list(tidy([quiet])) == []


def test_model_choice_fits_the_graphics_card():
    assert [setup.choose_model(mb)[0] for mb in (0, 6144, 8188, 12282, 16376, 24564)] == ["qwen3.5-4b", "qwen3.5-4b", "qwen3.5-4b", "qwen3.5-9b", "qwen3.5-9b", "qwen3.5-27b"]


LISTING = """Available devices:
  Vulkan0: Intel(R) UHD Graphics (16186 MiB, 15377 MiB free)
  Vulkan1: NVIDIA GeForce RTX 4060 Laptop GPU (%d MiB, 7600 MiB free)
"""


def test_the_brain_fits_on_the_graphics_card():
    assert model.graphics_cards(LISTING % 8188)[0] == ("Vulkan1", "NVIDIA GeForce RTX 4060 Laptop GPU", 8188)
    assert model.graphics_cards("Available devices:\n  (none)") == []
    assert [model.fits(name, mb) for name, mb in (("qwen3.5-9b", 8188), ("qwen3.5-9b", 12282), ("qwen3.5-27b", 12282), ("qwen3.5-9b", 0), ("qwen3.5-4b", 24564))] == ["qwen3.5-4b", "qwen3.5-9b", "qwen3.5-9b", "qwen3.5-4b", "qwen3.5-4b"]


def test_a_slow_brain_makes_way_for_a_quicker_one(tmp_path, monkeypatch):
    monkeypatch.setattr(model.subprocess, "run", lambda *a, **k: SimpleNamespace(stdout=LISTING % 12282, stderr=""))
    def made():
        cfg = SimpleNamespace(local_model="qwen3.5:9b", local_url="http://127.0.0.1:1", local_context=16384)
        brain = model.Model(cfg, Step("model", "Brain"), tmp_path, tmp_path / "gate.toml")
        return brain
    (tmp_path / "gate.toml").write_text("")
    first = made()
    first._choose()
    assert (first.name, first._device) == (model.MODELS["qwen3.5-9b"].label, "Vulkan1")
    assert first._step_down("is too slow here") and first.name == model.MODELS["qwen3.5-4b"].label
    assert not first._step_down("is too slow here")
    again = made()
    again._choose()
    assert again.name == model.MODELS["qwen3.5-4b"].label


def test_he_can_talk_while_the_quicker_brain_downloads(tmp_path, monkeypatch):
    did, up = [], {"key": ""}
    brain = Model(SimpleNamespace(local_model="qwen3.5-9b", local_url="http://127.0.0.1:1", local_context=16384), Step("Brain"), tmp_path)
    brain.card = "GeForce"
    monkeypatch.setattr(brain, "running", lambda: bool(up["key"]))
    monkeypatch.setattr(brain, "_choose", lambda: None)
    monkeypatch.setattr(brain, "_download", lambda: did.append(("download", brain._key, up["key"], brain.ready.is_set())) or ("w", "v"))
    monkeypatch.setattr(brain, "_start", lambda weights, vision: up.update(key=brain._key))
    monkeypatch.setattr(brain, "stop", lambda: up.update(key=""))
    monkeypatch.setattr(brain, "_measure", lambda: setattr(brain, "speed", 5.0 if up["key"] == "qwen3.5-9b" else 60.0))
    brain.prepare()
    assert did == [("download", "qwen3.5-9b", "", False), ("download", "qwen3.5-4b", "qwen3.5-9b", True)]
    assert up["key"] == "qwen3.5-4b" and brain.speed == 60 and brain.ready.is_set()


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


@pytest.mark.parametrize("said,kind", [
    ("That's all, thanks. Goodbye.", "BYE"), ("Okay, good night Jarvis.", "BYE"), ("Bye bye!", "BYE"), ("No, that's it for now, thank you.", "BYE"),
    ("Stop, Jarvis!", "HUSH"), ("Stop. Stop!", "HUSH"), ("No wait, hold on", "HUSH"), ("Okay, thank you so much.", "THANKS"), ("Stop everything!", "STOP_ALL"),
    ("Stop the music", ""), ("Wait for the bus", ""), ("Thanks, what about tomorrow?", ""), ("Say goodbye to Ali", ""), ("Good.", ""), ("What does good night mean?", ""),
])
def test_short_remarks(said, kind):
    from jarvis_windows import desktop

    assert [name for name in ("STOP_ALL", "HUSH", "BYE", "THANKS") if getattr(desktop, name).fullmatch(desktop.plain(said))][:1] == ([kind] if kind else [])
