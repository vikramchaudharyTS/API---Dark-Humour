"""THE LOCK. What Jarvis may do alone, and what always needs its owner.

This file is the permission code. In a locked install it is owned by root, the AI
runs as a user that cannot write to it, and nothing in the protocol between the AI
and the gate can change it. Config can make a rule stricter, never looser.

Levels
  AUTO   runs without asking: looking, reading, opening, clicking, typing, and writing inside the workspace.
  GRANT  asks. The owner may choose "allow this for a while" (time-limited, countable,
         tied to one chat / app / screen session).
  ASK    asks every single time. No standing permission is possible.
  NEVER  refused, and the owner is not even asked.

The owner decided on 2026-12-23 that he should only be asked about what is important, like deleting or editing, and that
Jarvis handles the rest. So using the PC is AUTO, and the steps that matter (paying, sending, deleting, changing a file,
installing, commands, security settings) are picked out by name in connectors/hands.py and ask every single time.

Anything not listed here is refused.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import IntEnum
from types import MappingProxyType
from urllib.parse import unquote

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
    return Rule(G, "Screen control", schema, group="screen", max_grant_minutes=60 * 8,
                untrusted=True, controls_ui=True, hidden=True)


def _pc(description: str, schema: dict) -> Rule:
    """He just does it. What matters (paying, sending, deleting, changing files, commands) asks every time: see Hands.prepare_*."""
    return Rule(A, description, schema, private=True, untrusted=True, controls_ui=True)


def _phone(description: str, schema: dict) -> Rule:
    """On a phone he only knows the place he taps, not what is there. So one permission, for a while."""
    return Rule(G, description, schema, group="phone", max_grant_minutes=60 * 8,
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
    "files.list": Rule(A, "List a folder, the newest first, with when each file last changed. The owner's folders are ~/Downloads, ~/Desktop, ~/Documents, ~/Pictures and ~/Videos.", obj(path=PATH), private=True),
    "files.read": Rule(A, "Read a file: text, PDF, Word, Excel, PowerPoint, or a picture.", obj(path=PATH), private=True, untrusted=True),
    "files.image": Rule(A, "Look at an image file, like a screenshot or a photo, so you can see what's in it.", obj(path=PATH), private=True, untrusted=True),
    "files.write": Rule(A, "Write a text file. Changing a file the owner already has asks them first; a new one doesn't.",
                        obj(path=PATH, text={"type": "string", "maxLength": 500_000})),
    "files.trash": Rule(K, "Move files or folders to Jarvis's trash folder, all in one call. Nothing is deleted for good. A path may be a pattern like ~/Downloads/*.tmp.",
                        obj(paths={"type": "array", "minItems": 1, "maxItems": 300, "items": PATH})),
    "files.move": Rule(K, "Move or rename files and folders, to tidy up. Put everything in one call: the owner approves the whole list at once. from may be a pattern like ~/Downloads/*.pdf, and to a folder like ~/Downloads/PDFs/. New folders are made as needed, and nothing is overwritten.",
                       obj(moves={"type": "array", "minItems": 1, "maxItems": 300, "items": obj(**{"from": PATH, "to": PATH})})),
    # --- This computer --------------------------------------------------------------
    "computer.status": Rule(A, "How this PC is doing: memory, disk space, and which programs use the most memory.", obj(), private=True),
    "computer.open_app": Rule(A, "Open an application by name.", obj(name=SHORT)),
    "computer.open_url": Rule(A, "Open a web address in the owner's browser.", obj(url={"type": "string", "minLength": 8, "maxLength": 2000})),
    "computer.open_url_in": Rule(A, "Open a web address in a browser the owner names (e.g. Chrome), even when it isn't the default one.",
                                 obj(url={"type": "string", "minLength": 8, "maxLength": 2000}, app=SHORT)),
    "computer.move_window": Rule(A, "Move the active window to another monitor: next, left, right, primary or secondary.",
                                 obj(where={"type": "string", "enum": ["next", "left", "right", "primary", "secondary"]})),
    "mac.run_shortcut": Rule(G, "Run one of the owner's Apple Shortcuts by exact name. Also the way to do things on an iPhone.",
                             obj(["name"], name=SHORT, input=STR), scope="name", max_grant_minutes=60 * 24, controls_ui=True),
    "mac.list_shortcuts": Rule(A, "List the owner's Apple Shortcuts.", obj()),
    "mac.applescript": Rule(K, "Run AppleScript. The owner sees the full script first.",
                            obj(script={"type": "string", "minLength": 1, "maxLength": 3000}), untrusted=True, controls_ui=True),
    "shell.run": Rule(K, f"Run a {'PowerShell' if WINDOWS else 'shell'} command as the owner. The owner sees the full command first, unless it only looks something up, like Get-Process | Sort-Object CPU. Prefer a specific tool when one exists.",
                      obj(["command"], command={"type": "string", "minLength": 1, "maxLength": 3000},
                          timeout={"type": "integer", "minimum": 1, "maximum": 600}), untrusted=True, controls_ui=True),
    # --- Hands: the owner's PC the way the owner uses it, see connectors/hands.py ---------------
    "pc.open": _pc("Open an app, or a website (give its address). Also a page of Windows Settings, like bluetooth settings. Name a browser if the owner did. If it's already open in a tab, you go to that tab. Then see what's there; the owner is usually signed in already.",
                   obj(["what"], what={"type": "string", "minLength": 1, "maxLength": 2000}, browser={"type": "string", "enum": ["chrome", "edge", "firefox", "brave", "opera", "vivaldi"]})),
    "pc.look": _pc("See what's on the screen right now: the buttons, links, fields and words in the window in front, and a picture. window: another open window, by its title. find: only list what says this.",
                   obj([], window=SHORT, find=SHORT)),
    "pc.click": _pc("Click something on the screen, in any app or page. target: its number or its words from the last look, or a place in the last picture like 500,120 (across and down, each 0 to 1000).",
                    obj(["target"], target=SHORT, how={"type": "string", "enum": ["left", "right", "double"]}, what={**SHORT, "description": "For a place: what is there."})),
    "pc.type": _pc("Type text. into: the field to click first, by number or words. enter: press enter afterwards.", obj(["text"], text=STR, into=SHORT, enter=BOOL)),
    "pc.key": _pc("Press a key or a combination, like enter, f5, space, ctrl+t, alt+left or win+d. Also volumeup and volumedown (2% each), mute, playpause, nexttrack.", obj(["keys"], keys={**SHORT, "maxLength": 40}, times={**COUNT, "maximum": 30})),
    "pc.scroll": _pc("Scroll to see more. over: something in the part that should scroll.",
                     obj([], direction={"type": "string", "enum": ["down", "up", "left", "right"]}, pages={**COUNT, "maximum": 10}, over=SHORT)),
    "pc.drag": _pc("Drag one thing onto another; both like target in pc_click.", obj(start=SHORT, end=SHORT)),
    "pc.window": _pc("Bring an open window to the front, close it, or move it to another screen. In a browser, close only closes that tab; the title chrome closes all of it. title: leave it out for the one in front.",
                     obj([], title=SHORT, do={"type": "string", "enum": ["front", "close", "minimize", "maximize", "main screen", "second screen"]})),
    "pc.folder": _pc("Show a folder in File Explorer and list it exactly in the order the owner sees it, with dates and what they selected. path: leave it out for the folder that is open now, or a name like Downloads. "
                     "sort: only to sort it for them.", obj([], path=PATH, sort={"type": "string", "enum": ["newest", "oldest", "name", "largest", "smallest", "type"]})),
    "pc.file": _pc("Open a file on the owner's screen, in the app it usually opens in, and see what's in it: a document, picture, PDF, song or video. path: as files_list or pc_folder gives it.", obj(path=PATH)),
    "pc.wait": _pc("Wait while something loads, then look again.", obj([], seconds={"type": "integer", "minimum": 1, "maximum": 30})),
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
    "phone.screenshot": Rule(A, "See the Android phone's screen. Take one before tapping and after each step.", obj(), private=True, untrusted=True),
    "phone.tap": _phone("Tap the phone at pixel coordinates from the last phone screenshot.", obj(x=XY["items"], y=XY["items"])),
    "phone.swipe": _phone("Swipe on the phone, in screenshot pixels.", obj(x1=XY["items"], y1=XY["items"], x2=XY["items"], y2=XY["items"])),
    "phone.type": _phone("Type text on the phone (plain ASCII only).", obj(text=STR)),
    "phone.key": _phone("Press a phone button.", obj(key={"type": "string", "enum": ["home", "back", "recents", "enter", "power", "volume_up", "volume_down"]})),
    "phone.open_app": Rule(A, "Open an Android app by package name, e.g. com.google.android.youtube.", obj(package=SHORT), untrusted=True, controls_ui=True),
    # --- Eyes: a live view that stays on. Looking only; the mouse and keyboard are screen.* ---
    "eyes.screen": Rule(A, "Watch the owner's screen live. Use it whenever they want you to look at, follow, check or learn from anything on a screen. "
                           "It stays on: from then on you see that screen with everything they say. which: primary is the main screen, secondary is the other one.",
                        obj(which={"type": "string", "enum": ["primary", "secondary"]}), private=True, untrusted=True),
    "eyes.camera": Rule(A, "Watch through the webcam live. Use it whenever the owner wants you to see them, their outfit, or something they hold up. "
                           "It stays on: from then on you see them with everything they say.",
                        obj(), private=True, untrusted=True),
    "eyes.stop": Rule(A, "Stop watching the screen or webcam.", obj()),
    # --- Web --------------------------------------------------------------------------
    "web.search": Rule(A, "Search the web. Returns results with the fitting lines from the first pages. news=true for current events.",
                       obj(["query"], query={"type": "string", "minLength": 1, "maxLength": 300}, news=BOOL), untrusted=True),
    "web.weather": Rule(A, "Current weather and a 7-day forecast for a town or city.", obj(place=SHORT)),
    "web.fetch": Rule(A, "Read a web page as text.",
                      obj(url={"type": "string", "minLength": 8, "maxLength": 2000}), untrusted=True),
    # --- Talking to the owner --------------------------------------------------------------
    "owner.notify": Rule(A, "Send the owner a short notification.", obj(text=STR), hourly_cap=60),
})


# Commands that only show how the PC is doing. No brackets, variables, second commands or redirections, and nothing that reads
# files or reaches another computer: those go through the tools that check them, or ask.
_LOOK = (r"(?:Get-(?:Process|Date|ComputerInfo|Volume|PSDrive|Disk|PhysicalDisk|NetAdapter|NetIPAddress|NetIPConfiguration|Service|HotFix|Culture|TimeZone|StartApps|Uptime|PnpDevice|Printer|CimInstance|AppxPackage)|"
         r"tasklist|systeminfo|hostname|whoami|ver)")
_SHAPE = r"(?:Select-Object|Sort-Object|Format-Table|Format-List|Measure-Object|Where-Object|Group-Object|Out-String|select|sort|where|ft|fl)"
_WORDS = r"""(?: +[\w.,:*%/"'-]+)*"""
_LOOKS_ONLY = re.compile(rf" *{_LOOK}{_WORDS} *(?:\| *{_SHAPE}{_WORDS} *)*", re.IGNORECASE)
_ALSO = re.compile(r" -(?!(?:Name|Id|Property|ExpandProperty|Descending|Unique|First|Last|AutoSize|Wrap|GroupBy|Format|ClassName|DriveLetter|Status|gt|lt|ge|le|eq|ne|like|notlike|match|contains|Sum|Average|Maximum|Minimum)\b)|//| /[sup]\b", re.IGNORECASE)


def looks_only(command: str) -> bool:
    return bool(_LOOKS_ONLY.fullmatch(command)) and not _ALSO.search(command)


def carries_something(url: str) -> bool:
    """An address the model made up could take private data out in the address itself. A normal one has no room for that."""
    return len(url) > 300 or bool(re.search(r"[A-Za-z0-9=]{60,}", unquote(url)))


def classify(action: str, args: dict, config, known_urls, locked: bool = False) -> Decision:
    """Decide how an already-validated request is handled. Pure: no side effects."""
    rule = RULES.get(action)
    if rule is None:
        return Decision(Level.NEVER, "not an action the gate knows")
    level, why, beyond = rule.level, "", False  # beyond: only while the PC isn't locked

    if action in ("telegram.read", "telegram.send") and args["chat_id"] in config.blocked_chats:
        return Decision(Level.NEVER, "this chat is off limits (login codes or the approval bot)")

    for path in paths.paths_in(action, args):
        zone = paths.zone(path, config)
        if zone is paths.Zone.PROTECTED:
            return Decision(Level.NEVER, "that location holds keys or the gate itself")
        if action in ("files.trash", "files.move") and paths.contains_protected(path, config):
            return Decision(Level.NEVER, "that folder contains keys or the gate itself")
        if paths.secretive(path):
            level, why = max(level, Level.ASK), "its name says it holds passwords or keys"
        if zone is paths.Zone.WORKSPACE:
            continue
        if action == "files.write" and not paths.new_note(path):
            level, why = max(level, Level.ASK), "this changes a file outside Jarvis's own folder"
        beyond = beyond or zone is paths.Zone.OTHER or action == "files.write"

    if action == "shell.run" and looks_only(args["command"]):
        level = Level.AUTO

    url = args.get("url") or (args.get("what", "") if action == "pc.open" else "")
    if url and url not in known_urls and carries_something(url):
        level, why = max(level, Level.ASK), "this long address could take something private along"

    if locked and level is Level.AUTO and action != "eyes.stop" and (beyond or action.startswith(("pc.", "eyes.", "phone.", "computer.", "shell."))):
        level, why = Level.ASK, "your PC is locked, so it may not be you who's asking"

    if action in config.always_ask:  # config may only tighten
        level, why = max(level, Level.ASK), "you set this to always ask"
    return Decision(level, why)
