"""Tool definitions, the context tools run in, and the registry that dispatches calls."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from ..config import Settings
from ..storage import Store

# How much a call can change. "risky" means it deletes or overwrites something.
READ, WRITE, RISKY = "read", "write", "risky"


class ToolError(Exception):
    """A problem the model can fix (bad id, file not found). Sent back as an error result."""


@dataclass
class ToolContext:
    store: Store
    settings: Settings

    @property
    def workspace(self) -> Path:
        self.settings.workspace.mkdir(parents=True, exist_ok=True)
        return self.settings.workspace

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.settings.timezone)

    def now(self) -> datetime:
        if self.settings.now is not None:
            now = self.settings.now
            return now if now.tzinfo else now.replace(tzinfo=self.tz)
        return datetime.now(self.tz)


@dataclass
class Tool:
    name: str
    description: str
    func: Callable[..., Any]
    properties: dict[str, Any] = field(default_factory=dict)
    required: list[str] = field(default_factory=list)
    # Either a fixed level or a function of (ctx, input), e.g. write_file is only
    # risky when it would overwrite an existing file.
    risk: str | Callable[[ToolContext, dict[str, Any]], str] = READ
    # Strict mode guarantees the input matches the schema, but the API caps the optional
    # parameters across all strict tools (24), so tools with many optional fields opt out
    # and are checked in run() instead.
    strict: bool = True

    def schema(self) -> dict[str, Any]:
        schema: dict[str, Any] = {
            "name": self.name,
            "description": self.description,
            "input_schema": {
                "type": "object",
                "properties": self.properties,
                "required": self.required,
                "additionalProperties": False,
            },
        }
        if self.strict:
            schema["strict"] = True
        return schema

    def optional_count(self) -> int:
        return len(set(self.properties) - set(self.required))

    def risk_of(self, ctx: ToolContext, tool_input: dict[str, Any]) -> str:
        return self.risk(ctx, tool_input) if callable(self.risk) else self.risk


@dataclass
class ToolOutcome:
    content: str
    is_error: bool = False


class Registry:
    def __init__(self, tools: list[Tool], ctx: ToolContext) -> None:
        self.tools = {t.name: t for t in tools}
        self.ctx = ctx

    def schemas(self) -> list[dict[str, Any]]:
        return [t.schema() for t in self.tools.values()]

    def needs_approval(self, name: str, tool_input: dict[str, Any]) -> bool:
        mode = self.ctx.settings.approval
        tool = self.tools.get(name)
        if tool is None or mode == "never":
            return False
        risk = tool.risk_of(self.ctx, tool_input)
        if mode == "writes":
            return risk in (WRITE, RISKY)
        return risk == RISKY

    def run(self, name: str, tool_input: dict[str, Any]) -> ToolOutcome:
        tool = self.tools.get(name)
        if tool is None:
            return ToolOutcome(f"Unknown tool: {name}", is_error=True)
        unknown = set(tool_input) - set(tool.properties)
        missing = set(tool.required) - set(tool_input)
        if unknown or missing:
            return ToolOutcome(
                f"Invalid input for {name}: unknown {sorted(unknown)}, missing {sorted(missing)}",
                is_error=True,
            )
        try:
            result = tool.func(self.ctx, **tool_input)
        except ToolError as exc:
            return ToolOutcome(str(exc), is_error=True)
        except Exception as exc:  # noqa: BLE001 - report any failure to the model
            return ToolOutcome(f"{type(exc).__name__}: {exc}", is_error=True)
        if isinstance(result, str):
            return ToolOutcome(result)
        return ToolOutcome(json.dumps(result, ensure_ascii=False, default=str))
