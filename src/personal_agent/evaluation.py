"""Evaluate the agent on multi-step tasks by checking the state it leaves behind.

Each eval task sets up a fresh world (tasks, events, notes, files), gives the agent one
request with "now" pinned to a fixed date, then checks the resulting database and
workspace. Checking outcomes (did the right task appear with the right due date?) rather
than the exact tool calls lets the agent reach the goal any way it likes.
"""

from __future__ import annotations

import json
import re
import tempfile
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import yaml

from .agent import Agent
from .config import Settings
from .storage import Store
from .tools import Registry, ToolOutcome, build_registry
from .tools.base import ToolContext

Terms = list[str | list[str]]  # every item must match; a nested list means "any of these"


@dataclass
class TaskResult:
    id: str
    passed: bool
    checks: list[tuple[str, bool]]
    steps: int
    tool_calls: int
    cost: float
    seconds: float
    answer: str
    error: str = ""
    # What the agent left behind, so a failed check can be debugged from the report.
    state: dict[str, Any] = field(default_factory=dict)
    level: str = "basic"


@dataclass
class Report:
    label: str
    results: list[TaskResult] = field(default_factory=list)
    # Set when the run stopped early (e.g. out of API credits): `planned` tasks were due.
    planned: int = 0
    aborted: bool = False

    @property
    def display_label(self) -> str:
        if self.aborted:
            return f"{self.label} (stopped early: {len(self.results)} of {self.planned} tasks)"
        return self.label

    @property
    def summary(self) -> dict[str, Any]:
        n = len(self.results) or 1
        checks = [ok for r in self.results for _, ok in r.checks]
        return {
            "label": self.label,
            "tasks": len(self.results),
            "task_success": sum(r.passed for r in self.results) / n,
            "by_level": {
                level: (sum(r.passed for r in rs), len(rs))
                for level in ("basic", "hard")
                if (rs := [r for r in self.results if r.level == level])
            },
            "check_pass_rate": sum(checks) / (len(checks) or 1),
            "avg_steps": sum(r.steps for r in self.results) / n,
            "avg_tool_calls": sum(r.tool_calls for r in self.results) / n,
            "avg_cost_usd": sum(r.cost for r in self.results) / n,
            "avg_seconds": sum(r.seconds for r in self.results) / n,
        }


def load_tasks(path: Path, only: list[str] | None = None) -> list[dict[str, Any]]:
    tasks = yaml.safe_load(path.read_text(encoding="utf-8"))["tasks"]
    return [t for t in tasks if not only or t["id"] in only]


# ---- set-up -------------------------------------------------------------------------


def setup_world(ctx: ToolContext, setup: dict[str, Any]) -> None:
    store = ctx.store
    for t in setup.get("tasks", []):
        store.execute(
            "INSERT INTO tasks (title, due, done, priority) VALUES (?, ?, ?, ?)",
            (t["title"], t.get("due"), int(t.get("done", False)), t.get("priority", "normal")),
        )
    for e in setup.get("events", []):
        start = datetime.fromisoformat(e["start"])
        end = start + timedelta(minutes=e.get("duration_minutes", 60))
        store.execute(
            "INSERT INTO events (title, start, end, location) VALUES (?, ?, ?, ?)",
            (e["title"], start.isoformat(timespec="minutes"), end.isoformat(timespec="minutes"),
             e.get("location", "")),
        )
    for n in setup.get("notes", []):
        store.execute("INSERT INTO notes (title, body) VALUES (?, ?)", (n["title"], n["body"]))
    for path, content in setup.get("files", {}).items():
        target = ctx.workspace / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")


# ---- checks -------------------------------------------------------------------------


def _matches(text: str, terms: Terms) -> bool:
    text = text.lower()
    for term in terms:
        options = term if isinstance(term, list) else [term]
        if not any(o.lower() in text for o in options):
            return False
    return True


def _as_list(value: str | Terms) -> Terms:
    return [value] if isinstance(value, str) else value


def _local(ctx: ToolContext, value: str) -> datetime:
    dt = datetime.fromisoformat(value)
    return dt if dt.tzinfo else dt.replace(tzinfo=ctx.tz)


