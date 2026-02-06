"""Tests for src/database.py — Database class."""

import time
from datetime import date, datetime, timezone

from database import Database


# ── Sample tweet helper ──────────────────────────────────────


def _tweet(id, content="Hello", timestamp="2025-01-15T12:00:00Z", folder="Tech"):
    return {
        "tweet_id": id,
        "author_username": "user1",
        "author_display_name": "User 1",
        "content": content,
        "timestamp": timestamp,
        "folder": folder,
        "url": f"https://x.com/user1/status/{id}",
        "media_urls": [],
        "scraped_at": timestamp or "2025-01-15T12:00:00Z",
    }


# ── add_tweets ───────────────────────────────────────────────


def test_add_tweets_returns_count(test_db):
    tweets = [_tweet("t1"), _tweet("t2"), _tweet("t3")]
    assert test_db.add_tweets(tweets) == 3


def test_add_tweets_deduplication(test_db):
    tweets = [_tweet("t1"), _tweet("t2"), _tweet("t3")]
    test_db.add_tweets(tweets)
    assert test_db.add_tweets(tweets) == 0
    assert test_db.get_tweet_count() == 3


def test_add_tweets_missing_timestamp(test_db):
    tweet = _tweet("t1", timestamp=None)
    test_db.add_tweets([tweet])
    tweets = test_db.get_tweets()
    assert tweets[0]["tweet_date"] == date.today().isoformat()


def test_add_tweets_parses_iso_timestamp(test_db):
    tweet = _tweet("t1", timestamp="2025-01-15T12:00:00Z")
    test_db.add_tweets([tweet])
    tweets = test_db.get_tweets()
    assert tweets[0]["tweet_date"] == "2025-01-15"


# ── search_tweets ────────────────────────────────────────────


def test_search_finds_matching_content(test_db):
    tweets = [
        _tweet("t1", content="Tweet content number 1"),
        _tweet("t2", content="Tweet content number 2"),
        _tweet("t3", content="Tweet content number 3"),
    ]
    test_db.add_tweets(tweets)
    results = test_db.search_tweets("content number 3")
    assert len(results) == 1
    assert results[0]["tweet_id"] == "t3"


def test_search_case_insensitive(test_db):
    tweets = [
        _tweet("t1", content="Tweet content number 1"),
        _tweet("t2", content="Tweet content number 2"),
    ]
    test_db.add_tweets(tweets)
    results = test_db.search_tweets("CONTENT NUMBER")
    assert len(results) == 2


def test_search_escapes_percent_wildcard(test_db):
    tweets = [
        _tweet("t1", content="100% done"),
        _tweet("t2", content="Hello world"),
        _tweet("t3", content="Another tweet"),
    ]
    test_db.add_tweets(tweets)
    results = test_db.search_tweets("%")
    assert len(results) == 1
    assert results[0]["tweet_id"] == "t1"


def test_search_escapes_underscore_wildcard(test_db):
    tweets = [
        _tweet("t1", content="a_b test"),
        _tweet("t2", content="Hello world"),
        _tweet("t3", content="abc test"),
    ]
    test_db.add_tweets(tweets)
    results = test_db.search_tweets("_")
    assert len(results) == 1
    assert results[0]["tweet_id"] == "t1"


# ── needs_resummarize ────────────────────────────────────────


def test_needs_resummarize_no_summary_exists(test_db):
    test_db.add_tweets([_tweet("t1", timestamp="2025-01-15T12:00:00Z")])
    assert test_db.needs_resummarize(date(2025, 1, 15)) is True


def test_needs_resummarize_up_to_date(test_db):
    test_db.add_tweets([_tweet("t1", timestamp="2025-01-15T12:00:00Z")])
    # Summary created after the tweet was scraped
    time.sleep(0.1)
    test_db.save_daily_summary(
        summary_date=date(2025, 1, 15),
        summary="Summary",
        tweet_count=1,
        key_themes=["theme"],
    )
    assert test_db.needs_resummarize(date(2025, 1, 15)) is False


