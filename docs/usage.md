# Usage Guide

Detailed guide for operating the Twitter Bookmarks Manager.

## Table of Contents

- [First-Time Setup](#first-time-setup)
- [Web Interface](#web-interface)
- [CLI Sync](#cli-sync)
- [Scheduling with Cron](#scheduling-with-cron)
- [API Reference](#api-reference)
- [Troubleshooting](#troubleshooting)

---

## First-Time Setup

### 1. Install Dependencies

```bash
cd twitter-bookmarks-app
uv sync
uv run playwright install chromium
```

If not using `uv`:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
playwright install chromium
```

### 2. Configure Environment

```bash
cp .env.example .env
```

Edit `.env`:

```ini
OPENAI_API_KEY=sk-...
TWITTER_USERNAME=your_handle
TWITTER_PASSWORD=your_password
FLASK_SECRET_KEY=any-random-string-here
```

Optional:

```ini
DATABASE_PATH=./data/bookmarks.db
BROWSER_DATA_DIR=./browser_data
SUMMARIZER_MODEL=gpt-4.1-nano
```

### 3. Establish Browser Session

The scraper uses Playwright to automate a Chromium browser. The first run must be non-headless so you can complete Twitter's login flow (which may include CAPTCHAs or phone verification).

**Option A: Via the web UI**

1. Run `uv run app.py`
2. Go to http://localhost:5000/sync
3. Check "Show browser window"
4. Click "Run Scrape"
5. Complete login in the browser that opens
6. The session saves to `browser_data/`

**Option B: Via CLI**

```bash
uv run sync.py --scrape
```

Without `--headless`, the browser window opens for interactive login.

After the first successful login, all future runs can use `--headless` or leave "Show browser window" unchecked.

---

## Web Interface

Start the app:

```bash
uv run app.py
```

Open http://localhost:5000.

### Dashboard (`/`)

The home page shows:

- **Stats cards** -- Total bookmarks, folder count, summary count
- **Folder chips** -- Quick links to filter tweets by folder
- **Recent summaries** -- Latest daily summaries with key themes
- **Recent tweets** -- Last 10 imported tweets

### Tweets (`/tweets`)

Browse all bookmarks with:

- **Folder filter** -- Dropdown to show only one folder
- **Date filter** -- Pick a specific date
- **Pagination** -- 20 tweets per page
- **Tweet cards** -- Author avatar, handle, content, media gallery, folder badge, link to original tweet

### Summaries (`/summaries`)

Two-column layout:

- **Left**: Daily summaries with date, tweet count, key themes
- **Right**: Folder summaries with folder badge and key topics
- **Folder filter**: Narrow folder summaries to one folder

### Chat (`/chat`)

Interactive conversation with your bookmarks:

- Ask questions: "What are the main themes in my bookmarks?"
- Brainstorm: "Give me 5 tweet ideas based on my bookmarks"
- Explore: "What topics should I explore more?"
- Analyze: "Summarize the most insightful tweets"

The chat maintains conversation history (last 20 messages) per browser session. Click "New Chat" to reset.

The assistant has access to your 50 most recent tweets and 5 most recent daily summaries as context.

### Search (`/search`)

Full-text search across tweet content. Results display as tweet cards with the same format as the Tweets page.

### Sync (`/sync`)

Control panel for triggering scrape and summarize jobs from the browser.

**Action cards:**

| Card | What it does |
|------|-------------|
| Scrape Bookmarks | Import new tweets from Twitter |
| Batch Summarize | Generate AI summaries for unsummarized dates |
| Full Sync | Run scrape then summarize in sequence |

**Options:**

- **Show browser window** -- Uncheck for headless mode. Check when you need to log in interactively (first run, or after deleting `browser_data/`).

**Status panel** (appears when a job is running):

- Phase pill (color-coded: blue=scraping, yellow=submitting/polling, purple=processing, green=done, red=error)
- Progress bar with completed/total count (during batch polling)
- Latest status message
- Scrollable log viewer (dark background, monospace, last 50 lines)
- Cancel button (best-effort; checked between poll iterations)

**Result panel** (after completion):

- Count of new tweets scraped
- Count of new summaries created
- Links to Tweets and Summaries pages

Only one sync job can run at a time. Buttons are disabled while a job is in progress. If you refresh the page, it picks up the in-progress job automatically.

---

## CLI Sync

`sync.py` is a standalone script for automation. It logs to both stdout and `sync.log`.

### Commands

```bash
# Full sync (scrape + batch summarize)
uv run sync.py

# Scrape only
uv run sync.py --scrape

# Summarize only
uv run sync.py --summarize

# Use synchronous API instead of Batch API
uv run sync.py --summarize --no-batch

# Run headless (requires saved session)
uv run sync.py --headless

# Summarize last N days (default: 7)
uv run sync.py --summarize --days 30

# Adjust batch polling
uv run sync.py --summarize --poll-interval 60 --max-wait 7200
```

### Behavior

- **Default** (no flags): runs both scrape and summarize
- **`--scrape` only**: skips summarization
- **`--summarize` only**: skips scraping
- **Batch API** (default): submits all summarization requests as one OpenAI batch, polls until complete, processes results. 50% cheaper than synchronous.
- **Fallback**: if the batch fails, automatically falls back to synchronous API
- **Deduplication**: stops scrolling a folder after 5 consecutive known tweets
- **Resummarization**: skips dates where no new tweets have been added since the last summary

### Exit Codes

- `0`: Success
- `1`: Failure (with error logged)

---

## Scheduling with Cron

Add to crontab (`crontab -e`):

```bash
# Daily sync at 6 AM
0 6 * * * cd /path/to/twitter-bookmarks-app && /path/to/.venv/bin/python sync.py --headless >> sync.log 2>&1
```

Requirements:
- A saved browser session in `browser_data/` (from a prior interactive login)
- `.env` file present in the project root
- The `playwright` browsers installed (`playwright install chromium`)

Monitor with:

```bash
tail -f sync.log
```

---

## API Reference

All API responses are JSON.

### Tweets

```
GET /api/tweets?folder=Tech&date=2025-01-28&limit=50&offset=0
```

Returns: `{"tweets": [{"tweet_id": "...", "author_username": "...", "content": "...", ...}]}`

### Search

```
GET /api/search?q=machine+learning&limit=50
```

Returns: `{"results": [...]}`

### Daily Summaries

```
GET /api/summaries/daily?limit=30
```

Returns: `{"summaries": [{"summary_date": "2025-01-28", "summary": "...", "key_themes": [...], ...}]}`

### Folder Summaries

```
GET /api/summaries/folder?folder=Tech&limit=30
```

Returns: `{"summaries": [{"folder": "Tech", "summary_date": "...", "summary": "...", ...}]}`

### Chat

```
POST /api/chat
Content-Type: application/json

{"message": "What are the main themes in my bookmarks?"}
```

Returns: `{"response": "Based on your bookmarks, the main themes are..."}`

### Chat Reset

```
POST /api/chat/reset
```

Returns: `{"status": "ok"}`

### Stats

```
GET /api/stats
```

Returns: `{"tweet_count": 367, "folder_count": 5, "folders": ["Tech", ...], "dates_count": 42}`

### Sync Start

```
POST /api/sync/start
Content-Type: application/json

{"scrape": true, "summarize": true, "headless": false}
```

Returns: `{"status": "started"}` or `409` if a job is already running.

### Sync Status

```
GET /api/sync/status
```

Returns:

```json
{
  "running": true,
  "phase": "summarize",
  "status": "polling_batch",
  "message": "Batch validating: 42/100 completed",
  "progress": "42/100",
  "error": null,
  "log": ["2025-01-28 10:00:00 - INFO - ...", "..."],
  "result": null
}
```

Status values: `idle`, `scraping`, `submitting_batch`, `polling_batch`, `processing_results`, `done`, `error`.

### Sync Cancel

```
POST /api/sync/cancel
```

Returns: `{"status": "cancel_requested"}` or `400` if no job is running.

Cancellation is best-effort -- the cancel flag is checked between batch poll iterations and between scrape/summarize phases.

---

## Troubleshooting

### Login Issues

**Symptom:** "Scrape failed: Login failed" or timeout on password field.

**Cause:** No saved browser session, or Twitter blocked the automated login.

**Fix:**
1. Delete `browser_data/` if it exists (corrupted session)
2. Run with browser visible (check "Show browser window" on /sync, or omit `--headless` on CLI)
3. Complete any CAPTCHAs or verification challenges manually
4. The session saves automatically for future headless runs

### No Tweets Scraped

**Symptom:** "No new tweets found" or 0 new tweets.

**Cause:** All bookmarks already in database, or scraper couldn't load the page.

**Fix:**
- Check that you have bookmarks on Twitter
- Check `sync.log` for detailed error messages
- Try running non-headless to see what the browser is doing

### Batch API Slow

**Symptom:** Batch stays in "validating" or "in_progress" for a long time.

**Cause:** OpenAI processes batches on a best-effort basis with up to 24h window.

**Fix:**
- This is normal. Batches are typically processed within 5-30 minutes, but can take longer.
- The CLI default timeout is 1 hour (`--max-wait 3600`). Increase with `--max-wait 86400` for full 24h window.
- The web UI polls indefinitely until the batch completes or fails.
- Use `--no-batch` for immediate (but 2x more expensive) synchronous processing.

### OpenAI Rate Limits

**Symptom:** 429 errors in sync.log, "Aborting: 3 consecutive quota errors".

**Cause:** OpenAI API rate limit or billing quota exceeded.

**Fix:**
- Check your billing at https://platform.openai.com/settings/organization/billing
- Use the Batch API (default) which has separate, higher rate limits
- Wait and retry later

### Database Issues

**Symptom:** Errors about missing tables or corrupt database.

**Fix:**
- Delete `data/bookmarks.db` -- it will be recreated on next run
- The schema auto-creates via SQLAlchemy on first access

### Chat Not Working

**Symptom:** Chat returns errors or empty responses.

**Cause:** Missing or invalid `OPENAI_API_KEY`, or no tweets in database for context.

**Fix:**
- Verify `OPENAI_API_KEY` in `.env`
- Run a scrape first to populate the database with tweets
- Check the Flask console for error details
