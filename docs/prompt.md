# Master Prompt: Recreating the Twitter Bookmarks Manager

This document is a single prompt you can give to Claude Code (or a similar AI coding assistant) to recreate this application from scratch. Copy the entire prompt below and paste it into a new Claude Code session in an empty project directory.

---

## The Prompt

```
Build a self-hosted Twitter/X Bookmarks Manager -- a Python web app that scrapes your
Twitter bookmarks, stores them in SQLite, generates AI-powered summaries using the
OpenAI API, and provides a web UI for browsing, searching, and chatting with your
saved content. Use uv for dependency management.

## Tech Stack

- Python 3.11+
- Flask (web framework, port 5151)
- SQLAlchemy (ORM over SQLite)
- Playwright (browser automation via system Google Chrome, `channel="chrome"`)
- OpenAI / Anthropic / Ollama (summarization and chat, configurable)
- Electron (desktop shell, spawns Flask as child process)
- Tailwind CSS (pre-built local file, no CDN)
- Vanilla JavaScript (no React/Vue/etc)

## Project Structure

twitter-bookmarks-app/
├── app.py              # Flask web app with page routes, API routes, sync routes
├── sync.py             # CLI sync script (cron-ready) with argparse
├── pyproject.toml      # uv project config
├── .env.example        # Template for environment variables
├── tailwind.config.js  # Tailwind CSS build config
├── src/
│   ├── __init__.py
│   ├── database.py     # SQLAlchemy models and Database class
│   ├── scraper.py      # Playwright-based Twitter scraper
│   └── summarizer.py   # AI summarization (sync + batch) and chat
├── templates/
│   ├── base.html       # Shared layout with nav bar and settings modal
│   ├── dashboard.html  # Dashboard with stats and sync controls
│   ├── tweets.html     # Tweet browser with filters
│   ├── summaries.html  # Daily + folder summaries
│   └── chat.html       # Chat interface (home page)
├── static/
│   └── tailwind.min.css # Pre-built Tailwind CSS
├── electron/
│   ├── main.js         # Electron main process (spawns Flask)
│   ├── preload.js      # Context bridge for IPC
│   └── package.json    # Electron deps + build config
├── build/
│   ├── build-python.sh   # PyInstaller bundle (Python + Playwright driver, no browser binaries)
│   └── build-electron.sh # Full production build (PyInstaller → Electron → installer)
├── data/               # SQLite DB (created at runtime)
└── browser_data/       # Playwright session (created at first login)

## Environment Variables (.env.example)

OPENAI_API_KEY=your_openai_api_key
# ANTHROPIC_API_KEY=sk-ant-your-key-here
# OLLAMA_BASE_URL=http://localhost:11434/v1
TWITTER_USERNAME=your_twitter_username
TWITTER_PASSWORD=your_twitter_password
FLASK_SECRET_KEY=change-this-in-production
FLASK_PORT=5151
DATABASE_PATH=./data/bookmarks.db
BROWSER_DATA_DIR=./browser_data
SUMMARIZER_MODEL=gpt-4.1-nano

## Module 1: Database (src/database.py)

Use SQLAlchemy with SQLite. Define five models:

### TweetModel
- tweet_id: String(50), primary key (Twitter's ID)
- author_username: String(100), indexed
- author_display_name: String(200)
- content: Text
- timestamp: DateTime, indexed
- tweet_date: Date, indexed (denormalized from timestamp for efficient date queries)
- folder: String(200), indexed (bookmark folder name)
- url: String(500)
- media_urls: JSON (list of image/video URLs)
- scraped_at: DateTime
- created_at: DateTime (auto-set)
- Include a to_dict() method for API serialization

### DailySummary
- id: String(50), primary key (format "YYYY-MM-DD")
- summary_date: Date, unique, indexed
- tweet_count: String(10)
- summary: Text
- key_themes: JSON (list of strings)
- created_at: DateTime
- updated_at: DateTime

### FolderSummary
- id: String(100), primary key (format "foldername_YYYY-MM-DD")
- folder: String(200), indexed (composite with summary_date)
- summary_date: Date, indexed
- tweet_count: String(10)
- summary: Text
- key_topics: JSON (list of strings)
- created_at: DateTime
- updated_at: DateTime

### Setting
- key: String(100), primary key
- value: Text
- updated_at: DateTime

### ChatMessage
- id: String(50), primary key (UUID)
- session_id: String(100), indexed
- role: String(20) ("user", "assistant", "system")
- content: Text
- created_at: DateTime

### Database class methods:
- __init__(db_path): Create engine, session factory, auto-create only missing tables
- get_all_tweet_ids() -> set: For deduplication
- add_tweets(tweets: list[dict]) -> int: Insert with duplicate skip, return count added
- get_tweets(folder, start_date, end_date, limit, offset) -> list[dict]: Paginated with filters
- get_tweets_by_date(date) -> list[dict]
- get_tweet_count() -> int
- search_tweets(query, limit) -> list[dict]: LIKE search on content
- get_folders() -> list[str]: Distinct folder names
- get_dates_with_tweets() -> list[date]: Reverse chronological
- needs_resummarize(date) -> bool: True if tweets added after last summary update
- get_unsummarized_dates() -> list[date]: Dates with tweets but no summary
- get_stale_summary_dates() -> list[date]: Dates where tweets were scraped after the existing summary's updated_at
- get_daily_summary_count() -> int: Total count of daily summaries (efficient COUNT query)
- get_dates_with_tweets() -> list[date]: All distinct dates that have tweets
- save_daily_summary(summary_date, summary, tweet_count, key_themes): Upsert via merge()
- save_folder_summary(folder, summary_date, summary, tweet_count, key_topics): Upsert
- get_daily_summaries(limit) -> list[dict]
- get_folder_summaries(folder, limit) -> list[dict]
- get_context_for_chat(limit) -> str: Format recent tweets as "@user: content" for LLM
- save_chat_message(session_id, role, content): Persist chat message
- get_chat_history(session_id, limit=20) -> list[dict]: Load messages chronologically
- get_chat_sessions(limit=20) -> list[dict]: Distinct sessions with last message time
- delete_chat_session(session_id): Delete all messages for a session
- get_setting(key) / set_setting(key, value) / delete_setting(key): Key-value config
- get_provider_config(purpose) -> dict: Resolve provider config (DB → env → defaults)

## Module 2: Scraper (src/scraper.py)

### Tweet dataclass
Fields: tweet_id, author_username, author_display_name, content, timestamp,
folder, url, media_urls, scraped_at. Include to_dict().

### TwitterBookmarksScraper class

Constructor: browser_data_dir, headless (default False)

_setup_browser(playwright):
  - Use chromium.launch_persistent_context with channel="chrome" to use system Google Chrome
  - Wrap in try/except to give a clear error if Chrome isn't installed
  - Set viewport 1280x900
  - Set realistic Chrome user agent
  - Add --disable-blink-features=AutomationControlled

_needs_login() -> bool:
  - Wait up to 15s for either tweet content or login form
  - Return True if login form (input[autocomplete="username"]) is present

login(username, password) -> bool:
  - Navigate to x.com/login
  - If not _needs_login(), return True (already logged in)
  - Enter username, click Next, wait
  - Handle potential phone/email verification (data-testid="ocfEnterTextTextInput")
  - Enter password, click "Log in", wait
  - Verify login succeeded (_needs_login() returns False)
  - Return success/failure

get_bookmark_folders() -> list[dict]:
  - Navigate to x.com/i/bookmarks
  - Find folder links (a[href*="/i/bookmarks/"])
  - Return list of {id, name}

scrape_bookmarks(folder_id, folder_name, max_tweets=500, existing_ids=None):
  - Navigate to correct URL (all bookmarks or specific folder)
  - Wait for tweet elements [data-testid="tweet"]
  - Loop: extract tweets, scroll, wait for new content
  - For each tweet element, parse:
    - tweet_id from status URL (regex /status/(\d+))
    - author from [data-testid="User-Name"]
    - content from [data-testid="tweetText"]
    - timestamp from time[datetime]
    - media from img[src*="pbs.twimg.com"] and video source
  - Stop after 5 consecutive duplicate IDs (optimization for incremental scrapes)
  - Return list of Tweet objects

run(username, password, existing_ids):
  Three-phase approach (login visible, scrape headless):
  1. Probe: launch browser, navigate to bookmarks, check _needs_login(), close browser
  2. Login (if needed): reopen browser with headless=False, navigate to /login,
     complete login, close browser
  3. Scrape: reopen browser with headless=True, call scrape_all_folders(), close browser
  This ensures the user only sees a browser window during login, never during scraping.

## Module 3: Summarizer (src/summarizer.py)

### TweetSummarizer class
- Constructor: api_key (optional, falls back to env), model (optional, falls back to SUMMARIZER_MODEL env or "gpt-4.1-nano")
- build_request_body(tweets, context) -> dict: Build API request with prompt
- parse_response(response_text) -> dict: Extract "SUMMARY:" and "KEY THEMES:" sections
- summarize_tweets(tweets, context) -> {"summary": str, "themes": list}
- summarize_day(tweets, date) -> dict: Context = "tweets bookmarked on {date}"
- summarize_folder(tweets, folder, date) -> dict: Context = "tweets from '{folder}' folder"

The prompt should ask the model to:
1. Provide a 2-3 paragraph summary of main themes and insights
2. List 3-5 key themes
3. Format as SUMMARY: ... KEY THEMES: - ... (parseable)

Truncate each tweet to 280 chars in the prompt to manage token usage.

### BatchSummarizer class
- Constructor: wraps TweetSummarizer for request building
- build_batch_requests(items) -> list[dict]: Each item has custom_id, tweets, context.
  Output is JSONL-ready dicts with method, url, body fields.
- submit_batch(requests) -> batch_id: Write temp .jsonl, upload via Files API,
  create batch with endpoint="/v1/chat/completions" and completion_window="24h"
- poll_batch(batch_id, poll_interval=30, max_wait=3600) -> batch object:
  Poll every interval, log progress (completed/total), raise on failure/timeout
- download_results(batch) -> dict: Download output file, parse JSONL,
  return {custom_id: {"summary": ..., "themes": [...]}}

### ChatAssistant class
- Constructor: provider_config (dict with provider, api_key, model, base_url),
  db (Database instance), session_id (str)
- On init: load existing conversation_history from db.get_chat_history(session_id)
- conversation_history: list (keep last 20 messages, persisted to DB)
- chat(user_message, tweets_context, summaries_context) -> str:
  System prompt includes recent tweets + summaries as context.
  Instructs assistant to help with querying, brainstorming, pattern analysis.
  Persists both user and assistant messages via db.save_chat_message().
  Supports OpenAI, Anthropic, and Ollama providers.
- reset_conversation(): Call db.delete_chat_session() + clear in-memory list

## Module 4: Sync Script (sync.py)

Standalone CLI script with argparse. Designed for cron.

Arguments: --scrape, --summarize, --headless, --days (default 7), --no-batch,
--poll-interval (default 30), --max-wait (default 3600)

Functions:
- scrape_bookmarks(db, headless) -> int: Initialize scraper, run, add tweets to DB
- generate_summaries(db, days_back) -> int: Synchronous per-date summarization with
  3-consecutive-failure abort logic and 429 handling
- generate_summaries_batch(db, days_back, poll_interval, max_wait) -> int:
  Three phases: collect requests + metadata, submit + poll batch, process results.
  Custom ID scheme: "daily__YYYY-MM-DD" and "folder__NAME__YYYY-MM-DD"
  Dates to process = unsummarized dates ∪ stale summary dates ∪ last 7 days

main():
  - Default (no flags): do both scrape and summarize
  - --scrape only or --summarize only: do just that
  - Batch is default; --no-batch forces synchronous
  - If batch fails, fall back to synchronous
  - Log to both console and sync.log file
  - Return 0 on success, 1 on failure

## Module 5: Flask Web App (app.py)

### Setup
- Add src/ to sys.path
- Load .env, initialize Flask, Database
- Store chat assistants in module-level dict keyed by session ID

### Sync state (module-level dict)
sync_state = {
    "running": False,
    "phase": None,           # "scrape" | "summarize"
    "status": "idle",        # "scraping" | "submitting_batch" | "polling_batch" | "processing_results" | "done" | "error"
    "message": "",
    "progress": None,        # "42/100"
    "error": None,
    "log": [],               # last 200 lines
    "result": None,          # {"new_tweets": N, "new_summaries": M}
    "cancel_requested": False,
}

### SyncLogHandler (logging.Handler subclass)
- emit(): Append formatted message to sync_state["log"], cap at 200, update message

### _run_sync(do_scrape, do_summarize, headless=True)
Runs in background thread. Steps:
1. Install SyncLogHandler on root logger
2. Reset sync_state
3. If scrape: call scrape_bookmarks(), update state
4. If summarize: inline the batch logic (don't call generate_summaries_batch,
   because we need to update sync_state["progress"] during polling):
   - Collect requests and metadata (same as sync.py)
   - Submit batch
   - Poll loop: check cancel flag, retrieve batch, update progress, sleep
   - Process results: download, parse, save to DB
5. Set status "done" with result stats
6. On error: set status "error" with message
7. Finally: set running=False, remove log handler

### Page routes (4 total)
- GET / → chat.html (home page, chat interface)
- GET /tweets → tweets.html (paginated, filterable by folder and date)
- GET /summaries → summaries.html (daily + folder, filterable)
- GET /dashboard → dashboard.html (stats incl. dates_count, folders, recent content, sync controls)

### API routes (10 total)
- GET /api/tweets (folder, date, limit, offset filters)
- GET /api/search (q, limit)
- GET /api/summaries/daily (limit)
- GET /api/summaries/folder (folder, limit)
- POST /api/chat (message) → uses session-based ChatAssistant with tweet+summary context
- POST /api/chat/reset
- GET /api/stats
- POST /api/sync/start (scrape: bool, summarize: bool, headless: bool) → 409 if running
- GET /api/sync/status → sync_state as JSON (log trimmed to last 50)
- POST /api/sync/cancel → set cancel flag

## Module 6: Templates (Tailwind CSS + vanilla JS)

### base.html
- Tailwind via local pre-built CSS: <link rel="stylesheet" href="/static/tailwind.min.css">
- Nav bar: logo + "Bookmarks" text, links to Chat, Summaries, Tweets, Dashboard
- Active state: bg-gray-100 on current page link
- Settings gear icon → modal for configuring AI provider, API keys, model
- Main content area (max-w-7xl, padded)
- Footer
- {% block content %} and {% block scripts %} extension points

### dashboard.html
- 3 stat cards (total bookmarks, folders, days summarized as "X / Y")
- Folder chips (link to /tweets?folder=X)
- Two-column grid: recent summaries (left) + recent tweets (right)
- Sync controls: 3 action cards (Scrape, Batch Summarize, Full Sync)
  - Each card: icon, title, description, button. Buttons disabled while running.
  - Always scrapes headless (no "Show browser" option)
- Status panel (hidden until job starts):
  - Header with "Status" title + color-coded status pill + cancel button
  - Progress bar with completed/total text (visible during batch polling)
  - Status message line
  - Log viewer: dark background (bg-gray-900), monospace green text, scrollable
- Result panel (visible on completion):
  - Two stat boxes: new tweets (blue) + new summaries (purple)
  - Links to /tweets and /summaries

### tweets.html
- Folder and date dropdown filters (auto-submit on change)
- Tweet cards: avatar (first letter), author name + handle, timestamp, content, media
  gallery (up to 4 images), folder badge, link to original tweet
- Pagination with Previous/Next buttons

### summaries.html
- Two columns: daily summaries (left), folder summaries (right)
- Each card: date, tweet count, summary text, key themes/topics as badges
- Folder filter dropdown

### chat.html
- Welcome message with capabilities list
- Scrollable message area (calc height to fill viewport)
- User messages right-aligned (blue), assistant messages left-aligned (gray)
- Input form with send button + loading spinner
- Suggestion chips: "Main themes?", "Tweet ideas", "Topics to explore", "Best insights"
- "New Chat" button to reset
- JS: sendMessage() via POST /api/chat, formatResponse() for basic markdown,
  escapeHtml() for user input, resetChat() via POST /api/chat/reset

### Sync JS (in dashboard.html)
- startSync(action): POST /api/sync/start with scrape/summarize flags, headless always true
- pollStatus(): GET /api/sync/status, update all DOM elements, setTimeout 2s if running
- cancelSync(): POST /api/sync/cancel
- On page load: pollStatus() once to pick up in-progress jobs
- setButtonsDisabled(bool): Toggle all 3 action buttons
- updateStatusPill(status): Map status to color + label
- updateProgress(progress): Parse "X/Y", calculate percentage, update bar width

## Implementation Order

Build in this order, testing each module before moving on:

1. database.py — Define models, implement Database class. Test with a script that
   creates the DB and adds sample tweets.

2. scraper.py — Implement TwitterBookmarksScraper. Test by running a scrape and
   printing results.

3. summarizer.py — Implement TweetSummarizer, BatchSummarizer, ChatAssistant.
   Test with sample tweets.

4. sync.py — Wire together scraper + summarizer + database. Test CLI:
   python sync.py --scrape, python sync.py --summarize

5. app.py + templates — Build Flask app. Start with base.html + index.html.
   Add one page at a time. Test each route in the browser.

6. Sync UI — Add sync_state, _run_sync, sync API routes, sync.html template.
   Test by triggering from browser.

## Key Behaviors to Get Right

- Tweet deduplication: Stop scrolling after 5 consecutive known IDs
- Resummarization: Re-summarize dates where tweets were scraped after the last summary (get_stale_summary_dates). Skip dates with no changes.
- Batch custom IDs: "daily__YYYY-MM-DD" and "folder__NAME__YYYY-MM-DD" for mapping results
- Log capture: SyncLogHandler on root logger captures all module logs for the web UI
- Session persistence: Playwright persistent context in browser_data/ directory
- Three-phase scraping: probe login → visible login if needed → headless scrape
- Chat persistence: Messages stored in ChatMessage table, survive app restarts
- Chat context: Include both recent tweets and recent summaries in the system prompt
- Error handling: Batch fallback to synchronous, 3-consecutive-failure abort, cancel flag
```

---

## Notes on Using This Prompt

**What you'll need before starting:**
- An OpenAI API key
- A Twitter/X account with bookmarks
- Python 3.11+ and `uv` installed
- Google Chrome installed (the scraper uses it via Playwright's `channel="chrome"`)

**What the prompt produces:**
A fully functional app with ~1,500 lines of Python and ~900 lines of HTML/JS. The prompt above contains enough detail for Claude Code to build the complete app with correct module boundaries, API contracts, and UI behavior.

**Tips for best results:**
- Give Claude Code the whole prompt at once rather than piecemeal
- If it asks for clarification, tell it to use its best judgment and follow the spec
- Test each module as it's built -- the implementation order section guides this
- The scraper is the trickiest part (Twitter changes selectors); be prepared to debug interactively
- The first browser login must be interactive (non-headless) due to Twitter's anti-bot measures
