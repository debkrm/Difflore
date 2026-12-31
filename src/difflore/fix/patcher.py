"""Static unified-diff parser and validator for /fix proposal mode (never applies to disk)."""

from __future__ import annotations

import ast
import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from difflore.rag.filters import BINARY_EXTENSIONS, should_ignore_path

_HUNK_HEADER_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
_DIFF_BLOCK_RE = re.compile(r"```(?:diff|patch)?\s*\n(.*?)```", re.DOTALL | re.IGNORECASE)


@dataclass(frozen=True)
class PatchValidationResult:
    """Outcome of static validation on a generated unified diff."""

    valid: bool
    errors: list[str] = field(default_factory=list)
    touched_files: list[str] = field(default_factory=list)
    diff_sha256: str = ""


def extract_unified_diff(text: str) -> str:
    """Extract unified diff text from JSON, fenced code block, or raw model output."""
    cleaned = (text or "").strip()
    if not cleaned:
        return ""

    # Preserve already-extracted raw unified diffs (including diffs containing JSON/dict literals).
    if cleaned.startswith("--- "):
        return cleaned

    block_match = _DIFF_BLOCK_RE.search(cleaned)
    if block_match and "--- " in block_match.group(1):
        return block_match.group(1).strip()

    first_diff = cleaned.find("--- ")
    first_brace = cleaned.find("{")
    if first_brace != -1 and (first_diff == -1 or first_brace < first_diff):
        decoder = json.JSONDecoder()
        for idx, ch in enumerate(cleaned):
            if first_diff != -1 and idx > first_diff:
                break
            if ch == "{":
                try:
                    obj, _ = decoder.raw_decode(cleaned[idx:])
                    if isinstance(obj, dict):
                        for key in ("unified_diff", "diff", "patch"):
                            val = obj.get(key)
                            if isinstance(val, str) and val.strip():
                                return extract_unified_diff(val)
                except json.JSONDecodeError:
                    continue

    if block_match:
        return block_match.group(1).strip()

    if first_diff != -1:
        return cleaned[first_diff:].strip()
    return cleaned


def _clean_diff_path(raw: str) -> str:
    cleaned = raw.strip().split("\t", 1)[0]
    if cleaned.startswith(("a/", "b/")):
        cleaned = cleaned[2:]
    return cleaned


def _validate_target_path(rel_str: str) -> str | None:
    if not rel_str or rel_str == "/dev/null":
        return "Empty or /dev/null target path is not permitted in proposal patches"
    if rel_str.startswith("/") or "\\" in rel_str or "\x00" in rel_str:
        return f"Invalid relative path in patch: {rel_str}"
    rel = Path(rel_str)
    if ".." in rel.parts or ".git" in rel.parts:
        return f"Unsafe path traversal or .git target in patch: {rel_str}"
    ignored, reason = should_ignore_path(rel, max_size_bytes=512_000)
    if ignored:
        return f"Target path '{rel_str}' is forbidden ({reason})"
    if rel.suffix.lower() in BINARY_EXTENSIONS:
        return f"Binary file '{rel_str}' cannot be patched"
    return None


