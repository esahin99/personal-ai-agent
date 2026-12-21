import json

import pytest

from personal_agent.tools import ToolError
from personal_agent.tools.files import resolve_path


def run(registry, name, **kwargs):
    outcome = registry.run(name, kwargs)
    return outcome, (json.loads(outcome.content) if not outcome.is_error else None)


def test_clock_uses_pinned_time(registry):
    _, data = run(registry, "get_current_datetime")
    assert data["weekday"] == "Monday"
    assert data["datetime"].startswith("2027-01-04T09:30")


def test_task_lifecycle(registry):
    _, task = run(registry, "add_task", title="Call the Bürgeramt", due="2027-01-06")
    assert task["id"] == 1 and task["done"] is False
    run(registry, "add_task", title="No date")
    _, listing = run(registry, "list_tasks")
    assert [t["title"] for t in listing["tasks"]] == ["Call the Bürgeramt", "No date"]
    _, done = run(registry, "complete_task", task_id=1)
    assert done["done"] is True
    _, listing = run(registry, "list_tasks", status="open")
    assert listing["count"] == 1


def test_bad_inputs_come_back_as_errors(registry):
    outcome, _ = run(registry, "add_task", title="x", due="next friday")
    assert outcome.is_error and "YYYY-MM-DD" in outcome.content
    outcome, _ = run(registry, "complete_task", task_id=99)
    assert outcome.is_error and "list_tasks" in outcome.content
    outcome, _ = run(registry, "no_such_tool")
    assert outcome.is_error


def test_events_warn_on_overlap_and_export_ics(registry, settings):
    run(registry, "add_event", title="Dentist", start="2027-01-05T10:00", duration_minutes=60)
    _, second = run(registry, "add_event", title="Call", start="2027-01-05T10:30")
    assert second["warning"] and second["overlapping"][0]["title"] == "Dentist"
    _, listing = run(registry, "list_events")
    assert listing["count"] == 2
    _, exported = run(registry, "export_calendar", path="cal.ics")
    ics = (settings.workspace / "cal.ics").read_text()
    assert exported["events"] == 2
    assert "SUMMARY:Dentist" in ics and "DTSTART:20270105T090000Z" in ics  # 10:00 CET


def test_notes_search_ranks_matches(registry):
    run(registry, "save_note", title="Visa", body="Blue Card appointment needs passport")
    run(registry, "save_note", title="Gym", body="Opens at 7")
    _, found = run(registry, "search_notes", query="passport appointment")
    assert found["notes"][0]["title"] == "Visa"
    assert found["count"] == 1


def test_files_stay_inside_workspace(registry):
    outcome, data = run(registry, "write_file", path="plans/week.md", content="# Week\n")
    assert data["bytes"] == 7
    outcome, _ = run(registry, "write_file", path="plans/week.md", content="again")
    assert outcome.is_error and "exists" in outcome.content
    assert registry.run("read_file", {"path": "plans/week.md"}).content == "# Week\n"
    outcome, _ = run(registry, "read_file", path="../../etc/passwd")
    assert outcome.is_error and "outside the workspace" in outcome.content
    with pytest.raises(ToolError):
        resolve_path(registry.ctx, "/etc/passwd")


def test_approval_policy(registry):
    registry.run("write_file", {"path": "a.md", "content": "x"})
    assert not registry.needs_approval("list_tasks", {})
    assert not registry.needs_approval("add_task", {"title": "x"})
    assert registry.needs_approval("delete_task", {"task_id": 1})
    overwrite = {"path": "a.md", "content": "", "mode": "overwrite"}
    assert registry.needs_approval("write_file", overwrite)
    assert not registry.needs_approval("write_file", {"path": "b.md", "content": ""})
    registry.ctx.settings.approval = "writes"
    assert registry.needs_approval("add_task", {"title": "x"})
    registry.ctx.settings.approval = "never"
    assert not registry.needs_approval("delete_task", {"task_id": 1})


def test_schemas_stay_within_strict_limits(registry):
    # The API rejects requests whose strict tools have more than 24 optional parameters.
    strict = [t for t in registry.tools.values() if t.strict]
    assert sum(t.optional_count() for t in strict) <= 24
    assert len(strict) >= len(registry.tools) - 3
    for schema in registry.schemas():
        assert schema["input_schema"]["additionalProperties"] is False
        assert set(schema["input_schema"]["required"]) <= set(schema["input_schema"]["properties"])


def test_non_strict_tools_reject_bad_input(registry):
    outcome = registry.run("update_task", {"task_id": 1, "colour": "red"})
    assert outcome.is_error and "colour" in outcome.content
    outcome = registry.run("update_event", {"title": "x"})
    assert outcome.is_error and "event_id" in outcome.content


def test_recall_fits_the_budget_and_prefers_matches(registry):
    from personal_agent.tools.notes import recall

    assert recall(registry.ctx, "anything") == ""
    for i in range(30):
        registry.run("save_note", {"title": f"Note {i}", "body": "filler " * 20})
    registry.run("save_note", {"title": "Dentist", "body": "Dr. Weber, Torstraße 5"})
    text = recall(registry.ctx, "when is my dentist appointment", max_chars=600)
    assert len(text) <= 600
    assert text.startswith("- [note 31] Dentist")
