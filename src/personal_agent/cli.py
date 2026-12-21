"""Command line: chat with the agent, run one request, or run the eval suite."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

from . import commands
from .agent import Agent
from .config import Settings
from .events import (
    AssistantText,
    Event,
    Final,
    ServerToolCall,
    ServerToolResult,
    ToolCall,
    ToolResult,
)
from .tools import build_registry, rag

DIM, BOLD, RED, GREEN, YELLOW, RESET = (
    "\033[2m", "\033[1m", "\033[31m", "\033[32m", "\033[33m", "\033[0m"
)


def _short(value: object, limit: int = 120) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def render(event: Event) -> None:
    if isinstance(event, AssistantText):
        print(event.text.strip())
    elif isinstance(event, ToolCall):
        args = ", ".join(f"{k}={_short(v, 40)}" for k, v in event.input.items())
        print(f"{DIM}→ {event.name}({args}){RESET}")
    elif isinstance(event, ToolResult):
        color = RED if event.is_error or event.declined else DIM
        print(f"{color}  ← {_short(event.content)}{RESET}")
    elif isinstance(event, ServerToolCall):
        print(f"{DIM}→ {event.name} {_short(event.input, 80)}{RESET}")
    elif isinstance(event, ServerToolResult):
        print(f"{DIM}  ← {_short(event.summary)}{RESET}")
    elif isinstance(event, Final):
        slow = max(event.step_seconds, default=0)
        if slow > 30:
            # Show where the time went; long waits are usually the API (retries, load).
            steps = ", ".join(f"{s:.0f}s" for s in event.step_seconds)
            print(f"{YELLOW}  slow response: model steps took {steps}{RESET}")
        print(
            f"{DIM}[{event.steps} steps · {event.seconds:.0f}s · "
            f"{event.usage.input_tokens + event.usage.cache_read_input_tokens:,} in / "
            f"{event.usage.output_tokens:,} out tokens · ${event.cost:.3f}]{RESET}"
        )


def ask_approval(calls: list[ToolCall]) -> dict[str, bool]:
    decisions = {}
    for call in calls:
        print(f"{YELLOW}{BOLD}Approve {call.name}?{RESET} {_short(call.input, 200)}")
        answer = input(f"{YELLOW}  [y/N] {RESET}").strip().lower()
        decisions[call.id] = answer in ("y", "yes")
    return decisions


def _client():
    import anthropic

    return anthropic.Anthropic()


def _settings(args: argparse.Namespace) -> Settings:
    settings = Settings()
    if args.model:
        settings.model = args.model
    if args.effort:
        settings.effort = args.effort
    if args.no_web:
        settings.web = False
    if args.data_dir:
        settings.data_dir = Path(args.data_dir).expanduser()
    if getattr(args, "yes", False):
        settings.approval = "never"
    return settings


def _print_view(view: commands.View) -> None:
    """Draw a command's view as an aligned table, flagged rows coloured."""
    print(f"\n  {BOLD}{view.title}{RESET}")
    if not view.rows:
        print(f"  {DIM}{view.empty}{RESET}")
        return
    width = shutil.get_terminal_size((100, 20)).columns - 4
    widths = [max(len(h), *(len(r[i]) for r in view.rows)) for i, h in enumerate(view.columns)]
    # Give the widest column whatever room is left so lines don't wrap.
    widest = widths.index(max(widths))
    room = width - (sum(widths) - widths[widest]) - 2 * len(widths)
    widths[widest] = max(12, min(widths[widest], room))

    def line(cells: list[str]) -> str:
        return "  ".join(_short(c, w).ljust(w) for c, w in zip(cells, widths, strict=True)).rstrip()

    print(f"  {DIM}{line(view.columns)}{RESET}")
    colours = {"overdue": RED, "high": YELLOW, "today": GREEN}
    for row, flag in view.flagged():
        print(f"  {colours.get(flag, '')}{line(row)}{RESET if flag else ''}")
    if view.footnote:
        print(f"  {DIM}{view.footnote}{RESET}")


