from personal_agent.agent import DECLINED, Agent
from personal_agent.events import ApprovalRequired, Final, ToolCall, ToolResult

from .fakes import FakeClient, response, text, tool_use


def test_multi_step_task_runs_tools_and_finishes(registry):
    client = FakeClient([
        response(text("Let me check the date."), tool_use("get_current_datetime", {})),
        response(
            tool_use("add_task", {"title": "Book Anmeldung", "due": "2027-01-05"}, id="a"),
            tool_use("add_task", {"title": "Print rental contract", "due": "2027-01-05"}, id="b"),
        ),
        response(text("Added two tasks for tomorrow.")),
    ])
    agent = Agent(client, registry)
    final = agent.run("Plan my Anmeldung for tomorrow")

    assert final.text == "Added two tasks for tomorrow."
    assert final.steps == 3 and final.stop_reason == "end_turn"
    assert final.usage.input_tokens == 300 and final.cost > 0
    tasks = registry.ctx.store.query("SELECT title FROM tasks")
    assert [t["title"] for t in tasks] == ["Book Anmeldung", "Print rental contract"]

    # Both results of the parallel calls went back in ONE user message, in order.
    last_request = client.requests[-1]["messages"]
    results = last_request[-1]["content"]
    assert [b["tool_use_id"] for b in results] == ["a", "b"]
    assert len(agent.trace) == 3


def test_request_shape(registry):
    client = FakeClient([response(text("Hi"))])
    Agent(client, registry).run("hello")
    req = client.requests[0]
    assert req["model"] == "claude-opus-5-5"
    assert req["output_config"] == {"effort": "medium"}
    assert req["fallbacks"] == "default"
    assert req["cache_control"] == {"type": "ephemeral"}
    names = {t["name"] for t in req["tools"]}
    assert {"add_task", "add_event", "save_note", "write_file"} <= names
    assert "web_search" not in names  # web is off in the test settings


def test_tool_errors_are_sent_back_not_raised(registry):
    client = FakeClient([
        response(tool_use("complete_task", {"task_id": 42})),
        response(text("That task doesn't exist.")),
    ])
    events = list(Agent(client, registry).ask("finish task 42"))
    result = next(e for e in events if isinstance(e, ToolResult))
    assert result.is_error
    sent = client.requests[1]["messages"][-1]["content"][0]
    assert sent["is_error"] is True


def test_risky_call_pauses_for_approval_then_resumes(registry):
    registry.run("add_task", {"title": "Old task"})
    client = FakeClient([
        response(
            tool_use("list_tasks", {}, id="l"), tool_use("delete_task", {"task_id": 1}, id="d")
        ),
        response(text("Deleted it.")),
    ])
    agent = Agent(client, registry)
    events = list(agent.ask("delete my old task"))

    assert isinstance(events[-1], ApprovalRequired)
    assert [c.name for c in events[-1].calls] == ["delete_task"]
    assert registry.ctx.store.query("SELECT * FROM tasks")  # nothing deleted yet
    assert len(client.requests) == 1  # loop paused, no extra model call

    events = list(agent.resolve({"d": True}))
    assert isinstance(events[-1], Final) and events[-1].text == "Deleted it."
    assert registry.ctx.store.query("SELECT * FROM tasks") == []
    sent = client.requests[1]["messages"][-1]["content"]
    assert [b["tool_use_id"] for b in sent] == ["l", "d"]  # original order kept


def test_declined_call_is_reported_to_the_model(registry):
    registry.run("add_task", {"title": "Keep me"})
    client = FakeClient([
        response(tool_use("delete_task", {"task_id": 1}, id="d")),
        response(text("OK, I left it.")),
    ])
    agent = Agent(client, registry)

    def say_no(calls: list[ToolCall]) -> dict[str, bool]:
        return {c.id: False for c in calls}

    final = agent.run("delete it", approve=say_no)
    assert final.text == "OK, I left it."
    assert registry.ctx.store.query("SELECT * FROM tasks")
    assert client.requests[1]["messages"][-1]["content"][0]["content"] == DECLINED


