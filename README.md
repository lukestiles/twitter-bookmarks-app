# Twitter Bookmarks Manager

A desktop app that scrapes your Twitter/X bookmarks, stores them in SQLite, generates AI-powered summaries, and provides a UI for browsing, searching, and chatting with your saved content. Runs as an Electron app with a Python/Flask backend.

## Features

- **Desktop App** -- Electron shell wrapping a Flask backend; all data stored locally
- **Bookmark Scraping** -- Playwright browser automation (using system Google Chrome) scrapes bookmarks across all your folders
- **Deduplication** -- Only downloads new bookmarks; stops early when it hits known tweets
- **AI Summaries** -- Daily and per-folder summaries via OpenAI, Anthropic, or Ollama (synchronous or Batch API)
- **Web Interface** -- Dashboard, tweet browser, summary viewer, full-text search, and chat
- **Sync UI** -- Trigger scrape and summarize from the app with live progress and log streaming
- **Chat** -- Ask questions about your bookmarks, brainstorm content ideas, find patterns (persisted across restarts)
- **Cron-Ready** -- `sync.py` runs standalone for scheduled daily syncs
- **Offline CSS** -- Pre-built Tailwind CSS, no CDN dependency

## Prerequisites

| Dependency | Version | Purpose |
|------------|---------|---------|
| Python | 3.11+ | Backend runtime |
| [uv](https://docs.astral.sh/uv/) | latest | Python package manager (or use pip) |
| Node.js | 18+ | Electron desktop shell |
| Google Chrome | latest | Browser automation via Playwright `channel="chrome"` |

## Quick Start (Desktop App)

```bash
# 1. Install Python dependencies
cd twitter-bookmarks-app
uv sync                       # or: pip install -r requirements.txt

# 2. Configure
cp .env.example .env
# Edit .env with your credentials (see Configuration below)

# 3. Install Electron and launch
cd electron
npm install
npm start
```

On first scrape, a visible Chrome window opens automatically for Twitter login. After authentication, the session is saved and all future scrapes run headless.

### Alternative: Browser-only (no Electron)

```bash
FLASK_PORT=5151 uv run app.py
# Visit http://localhost:5151
```

## Configuration

Copy `.env.example` to `.env` and fill in:

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `OPENAI_API_KEY` | Yes* | -- | OpenAI API key for summaries and chat |
| `ANTHROPIC_API_KEY` | Yes* | -- | Anthropic API key (if using Anthropic provider) |
| `TWITTER_USERNAME` | Yes | -- | Your Twitter/X username |
| `TWITTER_PASSWORD` | Yes | -- | Your Twitter/X password |
| `FLASK_SECRET_KEY` | Production | `dev-secret-key-...` | Flask session encryption key |
| `FLASK_PORT` | No | `5151` | Port for the Flask backend |
| `DATABASE_PATH` | No | `./data/bookmarks.db` | SQLite database file path |
| `BROWSER_DATA_DIR` | No | `./browser_data` | Playwright persistent session directory |
| `SUMMARIZER_MODEL` | No | `gpt-4.1-nano` | Default model for summarization |

*Only the key for your chosen provider is required. Configure providers in the Settings UI.

## Usage

### Desktop App

Launch with `cd electron && npm start`. The Electron shell spawns Flask automatically and opens the UI.

| Page | Path | Description |
|------|------|-------------|
| Chat | `/` | Ask questions about your bookmarks |
| Summaries | `/summaries` | Daily and folder AI summaries |
| Tweets | `/tweets` | Browse all bookmarks with folder/date filters |
| Dashboard | `/dashboard` | Stats, folders, sync controls |

The **Dashboard** offers three sync actions:
- **Scrape Bookmarks** -- Import new tweets from Twitter
- **Batch Summarize** -- Generate daily summaries for days with new bookmarks
- **Full Sync** -- Run both in sequence

On first scrape, a visible Chrome window opens automatically for Twitter login. After authentication completes, the browser closes and scraping continues headless. Future scrapes are fully headless.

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

### Running Tests

```bash
uv run python -m pytest tests/ -v
```

100 tests covering API routes, dashboard, database, summarizer, parameter validation, settings, and batch resume.

### Production Build

Requires all prerequisites above plus PyInstaller (`uv sync` installs it as a dev dependency).

```bash
# Build standalone app (PyInstaller + Electron)
bash build/build-electron.sh

# Output: electron/dist/
#   macOS: Twitter Bookmarks-<version>-arm64.dmg
#   Windows: Twitter Bookmarks Setup <version>.exe
#   Linux: Twitter Bookmarks-<version>.AppImage
```

The build script runs four steps:
1. **PyInstaller** bundles the Python backend into `dist/app/`
2. Copies the bundle into `electron/resources/python-backend/`
3. Runs `npm install` in `electron/`
4. Runs `electron-builder` to produce the platform installer

The Playwright Python driver is included in the bundle, but browser binaries are not -- the app uses the system-installed Google Chrome at runtime.

### Rebuilding Tailwind CSS

Only needed if you modify HTML templates:

```bash
npx tailwindcss -i tailwind-input.css -o static/tailwind.min.css --minify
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
| `/api/settings` | GET/POST | Read/write provider settings |
| `/api/sync/start` | POST | Start sync job (`{"scrape": bool, "summarize": bool}`) |
| `/api/sync/status` | GET | Current sync state (phase, progress, logs) |
| `/api/sync/cancel` | POST | Request cancellation of running sync |

## Project Structure

```
twitter-bookmarks-app/
├── app.py                  # Flask web app + sync API routes
├── sync.py                 # CLI sync orchestrator (cron-ready)
├── pyproject.toml          # uv project config + pytest settings
├── requirements.txt        # Python dependencies
├── uv.lock                 # Locked Python dependency versions
├── .env.example            # Configuration template
├── tailwind.config.js      # Tailwind CSS build config
├── tailwind-input.css      # Tailwind source
├── src/
│   ├── database.py         # SQLite ORM (SQLAlchemy)
│   ├── scraper.py          # Playwright Twitter scraper (system Chrome)
│   └── summarizer.py       # AI summarization + chat (OpenAI/Anthropic/Ollama)
├── templates/
│   ├── base.html           # Layout with nav bar + settings modal
│   ├── dashboard.html      # Dashboard + sync controls
│   ├── tweets.html         # Tweet browser
│   ├── summaries.html      # Summary viewer
│   └── chat.html           # Chat interface
├── static/
│   └── tailwind.min.css    # Pre-built Tailwind CSS (offline)
├── electron/
│   ├── main.js             # Electron main process (spawns Flask)
│   ├── preload.js          # Context bridge for IPC
│   ├── package.json        # Electron dependencies + build config
│   └── icons/              # App icons
├── build/
│   ├── build-python.sh     # PyInstaller bundle script
│   └── build-electron.sh   # Full production build script
├── tests/
│   ├── conftest.py         # Shared fixtures
│   ├── test_api.py         # API endpoint tests
│   ├── test_dashboard.py   # Dashboard route tests
│   ├── test_database.py    # Database layer tests
│   ├── test_summarizer.py  # Summarizer function tests
│   ├── test_batch_resume.py # Batch resume tests
│   ├── test_param_validation.py
│   └── test_settings_api.py
├── docs/
│   ├── architecture.md     # System design and schema
│   ├── usage.md            # Detailed usage guide
│   └── prompt.md           # AI prompt for recreating the app
├── data/                   # SQLite database (created at runtime)
└── browser_data/           # Playwright session (created at first login)
```

## Troubleshooting

**"Google Chrome is not installed":** The scraper requires system Google Chrome. Install it from https://google.com/chrome.

**Login fails:** Twitter may present CAPTCHAs or phone verification. The scraper automatically opens a visible Chrome window when login is needed. Complete any challenges manually; the session persists afterward for headless scraping.

**"Scrape failed: Login failed":** Delete `browser_data/` (or `~/Library/Application Support/twitter-bookmarks/browser_data/` when running via Electron) and try again. The scraper will open a visible browser for re-authentication.

**No folders found:** Bookmark folders require Twitter/X Premium. Without it, all bookmarks appear under "All Bookmarks".

**Batch API timeout:** The default max wait is 1 hour. OpenAI batches can take up to 24h. Increase `--max-wait` for CLI or wait and re-trigger from the Dashboard. Timed-out batches are saved and automatically resumed on the next run.

**OpenAI rate limits:** If you hit 429 errors during synchronous summarization, the CLI will abort after 3 consecutive failures. Use the Batch API (default) to avoid per-request rate limits.

**Electron can't find Python:** The app looks for `.venv/bin/python` in the project root, then falls back to `python3`. Ensure your venv is set up or Python 3 is on your PATH.

## License

Private project. Not licensed for redistribution.
