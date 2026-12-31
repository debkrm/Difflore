"""Shared repository context formatting, untrusted-data wrapping, and chunk reconstruction."""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any

from difflore.tools.base import redact_secrets

_UNTRUSTED_TAG_RE = re.compile(r"</?untrusted_repository_data", re.IGNORECASE)
_SAFE_SOURCE_RE = re.compile(r"[^A-Za-z0-9_.\-]")
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]+")


def _sanitize_header_text(value: str) -> str:
    """Strip newlines and control characters before embedding repository text in headers."""
    return _CONTROL_CHARS_RE.sub(" ", value or "").strip()


def wrap_untrusted_data(source: str, content: str) -> str:
    """Wrap repository, log, or web content in explicit untrusted-data delimiters (TM-01)."""
    safe_source = _SAFE_SOURCE_RE.sub("_", source or "unknown")[:64]
    safe_content = _UNTRUSTED_TAG_RE.sub(
        lambda m: f"&lt;{m.group(0)[1:]}",
        content,
    )
    return (
        f'<untrusted_repository_data source="{safe_source}">\n'
        f"{safe_content}\n"
        "</untrusted_repository_data>"
    )


def format_numbered_lines(text: str, *, start_line: int = 1) -> tuple[str, int]:
    """Prefix 1-indexed (or `start_line`-indexed) line numbers for exact citation/diff hunks."""
    lines = text.splitlines()
    if not lines:
        return f"{start_line}: ", 1
    numbered = "\n".join(f"{start_line + idx}: {line}" for idx, line in enumerate(lines))
    return numbered, len(lines)


def build_numbered_file_views(
    file_contents: dict[str, str],
    candidate_paths: Sequence[str],
    *,
    repo_full_name: str,
    commit_sha: str | None,
    char_budget: int = 8000,
) -> str:
    """Render bounded, untrusted-wrapped 1-indexed line-numbered file views."""
    short_sha = _sanitize_header_text((commit_sha or "HEAD")[:8]) or "HEAD"
    safe_repo = _sanitize_header_text(repo_full_name)
    seen: set[str] = set()
    blocks: list[str] = []
    used_chars = 0

    for rel_path in candidate_paths:
        if not rel_path or rel_path in seen or rel_path not in file_contents:
            continue
        seen.add(rel_path)
        safe_path = _sanitize_header_text(rel_path)
        raw_text = redact_secrets(file_contents[rel_path])
        raw_lines = raw_text.splitlines()
        total_lines = max(1, len(raw_lines))

        full_numbered, _ = format_numbered_lines(raw_text, start_line=1)
        full_header = f"OBSERVATION [{safe_repo}@{short_sha}:{safe_path}#L1-L{total_lines}]:"
        full_block = wrap_untrusted_data(safe_path, f"{full_header}\n{full_numbered}")
        sep_len = 2 if blocks else 0

        if used_chars + sep_len + len(full_block) <= char_budget:
            blocks.append(full_block)
            used_chars += sep_len + len(full_block)
            if used_chars >= char_budget:
                break
            continue

        if blocks or char_budget < 240:
            continue

        # Truncate cleanly on line boundaries and match header range to visible lines only.
        visible_lines: list[str] = []
        overhead = len(full_header) + 160
        line_budget = max(80, char_budget - overhead)
        acc_len = 0
        for idx, line in enumerate(raw_lines, start=1):
            numbered_line = f"{idx}: {line}"
            extra = len(numbered_line) + (1 if visible_lines else 0)
            if visible_lines and acc_len + extra > line_budget:
                break
            if not visible_lines and len(numbered_line) > line_budget:
                visible_lines.append(f"{numbered_line[:line_budget].rstrip()}... (line truncated)")
                acc_len = len(visible_lines[0])
                break
            visible_lines.append(numbered_line)
            acc_len += extra

        visible_end = max(1, len(visible_lines))
        trunc_header = f"OBSERVATION [{safe_repo}@{short_sha}:{safe_path}#L1-L{visible_end}]:"
        trunc_note = f"... (truncated after line {visible_end} of {total_lines})"
        trunc_body = "\n".join(visible_lines) if visible_lines else "1: "
        trunc_block = wrap_untrusted_data(safe_path, f"{trunc_header}\n{trunc_body}\n{trunc_note}")
        blocks.append(trunc_block)
        used_chars += len(trunc_block)
        break

    return "\n\n".join(blocks)


def reconstruct_files_from_chunks(chunks: Sequence[Any]) -> dict[str, str]:
    """Reconstruct line-accurate file text from indexed CodeChunk line ranges."""
    grouped: dict[str, list[Any]] = {}
    for chunk in chunks:
        grouped.setdefault(chunk.file_path, []).append(chunk)

    reconstructed: dict[str, str] = {}
    for fp, file_chunks in grouped.items():
        # Place larger/parent chunks first and narrower/child chunks after so lines align cleanly.
        ordered = sorted(
            file_chunks,
            key=lambda c: (
                c.start_line,
                -(c.end_line - c.start_line),
                getattr(c, "chunk_index", 0),
            ),
        )
        max_line = max(
            max(c.end_line, c.start_line + len(c.content.splitlines()) - 1) for c in ordered
        )
        lines = [""] * max(1, max_line)
        for chunk in ordered:
            chunk_lines = chunk.content.splitlines()
            start_idx = max(0, chunk.start_line - 1)
            for offset, text in enumerate(chunk_lines):
                target_idx = start_idx + offset
                if target_idx >= len(lines):
                    lines.extend([""] * (target_idx - len(lines) + 1))
                lines[target_idx] = text
        reconstructed[fp] = "\n".join(lines) + "\n"
    return reconstructed


def load_branch_files(
    chunks: Sequence[Any],
    *,
    storage: Any | None = None,
    repository_id: Any | None = None,
    branch_id: Any | None = None,
    extra_paths: Sequence[str] = (),
) -> dict[str, str]:
    """Reconstruct branch files from chunks and overlay stored snapshots when available."""
    files = reconstruct_files_from_chunks(chunks) if chunks else {}
    if storage is not None and repository_id is not None and branch_id is not None:
        for fp in dict.fromkeys([*files.keys(), *extra_paths]):
            snap_key = f"repos/{repository_id}/{branch_id}/files/{fp}"
            try:
                files[fp] = storage.read_bytes(snap_key).decode("utf-8", errors="replace")
            except Exception:  # noqa: BLE001
                pass
    return files
