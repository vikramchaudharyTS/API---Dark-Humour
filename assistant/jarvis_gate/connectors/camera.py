"""The webcam: one still picture of whatever is in front of the computer's camera.

Jarvis uses this to *see*. The frame comes back as a small JPEG in the same shape
as the phone's screenshot, so the rest of the system can show it to the vision model
without any extra work. The owner is always asked before the camera is switched on
(see the camera.look rule in policy.py).
"""

from __future__ import annotations

import base64
from typing import Any

# Keep the picture small: the long edge never goes past this, so the model gets a
# clear-enough view without us carrying a huge frame around.
_MAX_EDGE = 1280
_JPEG_QUALITY = 80  # 0-100; 80 looks fine and keeps the file tiny.

# Two friendly things to say when it doesn't work. Both mention "webcam" on purpose.
_NO_OPENCV = "I couldn't reach your webcam — the camera library (opencv) isn't installed on this machine yet."
_NO_PICTURE = "I couldn't get a picture from your webcam — is a camera connected and not in use by another app?"


def _load_cv2() -> Any:
    """Bring in OpenCV only when we actually need it, and turn any failure into a kind message."""
    try:
        import cv2  # imported lazily so this module loads fine on a machine without OpenCV
    except Exception as problem:  # not installed, or a broken build — either way, don't leak the raw error
        raise RuntimeError(_NO_OPENCV) from problem
    return cv2


def _fit(cv2: Any, frame: Any, max_edge: int) -> Any:
    """Shrink the frame so its longest side is at most max_edge. Small frames are left as they are."""
    height, width = int(frame.shape[0]), int(frame.shape[1])
    longest = max(height, width)
    if longest <= max_edge:
        return frame
    scale = max_edge / longest
    # cv2 wants the new size as (width, height); never let it round down to zero.
    size = (max(1, round(width * scale)), max(1, round(height * scale)))
    return cv2.resize(frame, size, interpolation=cv2.INTER_AREA)


class Camera:
    """The computer's default webcam. look() grabs a single still frame."""

    def __init__(self, device: int = 0, *, _cv2: Any = None):
        # device: which camera to use (0 is the default one). _cv2 is a seam for tests;
        # in real use it stays None and OpenCV is imported the first time look() runs.
        self._device = device
        self._cv2 = _cv2

    def look(self) -> dict:
        """Take one picture and hand it back as {"image", "media_type", "note"}, like phone.screenshot."""
        cv2 = self._cv2 if self._cv2 is not None else _load_cv2()
        capture = cv2.VideoCapture(self._device)
        try:
            if not capture.isOpened():
                raise RuntimeError(_NO_PICTURE)
            got, frame = capture.read()
            if not got or frame is None:
                raise RuntimeError(_NO_PICTURE)
            frame = _fit(cv2, frame, _MAX_EDGE)
            height, width = int(frame.shape[0]), int(frame.shape[1])
            encoded, buffer = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), _JPEG_QUALITY])
            if not encoded:
                raise RuntimeError(_NO_PICTURE)
            return {"image": base64.b64encode(buffer.tobytes()).decode(), "media_type": "image/jpeg", "note": f"{width}x{height}"}
        finally:
            # Always let go of the camera, even if something above went wrong.
            capture.release()
