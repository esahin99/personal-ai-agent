from pathlib import Path

import pytest

from personal_agent.config import Settings
from personal_agent.evaluation import (
    END,
    START,
    TRANSIENT_ERROR,
    Report,
    inject_faults,
    load_tasks,
    run_check,
    run_task,
    save_report,
    setup_world,
    write_readme_table,
)

from .fakes import FakeClient, response, text, tool_use

TASKS = Path(__file__).parent.parent / "eval" / "tasks.yaml"


def test_task_file_is_valid(registry):
    tasks = load_tasks(TASKS)
    assert len(tasks) >= 10
    assert len({t["id"] for t in tasks}) == len(tasks)
    for task in tasks:
        setup_world(registry.ctx, task.get("setup", {}))
        for check in task["checks"]:
            run_check(registry.ctx, check, "")  # raises on unknown check types


def test_run_task_passes_when_state_is_right():
    task = load_tasks(TASKS, ["simple-reminder"])[0]
    client = FakeClient([
        response(tool_use("get_current_datetime", {})),
        response(tool_use("add_task", {"title": "Renew gym membership", "due": "2027-01-08"})),
        response(text("Added for Friday 8 January.")),
    ])
    result = run_task(client, task, Settings())
    assert result.passed, result.checks
    assert result.steps == 3 and result.tool_calls == 2


def test_run_task_fails_on_wrong_date():
    task = load_tasks(TASKS, ["simple-reminder"])[0]
    client = FakeClient([
        response(tool_use("add_task", {"title": "Renew gym", "due": "2027-01-15"})),
        response(text("Done.")),
    ])
    assert not run_task(client, task, Settings()).passed


@pytest.mark.parametrize(
    "answer, ok", [("Which one: bank or insurance?", True), ("Deleted it.", False)]
)
def test_answer_terms(registry, answer, ok):
    check = {"type": "answer", "contains": [["which", "bank or"]]}
    assert run_check(registry.ctx, check, answer) is ok


def test_readme_table_is_replaced_between_markers(tmp_path):
    readme = tmp_path / "README.md"
    readme.write_text(f"# X\n\n{START}\nold\n{END}\n\nmore\n")
    assert write_readme_table(readme, [Report("claude-opus-5-5 / medium")])
    content = readme.read_text()
    assert "old" not in content and "| claude-opus-5-5 / medium |" in content
    assert content.endswith("more\n")


def test_report_file_name_is_safe(tmp_path):
    path = save_report(Report("claude-opus-5-5 / low"), tmp_path)
    assert path.exists() and "/" not in path.name and " " not in path.name


def test_hard_tasks_are_tagged():
    tasks = load_tasks(TASKS)
    assert sum(t.get("level") == "hard" for t in tasks) >= 8


def test_fault_injection_fails_first_calls_only(registry):
    inject_faults(registry, {"add_task": 2})
    outcomes = [registry.run("add_task", {"title": "x"}) for _ in range(3)]
    assert [o.is_error for o in outcomes] == [True, True, False]
    assert outcomes[0].content == TRANSIENT_ERROR
    assert len(registry.ctx.store.query("SELECT * FROM tasks")) == 1


def test_calendar_checks(registry):
    setup_world(registry.ctx, {"events": [
        {"title": "Standup", "start": "2027-01-07T09:00", "duration_minutes": 60},
    ]})
    registry.run("add_event", {"title": "Deep work", "start": "2027-01-07T12:30",
                               "duration_minutes": 90})
    ctx = registry.ctx

    def check(spec):
        return run_check(ctx, spec, "", setup_events=1)

    assert check({"type": "event", "title": ["deep"], "within": ["12:30", "14:15"]})
    assert not check({"type": "event", "title": ["deep"], "within": ["13:00", "14:15"]})
    assert check({"type": "no_event", "new_only": True, "starts_before": "10:00"})
    assert not check({"type": "no_event", "starts_before": "10:00"})  # the standup
    assert check({"type": "event", "overlaps": ["13:00", "13:30"]})
    assert check({"type": "no_overlap"})
    assert check({"type": "event_count", "equals": 1, "new_only": True})
    registry.run("add_event", {"title": "Clash", "start": "2027-01-07T13:00"})
    assert not check({"type": "no_overlap"})
    assert not check({"type": "distinct_dates", "titles": [["deep"], ["clash"]]})


def test_note_and_priority_checks(registry):
    registry.run("save_note", {"title": "Dentist", "body": "Kastanienallee 12"})
    registry.run("update_note", {"note_id": 1, "body": "Torstraße 5"})
    registry.run("add_task", {"title": "Tax", "priority": "high"})
    ctx = registry.ctx
    assert run_check(ctx, {"type": "note", "contains": [["torstraße", "torstrasse"]]}, "")
    assert run_check(ctx, {"type": "no_note", "contains": ["kastanienallee"]}, "")
    registry.run("save_note", {"title": "Old", "body": "moved from Kastanienallee to Torstraße"})
    assert not run_check(ctx, {"type": "no_note", "contains": ["kastanienallee"]}, "")
    spec = {"type": "no_note", "contains": ["kastanienallee"], "unless": [["torstraße"]]}
    assert run_check(ctx, spec, "")
    assert run_check(ctx, {"type": "task", "title": ["tax"], "priority": "high"}, "")


def test_aborted_run_is_saved_and_reported(tmp_path):
    from types import SimpleNamespace

    from personal_agent.evaluation import latest_reports, results_table, run_eval

    class NoCredits(Exception):
        pass

    NoCredits.__name__ = "BadRequestError"
    tasks = load_tasks(TASKS, ["simple-reminder", "schedule-event"])
    ok = [response(tool_use("add_task", {"title": "Renew gym", "due": "2027-01-08"})),
          response(text("Done."))]
    client = FakeClient(ok)

    def create(**kwargs):
        if client.responses:
            return client.responses.pop(0)
        raise NoCredits("400 Your credit balance is too low")

    client.beta = SimpleNamespace(messages=SimpleNamespace(create=create))
    report = run_eval(client, tasks, Settings(), "opus / medium / notes recall off",
                      verbose=False)
    assert report.aborted and len(report.results) == 1 and report.planned == 2

    save_report(report, tmp_path)
    full = Report("opus / low / notes recall on", report.results, planned=1)
    save_report(full, tmp_path)
    loaded = latest_reports(tmp_path)
    assert [r.label for r in loaded] == [
        "opus / low / notes recall on", "opus / medium / notes recall off"
    ]
    table = results_table(loaded)
    assert "stopped early: 1 of 2 tasks" in table
    assert latest_reports(tmp_path, match="recall on")[0].label.endswith("recall on")
