# Reminders on Telegram

Ask the agent to remind you of something ("tell me the day before my flight") and it
schedules a reminder. A small background process, `agent remind`, sends it to you on
Telegram at that time. Sending reminders doesn't use the Claude API, so it costs nothing.

## 1. Create a bot (2 minutes)

1. In Telegram, open a chat with **@BotFather** and send `/newbot`.
2. Pick a name and a username ending in `bot`. BotFather replies with a **token** like
   `123456789:AAH...`.
3. Add it to `.env`:
   ```
   TELEGRAM_BOT_TOKEN=123456789:AAH...
   ```
4. Open your new bot in Telegram and send it any message (e.g. "hi"). Bots can only
   message people who have written to them first.

## 2. Find your chat id and test

```bash
agent telegram-setup
```

It prints a line like `TELEGRAM_CHAT_ID=987654321`. Add it to `.env`, then run
`agent telegram-setup` again: you should get a test message in Telegram.

## 3. Keep it running

Reminders are only sent while `agent remind` runs. On a Mac, run this once from the
repo folder:

```bash
agent remind --install
```

It registers a background service with launchd: it starts when you log in and restarts
if it stops. Its log is in `~/Library/Logs/personal-agent-reminders.log`. Remove it with
`agent remind --uninstall`.

Elsewhere, run `agent remind` in a terminal (or `agent remind --once` from cron).

## How it works

- The agent has three tools: `set_reminder`, `list_reminders` and `cancel_reminder`.
  Reminders are rows in the same SQLite database as tasks and events.
- `agent remind` checks every minute for due reminders and sends them with the Telegram
  Bot API (`sendMessage`).
- A reminder is marked as sent only after Telegram accepts it. If your laptop was asleep
  or offline, it goes out as soon as it's back, marked as late.
- In the chat, `/reminders` lists what's scheduled.
