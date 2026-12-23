"""Ties it together: the gate, the ears, the voice, the window and the icon."""

from __future__ import annotations

import os
import platform
import random
import re
import secrets
import threading
import time
import traceback
from dataclasses import asdict
from pathlib import Path

from jarvis_gate.app import start as start_gate
from jarvis_voice.mouth import Mouth
from jarvis_voice.pocket import DEFAULT, VOICES, Pocket
from jarvis_voice.sound import Room
from jarvis_voice.talk import Talk

from . import looking, win
from .corner import Corner
from .model import Model, Step

# Short things you say that don't need any thinking. Each may be mixed with "okay", "Jarvis" and the like.
_FILLER = r"ok|okay|alright|all right|great|perfect|cool|nice|good|well|and|then|yes|yeah|no|nope|please|hey|jarvis"
# "Be quiet and stay quiet" — he goes silent and doesn't speak again until let back in (see _GO).
_SILENCE = r"shut (?:(?:the )?(?:fuck|fucking|hell|heck|hecking) )?up|shut it|stfu|shush|shh+|zip it|pipe down|be quiet|quiet|stop talking"
# Softer: stop the current thing, but no lasting mute.
_HUSH = r"stop(?: it| that)?|never ?mind|cancel(?: that)?|(?:thats )?enough|wait|hold on|nothing"
_THANKS = r"thanks(?: a lot| so much)?|thank you(?: so much| very much)?|cheers"
_BYE = r"bye(?: bye)?|good ?bye|good ?night|(?:thats|that is|thatll be) (?:all|it)(?: for (?:now|today))?|go (?:back )?to sleep|see you(?: later| soon| tomorrow)?|talk (?:to you )?(?:later|soon)|nothing else"
# After a "shut up" he stays silent until the owner lets him back in with one of these.
_GO = r"go ahead|go on|you can (?:talk|speak|go|carry on)|your turn|okay (?:go|talk|you can talk)|im done|alright go|speak now"


def _only(what: str, with_: str = _FILLER) -> re.Pattern:
    return re.compile(rf"(?:(?:{with_}) )*(?:{what})(?: (?:{with_}|{what}))*")


HUSH, SILENCE, THANKS, BYE, GO_AHEAD = _only(_HUSH), _only(_SILENCE), _only(_THANKS), _only(_BYE, f"{_FILLER}|{_THANKS}"), _only(_GO)
STOP_ALL = _only("emergency stop|(?:stop|shut down) everything")


def plain(text: str) -> str:
    return " ".join(re.sub(r"[^\w ]", "", text).casefold().split())


NOW_WATCHING = {
    "primary": ("Okay, I'm on your main screen. I see it live.", "Got your main screen. Go ahead, I'm watching.", "I'm watching your main screen now."),
    "secondary": ("Okay, I'm over on your second screen. I see it live.", "Got your second screen. Go ahead, I'm watching.", "I'm watching your second screen now."),
    "camera": ("There you are. I can see you now.", "Okay, I'm looking through your webcam.", "I see you, live."),
}
TRY = "Hello. This is how I sound. If you like it, I'll keep it."


