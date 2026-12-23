"""The local brain: any tool-capable model served by Ollama on this computer. Nothing leaves it."""

from __future__ import annotations

import json
import urllib.error
import urllib.request

from .claude import MAX_STEPS, BrainError
from .sentences import Sentences

KEEP = "15m"  # how long the model stays on the graphics card after the last use


class LocalBrain:
    def __init__(self, config, toolbox, system: str, activity=lambda text: None):
        self._cfg, self.toolbox, self._system, self._activity = config, toolbox, system, activity
        self._tools = [{"type": "function", "function": {"name": t.name, "description": t.description, "parameters": t.schema}} for t in toolbox.tools.values()]
        self._longest = config.local_context * 3 // 6  # characters of one tool result, or a single web page fills the model's memory
        self.reset()

    def reset(self) -> None:
        self._messages: list[dict] = []

    def _open(self, stream: bool, **options):
        body = {"model": self._cfg.local_model, "stream": stream, "think": self._cfg.local_thinking, "tools": self._tools, "keep_alive": KEEP,
                "options": {"num_ctx": self._cfg.local_context, **options}, "messages": [{"role": "system", "content": self._system}, *self._messages]}
        request = urllib.request.Request(self._cfg.local_url.rstrip("/") + "/api/chat", json.dumps(body).encode(), {"Content-Type": "application/json"})
        return urllib.request.urlopen(request, timeout=1800)

    def _ask(self, tell) -> tuple[dict, bool]:
        """The model's next message, and whether it got to finish it. tell(sentence) may return False to stop."""
        self._trim()
        text, calls, sentences = "", [], Sentences()
        try:
            with self._open(stream=tell is not None) as response:
                for line in response:
                    if not line.strip():
                        continue
                    news = json.loads(line)
                    if "error" in news:
                        raise BrainError(f"The local model said: {news['error']}"[:300])
                    message = news.get("message", {})
                    text += message.get("content") or ""
                    calls += message.get("tool_calls") or []
                    if tell and not all([tell(s) for s in sentences.add(message.get("content") or "")]):
                        return {"role": "assistant", "content": text}, False
        except urllib.error.HTTPError as err:
            raise BrainError(f"The local model said: {err.read()[:300].decode(errors='replace')}") from None
        except OSError:
            raise BrainError("My brain isn't running yet. If you just installed me, it's still downloading; my window shows how far it is.") from None
        done = all([tell(s) for s in sentences.rest()]) if tell else True
        return {"role": "assistant", "content": text, **({"tool_calls": calls} if calls else {})}, done

    def _trim(self) -> None:
        """Forget the oldest whole exchanges when the model's window fills up (about 3 characters per token)."""
        budget = self._cfg.local_context * 3 * 3 // 4 - len(json.dumps(self._tools))
        size = lambda: sum(len(m.get("content") or "") for m in self._messages)
        while size() > budget:
            later = [i for i, m in enumerate(self._messages) if m["role"] == "user" and i > 0]
            if not later:
                break
            del self._messages[:later[0]]

    def warm_up(self) -> None:
        """Load the model and let it read its instructions, so the first answer doesn't have to wait for that."""
        try:
            self._open(stream=False, num_predict=1).read()
        except OSError:
            pass

    def run(self, text: str, tell=None, on_tool=lambda name: None) -> str:
        """One owner turn. With tell, the answer also goes out sentence by sentence while it is written."""
        start, acted = len(self._messages), False
        self._messages.append({"role": "user", "content": text})
        for _ in range(MAX_STEPS):
            if tell and not tell(""):  # the owner said something else before anything was answered
                if not acted:
                    del self._messages[start:]
                return ""
            message, finished = self._ask(tell)
            self._messages.append(message)
            if not finished:
                message["content"] += " (the owner interrupted here)"
                return message["content"]
            calls = message.get("tool_calls") or []
            if not calls:
                return message["content"].strip()
            for call in calls:
                name, args = call["function"]["name"], call["function"].get("arguments") or {}
                self._activity(f"Using {name.replace('_', ' ')} (local)")
                on_tool(name)
                result = self.toolbox.run(name, json.loads(args) if isinstance(args, str) else args)
                acted, shown = True, result.text or "OK"
                if len(shown) > self._longest:
                    end = "\n</untrusted>" if shown.endswith("</untrusted>") else ""  # the marker must stay closed
                    shown = shown[:self._longest] + f"\n… cut here, {len(shown):,} characters in total" + end
                answer = {"role": "tool", "tool_name": name, "content": ("ERROR " if result.error else "") + shown}
                if result.image:
                    answer["images"] = [result.image["image"]]
                self._messages.append(answer)
        raise BrainError(f"I stopped after {MAX_STEPS} steps without finishing.")
