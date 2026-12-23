"""Turns the gate's action list into model tools, and runs the calls."""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from jarvis_common.schema import SchemaError, obj, validate

TEXT = {"type": "string", "minLength": 1, "maxLength": 4000}


@dataclass
class Result:
    text: str
    error: bool = False
    image: dict | None = None


@dataclass
class Tool:
    name: str
    description: str
    schema: dict
    run: object = field(repr=False)


# The screen-control actions, given to the local brain (which can see) with plain descriptions it can act on.
# They share one generic description in the policy, so each gets a clear one here.
SCREEN_TOOLS = {
    "screen.screenshot": "Take a picture of the screen so you can see what's on it. Do this before you click, and again after each step.",
    "screen.left_click": "Left-click, optionally at a coordinate from your latest screenshot.",
    "screen.double_click": "Double-click, optionally at a coordinate from your latest screenshot.",
    "screen.right_click": "Right-click, optionally at a coordinate from your latest screenshot.",
    "screen.left_click_drag": "Drag from one coordinate to another.",
    "screen.mouse_move": "Move the mouse to a coordinate.",
    "screen.scroll": "Scroll up, down, left or right, optionally at a coordinate.",
    "screen.type": "Type text wherever the cursor is.",
    "screen.key": "Press a key or a combination, like 'enter', 'ctrl+t' or 'win+right'.",
    "screen.zoom": "Zoom into a rectangle of the screen to read small text.",
    "screen.wait": "Wait a moment for the screen to change.",
}


def quote_untrusted(source: str, text: str) -> str:
    """Mark text written by strangers. The marker can't be closed from the inside."""
    return f'<untrusted source="{source}">\n{text.replace("</untrusted", "<\\/untrusted")}\n</untrusted>'


def describe_outcome(action: str, outcome: dict) -> Result:
    status = outcome["status"]
    if status == "done":
        output = outcome.get("output", "done")
        if isinstance(output, dict) and ("image" in output or "note" in output):  # note: the gate's own words; text: what the screen says
            text = "\n".join(part for part in (output.get("note", ""), quote_untrusted(action, output["text"]) if output.get("text") else "") if part)
            return Result(text or "OK", image={k: output[k] for k in ("image", "media_type")} if output.get("image") else None)
        text = output if isinstance(output, str) else json.dumps(output, ensure_ascii=False, indent=1)
        return Result(quote_untrusted(action, text) if outcome.get("untrusted") else text)
    if status == "pending":
        return Result(f"Not done yet. {outcome['note']} (request {outcome['id']})", error=True)
    error = outcome.get("error", "")
    return Result(f"{status}: {quote_untrusted(action, error) if outcome.get('untrusted') else error}", error=True)


class Toolbox:
    """The tools one brain may use.

    private: whether this brain may see the owner's private data (always true for the local model).
    only:    optional {action: required arguments}, used to box in automatic Telegram replies.
    """

    def __init__(self, gate, memory, private: bool, only: dict[str, dict] | None = None, delegate=None, include_screen: bool = False):
        self.gate, self.private = gate, private
        self.asked: set[str] = set()  # requests still waiting for the owner
        self.screen = False
        self.tools: dict[str, Tool] = {}
        manifest = gate.call("manifest")
        hands = any(item["action"] == "pc.look" for item in manifest)
        for item in manifest:
            action = item["action"]
            if only is not None and action not in only:
                continue
            if item["hidden"]:  # the screen tools: a toolset of their own for the cloud model
                self.screen = True
                if hands or not (include_screen and action in SCREEN_TOOLS):  # the local model can see, so give it them as plain tools
                    continue
            if item["private"] and not private:
                continue
            schema = item["schema"]
            if item["asks"] and (not action.startswith("pc.") or action == "pc.open"):  # let the model say why; the owner sees it marked as Jarvis's words
                schema = {**schema, "properties": {**schema["properties"], "why": {"type": "string", "maxLength": 300, "description": "One short sentence for the owner: why you want this."}}}
            if action in SCREEN_TOOLS:
                description = SCREEN_TOOLS[action]
            else:
                description = item["description"] + (" The owner must approve this." if item["asks"] and not action.startswith("pc.") else "")
            self._add(action.replace(".", "_"), description, schema, self._runner(action, (only or {}).get(action, {})))
        if only is None:
            self._add("remember", "Save one lasting fact the owner told you or asked you to keep.", obj(fact=TEXT), lambda fact: memory.save(fact, private))
            self._add("recall", "Search saved facts. An empty query lists recent ones.", obj(query={"type": "string", "maxLength": 300}),
                      lambda query: memory.search(query, private))
            self._add("forget", "Delete a saved fact by id.", obj(id={"type": "integer"}), lambda id: memory.forget(id, private))
        if delegate:
            self._add("delegate_private", "Hand a task that needs the owner's private data (Telegram, personal files) to the local model on this computer. "
                      "Give the full task in words. It answers the owner directly and you do not see the answer.", obj(task=TEXT), delegate)

    def _add(self, name, description, schema, run) -> None:
        self.tools[name] = Tool(name, description, schema, run)

    def _runner(self, action: str, fixed: dict):
        def run(why: str = "", **args):
            for key, value in fixed.items():
                if args.get(key) != value:
                    return Result(f"only {key}={value} is allowed here", error=True)
            return self.act(action, args, why)
        return run

    def act(self, action: str, args: dict, why: str = "") -> Result:
        outcome = self.gate.request(action, args, why)
        if outcome["status"] == "pending":
            self.asked.add(outcome["id"])
        return describe_outcome(action, outcome)

    def run(self, name: str, args) -> Result:
        tool = self.tools.get(name)
        if tool is None:
            return Result(f"there is no tool called {name}", error=True)
        try:
            validate(args, tool.schema)
            result = tool.run(**args)
        except SchemaError as err:
            return Result(json.dumps({"INVALID_INPUT": str(err)}), error=True)
        except (RuntimeError, OSError) as err:
            return Result(str(err), error=True)
        return result if isinstance(result, Result) else Result(result if isinstance(result, str) else json.dumps(result, ensure_ascii=False))
