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
import json
import os
import tempfile
import threading
from pathlib import Path
from zoneinfo import ZoneInfo

import streamlit as st
from dotenv import load_dotenv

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
st.set_page_config(page_title="Personal Agent", page_icon="🗂️", layout="wide")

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
    "Book dinner with Ali on Sunday at 7pm.",
    "Find a free hour tomorrow after 10am for a call with my landlord.",
    "Remind me the day before my interview to print my CV.",
    "What's on this week? Write a short plan into week-plan.md.",
]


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
        return (f"That's the {PER_SESSION} requests this demo allows per visitor. Thanks for "
                f"trying it! The code is on [GitHub]({REPO}) if you want to run it yourself.")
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
        ss.history = []  # {"role", "text", "steps": [str], "meta": str}
        ss.requests = 0
    return ss


def _short(value: object, limit: int = 160) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _consume(events, turn: dict) -> None:
    """Render events live into a status box and record them on the turn."""
    narration = ""  # text the model writes before a tool call ("Let me check…")
    with st.status("Working…", expanded=True) as status:
        for event in events:
            line = None
            if isinstance(event, ToolCall | ServerToolCall) and narration:
                st.markdown(f"💬 {_short(narration, 200)}")
                turn["steps"].append(f"💬 {_short(narration, 200)}")
                narration = ""
            if isinstance(event, ToolCall):
                args = ", ".join(f"{k}={_short(v, 40)}" for k, v in event.input.items())
                line = f"🔧 `{event.name}`({args})"
            elif isinstance(event, ToolResult):
                icon = "🚫" if event.declined else ("⚠️" if event.is_error else "↳")
                line = f"{icon} {_short(event.content)}"
            elif isinstance(event, ServerToolCall):
                line = f"🌐 `{event.name}` {_short(event.input, 80)}"
            elif isinstance(event, ServerToolResult):
                line = f"↳ {_short(event.summary)}"
            elif isinstance(event, AssistantText):
                narration += event.text
            elif isinstance(event, ApprovalRequired):
                status.update(label="Waiting for your approval", state="running")
                return
            elif isinstance(event, Final):
                _record_cost(event.cost)
                turn["text"] = event.text
                turn["meta"] = (
                    f"{event.steps} steps · {event.seconds:.0f}s · ${event.cost:.3f}"
                )
                status.update(label=f"Done in {event.steps} steps", state="complete",
                              expanded=False)
            if line:
                st.markdown(line)
                turn["steps"].append(line)


def _sidebar(agent: Agent) -> None:
    store = agent.registry.ctx.store
    with st.sidebar:
        st.subheader("Tasks")
        tasks = store.query("SELECT * FROM tasks WHERE done = 0 ORDER BY due IS NULL, due")
        for t in tasks or []:
            st.markdown(f"- {t['title']}" + (f"  \n  <small>due {t['due']}</small>"
                                             if t["due"] else ""), unsafe_allow_html=False)
        if not tasks:
            st.caption("No open tasks")
        st.subheader("Calendar")
        events = store.query("SELECT * FROM events ORDER BY start")
        for e in events:
            st.markdown(f"- **{e['start'][5:16].replace('T', ' ')}** {e['title']}")
        if not events:
            st.caption("No events")
        reminders = store.query(
            "SELECT * FROM reminders WHERE sent_at IS NULL AND cancelled = 0 ORDER BY remind_at"
        )
        if reminders:
            st.subheader("Reminders")
            for r in reminders:
                st.markdown(f"- **{r['remind_at'][5:16].replace('T', ' ')}** {r['message']}")
            if DEMO:
                st.caption("In the demo nothing is sent. Run it yourself and reminders "
                           "arrive on Telegram.")
        st.subheader("Notes")
        for n in store.query("SELECT * FROM notes ORDER BY id DESC LIMIT 10"):
            st.markdown(f"- **{n['title']}**: {_short(n['body'], 80)}")
        files = sorted(p for p in agent.registry.ctx.workspace.rglob("*") if p.is_file())
        if files:
            st.subheader("Files")
            for p in files:
                st.download_button(p.name, p.read_bytes(), file_name=p.name, key=str(p))
        st.divider()
        st.caption(f"Session cost so far: ${agent.usage.cost(agent.settings.model):.3f}")
        if st.button("New conversation"):
            for key in ("agent", "history", "requests", "pending_turn"):
                st.session_state.pop(key, None)
            st.rerun()


def main() -> None:
    if not _secret("ANTHROPIC_API_KEY"):
        st.error("Set ANTHROPIC_API_KEY (in .env, or in the app's secrets on Streamlit Cloud).")
        st.stop()
    ss = _state()
    agent: Agent = ss.agent
    _sidebar(agent)

    st.title("Personal Agent")
    st.caption("An assistant that plans and carries out multi-step tasks with tools: "
               "your to-do list, calendar, reminders, notes, files and the web. "
               f"[Code on GitHub]({REPO})")
    if DEMO:
        st.info(
            "This is a demo with made-up data (on the left) that only you see, and it resets "
            "when you leave. Try one of the examples, or ask in your own words. Anything "
            "that deletes data waits for your approval. Web search is off in the demo.",
            icon="👋",
        )

    for turn in ss.history:
        with st.chat_message(turn["role"]):
            if turn.get("steps"):
                with st.expander(f"{len(turn['steps'])} steps", expanded=False):
                    st.markdown("\n\n".join(turn["steps"]))
            if turn.get("text"):
                st.markdown(turn["text"])
            if turn.get("meta"):
                st.caption(turn["meta"])

    # Paused for approval: show what the agent wants to do and let the user decide.
    if agent.pending:
        with st.chat_message("assistant"):
            st.warning("The agent wants to do something that deletes or overwrites data:")
            decisions = {}
            for call in agent.pending:
                decisions[call.id] = st.checkbox(
                    f"`{call.name}` {_short(call.input, 200)}", value=True, key=call.id
                )
            approve, decline = st.columns(2)
            go = approve.button("Run selected", type="primary")
            stop = decline.button("Decline all")
        if go or stop:
            turn = ss.history[-1]
            with st.chat_message("assistant"):
                _consume(agent.resolve(decisions if go else {}), turn)
            st.rerun()
        return

    if not ss.history:
        cols = st.columns(len(EXAMPLES))
        for col, example in zip(cols, EXAMPLES, strict=True):
            if col.button(example, use_container_width=True):
                ss.queued = example
                st.rerun()

    prompt = st.chat_input("Ask me to plan, schedule, remember or look something up…")
    prompt = prompt or ss.pop("queued", None)
    if not prompt:
        return
    limit = _limit_message(ss)
    if limit:
        st.info(limit)
        return
    ss.requests += 1
    with _daily()["lock"]:
        _today_usage()["requests"] += 1
    ss.history.append({"role": "user", "text": prompt})
    with st.chat_message("user"):
        st.markdown(prompt)
    turn = {"role": "assistant", "text": "", "steps": [], "meta": ""}
    ss.history.append(turn)
    with st.chat_message("assistant"):
        try:
            _consume(agent.ask(prompt), turn)
        except Exception as exc:  # noqa: BLE001 - show API errors instead of crashing
            turn["text"] = f"Something went wrong: {exc}"
    st.rerun()


main()
