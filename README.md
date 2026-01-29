# Twitter Bookmarks Manager

A self-hosted app that scrapes your Twitter/X bookmarks, stores them in SQLite, generates AI-powered summaries via the OpenAI API, and provides a web interface for browsing, searching, and chatting with your saved content.

## Features

- **Bookmark Scraping** -- Playwright browser automation scrapes bookmarks across all your folders
- **Deduplication** -- Only downloads new bookmarks; stops early when it hits known tweets
- **AI Summaries** -- Daily and per-folder summaries via OpenAI (synchronous or 50%-cheaper Batch API)
- **Web Interface** -- Dashboard, tweet browser, summary viewer, full-text search, and chat
- **Sync UI** -- Trigger scrape and summarize from the browser with live progress and log streaming
- **Chat** -- Ask questions about your bookmarks, brainstorm content ideas, find patterns
- **Cron-Ready** -- `sync.py` runs standalone for scheduled daily syncs

## Quick Start

```bash
# 1. Clone and install
cd twitter-bookmarks-app
uv sync                       # or: pip install -r requirements.txt
uv run playwright install chromium

# 2. Configure
cp .env.example .env
# Edit .env with your credentials (see Configuration below)

# 3. First login (opens browser window for manual Twitter login)
uv run python -c "
from src.scraper import TwitterBookmarksScraper
from playwright.sync_api import sync_playwright
import os; from dotenv import load_dotenv; load_dotenv()
s = TwitterBookmarksScraper(browser_data_dir='./browser_data', headless=False)
with sync_playwright() as pw:
    s._setup_browser(pw)
    s.login(os.getenv('TWITTER_USERNAME'), os.getenv('TWITTER_PASSWORD'))
    input('Login complete. Press Enter to close.')
    s.browser.close()
"

# 4. Start the web app
uv run app.py
# Visit http://localhost:5000
```

After the first login, your browser session is saved to `browser_data/` and future scrapes can run headless.

## Configuration

Copy `.env.example` to `.env` and fill in:

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `OPENAI_API_KEY` | Yes | -- | OpenAI API key for summaries and chat |
| `TWITTER_USERNAME` | Yes | -- | Your Twitter/X username |
| `TWITTER_PASSWORD` | Yes | -- | Your Twitter/X password |
| `FLASK_SECRET_KEY` | Production | `dev-secret-key-...` | Flask session encryption key |
| `DATABASE_PATH` | No | `./data/bookmarks.db` | SQLite database file path |
| `BROWSER_DATA_DIR` | No | `./browser_data` | Playwright persistent session directory |
| `SUMMARIZER_MODEL` | No | `gpt-4.1-nano` | OpenAI model used for summarization |

## Usage

### Web UI

Start the app with `uv run app.py` and open http://localhost:5000.

| Page | Path | Description |
|------|------|-------------|
| Dashboard | `/` | Stats, folders, recent summaries and tweets |
| Tweets | `/tweets` | Browse all bookmarks with folder/date filters |
| Summaries | `/summaries` | Daily and folder AI summaries |
| Chat | `/chat` | Ask questions about your bookmarks |
| Search | `/search` | Full-text search across tweet content |
| Sync | `/sync` | Trigger scrape/summarize with live status |

The **Sync** page offers three actions:
- **Scrape Bookmarks** -- Import new tweets from Twitter
- **Batch Summarize** -- Generate summaries for unsummarized dates via Batch API
- **Full Sync** -- Run both in sequence

Check "Show browser window" for the first scrape (or after clearing `browser_data/`) so you can authenticate interactively.

### CLI Sync

```bash
# Full sync: scrape + batch summarize
uv run sync.py

# Scrape only
uv run sync.py --scrape

# Summarize only (batch API, default)
uv run sync.py --summarize

# Summarize with synchronous API (no batching)
uv run sync.py --summarize --no-batch

# Headless scrape (requires saved session)
uv run sync.py --headless

# Summarize last 30 days
uv run sync.py --summarize --days 30

# Custom batch polling
uv run sync.py --summarize --poll-interval 60 --max-wait 7200
```

### Cron Job

```bash
# Run daily at 6 AM
0 6 * * * cd /path/to/twitter-bookmarks-app && /path/to/.venv/bin/python sync.py --headless >> sync.log 2>&1
```

### Production

```bash
gunicorn -w 4 -b 0.0.0.0:5000 app:app
```

## API Endpoints

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/api/tweets` | GET | List tweets (`?folder=`, `?date=`, `?limit=`, `?offset=`) |
| `/api/search` | GET | Search tweets (`?q=`, `?limit=`) |
| `/api/summaries/daily` | GET | Daily summaries (`?limit=`) |
| `/api/summaries/folder` | GET | Folder summaries (`?folder=`, `?limit=`) |
| `/api/chat` | POST | Send chat message (`{"message": "..."}`) |
| `/api/chat/reset` | POST | Clear chat history |
| `/api/stats` | GET | Database statistics |
| `/api/sync/start` | POST | Start sync job (`{"scrape": bool, "summarize": bool, "headless": bool}`) |
| `/api/sync/status` | GET | Current sync state (phase, progress, logs) |
| `/api/sync/cancel` | POST | Request cancellation of running sync |

## Project Structure

```
twitter-bookmarks-app/
├── app.py                # Flask web app + sync API routes
├── sync.py               # CLI sync orchestrator (cron-ready)
├── requirements.txt      # Python dependencies
├── .env.example          # Configuration template
├── src/
│   ├── database.py       # SQLite ORM (SQLAlchemy)
│   ├── scraper.py        # Playwright Twitter scraper
│   └── summarizer.py     # OpenAI summarization + chat
├── templates/
│   ├── base.html         # Layout with nav bar
│   ├── index.html        # Dashboard
│   ├── tweets.html       # Tweet browser
│   ├── summaries.html    # Summary viewer
│   ├── chat.html         # Chat interface
│   ├── search.html       # Search page
│   └── sync.html         # Sync control panel
├── docs/                 # Documentation
│   ├── usage.md          # Detailed usage guide
│   ├── architecture.md   # Design and architecture
│   └── prompt.md         # Master prompt for recreating with Claude Code
├── data/                 # SQLite database (created at runtime)
└── browser_data/         # Playwright session (created at first login)
```

## Troubleshooting

**Login fails:** Twitter may present CAPTCHAs or phone verification. Run the first login with the browser visible (check "Show browser window" on the Sync page, or use `--headless` flag off). Complete any challenges manually; the session persists afterward.

**"Scrape failed: Login failed" in web UI:** You need to establish a browser session first. Either use the CLI login snippet from Quick Start, or check "Show browser window" on the Sync page.

**No folders found:** Bookmark folders require Twitter/X Premium. Without it, all bookmarks appear under "All Bookmarks".

**Batch API timeout:** The default max wait is 1 hour. OpenAI batches can take up to 24h. Increase `--max-wait` for CLI or wait and re-trigger from the Sync page.

**OpenAI rate limits:** If you hit 429 errors during synchronous summarization, the CLI will abort after 3 consecutive failures. Use the Batch API (default) to avoid per-request rate limits.

## License

Private project. Not licensed for redistribution.
