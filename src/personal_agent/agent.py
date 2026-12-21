"""The agent loop.

The model sees the user's request and a set of tools. Each step it either answers or
asks for tool calls; we run the calls, send back the results and repeat until it
answers, until a call needs the user's approval, or until the step limit.

The loop is written by hand (not the SDK's tool runner) so it can:
- pause for human approval before risky calls and resume later (the web app needs this),
- trace every step with latency, tokens and cost,
- stop cleanly at a step limit.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .config import Settings
from .events import (
    ApprovalRequired,
    AssistantText,
    Event,
    Final,
    ServerToolCall,
    ServerToolResult,
    ToolCall,
    ToolResult,
)
from .pricing import Usage
from .prompts import SYSTEM_PROMPT
from .tools import Registry
from .tools.notes import recall

# Server-side fallbacks: if the model declines a request, the API retries it on a
# fallback model inside the same call. Only some models accept the parameter.
FALLBACK_BETA = "server-side-fallback-2026-07-01"
FALLBACK_MODELS = {"claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5", "claude-fable-5-2"}

WEB_TOOLS = [
    {"type": "web_search_20260318", "name": "web_search", "max_uses": 5},
    {"type": "web_fetch_20260318", "name": "web_fetch", "max_uses": 5},
]
DECLINED = "The user declined this action. Do not retry it."


@dataclass
class StepRecord:
    step: int
    seconds: float
    stop_reason: str
    usage: dict[str, int]
    tool_calls: list[dict[str, Any]] = field(default_factory=list)


class Agent:
    def __init__(
        self,
        client: Any,
        registry: Registry,
        settings: Settings | None = None,
        system: str = SYSTEM_PROMPT,
    ) -> None:
        self.client = client
        self.registry = registry
        self.settings = settings or registry.ctx.settings
        self.system = system
        self.messages: list[dict[str, Any]] = []
        self.usage = Usage()  # whole conversation
        self.trace: list[StepRecord] = []
        self.pending: list[ToolCall] = []
        self._held: dict[str, dict[str, Any]] = {}
        self._order: list[str] = []
        self._container: str | None = None
        self._steps = 0
        self._turn_usage = Usage()
        self._turn_start = 0.0

    # ---- public API -------------------------------------------------------------

    def ask(self, text: str) -> Iterator[Event]:
        """Start a new user request and stream events until it finishes or pauses."""
        if self.pending:
            raise RuntimeError("Approve or decline the pending tool calls first.")
        blocks = [{"type": "text", "text": text}]
        memory = recall(self.registry.ctx, text) if self.settings.recall_notes else ""
        if memory:
            blocks.insert(0, {"type": "text", "text": (
                "<saved_notes>\nThe user's saved notes. Follow any rules and preferences "
                f"in them, and keep them up to date.\n{memory}\n</saved_notes>"
            )})
        last = self.messages[-1] if self.messages else None
        if last and last["role"] == "user":
            # The previous turn stopped right after tool results: merge, don't add a 2nd user turn.
            last["content"].extend(blocks)
        else:
            self.messages.append({"role": "user", "content": blocks})
        self._steps = 0
        self._turn_usage = Usage()
        self._turn_start = time.perf_counter()
        yield from self._loop()

    def resolve(self, decisions: dict[str, bool]) -> Iterator[Event]:
        """Run the approved pending calls, decline the others, and continue the loop."""
        if not self.pending:
            raise RuntimeError("Nothing is waiting for approval.")
        pending, self.pending = self.pending, []
        for call in pending:
            if decisions.get(call.id, False):
                result = self._execute(call)
            else:
                result = ToolResult(call.id, call.name, DECLINED, declined=True)
            yield result
            self._held[call.id] = _result_block(result)
        self._send_results()
        yield from self._loop()

    def run(
        self,
        text: str,
        approve: Callable[[list[ToolCall]], dict[str, bool]] | None = None,
        on_event: Callable[[Event], None] | None = None,
    ) -> Final:
        """Blocking helper: run a request to the end, asking `approve` when needed."""
        events = self.ask(text)
        while True:
            final = None
            for event in events:
                if on_event:
                    on_event(event)
                if isinstance(event, Final):
                    final = event
                elif isinstance(event, ApprovalRequired):
                    decisions = approve(event.calls) if approve else {}
                    events = self.resolve(decisions)
                    break
            else:
                assert final is not None
                return final

    def save_trace(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as fh:
            for record in self.trace:
                fh.write(json.dumps(record.__dict__, ensure_ascii=False, default=str) + "\n")

    # ---- the loop ---------------------------------------------------------------

    def _loop(self) -> Iterator[Event]:
        while self._steps < self.settings.max_steps:
            self._steps += 1
            started = time.perf_counter()
            response = self._call_model()
            usage = Usage.from_response(response.usage)
            self._turn_usage += usage
            self.usage += usage

            # Keep the full content (thinking, server tool blocks, tool_use) so the
            # next request continues exactly where this one left off.
            self.messages.append({"role": "assistant", "content": response.content})
            container = getattr(response, "container", None)
            if container is not None and getattr(container, "id", None):
                self._container = container.id

            calls: list[ToolCall] = []
            texts: list[str] = []
            for block in response.content:
                kind = getattr(block, "type", "")
                if kind == "text":
                    texts.append(block.text)
                    if block.text.strip():
                        yield AssistantText(block.text)
                elif kind == "server_tool_use":
                    yield ServerToolCall(block.name, dict(block.input or {}))
                elif kind.endswith("_tool_result") and kind != "tool_result":
                    yield _summarize_server_result(block)
                elif kind == "tool_use":
                    tool_input = dict(block.input or {})
                    needs = self.registry.needs_approval(block.name, tool_input)
                    calls.append(ToolCall(block.id, block.name, tool_input, needs))

            record = StepRecord(
                self._steps, round(time.perf_counter() - started, 3),
                response.stop_reason or "", usage.__dict__.copy(),
                [{"name": c.name, "input": c.input} for c in calls],
            )
            self.trace.append(record)

            if response.stop_reason == "pause_turn":
                continue  # a server tool hit its iteration limit; resend to resume
            if not calls:
                text = "".join(texts).strip()
                if response.stop_reason == "refusal":
                    text = text or "I can't help with that request."
                elif response.stop_reason == "max_tokens":
                    text += "\n\n[The reply hit the length limit and was cut off.]"
                yield self._final(text, response.stop_reason or "end_turn")
                return

            self._order = [c.id for c in calls]
            self._held = {}
            for call in calls:
                yield call
                if call.needs_approval:
                    self.pending.append(call)
                else:
                    result = self._execute(call)
                    yield result
                    self._held[call.id] = _result_block(result)
            if self.pending:
                yield ApprovalRequired(list(self.pending))
                return
            self._send_results()

        yield self._final(
            f"I stopped after {self.settings.max_steps} steps without finishing. "
            "Tell me to continue, or narrow the request.",
            "max_steps",
        )

    def _call_model(self) -> Any:
        tools = self.registry.schemas() + (WEB_TOOLS if self.settings.web else [])
        kwargs: dict[str, Any] = {
            "model": self.settings.model,
            "max_tokens": self.settings.max_tokens,
            # A fixed breakpoint after the system prompt: tools + system are the same for
            # every conversation, so even a brand-new request reads them from the cache.
            "system": [
                {"type": "text", "text": self.system, "cache_control": {"type": "ephemeral"}}
            ],
            "messages": self.messages,
            "tools": tools,
            "output_config": {"effort": self.settings.effort},
            # Cache the growing prefix (tools, system, history): each step re-reads it.
            "cache_control": {"type": "ephemeral"},
        }
        if self.settings.model in FALLBACK_MODELS:
            kwargs["betas"] = [FALLBACK_BETA]
            kwargs["fallbacks"] = "default"
        if self._container:
            kwargs["container"] = self._container
        return self.client.beta.messages.create(**kwargs)

    def _execute(self, call: ToolCall) -> ToolResult:
        started = time.perf_counter()
        outcome = self.registry.run(call.name, call.input)
        return ToolResult(
            call.id, call.name, outcome.content, outcome.is_error,
            seconds=round(time.perf_counter() - started, 3),
        )

    def _send_results(self) -> None:
        # All results go back in one user message, in the order the calls were made.
        blocks = [self._held[i] for i in self._order if i in self._held]
        self.messages.append({"role": "user", "content": blocks})
        self._held, self._order = {}, []

    def _final(self, text: str, stop_reason: str) -> Final:
        return Final(
            text=text,
            stop_reason=stop_reason,
            steps=self._steps,
            usage=self._turn_usage,
            cost=self._turn_usage.cost(self.settings.model),
            seconds=round(time.perf_counter() - self._turn_start, 2),
        )


def _result_block(result: ToolResult) -> dict[str, Any]:
    block: dict[str, Any] = {
        "type": "tool_result",
        "tool_use_id": result.id,
        "content": result.content,
    }
    if result.is_error:
        block["is_error"] = True
    return block


def _summarize_server_result(block: Any) -> ServerToolResult:
    kind = block.type
    name = kind.removesuffix("_tool_result")
    content = getattr(block, "content", None)
    # Server tool errors come back as an object with error_code, not as an exception.
    error = getattr(content, "error_code", None)
    if error:
        return ServerToolResult(name, f"error: {error}", is_error=True)
    if isinstance(content, list):  # web search: a list of results
        titles = [t for t in (getattr(r, "title", "") for r in content[:5]) if t]
        return ServerToolResult(name, f"{len(content)} results: " + "; ".join(titles))
    url = getattr(content, "url", None)
    return ServerToolResult(name, f"fetched {url}" if url else "done")
