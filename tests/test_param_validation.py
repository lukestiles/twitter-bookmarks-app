"""Tests for _int_param helper and route-level parameter handling."""


# ── _int_param via /tweets page route ────────────────────────


def test_tweets_page_invalid_string(app_client):
    resp = app_client.get("/tweets?page=abc")
    assert resp.status_code == 200


def test_tweets_page_zero(app_client):
    resp = app_client.get("/tweets?page=0")
    assert resp.status_code == 200


def test_tweets_page_negative(app_client):
    resp = app_client.get("/tweets?page=-5")
    assert resp.status_code == 200


# ── _int_param via /api/tweets ───────────────────────────────


def test_api_tweets_limit_invalid(app_client):
    resp = app_client.get("/api/tweets?limit=abc")
    assert resp.status_code == 200
    data = resp.get_json()
    assert "tweets" in data


def test_api_tweets_limit_too_large(app_client):
    resp = app_client.get("/api/tweets?limit=99999")
    assert resp.status_code == 200
    # The response should succeed (limit clamped to 500 internally)
    data = resp.get_json()
    assert "tweets" in data


# ── _int_param via /api/search ───────────────────────────────


def test_api_search_limit_invalid(app_client):
    resp = app_client.get("/api/search?q=test&limit=abc")
    assert resp.status_code == 200
    data = resp.get_json()
    assert "results" in data


# ── Date handling ────────────────────────────────────────────


def test_tweets_invalid_date(app_client):
    resp = app_client.get("/tweets?date=not-a-date")
    assert resp.status_code == 200


def test_api_tweets_invalid_date(app_client):
    resp = app_client.get("/api/tweets?date=not-a-date")
    assert resp.status_code == 200
    data = resp.get_json()
    assert "tweets" in data