def test_step_limit_stops_the_loop_and_next_turn_is_valid(registry):
    registry.ctx.settings.max_steps = 2
    client = FakeClient([
        response(tool_use("list_tasks", {})),
        response(tool_use("list_tasks", {})),
        response(text("ok")),
    ])
    agent = Agent(client, registry)
    final = agent.run("loop forever")
    assert final.stop_reason == "max_steps"

    agent.run("continue")
    # The new text joins the pending tool results instead of a second user message.
    roles = [m["role"] for m in client.requests[-1]["messages"]]
    assert all(a != b for a, b in zip(roles, roles[1:], strict=False))


def test_pause_turn_is_resumed(registry):
    client = FakeClient([
        response(text("Searching..."), stop_reason="pause_turn"),
        response(text("Found it.")),
    ])
    final = Agent(client, registry).run("look something up")
    assert final.text == "Found it." and final.steps == 2
    assert client.requests[1]["messages"][-1]["role"] == "assistant"


def test_refusal_gives_a_clear_message(registry):
    client = FakeClient([response(stop_reason="refusal")])
    final = Agent(client, registry).run("something not allowed")
    assert final.stop_reason == "refusal" and final.text


def test_saved_notes_are_recalled_before_a_request(registry):
    registry.run("save_note", {"title": "Sundays", "body": "Never schedule anything on Sundays."})
    client = FakeClient([response(text("The 10th is a Sunday."))])
    Agent(client, registry).run("Book dinner on the 10th")
    first = client.requests[0]["messages"][0]["content"]
    assert "<saved_notes>" in first[0]["text"] and "Sundays" in first[0]["text"]
    assert first[-1]["text"] == "Book dinner on the 10th"
    assert client.requests[0]["system"][0]["cache_control"] == {"type": "ephemeral"}


def test_recall_can_be_turned_off(registry):
    registry.run("save_note", {"title": "Sundays", "body": "Never on Sundays."})
    registry.ctx.settings.recall_notes = False
    registry.ctx.settings.show_state = False
    client = FakeClient([response(text("ok"))])
    Agent(client, registry).run("hi")
    assert client.requests[0]["messages"][0]["content"] == [{"type": "text", "text": "hi"}]


def test_current_state_is_shown_before_a_request(registry):
    registry.run("add_event", {"title": "Flight to Zurich", "start": "2027-01-15T12:00"})
    registry.run("add_event", {"title": "Past thing", "start": "2027-01-01T12:00"})
    registry.run("add_task", {"title": "Pack", "due": "2027-01-14", "priority": "high"})
    registry.run("set_reminder", {"message": "Flight tomorrow", "remind_at": "2027-01-14T09:00"})
    client = FakeClient([response(text("ok"))])
    Agent(client, registry).run("Remind me before my Zurich flight on the 12th")
    state = client.requests[0]["messages"][0]["content"][0]["text"]
    assert state.startswith("<current_state>")
    assert "Now: Monday 2027-01-04 09:30" in state
    assert "[event 1] Fri 2027-01-15 12:00-13:00 Flight to Zurich" in state
    assert "Past thing" not in state
    assert "[task 1] Pack (due 2027-01-14) [high]" in state
    assert "[reminder 1] 2027-01-14T09:00 Flight tomorrow" in state


def test_final_reports_time_per_step(registry):
    client = FakeClient([response(tool_use("list_tasks", {})), response(text("done"))])
    final = Agent(client, registry).run("x")
    assert len(final.step_seconds) == 2


def test_current_state_handles_times_without_offset(registry):
    from personal_agent.context import current_state
    from personal_agent.demo import demo_world
    from personal_agent.evaluation import setup_world

    setup_world(registry.ctx, demo_world(registry.ctx.now()))
    state = current_state(registry.ctx)
    assert "Interview with the ML team" in state and "Prepare slides" in state
