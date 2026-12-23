"""The live view: main screen, second screen or webcam, on until the owner says stop."""

import base64
import io
import time

import pytest
from PIL import Image

from conftest import PIN
from fakes import local as local_model
from jarvis_brain.config import Config
from jarvis_brain.gate_client import GateClient
from jarvis_brain.service import Service
from jarvis_gate import app, eyes
from jarvis_gate.rpc import Rpc


class FakeView:
    every = 0.02

    def __init__(self):
        self.colour, self.closed, self.broken = "black", 0, ""

    def __call__(self):
        return self

    def open(self):
        if self.broken:
            raise RuntimeError(self.broken)

    def grab(self):
        return Image.new("RGB", (1920, 1080), self.colour)

    def close(self):
        self.closed += 1


@pytest.fixture
def views():
    return {name: FakeView() for name in ("primary", "secondary", "camera")}


@pytest.fixture
def gate(config, views):
    config.screen_enabled = config.camera_enabled = True
    gate = app.build(config)
    gate.pin.set(PIN)
    gate.eyes._views = views
    yield gate
    gate.eyes.stop()


def until(what, seconds=3):
    end = time.monotonic() + seconds
    while not what() and time.monotonic() < end:
        time.sleep(0.01)
    return what()


def watch(gate, action="eyes.screen", **args):
    return gate.request(action, args, wait=5)


@pytest.mark.parametrize("case", ["locked", "set to ask"])
def test_nothing_is_seen_while_the_pc_is_locked_or_if_the_owner_wants_to_be_asked(gate, case):
    if case == "locked":
        gate.locked = lambda: True
    else:
        gate.config.always_ask = ["eyes.camera"]
    assert gate.request("eyes.camera", {}, wait=0)["status"] == "pending"
    assert gate.eyes.source == "" and gate.look() is None


def test_the_view_stays_on_and_shows_this_very_moment(gate, views):
    outcome = watch(gate, which="secondary")
    assert outcome["status"] == "done" and gate.eyes.source == "secondary"
    time.sleep(0.2)
    views["secondary"].colour = "white"
    seen = gate.look()
    now = Image.open(io.BytesIO(base64.b64decode(seen["pictures"][-1]["image"])))
    assert seen["where"] == "second screen" and now.getpixel((5, 5))[0] > 240 and gate.eyes.source == "secondary"


def test_stopping_needs_no_pin_and_really_closes_it(gate, ask, settle, views):
    watch(gate, "eyes.camera")
    assert gate.request("eyes.stop", {}, wait=5)["status"] == "done"
    assert gate.look() is None and until(lambda: views["camera"].closed)


def test_taking_the_permission_back_closes_the_eyes(gate, ask, settle, views):
    gate.config.always_ask = ["eyes.camera"]
    waiting = ask("eyes.camera")
    gate.decide(waiting, True, "dashboard", PIN)
    settle(waiting)
    assert gate.eyes.source == "camera"
    gate.stop("dashboard")
    assert until(lambda: gate.eyes.source == "" and views["camera"].closed)


def test_stop_everything_closes_the_eyes(gate, ask, settle, views):
    watch(gate, which="primary")
    gate.stop("dashboard")
    assert gate.look() is None and until(lambda: views["primary"].closed)


def test_a_view_that_fails_leaves_the_old_one_on(gate, ask, settle, views):
    watch(gate, which="primary")
    views["secondary"].broken = "Windows only shows me one screen."
    outcome = gate.request("eyes.screen", {"which": "secondary"}, wait=5)
    assert outcome["status"] == "failed" and "one screen" in outcome["error"] and gate.eyes.source == "primary"


def test_a_real_camera_picture(tmp_path):
    cv2 = pytest.importorskip("cv2")
    np = pytest.importorskip("numpy")
    film = cv2.VideoWriter(str(tmp_path / "me.avi"), cv2.VideoWriter_fourcc(*"MJPG"), 10, (320, 240))
    for _ in range(40):
        film.write(np.full((240, 320, 3), (10, 20, 200), np.uint8))  # blue, green, red
    film.release()
    view = eyes.CameraView(devices=(str(tmp_path / "me.avi"),))
    if not cv2.VideoCapture(str(tmp_path / "me.avi"), cv2.CAP_ANY).isOpened():
        pytest.skip("this OpenCV can't read films")
    if eyes.WINDOWS:
        pytest.skip("the drivers for webcams don't read files")
    view.open()
    red, _, blue = view.grab().getpixel((100, 100))
    view.close()
    assert red > 150 > 60 > blue


