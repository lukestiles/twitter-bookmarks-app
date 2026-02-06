"""Shared fixtures for dashboard tests."""

import os
import pytest
from datetime import date, datetime

from database import Database


@pytest.fixture()
def test_db(tmp_path):
    """Fresh Database instance backed by a temp SQLite file."""
    db_file = tmp_path / "data" / "test.db"
    return Database(str(db_file))


@pytest.fixture()
def browser_data_dir(tmp_path):
    """Temp directory used for browser-session detection."""
    bd = tmp_path / "browser_data"
    bd.mkdir()
    return bd


@pytest.fixture()
def app_client(test_db, browser_data_dir, monkeypatch):
    """Flask test client with monkeypatched db and BROWSER_DATA_DIR."""
    import app as app_module

    monkeypatch.setattr(app_module, "db", test_db)
    monkeypatch.setenv("BROWSER_DATA_DIR", str(browser_data_dir))

    app_module.app.config["TESTING"] = True
    with app_module.app.test_client() as client:
        yield client


def _seed(db):
    """Populate *db* with 5 tweets across 2 folders and 2 daily summaries."""
    tweets = [
        {
            "tweet_id": f"t{i}",
            "author_username": f"user{i}",
            "author_display_name": f"User {i}",
            "content": f"Tweet content number {i}",
            "timestamp": f"2025-01-{10 + i:02d}T12:00:00Z",
            "folder": "Tech" if i <= 3 else "Science",
            "url": f"https://twitter.com/user{i}/status/t{i}",
            "media_urls": [],
            "scraped_at": f"2025-01-{10 + i:02d}T12:00:00Z",
        }
        for i in range(1, 6)
    ]
    db.add_tweets(tweets)

    db.save_daily_summary(
        summary_date=date(2025, 1, 11),
        summary="Summary for Jan 11 about tech topics.",
        tweet_count=3,
        key_themes=["AI", "Python"],
    )
    db.save_daily_summary(
        summary_date=date(2025, 1, 14),
        summary="Summary for Jan 14 about science topics.",
        tweet_count=2,
        key_themes=["Physics", "Space"],
    )


@pytest.fixture()
def seed_database():
    """Return the seed helper so tests can call it on any db."""
    return _seed


@pytest.fixture()
def seeded_client(test_db, browser_data_dir, monkeypatch):
    """Flask test client with a pre-seeded database."""
    import app as app_module

    _seed(test_db)

    monkeypatch.setattr(app_module, "db", test_db)
    monkeypatch.setenv("BROWSER_DATA_DIR", str(browser_data_dir))

    app_module.app.config["TESTING"] = True
    with app_module.app.test_client() as client:
        yield client
