"""Tests for batch resume logic (BUG-1 / BUG-2 fixes) in app.py."""

import json
from datetime import date


def test_timeout_does_not_clear_pending_batch(test_db, monkeypatch):
    import app as app_module

    monkeypatch.setattr(app_module, "db", test_db)

    # Save a pending batch
    app_module._save_pending_batch(
        batch_id="batch_123",
        provider="openai",
        request_metadata={
            "daily__2025-01-15": {
                "type": "daily", "date": date(2025, 1, 15),
                "folder": None, "tweet_count": 3,
            }
        },
    )

    # Monkeypatch _poll_and_process_batch to simulate timeout
    def fake_poll(*args, **kwargs):
        raise RuntimeError("Batch timed out after 3600s")

    monkeypatch.setattr(app_module, "_poll_and_process_batch", fake_poll)

    pending = app_module._load_pending_batch()
    app_module._resume_batch(pending)

    # Pending batch should still exist (not cleared on timeout)
    assert app_module._load_pending_batch() is not None


def test_non_timeout_error_clears_pending_batch(test_db, monkeypatch):
    import app as app_module

    monkeypatch.setattr(app_module, "db", test_db)

    app_module._save_pending_batch(
        batch_id="batch_456",
        provider="openai",
        request_metadata={
            "daily__2025-01-15": {
                "type": "daily", "date": date(2025, 1, 15),
                "folder": None, "tweet_count": 3,
            }
        },
    )

    def fake_poll(*args, **kwargs):
        raise RuntimeError("API error")

    monkeypatch.setattr(app_module, "_poll_and_process_batch", fake_poll)

    pending = app_module._load_pending_batch()
    app_module._resume_batch(pending)

    # Pending batch should be cleared for non-timeout errors
    assert app_module._load_pending_batch() is None


def test_resume_uses_saved_provider(test_db, monkeypatch):
    import app as app_module

    monkeypatch.setattr(app_module, "db", test_db)

    # Set current DB provider to openai
    test_db.set_setting("summary_provider", "openai")

    # Save pending batch with anthropic provider
    app_module._save_pending_batch(
        batch_id="batch_789",
        provider="anthropic",
        request_metadata={
            "daily__2025-01-15": {
                "type": "daily", "date": date(2025, 1, 15),
                "folder": None, "tweet_count": 3,
            }
        },
    )

    captured = {}

    def fake_poll(batch_summarizer, batch_id, provider, request_metadata):
        captured["provider"] = provider
        # Return 0 summaries to finish cleanly
        return 0

    monkeypatch.setattr(app_module, "_poll_and_process_batch", fake_poll)

    pending = app_module._load_pending_batch()
    app_module._resume_batch(pending)

    # The provider passed to _poll_and_process_batch should be from
    # the saved batch ("anthropic"), not from current config ("openai")
    assert captured["provider"] == "anthropic"
