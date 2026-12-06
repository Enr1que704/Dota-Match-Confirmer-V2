"""Notifications and phone replies. Failures are logged and never interrupt the ready check or draft."""
from __future__ import annotations

import logging
import queue
import threading
from typing import Callable

import requests

log = logging.getLogger(__name__)
POLL_SECONDS = 10


class ConsoleNotifier:
    def send(self, text: str) -> None:
        log.info("NOTIFY: %s", text)

    def ask(self, text: str, options: list[tuple[str, str]]) -> None:
        log.info("NOTIFY: %s", text)

    def listen(self, on_reply: Callable[[int, int], None]) -> None:
        pass

    def close(self) -> None:
        pass


def parse_reply(data: str) -> tuple[int, int] | None:
    """Button data is 'prompt:hero_id'."""
    parts = data.split(":")
    if len(parts) != 2 or not all(p.isdigit() for p in parts):
        return None
    return int(parts[0]), int(parts[1])


class TelegramNotifier:
    def __init__(self, token: str, chat_id: str, session: requests.Session | None = None):
        self.base = f"https://api.telegram.org/bot{token}"
        self.chat_id = chat_id
        self.session = session or requests.Session()
        self.poll_session = requests.Session()
        self.queue: queue.Queue[dict | None] = queue.Queue()
        self.closing = threading.Event()
        self.worker = threading.Thread(target=self._run, daemon=True)
        self.worker.start()

    def send(self, text: str) -> None:
        log.info("NOTIFY: %s", text)
        self.queue.put({"chat_id": self.chat_id, "text": text})

    def ask(self, text: str, options: list[tuple[str, str]]) -> None:
        log.info("NOTIFY: %s", text)
        buttons = [[{"text": label, "callback_data": data}] for label, data in options]
        self.queue.put({"chat_id": self.chat_id, "text": text, "reply_markup": {"inline_keyboard": buttons}})

    def _run(self) -> None:
        while (payload := self.queue.get()) is not None:
            try:
                reply = self.session.post(f"{self.base}/sendMessage", timeout=10, json=payload)
                if not reply.ok:
                    log.error("Telegram rejected a message: HTTP %s", reply.status_code)
            except requests.RequestException as exc:
                # The exception text can contain the URL, and so the bot token: log its type only.
                log.error("Telegram send failed: %s", type(exc).__name__)

    def listen(self, on_reply: Callable[[int, int], None]) -> None:
        threading.Thread(target=self._poll, args=(on_reply,), daemon=True).start()

    def _poll(self, on_reply: Callable[[int, int], None]) -> None:
        offset = self._latest_offset()
        while not self.closing.is_set():
            try:
                reply = self.poll_session.get(f"{self.base}/getUpdates", timeout=POLL_SECONDS + 5, params={
                    "offset": offset, "timeout": POLL_SECONDS, "allowed_updates": '["callback_query"]'})
                reply.raise_for_status()
                updates = reply.json().get("result", [])
            except (requests.RequestException, ValueError) as exc:
                log.error("Telegram poll failed: %s", type(exc).__name__)
                self.closing.wait(2)
                continue
            for update in updates:
                offset = update["update_id"] + 1
                self._handle(update.get("callback_query") or {}, on_reply)

    def _latest_offset(self) -> int | None:
        """Skips anything sent before this run, so an old button can't trigger a pick."""
        try:
            reply = self.poll_session.get(f"{self.base}/getUpdates", timeout=10, params={"offset": -1})
            updates = reply.json().get("result", [])
            return updates[-1]["update_id"] + 1 if updates else None
        except (requests.RequestException, ValueError, KeyError):
            return None

    def _handle(self, query: dict, on_reply: Callable[[int, int], None]) -> None:
        if not query:
            return
        chat = ((query.get("message") or {}).get("chat") or {}).get("id")
        parsed = parse_reply(query.get("data", ""))
        try:
            self.poll_session.post(f"{self.base}/answerCallbackQuery", timeout=5, json={"callback_query_id": query.get("id")})
        except requests.RequestException:
            pass
        if str(chat) == str(self.chat_id) and parsed:  # only your own chat can trigger a pick
            on_reply(*parsed)

    def close(self) -> None:
        self.closing.set()
        self.queue.put(None)
        self.worker.join(timeout=12)


def find_chat_id(token: str) -> str | None:
    """Returns the chat of the most recent message sent to the bot."""
    reply = requests.get(f"https://api.telegram.org/bot{token}/getUpdates", timeout=15)
    reply.raise_for_status()
    for update in reversed(reply.json().get("result", [])):
        chat = (update.get("message") or {}).get("chat")
        if chat:
            return str(chat["id"])
    return None


def make_notifier(token: str, chat_id: str):
    return TelegramNotifier(token, chat_id) if token and chat_id else ConsoleNotifier()
