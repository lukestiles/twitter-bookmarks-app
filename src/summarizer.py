"""
AI-powered summarization of tweets.
Supports OpenAI, Anthropic, and Ollama providers.
Generates daily summaries and folder/category summaries.
Supports both synchronous and batch API flows.
"""

import json
import os
import logging
import tempfile
import time
from datetime import date
from openai import OpenAI

logger = logging.getLogger(__name__)


def _make_openai_client(config: dict) -> OpenAI:
    """Create OpenAI client (works for both OpenAI and Ollama)."""
    kwargs = {"api_key": config.get("api_key") or os.getenv("OPENAI_API_KEY")}
    if config.get("api_base"):
        kwargs["base_url"] = config["api_base"]
    return OpenAI(**kwargs)


def _make_anthropic_client(config: dict):
    """Create Anthropic client."""
    import anthropic
    return anthropic.Anthropic(api_key=config.get("api_key") or os.getenv("ANTHROPIC_API_KEY"))


def create_completion(config: dict, messages: list[dict], max_tokens: int = 1000) -> str:
    """Unified completion dispatcher. Messages use OpenAI format internally."""
    provider = config.get("provider", "openai")

    if provider in ("openai", "ollama"):
        client = _make_openai_client(config)
        response = client.chat.completions.create(
            model=config["model"], max_tokens=max_tokens, messages=messages
        )
        return response.choices[0].message.content
    elif provider == "anthropic":
        client = _make_anthropic_client(config)
        system_text, user_messages = "", []
        for msg in messages:
            if msg["role"] == "system":
                system_text += msg["content"] + "\n"
            else:
                user_messages.append(msg)
        kwargs = {"model": config["model"], "max_tokens": max_tokens, "messages": user_messages}
        if system_text.strip():
            kwargs["system"] = system_text.strip()
        response = client.messages.create(**kwargs)
        return response.content[0].text
    else:
        raise ValueError(f"Unknown provider: {provider}")


class TweetSummarizer:
    """Summarizes tweets using configurable AI provider."""

    def __init__(self, api_key: str = None, model: str = None, provider_config: dict = None):
        if provider_config:
            self.config = provider_config
        else:
            # Legacy fallback
            self.config = {
                "provider": "openai",
                "model": model or os.getenv("SUMMARIZER_MODEL", "gpt-4.1-nano"),
                "api_key": api_key or os.getenv("OPENAI_API_KEY", ""),
                "api_base": "",
            }
        self.model = self.config["model"]

    def build_request_body(self, tweets: list[dict], context: str = "") -> dict:
        """Build the API request body without calling the API."""
        tweet_texts = []
        for t in tweets:
            content = t['content'][:280]
            tweet_texts.append(f"@{t['author_username']}: {content}")

        tweets_content = "\n\n".join(tweet_texts)

        prompt = f"""Analyze and summarize the following bookmarked tweets.
{context}

TWEETS:
{tweets_content}

Please provide:
1. A concise summary (2-3 paragraphs) of the main themes, ideas, and insights from these tweets
2. A list of 3-5 key themes or topics covered

Format your response as:
SUMMARY:
[Your summary here]

KEY THEMES:
- [Theme 1]
- [Theme 2]
- [Theme 3]
"""

        return {
            "model": self.model,
            "max_tokens": 1000,
            "messages": [{"role": "user", "content": prompt}],
        }

    @staticmethod
    def parse_response(response_text: str) -> dict:
        """Parse the SUMMARY/KEY THEMES formatted response text."""
        summary = ""
        themes = []

        if "SUMMARY:" in response_text:
            parts = response_text.split("KEY THEMES:")
            summary = parts[0].replace("SUMMARY:", "").strip()
            if len(parts) > 1:
                themes_text = parts[1].strip()
                themes = [line.strip().lstrip("- ").strip()
                          for line in themes_text.split("\n")
                          if line.strip() and line.strip() != "-"]

        return {"summary": summary, "themes": themes}

    def summarize_tweets(self, tweets: list[dict], context: str = "") -> dict:
        """
        Summarize a list of tweets.
        Returns summary text and key themes.
        """
        if not tweets:
            return {"summary": "No tweets to summarize.", "themes": []}

        body = self.build_request_body(tweets, context)
        response_text = create_completion(self.config, body["messages"], body["max_tokens"])
        return self.parse_response(response_text)

    def summarize_day(self, tweets: list[dict], target_date: date) -> dict:
        """Summarize all tweets from a specific day."""
        date_str = target_date.strftime("%B %d, %Y")
        context = f"These are tweets bookmarked on {date_str}."
        return self.summarize_tweets(tweets, context)

    def summarize_folder(self, tweets: list[dict], folder_name: str, target_date: date) -> dict:
        """Summarize tweets from a specific folder on a given day."""
        date_str = target_date.strftime("%B %d, %Y")
        context = f"These are tweets from the '{folder_name}' folder, bookmarked on {date_str}."
        return self.summarize_tweets(tweets, context)


