"""Mutating and controlled-execution tools for Milestone 6 (/pr)."""

from __future__ import annotations

import ctypes
import os
import platform
import re
import resource
import shlex
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

from pydantic import BaseModel, Field

from difflore.core.errors import ServiceUnavailableError, ValidationError
from difflore.fix.patcher import validate_unified_diff
from difflore.pr.github import GitHubClient
from difflore.pr.workspace import (
    PROTECTED_BRANCHES,
    TaskGitWorkspace,
    scan_diff_for_secrets,
    validate_working_branch_name,
)
from difflore.tools.base import (
    ToolExecutionContext,
    ToolResult,
    redact_secrets,
    resolve_safe_repo_path,
)

_SHELL_META_RE = re.compile(r"[;&|`$><\n\r]")
_HUNK_HEADER_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def _require_repo_dir(ctx: ToolExecutionContext) -> Path:
    if ctx.repo_dir is None or not ctx.repo_dir.is_dir():
        raise ValidationError("Isolated repository workspace is required for this operation")
    return ctx.repo_dir


def _active_git_branch(repo_dir: Path) -> str:
    proc = subprocess.run(
        ["git", "-c", "core.hooksPath=/dev/null", "rev-parse", "--abbrev-ref", "HEAD"],
        cwd=str(repo_dir),
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    if proc.returncode != 0:
        raise ValidationError("Failed to determine active Git branch in workspace")
    return proc.stdout.strip()


def _ensure_working_branch_checked_out(ctx: ToolExecutionContext, repo_dir: Path) -> str:
    if isinstance(ctx.task_workspace, TaskGitWorkspace):
        return ctx.task_workspace.ensure_on_working_branch()
    active = _active_git_branch(repo_dir)
    if not ctx.working_branch:
        raise ValidationError("No working branch set; create_branch must run before mutations")
    if active != ctx.working_branch or active == ctx.branch_name or active in PROTECTED_BRANCHES:
        raise ValidationError(
            f"Writes are restricted to working branch '{ctx.working_branch}', "
            f"but active branch is '{active}'"
        )
    return active


def _clean_diff_path(raw: str) -> str:
    cleaned = raw.strip().split("\t", 1)[0]
    if cleaned.startswith(("a/", "b/")):
        cleaned = cleaned[2:]
    return cleaned


def _apply_validated_diff(diff_text: str, repo_dir: Path) -> list[str]:
    """Parse and apply a statically validated unified diff to files inside `repo_dir`."""
    validation = validate_unified_diff(diff_text, repo_dir=repo_dir)
    if not validation.valid:
        raise ValidationError(
            "Patch failed static validation: " + "; ".join(validation.errors),
            details={"errors": validation.errors},
        )

    lines = diff_text.strip().splitlines()
    file_hunks: dict[str, list[tuple[int, list[str]]]] = {}
    current_file: str | None = None
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("--- "):
            new_path = _clean_diff_path(lines[i + 1][4:])
            current_file = new_path
            file_hunks.setdefault(current_file, [])
            i += 2
            continue
        if line.startswith("@@ ") and current_file is not None:
            match = _HUNK_HEADER_RE.match(line)
            assert match is not None
            old_start = int(match.group(1))
            i += 1
            hunk_body: list[str] = []
            while i < len(lines) and not lines[i].startswith(
                ("--- ", "+++ ", "@@ ", "diff --git ")
            ):
                hline = lines[i]
                hunk_body.append(" " if hline == "" else hline)
                i += 1
            file_hunks[current_file].append((old_start, hunk_body))
            continue
        i += 1

    touched: list[str] = []
    for rel_path, hunks in file_hunks.items():
        target = resolve_safe_repo_path(repo_dir, rel_path)
        orig_text = target.read_text(encoding="utf-8", errors="replace")
        had_trailing_nl = orig_text.endswith("\n")
        patched_lines = orig_text.splitlines()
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
                    consume_count += 1
                    if prefix == " ":
                        new_segment.append(text)
                elif prefix == "+":
                    new_segment.append(text)
            patched_lines[idx : idx + consume_count] = new_segment
            offset += len(new_segment) - consume_count
        new_text = "\n".join(patched_lines)
        if had_trailing_nl and not new_text.endswith("\n"):
            new_text += "\n"
        target.write_text(new_text, encoding="utf-8")
        touched.append(rel_path)
    return touched


# ---------------------------------------------------------------------------
# 1. write_file
# ---------------------------------------------------------------------------


class WriteFileInput(BaseModel):
    file_path: str = Field(min_length=1, max_length=1024)
    content: str = Field(max_length=512_000)


def run_write_file(args: WriteFileInput, ctx: ToolExecutionContext) -> ToolResult:
    """Write file contents inside the isolated repository working branch."""
    repo_dir = _require_repo_dir(ctx)
    branch = _ensure_working_branch_checked_out(ctx, repo_dir)
    target = resolve_safe_repo_path(repo_dir, args.file_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(args.content, encoding="utf-8")
    rel = str(target.relative_to(repo_dir.resolve()))
    return ToolResult(
        tool_name="write_file",
        ok=True,
        output=f"Wrote {len(args.content.encode('utf-8'))} bytes to {rel} on branch {branch}",
        metadata={"file_path": rel, "branch": branch, "bytes": len(args.content.encode("utf-8"))},
    )


# ---------------------------------------------------------------------------
# 2. apply_patch
# ---------------------------------------------------------------------------


class ApplyPatchInput(BaseModel):
    unified_diff: str = Field(min_length=1, max_length=512_000)


def run_apply_patch(args: ApplyPatchInput, ctx: ToolExecutionContext) -> ToolResult:
    """Validate and apply a unified diff inside the isolated working branch."""
    repo_dir = _require_repo_dir(ctx)
    branch = _ensure_working_branch_checked_out(ctx, repo_dir)
    touched = _apply_validated_diff(args.unified_diff, repo_dir)
    return ToolResult(
        tool_name="apply_patch",
        ok=True,
        output=f"Applied patch to {len(touched)} file(s) on branch {branch}: {', '.join(touched)}",
        metadata={"touched_files": touched, "branch": branch},
    )


# ---------------------------------------------------------------------------
# 3. run_tests
# ---------------------------------------------------------------------------


class RunTestsInput(BaseModel):
    command: str = Field(default="pytest -q", min_length=1, max_length=512)
    timeout_seconds: float = Field(default=30.0, gt=0.5, le=300.0)


def validate_test_command(command: str) -> list[str]:
    """Validate a test command against the strict allowlist and reject shell metacharacters."""
    cleaned = (command or "").strip()
    if not cleaned:
        raise ValidationError("Test command must not be empty")
    if _SHELL_META_RE.search(cleaned):
        raise ValidationError(
            "Test command contains disallowed shell metacharacters",
            details={"command": cleaned},
        )
    try:
        tokens = shlex.split(cleaned)
    except ValueError as exc:
        raise ValidationError(f"Malformed test command: {exc}") from exc

    if not tokens:
        raise ValidationError("Test command must not be empty")

    head = Path(tokens[0]).name
    if head == "pytest":
        return [sys.executable, "-m", "pytest", *tokens[1:]]
    if head in {"python", "python3"} and len(tokens) >= 3 and tokens[1:3] == ["-m", "pytest"]:
        return [sys.executable, "-m", "pytest", *tokens[3:]]
    if head == "npm" and len(tokens) >= 2 and tokens[1] == "test":
        return tokens
    if head == "npx" and len(tokens) >= 2 and tokens[1] in {"vitest", "jest"}:
        return tokens

    raise ValidationError(
        f"Test command '{tokens[0]}' is not in the allowlist "
        "(allowed: pytest, python -m pytest, npm test, npx vitest/jest)",
        details={"command": cleaned},
    )


_SOCKET_SYSCALL_BY_ARCH: dict[str, int] = {
    "x86_64": 41,
    "AMD64": 41,
    "aarch64": 198,
    "arm64": 198,
}


class _SockFprog(ctypes.Structure):
    _fields_ = [("len", ctypes.c_ushort), ("filter", ctypes.c_void_p)]


def _require_seccomp_support() -> int:
    """Verify kernel seccomp network isolation is supported on this host, else fail closed."""
    if sys.platform != "linux":
        raise ServiceUnavailableError(
            "Network-isolated test execution requires Linux kernel seccomp support"
        )
    nr_socket = _SOCKET_SYSCALL_BY_ARCH.get(platform.machine())
    if nr_socket is None:
        raise ServiceUnavailableError(
            f"Network-isolated test execution is unsupported on architecture '{platform.machine()}'"
        )
    return nr_socket


def _install_seccomp_network_filter() -> None:
    """Install a Linux kernel seccomp-BPF filter blocking AF_INET/AF_INET6 sockets."""
    nr_socket = _SOCKET_SYSCALL_BY_ARCH.get(platform.machine())
    if sys.platform != "linux" or nr_socket is None:
        os.write(2, b"difflore: kernel seccomp network isolation unavailable; aborting\n")
        os._exit(126)

    bpf_ld_w_abs = 0x20
    bpf_jmp_jeq_k = 0x15
    bpf_ret_k = 0x06
    seccomp_ret_allow = 0x7FFF0000
    seccomp_ret_errno_eacces = 0x00050000 | 13

    insns = [
        struct.pack("HBBI", bpf_ld_w_abs, 0, 0, 0),
        struct.pack("HBBI", bpf_jmp_jeq_k, 0, 4, nr_socket),
        struct.pack("HBBI", bpf_ld_w_abs, 0, 0, 16),
        struct.pack("HBBI", bpf_jmp_jeq_k, 1, 0, 2),
        struct.pack("HBBI", bpf_jmp_jeq_k, 0, 1, 10),
        struct.pack("HBBI", bpf_ret_k, 0, 0, seccomp_ret_errno_eacces),
        struct.pack("HBBI", bpf_ret_k, 0, 0, seccomp_ret_allow),
    ]
    bpf_buf = ctypes.create_string_buffer(b"".join(insns))
    prog = _SockFprog(len(insns), ctypes.addressof(bpf_buf))
    libc = ctypes.CDLL("libc.so.6", use_errno=True)
    if libc.prctl(38, 1, 0, 0, 0) != 0:
        os.write(2, b"difflore: PR_SET_NO_NEW_PRIVS failed; aborting test execution\n")
        os._exit(126)
    if libc.prctl(22, 2, ctypes.byref(prog)) != 0:
        os.write(2, b"difflore: PR_SET_SECCOMP failed; aborting test execution\n")
        os._exit(126)


def _build_isolated_test_env(sandbox_dir: Path) -> dict[str, str]:
    """Build a minimal, network-restricted, secret-free environment for test execution."""
    allowed_keys = ("PATH", "LANG", "LC_ALL", "TERM", "TMPDIR", "VIRTUAL_ENV")
    env = {k: os.environ[k] for k in allowed_keys if k in os.environ}

    isolated_home = sandbox_dir / "home"
    isolated_home.mkdir(parents=True, exist_ok=True)
    env["HOME"] = str(isolated_home)
    env["XDG_CONFIG_HOME"] = str(isolated_home / ".config")
    env["XDG_CACHE_HOME"] = str(isolated_home / ".cache")
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["DIFFLORE_TEST_OFFLINE"] = "1"
    env["PIP_NO_INDEX"] = "1"
    env["NPM_CONFIG_OFFLINE"] = "true"
    env["NO_PROXY"] = "*"
    return env


def _apply_resource_limits(max_memory_mb: int, max_cpu_seconds: int) -> None:
    """Apply CPU/memory limits and kernel-level network socket isolation to child process."""
    mem_bytes = max_memory_mb * 1024 * 1024
    for limit_kind, value in (
        (resource.RLIMIT_CPU, (max_cpu_seconds, max_cpu_seconds)),
        (resource.RLIMIT_AS, (mem_bytes, mem_bytes)),
    ):
        try:
            resource.setrlimit(limit_kind, value)
        except (ValueError, OSError):
            pass
    _install_seccomp_network_filter()


def run_run_tests(args: RunTestsInput, ctx: ToolExecutionContext) -> ToolResult:
    """Execute an allowlisted test command in the isolated workspace with limits."""
    repo_dir = _require_repo_dir(ctx)
    tokens = validate_test_command(args.command)
    _require_seccomp_support()
    timeout = min(args.timeout_seconds, ctx.settings.pr_test_timeout_seconds)
    max_mem = ctx.settings.pr_test_max_memory_mb
    max_cpu = ctx.settings.pr_test_max_cpu_seconds

    try:
        with tempfile.TemporaryDirectory(prefix="difflore-test-sandbox-") as sandbox_raw:
            env = _build_isolated_test_env(Path(sandbox_raw))
            proc = subprocess.run(
                tokens,
                cwd=str(repo_dir),
                env=env,
                capture_output=True,
                text=True,
                timeout=timeout,
                shell=False,
                check=False,
                preexec_fn=lambda: _apply_resource_limits(max_mem, max_cpu),
            )
    except subprocess.TimeoutExpired as exc:
        out = redact_secrets((exc.stdout or "") + "\n" + (exc.stderr or ""))
        return ToolResult(
            tool_name="run_tests",
            ok=False,
            output=out.strip(),
            error_code="test_timeout",
            error_message=f"Test command timed out after {timeout}s",
            metadata={"command": args.command, "timed_out": True},
        )
    except FileNotFoundError as exc:
        return ToolResult(
            tool_name="run_tests",
            ok=False,
            output="",
            error_code="test_runner_not_found",
            error_message=f"Test runner executable not found: {exc}",
            metadata={"command": args.command},
        )

    combined = redact_secrets(((proc.stdout or "") + "\n" + (proc.stderr or "")).strip())
    passed = proc.returncode == 0
    return ToolResult(
        tool_name="run_tests",
        ok=passed,
        output=combined or f"Command exited with status {proc.returncode}",
        error_code=None if passed else "tests_failed",
        error_message=None if passed else f"Tests exited with code {proc.returncode}",
        metadata={
            "command": args.command,
            "returncode": proc.returncode,
            "passed": passed,
        },
    )


# ---------------------------------------------------------------------------
# 4. git_diff
# ---------------------------------------------------------------------------


class GitDiffInput(BaseModel):
    staged_only: bool = False


def run_git_diff(args: GitDiffInput, ctx: ToolExecutionContext) -> ToolResult:
    """Return the current unified diff inside the isolated workspace."""
    repo_dir = _require_repo_dir(ctx)
    cmd = ["git", "-c", "core.hooksPath=/dev/null", "diff"]
    if args.staged_only:
        cmd.append("--cached")
    else:
        cmd.append("HEAD")
    proc = subprocess.run(
        cmd,
        cwd=str(repo_dir),
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    if proc.returncode != 0:
        return ToolResult(
            tool_name="git_diff",
            ok=False,
            output="",
            error_code="git_diff_failed",
            error_message=proc.stderr.strip() or "git diff failed",
        )
    return ToolResult(
        tool_name="git_diff",
        ok=True,
        output=proc.stdout or "(no diff)",
        metadata={"has_diff": bool(proc.stdout.strip())},
    )


# ---------------------------------------------------------------------------
# 5. create_branch
# ---------------------------------------------------------------------------


class CreateBranchInput(BaseModel):
    branch_name: str = Field(min_length=1, max_length=256)


def run_create_branch(args: CreateBranchInput, ctx: ToolExecutionContext) -> ToolResult:
    """Create and check out a new non-protected working branch in the isolated workspace."""
    repo_dir = _require_repo_dir(ctx)
    validated = validate_working_branch_name(args.branch_name, base_branch=ctx.branch_name)
    if isinstance(ctx.task_workspace, TaskGitWorkspace):
        created = ctx.task_workspace.create_working_branch(validated)
    else:
        proc = subprocess.run(
            ["git", "-c", "core.hooksPath=/dev/null", "checkout", "-b", validated],
            cwd=str(repo_dir),
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        if proc.returncode != 0:
            raise ValidationError(f"Failed to create branch '{validated}': {proc.stderr.strip()}")
        created = validated
    ctx.working_branch = created
    return ToolResult(
        tool_name="create_branch",
        ok=True,
        output=f"Created and checked out working branch '{created}'",
        metadata={"branch_name": created, "base_branch": ctx.branch_name},
    )


# ---------------------------------------------------------------------------
# 6. git_commit
# ---------------------------------------------------------------------------


class GitCommitInput(BaseModel):
    message: str = Field(min_length=1, max_length=500)
    allowed_files: list[str] | None = None


def run_git_commit(args: GitCommitInput, ctx: ToolExecutionContext) -> ToolResult:
    """Stage allowed changes on the isolated working branch, scan for secrets, and commit."""
    repo_dir = _require_repo_dir(ctx)
    branch = _ensure_working_branch_checked_out(ctx, repo_dir)
    if isinstance(ctx.task_workspace, TaskGitWorkspace):
        commit_sha = ctx.task_workspace.commit_changes(
            args.message, allowed_files=args.allowed_files
        )
    else:
        safe_files: list[str] | None = None
        if args.allowed_files:
            root_resolved = repo_dir.resolve()
            safe_files = [
                str(resolve_safe_repo_path(repo_dir, f).relative_to(root_resolved))
                for f in args.allowed_files
            ]
        add_cmd = (
            ["git", "-c", "core.hooksPath=/dev/null", "add", "--", *safe_files]
            if safe_files
            else ["git", "-c", "core.hooksPath=/dev/null", "add", "-u"]
        )
        subprocess.run(add_cmd, cwd=str(repo_dir), check=True, capture_output=True, text=True)
        status = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=str(repo_dir),
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
        if not status:
            raise ValidationError("No changes to commit on working branch")
        staged_diff = subprocess.run(
            ["git", "diff", "--cached"],
            cwd=str(repo_dir),
            check=True,
            capture_output=True,
            text=True,
        ).stdout
        try:
            scan_diff_for_secrets(staged_diff)
        except ValidationError:
            subprocess.run(["git", "reset", "HEAD"], cwd=str(repo_dir), check=False)
            raise
        subprocess.run(
            [
                "git",
                "-c",
                "core.hooksPath=/dev/null",
                "-c",
                "user.name=Difflore Bot",
                "-c",
                "user.email=difflore-bot@users.noreply.github.com",
                "commit",
                "-m",
                args.message.strip(),
            ],
            cwd=str(repo_dir),
            check=True,
            capture_output=True,
            text=True,
        )
        commit_sha = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=str(repo_dir),
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

    return ToolResult(
        tool_name="git_commit",
        ok=True,
        output=f"Committed {commit_sha[:8]} on branch {branch}",
        metadata={"commit_sha": commit_sha, "branch_name": branch, "message": args.message.strip()},
    )


# ---------------------------------------------------------------------------
# 7. open_pull_request
# ---------------------------------------------------------------------------


class OpenPullRequestInput(BaseModel):
    title: str = Field(min_length=1, max_length=256)
    body: str = Field(default="", max_length=16000)
    head_branch: str | None = Field(default=None, max_length=256)
    base_branch: str | None = Field(default=None, max_length=256)
    push_branch: bool = True


def run_open_pull_request(args: OpenPullRequestInput, ctx: ToolExecutionContext) -> ToolResult:
    """Push the working branch (if enabled) and open a GitHub pull request."""
    repo_dir = _require_repo_dir(ctx)
    active_branch = _ensure_working_branch_checked_out(ctx, repo_dir)
    if args.head_branch is not None and args.head_branch.strip() != active_branch:
        raise ValidationError(
            f"head_branch '{args.head_branch}' must match active working branch '{active_branch}'"
        )
    head = active_branch
    base = args.base_branch or ctx.branch_name
    validate_working_branch_name(head, base_branch=base)

    token = ctx.settings.github_token.get_secret_value() if ctx.settings.github_token else None
    if args.push_branch and ctx.settings.pr_push_enabled:
        if isinstance(ctx.task_workspace, TaskGitWorkspace):
            ctx.task_workspace.push_working_branch(token=token)
        else:
            proc = subprocess.run(
                ["git", "-c", "core.hooksPath=/dev/null", "push", "-u", "origin", head],
                cwd=str(repo_dir),
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            if proc.returncode != 0:
                raise ServiceUnavailableError(
                    f"Failed to push working branch '{head}': {proc.stderr.strip()}"
                )
    elif ctx.github_client is None:
        raise ServiceUnavailableError(
            "Cannot open GitHub PR without pushing the working branch (pr_push_enabled=False)"
        )

    gh: GitHubClient
    if isinstance(ctx.github_client, GitHubClient):
        gh = ctx.github_client
    else:
        gh = GitHubClient(
            token=token,
            api_base_url=ctx.settings.github_api_base_url,
            http_client=ctx.http_client,
        )

    pr = gh.create_pull_request(
        repo_full_name=ctx.repo_full_name,
        title=args.title,
        body=args.body,
        head=head,
        base=base,
    )
    return ToolResult(
        tool_name="open_pull_request",
        ok=True,
        output=f"Opened PR #{pr.number}: {pr.html_url}",
        metadata={
            "pr_number": pr.number,
            "pr_url": pr.html_url,
            "head": pr.head,
            "base": pr.base,
            "state": pr.state,
        },
    )
