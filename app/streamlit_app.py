"""Web app: chat with the agent, watch each tool call, approve risky actions.

Run locally:  streamlit run app/streamlit_app.py

Public demo (AGENT_DEMO=1, see docs/DEPLOY.md): every visitor gets a fresh, temporary copy
of sample data; no web search, no Telegram; spending is capped by these settings:
  MAX_REQUESTS_PER_SESSION  requests one visitor may send (default 5)
  MAX_REQUESTS_PER_DAY      requests across all visitors per day (default 60)
  MAX_USD_PER_DAY           API spend across all visitors per day (default 1.00)
"""

from __future__ import annotations

import datetime as dt
import html
import json
import os
import sys
import tempfile
import threading
from pathlib import Path
from zoneinfo import ZoneInfo

import streamlit as st
from dotenv import load_dotenv

# Import the package from this checkout, not from site-packages: Streamlit Cloud reuses
# the installed copy when requirements.txt hasn't changed, so new modules would be missing.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from personal_agent import commands
from personal_agent.agent import Agent
from personal_agent.config import Settings
from personal_agent.demo import demo_world
from personal_agent.evaluation import setup_world
from personal_agent.events import (
    ApprovalRequired,
    AssistantText,
    Final,
    ServerToolCall,
    ServerToolResult,
    ToolCall,
    ToolResult,
)
from personal_agent.tools import build_registry

load_dotenv()
st.set_page_config(
    page_title="Personal Agent", page_icon="✦", layout="wide", initial_sidebar_state="collapsed"
)
st.html(f"<style>{(Path(__file__).parent / 'style.css').read_text(encoding='utf-8')}</style>")


def _secret(name: str, default: str = "") -> str:
    try:
        value = st.secrets.get(name)  # Streamlit Cloud
    except Exception:  # noqa: BLE001 - no secrets file locally
        value = None
    return str(value) if value is not None else os.environ.get(name, default)


DEMO = _secret("AGENT_DEMO") == "1"
PER_SESSION = int(_secret("MAX_REQUESTS_PER_SESSION", "5" if DEMO else "0"))
PER_DAY = int(_secret("MAX_REQUESTS_PER_DAY", "60" if DEMO else "0"))
USD_PER_DAY = float(_secret("MAX_USD_PER_DAY", "1.00" if DEMO else "0"))
REPO = "https://github.com/esahin99/personal-ai-agent"
EXAMPLES = [
    ("Rules from memory", "Book dinner with Ali on Sunday at 7pm."),
    ("Scheduling", "Find a free hour tomorrow after 10am for a call with my landlord."),
    ("Reminders", "Remind me the day before my interview to print my CV."),
    ("Planning", "What's on this week? Write a short plan into week-plan.md."),
]
TOOL_ICONS = {
    "task": "☑",
    "event": "◷",
    "calendar": "◷",
    "note": "✎",
    "reminder": "⏰",
    "file": "▤",
    "datetime": "◔",
    "web": "◍",
    "bureaucracy": "§",
}


@st.cache_resource
def _daily() -> dict:
    """Shared by all visitors of this app instance: {date: {"requests": n, "usd": x}}."""
    return {"lock": threading.RLock()}


def _today_usage() -> dict:
    daily = _daily()
    with daily["lock"]:
        return daily.setdefault(dt.date.today().isoformat(), {"requests": 0, "usd": 0.0})


def _limit_message(ss) -> str | None:
    usage = _today_usage()
    if PER_SESSION and ss.requests >= PER_SESSION:
        return (
            f"That's the {PER_SESSION} requests this demo allows per visitor. Thanks for "
            f'trying it! The code is on <a href="{REPO}" target="_blank">GitHub</a> if you '
            "want to run it yourself."
        )
    if (PER_DAY and usage["requests"] >= PER_DAY) or (USD_PER_DAY and usage["usd"] >= USD_PER_DAY):
        return "The demo has reached today's limit. Please come back tomorrow."
    return None


def _record_cost(usd: float) -> None:
    daily = _daily()
    with daily["lock"]:
        _today_usage()["usd"] += usd


