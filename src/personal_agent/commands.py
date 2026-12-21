"""Slash commands: instant views of your data, answered locally without calling the model.

The terminal chat and the web app share this module, so both offer the same commands
and show the same thing. Each view returns a `View` (a titled table), and each front end
draws it its own way.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from .context import _local
from .tools.base import ToolContext


@dataclass(frozen=True)
class Command:
    name: str
    shows: str
    group: str  # "view" (shows data) or "session" (controls the chat)
    aliases: tuple[str, ...] = ()
    cli_only: bool = False


COMMANDS = [
    Command("/today", "Today at a glance: events, tasks due or overdue, reminders", "view"),
    Command("/events", "Upcoming calendar events, next 60 days", "view", ("/event", "/calendar")),
    Command("/tasks", "Open tasks by due date, overdue and high priority marked", "view",
            ("/task",)),
    Command("/reminders", "Reminders that haven't been sent yet", "view", ("/reminder",)),
    Command("/notes", "Saved notes: rules, preferences and facts the agent follows", "view",
            ("/note", "/memory")),
    Command("/files", "Files the agent wrote (checklists, .ics invites, plans)", "view",
            ("/file",)),
    Command("/cost", "Tokens used and cost of this conversation", "session"),
    Command("/reset", "Start a new conversation (your data is kept)", "session", ("/clear",)),
    Command("/help", "This list", "session", ("/?", "/commands")),
    Command("/quit", "Leave the chat", "session", ("/exit",), cli_only=True),
]
_BY_NAME = {alias: c for c in COMMANDS for alias in (c.name, *c.aliases)}
EVENT_DAYS = 60


@dataclass
class View:
    title: str
    columns: list[str]
    rows: list[list[str]] = field(default_factory=list)
    empty: str = "Nothing here yet."
    flags: list[str] = field(default_factory=list)  # per row: "", "overdue", "high", "today"
    footnote: str = ""

    def flagged(self) -> list[tuple[list[str], str]]:
        """Rows paired with their flag ("" where none was set)."""
        flags = self.flags + [""] * (len(self.rows) - len(self.flags))
        return list(zip(self.rows, flags, strict=True))


def find(text: str) -> Command | None:
    """The command `text` names (aliases and case allowed), or None if it isn't one."""
    word = text.strip().split()[0].lower() if text.strip() else ""
    return _BY_NAME.get(word)


def suggest(text: str) -> str:
    word = text.strip().split()[0].lower()
    close = [c.name for c in COMMANDS if c.name.startswith(word[:3])] if len(word) > 1 else []
    hint = f" Did you mean {' or '.join(close)}?" if close else ""
    return f"Unknown command {word}.{hint} Type /help to see them all."


def help_view(cli: bool) -> View:
    rows = [
        [c.name, c.shows, " ".join(c.aliases)]
        for c in COMMANDS
        if cli or not c.cli_only
    ]
    return View("Commands", ["Command", "What you see", "Also works"], rows,
                footnote="Commands answer instantly and don't use the model. "
                         "Anything else you type goes to the agent.")


def _when(dt: datetime, now: datetime) -> str:
    if dt.date() == now.date():
        return f"Today {dt:%H:%M}"
    if dt.date() == (now + timedelta(days=1)).date():
        return f"Tomorrow {dt:%H:%M}"
    return f"{dt:%a %d %b %H:%M}"


def _due(due: str | None, now: datetime) -> tuple[str, str]:
    if not due:
        return "", ""
    day = date.fromisoformat(due[:10])
    if day < now.date():
        return f"{day:%a %d %b} · overdue", "overdue"
    if day == now.date():
        return "Today", "today"
    if day == now.date() + timedelta(days=1):
        return "Tomorrow", ""
    return f"{day:%a %d %b}", ""


def events_view(ctx: ToolContext, days: int = EVENT_DAYS) -> View:
    now = ctx.now()
    horizon = now + timedelta(days=days)
    view = View(f"Calendar · next {days} days", ["When", "Event", "Where"],
                empty="No upcoming events.")
    for e in ctx.store.query("SELECT * FROM events ORDER BY start"):
        start, end = _local(ctx, e["start"]), _local(ctx, e["end"])
        if end >= now and start <= horizon:
            view.rows.append([f"{_when(start, now)}–{end:%H:%M}", e["title"], e["location"]])
            view.flags.append("today" if start.date() == now.date() else "")
    return view


