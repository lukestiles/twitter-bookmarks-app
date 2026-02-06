"""Tests for the /dashboard route."""

import os


# ── Basic Route ──────────────────────────────────────────────


def test_dashboard_returns_200(app_client):
    resp = app_client.get("/dashboard")
    assert resp.status_code == 200


def test_dashboard_contains_page_title(app_client):
    html = app_client.get("/dashboard").data.decode()
    assert "Dashboard - Twitter Bookmarks" in html


# ── Empty Database ───────────────────────────────────────────


def test_dashboard_empty_db_shows_zero_counts(app_client):
    html = app_client.get("/dashboard").data.decode()
    # All three stat cards should show 0
    assert html.count(">0<") >= 3


def test_dashboard_empty_db_shows_no_summaries_message(app_client):
    html = app_client.get("/dashboard").data.decode()
    assert "No summaries yet" in html


def test_dashboard_empty_db_shows_no_bookmarks_message(app_client):
    html = app_client.get("/dashboard").data.decode()
    assert "No bookmarks yet" in html


def test_dashboard_empty_db_hides_folders_section(app_client):
    html = app_client.get("/dashboard").data.decode()
    assert "Bookmark Folders" not in html


# ── Populated Database ───────────────────────────────────────


def test_dashboard_populated_shows_tweet_count(seeded_client):
    html = seeded_client.get("/dashboard").data.decode()
    assert ">5<" in html


def test_dashboard_populated_shows_folder_count(seeded_client):
    html = seeded_client.get("/dashboard").data.decode()
    assert ">2<" in html


def test_dashboard_populated_shows_summary_count(seeded_client):
    html = seeded_client.get("/dashboard").data.decode()
    assert ">2<" in html


def test_dashboard_populated_shows_folder_links(seeded_client):
    html = seeded_client.get("/dashboard").data.decode()
    assert "Bookmark Folders" in html
    assert "/tweets?folder=Tech" in html
    assert "/tweets?folder=Science" in html


def test_dashboard_populated_shows_recent_summaries(seeded_client):
    html = seeded_client.get("/dashboard").data.decode()
    assert "Summary for Jan 11" in html or "Summary for Jan 14" in html


def test_dashboard_populated_shows_recent_tweets(seeded_client):
    html = seeded_client.get("/dashboard").data.decode()
    assert "Tweet content number" in html
    assert "@user" in html


# ── Show-Browser Checkbox Removed ────────────────────────────


# ── Template Structure / Layout Changes ──────────────────────


def test_only_three_stats_cards(app_client):
    """'Start Chat' card should be absent; three stat labels present."""
    html = app_client.get("/dashboard").data.decode()
    assert "Start Chat" not in html
    assert "Total Bookmarks" in html
    assert "Folders" in html
    assert "Summaries" in html


def test_stats_grid_uses_three_columns(app_client):
    html = app_client.get("/dashboard").data.decode()
    assert "md:grid-cols-3" in html
    assert "md:grid-cols-4" not in html


def test_recent_content_before_sync_controls(app_client):
    html = app_client.get("/dashboard").data.decode()
    summaries_pos = html.index("Recent Summaries")
    bookmarks_pos = html.index("Recent Bookmarks")
    # The ampersand may or may not be HTML-escaped depending on the template engine
    try:
        sync_pos = html.index("Sync &amp; Import")
    except ValueError:
        sync_pos = html.index("Sync & Import")
    assert summaries_pos < sync_pos
    assert bookmarks_pos < sync_pos


def test_show_browser_checkbox_removed(app_client):
    """'Show browser' checkbox was removed; scraping is always headless."""
    html = app_client.get("/dashboard").data.decode()
    assert 'id="show-browser"' not in html
    assert "Show browser window" not in html


# ── Fixed Nav Bar ───────────────────────────────────────────


def test_nav_is_fixed(app_client):
    """Nav bar should be fixed at the top of the viewport."""
    html = app_client.get("/dashboard").data.decode()
    assert "fixed" in html
    assert "z-30" in html


def test_main_has_top_padding(app_client):
    """Main content should have padding to clear the fixed nav."""
    html = app_client.get("/dashboard").data.decode()
    assert "pt-24" in html


# ── Stat Card IDs (for live updates) ────────────────────────


def test_stat_cards_have_ids(app_client):
    """Stat cards should have IDs so JS can update counts live."""
    html = app_client.get("/dashboard").data.decode()
    assert 'id="stat-bookmarks"' in html
    assert 'id="stat-folders"' in html
    assert 'id="stat-summaries"' in html


# ── Dashboard JS Features ───────────────────────────────────


def test_dashboard_js_has_refresh_stats(app_client):
    """Dashboard JS should include the refreshStats function."""
    html = app_client.get("/dashboard").data.decode()
    assert "refreshStats" in html


def test_dashboard_js_has_visibility_listener(app_client):
    """Dashboard should resume polling on visibility change (wake from sleep)."""
    html = app_client.get("/dashboard").data.decode()
    assert "visibilitychange" in html


def test_sync_always_headless(app_client):
    """The startSync JS should always pass headless: true."""
    html = app_client.get("/dashboard").data.decode()
    assert "headless: true" in html
