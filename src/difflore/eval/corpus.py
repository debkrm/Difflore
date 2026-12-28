"""Safe training corpus builder with licensing, secret filtering, and repo-level splits."""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from difflore.core.logging import redact_secrets
from difflore.rag.chunker import chunk_file
from difflore.rag.filters import detect_language, should_ignore_path

ALLOWLISTED_LICENSES = frozenset(
    {"MIT", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "ISC", "Unlicense"}
)

_SECRET_CHECK_RE = re.compile(
    r"(ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|sk-[A-Za-z0-9_-]{20,}"
    r"|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY-----)"
)


@dataclass(frozen=True)
class RepoCorpusSource:
    """Repository source directory and optional explicit SPDX license."""

    repo_id: str
    path: Path
    license_spdx: str | None = None


def detect_repo_license(repo_dir: Path) -> str | None:
    """Infer an SPDX license identifier from LICENSE or manifest files."""
    search_dirs = [repo_dir]
    resolved = repo_dir.resolve()
    for parent in resolved.parents:
        if (parent / ".git").exists():
            search_dirs.append(parent)
            break
    for base in search_dirs:
        for name in ("LICENSE", "LICENSE.md", "LICENSE.txt", "pyproject.toml", "package.json"):
            candidate = base / name
            if not candidate.is_file():
                continue
            text = candidate.read_text(encoding="utf-8", errors="ignore")
            if "Apache License" in text or "Apache-2.0" in text:
                return "Apache-2.0"
            if "MIT License" in text or 'license = "MIT"' in text or '"license": "MIT"' in text:
                return "MIT"
            if "BSD 3-Clause" in text or "BSD-3-Clause" in text:
                return "BSD-3-Clause"
            if "BSD 2-Clause" in text or "BSD-2-Clause" in text:
                return "BSD-2-Clause"
            if "ISC License" in text or '"license": "ISC"' in text:
                return "ISC"
            if "GNU GENERAL PUBLIC LICENSE" in text or "GPL-3.0" in text or "AGPL" in text:
                return "GPL-3.0"
    return None


def contains_raw_secret(text: str) -> bool:
    """Return True if raw credential/private-key material appears in text."""
    return bool(_SECRET_CHECK_RE.search(text))


def _assign_repo_split(repo_id: str, index: int, total_repos: int) -> str:
    """Assign each repository deterministically to train, val, or test with zero leakage."""
    if total_repos >= 3:
        if index == total_repos - 1:
            return "test"
        if index == total_repos - 2:
            return "val"
        return "train"
    digest = hashlib.sha256(repo_id.encode("utf-8")).digest()[0] % 10
    if digest < 7:
        return "train"
    if digest < 9:
        return "val"
    return "test"


def build_safe_training_corpus(
    sources: list[RepoCorpusSource],
    output_dir: Path,
    *,
    require_permissive_license: bool = True,
) -> dict[str, Any]:
    """Curate a license-filtered, secret-filtered, repository-split JSONL corpus."""
    output_dir.mkdir(parents=True, exist_ok=True)

    accepted_repos: list[tuple[RepoCorpusSource, str]] = []
    rejected_license_repos: list[dict[str, str]] = []

    for src in sorted(sources, key=lambda s: s.repo_id):
        detected = src.license_spdx or detect_repo_license(src.path)
        if require_permissive_license and detected not in ALLOWLISTED_LICENSES:
            rejected_license_repos.append(
                {"repo_id": src.repo_id, "license": detected or "unknown"}
            )
            continue
        accepted_repos.append((src, detected or "unspecified"))

    splits: dict[str, list[dict[str, Any]]] = {"train": [], "val": [], "test": []}
    split_repos: dict[str, list[str]] = {"train": [], "val": [], "test": []}
    filtered_secret_files = 0
    ignored_files = 0

    for idx, (src, license_id) in enumerate(accepted_repos):
        split_name = _assign_repo_split(src.repo_id, idx, len(accepted_repos))
        split_repos[split_name].append(src.repo_id)

        for file_path in sorted(src.path.rglob("*")):
            if not file_path.is_file() or file_path.is_symlink():
                continue
            rel_path = file_path.relative_to(src.path)
            raw = file_path.read_bytes()
            ignored, _ = should_ignore_path(
                rel_path,
                max_size_bytes=512_000,
                file_size=len(raw),
                sample_bytes=raw[:4096],
            )
            if ignored:
                ignored_files += 1
                continue

            text = raw.decode("utf-8", errors="ignore")
            if contains_raw_secret(text):
                filtered_secret_files += 1
                continue

            lang = detect_language(rel_path)
            for chunk_idx, cand in enumerate(chunk_file(rel_path, raw)):
                clean_content = redact_secrets(cand.content)
                if contains_raw_secret(clean_content):
                    filtered_secret_files += 1
                    continue
                splits[split_name].append(
                    {
                        "id": f"{src.repo_id}:{rel_path.as_posix()}:{chunk_idx}",
                        "repository": src.repo_id,
                        "license": license_id,
                        "split": split_name,
                        "file_path": rel_path.as_posix(),
                        "language": lang,
                        "symbol_name": cand.symbol_name,
                        "symbol_type": cand.symbol_type,
                        "content": clean_content,
                    }
                )

    for split_name, rows in splits.items():
        target = output_dir / f"{split_name}.jsonl"
        payload = "\n".join(json.dumps(r) for r in rows) + ("\n" if rows else "")
        target.write_text(payload, encoding="utf-8")

    source_commit_sha: str | None = None
    working_tree_dirty = False
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            check=True,
        )
        source_commit_sha = proc.stdout.strip() or None
        status_proc = subprocess.run(
            ["git", "status", "--porcelain"],
            capture_output=True,
            text=True,
            check=True,
        )
        working_tree_dirty = bool(status_proc.stdout.strip())
        if source_commit_sha and working_tree_dirty:
            source_commit_sha = f"{source_commit_sha}-dirty"
    except Exception:
        source_commit_sha = None

    manifest = {
        "version": "1.0.0",
        "generated_at": datetime.now(UTC).isoformat(),
        "source_commit_sha": source_commit_sha,
        "working_tree_dirty": working_tree_dirty,
        "split_strategy": "by_repository",
        "allowlisted_licenses": sorted(ALLOWLISTED_LICENSES),
        "accepted_repositories": [
            {"repo_id": src.repo_id, "license": lic} for src, lic in accepted_repos
        ],
        "rejected_license_repositories": rejected_license_repos,
        "split_repositories": split_repos,
        "counts": {k: len(v) for k, v in splits.items()},
        "filtered_secret_files": filtered_secret_files,
        "ignored_files": ignored_files,
    }
    (output_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )
    return manifest