def run_command(text: str, agent: Agent, settings: Settings) -> str | None:
    """Handle a slash command. Returns "quit", "reset" or None (handled, keep chatting)."""
    command = commands.find(text)
    if command is None:
        print(f"  {YELLOW}{commands.suggest(text)}{RESET}")
        return None
    if command.name == "/quit":
        return "quit"
    if command.name == "/reset":
        print("  Conversation cleared (tasks, events, notes and reminders are kept).")
        return "reset"
    if command.name == "/help":
        _print_view(commands.help_view(cli=True))
    elif command.name == "/cost":
        u = agent.usage
        print(f"  ${u.cost(settings.model):.3f} this session · {u.input_tokens:,} in, "
              f"{u.cache_read_input_tokens:,} cached, {u.output_tokens:,} out tokens")
    else:
        _print_view(commands.view_for(agent.registry.ctx, command))
    return None


def cmd_chat(args: argparse.Namespace) -> None:
    settings = _settings(args)
    agent = Agent(_client(), build_registry(settings), settings)
    print(f"{BOLD}Personal agent{RESET} ({settings.model}, effort {settings.effort}). "
          f"Data in {settings.data_dir}")
    if rag.available():
        ready, why = rag.status()
        colour = GREEN if ready else YELLOW
        print(f"{colour}German bureaucracy tool: {'on' if ready else 'off'} ({why}){RESET}")
    print(f"{DIM}Type /help for commands: /today /events /tasks /reminders /notes /files{RESET}")
    while True:
        try:
            text = input(f"\n{GREEN}you ›{RESET} ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return
        if not text:
            continue
        if text.startswith("/"):
            action = run_command(text, agent, settings)
            if action == "quit":
                return
            if action == "reset":
                agent = Agent(agent.client, agent.registry, settings)
            continue
        try:
            agent.run(text, approve=ask_approval, on_event=render)
        except Exception as exc:  # noqa: BLE001 - keep the chat alive on API errors
            print(f"{RED}Error: {exc}{RESET}")
        if args.trace:
            agent.save_trace(Path(args.trace))


def cmd_ask(args: argparse.Namespace) -> None:
    settings = _settings(args)
    agent = Agent(_client(), build_registry(settings), settings)
    agent.run(args.request, approve=ask_approval, on_event=render)
    if args.trace:
        agent.save_trace(Path(args.trace))


def cmd_eval(args: argparse.Namespace) -> None:
    from .evaluation import load_tasks, run_eval, save_report, write_readme_table

    root = Path(args.tasks).resolve().parent.parent
    tasks = load_tasks(Path(args.tasks), args.only.split(",") if args.only else None)
    if args.level:
        tasks = [t for t in tasks if t.get("level", "basic") == args.level]
    client = _client()
    reports = []
    configs = [(e, r) for r in args.recall.split(",") for e in args.efforts.split(",")]
    for effort, recall_mode in configs:
        settings = _settings(args)
        settings.effort = effort
        settings.recall_notes = recall_mode == "on"
        label = f"{settings.model} / {effort}"
        if args.recall != "on":
            label += f" / notes recall {recall_mode}"
        print(f"\n{BOLD}{label}{RESET}: {len(tasks)} tasks")
        report = run_eval(client, tasks, settings, label)
        reports.append(report)
        path = save_report(report, root / "eval" / "results")
        s = report.summary
        print(f"  success {s['task_success']:.0%}, avg ${s['avg_cost_usd']:.3f}, saved {path.name}")
        if report.aborted:
            print("Run stopped early. Its results are saved; `agent eval-report` builds the "
                  "README table from saved runs without calling the API.")
            return
    if args.update_readme and write_readme_table(root / "README.md", reports):
        print("README results table updated.")


def cmd_eval_report(args: argparse.Namespace) -> None:
    from .evaluation import latest_reports, results_table, write_readme_table

    root = Path(args.results).resolve().parent.parent
    reports = latest_reports(Path(args.results), args.match)
    if not reports:
        print("No saved runs found.")
        return
    print(results_table(reports))
    if args.update_readme and write_readme_table(root / "README.md", reports):
        print("README results table updated.")


def cmd_remind(args: argparse.Namespace) -> None:
    from .notify import run_forever

    if args.install or args.uninstall:
        from . import launchd

        print(launchd.install(Path.cwd()) if args.install else launchd.uninstall())
        return
    try:
        run_forever(_settings(args), interval=args.interval, once=args.once)
    except KeyboardInterrupt:
        print()


def cmd_telegram_setup(args: argparse.Namespace) -> None:
    from .notify import NotifyError, TelegramSender, find_chat_ids

    settings = _settings(args)
    if not settings.telegram_token:
        print("Set TELEGRAM_BOT_TOKEN in .env first (see docs/REMINDERS.md).")
        return
    if settings.telegram_chat_id:
        try:
            TelegramSender(settings.telegram_token, settings.telegram_chat_id)(
                "✅ Personal agent reminders are working."
            )
        except NotifyError as exc:
            print(exc)
            return
        print("Sent a test message. Check Telegram.")
        return
    try:
        chats = find_chat_ids(settings.telegram_token)
    except NotifyError as exc:
        print(exc)
        return
    if not chats:
        print("No messages found. Open your bot in Telegram, send it any message, "
              "then run this again.")
        return
    for chat in chats:
        print(f"Found chat with {chat['name']}: add this line to .env\n"
              f"  TELEGRAM_CHAT_ID={chat['chat_id']}")
    print("Then run `agent telegram-setup` once more to send a test message.")


def main(argv: list[str] | None = None) -> None:
    load_dotenv()
    parser = argparse.ArgumentParser(prog="agent", description=__doc__)
    parser.add_argument("--model")
    parser.add_argument("--effort", choices=["low", "medium", "high", "xhigh", "max"])
    parser.add_argument("--no-web", action="store_true", help="turn off web search and fetch")
    parser.add_argument("--data-dir", help="where tasks, events, notes and files live")
    parser.add_argument("--debug", action="store_true",
                        help="log every API request, including retries (to find slow steps)")
    sub = parser.add_subparsers(dest="command")

    chat = sub.add_parser("chat", help="interactive chat (default)")
    chat.add_argument("--trace", help="write a JSONL trace of model steps to this file")
    chat.set_defaults(func=cmd_chat)

    ask = sub.add_parser("ask", help="run one request and exit")
    ask.add_argument("request")
    ask.add_argument("--yes", action="store_true", help="approve every tool call")
    ask.add_argument("--trace")
    ask.set_defaults(func=cmd_ask)

    ev = sub.add_parser("eval", help="run the eval suite (uses the API, costs money)")
    ev.add_argument("--tasks", default="eval/tasks.yaml")
    ev.add_argument("--only", help="comma-separated task ids")
    ev.add_argument("--level", choices=["basic", "hard"], help="run only these tasks")
    ev.add_argument("--efforts", default="medium", help="e.g. low,medium,high")
    ev.add_argument("--recall", default="on", help="on, off or on,off: put saved notes "
                    "in context before each request (off = the agent must search for them)")
    ev.add_argument("--update-readme", action="store_true")
    ev.set_defaults(func=cmd_eval)

    rep = sub.add_parser(
        "eval-report", help="build the results table from saved runs (no API calls)"
    )
    rep.add_argument("--results", default="eval/results")
    rep.add_argument("--match", default="", help="only settings whose label contains this")
    rep.add_argument("--update-readme", action="store_true")
    rep.set_defaults(func=cmd_eval_report)

    remind = sub.add_parser("remind", help="deliver due reminders (Telegram); no API costs")
    remind.add_argument("--interval", type=int, default=60, help="seconds between checks")
    remind.add_argument("--once", action="store_true", help="check once and exit")
    remind.add_argument("--install", action="store_true",
                        help="macOS: keep running in the background, also after restarts")
    remind.add_argument("--uninstall", action="store_true", help="remove the background service")
    remind.set_defaults(func=cmd_remind)

    tg = sub.add_parser("telegram-setup", help="find your chat id and send a test message")
    tg.set_defaults(func=cmd_telegram_setup)

    args = parser.parse_args(argv)
    if args.debug:
        os.environ["ANTHROPIC_LOG"] = "info"  # the SDK then logs requests and retries
    if not getattr(args, "func", None):
        args.func, args.trace = cmd_chat, None
    if not hasattr(args, "trace"):
        args.trace = None
    if args.trace:
        args.trace = args.trace.replace("{now}", datetime.now().strftime("%Y%m%d-%H%M%S"))
    args.func(args)


if __name__ == "__main__":
    sys.exit(main())
