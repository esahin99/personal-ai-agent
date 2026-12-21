"""Read and write text files, confined to the agent's workspace folder."""

from __future__ import annotations

from pathlib import Path

from .base import READ, RISKY, WRITE, Tool, ToolContext, ToolError

MAX_READ_CHARS = 50_000


def resolve_path(ctx: ToolContext, path: str) -> Path:
    """Map a workspace-relative path to disk, refusing anything outside the workspace."""
    root = ctx.workspace.resolve()
    target = (root / path).resolve()
    if not target.is_relative_to(root):
        raise ToolError(f"{path!r} is outside the workspace.")
    return target


def list_files(ctx: ToolContext, folder: str = ".") -> dict:
    base = resolve_path(ctx, folder)
    if not base.is_dir():
        raise ToolError(f"No folder {folder!r} in the workspace.")
    root = ctx.workspace.resolve()
    files = [
        {"path": str(p.relative_to(root)), "bytes": p.stat().st_size}
        for p in sorted(base.rglob("*")) if p.is_file()
    ]
    return {"count": len(files), "files": files[:200]}


def read_file(ctx: ToolContext, path: str) -> str:
    target = resolve_path(ctx, path)
    if not target.is_file():
        raise ToolError(f"No file {path!r}. Call list_files to see what exists.")
    text = target.read_text(encoding="utf-8", errors="replace")
    if len(text) > MAX_READ_CHARS:
        return text[:MAX_READ_CHARS] + f"\n\n[truncated: {len(text)} characters in total]"
    return text


def write_file(ctx: ToolContext, path: str, content: str, mode: str = "create") -> dict:
    target = resolve_path(ctx, path)
    if target.exists() and mode == "create":
        raise ToolError(f"{path!r} exists. Use mode 'overwrite' or 'append'.")
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a" if mode == "append" else "w", encoding="utf-8") as fh:
        fh.write(content)
    return {"path": path, "bytes": target.stat().st_size, "mode": mode}


def _write_risk(ctx: ToolContext, tool_input: dict) -> str:
    # Overwriting an existing file loses data, so that needs a yes from the user.
    try:
        exists = resolve_path(ctx, tool_input.get("path", "")).exists()
    except ToolError:
        return READ  # the call will fail anyway
    return RISKY if exists and tool_input.get("mode") == "overwrite" else WRITE


TOOLS = [
    Tool(
        "list_files", "List files in the workspace (or a folder inside it).", list_files,
        {"folder": {"type": "string"}},
    ),
    Tool(
        "read_file", "Read a text file from the workspace.", read_file,
        {"path": {"type": "string"}}, ["path"],
    ),
    Tool(
        "write_file",
        "Write a text or Markdown file in the workspace, e.g. a plan, a checklist or a draft. "
        "mode: create (fails if the file exists), overwrite or append.",
        write_file,
        {
            "path": {"type": "string", "description": "Relative path, e.g. plans/week.md"},
            "content": {"type": "string"},
            "mode": {"type": "string", "enum": ["create", "overwrite", "append"]},
        },
        ["path", "content"],
        risk=_write_risk,
    ),
]
