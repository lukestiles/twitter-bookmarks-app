# Test Plan — New Tests to Add

This document describes all new tests to write. It provides enough context
(file paths, function signatures, expected behavior) for a fresh context window
to implement them without reading the full codebase.

---

## Overview of Existing Tests

- `tests/test_dashboard.py` — 22 tests for the `/dashboard` HTML route
- `tests/test_api.py` — 26 tests for API endpoints, batch persistence, page routes
- `tests/conftest.py` — Shared fixtures: `test_db`, `app_client`, `seeded_client`, `_seed()`

All tests use pytest. The Flask app is at `app.py`. The `conftest.py` fixture
`app_client` monkeypatches `app.db` with a temp SQLite database and provides
a Flask test client. `seeded_client` pre-populates 5 tweets + 2 daily summaries.

Run tests with: `uv run python -m pytest tests/ -v`

---

## New Test File 1: `tests/test_database.py`

Tests for `src/database.py`. Use the `test_db` fixture from `conftest.py`.

### Database class location and key methods

```
src/database.py :: class Database
    __init__(self, db_path)
    add_tweets(self, tweets: list[dict]) -> int
    get_tweets(self, folder, start_date, end_date, limit, offset) -> list[dict]
    search_tweets(self, query: str, limit: int = 50) -> list[dict]
    get_tweet_count(self) -> int
    get_folders(self) -> list[str]
    get_dates_with_tweets(self) -> list[date]
    needs_resummarize(self, target_date: date) -> bool
    get_unsummarized_dates(self) -> list[date]
    get_daily_summary_count(self) -> int
    save_daily_summary(self, summary_date, summary, tweet_count, key_themes)
    get_daily_summary(self, target_date) -> Optional[dict]
    get_provider_config(self, purpose: str) -> dict
    get_setting / set_setting / delete_setting / get_all_settings
    save_chat_message / get_chat_history / delete_chat_session
```

### Tests to write

#### add_tweets
- `test_add_tweets_returns_count`: Add 3 tweets, assert returns 3.
- `test_add_tweets_deduplication`: Add 3 tweets, then add same 3 again, assert returns 0 second time and total count is still 3.
- `test_add_tweets_missing_timestamp`: Add tweet with `timestamp=None`, assert `tweet_date` defaults to `date.today()`.
- `test_add_tweets_parses_iso_timestamp`: Add tweet with `timestamp="2025-01-15T12:00:00Z"`, assert `tweet_date` is `date(2025, 1, 15)`.

Sample tweet dict for these tests:
```python
{"tweet_id": "t1", "author_username": "user1", "author_display_name": "User 1",
 "content": "Hello", "timestamp": "2025-01-15T12:00:00Z", "folder": "Tech",
 "url": "https://x.com/user1/status/t1", "media_urls": [],
 "scraped_at": "2025-01-15T12:00:00Z"}
```

#### search_tweets
- `test_search_finds_matching_content`: Seed tweets, search for "content number 3", assert 1 result.
- `test_search_case_insensitive`: Seed tweets, search "CONTENT NUMBER", assert results found.
- `test_search_escapes_percent_wildcard`: Add a tweet with content "100% done". Search for "%", assert only that tweet (not all tweets). This validates the LIKE wildcard escaping fix (BUG-11).
- `test_search_escapes_underscore_wildcard`: Add tweet with content "a_b". Search for "_", assert only tweets containing literal underscore.

#### needs_resummarize
- `test_needs_resummarize_no_summary_exists`: For a date with tweets but no summary, returns True.
- `test_needs_resummarize_up_to_date`: Create summary for a date after all tweets were scraped, returns False.
- `test_needs_resummarize_new_tweets`: Create summary, then add a new tweet with `scraped_at` after summary's `updated_at`, returns True.

For the timing test, use `time.sleep(0.1)` between operations or manually set `scraped_at` to a future time.

#### save_daily_summary upsert
- `test_save_daily_summary_insert`: Save summary, retrieve it, check fields.
- `test_save_daily_summary_update`: Save summary for a date, save again with different text, verify updated.
- `test_get_daily_summary_count`: Save 3 summaries for different dates, assert count is 3.

#### Settings
- `test_set_and_get_setting`: Set "foo" to "bar", get it back.
- `test_delete_setting`: Set, delete, get returns default.
- `test_get_all_settings`: Set multiple, get_all returns dict.
- `test_get_setting_default`: Get nonexistent key with default, returns default.

#### Chat messages
- `test_save_and_get_chat_history`: Save 3 messages, get_chat_history returns them in chronological order.
- `test_delete_chat_session`: Save messages, delete session, get_chat_history returns empty.
- `test_chat_history_limit`: Save 5 messages with limit=3, returns first 3 chronologically.

#### get_provider_config
- `test_provider_config_defaults_to_openai`: No settings in DB, returns provider="openai" with default model.
- `test_provider_config_reads_db_setting`: Set `summary_provider` to "anthropic" in DB, returns provider="anthropic".
- `test_provider_config_env_fallback`: No DB setting for api_key, set `OPENAI_API_KEY` env var, returned config has that key. Use `monkeypatch.setenv`.

---

## New Test File 2: `tests/test_summarizer.py`

Tests for `src/summarizer.py`. No fixtures needed — these test pure functions.

### Key functions/classes

```
src/summarizer.py :: TweetSummarizer
    build_request_body(self, tweets, context) -> dict
    parse_response(response_text: str) -> dict   # @staticmethod

src/summarizer.py :: ChatAssistant
    __init__(self, provider_config, db, session_id)
    reset_conversation(self)
```