def _task_ok(task: dict[str, Any], spec: dict[str, Any]) -> bool:
    text = f"{task['title']} {task['notes']}"
    if "title" in spec and not _matches(task["title"], _as_list(spec["title"])):
        return False
    if "text" in spec and not _matches(text, _as_list(spec["text"])):
        return False
    if "due" in spec and task["due"] != spec["due"]:
        return False
    if "due_between" in spec:
        lo, hi = spec["due_between"]
        if not task["due"] or not lo <= task["due"] <= hi:
            return False
    if "priority" in spec and task["priority"] != spec["priority"]:
        return False
    return not ("done" in spec and bool(task["done"]) != spec["done"])


def _event_ok(ctx: ToolContext, event: dict[str, Any], spec: dict[str, Any]) -> bool:
    if "title" in spec and not _matches(event["title"], _as_list(spec["title"])):
        return False
    start, end = _local(ctx, event["start"]), _local(ctx, event["end"])
    if "start" in spec and start != _local(ctx, spec["start"]):
        return False
    if "date" in spec and start.date().isoformat() != spec["date"]:
        return False
    if "duration_minutes" in spec and (end - start) != timedelta(minutes=spec["duration_minutes"]):
        return False
    if "location" in spec and not _matches(event["location"], _as_list(spec["location"])):
        return False
    if "within" in spec:  # starts and ends inside [from, to] on its own day
        lo, hi = (_at(start, t) for t in spec["within"])
        if start < lo or end > hi:
            return False
    if "overlaps" in spec:  # overlaps the window [from, to] on its own day
        lo, hi = (_at(start, t) for t in spec["overlaps"])
        if not (start < hi and end > lo):
            return False
    return not ("starts_before" in spec and start >= _at(start, spec["starts_before"]))


def _at(day: datetime, hhmm: str) -> datetime:
    hour, minute = (int(x) for x in hhmm.split(":"))
    return day.replace(hour=hour, minute=minute, second=0, microsecond=0)


def run_check(
    ctx: ToolContext, check: dict[str, Any], answer: str, setup_events: int = 0
) -> bool:
    """Check the world after a run. `setup_events` = how many events the task started with,
    so `new_only` checks can look at just the events the agent created."""
    kind = check["type"]
    store = ctx.store
    events = store.query("SELECT * FROM events ORDER BY id")
    if check.get("new_only"):
        events = events[setup_events:]
    if kind == "task":
        matches = [t for t in store.query("SELECT * FROM tasks") if _task_ok(t, check)]
        return len(matches) >= check.get("count", 1)
    if kind == "no_task":
        return not any(_task_ok(t, check) for t in store.query("SELECT * FROM tasks"))
    if kind == "task_count":
        return len(store.query("SELECT id FROM tasks")) == check["equals"]
    if kind == "event":
        return len([e for e in events if _event_ok(ctx, e, check)]) >= check.get("count", 1)
    if kind == "no_event":
        return not any(_event_ok(ctx, e, check) for e in events)
    if kind == "event_count":
        return len(events) == check["equals"]
    if kind == "no_overlap":
        spans = sorted((_local(ctx, e["start"]), _local(ctx, e["end"])) for e in events)
        pairs = zip(spans, spans[1:], strict=False)  # sorted, so neighbours are enough
        return all(a_end <= b_start for (_, a_end), (b_start, _) in pairs)
    if kind == "distinct_dates":  # one event per title, each on a different day
        dates = []
        for title in check["titles"]:
            found = [e for e in events if _matches(e["title"], _as_list(title))]
            if not found:
                return False
            dates.append(_local(ctx, found[0]["start"]).date())
        return len(set(dates)) == len(dates)
    if kind in ("note", "no_note"):
        notes = store.query("SELECT * FROM notes")
        texts = [f"{n['title']} {n['body']} {n['tags']}" for n in notes]
        if kind == "no_note" and "unless" in check:
            # e.g. "moved from Kastanienallee 12 to Torstraße 5" is fine; a stale note is not
            texts = [t for t in texts if not _matches(t, check["unless"])]
        hit = any(_matches(t, check["contains"]) for t in texts)
        return hit if kind == "note" else not hit
    if kind == "file":
        target = ctx.workspace / check["path"]
        if not target.is_file():
            return False
        return _matches(target.read_text(encoding="utf-8"), check.get("contains", []))
    if kind == "answer":
        return _matches(answer, check["contains"])
    raise ValueError(f"Unknown check type: {kind}")


