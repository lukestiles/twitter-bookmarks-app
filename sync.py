#!/usr/bin/env python3
"""
Daily sync script for Twitter bookmarks.
Designed to be run via cron job.

Usage:
    python sync.py              # Full sync: scrape + summarize
    python sync.py --scrape     # Only scrape new bookmarks
    python sync.py --summarize  # Generate summaries via Batch API (default)
    python sync.py --summarize --no-batch  # Force synchronous API
    python sync.py --headless   # Run browser in headless mode
"""

import os
import sys
import argparse
import logging
from datetime import date, timedelta
from dotenv import load_dotenv

# Add src to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), 'src'))

from database import Database
from scraper import TwitterBookmarksScraper
from summarizer import TweetSummarizer, BatchSummarizer

logger = logging.getLogger("sync")


def scrape_bookmarks(db: Database, headless: bool = False) -> int:
    """Scrape new bookmarks from Twitter."""
    logger.info("Starting bookmark scrape...")

    # Get existing tweet IDs to avoid duplicates
    existing_ids = db.get_all_tweet_ids()
    logger.info(f"Found {len(existing_ids)} existing tweets in database")

    # Initialize scraper
    scraper = TwitterBookmarksScraper(
        browser_data_dir=os.getenv("BROWSER_DATA_DIR", "./browser_data"),
        headless=headless
    )

    try:
        tweets = scraper.run(
            username=os.getenv("TWITTER_USERNAME"),
            password=os.getenv("TWITTER_PASSWORD"),
            existing_ids=existing_ids
        )

        if tweets:
            # Convert Tweet objects to dicts
            tweet_dicts = [t.to_dict() for t in tweets]
            new_count = db.add_tweets(tweet_dicts)
            logger.info(f"Added {new_count} new tweets to database")
            return new_count
        else:
            logger.info("No new tweets found")
            return 0

    except Exception as e:
        logger.error(f"Scrape failed: {e}")
        raise


def generate_summaries(db: Database, days_back: int = 7) -> int:
    """Generate summaries for dates that don't have them."""
    logger.info("Starting summary generation...")

    config = db.get_provider_config("summary")
    summarizer = TweetSummarizer(provider_config=config)
    summaries_created = 0
    consecutive_failures = 0
    max_consecutive_failures = 3

    # Get dates that need summaries
    unsummarized_dates = db.get_unsummarized_dates()
    stale_dates = db.get_stale_summary_dates()

    # Also check recent dates that might have new tweets
    today = date.today()
    recent_dates = [today - timedelta(days=i) for i in range(days_back)]

    dates_to_process = set(unsummarized_dates) | set(stale_dates) | set(recent_dates)
    dates_to_process = sorted(dates_to_process, reverse=True)

    logger.info(f"Processing {len(dates_to_process)} dates for summaries")

    for target_date in dates_to_process:
        tweets = db.get_tweets_by_date(target_date)

        if not tweets:
            continue

        if not db.needs_resummarize(target_date):
            logger.info(f"Skipping {target_date} — summary is up-to-date")
            continue

        logger.info(f"Summarizing {len(tweets)} tweets for {target_date}")

        try:
            # Generate daily summary
            result = summarizer.summarize_day(tweets, target_date)
            db.save_daily_summary(
                summary_date=target_date,
                summary=result["summary"],
                tweet_count=len(tweets),
                key_themes=result["themes"]
            )
            summaries_created += 1
            consecutive_failures = 0

            # Generate folder summaries
            folders = set(t["folder"] for t in tweets)
            for folder in folders:
                folder_tweets = [t for t in tweets if t["folder"] == folder]
                if folder_tweets:
                    folder_result = summarizer.summarize_folder(
                        folder_tweets, folder, target_date
                    )
                    db.save_folder_summary(
                        folder=folder,
                        summary_date=target_date,
                        summary=folder_result["summary"],
                        tweet_count=len(folder_tweets),
                        key_topics=folder_result["themes"]
                    )

        except Exception as e:
            status_code = getattr(e, 'status_code', None)
            if status_code == 429 and consecutive_failures >= max_consecutive_failures:
                logger.error(f"Aborting: {consecutive_failures} consecutive rate limit errors")
                break
            consecutive_failures += 1
            logger.error(f"Failed to summarize {target_date}: {e}")
            if consecutive_failures >= max_consecutive_failures:
                logger.error(f"Aborting: {consecutive_failures} consecutive failures")
                break

    logger.info(f"Created {summaries_created} daily summaries")
    return summaries_created