### Tests to write

#### parse_response
- `test_parse_response_valid`: Input with "SUMMARY:\nSome text\n\nKEY THEMES:\n- Theme 1\n- Theme 2", returns `{"summary": "Some text", "themes": ["Theme 1", "Theme 2"]}`.
- `test_parse_response_no_themes_section`: Input with only "SUMMARY:\nSome text", returns `{"summary": "Some text", "themes": []}`.
- `test_parse_response_empty_string`: Returns `{"summary": "", "themes": []}`.
- `test_parse_response_no_markers`: Input without "SUMMARY:" marker, returns `{"summary": "", "themes": []}`.
- `test_parse_response_multiline_summary`: Summary spanning multiple paragraphs before KEY THEMES.

#### build_request_body
- `test_build_request_body_structure`: Returns dict with "model", "max_tokens", "messages" keys.
- `test_build_request_body_truncates_content`: Tweet with 500-char content → content in prompt is truncated to 280.
- `test_build_request_body_includes_context`: Pass `context="test context"`, verify it appears in the prompt.

#### ChatAssistant
- `test_chat_assistant_loads_history_from_db`: Create assistant with a db that has existing messages, verify `conversation_history` is populated.
- `test_chat_assistant_reset_clears_db`: Create assistant, add messages to DB, call `reset_conversation()`, verify DB is cleared and `conversation_history` is empty.

---

## New Test File 3: `tests/test_param_validation.py`

Tests for the `_int_param` helper and route-level parameter handling.
Use the `app_client` fixture.

### Tests to write

#### _int_param helper (test via routes)
- `test_tweets_page_invalid_string`: `GET /tweets?page=abc` returns 200 (defaults to page 1).
- `test_tweets_page_zero`: `GET /tweets?page=0` returns 200 (clamps to page 1).
- `test_tweets_page_negative`: `GET /tweets?page=-5` returns 200 (clamps to page 1).
- `test_api_tweets_limit_invalid`: `GET /api/tweets?limit=abc` returns 200 with default limit.
- `test_api_tweets_limit_too_large`: `GET /api/tweets?limit=99999` returns 200 (clamped to max 500).
- `test_api_search_limit_invalid`: `GET /api/search?q=test&limit=abc` returns 200 with default limit.

#### Date handling
- `test_tweets_invalid_date`: `GET /tweets?date=not-a-date` returns 200 (date filter ignored).
- `test_api_tweets_invalid_date`: `GET /api/tweets?date=not-a-date` returns 200 (date filter ignored).

---

## New Test File 4: `tests/test_settings_api.py`

Tests for `GET/POST /api/settings`. Use the `app_client` and `test_db` fixtures.

### Tests to write

- `test_get_settings_returns_defaults`: GET returns all expected keys with empty/default values.
- `test_get_settings_masks_api_key`: Set a real API key in DB, GET response shows `****` prefix with last 4 chars visible.
- `test_post_settings_saves_values`: POST new provider/model, GET reflects them.
- `test_post_settings_skips_masked_key`: POST with `summary_api_key: "****abcd"` (starts with *), verify DB value is NOT overwritten.
- `test_post_settings_empty_deletes`: POST with empty model value, verify setting is deleted from DB (falls back to default).
- `test_post_settings_ignores_unknown_keys`: POST with `{"unknown_key": "value"}`, verify it's ignored (no DB entry).
- `test_post_settings_clears_chat_assistants`: POST settings, verify `chat_assistants` dict is emptied (import `app` module, check `app.chat_assistants`).

---

## New Test File 5: `tests/test_batch_resume.py`

Tests for the BUG-1 and BUG-2 fixes in `app.py`. These test the helper
functions directly using monkeypatching.

### Key functions in app.py

```python
_save_pending_batch(batch_id, provider, request_metadata)
_load_pending_batch() -> dict | None
_clear_pending_batch()
```

### Tests to write

- `test_timeout_does_not_clear_pending_batch`: Call `_save_pending_batch(...)`,
  then simulate what `_resume_batch` does on timeout: catch a RuntimeError
  containing "timed out", verify `_load_pending_batch()` still returns data.

  Implementation approach: monkeypatch `_poll_and_process_batch` to raise
  `RuntimeError("Batch timed out after 3600s")`, call `_resume_batch(pending)`,
  then assert `_load_pending_batch()` is not None.

- `test_non_timeout_error_clears_pending_batch`: Same setup but raise
  `RuntimeError("API error")`, verify `_load_pending_batch()` returns None.

- `test_resume_uses_saved_provider`: Save a pending batch with
  `provider="anthropic"`. Set current DB summary_provider to "openai".
  Monkeypatch `_poll_and_process_batch` to capture the `provider` arg it
  receives. Call `_resume_batch`. Assert the provider arg is "anthropic"
  (from saved data), not "openai" (from current config).

---

## Summary

| File | Test count | What it covers |
|------|-----------|----------------|
| `tests/test_database.py` | ~22 | Database CRUD, search escaping, resummarize, settings, chat, provider config |
| `tests/test_summarizer.py` | ~10 | Response parsing, request body building, ChatAssistant init/reset |
| `tests/test_param_validation.py` | ~8 | Invalid page/limit/offset/date params |
| `tests/test_settings_api.py` | ~7 | Settings GET/POST, masking, deletion |
| `tests/test_batch_resume.py` | ~3 | Timeout preservation, provider override |
| **Total** | **~50 new tests** | |

Combined with existing 48 tests → ~98 total tests.