def _describe(check: dict[str, Any]) -> str:
    rest = {k: v for k, v in check.items() if k != "type"}
    return f"{check['type']} {json.dumps(rest, ensure_ascii=False)}"


# ---- running ------------------------------------------------------------------------

TRANSIENT_ERROR = "Service temporarily unavailable (HTTP 503). Nothing was saved."


def inject_faults(registry: Registry, faults: dict[str, int]) -> None:
    """Make the first N calls to a tool fail with a temporary error, to test recovery."""
    remaining = dict(faults)
    real_run = registry.run

    def flaky_run(name: str, tool_input: dict[str, Any]) -> ToolOutcome:
        if remaining.get(name, 0) > 0:
            remaining[name] -= 1
            return ToolOutcome(TRANSIENT_ERROR, is_error=True)
        return real_run(name, tool_input)

    registry.run = flaky_run  # type: ignore[method-assign]


def run_task(client: Any, task: dict[str, Any], base: Settings) -> TaskResult:
    with tempfile.TemporaryDirectory() as tmp:
        settings = Settings(
            model=base.model,
            effort=base.effort,
            max_steps=base.max_steps,
            approval="never",
            data_dir=Path(tmp),
            timezone=base.timezone,
            web=task.get("web", False),
            recall_notes=base.recall_notes,
            show_state=base.show_state,
            now=datetime.fromisoformat(task.get("now", "2027-01-04T09:30")),
        )
        store = Store(settings.db_path)
        registry = build_registry(settings, store)
        setup_world(registry.ctx, task.get("setup", {}))
        setup_events = len(task.get("setup", {}).get("events", []))
        if task.get("faults"):
            inject_faults(registry, task["faults"])
        agent = Agent(client, registry, settings)
        started = time.perf_counter()
        try:
            final = agent.run(task["prompt"])
        except Exception as exc:  # noqa: BLE001 - one failing task shouldn't stop the run
            return TaskResult(
                task["id"], False, [], 0, 0, 0.0, 0.0, "", error=repr(exc),
                level=task.get("level", "basic"),
            )
        checks = [
            (_describe(c), run_check(registry.ctx, c, final.text, setup_events))
            for c in task["checks"]
        ]
        if "max_steps" in task:
            checks.append((f"steps <= {task['max_steps']}", final.steps <= task["max_steps"]))
        state = {
            "tasks": [
                {k: t[k] for k in ("title", "due", "done", "notes")}
                for t in store.query("SELECT * FROM tasks")
            ],
            "notes": [
                {k: n[k] for k in ("title", "body")} for n in store.query("SELECT * FROM notes")
            ],
            "events": [
                {k: e[k] for k in ("title", "start", "end", "location")}
                for e in store.query("SELECT * FROM events")
            ],
        }
        store.conn.close()
        return TaskResult(
            id=task["id"],
            passed=all(ok for _, ok in checks),
            checks=checks,
            steps=final.steps,
            tool_calls=sum(len(r.tool_calls) for r in agent.trace),
            cost=final.cost,
            seconds=round(time.perf_counter() - started, 2),
            answer=final.text,
            state=state,
            level=task.get("level", "basic"),
        )


