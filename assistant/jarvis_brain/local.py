"""The local brain: any tool-capable model served by Ollama on this computer. Nothing leaves it."""

from __future__ import annotations

import json
import urllib.error
import urllib.request

from .claude import MAX_STEPS, BrainError


class LocalBrain:
    def __init__(self, config, toolbox, system: str, activity=lambda text: None):
        self._cfg, self.toolbox, self._system, self._activity = config, toolbox, system, activity
        self._tools = [{"type": "function", "function": {"name": t.name, "description": t.description, "parameters": t.schema}} for t in toolbox.tools.values()]
        self.reset()

    def reset(self) -> None:
        self._messages: list[dict] = []

    def _ask(self) -> dict:
        self._trim()
        body = {"model": self._cfg.local_model, "stream": False, "think": self._cfg.local_thinking, "tools": self._tools, "options": {"num_ctx": self._cfg.local_context},
                "messages": [{"role": "system", "content": self._system}, *self._messages]}
        request = urllib.request.Request(self._cfg.local_url.rstrip("/") + "/api/chat", json.dumps(body).encode(), {"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=1800) as response:
                return json.load(response)["message"]
        except urllib.error.HTTPError as err:
            raise BrainError(f"The local model said: {err.read()[:300].decode(errors='replace')}") from None
        except OSError:
            raise BrainError(f"I can't reach the local model at {self._cfg.local_url}. Is Ollama running, with {self._cfg.local_model} downloaded?") from None

    def _trim(self) -> None:
        """Forget the oldest whole exchanges when the model's window fills up (about 3 characters per token)."""
        budget = self._cfg.local_context * 3 * 3 // 4 - len(json.dumps(self._tools))
        size = lambda: sum(len(m.get("content") or "") for m in self._messages)
        while size() > budget:
            later = [i for i, m in enumerate(self._messages) if m["role"] == "user" and i > 0]
            if not later:
                break
            del self._messages[:later[0]]

    def run(self, text: str) -> str:
        self._messages.append({"role": "user", "content": text})
        for _ in range(MAX_STEPS):
            message = self._ask()
            self._messages.append(message)
            calls = message.get("tool_calls") or []
            if not calls:
                return (message.get("content") or "").strip()
            for call in calls:
                name, args = call["function"]["name"], call["function"].get("arguments") or {}
                self._activity(f"Using {name.replace('_', ' ')} (local)")
                result = self.toolbox.run(name, json.loads(args) if isinstance(args, str) else args)
                answer = {"role": "tool", "tool_name": name, "content": ("ERROR " if result.error else "") + (result.text or "OK")}
                if result.image:
                    answer["images"] = [result.image["image"]]
                self._messages.append(answer)
        raise BrainError(f"I stopped after {MAX_STEPS} steps without finishing.")
