import json
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from personal_agent import notify
from personal_agent.notify import NotifyError, find_chat_ids, send_due

BERLIN = ZoneInfo("Europe/Berlin")


def run(registry, name, **kwargs):
    outcome = registry.run(name, kwargs)
    return outcome, (json.loads(outcome.content) if not outcome.is_error else None)


def test_set_list_and_cancel(registry):
    _, made = run(registry, "set_reminder", message="Flight to Zurich tomorrow 12:00",
                  remind_at="2027-01-14T09:00")
    assert made["reminder"]["remind_at"] == "2027-01-14T09:00+01:00"
    assert "Telegram is not set up" in made["note"]
    _, listing = run(registry, "list_reminders")
    assert listing["count"] == 1
    assert registry.needs_approval("cancel_reminder", {"reminder_id": 1})
    run(registry, "cancel_reminder", reminder_id=1)
    assert run(registry, "list_reminders")[1]["count"] == 0


def test_past_times_are_rejected(registry):
    outcome, _ = run(registry, "set_reminder", message="x", remind_at="2027-01-01T09:00")
    assert outcome.is_error and "past" in outcome.content


def test_send_due_delivers_once_in_order(registry):
    run(registry, "set_reminder", message="second", remind_at="2027-01-05T10:00")
    run(registry, "set_reminder", message="first", remind_at="2027-01-05T09:00")
    run(registry, "set_reminder", message="later", remind_at="2027-01-06T09:00")
    store, sent = registry.ctx.store, []

    now = datetime(2027, 1, 5, 10, 0, tzinfo=BERLIN)
    assert send_due(store, sent.append, now) == [2, 1]
    assert sent == ["⏰ first\n(late: this was due Tue 05 Jan, 09:00)", "⏰ second"]
    assert send_due(store, sent.append, now) == []  # not sent twice


def test_failed_delivery_is_retried(registry):
    run(registry, "set_reminder", message="ping", remind_at="2027-01-05T09:00")
    store = registry.ctx.store
    now = datetime(2027, 1, 5, 9, 0, tzinfo=BERLIN)

    def offline(text):
        raise NotifyError("no network")

    assert send_due(store, offline, now) == []
    assert send_due(store, lambda text: None, now) == [1]


def test_find_chat_ids_reads_updates(monkeypatch):
    updates = {"ok": True, "result": [
        {"message": {"chat": {"id": 42, "first_name": "Emre"}, "text": "hi"}},
        {"message": {"chat": {"id": 42, "first_name": "Emre"}, "text": "again"}},
    ]}
    monkeypatch.setattr(notify, "_telegram", lambda token, method, payload=None: updates)
    assert find_chat_ids("token") == [{"chat_id": 42, "name": "Emre"}]


def test_telegram_sender_posts_message(monkeypatch):
    calls = []
    monkeypatch.setattr(
        notify, "_telegram", lambda token, method, payload=None: calls.append((method, payload))
    )
    notify.TelegramSender("t", "42")("hello")
    assert calls == [("sendMessage", {"chat_id": "42", "text": "hello"})]


@pytest.mark.parametrize("configured", [True, False])
def test_sender_choice(settings, configured):
    settings.telegram_token = "t" if configured else ""
    settings.telegram_chat_id = "42"
    sender = notify.make_sender(settings)
    assert isinstance(sender, notify.TelegramSender) is configured


def test_launchd_plist_points_at_the_repo(tmp_path):
    from personal_agent import launchd

    plist = launchd.plist_for(tmp_path)
    assert plist["ProgramArguments"][-1] == "remind"
    assert plist["ProgramArguments"][0].endswith("/agent")
    assert plist["WorkingDirectory"] == str(tmp_path)
    assert plist["KeepAlive"] is True
