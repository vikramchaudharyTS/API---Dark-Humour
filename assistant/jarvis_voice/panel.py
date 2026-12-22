"""Minimal client for the owner's dashboard API."""

from __future__ import annotations

import json
import urllib.error
import urllib.request


class Panel:
    def __init__(self, base: str = "http://127.0.0.1:8765"):
        self._base, self._cookie, self.since = base, "", 0

    def _call(self, path: str, body: dict | None = None):
        headers = {"Cookie": self._cookie, "Content-Type": "application/json"}
        request = urllib.request.Request(self._base + path, None if body is None else json.dumps(body).encode(), headers)
        try:
            with urllib.request.urlopen(request, timeout=15) as response:
                if cookie := response.headers.get("Set-Cookie"):
                    self._cookie = cookie.split(";")[0]
                return json.load(response)
        except urllib.error.HTTPError as err:
            raise RuntimeError(json.load(err).get("error", str(err))) from None

    def login(self, pin: str) -> None:
        self._call("/api/login", {"pin": pin})
        messages = self._call("/api/state")["messages"]
        self.since = messages[-1]["id"] if messages else 0

    def say(self, text: str) -> None:
        self._call("/api/chat", {"text": text})

    def stop(self) -> None:
        self._call("/api/stop", {})

    def news(self) -> tuple[list[dict], list[dict]]:
        """(new messages, waiting approvals)"""
        state = self._call(f"/api/state?since={self.since}")
        if state["messages"]:
            self.since = state["messages"][-1]["id"]
        return state["messages"], state["pending"]
