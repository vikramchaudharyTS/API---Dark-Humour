"""The owner's own Telegram account (Telethon). The login session never leaves the gate."""

from __future__ import annotations

import asyncio
import threading

from telethon import TelegramClient, events, utils

MAX_TEXT = 2000


class TelegramUser:
    def __init__(self, config, on_message=None):
        self._cfg, self._on_message = config, on_message
        self._loop = asyncio.new_event_loop()
        self._names: dict[int, str] = {}
        self._client = None

    @staticmethod
    def make_client(config, loop):
        return TelegramClient(str(config.data_dir / "telegram"), config.telegram_api_id, config.telegram_api_hash, loop=loop)

    def start(self) -> None:
        ready, failure = threading.Event(), []

        async def boot():
            self._client = self.make_client(self._cfg, self._loop)
            await self._client.connect()
            if not await self._client.is_user_authorized():
                raise RuntimeError("Telegram isn't logged in. Run: python -m jarvis_gate login-telegram")
            self._client.add_event_handler(self._incoming, events.NewMessage(incoming=True))

        def run():
            asyncio.set_event_loop(self._loop)
            try:
                self._loop.run_until_complete(boot())
            except Exception as err:
                failure.append(err)
                return
            finally:
                ready.set()
            self._loop.run_forever()

        threading.Thread(target=run, daemon=True, name="telegram").start()
        ready.wait(60)
        if failure:
            raise failure[0]

    def _call(self, coroutine):
        return asyncio.run_coroutine_threadsafe(coroutine, self._loop).result(60)

    async def _incoming(self, event) -> None:
        if self._on_message and event.chat_id not in self._cfg.blocked_chats and (event.is_private or event.mentioned):
            sender = await event.get_sender()
            if getattr(sender, "bot", False):
                return
            self._on_message(chat_id=event.chat_id, chat=await self._name(event.chat_id), message=self._pack(event.message, sender))

    async def _name(self, chat_id: int) -> str:
        if chat_id not in self._names:
            entity = await self._client.get_entity(chat_id)
            username = getattr(entity, "username", None)
            self._names[chat_id] = utils.get_display_name(entity) + (f" (@{username})" if username else "")
        return self._names[chat_id]

    def _pack(self, message, sender=None) -> dict:
        text = message.message or ""
        return {
            "id": message.id, "time": message.date.isoformat(), "from": "me" if message.out else utils.get_display_name(sender or message.sender),
            "text": text[:MAX_TEXT] + ("…" if len(text) > MAX_TEXT else "") or ("[media]" if message.media else ""),
        }

    async def _messages(self, chat_id: int, limit: int) -> list[dict]:
        found = await self._client.get_messages(chat_id, limit=limit)
        return [self._pack(m) for m in reversed(found)]

    # --- actions ---------------------------------------------------------------
    def unread(self, limit: int = 20) -> list[dict]:
        async def go():
            chats = []
            async for dialog in self._client.iter_dialogs(limit=200):
                if dialog.unread_count and dialog.id not in self._cfg.blocked_chats and not dialog.archived:
                    chats.append({"chat_id": dialog.id, "chat": await self._name(dialog.id), "unread": dialog.unread_count,
                                  "messages": await self._messages(dialog.id, min(dialog.unread_count, 15))})
                    if len(chats) >= limit:
                        break
            return chats
        return self._call(go())

    def find_chat(self, query: str) -> list[dict]:
        async def go():
            wanted, hits = query.casefold().lstrip("@"), []
            async for dialog in self._client.iter_dialogs(limit=1000):
                name = await self._name(dialog.id)
                if wanted in name.casefold() and dialog.id not in self._cfg.blocked_chats:
                    hits.append({"chat_id": dialog.id, "chat": name})
            return hits[:20]
        return self._call(go())

    def read(self, chat_id: int, limit: int = 30) -> dict:
        async def go():
            return {"chat": await self._name(chat_id), "messages": await self._messages(chat_id, limit)}
        return self._call(go())

    def send(self, chat_id: int, text: str) -> str:
        async def go():
            await self._client.send_message(chat_id, text, parse_mode=None, link_preview=False)
            return f"sent to {await self._name(chat_id)}"
        return self._call(go())

    def chat_name(self, chat_id: int) -> str:
        return self._call(self._name(chat_id))
