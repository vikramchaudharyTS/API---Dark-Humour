"""Ties it together: the gate, the ears, the voice and the icon."""

from __future__ import annotations

import re
import secrets
import threading
import time
import traceback

from jarvis_gate.app import start as start_gate
from jarvis_voice.ears import Ears, Microphone, Whisper
from jarvis_voice.mouth import Mouth

from . import win
from .model import Model

HUSH = {"stop", "stop talking", "stop it", "be quiet", "quiet", "shut up", "never mind", "nevermind", "cancel", "enough", "that's enough", "thanks", "thank you"}
STOP_ALL = re.compile(r"(emergency stop|stop everything|stop jarvis|shut down everything)")
LISTENING, OFF = 'Listening for "Hey Jarvis"', "Microphone off"


class Desktop:
    def __init__(self, cfg, store, brain, microphone=None, transcribe=None, mouth=None, chimes=None):
        self.cfg = cfg
        self.gate, self.panel = start_gate(cfg, store)
        self.mic = microphone or Microphone(lambda problem: self._show("microphone", problem))
        self._transcribe = transcribe
        self.mouth = mouth if mouth is not None else Mouth(self._finished_speaking)
        self.chimes = chimes or win.Chimes(cfg.data_dir)
        self.model = Model(brain, lambda text: self._show("model", text)) if brain.mode != "cloud" else None
        self.icon = None
        self._now = threading.Event()  # listen without the wake word
        code = cfg.data_dir / "setup-code"
        if not self.gate.pin.is_set():
            self.panel.setup_code = secrets.token_urlsafe(24)
            code.write_text(self.panel.setup_code, encoding="utf-8")
        else:
            code.unlink(missing_ok=True)
        self.gate.on_say.append(self._heard_from_jarvis)
        self.gate.on_pending.append(self._needs_permission)

    # --- what you see ------------------------------------------------------------
    def _show(self, what: str, text: str) -> None:
        self.panel.status[what] = text
        if self.icon:
            self.icon.refresh()

    def url(self) -> str:
        code = "" if self.gate.pin.is_set() else f"#setup={self.panel.setup_code}"
        return f"http://127.0.0.1:{self.cfg.dashboard_port}/{code}"

    def open(self) -> None:
        win.open_panel(self.url())

    # --- what it hears ---------------------------------------------------------------
    def run_ears(self) -> None:
        if not self.cfg.voice_enabled:
            return
        while True:
            try:
                return self._listen()
            except Exception as err:
                traceback.print_exc()
                self._show("voice", f"Voice isn't working ({err}). Trying again in a minute")
                time.sleep(60)

    def _listen(self) -> None:
        if self._transcribe is None:
            self._show("voice", "Getting speech recognition ready. The first time, this downloads about 500 MB")
            self._transcribe = Whisper(self.cfg.voice_model, self.cfg.voice_language, str(self.cfg.data_dir / "speech"))
        ears = Ears(self._transcribe, self._woken, self._heard, self._heard_nothing, self.cfg.voice_sensitivity)
        self._show("voice", LISTENING)
        checked, locked = 0.0, False
        for block in self.mic:
            if not self.cfg.voice_when_locked and time.monotonic() - checked > 1:
                checked, locked = time.monotonic(), win.screen_locked()
            if locked:
                ears.forget() if ears.recording else None
                continue
            if self._now.is_set():
                self._now.clear()
                self.mic.drop()
                ears.listen()
                self.chimes.play("listening")
                self._show("voice", "I'm listening")
                continue
            was_recording = ears.recording
            ears.hear(block)
            if was_recording and not ears.recording:
                self.mic.drop()  # what came in while turning speech into text

    def _woken(self) -> None:
        self.mouth.hush()
        self.chimes.play("listening")
        self._show("voice", "I'm listening")
        if self.model:
            self.model.warm_up()

    def _heard_nothing(self) -> None:
        self.chimes.play("nothing")
        self._show("voice", LISTENING)

    def _heard(self, text: str) -> None:
        self._show("voice", LISTENING)
        plain = re.sub(r"[^\w' ]", "", text).strip().casefold()
        if STOP_ALL.fullmatch(plain):
            self.gate.stop("voice")
            self.mouth.say("Stopped. Nothing runs until you type your PIN.")
        elif plain in HUSH:
            self.chimes.play("done")
        elif self.gate.paused:
            self.mouth.say("I'm stopped. Type your PIN in my window to start me again.")
        else:
            self.chimes.play("done")
            self.gate.owner_said(text, "voice")

    def talk_now(self) -> None:
        self.mouth.hush()
        self._now.set()

    def set_listening(self, on: bool) -> None:
        self.mic.muted.clear() if on else self.mic.muted.set()
        self._show("voice", LISTENING if on else OFF)

    # --- what it says -------------------------------------------------------------------
    def _heard_from_jarvis(self, text: str, kind: str) -> None:
        if self.cfg.voice_speak and (kind == "notification" or (kind == "reply" and self.gate.last_via == "voice")):
            self.mouth.say(text)

    def _finished_speaking(self, text: str) -> None:
        if text.rstrip().endswith("?") and self.gate.last_via == "voice" and not self.mic.muted.is_set():
            self._now.set()  # it asked you something, so just answer

    def _needs_permission(self, row: dict) -> None:
        # Approving is never possible by voice: anyone in the room, or a video, could say "yes".
        if self.icon:
            self.icon.notify(row["preview"][:200], "Jarvis needs your permission")
        if self.gate.last_via == "voice":
            if self.cfg.voice_speak:
                self.mouth.say("I need your permission for that. Please check my window.")
            if time.time() - self.panel.last_seen > 5:
                self.open()

    # --- background ----------------------------------------------------------------------
    def start(self) -> None:
        jobs = [self.run_ears, self._housekeeping] + ([self.model.look_after] if self.model else [])
        for job in jobs:
            threading.Thread(target=job, daemon=True, name=job.__name__).start()

    def _housekeeping(self) -> None:
        while True:
            self.gate.expire()
            win.stay_awake(self.cfg.voice_keep_awake and self.cfg.voice_enabled and not self.mic.muted.is_set())
            time.sleep(10)
