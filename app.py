"""
Flask web application for browsing tweets and summaries,
with a chat interface for querying and brainstorming.
"""

import os
import sys
import logging
import threading
import traceback
import json
import time
from datetime import date, datetime, timedelta
from flask import Flask, render_template, request, jsonify, session, redirect
from dotenv import load_dotenv

# Add src to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), 'src'))

from database import Database
from summarizer import ChatAssistant, BatchSummarizer, TweetSummarizer

load_dotenv()

app = Flask(__name__)
app.secret_key = os.getenv("FLASK_SECRET_KEY", "dev-secret-key-change-in-production")


def _int_param(name, default, min_val=0, max_val=10000):
    """Safely parse an integer query parameter with bounds."""
    try:
        return max(min_val, min(max_val, int(request.args.get(name, default))))
    except (ValueError, TypeError):
        return default

# Initialize database
db_path = os.getenv("DATABASE_PATH", "./data/bookmarks.db")
db = Database(db_path)

# Chat assistant instance (per-request, with session history)
chat_assistants = {}
MAX_CHAT_ASSISTANTS = 100


def get_chat_assistant(session_id: str) -> ChatAssistant:
    """Get or create chat assistant for session."""
    if session_id not in chat_assistants:
        while len(chat_assistants) >= MAX_CHAT_ASSISTANTS:
            oldest_key = next(iter(chat_assistants))
            del chat_assistants[oldest_key]
        config = db.get_provider_config("chat")
        chat_assistants[session_id] = ChatAssistant(
            provider_config=config, db=db, session_id=session_id
        )
    return chat_assistants[session_id]


# ============ Sync State ============

MAX_LOG_LINES = 200

sync_state = {
    "running": False,
    "phase": None,
    "status": "idle",
    "message": "",
    "progress": None,
    "error": None,
    "log": [],
    "result": None,
    "cancel_requested": False,
}
_sync_lock = threading.Lock()


def _update_sync(**kwargs):
    with _sync_lock:
        sync_state.update(kwargs)


class SyncLogHandler(logging.Handler):
    """Captures log records into sync_state['log']."""

    def emit(self, record):
        msg = self.format(record)
        with _sync_lock:
            sync_state["log"].append(msg)
            if len(sync_state["log"]) > MAX_LOG_LINES:
                sync_state["log"] = sync_state["log"][-MAX_LOG_LINES:]
            sync_state["message"] = msg


def _save_pending_batch(batch_id, provider, request_metadata):
    """Persist batch info so polling can resume after app restart."""
    data = {
        "batch_id": batch_id,
        "provider": provider,
        "request_metadata": {
            k: {**v, "date": v["date"].isoformat()}
            for k, v in request_metadata.items()
        },
    }
    db.set_setting("pending_batch", json.dumps(data))


def _load_pending_batch():
    """Load pending batch info, or None."""
    raw = db.get_setting("pending_batch")
    if not raw:
        return None
    data = json.loads(raw)
    for v in data["request_metadata"].values():
        v["date"] = date.fromisoformat(v["date"])
    return data


def _clear_pending_batch():
    db.delete_setting("pending_batch")


def _process_batch_results(results, request_metadata):
    """Save parsed batch results to database. Returns daily summary count."""
    new_summaries = 0
    for custom_id, parsed in results.items():
        meta = request_metadata.get(custom_id)
        if not meta:
            continue
        if meta["type"] == "daily":
            db.save_daily_summary(
                summary_date=meta["date"],
                summary=parsed["summary"],
                tweet_count=meta["tweet_count"],
                key_themes=parsed["themes"],
            )
            new_summaries += 1
        elif meta["type"] == "folder":
            db.save_folder_summary(
                folder=meta["folder"],
                summary_date=meta["date"],
                summary=parsed["summary"],
                tweet_count=meta["tweet_count"],
                key_topics=parsed["themes"],
            )
    return new_summaries


