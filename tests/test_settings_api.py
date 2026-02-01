"""Tests for GET/POST /api/settings."""

import json


# ── GET /api/settings ────────────────────────────────────────


def test_get_settings_returns_defaults(app_client):
    data = app_client.get("/api/settings").get_json()
    expected_keys = {
        "summary_provider", "summary_model", "summary_api_key", "summary_api_base",
        "chat_provider", "chat_model", "chat_api_key", "chat_api_base",
    }
    assert expected_keys == set(data.keys())


def test_get_settings_masks_api_key(app_client, test_db):
    test_db.set_setting("summary_api_key", "sk-realkey1234")
    data = app_client.get("/api/settings").get_json()
    masked = data["summary_api_key"]
    assert masked.endswith("1234")
    assert masked.startswith("*")
    assert "realkey" not in masked


# ── POST /api/settings ───────────────────────────────────────


def test_post_settings_saves_values(app_client, test_db):
    app_client.post(
        "/api/settings",
        data=json.dumps({"summary_provider": "anthropic", "summary_model": "claude-haiku"}),
        content_type="application/json",
    )
    data = app_client.get("/api/settings").get_json()
    assert data["summary_provider"] == "anthropic"
    assert data["summary_model"] == "claude-haiku"


def test_post_settings_skips_masked_key(app_client, test_db):
    test_db.set_setting("summary_api_key", "sk-realkey1234")
    # POST with masked value — should NOT overwrite
    app_client.post(
        "/api/settings",
        data=json.dumps({"summary_api_key": "****1234"}),
        content_type="application/json",
    )
    assert test_db.get_setting("summary_api_key") == "sk-realkey1234"


def test_post_settings_empty_deletes(app_client, test_db):
    test_db.set_setting("summary_model", "gpt-4")
    app_client.post(
        "/api/settings",
        data=json.dumps({"summary_model": ""}),
        content_type="application/json",
    )
    assert test_db.get_setting("summary_model") is None


def test_post_settings_ignores_unknown_keys(app_client, test_db):
    app_client.post(
        "/api/settings",
        data=json.dumps({"unknown_key": "value"}),
        content_type="application/json",
    )
    assert test_db.get_setting("unknown_key") is None


def test_post_settings_clears_chat_assistants(app_client):
    import app as app_module

    # Seed a chat assistant entry
    app_module.chat_assistants["fake-session"] = "placeholder"
    assert len(app_module.chat_assistants) > 0

    app_client.post(
        "/api/settings",
        data=json.dumps({"summary_provider": "openai"}),
        content_type="application/json",
    )
    assert len(app_module.chat_assistants) == 0
