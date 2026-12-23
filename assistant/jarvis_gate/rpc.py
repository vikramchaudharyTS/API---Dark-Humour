"""The only door between the AI and the gate.

It offers exactly: list the tools, request an action, look up a request, receive events,
see through the live view while the owner has it on, and talk to the owner. There is no method to approve, change policy, or read settings,
and unknown methods are refused.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import socketserver
import threading
import time
from pathlib import Path

from jarvis_common.system import WINDOWS
from jarvis_common.transport import is_tcp, peer_uid, read_line, tcp_parts, write_line

from .core import Gate


class _Handler(socketserver.StreamRequestHandler):
    def handle(self) -> None:
        server: "Rpc" = self.server.owner
        try:
            if not server.trusted(self):
                return
            while (message := read_line(self.rfile)) is not None:
                write_line(self.wfile, server.answer(message))
        except (ValueError, OSError, RecursionError) as err:
            if not isinstance(err, OSError):
                write_line(self.wfile, {"error": f"bad message: {err}"[:300]})


class Rpc:
    def __init__(self, gate: Gate):
        self.gate, self.config = gate, gate.config
        self._methods = {
            "manifest": lambda: gate.manifest(),
            "request": lambda action, args, reason="", wait=90: gate.request(action, args, reason, wait),
            "wait": lambda id, seconds=60: gate.wait(str(id), seconds),
            "next_event": lambda wait=25: gate.next_event(wait),
            "say": lambda text, spoken=False, turn=None: gate.say(str(text)[:50_000], "reply", spoken is True, turn),
            "part": lambda text, turn: gate.part(str(text)[:5_000], turn),
            "activity": lambda text: gate.say(str(text)[:300], "activity"),
            "announce": lambda text: gate.say(str(text)[:5_000], "notification"),  # Jarvis speaking up on his own
            "look": lambda pictures=True: gate.look(pictures is True),
            "wanted": lambda: gate.wanted(),
        }

    def trusted(self, handler) -> bool:
        if is_tcp(self.config.socket):
            token = (read_line(handler.rfile) or {}).get("token", "")
            if self.config.mode == "locked":
                known, token = self.config.key_hash_file, hashlib.sha256(str(token).encode()).hexdigest()
            else:
                known = self.config.token_file
            right = hmac.compare_digest(str(token).encode(), known.read_text(encoding="utf-8").strip().encode())
            if not right:
                self.gate.store.audit("connection_refused")
            return right
        uid = peer_uid(handler.connection)
        allowed = self.config.agent_uid if self.config.mode == "locked" else os.getuid()
        if uid != allowed:
            self.gate.store.audit("connection_refused", uid=uid)
        return uid == allowed

    def answer(self, message: dict) -> dict:
        method, params = self._methods.get(message.get("method")), message.get("params", {})
        if method is None or not isinstance(params, dict):
            return {"error": "unknown method"}
        self.gate.brain_seen = time.monotonic()
        try:
            return {"result": method(**params)}
        except TypeError as err:
            return {"error": f"bad parameters: {err}"}

    def start(self) -> None:
        if is_tcp(self.config.socket):
            if self.config.mode != "locked":
                self.config.token_file.touch(mode=0o600)
                self.config.token_file.write_text(secrets.token_hex(32), encoding="utf-8")
            base, address = socketserver.ThreadingTCPServer, tcp_parts(self.config.socket)
        else:
            path = Path(self.config.socket).expanduser()
            path.parent.mkdir(parents=True, exist_ok=True)
            path.unlink(missing_ok=True)
            base, address = socketserver.ThreadingUnixStreamServer, str(path)

        class Server(base):
            daemon_threads, allow_reuse_address, owner = True, not WINDOWS, self  # on Windows, "reuse" lets others take the port

        self._server = Server(address, _Handler)
        if not is_tcp(self.config.socket):
            # Any user may knock; the kernel-reported user id decides who gets in.
            os.chmod(address, 0o666 if self.config.mode == "locked" else 0o600)
        threading.Thread(target=self._server.serve_forever, daemon=True, name="rpc").start()

    def stop(self) -> None:
        self._server.shutdown()
        self._server.server_close()