def _poll_and_process_batch(batch_summarizer, batch_id, provider, request_metadata):
    """Poll a batch job until completion, then process results. Returns summary count.

    Raises RuntimeError on cancel or terminal failure (clears pending batch).
    Raises RuntimeError on timeout (does NOT clear pending batch so it can be resumed).
    """
    poll_interval = 30
    max_wait = 3600
    elapsed = 0

    if provider == "anthropic":
        while elapsed < max_wait:
            with _sync_lock:
                if sync_state["cancel_requested"]:
                    _clear_pending_batch()
                    raise RuntimeError("Cancelled by user")
            batch_obj = batch_summarizer.anthropic_client.messages.batches.retrieve(batch_id)
            status_str = batch_obj.processing_status
            counts = batch_obj.request_counts
            _update_sync(
                progress=f"{counts.succeeded}/{counts.succeeded + counts.processing + counts.errored}",
                message=f"Anthropic batch {status_str}: {counts.succeeded} succeeded, {counts.processing} processing",
            )
            if status_str == "ended":
                _update_sync(status="processing_results", message="Processing Anthropic batch results...")
                results = batch_summarizer._download_results_anthropic(batch_obj)
                new_summaries = _process_batch_results(results, request_metadata)
                _clear_pending_batch()
                return new_summaries
            if status_str in ("canceling", "canceled"):
                _clear_pending_batch()
                raise RuntimeError(f"Batch {status_str}")
            time.sleep(poll_interval)
            elapsed += poll_interval
        raise RuntimeError(f"Batch timed out after {max_wait}s")
    else:
        while elapsed < max_wait:
            with _sync_lock:
                if sync_state["cancel_requested"]:
                    _clear_pending_batch()
                    raise RuntimeError("Cancelled by user")
            batch = batch_summarizer.client.batches.retrieve(batch_id)
            status_str = batch.status
            completed = batch.request_counts.completed if batch.request_counts else 0
            total = batch.request_counts.total if batch.request_counts else 0
            _update_sync(progress=f"{completed}/{total}", message=f"Batch {status_str}: {completed}/{total} completed")
            if status_str == "completed":
                _update_sync(status="processing_results", message="Processing batch results...")
                results = batch_summarizer.download_results(batch)
                new_summaries = _process_batch_results(results, request_metadata)
                _clear_pending_batch()
                return new_summaries
            if status_str in ("failed", "expired", "cancelled"):
                _clear_pending_batch()
                raise RuntimeError(f"Batch {status_str}")
            time.sleep(poll_interval)
            elapsed += poll_interval
        raise RuntimeError(f"Batch timed out after {max_wait}s")


