"""A to-do list: add, list, update, complete and delete tasks."""

from __future__ import annotations

from datetime import date

from .base import RISKY, WRITE, Tool, ToolContext, ToolError

PRIORITIES = ["low", "normal", "high"]


def _check_date(value: str | None) -> str | None:
    if value is None:
        return None
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError as exc:
        raise ToolError(f"Dates must be YYYY-MM-DD, got {value!r}") from exc


def _task(ctx: ToolContext, task_id: int) -> dict:
    row = ctx.store.get("tasks", task_id)
    if row is None:
        raise ToolError(f"No task with id {task_id}. Call list_tasks to see the ids.")
    row["done"] = bool(row["done"])
    return row


def add_task(
    ctx: ToolContext, title: str, due: str | None = None, priority: str = "normal",
    notes: str = "",
) -> dict:
    cur = ctx.store.execute(
        "INSERT INTO tasks (title, due, priority, notes) VALUES (?, ?, ?, ?)",
        (title.strip(), _check_date(due), priority, notes),
    )
    return _task(ctx, cur.lastrowid)


def list_tasks(ctx: ToolContext, status: str = "open", due_before: str | None = None) -> dict:
    sql, params = "SELECT * FROM tasks WHERE 1=1", []
    if status == "open":
        sql += " AND done = 0"
    elif status == "done":
        sql += " AND done = 1"
    if due_before:
        sql += " AND due IS NOT NULL AND due <= ?"
        params.append(_check_date(due_before))
    sql += " ORDER BY due IS NULL, due, id"
    rows = ctx.store.query(sql, tuple(params))
    for r in rows:
        r["done"] = bool(r["done"])
    return {"count": len(rows), "tasks": rows}


def update_task(
    ctx: ToolContext, task_id: int, title: str | None = None, due: str | None = None,
    priority: str | None = None, notes: str | None = None,
) -> dict:
    _task(ctx, task_id)
    changes = {"title": title, "due": _check_date(due), "priority": priority, "notes": notes}
    changes = {k: v for k, v in changes.items() if v is not None}
    if not changes:
        raise ToolError("Nothing to update: pass at least one field.")
    sets = ", ".join(f"{k} = ?" for k in changes)
    ctx.store.execute(f"UPDATE tasks SET {sets} WHERE id = ?", (*changes.values(), task_id))
    return _task(ctx, task_id)


def complete_task(ctx: ToolContext, task_id: int) -> dict:
    _task(ctx, task_id)
    ctx.store.execute("UPDATE tasks SET done = 1 WHERE id = ?", (task_id,))
    return _task(ctx, task_id)


def delete_task(ctx: ToolContext, task_id: int) -> dict:
    task = _task(ctx, task_id)
    ctx.store.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
    return {"deleted": task}


_ID = {"task_id": {"type": "integer", "description": "The task's id from list_tasks."}}
_DATE = {"type": "string", "description": "Due date as YYYY-MM-DD."}
_PRIORITY = {"type": "string", "enum": PRIORITIES}

TOOLS = [
    Tool(
        "add_task",
        "Add a task to the user's to-do list. Returns the new task with its id.",
        add_task,
        {
            "title": {"type": "string", "description": "Short, actionable title."},
            "due": _DATE,
            "priority": _PRIORITY,
            "notes": {"type": "string", "description": "Details, links or context."},
        },
        ["title"],
        risk=WRITE,
    ),
    Tool(
        "list_tasks",
        "List tasks, sorted by due date. Use it to find task ids or check what is planned.",
        list_tasks,
        {
            "status": {"type": "string", "enum": ["open", "done", "all"]},
            "due_before": {"type": "string", "description": "Only tasks due on or before "
                           "this date (YYYY-MM-DD)."},
        },
    ),
    Tool(
        "update_task",
        "Change a task's title, due date, priority or notes. Omitted fields stay the same.",
        update_task,
        {**_ID, "title": {"type": "string"}, "due": _DATE, "priority": _PRIORITY,
         "notes": {"type": "string"}},
        ["task_id"],
        risk=WRITE,
        strict=False,
    ),
    Tool("complete_task", "Mark a task as done.", complete_task, _ID, ["task_id"], risk=WRITE),
    Tool(
        "delete_task",
        "Delete a task permanently. Prefer complete_task for finished work.",
        delete_task, _ID, ["task_id"], risk=RISKY,
    ),
]
