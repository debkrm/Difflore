"""Error-log ingestion, secret redaction, and stack-trace normalization for /fix."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from difflore.tools.base import redact_secrets, truncate_utf8

_ANSI_ESCAPE_RE = re.compile(r"\x1B\[[0-?]*[ -/]*[@-~]")
_TIMESTAMP_RE = re.compile(
    r"\b\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?(?:Z|[+-]\d{2}:?\d{2})?\b"
)
_HEX_ADDR_RE = re.compile(r"\b0x[0-9a-fA-F]{6,16}\b")
_PY_FRAME_RE = re.compile(r'File "([^"]+)", line (\d+), in ([A-Za-z0-9_<>]+)')
_JS_FRAME_RE = re.compile(r"at (?:([A-Za-z0-9_.$<>]+) )?\(?([^\s()]+):(\d+):\d+\)?")
_ERROR_LINE_RE = re.compile(
    r"\b([A-Z][A-Za-z0-9]*(?:Error|Exception|Failure|Timeout|Warning))\s*:\s*(.+)"
)
_IDENT_RE = re.compile(r"\b[a-zA-Z_][a-zA-Z0-9_]{2,}\b")


@dataclass(frozen=True)
class StackFrame:
    """Parsed source location from a Python or JS/TS stack trace."""

    file_path: str
    line_number: int
    function_name: str


@dataclass(frozen=True)
class NormalizedErrorLog:
    """Normalized, secret-redacted representation of a failure log."""

    raw_excerpt: str
    normalized_text: str
    error_type: str | None
    error_message: str | None
    stack_frames: list[StackFrame] = field(default_factory=list)
    candidate_files: list[str] = field(default_factory=list)
    candidate_symbols: list[str] = field(default_factory=list)


def _normalize_frame_path(raw_path: str) -> str:
    cleaned = raw_path.replace("\\", "/").strip()
    for marker in ("/src/", "/tests/", "/app/"):
        if marker in cleaned:
            idx = cleaned.index(marker)
            return cleaned[idx + 1 :]
    return cleaned.lstrip("./")


def normalize_error_log(raw_log: str, *, max_bytes: int = 16384) -> NormalizedErrorLog:
    """Redact secrets, strip ANSI/timestamps, and extract stack frames and symbols."""
    redacted = redact_secrets(raw_log or "")
    bounded, _ = truncate_utf8(redacted, max_bytes)
    no_ansi = _ANSI_ESCAPE_RE.sub("", bounded)
    normalized = _TIMESTAMP_RE.sub("<TIMESTAMP>", no_ansi)
    normalized = _HEX_ADDR_RE.sub("<ADDR>", normalized)
    normalized = "\n".join(line.rstrip() for line in normalized.splitlines() if line.strip())

    frames: list[StackFrame] = []
    seen_files: list[str] = []
    seen_symbols: list[str] = []

    for match in _PY_FRAME_RE.finditer(no_ansi):
        fp = _normalize_frame_path(match.group(1))
        ln = int(match.group(2))
        fn = match.group(3)
        frames.append(StackFrame(file_path=fp, line_number=ln, function_name=fn))
        if fp not in seen_files:
            seen_files.append(fp)
        if fn not in {"<module>", "<lambda>"} and fn not in seen_symbols:
            seen_symbols.append(fn)

    for match in _JS_FRAME_RE.finditer(no_ansi):
        fn = match.group(1) or "<anonymous>"
        fp = _normalize_frame_path(match.group(2))
        ln = int(match.group(3))
        frames.append(StackFrame(file_path=fp, line_number=ln, function_name=fn))
        if fp not in seen_files:
            seen_files.append(fp)
        if fn != "<anonymous>" and fn not in seen_symbols:
            seen_symbols.append(fn)

    error_type: str | None = None
    error_message: str | None = None
    for match in _ERROR_LINE_RE.finditer(no_ansi):
        error_type = match.group(1)
        error_message = match.group(2).strip()[:300]

    if error_message:
        for tok in _IDENT_RE.findall(error_message):
            if tok not in seen_symbols and len(seen_symbols) < 12:
                seen_symbols.append(tok)

    return NormalizedErrorLog(
        raw_excerpt=bounded,
        normalized_text=normalized,
        error_type=error_type,
        error_message=error_message,
        stack_frames=frames,
        candidate_files=seen_files,
        candidate_symbols=seen_symbols,
    )
