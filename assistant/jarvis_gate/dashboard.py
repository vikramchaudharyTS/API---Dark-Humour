"""The owner's control panel at http://127.0.0.1:8765 (this computer only by default)."""

from __future__ import annotations

import hmac
import json
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from jarvis_common.system import WINDOWS

from .core import Gate, Refused
from .policy import RULES, Level

PAGE = Path(__file__).with_name("dashboard.html")
SESSION_HOURS = 12


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = not WINDOWS  # on Windows, "reuse" would let another program take over the port and ask for your PIN


class Dashboard:
    def __init__(self, gate: Gate, problems: list[str]):
        self.gate, self.config, self.problems = gate, gate.config, problems
        self._sessions: dict[str, float] = {}
        self.status: dict[str, str] = {}  # what the desktop app is doing, e.g. listening or downloading
        self.setup_code = ""  # proves that the page choosing the first PIN was opened by the desktop app
        self._key, self._key_until = "", 0.0
        self.session_hours = SESSION_HOURS
        # filled in by the desktop app
        self.live = self.details = self.on_typed = self.control = self.report = None
        self.hosts = {f"127.0.0.1:{self.config.dashboard_port}", f"localhost:{self.config.dashboard_port}", *self.config.dashboard_hosts}

    def start(self) -> ThreadingHTTPServer:
        dashboard = self

        class Handler(_Handler):
            panel = dashboard

        self.server = _Server(("127.0.0.1", self.config.dashboard_port), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True, name="dashboard").start()
        return self.server

    def first_pin(self, code: str, pin: str) -> str:
        if self.gate.pin.is_set() or not self.setup_code or not hmac.compare_digest(code.encode(), self.setup_code.encode()):
            raise Refused("Open Jarvis from its icon near the clock and try again.")
        self.gate.pin.set(pin)
        self.gate.store.audit("pin_set")
        self.setup_code = ""
        return self._session()

    def login(self, pin: str) -> str:
        if not self.gate.pin.check(pin):
            locked = self.gate.pin.locked_for()
            raise Refused(f"Too many wrong PINs. Try again in {locked // 60 + 1} min." if locked else "Wrong PIN.")
        return self._session()

    def _session(self) -> str:
        token, now = secrets.token_urlsafe(32), time.time()
        self._sessions = {t: e for t, e in self._sessions.items() if e > now} | {token: now + self.session_hours * 3600}
        return token

    def new_key(self) -> str:
        """Lets the app's own window in without the PIN: works once, within a minute. Approving still needs the PIN."""
        self._key, self._key_until = secrets.token_urlsafe(24), time.time() + 60
        return self._key

    def enter(self, key: str) -> str:
        expected, self._key = self._key, ""
        if not expected or time.time() > self._key_until or not hmac.compare_digest(key.encode(), expected.encode()):
            raise Refused("Open Jarvis from its icon near the clock and try again.")
        return self._session()

    def signed_in(self, token: str) -> bool:
        return any(hmac.compare_digest(token, known) and expires > time.time() for known, expires in list(self._sessions.items()))

    def state(self, since: int) -> dict:
        gate = self.gate
        gate.expire()
        pending = []
        for row in gate.pending():
            rule = RULES[row["action"]]
            can_grant = rule.level is Level.GRANT and row["action"] not in self.config.always_ask and not row["why"]
            pending.append({k: row[k] for k in ("id", "action", "preview", "reason", "why", "expires")}
                           | {"grant_minutes": rule.max_grant_minutes if can_grant else 0, "grant_group": rule.group or ""})
        return {
            "messages": gate.store.query("SELECT * FROM (SELECT * FROM outbox WHERE id>? ORDER BY id DESC LIMIT 200) ORDER BY id", since),
            "pending": pending, "grants": gate.grants(), "paused": gate.paused, "problems": self.problems,
            "mode": self.config.mode, "status": [text for text in self.status.values() if text], "demo": self.config.demo,
            "audit": gate.store.query("SELECT seq,ts,event,data FROM audit ORDER BY seq DESC LIMIT 60"),
            **(self.details() if self.details else {}),
        }

    def post(self, path: str, body: dict) -> dict:
        gate = self.gate
        if path == "/api/chat":
            text = str(body["text"]).strip()[:20_000]
            if text:
                if not (self.on_typed and self.on_typed(text)):
                    gate.owner_said(text, "dashboard")
            return {"message": ""}
        if path == "/api/decide":
            return {"message": gate.decide(str(body["id"]), body["approve"] is True, "dashboard", str(body.get("pin", "")), int(body.get("grant_minutes", 0)))}
        if path == "/api/revoke":
            gate.revoke(int(body["id"]))
            return {"message": "Permission removed."}
        if path == "/api/stop":
            gate.stop("dashboard")
            return {"message": "Stopped."}
        if path == "/api/resume":
            gate.resume(str(body.get("pin", "")))
            return {"message": "Running again."}
        if path == "/api/talk" and self.control:
            self.control(str(body["do"]), body)
            return {"message": ""}
        raise KeyError(path)


