"""Optional bridge to the German bureaucracy RAG assistant (a separate project).

Installed alongside this agent, it gives the agent a tool that answers questions about
visas, Anmeldung and taxes from official sources, with citations.
"""

from __future__ import annotations

from functools import lru_cache

from .base import Tool, ToolContext


@lru_cache(maxsize=1)
def _pipeline():
    from bureaucracy_rag.pipeline import RagPipeline

    return RagPipeline.from_settings()


def ask_bureaucracy(ctx: ToolContext, question: str) -> dict:
    answer = _pipeline().ask(question)
    return {
        "answer": answer.text,
        "sources": [{"title": c.title, "url": c.url, "quote": c.quote} for c in answer.citations],
    }


def available() -> bool:
    try:
        import bureaucracy_rag  # noqa: F401
    except ImportError:
        return False
    return True


TOOLS = [
    Tool(
        "ask_german_bureaucracy",
        "Answer a question about German visas, residence permits, address registration "
        "(Anmeldung) or taxes from indexed official sources, with citations. Prefer this "
        "over web search for those topics.",
        ask_bureaucracy,
        {"question": {"type": "string"}},
        ["question"],
    )
]
