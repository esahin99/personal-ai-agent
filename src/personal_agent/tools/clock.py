"""Current date and time, so the model can resolve "tomorrow" or "next Friday"."""

from __future__ import annotations

from .base import Tool, ToolContext


def get_current_datetime(ctx: ToolContext) -> dict:
    now = ctx.now()
    return {
        "datetime": now.isoformat(timespec="minutes"),
        "weekday": now.strftime("%A"),
        "timezone": ctx.settings.timezone,
    }


TOOLS = [
    Tool(
        "get_current_datetime",
        "Get the current date, time and weekday in the user's time zone. Call this before "
        "working out relative dates such as 'tomorrow' or 'next Friday'.",
        get_current_datetime,
    )
]
