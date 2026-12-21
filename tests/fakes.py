"""A scripted stand-in for the Anthropic client, so tests run without an API key."""

from __future__ import annotations

from types import SimpleNamespace as NS
from typing import Any


def text(t: str) -> NS:
    return NS(type="text", text=t)


def tool_use(name: str, tool_input: dict[str, Any], id: str | None = None) -> NS:
    return NS(type="tool_use", id=id or f"toolu_{name}", name=name, input=tool_input)


def response(*content: NS, stop_reason: str | None = None, **usage: int) -> NS:
    if stop_reason is None:
        stop_reason = "tool_use" if any(b.type == "tool_use" for b in content) else "end_turn"
    return NS(
        content=list(content),
        stop_reason=stop_reason,
        usage=NS(
            input_tokens=usage.get("input_tokens", 100),
            output_tokens=usage.get("output_tokens", 20),
            cache_creation_input_tokens=0,
            cache_read_input_tokens=0,
            server_tool_use=None,
        ),
        container=None,
    )


class FakeClient:
    """Returns the scripted responses in order and records every request."""

    def __init__(self, responses: list[NS]) -> None:
        self.responses = list(responses)
        self.requests: list[dict[str, Any]] = []
        self.beta = NS(messages=NS(create=self._create))

    def _create(self, **kwargs: Any) -> NS:
        # Copy the message list: the agent keeps appending to the same object.
        self.requests.append({**kwargs, "messages": [dict(m) for m in kwargs["messages"]]})
        if not self.responses:
            raise AssertionError("The agent made more model calls than the test scripted")
        return self.responses.pop(0)