class Desktop:
    def __init__(self, cfg, store, brain, room=None, hear=None, voice=None):
        self.cfg, self.store = cfg, store
        self.gate, self.panel = start_gate(cfg, store)
        self.steps = [Step("Voice", total=0), Step("Hearing")]
        self.model = None
        if brain.mode != "cloud":
            self.steps.append(Step("Brain"))
            self.model = Model(brain, self.steps[-1], cfg.data_dir, cfg.code_dir / "bin/engine/llama-server.exe")
        self.room = room or Room(self._sound_problem, win.default_devices)
        self.voice = voice or Pocket(cfg.code_dir / "bin/pocket-tts.exe", cfg.data_dir / "voice", self._chosen_voice)
        self.mouth = Mouth(self.voice, self.room.player)
        self._hear, self.talk = hear, None
        self.icon = self.window = None
        self._waiting = False  # you said or typed something and the answer isn't complete
        self._last_talk = 0.0
        self._hushed = False  # you told him to be quiet; he stays silent until you let him back in
        self._told_paused = False  # he's said "I'm stopped" once; he won't keep repeating it
        self._last_nudge = 0.0  # when he last spoke up on his own
        self._problem, self._you, self._version = "", ("", 0), 0
        code = cfg.data_dir / "setup-code"
        code.unlink(missing_ok=True)  # written by the first version
        if not self.gate.pin.is_set():
            self.panel.setup_code = secrets.token_urlsafe(24)
        self.panel.live, self.panel.control, self.panel.details, self.panel.report = self.live, self.control, self.details, self.report
        self.panel.on_typed, self.panel.session_hours = self._typed, 24 * 365  # the window stays signed in until Jarvis stops
        self.gate.on_part.append(self._part)
        self.gate.on_say.append(self._heard_from_jarvis)
        self.gate.on_pending.append(self._needs_permission)
        self.gate.talking = lambda: self.talk is not None and self.talk.state == "hearing"
        self.corner = Corner(lambda: self.gate.eyes.source, lambda: self.live()["state"] in ("hearing", "thinking", "speaking"))
        self._looked_for = 0  # goes up with every "look at this", so only the last one counts
        self._mute_if_wanted()

    # --- choices you make in the window, kept in the gate's own database ----------------
    def _chosen_voice(self) -> str:
        voice = self.store.get("voice") or self.cfg.voice_name
        return voice if voice in VOICES else DEFAULT

    @property
    def listens(self) -> bool:
        return self.store.get("listen", "1") == "1"

    @property
    def speaks(self) -> bool:
        return self.cfg.voice_enabled and self.store.get("speak", "1" if self.cfg.voice_speak else "0") == "1"

    @property
    def initiative(self) -> bool:
        """Whether he may speak up on his own when you're around and it's quiet."""
        return self.store.get("initiative", "1") == "1"

    def report(self) -> str:
        """What the owner can copy when something doesn't work. Nothing they said is in it."""
        folder, lines = self.cfg.data_dir, [f"Jarvis on {platform.platform()}, {os.cpu_count()} cores"]
        if self.model:
            lines.append(f"Brain: {self.model.name}, {self.model.card or 'no graphics card found'}, {self.model.speed} tokens a second, {'ready' if self.model.ready.is_set() else 'not ready'}")
        lines += [f"{step.name}: {'ready' if step.ready else step.doing or 'waiting'} {step.problem}".rstrip() for step in self.steps]
        lines.append(f"Screens and PC control: {'on' if self.cfg.screen_enabled else 'off'}. Webcam: {'on' if self.cfg.camera_enabled else 'off'}.")
        for file, only in ((folder / "jarvis.log", ""), (folder / "model" / "brain-engine.log", r"error|fail|memory|device|Vulkan|per second|offload|model size")):
            try:
                with open(file, "rb") as log:
                    log.seek(max(0, file.stat().st_size - 200_000))
                    found = [line[:300] for line in log.read().decode("utf-8", "replace").splitlines() if not only or re.search(only, line, re.IGNORECASE)]
                lines += [f"--- {file.name}", *found[-120:]]
            except OSError:
                pass
        return "\n".join(lines).replace(str(Path.home()), "~")

    def details(self) -> dict:
        talk = {"listen": self.listens, "speak": self.speaks, "login": win.starts_at_login(), "voice": self._chosen_voice(),
                "initiative": self.initiative,
                "voices": [{"id": key, "name": v.name, "about": v.about} for key, v in VOICES.items()]} if self.cfg.voice_enabled else None
        can = {"screen": "eyes.screen" in self.gate.handlers, "camera": "eyes.camera" in self.gate.handlers}
        brain = {"name": self.model.name, "card": self.model.card, "speed": self.model.speed} if self.model and self.model.ready.is_set() else None
        return {"talk": talk, "brain": brain, "parts": [asdict(step) for step in self.steps], "eyes": {"on": self.gate.eyes.source, **can} if any(can.values()) else None}

    def control(self, what: str, body: dict) -> None:
        if what == "mic":
            self.talk.sleep() if self.talk and self.talk.awake else self.talk_now()
        elif what == "hush":
            self._interrupt()
        elif what == "listen":
            self.set_listening(not self.listens)
        elif what == "speak":
            self.store.set("speak", "0" if self.speaks else "1")
            if not self.speaks:
                self.mouth.hush()
        elif what == "eyes":
            source = body.get("source")
            if source not in ("primary", "secondary", "camera", "off"):
                raise ValueError("unknown view")
            self._look(source, "", "dashboard")
        elif what == "initiative":
            self.store.set("initiative", "0" if self.initiative else "1")
        elif what == "login":
            win.start_at_login(not win.starts_at_login())
        elif what == "voice" and body.get("voice") in VOICES:
            self.store.set("voice", body["voice"])
            self._hushed = False
            self.mouth.hush()
            self.say(TRY)
        else:
            raise ValueError("unknown control")
        self._version += 1

    # --- what the window shows ------------------------------------------------------------
    def live(self) -> dict:
        talk, speaking = self.talk, self.mouth.speaking
        if self.gate.paused:
            state = "stopped"
        elif talk and talk.state in ("hearing", "speaking"):
            state = talk.state
        else:
            state = "speaking" if speaking else "thinking" if self._waiting else "listening" if talk and talk.awake else "asleep" if self.listens else "off"
        level = self.room.player.level if state == "speaking" else self.room.level if state in ("listening", "hearing") else 0
        return {"state": state, "level": round(min(level, 1), 2), "say": self.room.player.now if speaking else "", "you": self._you, "note": self._problem, "v": self._version}

    def url(self) -> str:
        code = f"key={self.panel.new_key()}" if self.gate.pin.is_set() else f"setup={self.panel.setup_code}"
        return f"http://127.0.0.1:{self.cfg.dashboard_port}/#{code}"

    def open(self) -> None:
        """You opened the window, so you probably want to talk."""
        if self.window:
            self.window.show()
        if self.talk and self.listens and self.gate.pin.is_set() and not self.gate.paused:
            self.talk.start()

    def _sound_problem(self, text: str) -> None:
        self._problem = text

    # --- what it hears ---------------------------------------------------------------
    def _run_room(self) -> None:
        checked, locked = 0.0, False
        while self.cfg.voice_enabled:
            try:
                for block in self.room:
                    if self.talk is None:
                        continue
                    if not self.cfg.voice_when_locked and time.monotonic() - checked > 1:
                        checked, locked = time.monotonic(), win.screen_locked()
                    if locked:
                        self.talk.sleep() if self.talk.awake else None
                        continue
                    self.talk.idle = 120 if self.window and self.window.visible or self.gate.eyes.source else 30
                    self.talk.hear(block)
                return
            except Exception:
                traceback.print_exc()
                time.sleep(5)

    def _get_voice(self) -> None:
        step = self.steps[0]
        while not step.ready:
            try:
                if hasattr(self.voice, "prepare"):
                    step.show("how I sound", self.voice.size(self._chosen_voice()))
                    self.voice.prepare(step.progress)
                step.ready = True
            except Exception as err:
                print(f"voice: {type(err).__name__}: {err}")
                step.problem = "Downloading my voice didn't work. Is the internet working? I'm trying again." if isinstance(err, OSError) else "My voice doesn't start. I'm trying again."
                time.sleep(10)
        while hasattr(self.voice, "fetch_all"):
            try:
                time.sleep(20)
                return self.voice.fetch_all()
            except OSError as err:
                print(f"other voices: {err}")

    def _get_hearing(self) -> None:
        from jarvis_voice import hear, turn
        from jarvis_common.fetch import fetch

        step = self.steps[1]
        while not step.ready:
            try:
                turn_model = None
                if self._hear is None:
                    step.show("how I understand you", hear.SIZE)
                    turn_model = turn.Turn(fetch(turn.MODEL, self.cfg.data_dir / "speech"))
                    self._hear = hear.listener(self.cfg, step.progress)
                self.talk = Talk(self._hear, self.mouth, self._heard, self._called, self._woken, turn_model, self.cfg.voice_sensitivity)
                step.ready = True
            except Exception as err:
                traceback.print_exc()
                step.problem = "Downloading speech recognition didn't work. Is the internet working? I'm trying again." if isinstance(err, OSError) else f"Speech recognition doesn't start ({err}). I'm trying again."
                time.sleep(10)

    def _woken(self) -> None:
        self.room.speakers(True)
        self.room.player.chime()
        self._hushed = False  # calling his name takes him off mute
        if self.gate.paused:
            return
        if time.monotonic() - self._last_talk > 240:
            self.gate.tell_brain("warm_up")  # so the first answer comes as fast as the others
        self._last_talk = time.monotonic()

    def _called(self) -> None:
        """Only "Hey Jarvis", and then nothing."""
        self.say(random.choice(("Yes?", "I'm here.", "Go ahead.", "What's up?", "Yeah?", "Mm-hmm?", "Listening.", "What do you need?")))

    def _heard(self, text: str, interrupted: bool) -> None:
        self._you = (text, self._you[1] + 1)
        self._last_talk = time.monotonic()
        words = plain(text)
        if interrupted or self._waiting:
            self.gate.interrupt()
        self._waiting = False
        if STOP_ALL.fullmatch(words):
            self.gate.stop("voice")
            self.talk.answered() if self.talk else None
            self.say("Stopped. Nothing runs until you type your PIN.")
        elif SILENCE.fullmatch(words):
            # "Shut up" means shut up: cut the audio now and say nothing. Stay quiet until he's let back in.
            self._hushed = True
            self.mouth.hush()
            self.talk.answered() if self.talk else None
        elif self._hushed:
            # He was told to be quiet. Only let a clear "go ahead" release him; otherwise keep silent.
            if GO_AHEAD.fullmatch(words):
                self._hushed = False
            self.talk.answered() if self.talk else None
        elif HUSH.fullmatch(words):
            # Softer "stop/never mind": drop what he's doing, but he's not muted for good.
            self.mouth.hush()
            self.talk.answered() if self.talk else None
        elif BYE.fullmatch(words):
            self.say(random.choice(("Talk soon.", "See you.", "Bye for now.")))
            if self.talk:
                self.talk.answered()
                self.talk.sleep()
        elif THANKS.fullmatch(words):
            self.say("Okay." if words.startswith("no") else random.choice(("Any time.", "You're welcome.", "Of course.")))
            self.talk.answered() if self.talk else None
        elif self._can_answer() and not self._about_looking(text, "voice"):
            self._waiting = True
            self.gate.owner_said(text, "voice")

    # --- what it looks at ---------------------------------------------------------------
    def _about_looking(self, text: str, via: str) -> bool:
        """True if this was about his eyes and is taken care of here."""
        now = self.gate.eyes.source
        source, alone = looking.wanted(plain(text), bool(now))
        if source == "screen":
            if not alone and now:  # "what am I doing?" while he's already watching something
                return False
            source = now if now in ("primary", "secondary") else self.store.get("eyes_screen", "primary")
        action = "eyes.camera" if source == "camera" else "eyes.screen"
        if not source or (source == now and not alone) or (source != "off" and action not in self.gate.handlers):
            return False
        if alone:  # the brain doesn't hear about it, so put it in the conversation here
            self.store.say(text, "you")
        self._look(source, "" if alone else text, via)
        return True

    def _look(self, source: str, question: str, via: str) -> None:
        """Open his eyes, or close them, and then pass on what you asked. In a thread, because it may need your PIN first."""
        self._looked_for += 1
        number, self.gate.last_via = self._looked_for, via
        if source == "off":
            was = self.gate.eyes.source
            self.gate.eyes.stop()
            return self.gate.say(random.choice(("Okay, eyes closed.", "Done, I'm not looking any more.", "Okay, I stopped watching.")) if was else "I wasn't watching anything.")
        self._waiting = True

        def look():
            args = {} if source == "camera" else {"which": source}
            outcome = self.gate.request("eyes.camera" if source == "camera" else "eyes.screen", args, "You asked me to look.", wait=300)
            if number != self._looked_for or outcome["status"] == "pending":  # you asked for something else, or never answered
                return
            if outcome["status"] == "done":
                if source != "camera":
                    self.store.set("eyes_screen", source)
                self._version += 1
                if question:
                    self._last_talk = time.monotonic()
                    return self.gate.owner_said(question, via)
            self.gate.say(random.choice(NOW_WATCHING[source]) if outcome["status"] == "done" else outcome["error"] if outcome["status"] == "failed" else "Okay, I won't look.")
        threading.Thread(target=look, daemon=True, name="look").start()

    def _can_answer(self) -> bool:
        if self.gate.paused:
            # Say it once, not every time he hears you while stopped — you know you stopped him.
            first, self._told_paused = not self._told_paused, True
            self.talk.answered() if self.talk else None
            if first:
                self.say("I'm stopped. Type your PIN in my window to start me again.")
            return False
        self._told_paused = False
        if self.model and not self.model.ready.is_set():
            step = self.steps[-1]
            far = f" It's at {100 * step.done // step.total} percent." if step.total else ""
            self.talk.answered() if self.talk else None
            self.say(f"I can hear you, but my brain is still downloading.{far} I'll speak up when it's done.")
            return False
        return True

    def _typed(self, text: str = "") -> bool:
        """You typed something. True if it's taken care of here, so the brain doesn't need to see it."""
        self._interrupt()
        self._hushed = False  # typing to him is reaching out; he can answer again
        self._you = ("", self._you[1] + 1)
        self._waiting = True
        self._last_talk = time.monotonic()
        if self.talk and self.talk.awake:
            self.talk.expecting = True
        ready = not self.gate.paused and not (self.model and not self.model.ready.is_set())
        return bool(text and ready and self._about_looking(text, "dashboard"))

    def _interrupt(self) -> None:
        self.mouth.hush()
        self.gate.interrupt()
        self._waiting = False
        if self.talk:
            self.talk.answered()

    def talk_now(self) -> None:
        if not self.talk:
            return
        self.mouth.hush()
        self.room.muted.clear()
        self.room.speakers(True)
        self.talk.start()

    def set_listening(self, on: bool) -> None:
        self.store.set("listen", "1" if on else "0")
        if not on and self.talk:
            self.talk.sleep()
        self._mute_if_wanted()
        self._version += 1

    def _mute_if_wanted(self) -> None:
        """With "Hey Jarvis" switched off, the microphone is closed outside of conversations."""
        wanted = not self.listens and not (self.talk and self.talk.awake)
        self.room.muted.set() if wanted else self.room.muted.clear()

    # --- what it says -------------------------------------------------------------------
    def say(self, text: str) -> None:
        if self.speaks and not self._hushed:
            self.room.speakers(True)
            self.mouth.say(text)

    def _part(self, text: str) -> None:
        if self.gate.last_via != "telegram":
            self.say(text)

    def _heard_from_jarvis(self, text: str, kind: str, spoken: bool) -> None:
        if kind == "reply":
            self._waiting = False
            if self.talk:
                self.talk.answered()
        if kind == "notification" or (kind == "reply" and not spoken and self.gate.last_via != "telegram"):
            self.say(text)
        self._version += 1

    def _needs_permission(self, row: dict) -> None:
        # Approving is never possible by voice: anyone in the room, or a video, could say "yes".
        self._version += 1
        if self.icon:
            self.icon.notify(row["preview"][:200], "Jarvis needs your permission")
        if self.gate.last_via != "telegram":
            self.say("I need your permission for that. Have a look at my window.")
            if self.window:
                self.window.show()

    # --- background ----------------------------------------------------------------------
    def start(self) -> None:
        jobs = [self._housekeeping] + ([self.model.look_after] if self.model else [])
        if self.cfg.voice_enabled:
            jobs += [self._run_room, self._get_voice, self._get_hearing]
        else:
            self.steps[:2] = []
        self.corner.start()
        for job in jobs:
            threading.Thread(target=job, daemon=True, name=job.__name__).start()

    def _first_words(self) -> None:
        """Once after installing: say hello, and say so if the downloads take a while."""
        if self.store.get("greeted") == "2" or not self.gate.pin.is_set() or self.gate.paused:
            return
        if all(step.ready for step in self.steps):
            self.store.set("greeted", "2")
            self._waiting, self._last_talk = True, time.monotonic()
            self.talk_now()
            if self.talk:
                self.talk.expecting = True
            self.gate.tell_brain("hello")
        elif self.steps[0].ready and self.store.get("greeted") != "1" and not self.mouth.speaking:
            self.store.set("greeted", "1")
            self.say("Hi, I'm Jarvis. This is my voice. The rest of me is still downloading, and that can take a while. I'll speak up as soon as I'm ready.")

    def _maybe_nudge(self) -> None:
        """When you're clearly around and it's been quiet a while, let him decide whether to speak up.
        He only actually says something if he has a thought worth sharing; the brain decides that."""
        if not (self.initiative and self.speaks and self.listens) or self.gate.paused or self._hushed:
            return
        here = self.window and self.window.visible and self.talk and self.talk.awake
        now = time.monotonic()
        quiet = not self.mouth.speaking and not self._waiting and not self.gate.pending()
        if here and quiet and now - self._last_talk > 90 and now - self._last_nudge > 1200:
            self._last_nudge = now
            self.gate.tell_brain("nudge")

    def _notice_silence(self) -> None:
        """The brain is a separate program. If it is gone, say so instead of thinking forever."""
        seen = self.gate.brain_seen
        since = time.monotonic() - max(self._last_talk, seen)
        patience = 400 if seen else 30  # a slow PC can need minutes to load the model
        if self._waiting and since > patience and self.gate.unread():
            self._waiting = False
            if self.talk:
                self.talk.answered()
            self.say("My brain isn't answering. If that doesn't change, restart the PC.")

    def _housekeeping(self) -> None:
        quiet_since = time.monotonic()
        while True:
            try:
                self.gate.expire()
                win.stay_awake(self.cfg.voice_keep_awake and self.cfg.voice_enabled and self.listens)
                self._first_words()
                self._notice_silence()
                self._maybe_nudge()
                self._mute_if_wanted()
                if self.mouth.speaking or self._waiting or self.talk and self.talk.awake:
                    quiet_since = time.monotonic()
                elif time.monotonic() - quiet_since > 4:
                    self.room.speakers(False)
                if self.icon:
                    self.icon.refresh()
            except Exception:
                traceback.print_exc()
            time.sleep(1)

    def quit(self) -> None:
        if hasattr(self.voice, "stop"):
            self.voice.stop()
        if self.window:
            self.window.quit()
