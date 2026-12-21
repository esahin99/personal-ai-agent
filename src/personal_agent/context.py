"""What the agent sees before each request, besides the conversation.

Two blocks go in front of every user message:
- saved notes (rules, preferences, facts) - see tools.notes.recall
- the current state: date and time, upcoming events, open tasks and reminders

Both exist because the eval and real use showed the same failure: the model doesn't
look up what it doesn't know exists. Asked to remind the user about a flight on the
12th, it never noticed a "Flight to Zurich" already on the calendar for the 15th.
A personal agent's state is small, so showing it is cheap and reliable.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from .tools.base import ToolContext
from .tools.notes import recall

MAX_ROWS = 20
EVENT_DAYS = 60


def _local(ctx: ToolContext, value: str) -> datetime:
    """Stored times may lack an offset (imported or seeded data): read them as local time."""
    dt = datetime.fromisoformat(value)
    return dt if dt.tzinfo else dt.replace(tzinfo=ctx.tz)


def _more(total: int, shown: int, tool: str) -> list[str]:
    return [f"  (+{total - shown} more, use {tool})"] if total > shown else []


def current_state(ctx: ToolContext) -> str:
    now = ctx.now()
    lines = [f"Now: {now:%A %Y-%m-%d %H:%M} ({ctx.settings.timezone})"]

    horizon = now + timedelta(days=EVENT_DAYS)
    events = []
    for e in ctx.store.query("SELECT * FROM events ORDER BY start"):
        start, end = _local(ctx, e["start"]), _local(ctx, e["end"])
        if end >= now and start <= horizon:
            where = f" @ {e['location']}" if e["location"] else ""
            events.append(
                f"- [event {e['id']}] {start:%a %Y-%m-%d %H:%M}-{end:%H:%M} {e['title']}{where}"
            )
    lines.append(f"Calendar, next {EVENT_DAYS} days:" if events else
                 f"Calendar, next {EVENT_DAYS} days: nothing")
    lines += events[:MAX_ROWS] + _more(len(events), MAX_ROWS, "list_events")

    tasks = ctx.store.query("SELECT * FROM tasks WHERE done = 0 ORDER BY due IS NULL, due, id")
    lines.append("Open tasks:" if tasks else "Open tasks: none")
    for t in tasks[:MAX_ROWS]:
        due = f" (due {t['due']})" if t["due"] else ""
        prio = " [high]" if t["priority"] == "high" else ""
        lines.append(f"- [task {t['id']}] {t['title']}{due}{prio}")
    lines += _more(len(tasks), MAX_ROWS, "list_tasks")

    reminders = ctx.store.query(
        "SELECT * FROM reminders WHERE sent_at IS NULL AND cancelled = 0 ORDER BY remind_at"
    )
    if reminders:
        lines.append("Scheduled reminders:")
        for r in reminders[:MAX_ROWS]:
            lines.append(f"- [reminder {r['id']}] {r['remind_at'][:16]} {r['message']}")
        lines += _more(len(reminders), MAX_ROWS, "list_reminders")
    return "\n".join(lines)


def context_blocks(ctx: ToolContext, text: str) -> list[dict]:
    settings = ctx.settings
    blocks = []
    if settings.recall_notes:
        memory = recall(ctx, text)
        if memory:
            blocks.append({"type": "text", "text": (
                "<saved_notes>\nThe user's saved notes. Follow any rules and preferences "
                f"in them, and keep them up to date.\n{memory}\n</saved_notes>"
            )})
    if settings.show_state:
        blocks.append({"type": "text", "text": (
            "<current_state>\nThe user's calendar, tasks and reminders right now. If the "
            "request changes or duplicates something here (a new date for the same flight, "
            "say), update or remove the old item, or ask.\n"
            f"{current_state(ctx)}\n</current_state>"
        )})
    return blocks