class _Handler(BaseHTTPRequestHandler):
    panel: Dashboard
    protocol_version = "HTTP/1.1"

    def log_message(self, *args) -> None:
        pass

    def _reply(self, status: int, body: dict | bytes, cookie: str = "", kind: str = "text/html; charset=utf-8") -> None:
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", kind if isinstance(body, bytes) else "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; img-src 'self'; form-action 'none'; base-uri 'none'; frame-ancestors 'none'")
        if cookie:
            self.send_header("Set-Cookie", f"jarvis={cookie}; HttpOnly; SameSite=Strict; Path=/; Max-Age={self.panel.session_hours * 3600}")
        self.end_headers()
        self.wfile.write(data)

    def _allowed(self) -> bool:
        """Blocks other websites and DNS tricks from talking to the panel through the browser."""
        host, origin = self.headers.get("Host", ""), self.headers.get("Origin")
        if host not in self.panel.hosts or (origin and urlsplit(origin).netloc != host):
            self._reply(403, {"error": "not allowed from here"})
            return False
        return True

    def _token(self) -> str:
        for part in self.headers.get("Cookie", "").split(";"):
            name, _, value = part.strip().partition("=")
            if name == "jarvis":
                return value
        return ""

    def do_GET(self) -> None:
        if not self._allowed():
            return
        url = urlsplit(self.path)
        if url.path == "/":
            return self._reply(200, PAGE.read_bytes())
        if url.path not in ("/api/state", "/api/live", "/api/eyes.jpg"):
            return self._reply(404, {"error": "not found"})
        if not self.panel.signed_in(self._token()):
            return self._reply(401, {"error": "sign in", "setup": not self.panel.gate.pin.is_set()})
        if url.path == "/api/live":
            return self._live()
        if url.path == "/api/eyes.jpg":
            picture = self.panel.gate.eyes and self.panel.gate.eyes.preview()
            return self._reply(200, picture, kind="image/jpeg") if picture else self._reply(404, {"error": "not watching"})
        since = parse_qs(url.query).get("since", ["0"])[0]
        self._reply(200, self.panel.state(int(since) if since.isdigit() else 0))

    def _live(self) -> None:
        """What is happening, as it happens: state, loudness and words. Sends only what changed."""
        self.close_connection = True
        if not self.panel.live:
            return self._reply(404, {"error": "no voice here"})
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        last, sent = {}, 0.0
        try:
            while self.panel.signed_in(self._token()):
                now = self.panel.live()
                change = {key: value for key, value in now.items() if last.get(key) != value}
                if change or time.monotonic() - sent > 10:
                    self.wfile.write(f"data: {json.dumps(change)}\n\n".encode())
                    self.wfile.flush()
                    last, sent = now, time.monotonic()
                time.sleep(0.04)
        except OSError:  # the window was closed
            pass

    def do_POST(self) -> None:
        self.close_connection = True
        if not self._allowed():
            return
        if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
            return self._reply(415, {"error": "JSON only"})
        try:
            length = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(length)) if 0 < length < 200_000 else {}
            if not isinstance(body, dict):
                raise ValueError("expected an object")
            if self.path == "/api/login":
                return self._reply(200, {"message": "ok"}, self.panel.login(str(body.get("pin", ""))))
            if self.path == "/api/enter":
                return self._reply(200, {"message": "ok"}, self.panel.enter(str(body.get("key", ""))))
            if self.path == "/api/setup":
                return self._reply(200, {"message": "ok"}, self.panel.first_pin(str(body.get("code", "")), str(body.get("pin", ""))))
            if not self.panel.signed_in(self._token()):
                return self._reply(401, {"error": "sign in"})
            if self.path == "/api/report":  # for the owner to copy when something doesn't work
                return self._reply(200, {"report": self.panel.report() if self.panel.report else "Nothing to report."})
            self._reply(200, self.panel.post(self.path, body))
        except Refused as err:
            self._reply(409, {"error": str(err)})
        except (KeyError, ValueError, TypeError) as err:
            self._reply(400, {"error": f"bad request: {err}"})
