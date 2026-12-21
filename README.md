# Personal Agent

[![CI](https://github.com/esahin99/personal-ai-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/esahin99/personal-ai-agent/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.10%2B-blue)
![License: MIT](https://img.shields.io/badge/license-MIT-green)
[![Live demo](https://static.streamlit.io/badges/streamlit_badge_black_white.svg)](https://esahin99-personal-ai-agent-appstreamlit-app-juhhyg.streamlit.app/)

A personal assistant that plans and carries out **multi-step tasks** with tools: your
to-do list, calendar, notes, a folder of files, and the web.

**[Try the live demo →](https://esahin99-personal-ai-agent-appstreamlit-app-juhhyg.streamlit.app/)** (sample data, nothing to install, 5 requests per visitor)

## Examples

Real sessions from the terminal chat (`agent`). Arrows are the agent's tool calls and their
results, shortened by the CLI. More in [docs/EXAMPLES.md](docs/EXAMPLES.md).

**Learning a rule and acting on it in one request:**

```
you › Remember I never have meetings on Sundays, then book dinner with Ali this Sunday at 7pm
→ get_current_datetime()
  ← {"datetime": "2026-12-21T14:24+01:00", "weekday": "Monday", "timezone": "Europe/Berlin"}
→ search_notes(query=Sunday meetings)
  ← {"count": 0, "notes": []}
→ save_note(title=No meetings on Sundays, body=User never has meetings on Sundays. Don…, tags=["preference", "scheduling", "rule"])
  ← {"id": 1, "title": "No meetings on Sundays", "body": "User never has meetings on Sundays. Don't schedule work meetings …
This Sunday is December 27, 2026.
→ list_events(start=2026-12-27T00:00, end=2026-12-27T23:59)
  ← {"from": "2026-12-27T00:00+01:00", "to": "2026-12-27T23:59+01:00", "count": 0, "events": []}
→ add_event(title=Dinner with Ali, start=2026-12-27T19:00, duration_minutes=120)
  ← {"event": {"id": 1, "title": "Dinner with Ali", "start": "2026-12-27T19:00+01:00", "end": "2026-12-27T21:00+01:00", "lo…
I saved your rule and booked the dinner.

- Note saved: "No meetings on Sundays." I'm treating social plans like dinner with a friend
  as fine on Sundays, and I wrote that into the note. Tell me if you want Sundays kept
  completely free instead.
- Booked: Dinner with Ali on Sunday, December 27, 2026, from 7:00 to 9:00 pm (Berlin time).
  Nothing else is on your calendar that day. I set it for 2 hours and left the place blank,
  so tell me where you're going if you'd like it added.
[4 steps · 12s · 31,727 in / 781 out tokens · $0.077]

you › We will be going to Kebab Haus Berlin at Miesenbacher Str. 12
→ update_event(event_id=1, location=Kebab Haus Berlin, Miesenbacher Str. 12)
  ← {"event": {"id": 1, "title": "Dinner with Ali", "start": "2026-12-27T19:00+01:00", "end": "2026-12-27T21:00+01:00", "lo…
I added the place to the booking. It's now Dinner with Ali at Kebab Haus Berlin,
Miesenbacher Str. 12, on Sunday, December 27, 2026, from 7:00 to 9:00 pm.
[2 steps · 4s · 22,527 in / 170 out tokens · $0.011]
```

**A reminder that arrives on Telegram** ([setup](docs/REMINDERS.md)):

```
you › Reminder the day before of my Zurich flight. The flight is on January 12 2027, at 12 PM
→ set_reminder(message=Tomorrow (Tuesday, January 12) at 12:00…, remind_at=2027-01-11T09:00)
  ← {"reminder": {"id": 1, "message": "Tomorrow (Tuesday, January 12) at 12:00: flight to Zurich. Check in online today and…
I've set a reminder for Monday, January 11, 2027 at 9:00 AM. It says: "Tomorrow (Tuesday,
January 12) at 12:00: flight to Zurich. Check in online today and pack."

You didn't give a time for the reminder, so I picked 9:00 AM. If you'd like it at a
different time, I can change it. I can also put the flight on your calendar.
```

## What it does

- **Plans and acts.** One request can take many steps: look things up, create tasks,
  move events, write a file, then report back.
- **21 tools** over a local SQLite database and a workspace folder, plus web search and
  web fetch run by the API.
- **Reminds you on Telegram.** "Let me know the day before my flight" becomes a Telegram
  message at that time, sent by a small background process that needs no API calls.
  Setup: [docs/REMINDERS.md](docs/REMINDERS.md).
- **Asks before risky actions.** Deleting something or overwriting a file pauses the
  agent until you approve. The web app shows the pending call with Approve / Decline.
- **Shows its work.** Every tool call and result is visible in the CLI and the web app,
  with steps, time and cost for each request. `--trace` writes a JSONL trace per step.
- **Evaluated.** 21 multi-step tasks (12 basic, 9 hard) are checked by the state the
  agent leaves behind (was the right task created with the right due date?), not by
  matching tool calls. The hard ones include tool failures injected on purpose.

| Area | Tools |
|---|---|
| Time | `get_current_datetime` |
| To-dos | `add_task`, `list_tasks`, `update_task`, `complete_task`, `delete_task` |
| Calendar | `add_event`, `list_events`, `update_event`, `delete_event`, `export_calendar` (.ics) |
| Reminders (sent to Telegram) | `set_reminder`, `list_reminders`, `cancel_reminder` |
| Notes (long-term memory) | `save_note`, `search_notes`, `update_note`, `delete_note` |
| Files | `list_files`, `read_file`, `write_file` (confined to the workspace folder) |
| Web | `web_search`, `web_fetch` (server-side, run by the Claude API) |
| German bureaucracy | `ask_german_bureaucracy`, when [german-bureaucracy-rag](https://github.com/esahin99/german-bureaucracy-rag) is installed |

## Commands

Anything you type goes to the agent, except lines starting with `/`. Those are commands:
they read your data directly, answer instantly and cost nothing, because the model isn't
called. They work the same in the terminal chat and in the web app, where they are also
one-click chips under the chat.

| Command | What you see | Also works |
|---|---|---|
| `/today` | Today at a glance: today's events, tasks due today or overdue, today's reminders | |
| `/events` | Upcoming calendar events for the next 60 days: when, what, where | `/event`, `/calendar` |
| `/tasks` | Open tasks by due date with their id; overdue ones in red, high priority marked | `/task` |
| `/reminders` | Reminders not sent yet, with the time they go out | `/reminder` |
| `/notes` | Saved notes: the rules, preferences and facts the agent reads before every request | `/note`, `/memory` |
| `/files` | Files the agent wrote (checklists, `.ics` invites, plans) and their size | `/file` |
| `/cost` | Tokens and dollars spent in this conversation | |
| `/reset` | Start a new conversation; tasks, events, notes and reminders are kept | `/clear` |
| `/help` | The list of commands | `/?`, `/commands` |
| `/quit` | Leave the chat (terminal only) | `/exit` |

```
you › /tasks

  Open tasks
  #  Task                                         Due         Priority
  1  Prepare slides for the ML interview          Wed 23 Dec  high
  3  Send signed rental contract to landlord      Wed 23 Dec
  2  Book Anmeldung appointment at the Bürgeramt  Sat 26 Dec
  4  Renew gym membership
```

A mistyped command gets a hint (`/evnts` → "Did you mean /events?"). The task ids are
the ones you can refer to in a request, such as "move task 3 to Friday".

## How it works

```mermaid
flowchart LR
    U[User request] --> L{Agent loop}
    L -->|messages + tools| M[Claude]
    M -->|tool_use| P{Risky?}
    P -->|no| T[Run tool]
    P -->|yes| A[Ask user] -->|approved / declined| T
    T -->|tool_result| L
    M -->|final answer| R[Reply + steps + cost]
    T <--> D[(SQLite: tasks, events, notes)]
    T <--> W[/workspace files/]
```

The loop in [`agent.py`](src/personal_agent/agent.py) is written by hand rather than
using a framework, so every part is visible and testable:

1. Send the conversation and tool definitions to the model.
2. If it answers, stop. If it asks for tools, run them and send all results back in one
   message (the model can ask for several calls in one step).
3. Before running a call that deletes or overwrites data, **pause** and return control
   to the caller. `resolve()` resumes with the user's decisions, so the same loop works
   in a blocking CLI and in a web app that reruns on every click.
4. Stop at a step limit (default 15) and say so, instead of looping forever.

Details that matter in practice:

- **Errors go back to the model, not up the stack.** A wrong id or a bad date returns an
  error result with a hint ("Call list_tasks to see the ids"), and the model fixes its call.
- **Strict tool schemas** (`strict: true`) guarantee the inputs match the schema.
- **Prompt caching** of the growing conversation: each step re-reads the same prefix, so
  later steps cost a fraction of the first.
- **Pinned time.** Tools read "now" from settings, so evals with "next Friday" are
  reproducible.
- **Sandboxed files.** Paths are resolved and rejected if they leave the workspace.
- **Context before every request.** The agent gets its saved notes (preferences, rules,
  facts) and the current state (date, next 60 days of events, open tasks, reminders) in
  front of each message. See [what the eval found](#what-the-hard-tasks-found) for why
  this isn't left to search tools.
- **Fallback on refusal.** If the model declines a request, the API retries it on a
  fallback model in the same call.

## Evaluation

[`eval/tasks.yaml`](eval/tasks.yaml) has 21 tasks. Each one starts from a fresh world
(tasks, events, notes, files) with "now" pinned to Monday 4 January 2027, and checks the
result.

**Basic (12):** turn an email's to-dos into dated tasks, move a meeting, notice a calendar
clash, recall a case number from notes, write a week plan and export the calendar, and
ask instead of guessing when "delete the call task" matches two tasks.

**Hard (9):**

| Task | What makes it hard |
|---|---|
| `plan-week-with-rules` | 4 events on different days that respect rules saved in notes (no meetings before 10am, German course on Wednesday evening) and an existing interview |
| `rule-in-notes` | "Book dinner on the 10th": the 10th is a Sunday and a saved note says never on Sundays |
| `dentist-moved` | Update a note and *every* dentist appointment, including one outside the default 14-day calendar view, without touching a café on the same street |
| `overdue-cleanup` | Bulk edits with an exception: tax tasks get different handling, and "Grundsteuer" is a tax too |
| `find-free-slot` | A packed Thursday with exactly one 90-minute gap |
| `flaky-calendar` | The first two calendar writes fail with a temporary error: retry without losing or duplicating events |
| `expenses-vs-budget` | Read a CSV, total it by category, compare with a budget from notes, write a report and add tasks only for the categories over budget |
| `web-burgeramt` | Find the official booking site on the web, save it, and link it in a task |
| `date-changed` | "Remind me before my flight on the 12th" while the calendar has the same flight on the 15th |

A task looks like this:

```yaml
- id: reschedule
  setup:
    events:
      - {title: Team sync, start: "2027-01-06T10:00", duration_minutes: 30}
  prompt: Move my team sync to Thursday, same time.
  checks:
    - {type: event, title: [team sync], start: "2027-01-07T10:00", duration_minutes: 30}
    - {type: no_event, title: [team sync], date: "2027-01-06"}
```

### What the hard tasks found

The first version gave the agent a `search_notes` tool and an instruction to check notes
before scheduling. On the first run with the hard tasks (85% on low effort, 90% on
medium and high):

- **`rule-in-notes` failed at every effort level.** Asked to book dinner on the 10th, the
  agent booked it, although the 10th is a Sunday and a saved note says never on Sundays.
  At high effort it even added a task to reserve the table. The request shares no words
  with the rule, so nothing prompted a search, and "check notes first" in the system
  prompt was not enough.
- **`plan-week-with-rules` failed on low effort only.** The study block was put at
  19:00 on Wednesday, overlapping the German course from the notes.

The fix was architectural, not a better prompt: put the notes in front of the model on
every request (**notes recall**), since a personal agent's notes are small.

With notes recall, all 20 tasks pass at every effort level. Across the 5 runs without
it, the same two tasks keep failing: `rule-in-notes` in 4 of 5 and `plan-week-with-rules`
in 3 of 5 (the study block lands on the German course). The medium /
recall-off run was cut short by API credits after 19 tasks (18 passed). Each setting was
run once, so treat single-task differences between effort levels as noise.

The same thing happened in real use: asked to "remind me the day before my Zurich flight
on the 12th", the agent set the reminder but never noticed a "Flight to Zurich" already on
the calendar for the 15th. So the current calendar, tasks and reminders are now shown
up front too (`AGENT_STATE`), and the `date-changed` task covers it. The results below
were measured before that change and before `date-changed` was added.

Results (`agent eval --efforts low,medium,high --recall on,off --update-readme`; to rebuild
the table from saved runs without calling the API: `agent eval-report --update-readme`):

<!-- eval-results:start -->
| Setting | Task success | Checks passed | Avg steps | Avg tool calls | Avg cost | Avg time |
|---|---|---|---|---|---|---|
| claude-opus-5-5 / low | 100% | 100% | 2.8 | 2.8 | $0.014 | 6s |
| claude-opus-5-5 / medium | 100% | 100% | 2.9 | 3.0 | $0.016 | 7s |
| claude-opus-5-5 / high | 100% | 100% | 3.0 | 3.2 | $0.018 | 7s |

_12 tasks, run on 2026-12-21._
<!-- eval-results:end -->

## Quick start

```bash
git clone https://github.com/esahin99/personal-ai-agent.git
cd personal-ai-agent
python -m venv .venv && source .venv/bin/activate
pip install -e ".[app,dev]"
cp .env.example .env          # add your ANTHROPIC_API_KEY

agent                         # chat in the terminal
agent ask "What's on my calendar this week?"
streamlit run app/streamlit_app.py   # web app
agent remind --install        # macOS: send reminders to Telegram in the background
agent eval                    # run the eval suite (uses the API)
pytest                        # tests, no API key needed
```

Your data lives in `~/.personal-agent/` (change it with `AGENT_DATA_DIR`). Other
settings are in [`.env.example`](.env.example).

### Optional: German bureaucracy tool

With [german-bureaucracy-rag](https://github.com/esahin99/german-bureaucracy-rag) installed
next to it, the agent gets `ask_german_bureaucracy`: cited answers about visas, Anmeldung
and taxes from official sources.

```bash
pip install -e "../german-bureaucracy-rag[full]"   # into the agent's venv
cd ../german-bureaucracy-rag && bureaucracy-rag ingest && cd -   # once, if not built yet
agent                                              # banner: "German bureaucracy tool: on"
```

The index is found in the RAG checkout's `.chroma` folder (or set `CHROMA_DIR` to an
absolute path). Each answer costs about $0.04 on top of the agent's own request.

## Project layout

```
src/personal_agent/
  agent.py        the agent loop: tool calls, approvals, step limit, tracing
  tools/          tasks, calendar, reminders, notes, files, clock, optional RAG bridge
  notify.py       delivers due reminders to Telegram
  evaluation.py   eval harness: set up a world, run, check the resulting state
  cli.py          terminal chat, one-shot requests, eval runner
  commands.py     slash commands (/today, /tasks, ...) shared by the CLI and the web app
  storage.py      SQLite
app/              Streamlit web app
eval/tasks.yaml   eval tasks
tests/            unit tests with a scripted fake model (no API calls)
```

## Stack

Python · Claude API (Opus 5.5, tool use, server-side web search) · SQLite ·
Streamlit · pytest · ruff · GitHub Actions

## License

MIT