def validate_unified_diff(
    diff_text: str,
    *,
    repo_dir: Path | None = None,
    indexed_files: dict[str, str] | None = None,
) -> PatchValidationResult:
    """Statically validate unified diff structure, target safety, hunk alignment, and Python AST."""
    cleaned = (diff_text or "").strip()
    diff_hash = hashlib.sha256(cleaned.encode("utf-8")).hexdigest() if cleaned else ""
    if not cleaned:
        return PatchValidationResult(
            valid=False, errors=["Generated diff is empty"], diff_sha256=diff_hash
        )

    lines = cleaned.splitlines()
    errors: list[str] = []
    touched_files: list[str] = []

    file_hunks: dict[str, list[tuple[int, list[str]]]] = {}
    current_file: str | None = None
    i = 0

    while i < len(lines):
        line = lines[i]
        if line.startswith("--- "):
            if i + 1 >= len(lines) or not lines[i + 1].startswith("+++ "):
                errors.append(f"Missing '+++' header after '---' at line {i + 1}")
                break
            old_path = _clean_diff_path(line[4:])
            new_path = _clean_diff_path(lines[i + 1][4:])
            target = new_path if new_path != "/dev/null" else old_path
            path_err = _validate_target_path(target)
            if path_err:
                errors.append(path_err)
            else:
                current_file = target
                if target not in touched_files:
                    touched_files.append(target)
                file_hunks.setdefault(target, [])
            i += 2
            continue

        if line.startswith("@@ "):
            if current_file is None:
                errors.append(f"Hunk header found before file header at line {i + 1}")
                break
            match = _HUNK_HEADER_RE.match(line)
            if not match:
                errors.append(f"Malformed hunk header at line {i + 1}: {line}")
                break
            old_start = int(match.group(1))
            i += 1
            hunk_body: list[str] = []
            while i < len(lines) and not lines[i].startswith(
                ("--- ", "+++ ", "@@ ", "diff --git ")
            ):
                hline = lines[i]
                if hline and hline[0] in {" ", "+", "-", "\\"}:
                    hunk_body.append(hline)
                elif hline == "":
                    hunk_body.append(" ")
                else:
                    errors.append(f"Invalid diff line prefix at line {i + 1}: {hline[:40]}")
                    break
                i += 1
            if not hunk_body:
                errors.append(f"Empty hunk in {current_file} at line {old_start}")
            else:
                file_hunks[current_file].append((old_start, hunk_body))
            continue

        i += 1

    if not touched_files and not errors:
        errors.append("No file headers ('---'/'+++') found in unified diff")
    for fp, hunks in file_hunks.items():
        if not hunks:
            errors.append(f"No hunks found for file '{fp}'")

    if errors:
        return PatchValidationResult(
            valid=False,
            errors=errors,
            touched_files=touched_files,
            diff_sha256=diff_hash,
        )

    # Verify context/removed lines against available file contents and parse Python AST
    for fp, hunks in file_hunks.items():
        source_text: str | None = None
        if repo_dir is not None and (repo_dir / fp).is_file():
            source_text = (repo_dir / fp).read_text(encoding="utf-8", errors="replace")
        elif indexed_files is not None and fp in indexed_files:
            source_text = indexed_files[fp]

        if source_text is None:
            if repo_dir is not None or indexed_files is not None:
                errors.append(
                    f"Target file '{fp}' not found in repository or indexed branch for validation"
                )
                break
            continue

        orig_lines = source_text.splitlines()
        patched_lines = list(orig_lines)
        offset = 0
        for old_start, hunk_body in hunks:
            idx = max(0, old_start - 1) + offset
            new_segment: list[str] = []
            consume_count = 0
            for hline in hunk_body:
                prefix = hline[0]
                text = hline[1:]
                if prefix == "\\":
                    continue
                if prefix in {" ", "-"}:
                    if (
                        idx + consume_count >= len(patched_lines)
                        or patched_lines[idx + consume_count] != text
                    ):
                        errors.append(
                            f"Hunk context mismatch in '{fp}' near line {old_start + consume_count}"
                        )
                        break
                    consume_count += 1
                    if prefix == " ":
                        new_segment.append(text)
                elif prefix == "+":
                    new_segment.append(text)
            if errors:
                break
            patched_lines[idx : idx + consume_count] = new_segment
            offset += len(new_segment) - consume_count

        if not errors and fp.endswith(".py"):
            try:
                ast.parse("\n".join(patched_lines) + "\n")
            except SyntaxError as exc:
                errors.append(
                    f"Patched Python syntax error in '{fp}': {exc.msg} (line {exc.lineno})"
                )

    return PatchValidationResult(
        valid=not errors,
        errors=errors,
        touched_files=touched_files,
        diff_sha256=diff_hash,
    )
