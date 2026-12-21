"""Notes the agent can save and search: the user's long-term memory."""

from __future__ import annotations

import re
from collections import Counter

from .base import RISKY, WRITE, Tool, ToolContext, ToolError

_WORD = re.compile(r"\w+", re.UNICODE)


def _tokens(text: str) -> list[str]:
    return [w.lower() for w in _WORD.findall(text)]


def save_note(ctx: ToolContext, title: str, body: str, tags: list[str] | None = None) -> dict:
    cur = ctx.store.execute(
        "INSERT INTO notes (title, body, tags) VALUES (?, ?, ?)",
        (title.strip(), body, ",".join(t.strip().lower() for t in tags or [])),
    )
    return ctx.store.get("notes", cur.lastrowid)


def search_notes(ctx: ToolContext, query: str, limit: int = 5) -> dict:
    """Keyword search: rank notes by how many query words they contain, title words x2."""
    terms = set(_tokens(query))
    scored = []
    for note in ctx.store.query("SELECT * FROM notes"):
        counts = Counter(_tokens(note["body"] + " " + note["tags"]))
        counts.update({w: 2 for w in _tokens(note["title"])})
        score = sum(counts[t] for t in terms)
        if score or not terms:
            scored.append((score, note))
    scored.sort(key=lambda pair: (-pair[0], -pair[1]["id"]))
    notes = [n for _, n in scored[: max(1, min(limit, 20))]]
    return {"count": len(notes), "notes": notes}


def update_note(
    ctx: ToolContext, note_id: int, title: str | None = None, body: str | None = None
) -> dict:
    note = ctx.store.get("notes", note_id)
    if note is None:
        raise ToolError(f"No note with id {note_id}. Call search_notes to find it.")
    ctx.store.execute(
        "UPDATE notes SET title = ?, body = ? WHERE id = ?",
        (title or note["title"], note["body"] if body is None else body, note_id),
    )
    return ctx.store.get("notes", note_id)


def recall(ctx: ToolContext, text: str, max_chars: int = 3000) -> str:
    """Saved notes to show the model before it acts on a request.

    Searching is a tool call the model has to think of; a rule like "never on Sundays"
    shares no words with "book dinner on the 10th", so it would never be found. A personal
    agent's notes are small, so we put them in context: all of them when they fit,
    otherwise the best keyword matches first, then the newest.
    """
    terms = set(_tokens(text))
    notes = ctx.store.query("SELECT * FROM notes ORDER BY id DESC")

    def score(note: dict) -> int:
        words = set(_tokens(f"{note['title']} {note['body']} {note['tags']}"))
        return len(terms & words)

    lines, used = [], 0
    for note in sorted(notes, key=score, reverse=True):
        line = f"- [note {note['id']}] {note['title']}: {note['body']}"
        if used + len(line) > max_chars:
            continue
        lines.append(line)
        used += len(line)
    return "\n".join(lines)


def delete_note(ctx: ToolContext, note_id: int) -> dict:
    note = ctx.store.get("notes", note_id)
    if note is None:
        raise ToolError(f"No note with id {note_id}.")
    ctx.store.execute("DELETE FROM notes WHERE id = ?", (note_id,))
    return {"deleted": note}


TOOLS = [
    Tool(
        "save_note",
        "Save a note for later: facts about the user, decisions, research results. "
        "Search notes before asking the user something they may have told you already.",
        save_note,
        {
            "title": {"type": "string"},
            "body": {"type": "string"},
            "tags": {"type": "array", "items": {"type": "string"}},
        },
        ["title", "body"],
        risk=WRITE,
    ),
    Tool(
        "search_notes",
        "Search saved notes by keywords. An empty query returns the newest notes.",
        search_notes,
        {"query": {"type": "string"}, "limit": {"type": "integer", "description": "Max 20."}},
        ["query"],
    ),
    Tool(
        "update_note",
        "Correct or replace a saved note when a fact has changed (e.g. a new address). "
        "Omitted fields stay the same.",
        update_note,
        {"note_id": {"type": "integer"}, "title": {"type": "string"}, "body": {"type": "string"}},
        ["note_id"],
        risk=WRITE,
        strict=False,
    ),
    Tool(
        "delete_note", "Delete a saved note.", delete_note,
        {"note_id": {"type": "integer"}}, ["note_id"], risk=RISKY,
    ),
]
