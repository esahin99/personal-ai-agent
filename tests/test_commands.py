from types import SimpleNamespace

from personal_agent import cli, commands
from personal_agent.pricing import Usage
from tests.test_tools import run

# Pinned "now" (conftest): Monday 2027-01-04 09:30, Europe/Berlin.


def test_find_accepts_aliases_and_case():
    assert commands.find("/Tasks").name == "/tasks"
    assert commands.find("/event").name == "/events"
    assert commands.find("/calendar ").name == "/events"
    assert commands.find("hello") is None
    assert "/events" in commands.suggest("/evnts")


def test_every_view_command_has_a_view_and_help_lists_it(registry):
    names = {row[0] for row in commands.help_view(cli=True).rows}
    for command in commands.COMMANDS:
        assert command.name in names
        if command.group == "view":
            assert isinstance(commands.view_for(registry.ctx, command), commands.View)
    assert "/quit" not in {row[0] for row in commands.help_view(cli=False).rows}


def test_tasks_view_marks_overdue_and_high_priority(registry):
    run(registry, "add_task", title="Late", due="2027-01-02")
    run(registry, "add_task", title="Big", due="2027-01-08", priority="high")
    run(registry, "add_task", title="Done", due="2027-01-05")
    run(registry, "complete_task", task_id=3)
    view = commands.tasks_view(registry.ctx)
    assert [r[1] for r in view.rows] == ["Late", "Big"]
    assert view.flags == ["overdue", "high"]
    assert view.rows[0][2] == "Sat 02 Jan · overdue"
    assert "1 completed task" in view.footnote


def test_today_view_gathers_events_tasks_and_reminders(registry):
    run(registry, "add_event", title="Dentist", start="2027-01-04T15:00")
    run(registry, "add_event", title="Later", start="2027-01-05T15:00")
    run(registry, "add_task", title="Pay rent", due="2027-01-04")
    run(registry, "set_reminder", message="Call mum", remind_at="2027-01-04T18:00")
    rows = commands.today_view(registry.ctx).rows
    assert [(r[0], r[1]) for r in rows] == [
        ("Event", "Dentist"), ("Task", "Pay rent"), ("Reminder", "Call mum")
    ]


def test_events_view_hides_past_events(registry):
    run(registry, "add_event", title="Past", start="2027-01-01T10:00")
    run(registry, "add_event", title="Tomorrow", start="2027-01-05T10:00")
    view = commands.events_view(registry.ctx)
    assert [r[1] for r in view.rows] == ["Tomorrow"]
    assert view.rows[0][0].startswith("Tomorrow 10:00")


def test_cli_runs_commands_without_the_model(registry, settings, capsys):
    agent = SimpleNamespace(registry=registry, usage=Usage())
    run(registry, "save_note", title="Sundays", body="Never schedule anything")
    assert cli.run_command("/notes", agent, settings) is None
    assert cli.run_command("/reset", agent, settings) == "reset"
    assert cli.run_command("/exit", agent, settings) == "quit"
    cli.run_command("/nope", agent, settings)
    out = capsys.readouterr().out
    assert "Sundays" in out and "Unknown command /nope" in out
