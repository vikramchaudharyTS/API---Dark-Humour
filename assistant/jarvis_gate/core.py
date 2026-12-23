"""The decision engine: takes a request from the AI and runs it, asks the owner, or refuses.

Properties the tests pin down:
  * The gate runs the exact arguments the owner saw. The AI can't swap them afterwards.
  * A request is decided once; a second click can't run it twice.
  * Files are fingerprinted when asked and re-checked before use.
  * Telegram's one-tap approval is refused whenever Jarvis may have been controlling a
    screen, because it could have tapped the button itself. Those need the PIN.
  * Screen control freezes while any approval is waiting.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import threading
import time
import traceback
import unicodedata
from pathlib import Path

from jarvis_common.schema import SchemaError, validate

from . import paths
from .pin import Pin
from .policy import RULES, Decision, Level, classify
from .store import Store, canonical, digest

MAX_PENDING = 25
ASIDE = 180  # seconds that he leaves the screen alone after asking for permission


def _named(group: str) -> str:
    """What a standing permission is called: "live screen view", "phone control"."""
    return f"live {group}" if group.endswith("view") else f"{'PC' if group == 'screen' else group} control"


class Refused(Exception):
    """The gate said no. The message is safe to show to the AI."""


def visible(text: str) -> str:
    """Make hidden characters visible, so text can't look different from what it is
    (for example right-to-left overrides that reverse a file name)."""
    return "".join(
        c if c in "\n\t" or unicodedata.category(c) not in ("Cc", "Cf", "Co", "Cn", "Zl", "Zp") else f"\\u{ord(c):04x}"
        for c in text
    )


def fingerprint(path: Path) -> str:
    with open(path, "rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


class Gate:
    def __init__(self, config, store: Store, handlers: dict, previews: dict | None = None):
        unknown = set(handlers) - set(RULES)
        if unknown:
            raise RuntimeError(f"handlers without a policy rule: {sorted(unknown)}")
        self.config, self.store, self.handlers = config, store, handlers
        self.previews = previews or {}
        self.prepare = {}  # action -> function that settles what exactly is meant, and says why it needs the owner every time ("" if it doesn't)
        self.pin = Pin(store)
        self.on_pending = []  # callables that tell the owner about a new request
        self.on_say = []
        self.on_part = []  # callables that get an answer sentence by sentence, while it is still being written
        self.brain_seen = 0.0  # when the brain last asked for something
        self.turn = 0  # goes up when the owner interrupts; answers that belong to an older turn stop
        self.last_via = ""  # where the owner last talked to Jarvis: dashboard, telegram or voice
        self.eyes = None  # the live view, see eyes.py
        self.locked = lambda: False  # is the PC locked right now? filled in by app.py
        self.talking = lambda: False  # is the owner saying something right now? filled in by the desktop app
        self._results: dict[str, dict] = {}
        self._ui_lock = threading.Lock()
        interrupted = store.query("SELECT id FROM requests WHERE status='running'")
        for row in interrupted:  # we can't know whether it finished, so never retry it
            self._finish(row["id"], "failed", {"error": "the gate restarted while this was running; check whether it happened"})

    # ------------------------------------------------------------------ manifest
    def manifest(self) -> list[dict]:
        return [
            {"action": name, "description": rule.description, "schema": rule.schema, "private": rule.private,
             "untrusted": rule.untrusted, "hidden": rule.hidden, "asks": rule.level > Level.AUTO}
            for name, rule in RULES.items() if name in self.handlers
        ]

    # ------------------------------------------------------------------ requests
    @property
    def paused(self) -> bool:
        return self.store.get("paused") == "1"

    def request(self, action: str, args: dict, reason: str = "", wait: float = 90) -> dict:
        """Entry point for the AI. Returns {status: done|failed|denied|pending|expired, ...}."""
        try:
            return self._request(action, args, reason, wait)
        except (Refused, SchemaError) as err:
            self.store.audit("refused", action=str(action)[:100], why=str(err))
            return {"status": "denied", "error": str(err)}

    def _request(self, action, args, reason, wait) -> dict:
        if self.paused:
            raise Refused("the owner has stopped Jarvis; nothing runs until they resume")
        rule = RULES.get(action) if isinstance(action, str) else None
        if rule is None:
            raise Refused("unknown action")
        if action not in self.handlers:
            raise Refused(f"{action.split('.')[0]} is not switched on in the gate's settings")
        validate(args, rule.schema)
        args = paths.absolutise(action, args, self.config)
        known = {r["url"] for r in self.store.query("SELECT url FROM urls WHERE url=?", args.get("url") or args.get("what", ""))}
        decision = classify(action, args, self.config, known, self.locked())
        if decision.level is Level.NEVER:
            raise Refused(decision.why)
        self._check_rate(action, rule)
        if rule.controls_ui and self._free(decision, action, rule, args) and any(row["created"] > time.time() - ASIDE for row in self.pending()):
            # The owner may be typing the PIN right now: another window must not come to the front and get it.
            raise Refused("the owner is being asked for permission right now, so keep off the screen; wait for their answer")
        if action in self.prepare:
            allowed = self._free(decision, action, rule, args)
            try:
                with self._ui_lock:
                    args, why = self.prepare[action](**args)
            except (ValueError, RuntimeError, OSError) as err:
                # What's on the screen is only for Jarvis once the owner has allowed it.
                return {"status": "failed", "error": str(err)[:9000] if allowed else "the PC is locked, so the owner has to unlock it first" if self.locked() else "look at the screen first", "untrusted": rule.untrusted}
            if why:
                decision = Decision(Level.ASK, why)

        request_id = secrets.token_hex(6)
        if decision.level is Level.AUTO:
            self.store.audit("auto", id=request_id, action=action, args=self._short(args))
            return self._execute(request_id, action, args, record=False)
        if decision.level is Level.GRANT:
            grant = self._grant_for(action, rule, args)
            if grant:
                self.store.run("UPDATE grants SET uses=uses+1 WHERE id=?", grant["id"])
                self.store.audit("granted", id=request_id, action=action, args=self._short(args), grant=grant["id"])
                return self._execute(request_id, action, args, record=False)
        return self._ask(request_id, action, args, str(reason)[:500], decision, wait)

    def _free(self, decision, action, rule, args) -> bool:
        """Nothing has to be asked for this, or it was allowed for a while."""
        return decision.level is Level.AUTO or decision.level is Level.GRANT and self._grant_for(action, rule, args) is not None

    def _check_rate(self, action, rule) -> None:
        if not rule.hourly_cap:
            return
        used = self.store.query("SELECT COUNT(*) n FROM runs WHERE action=? AND ts>?", action, time.time() - 3600)[0]["n"]
        if used >= rule.hourly_cap:
            raise Refused(f"hourly limit reached for {action} ({rule.hourly_cap})")

    def _ask(self, request_id, action, args, reason, decision, wait) -> dict:
        self.expire()
        if len(self.pending()) >= MAX_PENDING:
            raise Refused("too many requests are already waiting for the owner")
        files = {}
        if action == "youtube.upload":
            for path in paths.paths_in(action, args):
                if not path.is_file():
                    raise Refused(f"no such file: {path}")
                files[str(path)] = fingerprint(path)
        now = time.time()
        self.store.insert(
            "requests", id=request_id, created=now, expires=now + self.config.approval_minutes * 60, action=action,
            args=canonical(args), digest=digest([action, args, files]), files=canonical(files), reason=visible(reason),
            preview=self._preview(action, args), why=decision.why, status="pending",
        )
        self.store.audit("asked", id=request_id, action=action, args=self._short(args))
        for tell in self.on_pending:
            threading.Thread(target=tell, args=(self.get(request_id),), daemon=True).start()
        return self.wait(request_id, wait)

    def wait(self, request_id: str, seconds: float) -> dict:
        deadline = time.monotonic() + min(max(float(seconds), 0), 300)
        with self.store.changed:
            while True:
                row = self.get(request_id)
                if row is None:
                    return {"status": "denied", "error": "no such request"}
                if row["status"] not in ("pending", "running"):
                    # Collected here, so the brain doesn't also get it as an event.
                    self.store.run("UPDATE requests SET ai_waits=0 WHERE id=?", request_id)
                    return self._results.pop(request_id, None) or json.loads(row["result"])
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    self.store.run("UPDATE requests SET ai_waits=2 WHERE id=?", request_id)
                    return {"status": "pending", "id": request_id,
                            "note": "Waiting for the owner. You will be told the outcome; don't ask again for the same thing."}
                self.store.changed.wait(min(remaining, 1))

    def get(self, request_id: str) -> dict | None:
        rows = self.store.query("SELECT * FROM requests WHERE id=?", request_id)
        return rows[0] if rows else None

    def pending(self) -> list[dict]:
        return self.store.query("SELECT * FROM requests WHERE status='pending' AND expires>? ORDER BY created", time.time())

    def expire(self) -> None:
        for row in self.store.query("SELECT id FROM requests WHERE status='pending' AND expires<=?", time.time()):
            if self.store.run("UPDATE requests SET status='running' WHERE id=? AND status='pending'", row["id"]):
                self._finish(row["id"], "expired", {"error": "the owner didn't answer in time"})

    # ------------------------------------------------------------------ the owner decides
    def decide(self, request_id: str, approve: bool, via: str, pin: str = "", grant_minutes: int = 0) -> str:
        """Owner side only. Never reachable from the AI's connection. Returns a line for the owner."""
        self.expire()
        row = self.get(request_id)
        if not row or row["status"] != "pending":
            raise Refused("that request is no longer waiting")
        rule = RULES[row["action"]]
        if not approve:
            if self.store.run("UPDATE requests SET status='running' WHERE id=? AND status='pending'", request_id):
                self.store.audit("denied", id=request_id, via=via)
                self._finish(request_id, "denied", {"error": "the owner said no"}, via)
            return "Denied."
        if self.paused:
            raise Refused("Jarvis is stopped. Resume first.")
        if via == "dashboard":
            if not self.pin.check(pin):
                raise Refused("wrong PIN" if not self.pin.locked_for() else f"locked for {self.pin.locked_for()} s after wrong PINs")
        elif via == "telegram":
            if self.ui_could_have_pressed(row["created"]):
                raise Refused("Jarvis has been controlling a screen, so one-tap approval is off for this one. Use the dashboard and your PIN.")
            if grant_minutes:
                raise Refused("standing permissions need the dashboard and your PIN")
        else:
            raise Refused("unknown approval channel")

        args, files = json.loads(row["args"]), json.loads(row["files"])
        if digest([row["action"], args, files]) != row["digest"]:
            self.store.audit("tampered", id=request_id)
            raise Refused("this request was altered after it was made; not running it")
        if grant_minutes:
            if rule.level is not Level.GRANT or row["action"] in self.config.always_ask or row["why"]:
                raise Refused("this kind of action must be approved every time")
            grant_minutes = min(int(grant_minutes), rule.max_grant_minutes)
        if not self.store.run("UPDATE requests SET status='running', via=?, decided=? WHERE id=? AND status='pending'",
                              via, time.time(), request_id):
            raise Refused("that request is no longer waiting")
        self.store.audit("approved", id=request_id, via=via, digest=row["digest"], grant_minutes=grant_minutes)
        if grant_minutes:
            self._add_grant(row["action"], rule, args, grant_minutes)
        threading.Thread(target=self._run_approved, args=(row, args, files), daemon=True).start()
        return "Approved." + (f" Allowed for {grant_minutes} min." if grant_minutes else "")

    def _run_approved(self, row, args, files) -> None:
        for path, expected in files.items():
            try:
                same = fingerprint(Path(path)) == expected
            except OSError:
                same = False
            if not same:
                self.store.audit("file_changed", id=row["id"], path=path)
                self._finish(row["id"], "failed", {"error": f"{path} changed after you were asked, so it was not used"})
                return
        self._execute(row["id"], row["action"], args, record=True)

    # ------------------------------------------------------------------ standing permissions
    def _scope(self, rule, args) -> str:
        return "" if rule.scope is None else str(args[rule.scope])

    def _add_grant(self, action, rule, args, minutes) -> None:
        now, scope = time.time(), self._scope(rule, args)
        label = _named(rule.group) if rule.group else f"{action} → {self._scope_name(action, args, scope)}"
        self.store.insert("grants", target=rule.group or action, scope=scope, label=label, created=now, expires=now + minutes * 60)

    def _scope_name(self, action, args, scope) -> str:
        namer = self.previews.get("telegram.chat_name")
        return f"{namer(args['chat_id'])} ({scope})" if action == "telegram.send" and namer else scope

    def _grant_for(self, action, rule, args) -> dict | None:
        rows = self.store.query("SELECT * FROM grants WHERE target=? AND scope=? AND revoked=0 AND expires>?",
                                rule.group or action, self._scope(rule, args), time.time())
        return rows[0] if rows else None

    def grants(self) -> list[dict]:
        return self.store.query("SELECT * FROM grants WHERE revoked=0 AND expires>? ORDER BY expires", time.time())

    def revoke(self, grant_id: int) -> None:
        self.store.run("UPDATE grants SET revoked=1 WHERE id=?", int(grant_id))
        self.store.audit("revoked", grant=int(grant_id))

    def ui_could_have_pressed(self, since: float) -> bool:
        if float(self.store.get("last_ui", "0")) >= since:
            return True
        if self.store.query("SELECT 1 FROM requests WHERE status='running' AND action IN (%s)"
                            % ",".join(f"'{n}'" for n, r in RULES.items() if r.controls_ui)):
            return True
        pressing = {rule.group or name for name, rule in RULES.items() if rule.controls_ui}
        return any(g["target"] in pressing for g in self.grants())

    def allowed(self, action: str) -> bool:
        """May he do this right now without asking? Only for actions that aren't tied to one target."""
        return not self.paused and action not in self.config.always_ask and (RULES[action].level is Level.AUTO or self._grant_for(action, RULES[action], {}) is not None)

    # ------------------------------------------------------------------ stop / resume
    def stop(self, via: str) -> None:
        """Emergency stop: no PIN needed. Drops every standing permission and waiting request."""
        self.store.set("paused", "1")
        self.store.run("UPDATE grants SET revoked=1")
        self.store.audit("stopped", via=via)
        if self.eyes:
            self.eyes.stop()
        for row in self.pending():
            if self.store.run("UPDATE requests SET status='running' WHERE id=? AND status='pending'", row["id"]):
                self._finish(row["id"], "denied", {"error": "the owner stopped Jarvis"}, via)

    def resume(self, pin: str) -> None:
        if not self.pin.check(pin):
            raise Refused("wrong PIN")
        self.store.set("paused", "0")
        self.store.audit("resumed")

    # ------------------------------------------------------------------ running things
    def _execute(self, request_id, action, args, record) -> dict:
        rule = RULES[action]
        self.store.insert("runs", action=action, scope=self._scope(rule, args), ts=time.time())
        self.store.run("DELETE FROM runs WHERE ts<?", time.time() - 7200)
        try:
            if rule.controls_ui:
                with self._ui_lock:
                    self.store.set("last_ui", str(time.time()))
                    try:
                        output = self.handlers[action](**args)
                    finally:
                        self.store.set("last_ui", str(time.time()))
            else:
                output = self.handlers[action](**args)
            result = {"status": "done", "output": output, "untrusted": rule.untrusted}
        except Exception as err:  # the AI should see a failed tool, not a dead gate
            if not isinstance(err, (Refused, OSError, ValueError, RuntimeError)):
                traceback.print_exc()
            result = {"status": "failed", "error": f"{'' if isinstance(err, (ValueError, RuntimeError)) else type(err).__name__ + ': '}{err}"[:9000], "untrusted": rule.untrusted}
        if self.paused:  # stopped while this was running: withhold what it returned
            result = {"status": "denied", "error": "the owner stopped Jarvis while this was running; it may have finished"}
        if record:
            self._finish(request_id, result["status"], result)
        elif result["status"] != "done":
            self.store.audit("failed", id=request_id, error=result.get("error", ""))
        return result

    def _finish(self, request_id, status, result, via=None) -> None:
        result = {**result, "status": status}
        stored = {k: v for k, v in result.items() if k != "output"} if len(canonical(result)) > 100_000 else result
        with self.store.changed:  # same lock as wait(), so the outcome is delivered exactly once
            row = self.get(request_id)
            self._results[request_id] = result
            self.store.audit("finished", id=request_id, status=status, error=result.get("error", ""))
            self.store.run("UPDATE requests SET status=?, result=?, via=COALESCE(via,?) WHERE id=?",
                           status, canonical(stored), via, request_id)
            if row["ai_waits"] == 2:  # the AI stopped waiting and moved on, so tell it later
                self.store.put_event("request_result", id=request_id, action=row["action"], **stored)
                self._results.pop(request_id, None)

    # ------------------------------------------------------------------ messages
    def owner_said(self, text: str, via: str) -> None:
        self.last_via = via
        self.store.say(text, "you")
        self.store.put_event("owner_message", text=text, via=via, turn=self.turn)

    def tell_brain(self, kind: str) -> None:
        """hello: introduce yourself. warm_up: the owner is about to say something."""
        self.store.put_event(kind, turn=self.turn)

    def interrupt(self) -> None:
        """The owner started talking: whatever Jarvis is saying no longer matters."""
        self.turn += 1

    def part(self, text: str, turn: int) -> bool:
        """One more sentence of an answer. False means: stop, the owner has moved on."""
        if turn != self.turn or self.paused:
            return False
        if text:
            for tell in self.on_part:
                tell(text)
        return True

    def say(self, text: str, kind: str = "reply", spoken: bool = False, turn: int | None = None) -> None:
        """A whole message. spoken: it already went out through part()."""
        self.store.say(text, kind)
        if turn is not None and turn != self.turn:
            return  # you interrupted this one; it's only kept in the conversation
        for tell in self.on_say:
            threading.Thread(target=tell, args=(text, kind, spoken), daemon=True).start()

    def look(self, pictures: bool = True) -> dict | None:
        """What the live view shows. None unless the owner allowed it and it is still on."""
        view = None if self.paused or not self.eyes else self.eyes.state(pictures)
        return view and {**view, "speak_up": self.store.get("initiative", "1") == "1"}

    def wanted(self) -> bool:
        """The owner is talking, or something is waiting: the brain should drop what it does for itself."""
        return self.unread() or self.talking()

    def unread(self) -> bool:
        """Something is waiting for the brain."""
        return bool(self.store.query("SELECT 1 FROM inbox LIMIT 1"))

    def next_event(self, wait: float) -> dict | None:
        deadline = time.monotonic() + min(max(float(wait), 0), 60)
        with self.store.changed:
            while True:
                rows = self.store.query("SELECT * FROM inbox ORDER BY id LIMIT 1")
                if rows and not self.paused:
                    self.store.run("DELETE FROM inbox WHERE id=?", rows[0]["id"])
                    return {"kind": rows[0]["kind"], "ts": rows[0]["ts"], **json.loads(rows[0]["data"])}
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return None
                self.store.changed.wait(min(remaining, 1))

    # ------------------------------------------------------------------ presentation
    def _preview(self, action: str, args: dict) -> str:
        """What the owner reads. Always built by the gate from the real arguments, never by the AI."""
        special = self.previews.get(action)
        if special:
            return visible(special(**args))
        lines = [RULES[action].description if not action.startswith("screen.") else f"Screen: {action.split('.')[1]}"]
        if RULES[action].group:
            lines.append(f"While this is allowed, pictures of your {RULES[action].group} go to the AI model Jarvis uses.")
        lines += [f"{key}: {value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)}" for key, value in args.items()]
        return visible("\n".join(lines))

    @staticmethod
    def _short(args: dict) -> str:
        text = canonical(args)
        return text if len(text) <= 1500 else text[:1500] + f"… ({len(text)} characters)"
