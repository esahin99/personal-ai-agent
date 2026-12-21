"""Settings, read from environment variables (and a .env file) with sensible defaults."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path


def _env(name: str, default: str) -> str:
    return os.environ.get(name, default)


@dataclass
class Settings:
    model: str = field(default_factory=lambda: _env("AGENT_MODEL", "claude-opus-5-5"))
    # Opus 5.5 always thinks; effort is the knob for how hard. Default there is "medium".
    effort: str = field(default_factory=lambda: _env("AGENT_EFFORT", "medium"))
    max_tokens: int = 16000
    # Model calls allowed for one user request before the agent stops and reports back.
    max_steps: int = field(default_factory=lambda: int(_env("AGENT_MAX_STEPS", "15")))
    # Which tool calls need a human yes first:
    #   never  - run everything (used by the eval harness)
    #   risky  - only calls that delete or overwrite something (default)
    #   writes - every call that changes anything
    approval: str = field(default_factory=lambda: _env("AGENT_APPROVAL", "risky"))
    data_dir: Path = field(
        default_factory=lambda: Path(_env("AGENT_DATA_DIR", "~/.personal-agent")).expanduser()
    )
    timezone: str = field(default_factory=lambda: _env("AGENT_TIMEZONE", "Europe/Berlin"))
    web: bool = field(default_factory=lambda: _env("AGENT_WEB", "1") != "0")
    # Lets evals and tests pin "now" so relative dates ("next Friday") are reproducible.
    now: datetime | None = None
    # Put saved notes (preferences, rules, facts) in front of each request.
    recall_notes: bool = field(default_factory=lambda: _env("AGENT_RECALL", "1") != "0")
    # Put the date, upcoming events, open tasks and reminders in front of each request.
    show_state: bool = field(default_factory=lambda: _env("AGENT_STATE", "1") != "0")
    trace_dir: Path | None = None
    # Reminders go to Telegram when both are set (see docs/REMINDERS.md).
    telegram_token: str = field(default_factory=lambda: _env("TELEGRAM_BOT_TOKEN", ""))
    telegram_chat_id: str = field(default_factory=lambda: _env("TELEGRAM_CHAT_ID", ""))

    @property
    def telegram_configured(self) -> bool:
        return bool(self.telegram_token and self.telegram_chat_id)

    @property
    def db_path(self) -> Path:
        return self.data_dir / "agent.db"

    @property
    def workspace(self) -> Path:
        return self.data_dir / "workspace"
