"""Web app: chat with the agent, watch each tool call, approve risky actions.

Run locally:  streamlit run app/streamlit_app.py
Set AGENT_DEMO=1 to give every visitor a fresh, temporary data folder with sample data.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

import streamlit as st
from dotenv import load_dotenv

from personal_agent.agent import Agent
from personal_agent.config import Settings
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

DEMO = os.environ.get("AGENT_DEMO") == "1"
MAX_REQUESTS = int(os.environ.get("AGENT_MAX_REQUESTS", "8" if DEMO else "1000"))
EXAMPLES = [
    "I'm moving to Berlin on 1 February. Plan the paperwork as tasks with due dates.",
    "What's on my calendar this week? Write a short plan into week-plan.md.",
    "Book a 30-minute call with Anna on Friday at 2:30pm.",
    "Remember that I prefer meetings after 10am.",
]
DEMO_WORLD = {
    "tasks": [{"title": "Prepare slides for the ML interview", "due": None}],
    "events": [],
    "notes": [{"title": "German course", "body": "Mondays and Wednesdays 18:00-19:30"}],
}


def _api_key() -> str | None:
    try:
        return st.secrets.get("ANTHROPIC_API_KEY")  # Streamlit Cloud
    except Exception:  # noqa: BLE001 - no secrets file locally
        return os.environ.get("ANTHROPIC_API_KEY")


def _new_agent() -> Agent:
    import anthropic

    settings = Settings()
    if DEMO:
        settings.data_dir = Path(tempfile.mkdtemp(prefix="agent-demo-"))
    registry = build_registry(settings)
    if DEMO:
        setup_world(registry.ctx, DEMO_WORLD)
    return Agent(anthropic.Anthropic(api_key=_api_key()), registry, settings)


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
    if not _api_key():
        st.error("Set ANTHROPIC_API_KEY (in .env, or in the app's secrets on Streamlit Cloud).")
        st.stop()
    ss = _state()
    agent: Agent = ss.agent
    _sidebar(agent)

    st.title("Personal Agent")
    st.caption("An assistant that plans and carries out multi-step tasks with tools: "
               "your to-do list, calendar, notes, files and the web.")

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
    if ss.requests >= MAX_REQUESTS:
        st.info("This demo session has reached its request limit. Thanks for trying it!")
        return
    ss.requests += 1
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
