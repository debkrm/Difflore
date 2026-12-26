"""Per-task isolated Git workspace supporting safe branch creation, commits, and pushes."""

from __future__ import annotations

import os
import re
import subprocess
import tempfile
from pathlib import Path

from difflore.core.errors import ServiceUnavailableError, ValidationError
from difflore.rag.git_workspace import IsolatedGitWorkspace
from difflore.tools.base import redact_secrets, resolve_safe_repo_path

_SAFE_BRANCH_RE = re.compile(r"^[A-Za-z0-9._/\-]+$")
PROTECTED_BRANCHES = frozenset({"main", "master", "develop", "production", "release"})


def scan_diff_for_secrets(diff_text: str) -> None:
    """Raise ValidationError if any added diff line matches a known secret pattern."""
    for line in diff_text.splitlines():
        if line.startswith("+") and not line.startswith("+++"):
            if redact_secrets(line) != line:
                raise ValidationError(
                    "Commit blocked: potential secret or credential detected in staged changes"
                )


def validate_working_branch_name(branch_name: str, *, base_branch: str | None = None) -> str:
    """Validate that a working branch name is safe, non-protected, and distinct from base."""
    cleaned = (branch_name or "").strip()
    if not cleaned:
        raise ValidationError("working branch name must not be empty")
    if cleaned.startswith("-") or ".." in cleaned or cleaned.endswith("/"):
        raise ValidationError("Invalid working branch name", details={"branch": cleaned})
    if not _SAFE_BRANCH_RE.match(cleaned):
        raise ValidationError(
            "Working branch name contains disallowed characters",
            details={"branch": cleaned},
        )
    if cleaned in PROTECTED_BRANCHES:
        raise ValidationError(
            f"Cannot use protected branch '{cleaned}' as a working branch",
            details={"branch": cleaned},
        )
    if base_branch and cleaned == base_branch.strip():
        raise ValidationError(
            f"Working branch '{cleaned}' must differ from base branch '{base_branch}'",
            details={"branch": cleaned, "base_branch": base_branch},
        )
    return cleaned


