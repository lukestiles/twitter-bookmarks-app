# Architecture & Design

Technical documentation for the Twitter Bookmarks Manager.

## Table of Contents

- [System Overview](#system-overview)
- [Module Design](#module-design)
- [Database Schema](#database-schema)
- [Scraper](#scraper)
- [Summarizer](#summarizer)
- [Web Application](#web-application)
- [Sync System](#sync-system)
- [Data Flow](#data-flow)
- [Design Decisions](#design-decisions)

---

## System Overview

```
┌─────────────────────────────────────────────────────────┐
│              Electron Main Process (main.js)              │
│  Spawns Flask subprocess, creates BrowserWindow           │
└──────────────────────────┬──────────────────────────────┘
                           │ loads http://localhost:5151/
┌──────────────────────────▼──────────────────────────────┐
│                    Flask App (app.py)                     │
│                                                          │
│  Page Routes ──────► Jinja2 Templates (Tailwind CSS)     │
│  API Routes  ──────► JSON responses                      │
│  Sync Routes ──────► Background Thread                   │
└───┬──────────┬──────────┬───────────────────────────────┘
    │          │          │
    ▼          ▼          ▼
┌────────┐ ┌────────────────┐ ┌────────────┐
│Database│ │ AI Providers   │ │ Playwright │
│(SQLite)│ │ OpenAI/Anthropic│ │ (sys Chrome) │
│        │ │ /Ollama        │ │            │
└────────┘ └────────────────┘ └────────────┘
```

The app has four runtime modes:

1. **Desktop app** (`electron/main.js`) -- Electron spawns Flask as a child process, loads the UI in a native window
2. **Web server** (`app.py`) -- Flask serves the UI and API standalone, spawns background threads for sync
3. **CLI sync** (`sync.py`) -- Standalone script for cron, calls the same modules
4. **Production build** -- PyInstaller bundles Python + Playwright driver (no browser binaries), electron-builder packages the whole app. Uses system Google Chrome at runtime.

All modes share the same core modules: `database.py`, `scraper.py`, `summarizer.py`.

### Electron Architecture

```
Electron main.js
  ├── spawns Python subprocess (Flask on :5151)
  │     └── env: DATABASE_PATH, BROWSER_DATA_DIR → app.getPath('userData')
  ├── waits for Flask via TCP polling
  ├── creates BrowserWindow → loads http://localhost:5151/
  │     └── existing Jinja2 templates + fetch() → /api/* (unchanged)
  ├── external links → shell.openExternal() (system browser)
  └── on quit → kills Python subprocess
```

Data paths (managed by Electron's `app.getPath('userData')`):
- **macOS**: `~/Library/Application Support/twitter-bookmarks/`
- **Windows**: `%APPDATA%/twitter-bookmarks/`
- **Linux**: `~/.config/twitter-bookmarks/`

---

## Module Design

### Dependency Graph

```
app.py ──────► database.py
       ──────► summarizer.py (ChatAssistant, BatchSummarizer)
       ──────► scraper.py (via sync import)
       ──────► sync.py (scrape_bookmarks function)

sync.py ─────► database.py
        ─────► scraper.py (TwitterBookmarksScraper)
        ─────► summarizer.py (TweetSummarizer, BatchSummarizer)
```

### `src/database.py` -- Data Layer

SQLAlchemy ORM over SQLite. Provides:

- **Models**: `TweetModel`, `DailySummary`, `FolderSummary`, `Setting`, `ChatMessage`
- **`Database` class**: All queries and mutations
- Auto-creates only missing tables on initialization (inspects existing schema)
- Thread-safe (SQLAlchemy sessions)

### `src/scraper.py` -- Browser Automation

Playwright-based Twitter scraper. Provides:

- **`Tweet` dataclass**: Structured tweet representation
- **`TwitterBookmarksScraper` class**: Login, folder discovery, tweet extraction
- Uses system Google Chrome (`channel="chrome"`) with persistent context for session reuse
- Anti-detection measures (custom user agent, disabled automation flags)

### `src/summarizer.py` -- AI Layer

Multi-provider AI integration (OpenAI, Anthropic, Ollama). Provides:

- **`TweetSummarizer`**: Synchronous per-request summarization
- **`BatchSummarizer`**: Batch API for bulk summarization (OpenAI/Anthropic) or sequential fallback (Ollama)
- **`ChatAssistant`**: Conversational interface with tweet/summary context; persists messages to database

### `sync.py` -- Orchestrator

Combines scraper and summarizer for end-to-end pipeline:

- **`scrape_bookmarks()`**: Run scraper, deduplicate, store in DB
- **`generate_summaries()`**: Synchronous API per-date summarization
- **`generate_summaries_batch()`**: Batch API summarization (3 phases: collect, submit+poll, process)
- **`main()`**: CLI entry point with argparse

### `app.py` -- Web Application

Flask server with:

- 6 page routes (Jinja2 templates)
- 10 API endpoints (JSON)
- Background sync runner with shared state
- Log capture handler for streaming sync logs to the UI

---

## Database Schema

### `tweets`

| Column | Type | Constraints | Purpose |
|--------|------|-------------|---------|
| `tweet_id` | String(50) | PK | Twitter's unique tweet ID |
| `author_username` | String(100) | Indexed | @handle |
| `author_display_name` | String(200) | | Display name |
| `content` | Text | | Full tweet text |
| `timestamp` | DateTime | Indexed | Tweet creation time |
| `tweet_date` | Date | Indexed | Denormalized date for efficient queries |
| `folder` | String(200) | Indexed | Bookmark folder name |
| `url` | String(500) | | Link to tweet on Twitter |
| `media_urls` | JSON | | Array of image/video URLs |
| `scraped_at` | DateTime | | When the tweet was imported |
| `created_at` | DateTime | | Row insertion time |

### `daily_summaries`

| Column | Type | Constraints | Purpose |
|--------|------|-------------|---------|
| `id` | String(50) | PK | Format: `YYYY-MM-DD` |
| `summary_date` | Date | Unique, Indexed | The date being summarized |
| `tweet_count` | String(10) | | Number of tweets summarized |
| `summary` | Text | | AI-generated summary (2-3 paragraphs) |
| `key_themes` | JSON | | List of 3-5 theme strings |
| `created_at` | DateTime | | First creation time |
| `updated_at` | DateTime | | Last update time |

### `folder_summaries`

| Column | Type | Constraints | Purpose |
|--------|------|-------------|---------|
| `id` | String(100) | PK | Format: `foldername_YYYY-MM-DD` |
| `folder` | String(200) | Indexed (composite) | Bookmark folder name |
| `summary_date` | Date | Indexed (composite) | The date being summarized |
| `tweet_count` | String(10) | | Number of tweets in this folder+date |
| `summary` | Text | | AI-generated summary |
| `key_topics` | JSON | | List of topic strings |
| `created_at` | DateTime | | First creation time |
| `updated_at` | DateTime | | Last update time |

### `chat_messages`

| Column | Type | Constraints | Purpose |
|--------|------|-------------|---------|
| `id` | String(50) | PK | UUID |
| `session_id` | String(100) | Indexed | Groups messages by conversation |
| `role` | String(20) | | "user", "assistant", or "system" |
| `content` | Text | | Message content |
| `created_at` | DateTime | | Message timestamp |

### `settings`

| Column | Type | Constraints | Purpose |
|--------|------|-------------|---------|
| `key` | String(100) | PK | Setting name (e.g., `chat_provider`) |
| `value` | Text | | Setting value |
| `updated_at` | DateTime | | Last modification time |

### Key Queries

- **Deduplication**: `get_all_tweet_ids()` returns a `set` of all known tweet IDs
- **Needs resummarize**: Compares `updated_at` on the summary with the latest `scraped_at` of tweets on that date
- **Unsummarized dates**: `SELECT DISTINCT tweet_date FROM tweets WHERE tweet_date NOT IN (SELECT summary_date FROM daily_summaries)`
- **Stale summary dates**: `get_stale_summary_dates()` finds dates where tweets were scraped after the existing summary's `updated_at`, so they get re-summarized
- **Chat context**: Last N tweets formatted as `@user: content` strings
- **Chat history**: Last 20 messages for a session, ordered chronologically
- **Upsert summaries**: Check by primary key, update existing or insert new

---

## Scraper

### Architecture

```
TwitterBookmarksScraper
├── _setup_browser()      Persistent Chrome context (channel="chrome")
├── _needs_login()        Check for login form
├── login()               Automated login flow
├── get_bookmark_folders() Discover folder URLs
├── scrape_bookmarks()    Scroll + extract single folder
├── scrape_all_folders()  Iterate all folders
└── run()                 Full pipeline:
      1. Check if login needed (headless probe)
      2. If needed: open visible browser → login → close
      3. Open headless browser → scrape all folders → close
```

### Login Flow

```
Navigate to x.com/login
    ↓
Wait for either tweet content or login form (15s timeout)
    ↓
If no login form → already logged in → return
    ↓
Enter username → Click "Next" → Wait 3s
    ↓
Check for phone/email verification step → handle if present
    ↓
Enter password → Click "Log in" → Wait 5s
    ↓
Verify login form is gone → success/failure
```

### Scraping Strategy

For each folder:

1. Navigate to the folder URL
2. Wait for tweet elements (`[data-testid="tweet"]`)
3. Extract data from each tweet element:
   - Tweet ID from the status URL
   - Author from `[data-testid="User-Name"]`
   - Content from `[data-testid="tweetText"]`
   - Timestamp from `time[datetime]`
   - Media from `img[src*="pbs.twimg.com"]` and `video source`
4. Scroll down, wait for new content
5. Stop conditions:
   - Reached `max_tweets` (default 500 per folder)
   - Found 5 consecutive already-known tweet IDs
   - No new tweets after scroll

### Anti-Detection

- Custom user agent (Chrome on macOS)
- `--disable-blink-features=AutomationControlled` flag
- Human-like typing delays (`delay=50ms`)
- Sleep between actions (1-5 seconds)
- Persistent context (real browser profile, not incognito)

### Session Persistence

The `browser_data/` directory stores:

- Cookies (Twitter session)
- Local storage
- Browser cache
- All Chrome profile data

This allows headless operation after the first interactive login.

---

## Summarizer

### Synchronous Flow (`TweetSummarizer`)

```
tweets + context
    ↓
build_request_body() → prompt with tweets (truncated to 280 chars each)
    ↓
OpenAI chat.completions.create(model="gpt-4.1-nano")
    ↓
parse_response() → extract SUMMARY and KEY THEMES sections
    ↓
{"summary": "...", "themes": ["...", "..."]}
```

### Prompt Template

```
Analyze and summarize the following bookmarked tweets.
{context}

TWEETS:
@user1: tweet content...
@user2: tweet content...

Please provide:
1. A concise summary (2-3 paragraphs)
2. A list of 3-5 key themes or topics

Format your response as:
SUMMARY:
[Your summary here]

KEY THEMES:
- [Theme 1]
- [Theme 2]
```

### Batch API Flow (`BatchSummarizer`)

```
Phase 1: Collect
  For each date needing summarization:
    Build daily summary request (custom_id: "daily__2025-01-28")
    For each folder on that date:
      Build folder summary request (custom_id: "folder__Tech__2025-01-28")
  Store metadata map: custom_id → {type, date, folder, tweet_count}

Phase 2: Submit & Poll
  build_batch_requests() → JSONL lines
  Write to temp .jsonl file
  Upload via OpenAI Files API
  Create batch (endpoint: /v1/chat/completions, window: 24h)
  Poll every 30s:
    Retrieve batch status
    Log completed/total counts
    Break on: completed, failed, expired, cancelled
  Timeout after max_wait (default 1 hour)

Phase 3: Process Results
  Download output file
  Parse JSONL lines
  For each result:
    Look up metadata by custom_id
    Parse SUMMARY/KEY THEMES from response
    Save to database (daily or folder summary)
```

### Chat (`ChatAssistant`)

- Configurable provider: OpenAI (`gpt-4.1-mini`), Anthropic (`claude-sonnet-4`), or Ollama (`llama3`)
- Max tokens: 2000 per response
- Context: 50 recent tweets + 5 recent daily summaries
- History: Last 20 messages per session, persisted to `chat_messages` table
- On init: loads existing history from database
- On chat: saves user and assistant messages to database
- On reset: deletes session from database and clears in-memory list
- System prompt instructs the assistant to help with querying, analysis, brainstorming, and pattern finding

---

## Web Application

### Template Architecture

All templates extend `base.html` which provides:

- Tailwind CSS (pre-built local file `static/tailwind.min.css`, no CDN dependency)
- Navigation bar with active state highlighting
- Settings modal (slide-out panel for provider configuration)
- Content container (`max-w-7xl`)
- Footer
- `{% block content %}` and `{% block scripts %}` extension points

Frontend is vanilla JavaScript with `fetch()` calls to the API. No build step.

The Tailwind CSS is rebuilt with: `npx tailwindcss -i tailwind-input.css -o static/tailwind.min.css --minify`

### Page Routes

| Route | Function | Template | Data Passed |
|-------|----------|----------|-------------|
| `GET /` | `index()` | `chat.html` | (none -- JS-driven) |
| `GET /dashboard` | `dashboard()` | `dashboard.html` | tweet_count, folders, recent_summaries, recent_tweets, has_session |
| `GET /tweets` | `tweets()` | `tweets.html` | tweets, folders, dates, filters, page |
| `GET /summaries` | `summaries()` | `summaries.html` | daily_summaries, folder_summaries, folders, filter |

### API Routes

All return JSON. Error responses include `{"error": "message"}` with appropriate HTTP status codes.

Chat uses Flask sessions (`session["chat_session"]`) to maintain per-user conversation state. The `ChatAssistant` instances are stored in a module-level dict keyed by session ID.

---

## Sync System

### Shared State

The web sync uses a module-level dict for inter-thread communication:

```python
sync_state = {
    "running": False,          # Is a job currently executing?
    "phase": None,             # "scrape" | "summarize" | None
    "status": "idle",          # Current step within the phase
    "message": "",             # Human-readable status line
    "progress": None,          # "42/100" during batch polling
    "error": None,             # Error message if failed
    "log": [],                 # Last 200 log lines
    "result": None,            # {"new_tweets": N, "new_summaries": M}
    "cancel_requested": False, # Set by cancel endpoint
}
```

Status transitions:

```
idle → scraping → submitting_batch → polling_batch → processing_results → done
                                                                        → error
```

### Background Thread

`_run_sync()` runs in a daemon thread. It:

1. Installs a `SyncLogHandler` on the root logger to capture all log output
2. Resets `sync_state` to initial values
3. Runs scrape phase (if requested): calls `scrape_bookmarks()` from sync.py
4. Runs summarize phase (if requested): inlines the batch logic to update progress at each poll iteration
5. Sets `status: "done"` with result stats, or `status: "error"` with message
6. Always sets `running: False` and removes the log handler in `finally`

### Log Capture

`SyncLogHandler` is a `logging.Handler` subclass that:

- Formats each log record with timestamp and level
- Appends to `sync_state["log"]` (capped at 200 entries)
- Updates `sync_state["message"]` with the latest line

This captures output from `sync.py`, `scraper.py`, and `summarizer.py` since they all use the `logging` module.

### Frontend Polling

The sync page JavaScript:

1. On page load: calls `pollStatus()` once to detect in-progress jobs
2. On button click: `POST /api/sync/start` with options, then starts polling
3. `pollStatus()`: `GET /api/sync/status`, updates DOM, schedules next poll in 2s if `running: true`
4. Cancel: `POST /api/sync/cancel` sets the flag; checked between phases and batch poll iterations

---

## Data Flow

### End-to-End: Scrape + Summarize

```
Twitter/X (browser)
    │
    │ Playwright scrapes bookmark pages
    ▼
Tweet objects (in memory)
    │
    │ Deduplicate against existing IDs
    ▼
SQLite database (tweets table)
    │
    │ Query unsummarized + stale dates
    ▼
Batch of summarization requests
    │
    │ OpenAI Batch API (JSONL upload)
    ▼
Batch results (JSONL download)
    │
    │ Parse and save
    ▼
SQLite database (daily_summaries + folder_summaries tables)
    │
    │ Flask serves via Jinja2 templates
    ▼
Web browser (user)
```

### Chat Flow

```
User message
    │
    │ POST /api/chat
    ▼
Flask handler
    │
    ├─ Fetch 50 recent tweets from DB
    ├─ Fetch 5 recent summaries from DB
    │
    │ Build system prompt with context
    ▼
OpenAI chat.completions.create()
    │
    │ Append to conversation history
    ▼
Response to user
```

---

## Design Decisions

### Why SQLite?

- Zero configuration, single-file database
- Fast for the expected data volume (thousands of tweets, not millions)
- Easy to backup (copy one file)
- SQLAlchemy provides a clean ORM while still being lightweight

### Why Playwright over Selenium?

- Modern, actively maintained
- Built-in persistent context support (critical for session reuse)
- Better handling of modern web apps (React-based Twitter)
- Simpler API for waiting on elements

### Why OpenAI Batch API?

- 50% cost reduction over synchronous API calls
- Better rate limit handling (batch requests don't count against per-minute limits the same way)
- Acceptable latency for summarization (not user-facing real-time)
- Automatic fallback to synchronous API if batch fails

### Why Vanilla JS + Tailwind?

- Minimal build step (one-time `npx tailwindcss` to generate CSS)
- Consistent with the app's self-hosted, low-dependency philosophy
- Pre-built Tailwind CSS for offline support (no CDN required)
- `fetch()` API is sufficient for all interactions
- No state management library needed (simple polling + DOM updates)

### Why Electron?

- Wraps the existing Flask app with zero backend rewrites
- Playwright uses the system-installed Google Chrome (`channel="chrome"`) -- no browser binaries bundled, keeping the app size small (~163 MB vs ~671 MB with Chromium)
- Templates already use `fetch()` to call REST endpoints -- works identically from an Electron BrowserWindow
- Native OS integration: proper app icon, system tray, external link handling
- Data stored in OS-standard app data directory
- Production packaging via PyInstaller + electron-builder

### Why Background Thread (not Celery/Redis)?

- Single-user app -- no need for distributed task queue
- Module-level dict is sufficient for one concurrent job
- No additional infrastructure to deploy
- Daemon thread dies with the process (clean shutdown)
- Trade-off: no persistence across server restarts (acceptable for this use case)

### Why Stop on 5 Consecutive Duplicates?

- Twitter returns bookmarks in reverse chronological order
- Once we hit known tweets, all subsequent tweets are also known
- The threshold of 5 (not 1) handles edge cases where a tweet might have been deleted and re-bookmarked
- Dramatically reduces scrape time on incremental runs

### Why Separate Daily and Folder Summaries?

- Daily summaries give a cross-cutting view of all bookmarks on a given day
- Folder summaries give topic-specific depth (e.g., "Tech" folder vs "Investing" folder)
- Users organize folders by topic, so folder summaries align with how they think about their content
- Both are useful for different browsing patterns
