"""The few Telegram Bot API calls the bot needs."""
from __future__ import annotations

import os
import time

import requests

from .messages import to_html


class TelegramError(RuntimeError):
    pass


class Telegram:
    def __init__(self, token: str | None = None, chat_id: str | int | None = None):
        self.token = token or os.environ.get("TELEGRAM_BOT_TOKEN", "")
        self.chat_id = str(chat_id or os.environ.get("TELEGRAM_CHAT_ID", ""))
        if not self.token:
            raise TelegramError("TELEGRAM_BOT_TOKEN is not set (put it in .env)")
        self.owner_id = str(os.environ.get("TELEGRAM_OWNER_ID") or self.chat_id)      # the one person the bot obeys
        self.log = None                                                              # called with the id of every message sent
        self.http = requests.Session()

    def call(self, method: str, http_timeout: float = 30, **params):
        for attempt in range(4):
            try:
                r = self.http.post(f"https://api.telegram.org/bot{self.token}/{method}", json=params, timeout=http_timeout)
                d = r.json()
            except (requests.RequestException, ValueError) as e:
                if attempt == 3:
                    raise TelegramError(f"{method}: {type(e).__name__}") from None      # never echo the URL: it holds the token
                time.sleep(2 * (attempt + 1)); continue
            if d.get("ok"):
                return d["result"]
            if d.get("error_code") == 429 and attempt < 3:                                  # too fast: Telegram says how long to wait
                time.sleep(d.get("parameters", {}).get("retry_after", 3) + 1); continue
            raise TelegramError(f"{method}: {d.get('description')}")

    def send(self, text, buttons: dict | None = None, reply_to: int | None = None, chat_id=None) -> dict:
        p = {"chat_id": chat_id or self.chat_id, "text": to_html(text)[:4096], "parse_mode": "HTML", "link_preview_options": {"is_disabled": True}}
        if buttons:
            p["reply_markup"] = buttons
        if reply_to:
            p["reply_parameters"] = {"message_id": reply_to, "allow_sending_without_reply": True}
        m = self.call("sendMessage", **p)
        if self.log:
            self.log(m["message_id"])
        return m

    def delete(self, ids: list[int], chat_id=None) -> int:
        """Deletes messages (Telegram allows it for 48 hours after they were sent). Returns how many batches went through."""
        done = 0
        for k in range(0, len(ids), 100):
            try:
                self.call("deleteMessages", chat_id=chat_id or self.chat_id, message_ids=ids[k:k + 100]); done += len(ids[k:k + 100])
            except TelegramError:
                pass
        return done

    def edit(self, msg_id: int, text, buttons: dict | None = None, chat_id=None):
        """Rewrites one of the bot's own messages in place."""
        p = {"chat_id": chat_id or self.chat_id, "message_id": msg_id, "text": to_html(text)[:4096], "parse_mode": "HTML", "link_preview_options": {"is_disabled": True}}
        if buttons:
            p["reply_markup"] = buttons
        try:
            self.call("editMessageText", **p)
        except TelegramError as e:
            if "not modified" not in str(e):
                raise

    def set_buttons(self, msg_id: int, buttons: dict, chat_id=None):
        try:
            self.call("editMessageReplyMarkup", chat_id=chat_id or self.chat_id, message_id=msg_id, reply_markup=buttons)
        except TelegramError as e:
            if "not modified" not in str(e):
                raise

    def answer(self, callback_id: str, text: str = ""):
        try:
            self.call("answerCallbackQuery", callback_query_id=callback_id, text=text[:190])
        except TelegramError:
            pass                                                                            # a tap older than a few minutes cannot be answered; the action still ran

    def updates(self, offset: int | None, wait: int = 25) -> list:
        """Long poll: returns as soon as something arrives, or empty after `wait` seconds."""
        p = {"timeout": wait, "allowed_updates": ["message", "callback_query", "message_reaction"]}
        if offset is not None:
            p["offset"] = offset
        return self.call("getUpdates", http_timeout=wait + 10, **p)