class TaskGitWorkspace(IsolatedGitWorkspace):
    """Isolated per-task Git clone that restricts mutations to a dedicated working branch."""

    def __init__(
        self,
        clone_url: str,
        *,
        base_branch: str = "main",
        commit_sha: str | None = None,
        timeout_seconds: int = 120,
        allow_local: bool = False,
    ) -> None:
        super().__init__(
            clone_url,
            branch=base_branch,
            commit_sha=commit_sha,
            timeout_seconds=timeout_seconds,
            allow_local=allow_local,
        )
        self.base_branch = base_branch
        self.working_branch: str | None = None

    def current_branch(self) -> str:
        """Return the currently checked-out branch name (or HEAD if detached)."""
        if self.repo_dir is None:
            raise RuntimeError("Workspace is not open")
        return self._run_git(["rev-parse", "--abbrev-ref", "HEAD"], cwd=self.repo_dir).strip()

    def ensure_on_working_branch(self) -> str:
        """Verify the workspace is on a non-protected working branch before mutating."""
        if self.repo_dir is None:
            raise RuntimeError("Workspace is not open")
        if not self.working_branch:
            raise ValidationError("No working branch created; create_branch must run first")
        active = self.current_branch()
        if (
            active != self.working_branch
            or active == self.base_branch
            or active in PROTECTED_BRANCHES
        ):
            raise ValidationError(
                f"Mutations are restricted to working branch '{self.working_branch}', "
                f"but active branch is '{active}'",
                details={"active_branch": active, "working_branch": self.working_branch},
            )
        return active

    def create_working_branch(self, branch_name: str) -> str:
        """Create and check out a new working branch from the pinned base revision."""
        if self.repo_dir is None:
            raise RuntimeError("Workspace is not open")
        validated = validate_working_branch_name(branch_name, base_branch=self.base_branch)
        self._run_git(["checkout", "-b", validated], cwd=self.repo_dir)
        self.working_branch = validated
        return validated

    def git_diff(self) -> str:
        """Return the unified diff of working-tree + staged changes against HEAD."""
        if self.repo_dir is None:
            raise RuntimeError("Workspace is not open")
        return self._run_git(["diff", "HEAD"], cwd=self.repo_dir)

    def commit_changes(
        self,
        message: str,
        *,
        allowed_files: list[str] | None = None,
        author_name: str = "Difflore Bot",
        author_email: str = "difflore-bot@users.noreply.github.com",
    ) -> str:
        """Stage allowed changes on the working branch, scan for secrets, and commit."""
        if self.repo_dir is None:
            raise RuntimeError("Workspace is not open")
        self.ensure_on_working_branch()
        cleaned_msg = (message or "").strip()
        if not cleaned_msg:
            raise ValidationError("Commit message must not be empty")

        if allowed_files:
            root_resolved = self.repo_dir.resolve()
            safe_files = [
                str(resolve_safe_repo_path(self.repo_dir, f).relative_to(root_resolved))
                for f in allowed_files
            ]
            self._run_git(["add", "--", *safe_files], cwd=self.repo_dir)
        else:
            self._run_git(["add", "-u"], cwd=self.repo_dir)

        status = self._run_git(["status", "--porcelain"], cwd=self.repo_dir).strip()
        if not status:
            raise ValidationError("No changes to commit on working branch")

        staged_diff = self._run_git(["diff", "--cached"], cwd=self.repo_dir)
        try:
            scan_diff_for_secrets(staged_diff)
        except ValidationError:
            self._run_git(["reset", "HEAD"], cwd=self.repo_dir)
            raise

        self._run_git(
            [
                "-c",
                f"user.name={author_name}",
                "-c",
                f"user.email={author_email}",
                "commit",
                "-m",
                cleaned_msg,
            ],
            cwd=self.repo_dir,
        )
        return self._run_git(["rev-parse", "HEAD"], cwd=self.repo_dir).strip()

    def push_working_branch(self, *, token: str | None = None) -> str:
        """Push the working branch to origin (using ephemeral GIT_ASKPASS for HTTPS tokens)."""
        if self.repo_dir is None:
            raise RuntimeError("Workspace is not open")
        branch = self.ensure_on_working_branch()

        is_http = self.clone_url.lower().startswith(("https://", "http://"))
        if not token or not is_http:
            self._run_git(["push", "-u", "origin", branch], cwd=self.repo_dir)
            return branch

        askpass_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w", suffix=".sh", delete=False, encoding="utf-8"
            ) as fp:
                fp.write(
                    "#!/bin/sh\n"
                    'case "$1" in\n'
                    '  *Username*) echo "x-access-token" ;;\n'
                    '  *) printf "%s\\n" "$DIFFLORE_GIT_ASKPASS_TOKEN" ;;\n'
                    "esac\n"
                )
                askpass_path = Path(fp.name)
            os.chmod(askpass_path, 0o700)

            env = dict(os.environ)
            env["GIT_ASKPASS"] = str(askpass_path)
            env["GIT_TERMINAL_PROMPT"] = "0"
            env["DIFFLORE_GIT_ASKPASS_TOKEN"] = token

            proc = subprocess.run(
                [
                    "git",
                    "-c",
                    "core.hooksPath=/dev/null",
                    "push",
                    "-u",
                    "origin",
                    branch,
                ],
                cwd=str(self.repo_dir),
                env=env,
                capture_output=True,
                text=True,
                timeout=self.timeout_seconds,
                check=False,
            )
            if proc.returncode != 0:
                stderr = redact_secrets(proc.stderr.strip() or proc.stdout.strip())
                raise ServiceUnavailableError(f"Git push failed: {stderr}")
            return branch
        finally:
            if askpass_path is not None:
                askpass_path.unlink(missing_ok=True)
