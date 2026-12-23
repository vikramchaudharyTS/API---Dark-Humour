"""Builds a Gate from the settings: which connectors are on, and how requests are shown."""

from __future__ import annotations

import sys
import threading

from jarvis_common.system import WINDOWS

from .config import Config
from .connectors import demo, youtube
from .connectors.computer import Computer, Mac, Screen
from .connectors.desk import Desk
from .connectors.files import Files
from .connectors.hands import Hands
from .connectors.phone import Phone
from .connectors.video import Video
from .connectors.web import Web
from .core import Gate
from .eyes import NAMES, Eyes
from .policy import RULES
from .store import Store


def start(config: Config, store: Store):
    """Switch everything on. Returns the gate and its dashboard."""
    from .bot import Bot
    from .dashboard import Dashboard
    from .rpc import Rpc

    gate = build(config, store)
    dashboard = Dashboard(gate, ["test mode, Jarvis runs as your own user"] if config.mode == "dev" else [])
    dashboard.start()
    Rpc(gate).start()
    for begin in gate.starters:
        begin()
    if config.bot_token and config.owner_telegram_id:
        Bot(gate).start()
    store.audit("started", mode=config.mode, demo=config.demo)
    return gate, dashboard


def _warm(apps: Computer) -> None:
    try:
        apps.installed(fresh=True)  # so opening the first app is quick
    except Exception as err:
        print(f"couldn't list the apps yet: {err}")


def build(config: Config, store: Store | None = None, desk=None) -> Gate:
    config.data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    config.workspace.mkdir(parents=True, exist_ok=True)
    store = store or Store(config.data_dir / "gate.db")
    handlers, previews, starters = {}, {}, []

    def expose(prefix: str, target, **renamed) -> None:
        for action in RULES:
            head, name = action.split(".")
            if head == prefix and hasattr(target, renamed.get(name, name)):
                handlers[action] = getattr(target, renamed.get(name, name))

    expose("files", Files(config))
    expose("video", Video(config))
    expose("computer", Computer(config))
    expose("shell", Computer(config), run="shell")
    if sys.platform == "darwin":
        expose("mac", Mac())
    expose("web", Web(config, store))
    hands = None
    if config.screen_enabled:
        expose("screen", Screen())
        if WINDOWS or desk:
            apps = Computer(config)
            hands = Hands(apps, desk or Desk(), Files(config).read)
            if WINDOWS:
                threading.Thread(target=_warm, args=(apps,), daemon=True, name="which apps are there").start()
            expose("pc", hands)
            for name in ("open_app", "open_url", "open_url_in", "move_window"):  # pc.open and pc.window do these, and look at the result
                handlers.pop(f"computer.{name}", None)
            for name in [n for n in handlers if n.startswith("screen.")]:  # the same permission, but nothing would check what they press
                handlers.pop(name)
    if config.phone_enabled:
        expose("phone", Phone(config.phone_serial))
    eyes = Eyes()
    for action, handler, on in (("eyes.screen", eyes.screen, config.screen_enabled), ("eyes.camera", eyes.camera, config.camera_enabled),
                                ("eyes.stop", eyes.stop, config.screen_enabled or config.camera_enabled)):
        if on:
            handlers[action] = handler
    if config.youtube_enabled or config.demo:
        expose("youtube", demo.DemoYouTube(config) if config.demo else youtube.YouTube(config))
        previews["youtube.upload"] = lambda videos: youtube.upload_preview(videos, config.youtube_audited or config.demo)

    def on_message(chat_id, chat, message):
        store.put_event("telegram_message", chat_id=chat_id, chat=chat, message=message)

    if config.telegram_enabled or config.demo:
        if config.demo:
            telegram = demo.DemoTelegram(config, on_message)
        else:
            from .connectors.telegram_user import TelegramUser
            telegram = TelegramUser(config, on_message)
        starters.append(telegram.start)
        expose("telegram", telegram)
        previews["telegram.chat_name"] = telegram.chat_name
        previews["telegram.send"] = lambda chat_id, text: f"Send a Telegram message AS YOU to {telegram.chat_name(chat_id)}:\n\n{text}"

    previews["shell.run"] = lambda command, timeout=60: f"Run this command on your computer, as you:\n\n{command}"
    previews["mac.applescript"] = lambda script: f"Run this AppleScript on your Mac:\n\n{script}"
    previews["files.move"] = lambda moves: f"Move {len(moves)} {'file or folder' if len(moves) == 1 else 'files and folders'}:\n\n" + "\n".join(f"{m['from']}  →  {m['to']}" for m in moves)
    previews["files.trash"] = lambda paths: f"Move {len(paths)} {'file or folder' if len(paths) == 1 else 'files and folders'} to Jarvis's trash folder:\n\n" + "\n".join(paths)
    previews["files.write"] = lambda path, text: f"Write {len(text):,} characters to {path}:\n\n{text}"

    see = "Watch your {} live, until you say stop.\n\nHe sees it with everything you say, and keeps an eye on it in between. The pictures go to the AI model Jarvis uses and aren't saved."
    previews["eyes.screen"] = lambda which: see.format(NAMES[which])
    previews["eyes.camera"] = lambda: see.format("webcam")

    more = "\n\nWith PC control he can click, type, scroll and open things for you in any app. He still asks every time before he pays, sends, deletes, installs or runs a command."
    on = lambda title: f" in “{title}”" if title else ""
    previews["pc.open"] = lambda what, browser="": f"Open {what}{f' in {browser.title()}' if browser else ''}.{more}"
    previews["pc.look"] = lambda window="", find="": f"Look at what's on your screen{on(window)}.{more}"
    previews["pc.click"] = lambda target, kind, at, window, how="left", what="": f"{'Double-click' if how == 'double' else 'Right-click' if how == 'right' else 'Click'} the {kind} “{target or what or 'without a name'}”{on(window)}.{more}"
    previews["pc.drag"] = lambda start, end: f"Drag “{start['target'] or 'something without a name'}” onto “{end['target'] or 'an empty place'}”{on(start.get('window'))}.{more}"
    previews["pc.type"] = lambda text, into, enter=False: f"Type this{' into “' + into['target'] + '”' if into.get('target') else ''}{on(into.get('window'))}{' and press enter' if enter else ''}:\n\n{text}{more}"
    previews["pc.file"] = lambda path: f"Open {path}.{more}"
    previews["pc.folder"] = lambda path="", sort="": f"Look at {path or 'the open folder'} in File Explorer{f', sorted by {sort}' if sort else ''}.{more}"
    previews["pc.key"] = lambda keys, times=1, window="": f"Press {keys}{f' {times} times' if times > 1 else ''}{on(window)}.{more}"

    gate = Gate(config, store, handlers, previews)
    if hands:
        gate.prepare = {"pc.open": hands.prepare_open, "pc.click": hands.prepare_click, "pc.type": hands.prepare_type, "pc.key": hands.prepare_key, "pc.drag": hands.prepare_drag, "pc.file": hands.prepare_file}
    gate.eyes = eyes
    eyes.allowed = lambda source: gate.allowed("eyes.camera" if source == "camera" else "eyes.screen")
    eyes.on_change = lambda source: (store.audit("eyes", watching=NAMES.get(source, "nothing")), gate.tell_brain("eyes"))
    handlers["owner.notify"] = lambda text: gate.say(text, "notification") or "delivered"
    gate.starters = starters
    return gate