def _new_agent() -> Agent:
    import anthropic

    settings = Settings()
    if DEMO:
        # A private, throwaway world per visitor; cheap and safe settings.
        settings.data_dir = Path(tempfile.mkdtemp(prefix="agent-demo-"))
        settings.web = False
        settings.effort = _secret("AGENT_EFFORT", "low")
        settings.max_steps = 8
        settings.approval = "risky"
        settings.telegram_token = settings.telegram_chat_id = ""
    registry = build_registry(settings)
    if DEMO:
        setup_world(registry.ctx, demo_world(dt.datetime.now(ZoneInfo(settings.timezone))))
    return Agent(anthropic.Anthropic(api_key=_secret("ANTHROPIC_API_KEY")), registry, settings)


def _state():
    ss = st.session_state
    if "agent" not in ss:
        ss.agent = _new_agent()
        ss.history = []  # {"role", "text", "steps": [dict], "meta": [str]}
        ss.seen = _snapshot(ss.agent)  # ids that existed before the last request
        ss.requests = 0
    return ss


def _short(value: object, limit: int = 160) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def esc(value: object) -> str:
    return html.escape(str(value), quote=True)


def _icon(name: str) -> str:
    return next((icon for key, icon in TOOL_ICONS.items() if key in name), "◆")


# ---------- Agent run: record steps as data, render them as a timeline ----------


def _consume(events, turn: dict, live) -> None:
    """Run the agent, updating the live timeline after every event."""
    narration = ""  # text the model writes before a tool call ("Let me check…")
    steps = turn["steps"]
    for event in events:
        if isinstance(event, ToolCall | ServerToolCall) and narration.strip():
            steps.append({"kind": "thought", "text": _short(narration, 240)})
            narration = ""
        if isinstance(event, ToolCall):
            args = ", ".join(f"{k}={_short(v, 40)}" for k, v in event.input.items())
            steps.append(
                {
                    "kind": "tool",
                    "id": event.id,
                    "name": event.name,
                    "args": args,
                    "result": "",
                    "status": "running",
                }
            )
        elif isinstance(event, ServerToolCall):
            steps.append(
                {
                    "kind": "tool",
                    "id": "",
                    "name": event.name,
                    "args": _short(event.input, 80),
                    "result": "",
                    "status": "running",
                }
            )
        elif isinstance(event, ToolResult | ServerToolResult):
            step = next(
                (
                    s
                    for s in reversed(steps)
                    if s.get("status") == "running"
                    and (not isinstance(event, ToolResult) or s["id"] == event.id)
                ),
                None,
            )
            if step:
                content = event.content if isinstance(event, ToolResult) else event.summary
                step["result"] = _short(content, 150)
                step["status"] = (
                    "declined"
                    if getattr(event, "declined", False)
                    else "error"
                    if event.is_error
                    else "ok"
                )
        elif isinstance(event, AssistantText):
            narration += event.text
        elif isinstance(event, ApprovalRequired):
            for s in steps:
                if s.get("status") == "running" and any(c.id == s["id"] for c in event.calls):
                    s["status"] = "waiting"
            live.html(timeline_html(steps, open_=True))
            return
        elif isinstance(event, Final):
            _record_cost(event.cost)
            turn["text"] = event.text
            turn["meta"] = [f"{event.steps} steps", f"{event.seconds:.0f} s", f"${event.cost:.3f}"]
        live.html(timeline_html(steps, open_=True, working=not turn["text"]))


def timeline_html(
    steps: list[dict], open_: bool = False, working: bool = False, meta: list[str] | None = None
) -> str:
    rows = []
    for s in steps:
        if s["kind"] == "thought":
            rows.append(
                f'<div class="tl-row tl-thought"><div class="tl-dot">…</div>'
                f'<div class="tl-body">{esc(s["text"])}</div></div>'
            )
            continue
        status = s["status"]
        label = {
            "ok": "",
            "error": "error",
            "declined": "declined",
            "waiting": "needs approval",
            "running": "running",
        }[status]
        badge = f'<span class="tl-badge tl-{status}">{label}</span>' if label else ""
        result = f'<div class="tl-result">{esc(s["result"])}</div>' if s["result"] else ""
        rows.append(
            f'<div class="tl-row tl-{status}"><div class="tl-dot">{_icon(s["name"])}</div>'
            f'<div class="tl-body"><div class="tl-call"><code>{esc(s["name"])}</code>'
            f'<span class="tl-args">{esc(s["args"])}</span>{badge}</div>{result}</div></div>'
        )
    if working:
        rows.append(
            '<div class="tl-row tl-working"><div class="tl-dot"><span class="pulse">'
            '</span></div><div class="tl-body">Working…</div></div>'
        )
    tools = sum(1 for s in steps if s["kind"] == "tool")
    summary = f"{tools} tool call{'' if tools == 1 else 's'}"
    if meta:
        summary += "".join(f'<span class="pill">{esc(m)}</span>' for m in meta)
    return (
        f'<details class="timeline"{" open" if open_ else ""}><summary>{summary}</summary>'
        f'<div class="tl">{"".join(rows)}</div></details>'
    )


