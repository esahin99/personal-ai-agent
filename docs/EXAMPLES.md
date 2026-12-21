# Example sessions

Real sessions from the terminal chat (`agent`, Claude Opus 5.5, effort medium). Arrows are
tool calls (→) and their results (←), shortened by the CLI. The line in brackets after
each answer shows steps, time, tokens and cost.

## A rule, a booking and a follow-up

The agent saves the rule, works out the date, checks the calendar and books, in one
request. It also decides how to read "meetings" and says so.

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

## Adding to the calendar from a follow-up

Before reminders existed, the agent tracked the flight as a task, said plainly that it
couldn't send notifications, and asked for the missing departure time. The follow-up
answer gets used everywhere it belongs.

```
you › On January 15, 2027 I have a flight to Zurich. Please let me know about it one day in advance
→ add_task(title=Reminder: flight to Zurich tomorrow (Ja…, due=2027-01-14, priority=high, notes=Flight to Zurich on Friday, January 15,…)
  ← {"id": 1, "title": "Reminder: flight to Zurich tomorrow (Jan 15)", "due": "2027-01-14", "priority": "high", "notes": "F…
I added a high-priority task called "Reminder: flight to Zurich tomorrow (Jan 15)", due
Thursday, January 14, 2027. I can't send alerts or notifications, so the reminder only shows
up as a task due that day in your to-do list.

The flight isn't on your calendar yet because I don't know the departure time. If you send
me the time and flight number, I'll add it.
[2 steps · 6s · 23,529 in / 420 out tokens · $0.016]

you › The departure time is at 12 PM
→ list_events(start=2027-01-15T00:00, end=2027-01-15T23:59)
  ← {"from": "2027-01-15T00:00+01:00", "to": "2027-01-15T23:59+01:00", "count": 0, "events": []}
→ update_task(task_id=1, notes=Flight to Zurich on Friday, January 15,…)
  ← {"id": 1, "title": "Reminder: flight to Zurich tomorrow (Jan 15)", "due": "2027-01-14", "priority": "high", "notes": "F…
→ add_event(title=Flight to Zurich, start=2027-01-15T12:00, duration_minutes=90, notes=Departure 12:00 PM. Duration is estimat…)
  ← {"event": {"id": 2, "title": "Flight to Zurich", "start": "2027-01-15T12:00+01:00", "end": "2027-01-15T13:30+01:00", "l…
I added the flight to your calendar: Flight to Zurich on Friday, January 15, 2027, leaving
at 12:00 pm (Berlin time). Nothing else is booked that day. I don't have the arrival time,
so I blocked 1.5 hours until 1:30 pm as a guess. Send me the real arrival time and I'll fix it.

I also added the 12:00 pm departure to your reminder task, which is due Thursday, January 14.
[3 steps · 9s · 37,952 in / 579 out tokens · $0.024]
```

## A real reminder on Telegram

With [Telegram set up](REMINDERS.md), the same kind of request becomes a message on the
phone at 09:00 the day before.

```
you › Reminder the day before of my Zurich flight. The flight is on January 12 2027, at 12 PM
→ set_reminder(message=Tomorrow (Tuesday, January 12) at 12:00…, remind_at=2027-01-11T09:00)
  ← {"reminder": {"id": 1, "message": "Tomorrow (Tuesday, January 12) at 12:00: flight to Zurich. Check in online today and…
I've set a reminder for Monday, January 11, 2027 at 9:00 AM. It says: "Tomorrow (Tuesday,
January 12) at 12:00: flight to Zurich. Check in online today and pack."

You didn't give a time for the reminder, so I picked 9:00 AM. If you'd like it at a
different time, I can change it. I can also put the flight on your calendar.
[2 steps · 78s · 10,677 in / 326 out tokens · $0.064]
```

This session also showed a gap: the flight from the previous session (15 January) was
still on the calendar, and the agent didn't notice the new date. That led to showing the
current calendar, tasks and reminders before every request; see
[What the hard tasks found](../README.md#what-the-hard-tasks-found).
