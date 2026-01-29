"""
AI-powered summarization of tweets using OpenAI API.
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


class TweetSummarizer:
    """Summarizes tweets using OpenAI API."""

    def __init__(self, api_key: str = None, model: str = None):
        self.client = OpenAI(api_key=api_key or os.getenv("OPENAI_API_KEY"))
        self.model = model or os.getenv("SUMMARIZER_MODEL", "gpt-4.1-nano")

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
        response = self.client.chat.completions.create(**body)
        response_text = response.choices[0].message.content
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
    """Submits summarization requests via the OpenAI Batch API for 50% cost savings."""

    def __init__(self, api_key: str = None, model: str = None):
        self.client = OpenAI(api_key=api_key or os.getenv("OPENAI_API_KEY"))
        self.summarizer = TweetSummarizer(api_key=api_key, model=model)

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

    def submit_batch(self, requests: list[dict]) -> str:
        """
        Write requests to a temp .jsonl file, upload it, and create a batch.
        Returns the batch ID.
        """
        # Write .jsonl to a temp file
        with tempfile.NamedTemporaryFile(mode="w", suffix=".jsonl", delete=False) as f:
            for req in requests:
                f.write(json.dumps(req) + "\n")
            jsonl_path = f.name

        try:
            # Upload the file
            with open(jsonl_path, "rb") as f:
                uploaded = self.client.files.create(file=f, purpose="batch")
            logger.info(f"Uploaded batch file: {uploaded.id} ({len(requests)} requests)")

            # Create the batch
            batch = self.client.batches.create(
                input_file_id=uploaded.id,
                endpoint="/v1/chat/completions",
                completion_window="24h",
            )
            logger.info(f"Created batch: {batch.id}")
            return batch.id
        finally:
            os.unlink(jsonl_path)

    def poll_batch(self, batch_id: str, poll_interval: int = 30, max_wait: int = 3600):
        """
        Poll until the batch completes, fails, or expires.
        Returns the completed batch object.
        Raises RuntimeError on failure/expiry, TimeoutError if max_wait exceeded.
        """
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

    def download_results(self, batch) -> dict:
        """
        Download and parse batch output.
        Returns {custom_id: {"summary": ..., "themes": [...]}} dict.
        """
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


class ChatAssistant:
    """Chat interface for querying tweets and brainstorming."""

    def __init__(self, api_key: str = None):
        self.client = OpenAI(api_key=api_key or os.getenv("OPENAI_API_KEY"))
        self.conversation_history = []

    def reset_conversation(self):
        """Clear conversation history."""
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

        messages = [{"role": "system", "content": system_prompt}] + self.conversation_history

        response = self.client.chat.completions.create(
            model="gpt-4.1-mini",
            max_tokens=2000,
            messages=messages
        )

        assistant_message = response.choices[0].message.content

        self.conversation_history.append({
            "role": "assistant",
            "content": assistant_message
        })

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