def _run_sync(do_scrape: bool, do_summarize: bool, headless: bool = True):
    """Background sync runner. Updates sync_state as it progresses."""
    from scraper import TwitterBookmarksScraper
    from sync import scrape_bookmarks

    # Set up log capture on the "sync" logger tree (scraper, summarizer, sync modules)
    handler = SyncLogHandler()
    handler.setFormatter(logging.Formatter('%(asctime)s - %(levelname)s - %(message)s'))
    sync_logger = logging.getLogger("sync")
    sync_logger.addHandler(handler)
    sync_logger.setLevel(logging.INFO)

    _update_sync(
        running=True,
        phase=None,
        status="idle",
        message="Starting sync...",
        progress=None,
        error=None,
        log=[],
        result=None,
        cancel_requested=False,
    )

    new_tweets = 0
    new_summaries = 0

    try:
        # --- Scrape phase ---
        if do_scrape:
            _update_sync(phase="scrape", status="scraping", message="Scraping bookmarks...")

            try:
                new_tweets = scrape_bookmarks(db, headless=headless)
                _update_sync(message=f"Scrape complete: {new_tweets} new tweets")
            except Exception as e:
                _update_sync(status="error", error=f"Scrape failed: {e}\n{traceback.format_exc()}", message=f"Scrape failed: {e}")
                return

            with _sync_lock:
                if sync_state["cancel_requested"]:
                    _update_sync(status="error", error="Cancelled by user", message="Cancelled by user")
                    return

        # --- Summarize phase ---
        if do_summarize:
            _update_sync(phase="summarize", status="submitting_batch", message="Preparing summarization...")

            try:
                summary_config = db.get_provider_config("summary")
                summary_provider = summary_config["provider"]
                batch_summarizer = BatchSummarizer(provider_config=summary_config)

                # Collect requests (same logic as sync.generate_summaries_batch)
                unsummarized_dates = db.get_unsummarized_dates()
                stale_dates = db.get_stale_summary_dates()
                today = date.today()
                recent_dates = [today - timedelta(days=i) for i in range(7)]
                dates_to_process = sorted(set(unsummarized_dates) | set(stale_dates) | set(recent_dates), reverse=True)

                request_items = []
                request_metadata = {}

                for target_date in dates_to_process:
                    tweets = db.get_tweets_by_date(target_date)
                    if not tweets:
                        continue
                    if not db.needs_resummarize(target_date):
                        continue

                    date_str = target_date.strftime("%B %d, %Y")
                    date_iso = target_date.isoformat()

                    daily_id = f"daily__{date_iso}"
                    request_items.append({
                        "custom_id": daily_id,
                        "tweets": tweets,
                        "context": f"These are tweets bookmarked on {date_str}.",
                    })
                    request_metadata[daily_id] = {
                        "type": "daily", "date": target_date,
                        "folder": None, "tweet_count": len(tweets),
                    }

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
                            "type": "folder", "date": target_date,
                            "folder": folder, "tweet_count": len(folder_tweets),
                        }

                if not request_items:
                    _update_sync(message="No dates need summarization")
                elif summary_provider == "ollama":
                    # Sequential fallback for Ollama
                    _update_sync(status="summarizing", message=f"Summarizing {len(request_items)} items sequentially...")

                    def progress_cb(done, total):
                        with _sync_lock:
                            if sync_state["cancel_requested"]:
                                raise RuntimeError("Cancelled by user")
                        _update_sync(progress=f"{done}/{total}", message=f"Summarizing {done}/{total}...")

                    results = batch_summarizer._run_sequential(request_items, progress_callback=progress_cb)

                    _update_sync(status="processing_results", message="Processing results...")
                    new_summaries = _process_batch_results(results, request_metadata)
                    _update_sync(message=f"Created {new_summaries} summaries")
                elif summary_provider == "anthropic":
                    # Anthropic batch path
                    _update_sync(message=f"Submitting Anthropic batch with {len(request_items)} requests...")
                    batch_id = batch_summarizer._submit_batch_anthropic(request_items)
                    _save_pending_batch(batch_id, "anthropic", request_metadata)
                    _update_sync(status="polling_batch", message=f"Polling Anthropic batch {batch_id}...")
                    new_summaries = _poll_and_process_batch(batch_summarizer, batch_id, "anthropic", request_metadata)
                    _update_sync(message=f"Created {new_summaries} summaries from Anthropic batch")
                else:
                    # OpenAI batch path (default)
                    _update_sync(message=f"Submitting batch with {len(request_items)} requests...")
                    batch_requests = batch_summarizer.build_batch_requests(request_items)
                    batch_id = batch_summarizer.submit_batch(batch_requests)
                    _save_pending_batch(batch_id, "openai", request_metadata)
                    _update_sync(status="polling_batch", message=f"Polling batch {batch_id}...")
                    new_summaries = _poll_and_process_batch(batch_summarizer, batch_id, "openai", request_metadata)
                    _update_sync(message=f"Created {new_summaries} summaries from batch")

            except Exception as e:
                _update_sync(status="error", error=f"Summarization failed: {e}\n{traceback.format_exc()}", message=f"Summarization failed: {e}")
                return

        # Done
        _update_sync(
            status="done",
            message="Sync completed successfully!",
            result={"new_tweets": new_tweets, "new_summaries": new_summaries},
        )

    except Exception as e:
        _update_sync(status="error", error=f"Unexpected error: {e}\n{traceback.format_exc()}", message=f"Unexpected error: {e}")

    finally:
        _update_sync(running=False)
        sync_logger.removeHandler(handler)


def _resume_batch(pending):
    """Resume polling a pending batch job after app restart or wake."""
    handler = SyncLogHandler()
    handler.setFormatter(logging.Formatter('%(asctime)s - %(levelname)s - %(message)s'))
    sync_logger = logging.getLogger("sync")
    sync_logger.addHandler(handler)
    sync_logger.setLevel(logging.INFO)

    batch_id = pending["batch_id"]
    _update_sync(
        running=True, phase="summarize", status="polling_batch",
        message=f"Resuming batch {batch_id}...",
        progress=None, error=None, log=[], result=None, cancel_requested=False,
    )

    try:
        provider = pending["provider"]
        request_metadata = pending["request_metadata"]

        # Use saved provider so the BatchSummarizer creates the correct client
        # even if the user changed their default provider since the batch was submitted
        summary_config = db.get_provider_config("summary")
        summary_config["provider"] = provider
        batch_summarizer = BatchSummarizer(provider_config=summary_config)

        new_summaries = _poll_and_process_batch(
            batch_summarizer, batch_id, provider, request_metadata
        )
        _update_sync(
            status="done",
            message=f"Batch complete: {new_summaries} summaries created",
            result={"new_tweets": 0, "new_summaries": new_summaries},
        )
    except Exception as e:
        is_timeout = "timed out" in str(e)
        if not is_timeout:
            _clear_pending_batch()
        _update_sync(
            status="error",
            error=f"Batch resume failed: {e}\n{traceback.format_exc()}",
            message=f"Batch resume failed: {e}",
        )
    finally:
        _update_sync(running=False)
        sync_logger.removeHandler(handler)


# ============ Page Routes ============

