"""All local tools, collected into a registry."""

from __future__ import annotations

from ..config import Settings
from ..storage import Store
from . import calendar, clock, files, notes, rag, reminders, tasks
from .base import Registry, Tool, ToolContext, ToolError, ToolOutcome

__all__ = ["Registry", "Tool", "ToolContext", "ToolError", "ToolOutcome", "build_registry"]


def build_registry(settings: Settings, store: Store | None = None) -> Registry:
    store = store or Store(settings.db_path)
    tools = (
        clock.TOOLS + tasks.TOOLS + calendar.TOOLS + reminders.TOOLS + notes.TOOLS + files.TOOLS
    )
    if rag.status()[0]:  # installed, with its extras and a built index
        tools += rag.TOOLS
    return Registry(tools, ToolContext(store, settings))
