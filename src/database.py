"""
SQLite database layer for storing tweets and summaries.
"""

import os
from datetime import datetime, date, timezone
from typing import Optional
from sqlalchemy import create_engine, Column, String, Text, DateTime, Date, JSON, ForeignKey, Index, inspect
from sqlalchemy.orm import declarative_base, sessionmaker, relationship
from sqlalchemy.pool import NullPool
from sqlalchemy.sql import func

Base = declarative_base()


def _utcnow():
    return datetime.now(timezone.utc)


class TweetModel(Base):
    """Stored tweet from bookmarks."""
    __tablename__ = "tweets"

    tweet_id = Column(String(50), primary_key=True)
    author_username = Column(String(100), nullable=False, index=True)
    author_display_name = Column(String(200))
    content = Column(Text, nullable=False)
    timestamp = Column(DateTime, index=True)
    folder = Column(String(200), nullable=False, index=True)
    url = Column(String(500))
    media_urls = Column(JSON, default=list)
    scraped_at = Column(DateTime, default=_utcnow)
    created_at = Column(DateTime, default=_utcnow)

    # For efficient date-based queries
    tweet_date = Column(Date, index=True)

    def to_dict(self):
        return {
            "tweet_id": self.tweet_id,
            "author_username": self.author_username,
            "author_display_name": self.author_display_name,
            "content": self.content,
            "timestamp": self.timestamp.isoformat() if self.timestamp else None,
            "folder": self.folder,
            "url": self.url,
            "media_urls": self.media_urls or [],
            "tweet_date": self.tweet_date.isoformat() if self.tweet_date else None,
        }


class DailySummary(Base):
    """Daily summary of tweets."""
    __tablename__ = "daily_summaries"

    id = Column(String(50), primary_key=True)  # Format: YYYY-MM-DD
    summary_date = Column(Date, unique=True, nullable=False, index=True)
    tweet_count = Column(String(10))
    summary = Column(Text)
    key_themes = Column(JSON, default=list)
    created_at = Column(DateTime, default=_utcnow)
    updated_at = Column(DateTime, default=_utcnow, onupdate=_utcnow)

    def to_dict(self):
        return {
            "id": self.id,
            "summary_date": self.summary_date.isoformat(),
            "tweet_count": self.tweet_count,
            "summary": self.summary,
            "key_themes": self.key_themes or [],
        }


class FolderSummary(Base):
    """Summary by bookmark folder/category."""
    __tablename__ = "folder_summaries"

    id = Column(String(100), primary_key=True)  # Format: folder_name_YYYY-MM-DD
    folder = Column(String(200), nullable=False, index=True)
    summary_date = Column(Date, nullable=False, index=True)
    tweet_count = Column(String(10))
    summary = Column(Text)
    key_topics = Column(JSON, default=list)
    created_at = Column(DateTime, default=_utcnow)
    updated_at = Column(DateTime, default=_utcnow, onupdate=_utcnow)

    def to_dict(self):
        return {
            "id": self.id,
            "folder": self.folder,
            "summary_date": self.summary_date.isoformat(),
            "tweet_count": self.tweet_count,
            "summary": self.summary,
            "key_topics": self.key_topics or [],
        }


class ChatMessage(Base):
    """Persisted chat message for conversation history."""
    __tablename__ = "chat_messages"

    id = Column(String(50), primary_key=True)
    session_id = Column(String(100), nullable=False, index=True)
    role = Column(String(20), nullable=False)  # "user", "assistant", "system"
    content = Column(Text, nullable=False)
    created_at = Column(DateTime, default=_utcnow)


class Setting(Base):
    """Key-value settings store."""
    __tablename__ = "settings"

    key = Column(String(100), primary_key=True)
    value = Column(Text, nullable=False)
    updated_at = Column(DateTime, default=_utcnow, onupdate=_utcnow)