def test_needs_resummarize_new_tweets(test_db):
    test_db.add_tweets([_tweet("t1", timestamp="2025-01-15T12:00:00Z")])
    time.sleep(0.1)
    test_db.save_daily_summary(
        summary_date=date(2025, 1, 15),
        summary="Summary",
        tweet_count=1,
        key_themes=["theme"],
    )
    # Add a new tweet with scraped_at after the summary was created
    time.sleep(0.1)
    new_tweet = _tweet("t2", timestamp="2025-01-15T14:00:00Z")
    new_tweet["scraped_at"] = datetime.now(timezone.utc).isoformat()
    test_db.add_tweets([new_tweet])
    assert test_db.needs_resummarize(date(2025, 1, 15)) is True


# ── save_daily_summary / get_daily_summary ───────────────────


def test_save_daily_summary_insert(test_db):
    test_db.save_daily_summary(
        summary_date=date(2025, 1, 15),
        summary="Test summary",
        tweet_count=5,
        key_themes=["AI", "Python"],
    )
    result = test_db.get_daily_summary(date(2025, 1, 15))
    assert result is not None
    assert result["summary"] == "Test summary"
    assert result["tweet_count"] == "5"
    assert result["key_themes"] == ["AI", "Python"]


def test_save_daily_summary_update(test_db):
    test_db.save_daily_summary(
        summary_date=date(2025, 1, 15),
        summary="First summary",
        tweet_count=3,
        key_themes=["AI"],
    )
    test_db.save_daily_summary(
        summary_date=date(2025, 1, 15),
        summary="Updated summary",
        tweet_count=5,
        key_themes=["AI", "ML"],
    )
    result = test_db.get_daily_summary(date(2025, 1, 15))
    assert result["summary"] == "Updated summary"
    assert result["tweet_count"] == "5"
    assert result["key_themes"] == ["AI", "ML"]


def test_get_daily_summary_count(test_db):
    for day in (10, 11, 12):
        test_db.save_daily_summary(
            summary_date=date(2025, 1, day),
            summary=f"Summary for day {day}",
            tweet_count=1,
            key_themes=[],
        )
    assert test_db.get_daily_summary_count() == 3


# ── Settings ─────────────────────────────────────────────────


def test_set_and_get_setting(test_db):
    test_db.set_setting("foo", "bar")
    assert test_db.get_setting("foo") == "bar"


def test_delete_setting(test_db):
    test_db.set_setting("foo", "bar")
    test_db.delete_setting("foo")
    assert test_db.get_setting("foo", "default") == "default"


def test_get_all_settings(test_db):
    test_db.set_setting("a", "1")
    test_db.set_setting("b", "2")
    all_settings = test_db.get_all_settings()
    assert all_settings == {"a": "1", "b": "2"}


def test_get_setting_default(test_db):
    assert test_db.get_setting("nonexistent", "fallback") == "fallback"


# ── Chat messages ────────────────────────────────────────────


def test_save_and_get_chat_history(test_db):
    test_db.save_chat_message("sess1", "user", "Hello")
    test_db.save_chat_message("sess1", "assistant", "Hi there")
    test_db.save_chat_message("sess1", "user", "How are you?")
    history = test_db.get_chat_history("sess1")
    assert len(history) == 3
    assert history[0]["role"] == "user"
    assert history[0]["content"] == "Hello"
    assert history[1]["role"] == "assistant"
    assert history[2]["content"] == "How are you?"


def test_delete_chat_session(test_db):
    test_db.save_chat_message("sess1", "user", "Hello")
    test_db.save_chat_message("sess1", "assistant", "Hi")
    test_db.delete_chat_session("sess1")
    assert test_db.get_chat_history("sess1") == []


def test_chat_history_limit(test_db):
    for i in range(5):
        test_db.save_chat_message("sess1", "user", f"Message {i}")
    history = test_db.get_chat_history("sess1", limit=3)
    assert len(history) == 3
    # Should be first 3 chronologically
    assert history[0]["content"] == "Message 0"
    assert history[2]["content"] == "Message 2"


# ── get_provider_config ──────────────────────────────────────


def test_provider_config_defaults_to_openai(test_db):
    config = test_db.get_provider_config("summary")
    assert config["provider"] == "openai"
    assert config["model"]  # should have a default model


def test_provider_config_reads_db_setting(test_db):
    test_db.set_setting("summary_provider", "anthropic")
    config = test_db.get_provider_config("summary")
    assert config["provider"] == "anthropic"


def test_provider_config_env_fallback(test_db, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-key-12345")
    config = test_db.get_provider_config("summary")
    assert config["api_key"] == "sk-test-key-12345"
