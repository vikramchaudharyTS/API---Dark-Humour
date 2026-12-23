"""The brain's main loop: owner messages, approved requests, Telegram arrivals, schedules, and his own thinking."""

from __future__ import annotations

import json
import random
import time
import traceback
from datetime import datetime

from . import prompts
from .claude import BrainError, ClaudeBrain
from .config import DAYS
from .gate_client import GateClient, GateDown
from .local import LocalBrain
from .memory import Memory
from .tools import Toolbox, describe_outcome, quote_untrusted

QUIET_SECONDS = 15  # let someone finish a burst of messages before reacting
REFLECT_EVERY = 180  # at most this often, he thinks over what was said
BUSY = 45  # don't think to himself while a conversation is this fresh
WAIT_WORDS = ("Let me check.", "One moment.", "Let me look that up.", "Give me a second.")
SLOW = ("web_", "video_", "telegram_", "youtube_", "shell_", "screen_", "computer_")  # tools worth saying "one moment" for


class Service:
    def __init__(self, config, gate=None, claude_client=None):
        self.cfg = config
        self.gate = gate or GateClient(config.gate, config.gate_token_file)
        self.memory = Memory(config.home / "memory.db")
        self._claude_client = claude_client
        self._arrived: dict[int, dict] = {}
        self._actions = {item["action"]: item for item in self.gate.call("manifest")}
        self._reflected, self._owner_near = 0.0, 0.0
        private_here = config.mode != "hybrid"
        system = lambda extra="": prompts.SYSTEM.format(name=config.name, personality=config.personality, extra=extra)
        if config.mode != "cloud":
            box = Toolbox(self.gate, self.memory, True, include_screen=True)
            self.local = LocalBrain(config, box, system(), self._activity, where=self._where, about=lambda: self._about(True))
        else:
            self.local = None
        if config.mode == "local":
            self.main = self.local
        else:
            extra = "" if private_here else prompts.CLOUD_PRIVATE
            known = self._about(False)  # a snapshot; the cloud brain's system can't change mid-conversation
            box = Toolbox(self.gate, self.memory, private_here, delegate=None if private_here else self._delegate)
            self.main = ClaudeBrain(config, box, system(extra) + (f"\n\n{known}" if known else ""), self._activity, claude_client)

    def _where(self) -> dict:
        return {"url": self.cfg.local_url}

    def _about(self, private: bool) -> str:
        facts = [f["fact"] for f in self.memory.search("", private, limit=18)]
        views = [v["text"] for v in self.memory.thoughts("view", 5)]
        now = time.time()
        plans = [p["text"] for p in self.memory.thoughts("plan", 12, open_only=True) if p["due"] <= now]
        return prompts.about(facts, views, plans)

    def _activity(self, text: str) -> None:
        self.gate.call("activity", text=text)

    def _say(self, text: str, spoken: bool = False) -> None:
        if text:
            self.gate.call("say", text=text, spoken=spoken)

    def _answer(self, brain, text: str, turn: int | None) -> str:
        """Think, and pass the answer on sentence by sentence so it can be spoken right away. Returns the final text."""
        if turn is None:
            answer = brain.run(self._stamp(text))
            self._say(answer)
            return answer
        said, wanted = [], True

        def tell(sentence: str) -> bool:
            nonlocal wanted
            said.append(sentence) if sentence else None
            wanted = self.gate.call("part", text=sentence, turn=turn)
            return wanted

        def on_tool(name: str) -> None:
            if not said and name.startswith(SLOW):
                tell(random.choice(WAIT_WORDS))
        answer = brain.run(self._stamp(text), tell, on_tool)
        if answer:
            self.gate.call("say", text=answer, spoken=True, turn=turn)
        elif wanted and not said:  # small models sometimes finish without a word
            self._say("Sorry, I lost my thread. Could you say that again?")
        return answer or " ".join(said)

    @staticmethod
    def _stamp(text: str) -> str:
        return f"[{datetime.now().astimezone():%A %Y-%m-%d %H:%M %z}] {text}"

    def _delegate(self, task: str) -> str:
        answer = self.local.run(self._stamp(task))
        self._say(answer)
        return "Done by the local model. The owner has its answer; you can't see it."

    @property
    def _private_brain(self):
        return self.local or self.main

    # --- events --------------------------------------------------------------------
    def handle(self, event: dict) -> None:
        kind = event["kind"]
        try:
            if kind == "owner_message":
                self._owner_near = time.monotonic()
                if event["text"].strip() == "/new":
                    for brain in {id(b): b for b in (self.main, self.local) if b}.values():
                        brain.reset()
                    return self._say("Fresh start. I still have my saved memories.")
                spoken = prompts.SPOKEN if event.get("via") == "voice" else ""
                reply = self._answer(self.main, spoken + event["text"], event.get("turn"))
                if reply.strip():
                    self.memory.talked(event["text"], reply)
            elif kind == "hello":  # first start after installing
                self._owner_near = time.monotonic()
                self._answer(self.main, prompts.HELLO, event.get("turn"))
            elif kind == "warm_up":
                self.main.warm_up()
            elif kind == "nudge":  # the owner is around and it's quiet; say something if it's worth it
                self._maybe_speak_first()
            elif kind == "request_result":
                self._outcome(event)
            elif kind == "telegram_message":
                if self.cfg.telegram_watch != "off":
                    chat = self._arrived.setdefault(event["chat_id"], {"chat": event["chat"], "messages": []})
                    chat["messages"].append(event["message"])
                    chat["last"] = time.monotonic()
        except BrainError as err:
            print(f"{kind}: {err}")
            self._say(str(err))

    def _maybe_speak_first(self) -> None:
        if self.local is None:
            return
        now = time.time()
        due = [p for p in self.memory.thoughts("plan", 1, open_only=True) if p["due"] <= now]
        item = self.memory.thoughts("thought", 1, open_only=True) or due
        if not item:
            return
        note = item[0]
        text, added = self.local.speak_first(prompts.SPEAK_FIRST.format(note=note["text"]))
        self.memory.done(note["id"])  # raised or thought better of it; either way, don't keep bringing it up
        if text.strip():
            self.local.said(added)
            self.gate.call("announce", text=text)

    def _outcome(self, event: dict) -> None:
        brain = next((b for b in (self.main, self.local) if b and event["id"] in b.toolbox.asked), None)
        if brain is None:  # asked before a restart, or by an automatic reply
            private = self._actions.get(event["action"], {}).get("private", True)
            brain = self._private_brain if private else self.main
        brain.toolbox.asked.discard(event["id"])
        result = describe_outcome(event["action"], event)
        self._say(brain.run(self._stamp(f"(From the gatekeeper) Your earlier request {event['id']}, {event['action']}, finished with status "
                                        f"{event['status']}.\n{result.text}\nTell the owner briefly and continue if there was more to do.")))

    def telegram_ready(self, now: float | None = None) -> None:
        now = time.monotonic() if now is None else now
        for chat_id in [c for c, chat in self._arrived.items() if now - chat["last"] >= QUIET_SECONDS]:
            chat = self._arrived.pop(chat_id)
            reply = self.cfg.telegram_watch == "reply" and chat_id in self.cfg.telegram_reply_to
            only = {"telegram.read": {"chat_id": chat_id}} | ({"telegram.send": {"chat_id": chat_id}} if reply else {})
            box = Toolbox(self.gate, self.memory, True, only=only)
            system = prompts.SYSTEM.format(name=self.cfg.name, personality=self.cfg.personality, extra="")
            # A fresh, boxed-in brain: a stranger's message can only ever lead to a reply in that same chat.
            brain = LocalBrain(self.cfg, box, system, where=self._where) if self.local else ClaudeBrain(self.cfg, box, system, client=self._claude_client)
            text = "\n".join(f"{m['time']} {m['from']}: {m['text']}" for m in chat["messages"][-30:])
            try:
                answer = brain.run(self._stamp(prompts.TELEGRAM_EVENT.format(
                    chat_id=chat_id, chat=json.dumps(chat["chat"], ensure_ascii=False), messages=quote_untrusted("telegram", text),
                    about=self.cfg.telegram_about or "nothing in particular", task=prompts.REPLY_TASK if reply else prompts.NOTIFY_TASK)))
            except BrainError as err:
                answer = f"New message from {chat['chat']}, but I couldn't handle it: {err}"
            if answer.strip(" .") != "NOTHING":
                self._say(answer)

    def schedules_due(self, now: datetime | None = None) -> None:
        now = now or datetime.now()
        for schedule in self.cfg.schedules:
            key, today = f"schedule:{schedule.at}:{schedule.prompt[:80]}", f"{now:%Y-%m-%d}"
            late = (now.hour * 60 + now.minute) - (int(schedule.at[:2]) * 60 + int(schedule.at[3:]))
            # Up to an hour late still counts (the computer was asleep); later than that, skip the day.
            if DAYS[now.weekday()] in schedule.days and 0 <= late < 60 and self.memory.get(key) != today:
                self.memory.set(key, today)
                try:
                    self._say(self.main.run(self._stamp(f"(Scheduled task the owner set up) {schedule.prompt}")))
                except BrainError as err:
                    self._say(f"Your {schedule.at} task failed: {err}")

    def reflect(self) -> None:
        """Between conversations, think over what was said: keep facts, form a view, note what to follow up."""
        if self.local is None or time.monotonic() - self._owner_near < BUSY or time.monotonic() - self._reflected < REFLECT_EVERY:
            return
        talks = self.memory.talks()
        if not talks:
            return
        self._reflected = time.monotonic()
        recent = "\n\n".join(f"Owner: {owner}\n{self.cfg.name}: {jarvis}" for _, _, owner, jarvis in talks[-12:])
        when = datetime.now().astimezone().strftime("%A %Y-%m-%d %H:%M")
        thought = self.local.think(prompts.REFLECT_SYSTEM.format(name=self.cfg.name, now=when), recent, prompts.REFLECT_SHAPE)
        if thought is None:
            return
        for fact in thought.get("learned") or []:
            if isinstance(fact, str) and fact.strip():
                self.memory.save(fact.strip()[:400], private=True)
        if isinstance(thought.get("view"), str) and thought["view"].strip():
            self.memory.think("view", thought["view"].strip()[:300])
        for item in (thought.get("follow_ups") or [])[:5]:
            if isinstance(item, dict) and isinstance(item.get("text"), str) and item["text"].strip():
                hours = item.get("in_hours")
                hours = hours if isinstance(hours, (int, float)) and hours >= 0 else 24
                self.memory.think("plan", item["text"].strip()[:300], due=time.time() + min(hours, 24 * 30) * 3600)
        if isinstance(thought.get("mention"), str) and thought["mention"].strip():
            self.memory.think("thought", thought["mention"].strip()[:300])
        self.memory.thought_about(talks[-1][0])

    def step(self, wait: float = 20) -> None:
        event = self.gate.call("next_event", wait=min(wait, 5) if self._arrived else wait)
        if event:
            self.handle(event)
        self.telegram_ready()
        self.schedules_due()
        self.reflect()

    def forever(self, changed=lambda: False) -> None:
        """Until the settings change (returns) or the gate goes away (raises GateDown)."""
        while not changed():
            try:
                self.step()
            except GateDown:
                raise
            except Exception:  # one bad event must not end the assistant
                traceback.print_exc()
                time.sleep(1)
                try:
                    self._say("Something went wrong inside me on that one. The details are in my log.")
                except RuntimeError:
                    pass
