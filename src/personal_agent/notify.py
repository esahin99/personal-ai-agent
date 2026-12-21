"""Deliver due reminders. Runs without the Claude API, so it costs nothing.

`agent remind` checks the database every minute and sends each due reminder through
Telegram (or prints it when Telegram isn't configured). A reminder is only marked as sent
after delivery succeeds, so one missed while the laptop slept goes out when it wakes.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from datetime import datetime, timedelta

from .config import Settings
from .storage import Store

TELEGRAM_API = "https://api.telegram.org"
LATE_AFTER = timedelta(minutes=10)


class NotifyError(Exception):
    pass


def _telegram(token: str, method: str, payload: dict | None = None) -> dict:
    data = json.dumps(payload or {}).encode()
    request = urllib.request.Request(
        f"{TELEGRAM_API}/bot{token}/{method}", data=data,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            body = json.loads(response.read())
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="replace")
        raise NotifyError(f"Telegram {method} failed ({exc.code}): {detail}") from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise NotifyError(f"Can't reach Telegram: {exc}") from exc
    if not body.get("ok"):
        raise NotifyError(f"Telegram {method} failed: {body}")
    return body


class TelegramSender:
    def __init__(self, token: str, chat_id: str) -> None:
        self.token, self.chat_id = token, chat_id

    def __call__(self, text: str) -> None:
        _telegram(self.token, "sendMessage", {"chat_id": self.chat_id, "text": text})


def print_sender(text: str) -> None:
    print(f"🔔 {text}", flush=True)


def make_sender(settings: Settings) -> Callable[[str], None]:
    if settings.telegram_configured:
        return TelegramSender(settings.telegram_token, settings.telegram_chat_id)
    return print_sender


def find_chat_ids(token: str) -> list[dict]:
    """Chats that have messaged the bot recently, to find your chat id during setup."""
    updates = _telegram(token, "getUpdates").get("result", [])
    chats = {}
    for update in updates:
        message = update.get("message") or update.get("edited_message") or {}
        chat = message.get("chat")
        if chat:
            chats[chat["id"]] = {
                "chat_id": chat["id"],
                "name": chat.get("first_name") or chat.get("title") or chat.get("username"),
            }
    return list(chats.values())


def send_due(store: Store, send: Callable[[str], None], now: datetime) -> list[int]:
    """Send every due, unsent reminder. Returns the ids that were delivered."""
    sent = []
    for r in store.query(
        "SELECT * FROM reminders WHERE sent_at IS NULL AND cancelled = 0 ORDER BY remind_at"
    ):
        due = datetime.fromisoformat(r["remind_at"])
        if due.tzinfo is None:
            due = due.replace(tzinfo=now.tzinfo)
        if due > now:
            break
        text = f"⏰ {r['message']}"
        if now - due > LATE_AFTER:
            text += f"\n(late: this was due {due:%a %d %b, %H:%M})"
        try:
            send(text)
        except NotifyError as exc:
            print(f"Couldn't send reminder {r['id']}, will retry: {exc}", flush=True)
            break
        store.execute(
            "UPDATE reminders SET sent_at = ? WHERE id = ?",
            (now.isoformat(timespec="minutes"), r["id"]),
        )
        sent.append(r["id"])
    return sent


def run_forever(settings: Settings, interval: int = 60, once: bool = False) -> None:
    from zoneinfo import ZoneInfo

    store = Store(settings.db_path)
    send = make_sender(settings)
    target = "Telegram" if settings.telegram_configured else "this terminal"
    print(f"Delivering reminders to {target}. Checking every {interval}s. Ctrl+C to stop.",
          flush=True)
    while True:
        now = datetime.now(ZoneInfo(settings.timezone))
        for rid in send_due(store, send, now):
            print(f"{now:%H:%M} sent reminder {rid}", flush=True)
        if once:
            return
        time.sleep(interval)
