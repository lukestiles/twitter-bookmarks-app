"""Tests for API endpoints and batch persistence."""

import json
from datetime import date


# ── /api/stats ──────────────────────────────────────────────


def test_api_stats_returns_200(app_client):
    resp = app_client.get("/api/stats")
    assert resp.status_code == 200


def test_api_stats_empty_db(app_client):
    data = app_client.get("/api/stats").get_json()
    assert data["tweet_count"] == 0
    assert data["folder_count"] == 0
    assert data["summary_count"] == 0
    assert data["folders"] == []


def test_api_stats_includes_summary_count(app_client):
    """The summary_count field should be present in the response."""
    data = app_client.get("/api/stats").get_json()
    assert "summary_count" in data


def test_api_stats_populated(seeded_client):
    data = seeded_client.get("/api/stats").get_json()
    assert data["tweet_count"] == 5
    assert data["folder_count"] == 2
    assert data["summary_count"] == 2
    assert set(data["folders"]) == {"Tech", "Science"}


# ── /api/tweets ─────────────────────────────────────────────


def test_api_tweets_empty(app_client):
    data = app_client.get("/api/tweets").get_json()
    assert data["tweets"] == []


def test_api_tweets_populated(seeded_client):
    data = seeded_client.get("/api/tweets").get_json()
    assert len(data["tweets"]) == 5


def test_api_tweets_filter_by_folder(seeded_client):
    data = seeded_client.get("/api/tweets?folder=Tech").get_json()
    assert len(data["tweets"]) == 3
    assert all(t["folder"] == "Tech" for t in data["tweets"])


def test_api_tweets_filter_by_date(seeded_client):
    data = seeded_client.get("/api/tweets?date=2025-01-11").get_json()
    assert len(data["tweets"]) == 1


def test_api_tweets_limit(seeded_client):
    data = seeded_client.get("/api/tweets?limit=2").get_json()
    assert len(data["tweets"]) == 2


# ── /api/search ─────────────────────────────────────────────


def test_api_search_requires_query(app_client):
    resp = app_client.get("/api/search")
    assert resp.status_code == 400


def test_api_search_no_results(seeded_client):
    data = seeded_client.get("/api/search?q=nonexistent").get_json()
    assert data["results"] == []


def test_api_search_finds_content(seeded_client):
    data = seeded_client.get("/api/search?q=Tweet+content").get_json()
    assert len(data["results"]) == 5


# ── /api/summaries ──────────────────────────────────────────


def test_api_daily_summaries_empty(app_client):
    data = app_client.get("/api/summaries/daily").get_json()
    assert data["summaries"] == []


def test_api_daily_summaries_populated(seeded_client):
    data = seeded_client.get("/api/summaries/daily").get_json()
    assert len(data["summaries"]) == 2


def test_api_folder_summaries_empty(app_client):
    data = app_client.get("/api/summaries/folder").get_json()
    assert data["summaries"] == []


# ── /api/sync/status ────────────────────────────────────────


def test_api_sync_status_idle(app_client):
    data = app_client.get("/api/sync/status").get_json()
    assert data["running"] is False
    assert data["status"] == "idle"


def test_api_sync_status_has_expected_fields(app_client):
    data = app_client.get("/api/sync/status").get_json()
    expected_fields = {"running", "phase", "status", "message", "progress", "error", "log", "result"}
    assert expected_fields.issubset(set(data.keys()))


# ── /api/sync/start ─────────────────────────────────────────


def test_api_sync_start_requires_action(app_client):
    resp = app_client.post("/api/sync/start",
                           data=json.dumps({}),
                           content_type="application/json")
    assert resp.status_code == 400


# ── /api/sync/cancel ────────────────────────────────────────


def test_api_sync_cancel_no_job(app_client):
    resp = app_client.post("/api/sync/cancel")
    assert resp.status_code == 400


# ── Batch Persistence Helpers ───────────────────────────────


def test_save_and_load_pending_batch(test_db, monkeypatch):
    """Round-trip: save → load should return the same data."""
    import app as app_module

    monkeypatch.setattr(app_module, "db", test_db)

    request_metadata = {
        "daily__2025-01-11": {
            "type": "daily",
            "date": date(2025, 1, 11),
            "folder": None,
            "tweet_count": 3,
        },
        "folder__Tech__2025-01-11": {
            "type": "folder",
            "date": date(2025, 1, 11),
            "folder": "Tech",
            "tweet_count": 2,
        },
    }

    app_module._save_pending_batch("batch_abc123", "openai", request_metadata)
    loaded = app_module._load_pending_batch()

    assert loaded is not None
    assert loaded["batch_id"] == "batch_abc123"
    assert loaded["provider"] == "openai"
    assert loaded["request_metadata"]["daily__2025-01-11"]["date"] == date(2025, 1, 11)
    assert loaded["request_metadata"]["folder__Tech__2025-01-11"]["folder"] == "Tech"


def test_clear_pending_batch(test_db, monkeypatch):
    """Clearing should make load return None."""
    import app as app_module

    monkeypatch.setattr(app_module, "db", test_db)

    app_module._save_pending_batch("batch_xyz", "anthropic", {
        "daily__2025-01-15": {
            "type": "daily", "date": date(2025, 1, 15),
            "folder": None, "tweet_count": 5,
        },
    })
    assert app_module._load_pending_batch() is not None

    app_module._clear_pending_batch()
    assert app_module._load_pending_batch() is None


def test_load_pending_batch_empty(test_db, monkeypatch):
    """Loading when nothing is saved should return None."""
    import app as app_module

    monkeypatch.setattr(app_module, "db", test_db)

    assert app_module._load_pending_batch() is None


# ── Page Routes ─────────────────────────────────────────────


def test_home_returns_chat(app_client):
    resp = app_client.get("/")
    assert resp.status_code == 200
    html = resp.data.decode()
    assert "chat" in html.lower() or "Chat" in html


def test_tweets_page_returns_200(app_client):
    resp = app_client.get("/tweets")
    assert resp.status_code == 200


def test_summaries_page_returns_200(app_client):
    resp = app_client.get("/summaries")
    assert resp.status_code == 200


def test_chat_redirect(app_client):
    resp = app_client.get("/chat")
    assert resp.status_code == 302 or resp.status_code == 308
