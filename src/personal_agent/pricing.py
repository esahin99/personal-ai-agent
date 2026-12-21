"""Token usage and cost accounting (USD per million tokens, first-party API prices)."""

from __future__ import annotations

from dataclasses import dataclass, fields

PRICES = {
    # model: (input, output, cache write (5 min), cache read)
    "claude-opus-5-5": (4.00, 20.00, 5.00, 0.20),
    "claude-sonnet-5-5": (2.00, 10.00, 2.50, 0.10),
    "claude-haiku-5-5": (0.10, 0.50, 0.125, 0.01),
}
WEB_SEARCH_PER_1K = 10.00


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_creation_input_tokens: int = 0
    cache_read_input_tokens: int = 0
    web_searches: int = 0

    @classmethod
    def from_response(cls, usage) -> Usage:
        if usage is None:
            return cls()
        server = getattr(usage, "server_tool_use", None)
        return cls(
            input_tokens=getattr(usage, "input_tokens", 0) or 0,
            output_tokens=getattr(usage, "output_tokens", 0) or 0,
            cache_creation_input_tokens=getattr(usage, "cache_creation_input_tokens", 0) or 0,
            cache_read_input_tokens=getattr(usage, "cache_read_input_tokens", 0) or 0,
            web_searches=(getattr(server, "web_search_requests", 0) or 0) if server else 0,
        )

    def __add__(self, other: Usage) -> Usage:
        return Usage(*(getattr(self, f.name) + getattr(other, f.name) for f in fields(self)))

    def cost(self, model: str) -> float:
        p_in, p_out, p_write, p_read = PRICES.get(model, PRICES["claude-opus-5-5"])
        tokens = (
            self.input_tokens * p_in
            + self.output_tokens * p_out
            + self.cache_creation_input_tokens * p_write
            + self.cache_read_input_tokens * p_read
        )
        return tokens / 1_000_000 + self.web_searches * WEB_SEARCH_PER_1K / 1000