def generate_summaries_batch(db: Database, days_back: int = 7,
                             poll_interval: int = 30, max_wait: int = 3600) -> int:
    """Generate summaries using batch API (OpenAI/Anthropic) or sequential fallback (Ollama)."""
    logger.info("Starting batch summary generation...")

    config = db.get_provider_config("summary")
    batch_summarizer = BatchSummarizer(provider_config=config)

    # --- Phase 1: Collect ---
    unsummarized_dates = db.get_unsummarized_dates()
    stale_dates = db.get_stale_summary_dates()
    today = date.today()
    recent_dates = [today - timedelta(days=i) for i in range(days_back)]
    dates_to_process = sorted(set(unsummarized_dates) | set(stale_dates) | set(recent_dates), reverse=True)

    request_items = []
    request_metadata = {}  # custom_id -> {type, date, folder, tweet_count}

    for target_date in dates_to_process:
        tweets = db.get_tweets_by_date(target_date)
        if not tweets:
            continue

        if not db.needs_resummarize(target_date):
            logger.info(f"Skipping {target_date} — summary is up-to-date")
            continue

        date_str = target_date.strftime("%B %d, %Y")
        date_iso = target_date.isoformat()

        # Daily summary request
        daily_id = f"daily__{date_iso}"
        request_items.append({
            "custom_id": daily_id,
            "tweets": tweets,
            "context": f"These are tweets bookmarked on {date_str}.",
        })
        request_metadata[daily_id] = {
            "type": "daily",
            "date": target_date,
            "folder": None,
            "tweet_count": len(tweets),
        }

        # Folder summary requests
        folders = set(t["folder"] for t in tweets)
        for folder in folders:
            folder_tweets = [t for t in tweets if t["folder"] == folder]
            if not folder_tweets:
                continue
            folder_id = f"folder__{folder}__{date_iso}"
            request_items.append({
                "custom_id": folder_id,
                "tweets": folder_tweets,
                "context": f"These are tweets from the '{folder}' folder, bookmarked on {date_str}.",
            })
            request_metadata[folder_id] = {
                "type": "folder",
                "date": target_date,
                "folder": folder,
                "tweet_count": len(folder_tweets),
            }

    if not request_items:
        logger.info("No dates need summarization")
        return 0

    logger.info(f"Collected {len(request_items)} batch requests")

    # --- Phase 2: Submit, Poll, Download via unified method ---
    results = batch_summarizer.run_batch(
        request_items, poll_interval=poll_interval, max_wait=max_wait
    )

    # --- Phase 3: Process results ---
    summaries_created = 0

    for custom_id, parsed in results.items():
        meta = request_metadata.get(custom_id)
        if not meta:
            logger.warning(f"No metadata for batch result: {custom_id}")
            continue

        if meta["type"] == "daily":
            db.save_daily_summary(
                summary_date=meta["date"],
                summary=parsed["summary"],
                tweet_count=meta["tweet_count"],
                key_themes=parsed["themes"],
            )
            summaries_created += 1
        elif meta["type"] == "folder":
            db.save_folder_summary(
                folder=meta["folder"],
                summary_date=meta["date"],
                summary=parsed["summary"],
                tweet_count=meta["tweet_count"],
                key_topics=parsed["themes"],
            )

    logger.info(f"Created {summaries_created} daily summaries from batch")
    return summaries_created


def main():
    parser = argparse.ArgumentParser(description="Sync Twitter bookmarks")
    parser.add_argument("--scrape", action="store_true", help="Only scrape bookmarks")
    parser.add_argument("--summarize", action="store_true", help="Only generate summaries")
    parser.add_argument("--headless", action="store_true", help="Run browser headless")
    parser.add_argument("--days", type=int, default=7, help="Days back to summarize")
    parser.add_argument("--no-batch", action="store_true", help="Use synchronous API instead of Batch API")
    parser.add_argument("--poll-interval", type=int, default=30, help="Batch poll interval in seconds")
    parser.add_argument("--max-wait", type=int, default=3600, help="Max seconds to wait for batch completion")
    args = parser.parse_args()

    # Load environment
    load_dotenv()

    # Configure logging (only when run as CLI script, not when imported)
    db_path = os.getenv("DATABASE_PATH", "./data/bookmarks.db")
    log_dir = os.path.dirname(os.path.dirname(os.path.abspath(db_path))) if os.path.dirname(db_path) else "."
    log_path = os.path.join(log_dir, "sync.log")

    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(levelname)s - %(message)s',
        handlers=[
            logging.StreamHandler(),
            logging.FileHandler(log_path)
        ]
    )

    # Initialize database
    db = Database(db_path)

    logger.info("=" * 50)
    logger.info("Twitter Bookmarks Sync Started")
    logger.info("=" * 50)

    try:
        # Default: do both scrape and summarize
        do_scrape = args.scrape or (not args.scrape and not args.summarize)
        do_summarize = args.summarize or (not args.scrape and not args.summarize)

        if do_scrape:
            new_tweets = scrape_bookmarks(db, headless=args.headless)
            logger.info(f"Scrape complete: {new_tweets} new tweets")

        if do_summarize:
            if args.no_batch:
                new_summaries = generate_summaries(db, days_back=args.days)
            else:
                try:
                    new_summaries = generate_summaries_batch(
                        db,
                        days_back=args.days,
                        poll_interval=args.poll_interval,
                        max_wait=args.max_wait,
                    )
                except Exception as e:
                    logger.warning(f"Batch summarization failed ({type(e).__name__}: {e}); falling back to synchronous summarization")
                    new_summaries = generate_summaries(db, days_back=args.days)
                    logger.info(f"Synchronous fallback completed: {new_summaries} summaries")
            logger.info(f"Summarization complete: {new_summaries} summaries")

        logger.info("Sync completed successfully!")
        return 0

    except Exception as e:
        logger.error(f"Sync failed: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