@app.route("/")
def index():
    """Home page — Chat interface."""
    return render_template("chat.html")


@app.route("/chat")
def chat_redirect():
    """Redirect /chat to / for backward compatibility."""
    return redirect("/")


@app.route("/dashboard")
def dashboard():
    """Dashboard with stats and sync controls."""
    tweet_count = db.get_tweet_count()
    folders = db.get_folders()
    summary_count = db.get_daily_summary_count()
    dates_count = len(db.get_dates_with_tweets())
    recent_summaries = db.get_daily_summaries(limit=5)
    recent_tweets = db.get_tweets(limit=10)

    browser_data_dir = os.getenv("BROWSER_DATA_DIR", "./browser_data")
    has_session = os.path.exists(os.path.join(browser_data_dir, "Default", "Cookies"))

    return render_template("dashboard.html",
                           tweet_count=tweet_count,
                           folders=folders,
                           summary_count=summary_count,
                           dates_count=dates_count,
                           recent_summaries=recent_summaries,
                           recent_tweets=recent_tweets,
                           has_session=has_session)


@app.route("/tweets")
def tweets():
    """Browse all tweets with filters."""
    folder = request.args.get("folder")
    date_str = request.args.get("date")
    page = _int_param("page", 1, min_val=1)
    per_page = 20

    target_date = None
    if date_str:
        try:
            target_date = datetime.strptime(date_str, "%Y-%m-%d").date()
        except (ValueError, TypeError):
            pass

    tweets = db.get_tweets(
        folder=folder,
        start_date=target_date,
        end_date=target_date,
        limit=per_page,
        offset=(page - 1) * per_page
    )

    folders = db.get_folders()
    dates = db.get_dates_with_tweets()

    return render_template("tweets.html",
                           tweets=tweets,
                           folders=folders,
                           dates=dates,
                           current_folder=folder,
                           current_date=date_str,
                           page=page)


@app.route("/summaries")
def summaries():
    """View daily and folder summaries."""
    folder = request.args.get("folder")

    daily_summaries = db.get_daily_summaries(limit=30)

    if folder:
        folder_summaries = db.get_folder_summaries(folder=folder, limit=30)
    else:
        folder_summaries = db.get_folder_summaries(limit=30)

    folders = db.get_folders()

    return render_template("summaries.html",
                           daily_summaries=daily_summaries,
                           folder_summaries=folder_summaries,
                           folders=folders,
                           current_folder=folder)




# ============ API Routes ============

@app.route("/api/tweets")
def api_tweets():
    """API endpoint for tweets."""
    folder = request.args.get("folder")
    date_str = request.args.get("date")
    limit = _int_param("limit", 50, min_val=1, max_val=500)
    offset = _int_param("offset", 0)

    target_date = None
    if date_str:
        try:
            target_date = datetime.strptime(date_str, "%Y-%m-%d").date()
        except (ValueError, TypeError):
            pass

    tweets = db.get_tweets(
        folder=folder,
        start_date=target_date,
        end_date=target_date,
        limit=limit,
        offset=offset
    )

    return jsonify({"tweets": tweets})


@app.route("/api/search")
def api_search():
    """API endpoint for search."""
    query = request.args.get("q", "")
    limit = _int_param("limit", 50, min_val=1, max_val=500)

    if not query:
        return jsonify({"error": "Query required"}), 400

    results = db.search_tweets(query, limit=limit)
    return jsonify({"results": results})


@app.route("/api/summaries/daily")
def api_daily_summaries():
    """API endpoint for daily summaries."""
    limit = _int_param("limit", 30, min_val=1, max_val=500)
    summaries = db.get_daily_summaries(limit=limit)
    return jsonify({"summaries": summaries})


@app.route("/api/summaries/folder")
def api_folder_summaries():
    """API endpoint for folder summaries."""
    folder = request.args.get("folder")
    limit = _int_param("limit", 30, min_val=1, max_val=500)
    summaries = db.get_folder_summaries(folder=folder, limit=limit)
    return jsonify({"summaries": summaries})


@app.route("/api/chat", methods=["POST"])
def api_chat():
    """Chat API endpoint."""
    data = request.json
    message = data.get("message", "")

    if not message:
        return jsonify({"error": "Message required"}), 400

    # Get or create session ID
    if "chat_session" not in session:
        import uuid
        session["chat_session"] = str(uuid.uuid4())

    session_id = session["chat_session"]
    assistant = get_chat_assistant(session_id)

    # Get context from recent tweets and summaries
    tweets_context = db.get_context_for_chat(limit=50)
    summaries = db.get_daily_summaries(limit=5)
    summaries_context = "\n\n".join([
        f"{s['summary_date']}: {s['summary']}" for s in summaries
    ])

    try:
        response = assistant.chat(message, tweets_context, summaries_context)
        return jsonify({"response": response})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/chat/reset", methods=["POST"])