# ---------- The "your week" panel ----------


def _snapshot(agent: Agent) -> dict[str, set[int]]:
    store = agent.registry.ctx.store
    return {
        t: {r["id"] for r in store.query(f"SELECT id FROM {t}")}
        for t in ("tasks", "events", "notes", "reminders")
    }


def _local(agent: Agent, value: str) -> dt.datetime:
    tz = ZoneInfo(agent.settings.timezone)
    d = dt.datetime.fromisoformat(value)
    return (d if d.tzinfo else d.replace(tzinfo=tz)).astimezone(tz)


def world_html(agent: Agent, seen: dict[str, set[int]]) -> str:
    store = agent.registry.ctx.store
    now = dt.datetime.now(ZoneInfo(agent.settings.timezone))

    def new(table: str, row: dict) -> str:
        return ' <span class="new">new</span>' if row["id"] not in seen.get(table, set()) else ""

    # Calendar, grouped by day
    days: dict[str, list[str]] = {}
    for e in store.query("SELECT * FROM events ORDER BY start"):
        start, end = _local(agent, e["start"]), _local(agent, e["end"])
        if end < now:
            continue
        where = f'<span class="muted"> · {esc(e["location"])}</span>' if e["location"] else ""
        days.setdefault(start.strftime("%a %d %b"), []).append(
            f'<div class="ev"><span class="ev-time">{start:%H:%M}</span>'
            f'<span class="ev-title">{esc(e["title"])}{where}{new("events", e)}</span></div>'
        )
    cal = "".join(f'<div class="day">{esc(d)}</div>{"".join(rows)}' for d, rows in days.items())

    tasks_rows = []
    for t in store.query("SELECT * FROM tasks ORDER BY done, due IS NULL, due, id"):
        due = ""
        if t["due"]:
            overdue = not t["done"] and t["due"] < now.date().isoformat()
            due = (
                f'<span class="chip{" chip-red" if overdue else ""}">'
                f"{dt.date.fromisoformat(t['due']):%d %b}</span>"
            )
        prio = '<span class="prio" title="high priority"></span>' if t["priority"] == "high" else ""
        tasks_rows.append(
            f'<div class="task{" done" if t["done"] else ""}"><span class="box"></span>'
            f'<span class="task-title">{prio}{esc(t["title"])}{new("tasks", t)}</span>{due}</div>'
        )

    rem_rows = [
        f'<div class="rem"><span class="chip chip-gold">'
        f"{_local(agent, r['remind_at']):%d %b %H:%M}</span>"
        f"<span>{esc(r['message'])}{new('reminders', r)}</span></div>"
        for r in store.query(
            "SELECT * FROM reminders WHERE sent_at IS NULL AND cancelled = 0 ORDER BY remind_at"
        )
    ]
    note_rows = [
        f'<div class="note"><b>{esc(n["title"])}</b>{new("notes", n)}'
        f"<span>{esc(_short(n['body'], 110))}</span></div>"
        for n in store.query("SELECT * FROM notes ORDER BY id DESC LIMIT 8")
    ]

    def card(title: str, body: str, empty: str, extra: str = "") -> str:
        return (
            f'<div class="card"><div class="card-head">{title}</div>'
            f"{body or f'<div class=muted>{empty}</div>'}{extra}</div>"
        )

    rem_note = (
        '<div class="hint">Demo: nothing is sent. Self-hosted, these arrive on Telegram.</div>'
        if DEMO and rem_rows
        else ""
    )
    return (
        '<div class="world"><div class="section-label">Your week '
        '<span class="live"><span class="dot"></span>live</span></div>'
        + card("Calendar", cal, "Nothing coming up")
        + card("Tasks", "".join(tasks_rows), "No tasks")
        + card("Reminders", "".join(rem_rows), "None scheduled", rem_note)
        + card("Notes · memory", "".join(note_rows), "No notes")
        + "</div>"
    )


