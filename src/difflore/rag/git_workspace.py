"""Isolated temporary Git workspace for safe repository cloning and pinning."""

from __future__ import annotations

import re
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from difflore.core.errors import ValidationError

_SCP_LIKE_GIT_RE = re.compile(r"^[A-Za-z0-9._-]+@[A-Za-z0-9._-]+:[^\s]+$")


_SHELL_META_RE = re.compile(r"[;&|$`\r\n\x00]")


def validate_clone_url(clone_url: str, *, allow_local: bool = False) -> str:
    """Validate repository clone URL against option/command injection and disallowed schemes."""
    cleaned = clone_url.strip() if clone_url else ""
    if not cleaned:
        raise ValidationError("clone_url must be a non-empty repository URL")
    if cleaned.startswith("-"):
        raise ValidationError("clone_url must not start with '-'")
    if _SHELL_META_RE.search(cleaned):
        raise ValidationError("clone_url contains disallowed shell metacharacters")

    lower = cleaned.lower()
    if lower.startswith(("https://", "http://", "ssh://")) or _SCP_LIKE_GIT_RE.match(cleaned):
        if any(ch.isspace() for ch in cleaned):
            raise ValidationError("Remote clone_url must not contain whitespace")
        return cleaned

    if allow_local:
        return cleaned

    raise ValidationError(
        "clone_url must use https://, ssh://, or git@host:path (local paths disabled)",
        details={"clone_url": cleaned},
    )


@dataclass(frozen=True)
class GitChange:
    """Single file delta between two commits."""

    status: str  # A, M, D, R, etc.
    path: str
    old_path: str | None = None


class IsolatedGitWorkspace:
    """Clones a Git repository into an isolated temporary directory with pinned revision."""

    def __init__(
        self,
        clone_url: str,
        *,
        branch: str | None = None,
        commit_sha: str | None = None,
        timeout_seconds: int = 120,
        allow_local: bool = False,
    ) -> None:
        self.allow_local = allow_local
        self.clone_url = validate_clone_url(clone_url, allow_local=allow_local)
        self.branch = branch
        self.commit_sha = commit_sha
        self.timeout_seconds = timeout_seconds
        self._temp_dir: tempfile.TemporaryDirectory[str] | None = None
        self.repo_dir: Path | None = None
        self.resolved_commit_sha: str | None = None

    def __enter__(self) -> IsolatedGitWorkspace:
        self._temp_dir = tempfile.TemporaryDirectory(prefix="difflore-repo-")
        target = Path(self._temp_dir.name) / "repo"
        self._clone_and_checkout(target)
        self.repo_dir = target
        self.resolved_commit_sha = self._run_git(["rev-parse", "HEAD"], cwd=target).strip()
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        if self._temp_dir is not None:
            self._temp_dir.cleanup()
            self._temp_dir = None
        self.repo_dir = None

    def _run_git(self, args: list[str], *, cwd: Path | None = None) -> str:
        cmd = ["git", "-c", "core.hooksPath=/dev/null"]
        if self.allow_local:
            cmd.extend(["-c", "protocol.file.allow=always"])
        cmd.extend(args)
        try:
            proc = subprocess.run(
                cmd,
                cwd=str(cwd) if cwd else None,
                capture_output=True,
                text=True,
                timeout=self.timeout_seconds,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(f"Git command timed out after {self.timeout_seconds}s") from exc

        if proc.returncode != 0:
            stderr = proc.stderr.strip() or proc.stdout.strip()
            raise RuntimeError(f"Git command failed ({' '.join(args[:2])}): {stderr}")
        return proc.stdout

    def _clone_and_checkout(self, target: Path) -> None:
        clone_args = ["clone", "--no-tags"]
        if self.branch and not self.commit_sha:
            clone_args.extend(["--branch", self.branch])
        clone_args.extend([self.clone_url, str(target)])
        self._run_git(clone_args)

        if self.commit_sha:
            self._run_git(["checkout", "--detach", self.commit_sha], cwd=target)
        elif self.branch:
            self._run_git(["checkout", self.branch], cwd=target)

    def list_tracked_files(self) -> list[Path]:
        """Return relative paths of all tracked files at the checked-out revision."""
        if self.repo_dir is None:
            raise RuntimeError("Workspace is not open")
        output = self._run_git(["ls-files", "-z"], cwd=self.repo_dir)
        paths = [Path(p) for p in output.split("\0") if p]
        return sorted(paths)

    def changed_files_between(self, base_commit_sha: str, head_commit_sha: str) -> list[GitChange]:
        """Return file-level diff entries between base_commit_sha and head_commit_sha."""
        if self.repo_dir is None:
            raise RuntimeError("Workspace is not open")
        output = self._run_git(
            ["diff", "--name-status", "-z", base_commit_sha, head_commit_sha],
            cwd=self.repo_dir,
        )
        tokens = [tok for tok in output.split("\0") if tok != ""]
        changes: list[GitChange] = []
        idx = 0
        while idx < len(tokens):
            status_tok = tokens[idx]
            idx += 1
            code = status_tok[0]
            if code in {"R", "C"} and idx + 1 < len(tokens):
                old_path = tokens[idx]
                new_path = tokens[idx + 1]
                idx += 2
                changes.append(GitChange(status="D", path=old_path))
                changes.append(GitChange(status="A", path=new_path))
            elif idx < len(tokens):
                file_path = tokens[idx]
                idx += 1
                changes.append(GitChange(status=code, path=file_path))
        return changes
