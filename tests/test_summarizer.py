"""Tests for src/summarizer.py — TweetSummarizer and ChatAssistant."""

from summarizer import TweetSummarizer, ChatAssistant


# ── parse_response ───────────────────────────────────────────


def test_parse_response_valid():
    text = "SUMMARY:\nSome text\n\nKEY THEMES:\n- Theme 1\n- Theme 2"
    result = TweetSummarizer.parse_response(text)
    assert result["summary"] == "Some text"
    assert result["themes"] == ["Theme 1", "Theme 2"]


def test_parse_response_no_themes_section():
    text = "SUMMARY:\nSome text"
    result = TweetSummarizer.parse_response(text)
    assert result["summary"] == "Some text"
    assert result["themes"] == []


def test_parse_response_empty_string():
    result = TweetSummarizer.parse_response("")
    assert result["summary"] == ""
    assert result["themes"] == []


def test_parse_response_no_markers():
    result = TweetSummarizer.parse_response("Just some random text without markers")
    assert result["summary"] == ""
    assert result["themes"] == []


def test_parse_response_multiline_summary():
    text = (
        "SUMMARY:\n"
        "First paragraph of the summary.\n"
        "\n"
        "Second paragraph with more detail.\n"
        "\n"
        "KEY THEMES:\n"
        "- Theme A\n"
        "- Theme B\n"
        "- Theme C"
    )
    result = TweetSummarizer.parse_response(text)
    assert "First paragraph" in result["summary"]
    assert "Second paragraph" in result["summary"]
    assert result["themes"] == ["Theme A", "Theme B", "Theme C"]


# ── build_request_body ───────────────────────────────────────


def test_build_request_body_structure():
    summarizer = TweetSummarizer(provider_config={
        "provider": "openai", "model": "gpt-4.1-nano",
        "api_key": "test", "api_base": "",
    })
    tweets = [{"author_username": "user1", "content": "Hello world"}]
    body = summarizer.build_request_body(tweets)
    assert "model" in body
    assert "max_tokens" in body
    assert "messages" in body
    assert body["model"] == "gpt-4.1-nano"


def test_build_request_body_truncates_content():
    summarizer = TweetSummarizer(provider_config={
        "provider": "openai", "model": "gpt-4.1-nano",
        "api_key": "test", "api_base": "",
    })
    long_content = "A" * 500
    tweets = [{"author_username": "user1", "content": long_content}]
    body = summarizer.build_request_body(tweets)
    prompt = body["messages"][0]["content"]
    # The content in the prompt should be truncated to 280 chars
    assert "A" * 281 not in prompt
    assert "A" * 280 in prompt


def test_build_request_body_includes_context():
    summarizer = TweetSummarizer(provider_config={
        "provider": "openai", "model": "gpt-4.1-nano",
        "api_key": "test", "api_base": "",
    })
    tweets = [{"author_username": "user1", "content": "Hello"}]
    body = summarizer.build_request_body(tweets, context="test context")
    prompt = body["messages"][0]["content"]
    assert "test context" in prompt


# ── ChatAssistant ────────────────────────────────────────────


def test_chat_assistant_loads_history_from_db(test_db):
    test_db.save_chat_message("sess1", "user", "Hello")
    test_db.save_chat_message("sess1", "assistant", "Hi there")

    assistant = ChatAssistant(
        provider_config={
            "provider": "openai", "model": "gpt-4.1-mini",
            "api_key": "test", "api_base": "",
        },
        db=test_db,
        session_id="sess1",
    )
    assert len(assistant.conversation_history) == 2
    assert assistant.conversation_history[0]["role"] == "user"
    assert assistant.conversation_history[1]["content"] == "Hi there"


def test_chat_assistant_reset_clears_db(test_db):
    test_db.save_chat_message("sess1", "user", "Hello")
    test_db.save_chat_message("sess1", "assistant", "Hi")

    assistant = ChatAssistant(
        provider_config={
            "provider": "openai", "model": "gpt-4.1-mini",
            "api_key": "test", "api_base": "",
        },
        db=test_db,
        session_id="sess1",
    )
    assistant.reset_conversation()
    assert assistant.conversation_history == []
    assert test_db.get_chat_history("sess1") == []
