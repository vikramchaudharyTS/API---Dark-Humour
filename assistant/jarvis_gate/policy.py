"""THE LOCK. What Jarvis may do alone, and what always needs its owner.

This file is the permission code. In a locked install it is owned by root, the AI
runs as a user that cannot write to it, and nothing in the protocol between the AI
and the gate can change it. Config can make a rule stricter, never looser.

Levels
  AUTO   runs without asking. Only for reading, and for writing inside the workspace.
  GRANT  asks. The owner may choose "allow this for a while" (time-limited, countable,
         tied to one chat / app / screen session).
  ASK    asks every single time. No standing permission is possible.
  NEVER  refused, and the owner is not even asked.

Anything not listed here is refused.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum
from types import MappingProxyType

from jarvis_common.schema import obj
from jarvis_common.system import WINDOWS

from . import paths


class Level(IntEnum):
    AUTO = 0
    GRANT = 1
    ASK = 2
    NEVER = 3


@dataclass(frozen=True)
class Rule:
    level: Level
    description: str  # shown to the model
    schema: dict
    group: str | None = None  # a grant for "screen" covers every screen.* action
    scope: str | None = None  # argument a grant is tied to, e.g. one chat_id
    max_grant_minutes: int = 0
    hourly_cap: int = 0  # 0 = no cap; applies even with a grant
    private: bool = False  # reads the owner's private data without asking; hybrid mode keeps it off the cloud
    untrusted: bool = False  # returns text written by strangers
    controls_ui: bool = False  # could be used to press the approve button
    hidden: bool = False  # not offered as an ordinary tool (see screen.*)


@dataclass(frozen=True)
class Decision:
    level: Level
    why: str


STR = {"type": "string", "maxLength": 4000}
SHORT = {"type": "string", "minLength": 1, "maxLength": 200}
PATH = {"type": "string", "minLength": 1, "maxLength": 1000}
CHAT = {"type": "integer"}
BOOL = {"type": "boolean"}
SECONDS = {"type": "number", "minimum": 0, "maximum": 86_400}
XY = {"type": "array", "items": {"type": "integer", "minimum": 0, "maximum": 20_000}, "minItems": 2, "maxItems": 2}
REGION = {**XY, "minItems": 4, "maxItems": 4}
COUNT = {"type": "integer", "minimum": 1, "maximum": 100}
HOLD = {"type": "integer", "minimum": 0, "maximum": 30}
_CLICK = obj([], coordinate=XY, text=SHORT)

A, G, K = Level.AUTO, Level.GRANT, Level.ASK


def _screen(schema: dict) -> Rule:
    return Rule(G, "Screen control", schema, group="screen", max_grant_minutes=30,
                untrusted=True, controls_ui=True, hidden=True)


def _phone(description: str, schema: dict) -> Rule:
    return Rule(G, description, schema, group="phone", max_grant_minutes=30,
                untrusted=True, controls_ui=True)


_SHORT_VIDEO = obj(
    ["file", "title", "description", "privacy", "made_for_kids", "contains_synthetic_media"],
    file=PATH,
    title={"type": "string", "minLength": 1, "maxLength": 100},
    description={"type": "string", "maxLength": 5000},
    tags={"type": "array", "items": SHORT, "maxItems": 30},
    privacy={"type": "string", "enum": ["private", "unlisted", "public"]},
    publish_at={"type": "string", "maxLength": 40,
                "description": "Optional ISO 8601 time with offset. Requires privacy=private; YouTube makes it public then."},
    made_for_kids=BOOL,
    contains_synthetic_media={**BOOL, "description": "True if it shows realistic AI-generated or altered content."},
)

RULES: MappingProxyType[str, Rule] = MappingProxyType({
    # --- Telegram, as the owner -------------------------------------------------
    "telegram.unread": Rule(A, "List chats with unread messages and the latest messages in each.",
                            obj([], limit=COUNT), private=True, untrusted=True),
    "telegram.find_chat": Rule(A, "Find a chat by name or @username. Returns numeric chat ids.",
                               obj(query=SHORT), private=True, untrusted=True),
    "telegram.read": Rule(A, "Read recent messages in one chat, oldest first.",
                          obj(["chat_id"], chat_id=CHAT, limit=COUNT), private=True, untrusted=True),
    "telegram.send": Rule(G, "Send a Telegram message from the owner's account.",
                          obj(chat_id=CHAT, text={"type": "string", "minLength": 1, "maxLength": 4000}),
                          scope="chat_id", max_grant_minutes=60 * 24 * 7, hourly_cap=30, private=True),
    # --- YouTube ----------------------------------------------------------------
    "youtube.channel": Rule(A, "Channel totals: subscribers, views, video count.", obj()),
    "youtube.videos": Rule(A, "Recent videos on the owner's channel with views, likes and comments.",
                           obj([], limit={**COUNT, "maximum": 50})),
    "youtube.analytics": Rule(A, "Per-video analytics (views, watch time, average % viewed, subscribers gained).",
                              obj(["days"], days={"type": "integer", "minimum": 1, "maximum": 365}, limit={**COUNT, "maximum": 50})),
    "youtube.upload": Rule(K, "Upload or schedule one or more videos. The owner approves the whole list at once, so send a full batch in a single call.",
                           obj(videos={"type": "array", "items": _SHORT_VIDEO, "minItems": 1, "maxItems": 50})),
    "youtube.update": Rule(K, "Change title, description or tags of an existing video. Omitted fields stay as they are.",
                           obj(["video_id"], video_id=SHORT, title={"type": "string", "minLength": 1, "maxLength": 100},
                               description={"type": "string", "maxLength": 5000},
                               tags={"type": "array", "items": SHORT, "maxItems": 30})),
    # --- Video editing (reads allowed folders, writes only to the workspace) -----
    "video.probe": Rule(A, "Duration, resolution, frame rate and audio of a media file.", obj(file=PATH)),
    "video.transcribe": Rule(A, "Transcribe speech locally. Returns timestamped lines; also saves word timings used for captions. Slow for long videos.",
                             obj(["file"], file=PATH, language={"type": "string", "maxLength": 10}), untrusted=True),
    "video.improve": Rule(A, "Make an improved copy: even loudness, optional noise reduction, optional removal of silent gaps.",
                          obj(["file"], file=PATH, denoise=BOOL, cut_silence=BOOL)),
    "video.make_shorts": Rule(A, "Cut vertical 1080x1920 Shorts from a video. layout 'blur' keeps the whole frame over a blurred background, 'crop' fills the screen. Captions need video.transcribe first.",
                              obj(["file", "clips"], file=PATH, captions=BOOL,
                                  layout={"type": "string", "enum": ["blur", "crop"]},
                                  clips={"type": "array", "minItems": 1, "maxItems": 60,
                                         "items": obj(start=SECONDS, end=SECONDS, title=SHORT)})),
    # --- Files --------------------------------------------------------------------
    "files.list": Rule(A, "List a folder.", obj(path=PATH), private=True),
    "files.read": Rule(A, "Read a text file.", obj(path=PATH), private=True, untrusted=True),
    "files.image": Rule(A, "Look at an image file, like a screenshot or a photo, so you can see what's in it.", obj(path=PATH), private=True, untrusted=True),
    "files.write": Rule(A, "Write a text file. Automatic inside the workspace, asks elsewhere.",
                        obj(path=PATH, text={"type": "string", "maxLength": 500_000})),
    "files.trash": Rule(K, "Move a file or folder to Jarvis's trash folder. Nothing is deleted for good.", obj(path=PATH)),
    # --- This computer --------------------------------------------------------------
    "computer.open_app": Rule(G, "Open an application by name.", obj(name=SHORT), scope="name", max_grant_minutes=60 * 24),
    "computer.open_url": Rule(K, "Open a web address in the owner's browser.", obj(url={"type": "string", "minLength": 8, "maxLength": 2000})),
    "computer.open_url_in": Rule(K, "Open a web address in a browser the owner names (e.g. Chrome), even when it isn't the default one.",
                                 obj(url={"type": "string", "minLength": 8, "maxLength": 2000}, app=SHORT)),
    "computer.move_window": Rule(G, "Move the active window to another monitor: next, left, right, primary or secondary.",
                                 obj(where={"type": "string", "enum": ["next", "left", "right", "primary", "secondary"]}), max_grant_minutes=60 * 24),
    "mac.run_shortcut": Rule(G, "Run one of the owner's Apple Shortcuts by exact name. Also the way to do things on an iPhone.",
                             obj(["name"], name=SHORT, input=STR), scope="name", max_grant_minutes=60 * 24, controls_ui=True),
    "mac.list_shortcuts": Rule(A, "List the owner's Apple Shortcuts.", obj()),
    "mac.applescript": Rule(K, "Run AppleScript. The owner sees the full script first.",
                            obj(script={"type": "string", "minLength": 1, "maxLength": 3000}), untrusted=True, controls_ui=True),
    "shell.run": Rule(K, f"Run a {'PowerShell' if WINDOWS else 'shell'} command as the owner. The owner sees the full command first. Prefer a specific tool when one exists.",
                      obj(["command"], command={"type": "string", "minLength": 1, "maxLength": 3000},
                          timeout={"type": "integer", "minimum": 1, "maximum": 600}), untrusted=True, controls_ui=True),
    # --- Screen: same names and inputs as Claude's computer toolset ------------------
    "screen.screenshot": _screen(obj()),
    "screen.zoom": _screen(obj(region=REGION)),
    "screen.left_click": _screen(_CLICK),
    "screen.right_click": _screen(_CLICK),
    "screen.middle_click": _screen(_CLICK),
    "screen.double_click": _screen(_CLICK),
    "screen.triple_click": _screen(_CLICK),
    "screen.left_click_drag": _screen(obj(["start_coordinate", "coordinate"], start_coordinate=XY, coordinate=XY, text=SHORT)),
    "screen.left_mouse_down": _screen(obj()),
    "screen.left_mouse_up": _screen(obj()),
    "screen.mouse_move": _screen(obj(coordinate=XY)),
    "screen.cursor_position": _screen(obj()),
    "screen.scroll": _screen(obj(["scroll_direction", "scroll_amount"], coordinate=XY, text=SHORT,
                                 scroll_direction={"type": "string", "enum": ["up", "down", "left", "right"]},
                                 scroll_amount={"type": "integer", "minimum": 0, "maximum": 100})),
    "screen.type": _screen(obj(text=STR)),
    "screen.key": _screen(obj(["text"], text=SHORT, repeat=COUNT)),
    "screen.hold_key": _screen(obj(text=SHORT, duration=HOLD)),
    "screen.wait": _screen(obj(duration=HOLD)),
    # --- Android phone over USB / Wi-Fi debugging ---------------------------------------
    "phone.screenshot": _phone("See the Android phone's screen. Take one before tapping and after each step.", obj()),
    "phone.tap": _phone("Tap the phone at pixel coordinates from the last phone screenshot.", obj(x=XY["items"], y=XY["items"])),
    "phone.swipe": _phone("Swipe on the phone, in screenshot pixels.", obj(x1=XY["items"], y1=XY["items"], x2=XY["items"], y2=XY["items"])),
    "phone.type": _phone("Type text on the phone (plain ASCII only).", obj(text=STR)),
    "phone.key": _phone("Press a phone button.", obj(key={"type": "string", "enum": ["home", "back", "recents", "enter", "power", "volume_up", "volume_down"]})),
    "phone.open_app": _phone("Open an Android app by package name, e.g. com.google.android.youtube.", obj(package=SHORT)),
    # --- Webcam: one still picture of what's in front of the computer -------------------
    "camera.look": Rule(G, "Take one picture through the webcam to see what's in front of it.", obj(),
                        group="camera", max_grant_minutes=30, private=True, untrusted=True),
    # --- Web --------------------------------------------------------------------------
    "web.search": Rule(A, "Search the web. Returns results with the fitting lines from the first pages. news=true for current events.",
                       obj(["query"], query={"type": "string", "minLength": 1, "maxLength": 300}, news=BOOL), untrusted=True),
    "web.weather": Rule(A, "Current weather and a 7-day forecast for a town or city.", obj(place=SHORT)),
    "web.fetch": Rule(A, "Read a web page as text. Pages found through web.search open automatically; other addresses ask the owner.",
                      obj(url={"type": "string", "minLength": 8, "maxLength": 2000}), untrusted=True),
    # --- Talking to the owner --------------------------------------------------------------
    "owner.notify": Rule(A, "Send the owner a short notification.", obj(text=STR), hourly_cap=60),
})


def classify(action: str, args: dict, config, known_urls) -> Decision:
    """Decide how an already-validated request is handled. Pure: no side effects."""
    rule = RULES.get(action)
    if rule is None:
        return Decision(Level.NEVER, "not an action the gate knows")
    level, why = rule.level, ""

    if action in ("telegram.read", "telegram.send") and args["chat_id"] in config.blocked_chats:
        return Decision(Level.NEVER, "this chat is off limits (login codes or the approval bot)")

    for path in paths.paths_in(action, args):
        zone = paths.zone(path, config)
        if zone is paths.Zone.PROTECTED:
            return Decision(Level.NEVER, "that location holds keys or the gate itself")
        if action == "files.trash" and paths.contains_protected(path, config):
            return Decision(Level.NEVER, "that folder contains keys or the gate itself")
        writes = action in ("files.write", "files.trash")
        allowed = zone is paths.Zone.WORKSPACE or (zone is paths.Zone.READABLE and not writes)
        if not allowed:
            level, why = max(level, Level.ASK), "outside the folders Jarvis may use freely"

    if action == "web.fetch" and args["url"] not in known_urls:
        # An address the model made up could carry private data out in the URL itself.
        level, why = Level.ASK, "address did not come from a search result"

    if action in config.always_ask:  # config may only tighten
        level, why = max(level, Level.ASK), "you set this to always ask"
    return Decision(level, why)