class BatchSummarizer:
    """Submits summarization requests via batch APIs (OpenAI/Anthropic) or sequential fallback (Ollama)."""

    def __init__(self, api_key: str = None, model: str = None, provider_config: dict = None):
        if provider_config:
            self.config = provider_config
        else:
            self.config = {
                "provider": "openai",
                "model": model or os.getenv("SUMMARIZER_MODEL", "gpt-4.1-nano"),
                "api_key": api_key or os.getenv("OPENAI_API_KEY", ""),
                "api_base": "",
            }
        self.provider = self.config["provider"]
        self.summarizer = TweetSummarizer(provider_config=self.config)

        # Create provider-specific clients
        if self.provider in ("openai", "ollama"):
            self.client = _make_openai_client(self.config)
        elif self.provider == "anthropic":
            self.anthropic_client = _make_anthropic_client(self.config)

    def build_batch_requests(self, request_items: list[dict]) -> list[dict]:
        """
        Build .jsonl-ready batch request dicts.

        Each item in request_items should have:
            - custom_id: str (e.g. "daily__2025-01-28" or "folder__Tech__2025-01-28")
            - tweets: list[dict]
            - context: str
        """
        requests = []
        for item in request_items:
            body = self.summarizer.build_request_body(item["tweets"], item["context"])
            requests.append({
                "custom_id": item["custom_id"],
                "method": "POST",
                "url": "/v1/chat/completions",
                "body": body,
            })
        return requests

    # --- OpenAI batch methods ---

    def _submit_batch_openai(self, requests: list[dict]) -> str:
        """Write requests to a temp .jsonl file, upload it, and create an OpenAI batch."""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".jsonl", delete=False) as f:
            for req in requests:
                f.write(json.dumps(req) + "\n")
            jsonl_path = f.name

        try:
            with open(jsonl_path, "rb") as f:
                uploaded = self.client.files.create(file=f, purpose="batch")
            logger.info(f"Uploaded batch file: {uploaded.id} ({len(requests)} requests)")

            batch = self.client.batches.create(
                input_file_id=uploaded.id,
                endpoint="/v1/chat/completions",
                completion_window="24h",
            )
            logger.info(f"Created batch: {batch.id}")
            return batch.id
        finally:
            os.unlink(jsonl_path)

    def _poll_batch_openai(self, batch_id: str, poll_interval: int = 30, max_wait: int = 3600):
        """Poll until the OpenAI batch completes."""
        elapsed = 0
        while elapsed < max_wait:
            batch = self.client.batches.retrieve(batch_id)
            status = batch.status
            completed = batch.request_counts.completed if batch.request_counts else 0
            total = batch.request_counts.total if batch.request_counts else 0
            logger.info(f"Batch {batch_id}: {status} ({completed}/{total} completed)")

            if status == "completed":
                return batch
            if status in ("failed", "expired", "cancelled"):
                raise RuntimeError(f"Batch {batch_id} {status}: {batch}")

            time.sleep(poll_interval)
            elapsed += poll_interval

        raise TimeoutError(f"Batch {batch_id} did not complete within {max_wait}s")

    def _download_results_openai(self, batch) -> dict:
        """Download and parse OpenAI batch output."""
        if not batch.output_file_id:
            raise RuntimeError(f"Batch {batch.id} has no output file")

        content = self.client.files.content(batch.output_file_id)
        results = {}

        for line in content.text.strip().split("\n"):
            if not line.strip():
                continue
            entry = json.loads(line)
            custom_id = entry["custom_id"]

            if entry.get("error"):
                logger.error(f"Batch request {custom_id} failed: {entry['error']}")
                continue

            try:
                response_body = entry["response"]["body"]
                response_text = response_body["choices"][0]["message"]["content"]
                results[custom_id] = TweetSummarizer.parse_response(response_text)
            except (KeyError, IndexError) as e:
                logger.error(f"Failed to parse batch result for {custom_id}: {e}")

        return results

    # --- Anthropic batch methods ---

    def _submit_batch_anthropic(self, request_items: list[dict]) -> str:
        """Submit a batch via the Anthropic messages.batches API."""
        import anthropic
        requests = []
        for item in request_items:
            body = self.summarizer.build_request_body(item["tweets"], item["context"])
            messages = body["messages"]
            # Anthropic doesn't use system in messages array
            system_text, user_messages = "", []
            for msg in messages:
                if msg["role"] == "system":
                    system_text += msg["content"] + "\n"
                else:
                    user_messages.append(msg)
            params = {
                "model": self.config["model"],
                "max_tokens": body["max_tokens"],
                "messages": user_messages,
            }
            if system_text.strip():
                params["system"] = system_text.strip()
            requests.append(anthropic.types.batch_create_params.Request(
                custom_id=item["custom_id"],
                params=params,
            ))

        batch = self.anthropic_client.messages.batches.create(requests=requests)
        logger.info(f"Created Anthropic batch: {batch.id} ({len(requests)} requests)")
        return batch.id

    def _poll_batch_anthropic(self, batch_id: str, poll_interval: int = 30, max_wait: int = 3600):
        """Poll until the Anthropic batch completes."""
        elapsed = 0
        while elapsed < max_wait:
            batch = self.anthropic_client.messages.batches.retrieve(batch_id)
            status = batch.processing_status
            counts = batch.request_counts
            logger.info(f"Anthropic batch {batch_id}: {status} "
                        f"(succeeded={counts.succeeded}, errored={counts.errored}, "
                        f"processing={counts.processing})")

            if status == "ended":
                return batch
            if status in ("canceling", "canceled"):
                raise RuntimeError(f"Anthropic batch {batch_id} {status}")

            time.sleep(poll_interval)
            elapsed += poll_interval

        raise TimeoutError(f"Anthropic batch {batch_id} did not complete within {max_wait}s")

    def _download_results_anthropic(self, batch) -> dict:
        """Download and parse Anthropic batch results."""
        results = {}
        for result in self.anthropic_client.messages.batches.results(batch.id):
            custom_id = result.custom_id
            if result.result.type == "succeeded":
                response_text = result.result.message.content[0].text
                results[custom_id] = TweetSummarizer.parse_response(response_text)
            else:
                logger.error(f"Anthropic batch request {custom_id} failed: {result.result.type}")
        return results

    # --- Ollama sequential fallback ---

    def _run_sequential(self, request_items: list[dict], progress_callback=None) -> dict:
        """Run requests sequentially via create_completion (for Ollama or fallback)."""
        results = {}
        for i, item in enumerate(request_items):
            custom_id = item["custom_id"]
            try:
                body = self.summarizer.build_request_body(item["tweets"], item["context"])
                response_text = create_completion(self.config, body["messages"], body["max_tokens"])
                results[custom_id] = TweetSummarizer.parse_response(response_text)
                logger.info(f"Sequential {i+1}/{len(request_items)}: {custom_id} done")
                if progress_callback:
                    progress_callback(i + 1, len(request_items))
            except Exception as e:
                logger.error(f"Sequential request {custom_id} failed: {e}")
        return results

    # --- Unified public methods ---

    def submit_batch(self, requests_or_items, is_items=False) -> str:
        """Submit a batch. For OpenAI pass built requests, for Anthropic pass request_items."""
        if self.provider == "openai":
            return self._submit_batch_openai(requests_or_items)
        elif self.provider == "anthropic":
            return self._submit_batch_anthropic(requests_or_items)
        else:
            raise RuntimeError(f"Batch API not supported for provider: {self.provider}")

    def poll_batch(self, batch_id: str, poll_interval: int = 30, max_wait: int = 3600):
        """Poll a batch until completion."""
        if self.provider == "openai":
            return self._poll_batch_openai(batch_id, poll_interval, max_wait)
        elif self.provider == "anthropic":
            return self._poll_batch_anthropic(batch_id, poll_interval, max_wait)
        else:
            raise RuntimeError(f"Batch API not supported for provider: {self.provider}")

    def download_results(self, batch) -> dict:
        """Download batch results."""
        if self.provider == "openai":
            return self._download_results_openai(batch)
        elif self.provider == "anthropic":
            return self._download_results_anthropic(batch)
        else:
            raise RuntimeError(f"Batch API not supported for provider: {self.provider}")

    def run_batch(self, request_items: list[dict], poll_interval: int = 30,
                  max_wait: int = 3600, progress_callback=None) -> dict:
        """Unified batch execution: batch API for OpenAI/Anthropic, sequential for Ollama."""
        if self.provider == "ollama":
            return self._run_sequential(request_items, progress_callback)
        elif self.provider == "openai":
            batch_requests = self.build_batch_requests(request_items)
            batch_id = self._submit_batch_openai(batch_requests)
            batch = self._poll_batch_openai(batch_id, poll_interval, max_wait)
            return self._download_results_openai(batch)
        elif self.provider == "anthropic":
            batch_id = self._submit_batch_anthropic(request_items)
            batch = self._poll_batch_anthropic(batch_id, poll_interval, max_wait)
            return self._download_results_anthropic(batch)
        else:
            raise ValueError(f"Unknown provider: {self.provider}")