def notice(text: str, kind: str = "info") -> None:
    st.html(f'<div class="notice notice-{kind}">{text}</div>')


# ---------- Page ----------


def hero() -> None:
    st.html(
        """
<div class="hero">
  <div class="eyebrow"><span class="dot"></span>An AI agent that uses tools to get things done</div>
  <h1>Personal <span class="accent">Agent</span></h1>
  <p class="lede">Ask in plain words. It plans the steps, works your calendar, tasks,
  reminders and notes, and asks before it deletes anything.</p>
  <div class="stats">
    <div class="stat"><b>21</b><span>tools</span></div>
    <div class="stat"><b>20 / 20</b><span>eval tasks passed</span></div>
    <div class="stat"><b>Asks first</b><span>before deleting data</span></div>
    <div class="stat"><b>Telegram</b><span>real reminders</span></div>
  </div>
</div>
"""
    )


def footer() -> None:
    st.html(
        f"""
<div class="footer">
  <div class="stack">
    <span>Claude Opus 5.5</span><span>hand-written agent loop</span>
    <span>strict tool schemas</span><span>human approval</span><span>state-based evals</span>
  </div>
  <p>Demo data is made up and private to you; it resets when you leave.
  · <a href="{REPO}" target="_blank" rel="noopener">Source code on GitHub</a></p>
</div>
"""
    )


CHIPS = ["/today", "/events", "/tasks", "/reminders", "/notes", "/files", "/help"]


def view_html(view: commands.View) -> str:
    """A slash command's result as a table card."""
    head = "".join(f"<th>{esc(c)}</th>" for c in view.columns)
    rows = "".join(
        f'<tr class="{flag}">' + "".join(f"<td>{esc(c)}</td>" for c in row) + "</tr>"
        for row, flag in view.flagged()
    )
    body = (
        f'<div class="cmd-scroll"><table class="cmd-table"><thead><tr>{head}</tr></thead>'
        f"<tbody>{rows}</tbody></table></div>"
        if view.rows
        else f'<div class="muted">{esc(view.empty)}</div>'
    )
    foot = f'<div class="cmd-foot">{esc(view.footnote)}</div>' if view.footnote else ""
    count = f'<span class="cmd-count">{len(view.rows)}</span>' if view.rows else ""
    return f'<div class="cmd-title">{esc(view.title)}{count}</div>{body}{foot}'


def run_command(ss, agent: Agent, text: str) -> None:
    """Answer a slash command locally: no model call, and it doesn't count toward the limits."""
    command = commands.find(text)
    if command and command.name == "/reset":
        ss.agent = Agent(agent.client, agent.registry, agent.settings)
        ss.history = [{"role": "command", "text": "/reset", "html": (
            '<div class="cmd-title">New conversation</div><div class="muted">The agent has '
            "forgotten the chat so far. Your calendar, tasks, notes and reminders are kept."
            "</div>")}]
        return
    if command is None or command.cli_only:
        card = f'<div class="muted">{esc(commands.suggest(text))}</div>'
    elif command.name == "/help":
        card = view_html(commands.help_view(cli=False))
    elif command.name == "/cost":
        u = agent.usage
        card = view_html(commands.View("This conversation", ["", ""], [
            ["Cost", f"${u.cost(agent.settings.model):.3f}"],
            ["Input tokens", f"{u.input_tokens:,}"],
            ["Cached input tokens", f"{u.cache_read_input_tokens:,}"],
            ["Output tokens", f"{u.output_tokens:,}"],
        ]))
    else:
        card = view_html(commands.view_for(agent.registry.ctx, command))
    ss.history.append({"role": "command", "text": text.strip(), "html": card})


def command_bar() -> str | None:
    """Chips for the slash commands; returns the one clicked."""
    clicked = None
    with st.container(key="commands"):
        st.html('<div class="section-label">Commands <span class="cmd-hint">instant, no AI '
                "cost · or type them in the box</span></div>")
        for col, name in zip(st.columns(len(CHIPS)), CHIPS, strict=True):
            if col.button(name, key=f"cmd-{name[1:]}", use_container_width=True):
                clicked = name
    return clicked


