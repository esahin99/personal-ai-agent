from pathlib import Path

import pytest

from personal_agent.config import Settings
from personal_agent.evaluation import (
    END,
    START,
    Report,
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