class ChatAssistant:
    """Chat interface for querying tweets and brainstorming."""

    def __init__(self, api_key: str = None, provider_config: dict = None,
                 db=None, session_id: str = None):
        if provider_config:
            self.config = provider_config
        else:
            self.config = {
                "provider": "openai",
                "model": "gpt-4.1-mini",
                "api_key": api_key or os.getenv("OPENAI_API_KEY", ""),
                "api_base": "",
            }
        self.db = db
        self.session_id = session_id
        self.conversation_history = []

        # Load existing history from DB if available
        if self.db and self.session_id:
            self.conversation_history = self.db.get_chat_history(self.session_id, limit=20)

    def reset_conversation(self):
        """Clear conversation history."""
        if self.db and self.session_id:
            self.db.delete_chat_session(self.session_id)
        self.conversation_history = []

    def chat(self, user_message: str, tweets_context: str,
             summaries_context: str = "") -> str:
        """
        Chat with the assistant about bookmarked tweets.
        Supports querying, analysis, and brainstorming.
        """
        system_prompt = f"""You are a helpful assistant that helps users explore and analyze their bookmarked tweets.
You can help with:
- Answering questions about the content of their bookmarks
- Finding tweets on specific topics
- Brainstorming new tweet ideas based on themes in their bookmarks
- Suggesting story angles or content ideas inspired by their bookmarks
- Analyzing patterns and themes across their saved content

RECENT BOOKMARKED TWEETS:
{tweets_context}

{f"RECENT SUMMARIES:{chr(10)}{summaries_context}" if summaries_context else ""}

Be helpful, creative, and insightful. When brainstorming, build on the themes and ideas present in their bookmarks."""

        self.conversation_history.append({
            "role": "user",
            "content": user_message
        })

        # Persist user message
        if self.db and self.session_id:
            self.db.save_chat_message(self.session_id, "user", user_message)

        messages = [{"role": "system", "content": system_prompt}] + self.conversation_history

        assistant_message = create_completion(self.config, messages, max_tokens=2000)

        self.conversation_history.append({
            "role": "assistant",
            "content": assistant_message
        })

        # Persist assistant message
        if self.db and self.session_id:
            self.db.save_chat_message(self.session_id, "assistant", assistant_message)

        # Keep conversation history manageable
        if len(self.conversation_history) > 20:
            self.conversation_history = self.conversation_history[-20:]

        return assistant_message


if __name__ == "__main__":
    # Test summarizer
    from dotenv import load_dotenv
    load_dotenv()

    summarizer = TweetSummarizer()

    test_tweets = [
        {"author_username": "test1", "content": "AI is transforming how we work"},
        {"author_username": "test2", "content": "New research shows productivity gains from LLMs"},
    ]

    result = summarizer.summarize_tweets(test_tweets)
    print("Summary:", result["summary"])
    print("Themes:", result["themes"])