class Database:
    """Database operations for tweets and summaries."""

    def __init__(self, db_path: str = "./data/bookmarks.db"):
        os.makedirs(os.path.dirname(db_path) if os.path.dirname(db_path) else ".", exist_ok=True)
        self.engine = create_engine(f"sqlite:///{db_path}", echo=False, poolclass=NullPool)
        # Only create tables that don't already exist
        existing = set(inspect(self.engine).get_table_names())
        tables_to_create = [
            t for t in Base.metadata.sorted_tables if t.name not in existing
        ]
        Base.metadata.create_all(self.engine, tables=tables_to_create)
        self.Session = sessionmaker(bind=self.engine)

    def get_session(self):
        return self.Session()

    # Tweet operations
    def get_all_tweet_ids(self) -> set:
        """Get all existing tweet IDs for deduplication."""
        with self.get_session() as session:
            result = session.query(TweetModel.tweet_id).all()
            return {r[0] for r in result}

    def add_tweets(self, tweets: list[dict]) -> int:
        """Add new tweets, skipping duplicates. Returns count of new tweets."""
        existing_ids = self.get_all_tweet_ids()
        new_count = 0

        with self.get_session() as session:
            for tweet_data in tweets:
                if tweet_data["tweet_id"] in existing_ids:
                    continue

                # Parse timestamp and extract date
                timestamp = None
                tweet_date = None
                if tweet_data.get("timestamp"):
                    try:
                        timestamp = datetime.fromisoformat(tweet_data["timestamp"].replace("Z", "+00:00"))
                        tweet_date = timestamp.date()
                    except (ValueError, TypeError):
                        pass

                tweet = TweetModel(
                    tweet_id=tweet_data["tweet_id"],
                    author_username=tweet_data["author_username"],
                    author_display_name=tweet_data["author_display_name"],
                    content=tweet_data["content"],
                    timestamp=timestamp,
                    tweet_date=tweet_date or date.today(),
                    folder=tweet_data["folder"],
                    url=tweet_data["url"],
                    media_urls=tweet_data.get("media_urls", []),
                    scraped_at=datetime.fromisoformat(tweet_data["scraped_at"]) if tweet_data.get("scraped_at") else _utcnow()
                )
                session.add(tweet)
                new_count += 1

            session.commit()

        return new_count

    def get_tweets(self, folder: str = None, start_date: date = None,
                   end_date: date = None, limit: int = 100, offset: int = 0) -> list[dict]:
        """Get tweets with optional filters."""
        with self.get_session() as session:
            query = session.query(TweetModel)

            if folder:
                query = query.filter(TweetModel.folder == folder)
            if start_date:
                query = query.filter(TweetModel.tweet_date >= start_date)
            if end_date:
                query = query.filter(TweetModel.tweet_date <= end_date)

            query = query.order_by(TweetModel.timestamp.desc())
            query = query.offset(offset).limit(limit)

            return [t.to_dict() for t in query.all()]

    def get_tweets_by_date(self, target_date: date) -> list[dict]:
        """Get all tweets for a specific date."""
        with self.get_session() as session:
            tweets = session.query(TweetModel).filter(
                TweetModel.tweet_date == target_date
            ).order_by(TweetModel.timestamp.desc()).all()
            return [t.to_dict() for t in tweets]

    def get_tweets_by_folder_and_date(self, folder: str, target_date: date) -> list[dict]:
        """Get tweets for a specific folder and date."""
        with self.get_session() as session:
            tweets = session.query(TweetModel).filter(
                TweetModel.folder == folder,
                TweetModel.tweet_date == target_date
            ).order_by(TweetModel.timestamp.desc()).all()
            return [t.to_dict() for t in tweets]

    def get_folders(self) -> list[str]:
        """Get list of all folders."""
        with self.get_session() as session:
            result = session.query(TweetModel.folder).distinct().all()
            return [r[0] for r in result]

    def get_dates_with_tweets(self) -> list[date]:
        """Get all dates that have tweets."""
        with self.get_session() as session:
            result = session.query(TweetModel.tweet_date).distinct().order_by(
                TweetModel.tweet_date.desc()
            ).all()
            return [r[0] for r in result if r[0]]

    def search_tweets(self, query: str, limit: int = 50) -> list[dict]:
        """Full-text search in tweet content."""
        # Escape LIKE wildcards so % and _ are treated as literal characters
        escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        with self.get_session() as session:
            tweets = session.query(TweetModel).filter(
                TweetModel.content.ilike(f"%{escaped}%", escape="\\")
            ).order_by(TweetModel.timestamp.desc()).limit(limit).all()
            return [t.to_dict() for t in tweets]

    def get_tweet_count(self) -> int:
        """Get total tweet count."""
        with self.get_session() as session:
            return session.query(TweetModel).count()

    def get_tweet_by_id(self, tweet_id: str) -> Optional[dict]:
        """Get a single tweet by ID."""
        with self.get_session() as session:
            tweet = session.query(TweetModel).filter(TweetModel.tweet_id == tweet_id).first()
            return tweet.to_dict() if tweet else None

    # Summary operations
    def save_daily_summary(self, summary_date: date, summary: str,
                           tweet_count: int, key_themes: list[str]):
        """Save or update daily summary."""
        with self.get_session() as session:
            summary_id = summary_date.isoformat()
            existing = session.query(DailySummary).filter(DailySummary.id == summary_id).first()

            if existing:
                existing.summary = summary
                existing.tweet_count = str(tweet_count)
                existing.key_themes = key_themes
                existing.updated_at = _utcnow()
            else:
                new_summary = DailySummary(
                    id=summary_id,
                    summary_date=summary_date,
                    summary=summary,
                    tweet_count=str(tweet_count),
                    key_themes=key_themes
                )
                session.add(new_summary)

            session.commit()

    def save_folder_summary(self, folder: str, summary_date: date,
                            summary: str, tweet_count: int, key_topics: list[str]):
        """Save or update folder summary."""
        with self.get_session() as session:
            summary_id = f"{folder}_{summary_date.isoformat()}"
            existing = session.query(FolderSummary).filter(FolderSummary.id == summary_id).first()

            if existing:
                existing.summary = summary
                existing.tweet_count = str(tweet_count)
                existing.key_topics = key_topics
                existing.updated_at = _utcnow()
            else:
                new_summary = FolderSummary(
                    id=summary_id,
                    folder=folder,
                    summary_date=summary_date,
                    summary=summary,
                    tweet_count=str(tweet_count),
                    key_topics=key_topics
                )
                session.add(new_summary)

            session.commit()

    def get_daily_summary_count(self) -> int:
        """Get total daily summary count."""
        with self.get_session() as session:
            return session.query(DailySummary).count()

    def get_daily_summaries(self, limit: int = 30) -> list[dict]:
        """Get recent daily summaries."""
        with self.get_session() as session:
            summaries = session.query(DailySummary).order_by(
                DailySummary.summary_date.desc()
            ).limit(limit).all()
            return [s.to_dict() for s in summaries]

    def get_daily_summary(self, target_date: date) -> Optional[dict]:
        """Get summary for a specific date."""
        with self.get_session() as session:
            summary = session.query(DailySummary).filter(
                DailySummary.summary_date == target_date
            ).first()
            return summary.to_dict() if summary else None

    def get_folder_summaries(self, folder: str = None, limit: int = 30) -> list[dict]:
        """Get folder summaries, optionally filtered by folder."""
        with self.get_session() as session:
            query = session.query(FolderSummary)
            if folder:
                query = query.filter(FolderSummary.folder == folder)
            summaries = query.order_by(FolderSummary.summary_date.desc()).limit(limit).all()
            return [s.to_dict() for s in summaries]

    def needs_resummarize(self, target_date: date) -> bool:
        """Check if a date needs (re-)summarization.

        Returns True if:
        - No DailySummary exists for that date
        - Any tweet's scraped_at is newer than the summary's updated_at
        """
        with self.get_session() as session:
            summary = session.query(DailySummary).filter(
                DailySummary.summary_date == target_date
            ).first()

            if not summary:
                return True

            # Check if any tweet was scraped after the summary was last updated
            newer_tweet = session.query(TweetModel).filter(
                TweetModel.tweet_date == target_date,
                TweetModel.scraped_at > summary.updated_at
            ).first()

            return newer_tweet is not None

    def get_unsummarized_dates(self) -> list[date]:
        """Get dates that have tweets but no summary."""
        with self.get_session() as session:
            tweet_dates = set(r[0] for r in session.query(TweetModel.tweet_date).distinct().all() if r[0])
            summary_dates = set(r[0] for r in session.query(DailySummary.summary_date).all())
            return sorted(tweet_dates - summary_dates, reverse=True)

    def get_stale_summary_dates(self) -> list[date]:
        """Get dates that have a summary but also have tweets scraped after it."""
        with self.get_session() as session:
            from sqlalchemy import func as sa_func
            rows = (
                session.query(DailySummary.summary_date)
                .join(TweetModel, TweetModel.tweet_date == DailySummary.summary_date)
                .group_by(DailySummary.summary_date, DailySummary.updated_at)
                .having(sa_func.max(TweetModel.scraped_at) > DailySummary.updated_at)
                .all()
            )
            return sorted({r[0] for r in rows}, reverse=True)

    def get_context_for_chat(self, limit: int = 50) -> str:
        """Get recent tweets as context for chat."""
        tweets = self.get_tweets(limit=limit)
        context_parts = []
        for t in tweets:
            context_parts.append(f"@{t['author_username']} ({t['folder']}): {t['content']}")
        return "\n\n".join(context_parts)

    # Settings operations
    def get_setting(self, key: str, default: str = None) -> Optional[str]:
        """Get a setting value by key."""
        with self.get_session() as session:
            setting = session.query(Setting).filter(Setting.key == key).first()
            return setting.value if setting else default

    def set_setting(self, key: str, value: str) -> None:
        """Set a setting value (upsert)."""
        with self.get_session() as session:
            existing = session.query(Setting).filter(Setting.key == key).first()
            if existing:
                existing.value = value
                existing.updated_at = _utcnow()
            else:
                session.add(Setting(key=key, value=value))
            session.commit()

    def delete_setting(self, key: str) -> None:
        """Delete a setting by key."""
        with self.get_session() as session:
            session.query(Setting).filter(Setting.key == key).delete()
            session.commit()

    def get_all_settings(self) -> dict:
        """Get all settings as a dict."""
        with self.get_session() as session:
            settings = session.query(Setting).all()
            return {s.key: s.value for s in settings}

    # Chat message operations
    def save_chat_message(self, session_id: str, role: str, content: str) -> None:
        """Persist a chat message."""
        import uuid
        with self.get_session() as session:
            msg = ChatMessage(
                id=str(uuid.uuid4()),
                session_id=session_id,
                role=role,
                content=content,
            )
            session.add(msg)
            session.commit()

    def get_chat_history(self, session_id: str, limit: int = 20) -> list[dict]:
        """Return messages for a session in chronological order."""
        with self.get_session() as session:
            msgs = (
                session.query(ChatMessage)
                .filter(ChatMessage.session_id == session_id)
                .order_by(ChatMessage.created_at.asc())
                .limit(limit)
                .all()
            )
            return [{"role": m.role, "content": m.content} for m in msgs]

    def get_chat_sessions(self, limit: int = 20) -> list[dict]:
        """Return distinct session IDs with latest message timestamp."""
        with self.get_session() as session:
            rows = (
                session.query(
                    ChatMessage.session_id,
                    func.max(ChatMessage.created_at).label("last_message"),
                )
                .group_by(ChatMessage.session_id)
                .order_by(func.max(ChatMessage.created_at).desc())
                .limit(limit)
                .all()
            )
            return [
                {"session_id": r.session_id, "last_message": r.last_message.isoformat() if r.last_message else None}
                for r in rows
            ]

    def delete_chat_session(self, session_id: str) -> None:
        """Delete all messages for a chat session."""
        with self.get_session() as session:
            session.query(ChatMessage).filter(ChatMessage.session_id == session_id).delete()
            session.commit()

    def get_provider_config(self, purpose: str) -> dict:
        """Resolve provider config for a given purpose ('summary' or 'chat').

        Fallback chain: DB setting -> env var -> hardcoded default.
        """
        provider = self.get_setting(f"{purpose}_provider") or "openai"

        # Per-provider defaults
        defaults = {
            "openai": {
                "summary": {"model": os.getenv("SUMMARIZER_MODEL", "gpt-4.1-nano"), "api_key": os.getenv("OPENAI_API_KEY", ""), "api_base": ""},
                "chat": {"model": "gpt-4.1-mini", "api_key": os.getenv("OPENAI_API_KEY", ""), "api_base": ""},
            },
            "anthropic": {
                "summary": {"model": "claude-haiku-3-5-20241022", "api_key": os.getenv("ANTHROPIC_API_KEY", ""), "api_base": ""},
                "chat": {"model": "claude-sonnet-4-20250514", "api_key": os.getenv("ANTHROPIC_API_KEY", ""), "api_base": ""},
            },
            "ollama": {
                "summary": {"model": "llama3", "api_key": "ollama", "api_base": os.getenv("OLLAMA_BASE_URL", "http://localhost:11434/v1")},
                "chat": {"model": "llama3", "api_key": "ollama", "api_base": os.getenv("OLLAMA_BASE_URL", "http://localhost:11434/v1")},
            },
        }

        provider_defaults = defaults.get(provider, defaults["openai"]).get(purpose, defaults["openai"]["summary"])

        return {
            "provider": provider,
            "model": self.get_setting(f"{purpose}_model") or provider_defaults["model"],
            "api_key": self.get_setting(f"{purpose}_api_key") or provider_defaults["api_key"],
            "api_base": self.get_setting(f"{purpose}_api_base") or provider_defaults["api_base"],
        }