def api_chat_reset():
    """Reset chat conversation."""
    if "chat_session" in session:
        session_id = session["chat_session"]
        if session_id in chat_assistants:
            chat_assistants[session_id].reset_conversation()

    return jsonify({"status": "ok"})


@app.route("/api/stats")
def api_stats():
    """Get database statistics."""
    return jsonify({
        "tweet_count": db.get_tweet_count(),
        "folder_count": len(db.get_folders()),
        "folders": db.get_folders(),
        "dates_count": len(db.get_dates_with_tweets()),
        "summary_count": db.get_daily_summary_count(),
    })


# ============ Settings API Routes ============

@app.route("/api/settings", methods=["GET"])
def api_settings_get():
    """Return all settings with API keys masked."""
    settings = db.get_all_settings()

    # Build response with defaults for unset keys
    defaults = {
        "summary_provider": "openai",
        "summary_model": "",
        "summary_api_key": "",
        "summary_api_base": "",
        "chat_provider": "openai",
        "chat_model": "",
        "chat_api_key": "",
        "chat_api_base": "",
    }

    result = {}
    for key, default in defaults.items():
        value = settings.get(key, default)
        # Mask API keys — show only last 4 chars
        if "api_key" in key and value and len(value) > 4:
            result[key] = "*" * (len(value) - 4) + value[-4:]
        else:
            result[key] = value

    return jsonify(result)


@app.route("/api/settings", methods=["POST"])
def api_settings_post():
    """Update settings. Empty values delete the setting (falls back to env var)."""
    data = request.json or {}

    allowed_keys = {
        "summary_provider", "summary_model", "summary_api_key", "summary_api_base",
        "chat_provider", "chat_model", "chat_api_key", "chat_api_base",
    }

    for key, value in data.items():
        if key not in allowed_keys:
            continue
        # Skip masked API key values (don't overwrite with the mask)
        if "api_key" in key and value and value.startswith("*"):
            continue
        if value:
            db.set_setting(key, value)
        else:
            db.delete_setting(key)

    # Clear chat assistants to force re-creation with new config
    chat_assistants.clear()

    return jsonify({"status": "ok"})


# ============ Sync API Routes ============

@app.route("/api/sync/start", methods=["POST"])
def api_sync_start():
    """Start a sync job in the background."""
    with _sync_lock:
        if sync_state["running"]:
            return jsonify({"error": "A sync job is already running"}), 409

    data = request.json or {}
    do_scrape = data.get("scrape", False)
    do_summarize = data.get("summarize", False)
    headless = data.get("headless", True)

    if not do_scrape and not do_summarize:
        return jsonify({"error": "Must specify at least one of: scrape, summarize"}), 400

    thread = threading.Thread(
        target=_run_sync,
        args=(do_scrape, do_summarize),
        kwargs={"headless": headless},
        daemon=True,
    )
    thread.start()

    return jsonify({"status": "started"})


@app.route("/api/sync/status")
def api_sync_status():
    """Return current sync state. Auto-resumes pending batch jobs."""
    with _sync_lock:
        is_running = sync_state["running"]

    if not is_running:
        pending = _load_pending_batch()
        if pending:
            should_resume = False
            with _sync_lock:
                if not sync_state["running"]:
                    sync_state["running"] = True
                    should_resume = True
            if should_resume:
                thread = threading.Thread(
                    target=_resume_batch, args=(pending,), daemon=True
                )
                thread.start()

    with _sync_lock:
        snapshot = {
            "running": sync_state["running"],
            "phase": sync_state["phase"],
            "status": sync_state["status"],
            "message": sync_state["message"],
            "progress": sync_state["progress"],
            "error": sync_state["error"],
            "log": sync_state["log"][-50:],
            "result": sync_state["result"],
        }
    return jsonify(snapshot)


@app.route("/api/sync/cancel", methods=["POST"])
def api_sync_cancel():
    """Request cancellation of the current sync job (best-effort)."""
    with _sync_lock:
        if not sync_state["running"]:
            return jsonify({"error": "No sync job is running"}), 400
        sync_state["cancel_requested"] = True
    return jsonify({"status": "cancel_requested"})


if __name__ == "__main__":
    port = int(os.getenv("FLASK_PORT", "5151"))
    is_packaged = getattr(sys, 'frozen', False)
    app.run(debug=not is_packaged, port=port)
