# Deploying the ASX Scanner as a website

This turns the scanner into a small website you can open from your phone or
laptop via a link — no Python install needed on your end after deployment.

## What you're deploying

- `app.py` — the server (Flask). Handles scanning, settings, and serves the page.
- `templates/index.html` — the page you'll see in the browser.
- `requirements.txt` / `Procfile` — tell the hosting platform what to install and how to run it.

## Recommended: Render.com (free tier, easiest)

1. **Create a GitHub repo** with these files (`app.py`, `templates/index.html`,
   `requirements.txt`, `Procfile`) — Render deploys from a GitHub repo.
   If you don't already use GitHub, create a free account at github.com,
   make a new repository, and upload these files via the "Add file ->
   Upload files" button in the browser (no command line needed).

2. **Sign up at render.com** (free) and click **New -> Web Service**.

3. Connect your GitHub repo. Render will detect `Procfile` automatically.
   - **Build command:** `pip install -r requirements.txt`
   - **Start command:** `gunicorn app:app` (already in the Procfile)
   - **Instance type:** Free

4. Click **Create Web Service**. After a couple of minutes you'll get a
   URL like `https://asx-scanner.onrender.com` — that's your site.

5. Open it on your phone or laptop, bookmark it, done.

### Important: free tier and the daily auto-run

Render's free web services "spin down" after 15 minutes of no traffic, and
spin back up on the next visit. This means the in-app daily scheduler
might get skipped if nobody has visited the site around your scheduled
time — the app simply isn't running, so it can't check the clock.

**Fix: add a Render Cron Job (also free)** that hits the scan endpoint once
a day, which both wakes the app up and triggers a scan reliably:

1. In Render, click **New -> Cron Job**.
2. Command: `curl -X POST https://YOUR-APP-URL.onrender.com/api/scan`
3. Schedule: e.g. `30 7 * * 1-5` (7:30am UTC = 5:30pm AEST, weekdays only —
   adjust for your timezone/daylight saving).
4. Save. This now runs independently of whether the web app was already
   awake or asleep.

You can still also use the **"Run scan now"** button on the page itself
whenever you want a manual check — both work side by side.

## Alternative: Railway.app or PythonAnywhere

Both also offer free/low-cost tiers and similar GitHub-based deployment
flows if you'd rather not use Render. PythonAnywhere in particular has a
genuinely free "Scheduled Tasks" feature that's well suited to triggering
`/api/scan` daily, with no separate cron service to configure.

## Running it locally first (optional, to test before deploying)

```bash
pip install -r requirements.txt
python app.py
```

Then open `http://127.0.0.1:5000` in your browser. This is a good way to
confirm everything works before pushing it to a host.

## Notes

- Scan results are stored as JSON/CSV files next to `app.py` on the
  server. Free hosting tiers sometimes wipe this storage on redeploys —
  fine for this use case since a fresh scan regenerates everything daily,
  but don't rely on it for long-term history without adding a database.
- This is for personal research/screening only, not financial advice.
