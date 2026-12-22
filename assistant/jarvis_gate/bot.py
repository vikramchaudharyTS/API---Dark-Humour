"""Your private Telegram bot: chat with Jarvis from your phone, and approve or deny.

This is a separate bot you create with @BotFather. The AI can't see this chat: the gate
refuses to read or write it through your own account.
"""

from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request

from .core import Gate, Refused

LIMIT = 3500  # Telegram allows 4096; the rest is for our own words


class Bot:
    def __init__(self, gate: Gate, api: str = "https://api.telegram.org"):
        self.gate, self.config = gate, gate.config
        self._url = f"{api}/bot{self.config.bot_token}/"
        gate.on_pending.append(self.ask)
        gate.on_say.append(self.tell)

    def _call(self, method: str, _wait: int = 20, **params):
        request = urllib.request.Request(self._url + method, json.dumps(params).encode(), {"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=_wait) as response:
                return json.load(response)["result"]
        except urllib.error.HTTPError as err:  # never print the address: it contains the token
            raise RuntimeError(f"Telegram bot {method}: {err.code} {err.read()[:200].decode(errors='replace')}") from None
        except (OSError, ValueError) as err:
            raise RuntimeError(f"Telegram bot {method}: {type(err).__name__}") from None

    def _send(self, text: str, **extra):
        return self._call("sendMessage", chat_id=self.config.owner_telegram_id, text=text, disable_web_page_preview=True, **extra)

    def start(self) -> None:
        threading.Thread(target=self._loop, daemon=True, name="bot").start()

    def _loop(self) -> None:
        offset, quiet = 0, True
        while True:
            try:
                for update in self._call("getUpdates", 40, offset=offset, timeout=25, allowed_updates=["message", "callback_query"]):
                    offset = update["update_id"] + 1
                    self.handle(update)
                quiet = True
            except Exception as err:
                if quiet:
                    print(f"[bot] {err}; retrying")
                quiet = False
                time.sleep(5)

    # --- to the owner ---------------------------------------------------------------
    def tell(self, text: str, kind: str) -> None:
        if kind == "activity":
            return
        for start in range(0, len(text), 4000):
            self._send(text[start:start + 4000])

    @staticmethod
    def _describe(row: dict) -> str:
        text = f"🔐 Jarvis wants to:\n\n{row['preview']}"
        if row["why"]:
            text += f"\n\nWhy you're asked: {row['why']}"
        if row["reason"]:
            text += f"\n\nJarvis says: {row['reason']}"
        return text

    def ask(self, row: dict) -> None:
        text = self._describe(row)
        buttons = [{"text": "❌ Deny", "callback_data": f"d:{row['id']}"}]
        if len(text) > LIMIT:  # never offer a one-tap yes to something that isn't fully shown
            text = text[:LIMIT] + "\n\n… too long to show here. Read and approve it in the dashboard."
        elif self.gate.ui_could_have_pressed(row["created"]):
            text += "\n\nScreen control is active, so approve this in the dashboard with your PIN."
        else:
            buttons.insert(0, {"text": "✅ Approve", "callback_data": f"a:{row['id']}"})
        self._send(text, reply_markup={"inline_keyboard": [buttons]})

    # --- from the owner ----------------------------------------------------------------
    def _from_owner(self, sender: dict, chat: dict) -> bool:
        return sender.get("id") == self.config.owner_telegram_id and chat.get("type") == "private" and chat.get("id") == self.config.owner_telegram_id

    def handle(self, update: dict) -> None:
        if query := update.get("callback_query"):
            message = query.get("message") or {}
            if not self._from_owner(query["from"], message.get("chat", {})):
                return
            choice, _, request_id = query.get("data", "").partition(":")
            row = self.gate.get(request_id)
            if choice == "a" and row and len(self._describe(row)) > LIMIT:
                answer = "Too long to approve here. Use the dashboard."
            else:
                try:
                    answer = self.gate.decide(request_id, choice == "a", "telegram")
                except Refused as err:
                    answer = str(err)
            self._call("answerCallbackQuery", callback_query_id=query["id"], text=answer[:190])
            self._send(answer, reply_parameters={"message_id": message["message_id"], "allow_sending_without_reply": True})
            return
        message = update.get("message") or {}
        text = message.get("text", "")
        if not text or not self._from_owner(message.get("from", {}), message.get("chat", {})):
            return
        if text == "/stop":
            self.gate.stop("telegram")
            self._send("Stopped. Everything is refused until you resume in the dashboard with your PIN.")
        elif text == "/pending":
            waiting = self.gate.pending()
            for row in waiting:
                self.ask(row)
            if not waiting:
                self._send("Nothing is waiting.")
        elif text == "/start":
            self._send("Connected. Write to me here any time.\n/pending  show waiting approvals\n/new  start a fresh conversation\n/stop  emergency stop")
        else:
            self.gate.store.say(text, "you")
            self.gate.store.put_event("owner_message", text=text)
