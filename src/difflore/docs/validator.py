"""Documentation-specific style, link, citation, and diff safety validation (M7)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from difflore.docs.discovery import is_doc_file
from difflore.fix.patcher import validate_unified_diff

_EMPTY_HEADING_RE = re.compile(r"^#{1,6}\s*$")
_MALFORMED_HEADING_RE = re.compile(r"^#{1,6}[^#\s]")
_EMPTY_LINK_RE = re.compile(r"\[[^\]]+\]\(\s*\)")
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)]+)\)")
_CITED_PATH_RE = re.compile(
    r"""`?([A-Za-z0-9_./-]+\.(?:py|ts|tsx|js|jsx|md|mdx|json|yaml|yml))(?:#L(\d+)(?:-L?(\d+))?|:(\d+))?`?"""
)
_CITATION_WORD_RE = re.compile(r"\b(?:Sources?|References?):", re.IGNORECASE)


@dataclass(frozen=True)
class DocsValidationResult:
    """Result of static diff + documentation-style validation."""

    valid: bool
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    touched_files: list[str] = field(default_factory=list)
    diff_sha256: str = ""


def _extract_added_lines_by_file(diff_text: str) -> dict[str, list[str]]:
    added_by_file: dict[str, list[str]] = {}
    current_file: str | None = None
    for line in diff_text.splitlines():
        if line.startswith("+++ "):
            raw = line[4:].strip().split("\t", 1)[0]
            if raw.startswith(("a/", "b/")):
                raw = raw[2:]
            current_file = raw
            added_by_file.setdefault(current_file, [])
        elif line.startswith("+") and not line.startswith("+++ ") and current_file:
            added_by_file[current_file].append(line[1:])
    return added_by_file


def validate_docs_diff(
    diff_text: str,
    *,
    repo_dir: Path | None = None,
    indexed_files: dict[str, str] | None = None,
    require_citations: bool = False,
) -> DocsValidationResult:
    """Validate unified diff safety, doc-only file scope, citations, and Markdown style."""
    base = validate_unified_diff(diff_text, repo_dir=repo_dir, indexed_files=indexed_files)
    errors = list(base.errors)
    warnings: list[str] = []

    for fp in base.touched_files:
        if not is_doc_file(fp):
            errors.append(f"Documentation proposal may only modify documentation files, not '{fp}'")

    added_by_file = _extract_added_lines_by_file(diff_text)
    all_added_lines: list[str] = []

    for fp, added_lines in added_by_file.items():
        all_added_lines.extend(added_lines)
        if not fp.lower().endswith((".md", ".mdx")):
            continue

        fence_count = 0
        consecutive_blanks = 0
        for idx, line in enumerate(added_lines, start=1):
            stripped = line.strip()
            if stripped.startswith(("```", "~~~")):
                fence_count += 1
            if fence_count % 2 == 0:
                if _EMPTY_HEADING_RE.match(stripped):
                    errors.append(f"{fp}: empty markdown heading in added line {idx}")
                elif _MALFORMED_HEADING_RE.match(stripped):
                    errors.append(
                        f"{fp}: heading missing space after '#' in added line {idx}: "
                        f"{stripped[:30]}"
                    )

            if _EMPTY_LINK_RE.search(line):
                errors.append(f"{fp}: empty markdown link target in added line {idx}")

            for _, target in _MD_LINK_RE.findall(line):
                clean_target = target.strip().split("#", 1)[0]
                if not clean_target or clean_target.startswith(
                    ("http://", "https://", "mailto:", "#")
                ):
                    continue
                if indexed_files is not None and clean_target not in indexed_files:
                    warnings.append(
                        f"{fp}: relative link '{clean_target}' was not found in indexed files"
                    )

            if line != line.rstrip():
                warnings.append(f"{fp}: trailing whitespace on added line {idx}")

            if stripped == "":
                consecutive_blanks += 1
                if consecutive_blanks > 2:
                    warnings.append(f"{fp}: more than 2 consecutive blank lines near line {idx}")
            else:
                consecutive_blanks = 0

        if fence_count % 2 != 0:
            errors.append(f"{fp}: unbalanced fenced code block in added documentation")

    if require_citations and all_added_lines:
        joined = "\n".join(all_added_lines)
        cited_matches = list(_CITED_PATH_RE.finditer(joined))
        source_cites = [m for m in cited_matches if m.group(1) not in base.touched_files]
        if not source_cites and not _CITATION_WORD_RE.search(joined):
            errors.append(
                "Generated documentation must include grounded source citations "
                "(source file paths other than the edited target doc)"
            )
        elif indexed_files is not None:
            for match in cited_matches:
                cited_path = match.group(1)
                if cited_path not in indexed_files:
                    errors.append(
                        f"Cited file path '{cited_path}' does not exist in indexed repository"
                    )
                    continue
                line_str = match.group(2) or match.group(4)
                end_line_str = match.group(3)
                if line_str:
                    line_num = int(line_str)
                    file_line_count = len(indexed_files[cited_path].splitlines())
                    if line_num < 1 or line_num > file_line_count:
                        errors.append(
                            f"Cited line '{cited_path}#L{line_num}' is outside file range "
                            f"(1-{file_line_count})"
                        )
                    elif end_line_str and int(end_line_str) > file_line_count:
                        errors.append(
                            f"Cited line range '{cited_path}#L{line_num}-L{end_line_str}' "
                            f"exceeds file length ({file_line_count})"
                        )

    return DocsValidationResult(
        valid=len(errors) == 0,
        errors=errors,
        warnings=warnings,
        touched_files=base.touched_files,
        diff_sha256=base.diff_sha256,
    )
