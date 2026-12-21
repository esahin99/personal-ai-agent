"""A calendar: add, list and delete events, and export them as an .ics file."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from .base import RISKY, WRITE, Tool, ToolContext, ToolError
from .files import resolve_path


def _parse(ctx: ToolContext, value: str) -> datetime:
    try:
        dt = datetime.fromisoformat(value)
    except ValueError as exc:
        raise ToolError(f"Times must be ISO 8601 like 2027-01-08T14:00, got {value!r}") from exc
    return dt if dt.tzinfo else dt.replace(tzinfo=ctx.tz)


def _fmt(dt: datetime) -> str:
    return dt.isoformat(timespec="minutes")


def _overlaps(ctx: ToolContext, start: datetime, end: datetime) -> list[dict]:
    rows = ctx.store.query("SELECT * FROM events")
    return [
        r for r in rows
        if _parse(ctx, r["start"]) < end and _parse(ctx, r["end"]) > start
    ]


def add_event(
    ctx: ToolContext, title: str, start: str, duration_minutes: int = 60, location: str = "",
    notes: str = "",
) -> dict:
    begin = _parse(ctx, start)
    if duration_minutes <= 0:
        raise ToolError("duration_minutes must be positive.")
    end = begin + timedelta(minutes=duration_minutes)
    clashes = _overlaps(ctx, begin, end)
    cur = ctx.store.execute(
        "INSERT INTO events (title, start, end, location, notes) VALUES (?, ?, ?, ?, ?)",
        (title.strip(), _fmt(begin), _fmt(end), location, notes),
    )
    result = {"event": ctx.store.get("events", cur.lastrowid)}
    if clashes:
        # Still saved: the model decides whether to tell the user or move it.
        result["warning"] = "Overlaps with existing events"
        result["overlapping"] = clashes
    return result


def list_events(ctx: ToolContext, start: str | None = None, end: str | None = None) -> dict:
    begin = _parse(ctx, start) if start else ctx.now().replace(hour=0, minute=0)
    finish = _parse(ctx, end) if end else begin + timedelta(days=14)
    rows = [
        r for r in ctx.store.query("SELECT * FROM events ORDER BY start")
        if _parse(ctx, r["start"]) < finish and _parse(ctx, r["end"]) > begin
    ]
    return {"from": _fmt(begin), "to": _fmt(finish), "count": len(rows), "events": rows}


def update_event(
    ctx: ToolContext, event_id: int, title: str | None = None, start: str | None = None,
    duration_minutes: int | None = None, location: str | None = None, notes: str | None = None,
) -> dict:
    event = ctx.store.get("events", event_id)
    if event is None:
        raise ToolError(f"No event with id {event_id}. Call list_events to see the ids.")
    begin = _parse(ctx, start) if start else _parse(ctx, event["start"])
    if duration_minutes is None:
        length = _parse(ctx, event["end"]) - _parse(ctx, event["start"])
    elif duration_minutes > 0:
        length = timedelta(minutes=duration_minutes)
    else:
        raise ToolError("duration_minutes must be positive.")
    ctx.store.execute(
        "UPDATE events SET title = ?, start = ?, end = ?, location = ?, notes = ? WHERE id = ?",
        (
            title or event["title"], _fmt(begin), _fmt(begin + length),
            event["location"] if location is None else location,
            event["notes"] if notes is None else notes, event_id,
        ),
    )
    return {"event": ctx.store.get("events", event_id)}


def delete_event(ctx: ToolContext, event_id: int) -> dict:
    event = ctx.store.get("events", event_id)
    if event is None:
        raise ToolError(f"No event with id {event_id}. Call list_events to see the ids.")
    ctx.store.execute("DELETE FROM events WHERE id = ?", (event_id,))
    return {"deleted": event}


def _ics_escape(text: str) -> str:
    return (
        text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")
    )


def to_ics(ctx: ToolContext, events: list[dict]) -> str:
    def utc(value: str) -> str:
        return _parse(ctx, value).astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")

    stamp = ctx.now().astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//personal-agent//EN"]
    for e in events:
        lines += [
            "BEGIN:VEVENT",
            f"UID:event-{e['id']}@personal-agent",
            f"DTSTAMP:{stamp}",
            f"DTSTART:{utc(e['start'])}",
            f"DTEND:{utc(e['end'])}",
            f"SUMMARY:{_ics_escape(e['title'])}",
        ]
        if e.get("location"):
            lines.append(f"LOCATION:{_ics_escape(e['location'])}")
        if e.get("notes"):
            lines.append(f"DESCRIPTION:{_ics_escape(e['notes'])}")
        lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"


def export_calendar(ctx: ToolContext, path: str = "calendar.ics") -> dict:
    if not path.endswith(".ics"):
        raise ToolError("The file name must end in .ics")
    events = ctx.store.query("SELECT * FROM events ORDER BY start")
    target = resolve_path(ctx, path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(to_ics(ctx, events), encoding="utf-8")
    return {"path": path, "events": len(events)}


_TIME = {"type": "string", "description": "ISO 8601 date-time, e.g. 2027-01-08T14:00. "
         "Without an offset it is read in the user's time zone."}

TOOLS = [
    Tool(
        "add_event",
        "Put an event on the user's calendar. Warns (but still saves) when it overlaps "
        "another event.",
        add_event,
        {
            "title": {"type": "string"},
            "start": _TIME,
            "duration_minutes": {"type": "integer", "description": "Default 60."},
            "location": {"type": "string"},
            "notes": {"type": "string"},
        },
        ["title", "start"],
        risk=WRITE,
    ),
    Tool(
        "list_events",
        "List calendar events in a time range (default: today and the next 14 days).",
        list_events,
        {"start": _TIME, "end": _TIME},
    ),
    Tool(
        "update_event",
        "Move or edit an event. Omitted fields stay the same; moving keeps the duration "
        "unless duration_minutes is given.",
        update_event,
        {
            "event_id": {"type": "integer"},
            "title": {"type": "string"},
            "start": _TIME,
            "duration_minutes": {"type": "integer"},
            "location": {"type": "string"},
            "notes": {"type": "string"},
        },
        ["event_id"],
        risk=WRITE,
        strict=False,
    ),
    Tool(
        "delete_event",
        "Delete a calendar event.",
        delete_event,
        {"event_id": {"type": "integer"}},
        ["event_id"],
        risk=RISKY,
    ),
    Tool(
        "export_calendar",
        "Write all events to an .ics file in the workspace, which the user can import "
        "into Google Calendar, Outlook or Apple Calendar.",
        export_calendar,
        {"path": {"type": "string", "description": "Workspace path, default calendar.ics."}},
        risk=WRITE,
    ),
]
