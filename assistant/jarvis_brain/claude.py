"""The cloud brain: Claude through the official SDK, with a hand-written tool loop."""

from __future__ import annotations

from dataclasses import dataclass

import anthropic

from .sentences import Sentences

MAX_STEPS = 150
BETAS = ["server-side-fallback-2026-07-01", "compact-2026-01-12"]


@dataclass
class View:
    """What Jarvis sees while the owner talks: a few words about it, and pictures from old to new."""
    text: str
    pictures: list[dict]


class BrainError(RuntimeError):
    """Something the owner should be told in plain words."""


class ClaudeBrain:
    def __init__(self, config, toolbox, system: str, activity=lambda text: None, client=None):
        self._cfg, self.toolbox, self._system, self._activity = config, toolbox, system, activity
        self._client = client or anthropic.Anthropic()
        # The list must stay byte-identical for the whole conversation (prompt cache, thinking blocks).
        self._tools = [
            {"name": t.name, "description": t.description, "input_schema": t.schema, "eager_input_streaming": True}
            for t in toolbox.tools.values()
        ] + [{"type": "web_search_20260318", "name": "web_search", "max_uses": 10}, {"type": "web_fetch_20260318", "name": "web_fetch", "max_uses": 10}]
        if toolbox.screen:
            self._tools.append({"type": "computer_toolset_20260801"})
        self.reset()

    def reset(self) -> None:
        self._messages: list[dict] = []
        self._container = None

    def _send(self, tell=None):
        extra = {"container": self._container} if self._container else {}
        for attempt in range(3):
            try:
                with self._client.beta.messages.stream(
                    model=self._cfg.cloud_model, max_tokens=64000, system=self._system, tools=self._tools, messages=self._messages,
                    thinking={"type": "adaptive"}, output_config={"effort": self._cfg.cloud_effort}, cache_control={"type": "ephemeral"},
                    context_management={"edits": [{"type": "compact_20260112"}]}, fallbacks="default", betas=BETAS, **extra,
                ) as stream:
                    if tell:
                        sentences = Sentences()
                        for text in stream.text_stream:
                            for sentence in sentences.add(text):
                                tell(sentence)
                        for sentence in sentences.rest():
                            tell(sentence)
                    return stream.get_final_message()
            except anthropic.APIError:
                raise
            except ValueError:  # the model produced tool input that isn't JSON; ask again
                if attempt == 2:
                    raise BrainError("Claude kept sending a broken tool call. Try rephrasing.") from None

    def _ask(self, tell=None):
        try:
            return self._send(tell)
        except anthropic.AuthenticationError:
            raise BrainError("Claude rejected the API key. Check ANTHROPIC_API_KEY.") from None
        except anthropic.RateLimitError:
            raise BrainError("Claude's rate limit is reached. Try again in a minute.") from None
        except anthropic.APIStatusError as err:
            raise BrainError(f"Claude returned an error ({err.status_code}): {err.message}") from None
        except anthropic.APIConnectionError:
            raise BrainError("I can't reach Claude. Is the internet working?") from None

    def warm_up(self) -> None:
        pass

    def run(self, text: str, tell=None, on_tool=lambda name: None, view: View | None = None) -> str:
        """One owner turn. History only ever grows, which preserved thinking requires."""
        start, acted = len(self._messages), False
        self._messages.append({"role": "user", "content": text if view is None else [
            {"type": "text", "text": view.text},
            *({"type": "image", "source": {"type": "base64", "media_type": p["media_type"], "data": p["image"]}} for p in view.pictures), {"type": "text", "text": text}]})
        for _ in range(MAX_STEPS):
            response = self._ask(tell)
            if getattr(response, "container", None):
                self._container = response.container.id
            if response.stop_reason == "refusal":
                if not acted:  # nothing happened yet, so drop the turn instead of being refused again next time
                    del self._messages[start:]
                return "Claude declined that one."
            if response.stop_reason in ("max_tokens", "schema_enforcement_failed", "model_context_window_exceeded"):
                raise BrainError("The answer was cut off, so I stopped before acting on it. Try a smaller step, or /new.")
            self._messages.append({"role": "assistant", "content": response.content})
            if response.stop_reason == "tool_use":
                if tell and not tell(""):  # the owner has moved on, but every tool call needs an answer
                    self._messages.append({"role": "user", "content": [
                        {"type": "tool_result", "tool_use_id": b.id, "content": "Not executed: the owner interrupted.", "is_error": True,
                         **({"toolset_name": b.toolset_name} if getattr(b, "toolset_name", None) else {})} for b in response.content if b.type == "tool_use"]})
                    return "\n".join(b.text for b in response.content if b.type == "text").strip()
                on_tool(next(b.name for b in response.content if b.type == "tool_use"))
                self._messages.append({"role": "user", "content": self._run_tools(response.content)})
                acted = True
            elif response.stop_reason != "pause_turn":
                return "\n".join(b.text for b in response.content if b.type == "text").strip()
        raise BrainError(f"I stopped after {MAX_STEPS} steps without finishing.")

    def _run_tools(self, content) -> list[dict]:
        results, screen_failed = [], False
        for block in content:
            if block.type != "tool_use":
                continue
            answer = {"type": "tool_result", "tool_use_id": block.id}
            toolset = getattr(block, "toolset_name", None)
            if toolset:
                answer["toolset_name"] = toolset
                if screen_failed:  # later clicks assumed this one worked
                    results.append({**answer, "content": "Not executed: an earlier computer action in this turn failed.", "is_error": True})
                    continue
                self._activity(f"Screen: {block.name}")
                result = self.toolbox.act(f"screen.{block.name}", block.input)
                screen_failed = result.error
            else:
                self._activity(f"Using {block.name.replace('_', ' ')}")
                result = self.toolbox.run(block.name, block.input)
            parts = [{"type": "text", "text": result.text or "OK"}]
            if result.image:
                parts.append({"type": "image", "source": {"type": "base64", "media_type": result.image["media_type"], "data": result.image["image"]}})
            results.append({**answer, "content": parts, **({"is_error": True} if result.error else {})})
        return results
