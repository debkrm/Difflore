"""Structured JSON logging, request ID context, and secret redaction."""

from __future__ import annotations

import json
import logging
import re
import sys
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any

request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)

_SECRET_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})"), "[REDACTED_GITHUB_TOKEN]"),
    (re.compile(r"(sk-[A-Za-z0-9_-]{20,})"), "[REDACTED_API_KEY]"),
    (re.compile(r"(gsk_[A-Za-z0-9_-]{20,})"), "[REDACTED_API_KEY]"),
    (re.compile(r"(AIza[A-Za-z0-9_-]{20,})"), "[REDACTED_API_KEY]"),
    (re.compile(r"(AQ\.[A-Za-z0-9_-]{20,})"), "[REDACTED_API_KEY]"),
    (re.compile(r"([?&]key=)[^&\s\"']+"), r"\1[REDACTED]"),
    (re.compile(r"(Bearer\s+)[A-Za-z0-9._\-+/=]{12,}", re.IGNORECASE), r"\1[REDACTED]"),
    (re.compile(r"([a-zA-Z0-9+.-]+://[^:\s/@]+:)[^@\s/]+(@)"), r"\1[REDACTED]\2"),
)

_STANDARD_RECORD_KEYS = frozenset(
    {
        "args",
        "asctime",
        "created",
        "exc_info",
        "exc_text",
        "filename",
        "funcName",
        "levelname",
        "levelno",
        "lineno",
        "module",
        "msecs",
        "message",
        "msg",
        "name",
        "pathname",
        "process",
        "processName",
        "relativeCreated",
        "stack_info",
        "thread",
        "threadName",
        "taskName",
    }
)


def redact_secrets(text: str) -> str:
    """Mask credential and secret patterns before writing logs or audit data."""
    redacted = text
    for pattern, replacement in _SECRET_PATTERNS:
        redacted = pattern.sub(replacement, redacted)
    return redacted


class JsonFormatter(logging.Formatter):
    """Formats log records as single-line JSON with request correlation metadata."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": redact_secrets(record.getMessage()),
            "request_id": getattr(record, "request_id", None) or request_id_var.get(),
        }

        for key, value in record.__dict__.items():
            if key not in _STANDARD_RECORD_KEYS and not key.startswith("_"):
                if isinstance(value, str):
                    payload[key] = redact_secrets(value)
                else:
                    payload[key] = value

        if record.exc_info:
            payload["exception"] = redact_secrets(self.formatException(record.exc_info))

        return json.dumps(payload, default=str)


def configure_logging(level: str = "INFO") -> None:
    """Configure root logging to emit structured JSON lines to stdout."""
    numeric_level = getattr(logging, level.upper(), logging.INFO)
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())

    root_logger = logging.getLogger()
    root_logger.handlers.clear()
    root_logger.setLevel(numeric_level)
    root_logger.addHandler(handler)
