"""Unit tests for configuration, structured logging, and secret redaction."""

from __future__ import annotations

import json
import logging

import pytest

from difflore.core.config import Settings
from difflore.core.logging import JsonFormatter, redact_secrets, request_id_var

pytestmark = pytest.mark.unit


def test_settings_defaults_and_secret_masking(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LLM_PROVIDER", raising=False)
    monkeypatch.delenv("EMBEDDING_PROVIDER", raising=False)
    settings = Settings(
        _env_file=None,
        github_token="ghp_1234567890abcdefghijklmnop",
        discord_bot_token="discord-secret-token-value",
    )
    assert settings.llm_provider == "ollama"
    assert settings.embedding_provider == "hash"
    assert settings.openai_base_url == "https://api.openai.com/v1"
    assert settings.openai_model == "gpt-4o-mini"
    assert "ghp_1234567890" not in repr(settings.github_token)
    assert "discord-secret-token-value" not in repr(settings.discord_bot_token)


def test_settings_empty_string_secrets_normalize_to_none() -> None:
    settings = Settings(
        openai_api_key="",
        anthropic_api_key="   ",
        groq_api_key="",
        gemini_api_key="  ",
        discord_bot_token="",
        discord_application_id="",
        github_token="",
        github_webhook_secret="",
    )
    assert settings.openai_api_key is None
    assert settings.anthropic_api_key is None
    assert settings.groq_api_key is None
    assert settings.gemini_api_key is None
    assert settings.discord_bot_token is None
    assert settings.discord_application_id is None
    assert settings.github_token is None
    assert settings.github_webhook_secret is None


def test_redact_secrets_masks_tokens_and_dsn_passwords() -> None:
    raw = (
        "token=ghp_1234567890abcdefghijklmnop "
        "pat=github_pat_1234567890abcdefghij "
        "openai=sk-1234567890abcdefghijklmnop "
        "groq=gsk_1234567890abcdefghijklmnop "
        "gemini=AIzaSyDummySecretValue1234567890 "
        "gemini_aq=AQ.Ab8RN6DummySecretValue1234567890 "
        "url=https://generativelanguage.googleapis.com/v1beta/models?key=secretparam123 "
        "auth='Bearer supersecretjwtvalue123' "
        "dsn=postgresql+psycopg://difflore:supersecret@postgres:5432/difflore"
    )
    redacted = redact_secrets(raw)
    assert "ghp_1234567890" not in redacted
    assert "github_pat_1234567890" not in redacted
    assert "sk-1234567890" not in redacted
    assert "gsk_1234567890" not in redacted
    assert "AIzaSyDummySecretValue" not in redacted
    assert "AQ.Ab8RN6DummySecretValue" not in redacted
    assert "secretparam123" not in redacted
    assert "supersecretjwtvalue123" not in redacted
    assert "supersecret@" not in redacted
    assert "[REDACTED_GITHUB_TOKEN]" in redacted
    assert "[REDACTED_API_KEY]" in redacted


def test_json_formatter_includes_request_id_and_redacts_message() -> None:
    formatter = JsonFormatter()
    token = request_id_var.set("req-abc-123")
    try:
        record = logging.LogRecord(
            name="difflore.test",
            level=logging.INFO,
            pathname=__file__,
            lineno=1,
            msg="Calling GitHub with ghp_1234567890abcdefghijklmnop",
            args=(),
            exc_info=None,
        )
        record.custom_field = "ok"
        parsed = json.loads(formatter.format(record))
    finally:
        request_id_var.reset(token)

    assert parsed["level"] == "INFO"
    assert parsed["request_id"] == "req-abc-123"
    assert parsed["custom_field"] == "ok"
    assert "ghp_1234567890" not in parsed["message"]
    assert "[REDACTED_GITHUB_TOKEN]" in parsed["message"]
