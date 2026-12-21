# Deploying the live demo on Streamlit Community Cloud

Free hosting straight from this GitHub repo. In demo mode every visitor gets their own
throwaway copy of sample data (tasks, calendar, notes), and nothing is shared between
visitors or kept after they leave.

What demo mode turns off or limits, to keep it cheap and safe:

| | Demo | Your own install |
|---|---|---|
| Data | sample data per visitor, deleted after | `~/.personal-agent` |
| Web search / fetch | off | on |
| Telegram reminders | never sent (shown in the sidebar) | sent |
| Effort | low (`AGENT_EFFORT` to change) | medium |
| Requests | 5 per visitor, 60 per day, $1 per day | no limit |

A demo request costs about $0.01-0.03.

## Steps

1. **Cap your API spend.** At [platform.claude.com](https://platform.claude.com), go to
   Settings → Limits and set a monthly spend limit. A separate API key just for the demo
   lets you revoke it on its own.
2. Go to [share.streamlit.io](https://share.streamlit.io), sign in with GitHub, and click
   **Create app** → **Deploy a public app from GitHub**.
3. Repository `esahin99/personal-ai-agent`, branch `main`, main file
   `app/streamlit_app.py`. Under **Advanced settings**, choose Python 3.12 and paste into
   **Secrets**:

   ```toml
   ANTHROPIC_API_KEY = "sk-ant-..."
   AGENT_DEMO = "1"
   MAX_REQUESTS_PER_SESSION = "5"
   MAX_REQUESTS_PER_DAY = "60"
   MAX_USD_PER_DAY = "1.00"
   ```

   Do **not** add the Telegram settings here.
4. Click **Deploy**, then put the app's URL in the README.

Live: https://esahin99-personal-ai-agent-appstreamlit-app-juhhyg.streamlit.app/

The daily limits are counted inside the running app and reset if it restarts, so the
spend limit from step 1 is the real safety net. Apps sleep after a few days without
visitors and wake up on the next visit.
