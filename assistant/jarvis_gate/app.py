"""Builds a Gate from the settings: which connectors are on, and how requests are shown."""

from __future__ import annotations

from .config import Config
from .connectors import demo, youtube
from .connectors.computer import Mac, Screen
from .connectors.files import Files
from .connectors.phone import Phone
from .connectors.video import Video
from .connectors.web import Web
from .core import Gate
from .policy import RULES
from .store import Store


def build(config: Config, store: Store | None = None) -> Gate:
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
    expose("mac", Mac(config))
    expose("shell", Mac(config), run="shell")
    expose("web", Web(config, store))
    if not config.brave_api_key:
        handlers.pop("web.search")
    if config.screen_enabled:
        expose("screen", Screen())
    if config.phone_enabled:
        expose("phone", Phone(config.phone_serial))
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
    previews["files.write"] = lambda path, text: f"Write {len(text):,} characters to {path}:\n\n{text}"

    gate = Gate(config, store, handlers, previews)
    handlers["owner.notify"] = lambda text: gate.say(text, "notification") or "delivered"
    gate.starters = starters
    return gate
