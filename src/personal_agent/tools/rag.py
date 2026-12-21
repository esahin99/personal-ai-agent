"""Optional bridge to the German bureaucracy RAG assistant (a separate project).

Installed alongside this agent, it gives the agent a tool that answers questions about
visas, Anmeldung and taxes from official sources, with citations.

Setup: `pip install -e "path/to/german-bureaucracy-rag[full]"` and build its index there
(`bureaucracy-rag ingest`). The index is found automatically in that checkout's `.chroma`
folder; set CHROMA_DIR to an absolute path to use another one.
"""

from __future__ import annotations

import importlib.util
import os
from functools import lru_cache
from pathlib import Path

from .base import Tool, ToolContext, ToolError


def available() -> bool:
    return importlib.util.find_spec("bureaucracy_rag") is not None


def chroma_dir() -> Path:
    """Where the RAG index is. The RAG project's default (.chroma) is relative to the
    working directory, which is wrong when the agent runs from its own folder, so look
    in the RAG checkout itself unless CHROMA_DIR is an absolute path."""
    configured = os.environ.get("CHROMA_DIR", "")
    if configured and Path(configured).expanduser().is_absolute():
        return Path(configured).expanduser()
    import bureaucracy_rag

    checkout = Path(bureaucracy_rag.__file__).resolve().parents[2]
    return checkout / (configured or ".chroma")


def status() -> tuple[bool, str]:
    """(ready, one-line explanation) for the startup banner."""
    if not available():
        return False, "not installed"
    missing = [m for m in ("chromadb", "sentence_transformers")
               if importlib.util.find_spec(m) is None]
    if missing:
        return False, (f"missing {', '.join(missing)}: "
                       'pip install -e "path/to/german-bureaucracy-rag[full]"')
    index = chroma_dir()
    if not index.is_dir():
        return False, f"no index at {index}: run `bureaucracy-rag ingest` in the RAG project"
    return True, f"index {index}"


@lru_cache(maxsize=1)
def _pipeline():
    from bureaucracy_rag.config import Settings
    from bureaucracy_rag.pipeline import RagPipeline

    ready, why = status()
    if not ready:
        raise ToolError(f"The German bureaucracy assistant isn't set up: {why}.")
    pipeline = RagPipeline.from_settings(Settings(chroma_dir=str(chroma_dir())))
    if pipeline.store.count() == 0:
        raise ToolError(f"The RAG index at {chroma_dir()} is empty: run `bureaucracy-rag "
                        "ingest` in the RAG project. Use web search meanwhile.")
    return pipeline


def ask_bureaucracy(ctx: ToolContext, question: str) -> dict:
    answer = _pipeline().ask(question)
    return {
        "answer": answer.text,
        "sources": [{"title": c.title, "url": c.url, "quote": c.quote} for c in answer.citations],
    }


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