def run_eval(
    client: Any, tasks: list[dict[str, Any]], settings: Settings, label: str, verbose: bool = True
) -> Report:
    report = Report(label, planned=len(tasks))
    for task in tasks:
        result = run_task(client, task, settings)
        report.results.append(result)
        if verbose:
            mark = "PASS" if result.passed else "FAIL"
            print(f"  [{mark}] {result.id}  steps={result.steps}  ${result.cost:.3f}")
            for desc, ok in result.checks:
                if not ok:
                    print(f"         failed: {desc}")
            if not result.passed and result.state:
                for t in result.state["tasks"]:
                    print(f"         task: {t['title']!r} due={t['due']} done={bool(t['done'])}")
                for e in result.state["events"]:
                    where = f" @ {e['location']}" if e["location"] else ""
                    print(f"         event: {e['title']!r} {e['start']} to {e['end']}{where}")
                for n in result.state.get("notes", []):
                    print(f"         note: {n['title']!r}: {n['body'][:100]!r}")
            if result.error:
                print(f"         error: {result.error}")
        if result.error.startswith(("BadRequestError", "AuthenticationError")):
            # The request itself was rejected (bad request, no credits): every other task
            # would fail the same way. Keep what finished; drop the task that never ran.
            print("  Stopping: the API rejected the request. Fix the error above first.")
            report.results.pop()
            report.aborted = True
            break
    return report


def save_report(report: Report, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    slug = re.sub(r"[^A-Za-z0-9.-]+", "-", report.label).strip("-")
    if report.aborted:
        slug += "-incomplete"
    path = out_dir / f"run-{slug}-{stamp}.json"
    data = {
        "summary": report.summary,
        "planned": report.planned,
        "aborted": report.aborted,
        "results": [r.__dict__ for r in report.results],
    }
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    return path


def load_report(path: Path) -> Report:
    data = json.loads(path.read_text(encoding="utf-8"))
    results = []
    for r in data["results"]:
        r = dict(r)
        r["checks"] = [tuple(c) for c in r.get("checks", [])]
        results.append(TaskResult(**r))
    return Report(
        data["summary"]["label"], results,
        planned=data.get("planned", len(results)), aborted=data.get("aborted", False),
    )


EFFORT_ORDER = ["low", "medium", "high", "xhigh", "max"]


def latest_reports(results_dir: Path, match: str = "") -> list[Report]:
    """The newest saved run for each setting, ordered by recall (on first), then effort."""
    latest: dict[str, tuple[float, Report]] = {}
    for path in results_dir.glob("run-*.json"):
        report = load_report(path)
        if match and match not in report.label:
            continue
        mtime = path.stat().st_mtime
        if report.label not in latest or mtime > latest[report.label][0]:
            latest[report.label] = (mtime, report)

    def order(report: Report) -> tuple[int, int, str]:
        parts = [p.strip() for p in report.label.split("/")]
        effort = next((EFFORT_ORDER.index(p) for p in parts if p in EFFORT_ORDER), 99)
        return ("recall off" in report.label, effort, report.label)

    return sorted((r for _, r in latest.values()), key=order)


START, END = "<!-- eval-results:start -->", "<!-- eval-results:end -->"


def results_table(reports: list[Report]) -> str:
    rows = [
        "| Setting | Basic tasks | Hard tasks | All checks | Avg steps | Avg tool calls "
        "| Avg cost | Avg time |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in reports:
        s = r.summary
        levels = [
            f"{s['by_level'][lv][0]}/{s['by_level'][lv][1]}" if lv in s["by_level"] else "–"
            for lv in ("basic", "hard")
        ]
        rows.append(
            f"| {r.display_label} | {levels[0]} | {levels[1]} | {s['check_pass_rate']:.0%} "
            f"| {s['avg_steps']:.1f} | {s['avg_tool_calls']:.1f} "
            f"| ${s['avg_cost_usd']:.3f} | {s['avg_seconds']:.0f}s |"
        )
    return "\n".join(rows)


def write_readme_table(readme: Path, reports: list[Report]) -> bool:
    text = readme.read_text(encoding="utf-8")
    if START not in text or END not in text:
        return False
    before, rest = text.split(START, 1)
    _, after = rest.split(END, 1)
    n = max((r.planned or r.summary["tasks"] for r in reports), default=0)
    note = f"\n_{n} tasks per setting, one run each, {datetime.now():%Y-%m-%d}._\n"
    readme.write_text(
        f"{before}{START}\n{results_table(reports)}\n{note}{END}{after}", encoding="utf-8"
    )
    return True
