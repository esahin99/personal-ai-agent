"""What the agent loop reports while it works. The CLI and the web app render these."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .pricing import Usage


@dataclass
class AssistantText:
    text: str


@dataclass
class ToolCall:
    id: str
    name: str
    input: dict[str, Any]
    needs_approval: bool = False


@dataclass
class ToolResult:
    id: str
    name: str
    content: str
    is_error: bool = False
    declined: bool = False
    seconds: float = 0.0


@dataclass
class ServerToolCall:
    """A tool Anthropic runs on its side (web search, web fetch)."""

    name: str
    input: dict[str, Any]


@dataclass
class ServerToolResult:
    name: str
    summary: str
    is_error: bool = False


@dataclass
class ApprovalRequired:
    """The loop is paused until the user approves or declines these calls."""

    calls: list[ToolCall]


@dataclass
class Final:
    text: str
    stop_reason: str
    steps: int
    usage: Usage = field(default_factory=Usage)
    cost: float = 0.0
    seconds: float = 0.0
    step_seconds: list[float] = field(default_factory=list)


Event = (
    AssistantText | ToolCall | ToolResult | ServerToolCall | ServerToolResult
    | ApprovalRequired | Final
)