def render_history(ss) -> None:
    for i, turn in enumerate(ss.history):
        if turn["role"] == "command":
            st.html(f'<div class="msg-user"><div class="bubble cmd-bubble">{esc(turn["text"])}'
                    f'</div></div><div class="cmd-card">{turn["html"]}</div>')
            continue
        if turn["role"] == "user":
            st.html(f'<div class="msg-user"><div class="bubble">{esc(turn["text"])}</div></div>')
            continue
        with st.container(key=f"answer-{i}"):
            st.html('<div class="agent-label"><span class="spark">✦</span>Agent</div>')
            if turn["steps"]:
                latest = i == len(ss.history) - 1  # show the newest run's steps expanded
                st.html(timeline_html(turn["steps"], open_=latest, meta=turn.get("meta")))
            if turn.get("text"):
                st.markdown(turn["text"])


def approval(ss, agent: Agent) -> None:
    with st.container(key="approval"):
        st.html(
            '<div class="approval-head"><span class="warn">!</span><div><b>Your approval '
            "is needed</b><span>The agent wants to delete or overwrite something. Untick "
            "what it shouldn’t do.</span></div></div>"
        )
        decisions = {
            call.id: st.checkbox(
                f"`{call.name}` {_short(call.input, 160)}", value=True, key=f"ok-{call.id}"
            )
            for call in agent.pending
        }
        go_col, no_col, _ = st.columns([1.3, 1, 2])
        go = go_col.button("Approve selected", type="primary", use_container_width=True)
        stop = no_col.button("Decline all", use_container_width=True)
    if go or stop:
        turn = ss.history[-1]
        live = st.empty()
        _consume(agent.resolve(decisions if go else {}), turn, live)
        st.rerun()


def main() -> None:
    if not _secret("ANTHROPIC_API_KEY"):
        st.error("Set ANTHROPIC_API_KEY (in .env, or in the app's secrets on Streamlit Cloud).")
        st.stop()
    ss = _state()
    agent: Agent = ss.agent

    hero()
    chat_col, world_col = st.columns([1.55, 1], gap="large")
    with world_col:
        st.html(world_html(agent, ss.seen))
        files = sorted(p for p in agent.registry.ctx.workspace.rglob("*") if p.is_file())
        if files:
            with st.container(key="files"):
                st.html('<div class="card-head files-head">Files the agent wrote</div>')
                for p in files:
                    st.download_button(
                        f"↓  {p.name}",
                        p.read_bytes(),
                        file_name=p.name,
                        key=f"file-{p}",
                        use_container_width=True,
                    )
        if ss.history and st.button(
            "↺  Start over with fresh data", key="reset", use_container_width=True
        ):
            for key in ("agent", "history", "requests", "seen"):
                st.session_state.pop(key, None)
            st.rerun()

    with chat_col:
        chat(ss, agent)
    footer()


def chat(ss, agent: Agent) -> None:
    if not ss.history:
        with st.container(key="examples"):
            st.html('<div class="section-label">Try an example</div>')
            rows = [EXAMPLES[:2], EXAMPLES[2:]]
            for row in rows:
                for col, (topic, ex) in zip(st.columns(2), row, strict=True):
                    if col.button(
                        f"**{topic}**\n\n{ex}", key=f"ex-{topic}", use_container_width=True
                    ):
                        ss.queued = ex
                        st.rerun()
        if DEMO:
            notice(
                "The sample week on the right is made up and only you see it. Watch it "
                "change as the agent works."
            )
    else:
        render_history(ss)
    if agent.pending:
        approval(ss, agent)
        return

    clicked = command_bar()
    prompt = st.chat_input("Ask anything, or type / for a command…")
    prompt = clicked or prompt or ss.pop("queued", None)
    if not prompt:
        return
    if prompt.strip().startswith("/"):
        run_command(ss, agent, prompt)
        st.rerun()
    limit = _limit_message(ss)
    if limit:
        notice(limit)
        return
    ss.requests += 1
    with _daily()["lock"]:
        _today_usage()["requests"] += 1
    ss.seen = _snapshot(agent)
    ss.history.append({"role": "user", "text": prompt})
    st.html(f'<div class="msg-user"><div class="bubble">{esc(prompt)}</div></div>')
    turn = {"role": "assistant", "text": "", "steps": [], "meta": []}
    ss.history.append(turn)
    live = st.empty()
    live.html(timeline_html([], open_=True, working=True))
    try:
        _consume(agent.ask(prompt), turn, live)
    except Exception as exc:  # noqa: BLE001 - show API errors instead of crashing
        turn["text"] = f"Something went wrong: {exc}"
    st.rerun()


main()