def tasks_view(ctx: ToolContext) -> View:
    now = ctx.now()
    view = View("Open tasks", ["#", "Task", "Due", "Priority"], empty="No open tasks.")
    for t in ctx.store.query("SELECT * FROM tasks WHERE done = 0 ORDER BY due IS NULL, due, id"):
        due, flag = _due(t["due"], now)
        if not flag and t["priority"] == "high":
            flag = "high"
        view.rows.append([str(t["id"]), t["title"], due, "high" if t["priority"] == "high" else ""])
        view.flags.append(flag)
    done = ctx.store.query("SELECT COUNT(*) AS n FROM tasks WHERE done = 1")[0]["n"]
    if done:
        view.footnote = f"{done} completed task{'s' if done != 1 else ''} not shown."
    return view


def reminders_view(ctx: ToolContext) -> View:
    now = ctx.now()
    view = View("Reminders", ["When", "Message"], empty="No reminders scheduled.")
    for r in ctx.store.query(
        "SELECT * FROM reminders WHERE sent_at IS NULL AND cancelled = 0 ORDER BY remind_at"
    ):
        at = _local(ctx, r["remind_at"]).astimezone(ctx.tz)
        view.rows.append([_when(at, now), r["message"]])
        view.flags.append("overdue" if at < now else "")
    return view


def notes_view(ctx: ToolContext) -> View:
    view = View("Saved notes", ["Title", "Note", "Tags"], empty="No notes saved.")
    for n in ctx.store.query("SELECT * FROM notes ORDER BY id DESC"):
        view.rows.append([n["title"], n["body"], n["tags"]])
        view.flags.append("")
    view.footnote = "The agent reads these before every request." if view.rows else ""
    return view


def files_view(ctx: ToolContext) -> View:
    root = ctx.workspace
    view = View("Files", ["File", "Size"], empty="The agent hasn't written any files yet.")
    for p in sorted(p for p in root.rglob("*") if p.is_file()):
        size = p.stat().st_size
        view.rows.append([str(p.relative_to(root)),
                          f"{size} B" if size < 1024 else f"{size / 1024:.1f} KB"])
        view.flags.append("")
    return view


def today_view(ctx: ToolContext) -> View:
    now = ctx.now()
    today = now.date()
    view = View(f"Today · {now:%A %d %B}", ["", "What", "When"],
                empty="Nothing on today. A good day to plan the week.")
    for e in ctx.store.query("SELECT * FROM events ORDER BY start"):
        start, end = _local(ctx, e["start"]), _local(ctx, e["end"])
        if start.date() == today:
            where = f" · {e['location']}" if e["location"] else ""
            view.rows.append(["Event", e["title"] + where, f"{start:%H:%M}–{end:%H:%M}"])
            view.flags.append("")
    for t in ctx.store.query("SELECT * FROM tasks WHERE done = 0 AND due <= ? ORDER BY due",
                             (today.isoformat(),)):
        due, flag = _due(t["due"], now)
        view.rows.append(["Task", t["title"], due])
        view.flags.append(flag)
    for r in ctx.store.query(
        "SELECT * FROM reminders WHERE sent_at IS NULL AND cancelled = 0 ORDER BY remind_at"
    ):
        at = _local(ctx, r["remind_at"]).astimezone(ctx.tz)
        if at.date() == today:
            view.rows.append(["Reminder", r["message"], f"{at:%H:%M}"])
            view.flags.append("")
    return view


VIEWS = {
    "/today": today_view,
    "/events": events_view,
    "/tasks": tasks_view,
    "/reminders": reminders_view,
    "/notes": notes_view,
    "/files": files_view,
}


def view_for(ctx: ToolContext, command: Command) -> View | None:
    fn = VIEWS.get(command.name)
    return fn(ctx) if fn else None