def test_no_camera_says_what_to_check():
    pytest.importorskip("cv2")
    with pytest.raises(RuntimeError, match="webcam.*Privacy"):
        eyes.CameraView(devices=(97,)).open()


def test_locking_the_pc_doesnt_end_the_view(gate, ask, settle, views, monkeypatch):
    from jarvis_gate import eyes as module

    class Second(float):
        """A second that passes in no time."""
        def __rmul__(self, times):
            return times * 1.0

    class Locked(views["primary"].__class__):
        every, times = Second(0.01), 0

        def grab(self):
            Locked.times += 1
            if 3 < Locked.times < 300:
                raise OSError("the PC is locked")
            return super().grab()
    monkeypatch.setattr(module, "_locked", lambda: 3 < Locked.times < 300)
    gate.eyes._views["primary"] = lambda *a: Locked()
    watch(gate, which="primary")
    end = time.time() + 60
    while Locked.times < 310 and time.time() < end:
        time.sleep(0.05)
    assert Locked.times >= 310 and gate.eyes.source == "primary"


def test_updating_switches_the_eyes_and_hands_on(tmp_path):
    from jarvis_gate import config as settings
    from jarvis_windows.__main__ import upgraded

    old = '[screen]                          # mouse, keyboard and screenshots on this computer\nenabled = false\n'
    new = upgraded(old)
    for folders in ('["~/Videos"]', '["~/Videos", "~/Downloads"]'):
        assert '"~/Downloads", "~/Desktop", "~/Pictures"]' in upgraded(f'readable_folders = {folders}   # Jarvis can read here, never write\n')
    (tmp_path / "gate.toml").write_text(new, encoding="utf-8")
    loaded = settings.load(tmp_path)
    assert loaded.screen_enabled and loaded.camera_enabled and upgraded(new) == new
    assert "asks first" not in upgraded("[camera]                          # let Jarvis watch through the webcam live (he asks first)\nenabled = true\n")
    mine = "[screen]\nenabled = false  # I don't want this\n\n[camera]\nenabled = false\n"
    assert upgraded(mine) == mine


@pytest.fixture
def jarvis(gate, config, tmp_path):
    rpc = Rpc(gate)
    rpc.start()

    def go(answers):
        server = local_model(answers)
        return Service(Config(home=tmp_path, mode="local", local_url=server.url), GateClient(config.socket, str(config.token_file)), None), server
    yield go
    rpc.stop()


def pictures(request):
    return [p for m in request["body"]["messages"] if isinstance(m["content"], list) for p in m["content"] if p.get("type") == "image_url"]


def test_he_sees_the_screen_with_everything_you_say(gate, ask, settle, jarvis):
    service, server = jarvis([{"content": "That's a hammer candle."}, {"content": "Now it's green."}, {"content": "Blind again."}])
    watch(gate, which="primary")
    service.handle({"kind": "owner_message", "text": "what is this?"})
    service.handle({"kind": "owner_message", "text": "and now?"})
    assert pictures(server.requests[0]) and "main screen" in str(server.requests[0]["body"]["messages"])
    assert len(pictures(server.requests[1])) == len(pictures(server.requests[0]))  # only what is there now
    gate.request("eyes.stop", {}, wait=5)
    service.handle({"kind": "owner_message", "text": "and now?"})
    assert not pictures(server.requests[2])


def test_a_picture_too_big_for_the_graphics_card_is_left_out(gate, ask, settle, jarvis):
    service, server = jarvis([(500, "failed to process mtmd chunk"), {"content": "I'll go by your words."}])
    watch(gate, which="primary")
    service.handle({"kind": "owner_message", "text": "what is this?"})
    assert [m["text"] for m in gate.store.query("SELECT text FROM outbox WHERE kind='reply'")] == ["I'll go by your words."]
    assert pictures(server.requests[0]) and not pictures(server.requests[1])
