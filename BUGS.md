# Bug Report — Twitter Bookmarks App

Generated 2026-01-31, updated 2026-02-01.

Each bug includes the file, line numbers, root cause, and a concrete fix
description so it can be addressed in a fresh context window.

**Status key:** FIXED = resolved in codebase, OPEN = still present, N/A = no longer applicable.

---

## Critical

### BUG-1: `_resume_batch` clears pending batch on timeout, defeating resume design — FIXED

**File:** `app.py` lines 379-385

**Problem:** `_poll_and_process_batch` (lines 139-196) intentionally does NOT
call `_clear_pending_batch()` on timeout — the comment on lines 142-143 says
"Raises RuntimeError on timeout (does NOT clear pending batch so it can be
resumed)." However, `_resume_batch` has a bare `except Exception` that
unconditionally calls `_clear_pending_batch()`. Since timeout raises
`RuntimeError`, it is caught here, and the batch is permanently deleted instead
of being retried on the next status poll.

**Current code:**
```python
# app.py:379-385
except Exception as e:
    _clear_pending_batch()          # <-- also runs on timeout
    _update_sync(
        status="error",
        error=f"Batch resume failed: {e}\n{traceback.format_exc()}",
        message=f"Batch resume failed: {e}",
    )
```

**Fix:** Distinguish timeout from other failures. Only clear the pending batch
when the error is NOT a timeout. One approach:

```python
except Exception as e:
    is_timeout = "timed out" in str(e)
    if not is_timeout:
        _clear_pending_batch()
    _update_sync(
        status="error",
        error=f"Batch resume failed: {e}\n{traceback.format_exc()}",
        message=f"Batch resume failed: {e}",
    )
```

Alternatively, raise a dedicated `BatchTimeoutError` from `_poll_and_process_batch`
and catch it separately.

---

### BUG-2: `_resume_batch` creates BatchSummarizer with current config, but batch may belong to a different provider — FIXED

**File:** `app.py` lines 366-369

**Problem:** When resuming, the code does:

```python
summary_config = db.get_provider_config("summary")   # current settings
batch_summarizer = BatchSummarizer(provider_config=summary_config)
```

Then `_poll_and_process_batch` accesses `batch_summarizer.anthropic_client` or
`batch_summarizer.client` based on the **saved** `provider` value from the
pending batch. If the user changed their summary provider between submitting
the batch and restarting the app, the `BatchSummarizer` won't have the right
client attribute, causing `AttributeError`.

Example flow:
1. User submits Anthropic batch → `pending["provider"] = "anthropic"`
2. User changes summary provider to "openai" in settings
3. App restarts → `_resume_batch` creates `BatchSummarizer` with OpenAI config
   (sets `self.client`, not `self.anthropic_client`)
4. `_poll_and_process_batch` checks `provider == "anthropic"` and tries
   `batch_summarizer.anthropic_client` → `AttributeError`

**Fix:** Build the provider config from the saved batch data rather than the
current settings. Change lines 366-369 to:

```python
provider = pending["provider"]
request_metadata = pending["request_metadata"]

# Use saved provider to build a config that matches the original batch
summary_config = db.get_provider_config("summary")
summary_config["provider"] = provider  # override with saved provider
batch_summarizer = BatchSummarizer(provider_config=summary_config)
```

