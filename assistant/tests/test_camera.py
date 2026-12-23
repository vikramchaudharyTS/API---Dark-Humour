import base64
import sys
import types

import pytest

from jarvis_gate.connectors.camera import Camera


class _Buffer:
    """Stands in for the numpy array cv2.imencode returns; look() only calls .tobytes()."""

    def __init__(self, data: bytes):
        self._data = data

    def tobytes(self) -> bytes:
        return self._data


class _Frame:
    """A pretend captured frame. Only .shape is ever read (height, width, channels)."""

    def __init__(self, height: int, width: int):
        self.shape = (height, width, 3)


class _Capture:
    """Mimics cv2.VideoCapture: it opens (or not), reads one frame (or not), and gets released."""

    def __init__(self, *, opened: bool = True, frame=None):
        self._opened = opened
        self._frame = frame
        self.released = False

    def isOpened(self) -> bool:
        return self._opened

    def read(self):
        return (self._frame is not None, self._frame)

    def release(self) -> None:
        self.released = True


def fake_cv2(capture: _Capture, seen: list | None = None):
    """A tiny cv2 stand-in: hands back the given capture and 'encodes' frames to fixed bytes."""
    module = types.SimpleNamespace()
    module.IMWRITE_JPEG_QUALITY = 1
    module.INTER_AREA = 3

    def video_capture(device):
        if seen is not None:
            seen.append(device)
        return capture

    module.VideoCapture = video_capture
    # resize is handed (width, height); return a frame whose shape reflects that.
    module.resize = lambda frame, size, interpolation=None: _Frame(size[1], size[0])
    module.imencode = lambda ext, frame, params: (True, _Buffer(b"\xff\xd8\xff\xe0JPEGDATA"))
    return module


def test_look_returns_an_image_dict_that_decodes():
    seen: list = []
    camera = Camera(device=2, _cv2=fake_cv2(_Capture(frame=_Frame(480, 640)), seen))
    shot = camera.look()
    assert seen == [2]  # the device we chose is the one that was opened
    assert set(shot) >= {"image", "media_type"}
    assert shot["media_type"] == "image/jpeg"
    assert base64.b64decode(shot["image"]) == b"\xff\xd8\xff\xe0JPEGDATA"
    assert shot["note"] == "640x480"


def test_look_downscales_a_big_frame_and_releases_the_camera():
    capture = _Capture(frame=_Frame(2000, 4000))  # far wider than the 1280 limit
    camera = Camera(_cv2=fake_cv2(capture))
    shot = camera.look()
    assert shot["note"] == "1280x640"  # longest edge pulled down to 1280, aspect kept
    assert capture.released is True


def test_look_complains_when_the_camera_will_not_open():
    capture = _Capture(opened=False)
    camera = Camera(_cv2=fake_cv2(capture))
    with pytest.raises(RuntimeError, match="webcam"):
        camera.look()
    assert capture.released is True  # released even when it never opened


def test_look_complains_when_there_is_no_frame():
    capture = _Capture(opened=True, frame=None)
    camera = Camera(_cv2=fake_cv2(capture))
    with pytest.raises(RuntimeError, match="webcam"):
        camera.look()
    assert capture.released is True


def test_a_missing_opencv_becomes_a_friendly_runtime_error(monkeypatch):
    # With no injected cv2, look() imports it for real. Force that import to fail.
    monkeypatch.setitem(sys.modules, "cv2", None)
    camera = Camera()
    with pytest.raises(RuntimeError, match="webcam") as caught:
        camera.look()
    assert not isinstance(caught.value, ImportError)  # the ImportError must not leak out
