"""Reminders: the agent schedules them, `agent remind` delivers them (e.g. to Telegram)."""

from __future__ import annotations

from datetime import datetime

from .base import RISKY, WRITE, Tool, ToolContext, ToolError


def _parse(ctx: ToolContext, value: str) -> datetime:
    try:
        dt = datetime.fromisoformat(value)
    except ValueError as exc:
        raise ToolError(f"Times must be ISO 8601 like 2027-01-14T09:00, got {value!r}") from exc
    return dt if dt.tzinfo else dt.replace(tzinfo=ctx.tz)


def _row(ctx: ToolContext, reminder_id: int) -> dict:
    row = ctx.store.get("reminders", reminder_id)
    if row is None:
        raise ToolError(f"No reminder with id {reminder_id}. Call list_reminders to see the ids.")
    row["cancelled"] = bool(row["cancelled"])
    return row


def set_reminder(ctx: ToolContext, message: str, remind_at: str) -> dict:
    when = _parse(ctx, remind_at)
    if when <= ctx.now():
        raise ToolError(f"{when.isoformat(timespec='minutes')} is in the past.")
    cur = ctx.store.execute(
        "INSERT INTO reminders (message, remind_at) VALUES (?, ?)",
        (message.strip(), when.isoformat(timespec="minutes")),
    )
    result = {"reminder": _row(ctx, cur.lastrowid)}
    if not ctx.settings.telegram_configured:
        result["note"] = (
            "Telegram is not set up, so this reminder will only show in `agent remind` "
            "output. Tell the user how to enable Telegram if they expect a message."
        )
    return result


def list_reminders(ctx: ToolContext, status: str = "upcoming") -> dict:
    sql = "SELECT * FROM reminders"
    if status == "upcoming":
        sql += " WHERE sent_at IS NULL AND cancelled = 0"
    elif status == "sent":
        sql += " WHERE sent_at IS NOT NULL"
    rows = ctx.store.query(sql + " ORDER BY remind_at")
    for r in rows:
        r["cancelled"] = bool(r["cancelled"])
    return {"count": len(rows), "reminders": rows}


def cancel_reminder(ctx: ToolContext, reminder_id: int) -> dict:
    row = _row(ctx, reminder_id)
    if row["sent_at"]:
        raise ToolError("That reminder was already sent.")
    ctx.store.execute("UPDATE reminders SET cancelled = 1 WHERE id = ?", (reminder_id,))
    return {"cancelled": _row(ctx, reminder_id)}


TOOLS = [
    Tool(
        "set_reminder",
        "Send the user a message at a set time (as a Telegram message when that is set "
        "up). Use it whenever they ask to be reminded or notified. Write the message so it "
        "makes sense on its own, e.g. 'Tomorrow 12:00: flight to Zurich. Check in online "
        "today.' If they give a day but no time, use 09:00.",
        set_reminder,
        {
            "message": {"type": "string"},
            "remind_at": {"type": "string", "description": "ISO 8601 date-time, e.g. "
                          "2027-01-14T09:00, in the user's time zone."},
        },
        ["message", "remind_at"],
        risk=WRITE,
    ),
    Tool(
        "list_reminders",
        "List reminders: upcoming (default), sent or all.",
        list_reminders,
        {"status": {"type": "string", "enum": ["upcoming", "sent", "all"]}},
    ),
    Tool(
        "cancel_reminder",
        "Cancel a reminder that hasn't been sent yet.",
        cancel_reminder,
        {"reminder_id": {"type": "integer"}},
        ["reminder_id"],
        risk=RISKY,
    ),
]