This ensures `BatchSummarizer.__init__` creates the correct client type.
If the API key also changed, consider saving the API key/model in the pending
batch data as well, or accepting that the current key is used (which is
probably fine — the key didn't change, just the default provider toggle).

---

### BUG-3: XSS in chat assistant responses — OPEN

**File:** `templates/chat.html` line 122

**Problem:** Assistant responses are injected via `innerHTML` using
`formatResponse(content)` which does NOT escape HTML first. User messages
correctly use `escapeHtml()`, but the assistant message path does not.
If the AI returns content containing HTML tags (e.g. `<script>`, `<img
onerror=...>`, or even just `<div>` that breaks layout), it renders as live
HTML.

**Current code (line 114-124):**
```javascript
// User messages: properly escaped
<p>${escapeHtml(content)}</p>

// Assistant messages: NOT escaped
<div class="prose prose-sm text-gray-700">${formatResponse(content)}</div>
```

**Fix:** Escape HTML first, THEN apply formatting. Change `formatResponse`:

```javascript
function formatResponse(text) {
    let safe = escapeHtml(text);
    return safe
        .replace(/\*\*(.*?)\*\*/g, '<strong>$1</strong>')
        .replace(/\*(.*?)\*/g, '<em>$1</em>')
        .replace(/\n\n/g, '</p><p>')
        .replace(/\n/g, '<br>')
        .replace(/^/, '<p>')
        .replace(/$/, '</p>');
}
```

---

## Moderate

### BUG-4: Dashboard initial summary count is capped at 5 — FIXED

**File:** `app.py` line 410, `templates/dashboard.html` line 46

**Problem:** The dashboard route passes `recent_summaries = db.get_daily_summaries(limit=5)`.
The template renders `{{ recent_summaries|length }}` as the Summaries stat card
value. If the database has 100 summaries, this shows "5" on initial page load.
The JS `refreshStats()` corrects it later when it fetches `/api/stats`, but the
initial render is wrong.

**Fix:** Pass a separate `summary_count` to the template. In `app.py` around
line 407-421, add a count query and pass it:

```python
@app.route("/dashboard")
def dashboard():
    tweet_count = db.get_tweet_count()
    folders = db.get_folders()
    recent_summaries = db.get_daily_summaries(limit=5)
    recent_tweets = db.get_tweets(limit=10)
    summary_count = db.get_daily_summary_count()   # NEW - add this method

    # ... rest of route, pass summary_count to template
```

Then in `dashboard.html` line 46, change:
```html
<!-- FROM -->
<p id="stat-summaries">{{ recent_summaries|length }}</p>
<!-- TO -->
<p id="stat-summaries">{{ summary_count }}</p>
```

This requires adding a `get_daily_summary_count()` method to `Database`
(see BUG-5).

---

### BUG-5: `/api/stats` loads all summaries into memory just to count them — FIXED

**File:** `app.py` line 590

**Problem:**
```python
"summary_count": len(db.get_daily_summaries(limit=10000)),
```
This fetches up to 10,000 full summary rows (including text content), converts
them all to dicts, then counts the list. Very wasteful for a simple count.

**Fix:** Add a `get_daily_summary_count()` method to `Database` in
`src/database.py`:

```python
def get_daily_summary_count(self) -> int:
    """Get total daily summary count."""
    with self.get_session() as session:
        return session.query(DailySummary).count()
```

Then change `app.py` line 590 to:
```python
"summary_count": db.get_daily_summary_count(),
```

---

### BUG-6: `page` parameter not validated in `/tweets` route — FIXED

**File:** `app.py` line 429

**Problem:**
```python
page = int(request.args.get("page", 1))
```
- Non-integer values (`?page=abc`) cause unhandled `ValueError` → 500 error
- Zero or negative values produce a negative offset

**Fix:**
```python
try:
    page = max(1, int(request.args.get("page", 1)))
except (ValueError, TypeError):
    page = 1
```

---

### BUG-7: `limit` and `offset` API parameters not validated — FIXED

**File:** `app.py` lines 489-490, 514, 526, 535

**Problem:** All API routes parse `int()` from query params without try/except.
Non-integer values cause 500 errors.

**Fix:** Add a helper at the top of `app.py`:

```python
def _int_param(name, default, min_val=0, max_val=10000):
    try:
        return max(min_val, min(max_val, int(request.args.get(name, default))))
    except (ValueError, TypeError):
        return default
```

Then replace raw `int(request.args.get(...))` calls with `_int_param(...)`.

---

### BUG-8: Flask process crash not communicated to Electron user — FIXED

**File:** `electron/main.js` lines 93-96

**Problem:** If the Python process crashes after startup, the Electron window
shows a connection error or blank page with no user-visible explanation.

**Fix:** Add a handler that detects unexpected exit and shows an error dialog:

```javascript
pythonProcess.on('exit', (code, signal) => {
    console.log(`[electron] Python exited: code=${code} signal=${signal}`);
    pythonProcess = null;
    // If exit was unexpected (non-zero and app is still running)
    if (code !== 0 && code !== null && !app.isQuitting) {
        const { dialog } = require('electron');
        dialog.showErrorBox(
            'Backend Error',
            `The Python backend crashed (exit code ${code}). The app will close.`
        );
        app.quit();
    }
});
```

Also add a flag to track intentional quit:
```javascript
app.isQuitting = false;
app.on('before-quit', () => {
    app.isQuitting = true;
    killPython();
});
```

---

### BUG-9: `killPython` doesn't kill child process trees on Unix — FIXED

**File:** `electron/main.js` lines 99-109

**Problem:** On macOS/Linux, `pythonProcess.kill('SIGTERM')` only signals the
direct Python process. If a Playwright scrape is running, the spawned Chromium
processes become orphaned. The Windows code path correctly uses
`taskkill /f /t` which kills the tree.

**Fix:** Use negative PID to kill the process group on Unix:

```javascript
function killPython() {
    if (!pythonProcess) return;
    console.log('[electron] Killing Python process...');
    if (process.platform === 'win32') {
        spawn('taskkill', ['/pid', String(pythonProcess.pid), '/f', '/t']);
    } else {
        // Kill the entire process group
        try {
            process.kill(-pythonProcess.pid, 'SIGTERM');
        } catch (e) {
            pythonProcess.kill('SIGTERM');
        }
    }
    pythonProcess = null;
}
```

Note: for negative PID to work, the child must be spawned with
`detached: true` so it gets its own process group. Update `spawnPython`:

```javascript
pythonProcess = spawn(command, args, {
    cwd,
    env,
    stdio: ['ignore', 'pipe', 'pipe'],
    detached: true,  // creates new process group
});
```

---

### BUG-10: `datetime.utcnow()` deprecated since Python 3.12 — FIXED

**File:** `src/database.py` lines 28, 29, 57, 58, 81, 102, 111, 168, 257, 371

**Problem:** `datetime.utcnow()` is deprecated since Python 3.12 and the
project runs on Python 3.14. Produces deprecation warnings.

**Fix:** Replace all occurrences with `datetime.now(datetime.UTC)`:

1. Add import at top of `database.py`: the `datetime` module's `timezone` or
   use `datetime.UTC` (available in 3.11+).
2. Replace all `datetime.utcnow()` with `datetime.now(datetime.UTC)`.
3. For SQLAlchemy column defaults, use a lambda:
   ```python
   created_at = Column(DateTime, default=lambda: datetime.now(datetime.UTC))
   ```

The following lines need updating:
- Line 28: `scraped_at = Column(DateTime, default=datetime.utcnow)`
- Line 29: `created_at = Column(DateTime, default=datetime.utcnow)`
- Line 57: `created_at = Column(DateTime, default=datetime.utcnow)`
- Line 58: `updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)`
- Line 81: same pattern
- Line 102: `created_at = Column(DateTime, default=datetime.utcnow)`
- Line 111: `updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)`
- Line 168: `datetime.utcnow()` inline call
- Line 257: `existing.updated_at = datetime.utcnow()`
- Line 371: `existing.updated_at = datetime.utcnow()`

---

## Minor

### BUG-11: `search_tweets` doesn't escape LIKE wildcards — FIXED

**File:** `src/database.py` line 231

**Problem:**
```python
TweetModel.content.ilike(f"%{query}%")
```
Characters `%` and `_` have special meaning in SQL LIKE patterns. Searching for
`%` matches everything; searching for `_` matches any single character.

**Fix:**
```python
escaped = query.replace("%", r"\%").replace("_", r"\_")
TweetModel.content.ilike(f"%{escaped}%", escape="\\")
```

---

### BUG-12: `formatResponse` in chat produces malformed HTML — OPEN

**File:** `templates/chat.html` lines 137-146

**Problem:** The regex replacement chain applies in a bad order:
1. `\n\n` → `</p><p>` (creates raw tags in the string)
2. `^(.*)$/gm` → wraps each "line" in `<p>...</p>` (wraps the tags too)

Result is nested/broken tags like `<p></p><p></p>`.

**Fix:** This is addressed by BUG-3's fix (escape first, then format). A
cleaner approach would be:

```javascript
function formatResponse(text) {
    let safe = escapeHtml(text);
    // Bold and italic
    safe = safe.replace(/\*\*(.*?)\*\*/g, '<strong>$1</strong>');
    safe = safe.replace(/\*(.*?)\*/g, '<em>$1</em>');
    // Split into paragraphs on double newlines
    let paragraphs = safe.split('\n\n');
    return paragraphs
        .map(p => '<p>' + p.replace(/\n/g, '<br>') + '</p>')
        .join('');
}
```

---

### BUG-13: `build-python.sh` Playwright browser path is macOS-only — N/A (browser bundling removed)

**File:** `build/build-python.sh` line 50

**Problem:**
```bash
PW_BROWSERS_SRC="$HOME/Library/Caches/ms-playwright"
```
This only works on macOS. Playwright browser paths per platform:
- macOS: `~/Library/Caches/ms-playwright/`
- Linux: `~/.cache/ms-playwright/`
- Windows: `%LOCALAPPDATA%/ms-playwright/`

**Fix:** Detect the platform:
```bash
case "$(uname -s)" in
    Darwin) PW_BROWSERS_SRC="$HOME/Library/Caches/ms-playwright" ;;
    Linux)  PW_BROWSERS_SRC="$HOME/.cache/ms-playwright" ;;
    *)      echo "ERROR: Unsupported OS for browser bundling"; exit 1 ;;
esac
```

---

### BUG-14: `_run_sync` adds log handler to root logger — FIXED

**File:** `app.py` lines 207-208

**Problem:**
```python
root_logger = logging.getLogger()
root_logger.addHandler(handler)
```
Captures ALL log output from every library (SQLAlchemy, Flask, urllib3, httpx),
making the sync log panel very noisy.

**Fix:** Use a dedicated logger:
```python
sync_logger = logging.getLogger("sync")
sync_logger.addHandler(handler)
```
And update the scraper/summarizer modules to use `logging.getLogger("sync")`
or a child logger. The same fix applies to `_resume_batch` (lines 354-356).

---

### BUG-15: `sync.py` `logging.basicConfig` runs at import time — OPEN

**File:** `sync.py` lines 33-40

**Problem:** When `app.py` does `from sync import scrape_bookmarks` (line 202),
the module-level `logging.basicConfig()` call executes, creating a `sync.log`
FileHandler. This can create unexpected log files in the working directory.

**Fix:** Move the logging setup inside `main()` so it only runs when `sync.py`
is executed as a script, not when imported:

```python
# Remove lines 29-41 from module level

def main():
    # ... existing argparse code ...
    load_dotenv()

    # Configure logging (only when run as CLI script)
    db_path = os.getenv("DATABASE_PATH", "./data/bookmarks.db")
    log_dir = os.path.dirname(os.path.dirname(os.path.abspath(db_path))) \
              if os.path.dirname(db_path) else "."
    log_path = os.path.join(log_dir, "sync.log")

    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(levelname)s - %(message)s',
        handlers=[
            logging.StreamHandler(),
            logging.FileHandler(log_path)
        ]
    )
    # ... rest of main ...
```

Keep a module-level `logger = logging.getLogger(__name__)` for the functions.

---

### BUG-16: `build/app.spec` is stale — FIXED

**File:** `build/app.spec` lines 6-12

**Problem:** The spec file doesn't include `--collect-all openai`,
`--collect-all anthropic`, `--hidden-import=httpx`, `--hidden-import=pydantic`,
or `--hidden-import=dotenv` that were added to `build-python.sh`. Since
`build-python.sh` regenerates the spec on each run, this isn't a runtime issue.
But if someone runs `pyinstaller build/app.spec` directly, they get a broken
build.

**Fix:** Either delete `app.spec` (it's auto-generated) and add it to
`.gitignore`, or update it to match `build-python.sh`. Deleting is cleaner:

```bash
echo "build/app.spec" >> .gitignore
rm build/app.spec
```

---

### BUG-17: No `scraped_at` in test seed data — FIXED

**File:** `tests/conftest.py` lines 40-52

**Problem:** Test tweet dicts don't include `scraped_at`, so `database.py:168`
falls back to `datetime.utcnow()`. This means `needs_resummarize()` behavior
depends on the exact timing of test execution — the scraped_at will always be
"now" which is after any summary's `updated_at`.

**Fix:** Add explicit `scraped_at` to the seed data:
```python
"scraped_at": f"2025-01-{10 + i:02d}T12:00:00Z",
```

---

## Summary Table

| ID | Severity | File | One-line Description | Status |
|----|----------|------|---------------------|--------|
| 1 | Critical | app.py:379 | `_resume_batch` clears batch on timeout | FIXED |
| 2 | Critical | app.py:366 | Resume uses wrong provider client | FIXED |
| 3 | Critical | chat.html:122 | XSS — assistant response not escaped | OPEN |
| 4 | Moderate | app.py:410 | Dashboard summary count capped at 5 | FIXED |
| 5 | Moderate | app.py:590 | Stats loads all summaries to count | FIXED |
| 6 | Moderate | app.py:429 | page param not validated | FIXED |
| 7 | Moderate | app.py:489 | limit/offset params not validated | FIXED |
| 8 | Moderate | main.js:93 | Flask crash not shown to user | FIXED |
| 9 | Moderate | main.js:99 | Unix process tree not killed | FIXED |
| 10 | Moderate | database.py | `datetime.utcnow()` deprecated | FIXED |
| 11 | Minor | database.py:231 | LIKE wildcards not escaped | FIXED |
| 12 | Minor | chat.html:137 | formatResponse produces bad HTML | OPEN |
| 13 | Minor | build-python.sh:50 | macOS-only browser path | N/A |
| 14 | Minor | app.py:207 | Root logger pollution | FIXED |
| 15 | Minor | sync.py:33 | basicConfig runs at import | OPEN |
| 16 | Minor | build/app.spec | Stale spec file | FIXED |
| 17 | Minor | conftest.py:40 | No scraped_at in test data | FIXED |
