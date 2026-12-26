"""Unit tests for Milestone 6 mutating tools, approval gates, and GitHub client."""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from difflore.bot.discord_bot import (
    build_pr_approval_components,
    build_pr_command_definition,
    format_discord_pr_reply,
)
from difflore.core.config import Settings
from difflore.core.errors import ServiceUnavailableError, ValidationError
from difflore.db.models import ActionApproval, AuditEvent, Branch, Repository, User, Workspace
from difflore.pr.github import GitHubClient
from difflore.pr.workspace import TaskGitWorkspace
from difflore.tools.base import ToolExecutionContext
from difflore.tools.mutating import validate_test_command
from difflore.tools.mutating_registry import build_mutating_tool_registry


def _init_git_repo(repo_dir: Path) -> None:
    repo_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["git", "init", "-b", "main"], cwd=str(repo_dir), check=True, capture_output=True
    )
    subprocess.run(["git", "config", "user.name", "Test"], cwd=str(repo_dir), check=True)
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=str(repo_dir), check=True)
    (repo_dir / "app.py").write_text("def greet() -> str:\n    return 'hi'\n", encoding="utf-8")
    (repo_dir / "test_app.py").write_text(
        "from app import greet\n\ndef test_greet() -> None:\n    assert greet() == 'hi'\n",
        encoding="utf-8",
    )
    subprocess.run(["git", "add", "."], cwd=str(repo_dir), check=True)
    subprocess.run(
        ["git", "commit", "-m", "init"], cwd=str(repo_dir), check=True, capture_output=True
    )


def _seed_db(db: Session) -> tuple[Workspace, Repository, Branch, User]:
    user = User(external_id="u:1", username="dev")
    db.add(user)
    db.flush()
    ws = Workspace(name="ws", slug=f"ws-{uuid.uuid4().hex[:6]}", owner_user_id=user.id)
    db.add(ws)
    db.flush()
    repo = Repository(
        workspace_id=ws.id,
        provider="github",
        owner="acme",
        name="demo",
        full_name="acme/demo",
        default_branch="main",
    )
    db.add(repo)
    db.flush()
    branch = Branch(repository_id=repo.id, name="main", head_commit_sha="a" * 40, is_protected=True)
    db.add(branch)
    db.commit()
    return ws, repo, branch, user


def test_unapproved_and_nodb_mutating_tools_rejected_and_audited(
    tmp_path: Path,
    tmp_settings: Settings,
    db_session_factory: sessionmaker[Session],
) -> None:
    repo_dir = tmp_path / "repo"
    _init_git_repo(repo_dir)
    registry = build_mutating_tool_registry()

    # 1. Fail-closed when ctx.db is None even if approval_id/user_id are set
    nodb_ctx = ToolExecutionContext(
        request_id="req-nodb",
        workspace_id=uuid.uuid4(),
        repository_id=uuid.uuid4(),
        repo_full_name="acme/demo",
        branch_name="main",
        db=None,
        repo_dir=repo_dir,
        settings=tmp_settings,
        approval_id=uuid.uuid4(),
        approved_by_user_id=uuid.uuid4(),
    )
    nodb_res = registry.execute("create_branch", {"branch_name": "difflore/nodb"}, nodb_ctx)
    assert not nodb_res.ok
    assert nodb_res.error_code == "approval_required"

    # 2. Rejected when approval_id/approved_by_user_id missing with DB
    with db_session_factory() as db:
        ws, repo, branch, user = _seed_db(db)
        ctx = ToolExecutionContext(
            request_id="req-unapproved",
            workspace_id=ws.id,
            repository_id=repo.id,
            repo_full_name=repo.full_name,
            branch_name="main",
            branch_id=branch.id,
            user_id=user.id,
            db=db,
            repo_dir=repo_dir,
            settings=tmp_settings,
            approval_id=None,
            approved_by_user_id=None,
        )
        for tool_name, args in [
            ("create_branch", {"branch_name": "difflore/test"}),
            ("write_file", {"file_path": "app.py", "content": "x = 1\n"}),
            ("apply_patch", {"unified_diff": "--- a/app.py\n+++ b/app.py\n@@ -1 +1 @@\n-x\n+y\n"}),
            ("git_commit", {"message": "bad commit"}),
            ("open_pull_request", {"title": "bad pr"}),
        ]:
            res = registry.execute(tool_name, args, ctx)
            assert not res.ok
            assert res.error_code == "approval_required"

        events = list(
            db.scalars(select(AuditEvent).where(AuditEvent.request_id == "req-unapproved"))
        )
        assert len(events) == 5
        assert all(e.outcome == "rejected" for e in events)
        assert (repo_dir / "app.py").read_text(
            encoding="utf-8"
        ) == "def greet() -> str:\n    return 'hi'\n"


def test_approval_binding_expiry_and_single_use(
    tmp_path: Path,
    tmp_settings: Settings,
    db_session_factory: sessionmaker[Session],
) -> None:
    repo_dir = tmp_path / "repo"
    _init_git_repo(repo_dir)
    registry = build_mutating_tool_registry()
    approved_diff = (
        "--- a/app.py\n+++ b/app.py\n@@ -1,2 +1,2 @@\n"
        " def greet() -> str:\n-    return 'hi'\n+    return 'hello'\n"
    )
    diff_sha = hashlib.sha256(approved_diff.strip().encode("utf-8")).hexdigest()

    with db_session_factory() as db:
        ws, repo, _branch, user = _seed_db(db)
        approval = ActionApproval(
            request_id="req-bind",
            workspace_id=ws.id,
            repository_id=repo.id,
            branch_name="main",
            working_branch="difflore/approved-branch",
            commit_sha="a" * 40,
            conversation_id=uuid.uuid4(),
            requested_by_user_id=user.id,
            approved_by_user_id=user.id,
            status="approved",
            task_description="test",
            proposed_diff=approved_diff,
            touched_files_json=["app.py"],
            action_bundle_json={
                "diff_sha256": diff_sha,
                "test_command": "pytest -q",
                "commit_message": "feat: approved msg",
            },
            expires_at=datetime.now(UTC) + timedelta(minutes=10),
        )
        db.add(approval)
        db.commit()

        # Wrong workspace_id rejected
        wrong_ws_ctx = ToolExecutionContext(
            request_id="req-bind",
            workspace_id=uuid.uuid4(),
            repository_id=repo.id,
            repo_full_name=repo.full_name,
            branch_name="main",
            user_id=user.id,
            db=db,
            repo_dir=repo_dir,
            settings=tmp_settings,
            approval_id=approval.id,
            approved_by_user_id=user.id,
        )
        assert (
            registry.execute(
                "create_branch", {"branch_name": "difflore/approved-branch"}, wrong_ws_ctx
            ).error_code
            == "approval_mismatch"
        )

        ctx = ToolExecutionContext(
            request_id="req-bind",
            workspace_id=ws.id,
            repository_id=repo.id,
            repo_full_name=repo.full_name,
            branch_name="main",
            commit_sha="a" * 40,
            conversation_id=approval.conversation_id,
            user_id=user.id,
            db=db,
            repo_dir=repo_dir,
            settings=tmp_settings,
            approval_id=approval.id,
            approved_by_user_id=user.id,
        )
        # Wrong conversation_id rejected
        wrong_conv_ctx = ToolExecutionContext(
            request_id="req-bind",
            workspace_id=ws.id,
            repository_id=repo.id,
            repo_full_name=repo.full_name,
            branch_name="main",
            commit_sha="a" * 40,
            conversation_id=uuid.uuid4(),
            user_id=user.id,
            db=db,
            repo_dir=repo_dir,
            settings=tmp_settings,
            approval_id=approval.id,
            approved_by_user_id=user.id,
        )
        assert (
            registry.execute(
                "create_branch", {"branch_name": "difflore/approved-branch"}, wrong_conv_ctx
            ).error_code
            == "approval_mismatch"
        )
        # Wrong commit_sha rejected
        wrong_sha_ctx = ToolExecutionContext(
            request_id="req-bind",
            workspace_id=ws.id,
            repository_id=repo.id,
            repo_full_name=repo.full_name,
            branch_name="main",
            commit_sha="b" * 40,
            conversation_id=approval.conversation_id,
            user_id=user.id,
            db=db,
            repo_dir=repo_dir,
            settings=tmp_settings,
            approval_id=approval.id,
            approved_by_user_id=user.id,
        )
        assert (
            registry.execute(
                "create_branch", {"branch_name": "difflore/approved-branch"}, wrong_sha_ctx
            ).error_code
            == "approval_mismatch"
        )
        # Wrong branch name rejected
        assert (
            registry.execute("create_branch", {"branch_name": "difflore/other"}, ctx).error_code
            == "approval_mismatch"
        )
        # Create approved branch
        assert registry.execute(
            "create_branch", {"branch_name": "difflore/approved-branch"}, ctx
        ).ok

        # Unapproved diff rejected
        tampered_diff = (
            "--- a/app.py\n+++ b/app.py\n@@ -1,2 +1,2 @@\n"
            " def greet() -> str:\n-    return 'hi'\n+    return 'pwn'\n"
        )
        assert (
            registry.execute("apply_patch", {"unified_diff": tampered_diff}, ctx).error_code
            == "approval_mismatch"
        )
        # Unapproved test command rejected
        assert (
            registry.execute("run_tests", {"command": "pytest -q test_other.py"}, ctx).error_code
            == "approval_mismatch"
        )
        # Unapproved allowed_files in git_commit rejected
        assert (
            registry.execute(
                "git_commit",
                {"message": "feat: approved msg", "allowed_files": [".env"]},
                ctx,
            ).error_code
            == "approval_mismatch"
        )

        # Expired approval rejected
        approval.expires_at = datetime.now(UTC) - timedelta(seconds=5)
        db.commit()
        assert (
            registry.execute("apply_patch", {"unified_diff": approved_diff}, ctx).error_code
            == "approval_expired"
        )

        # Already-executed approval cannot be reused
        approval.expires_at = datetime.now(UTC) + timedelta(minutes=10)
        approval.status = "executed"
        db.commit()
        assert (
            registry.execute("apply_patch", {"unified_diff": approved_diff}, ctx).error_code
            == "approval_required"
        )


def test_protected_branch_path_traversal_and_secret_commit_blocked(
    tmp_path: Path,
    tmp_settings: Settings,
    db_session_factory: sessionmaker[Session],
) -> None:
    repo_dir = tmp_path / "repo"
    _init_git_repo(repo_dir)
    registry = build_mutating_tool_registry()

    with db_session_factory() as db:
        ws, repo, _branch, user = _seed_db(db)
        approval = ActionApproval(
            request_id="req-1",
            workspace_id=ws.id,
            repository_id=repo.id,
            branch_name="main",
            working_branch="difflore/safe",
            requested_by_user_id=user.id,
            approved_by_user_id=user.id,
            status="approved",
            task_description="test",
            proposed_diff="",
            touched_files_json=["app.py", "../escape.py", ".git/config"],
            action_bundle_json={"commit_message": "feat: secret test"},
            expires_at=datetime.now(UTC) + timedelta(minutes=10),
        )
        db.add(approval)
        db.commit()

        ctx = ToolExecutionContext(
            request_id="req-1",
            workspace_id=ws.id,
            repository_id=repo.id,
            repo_full_name=repo.full_name,
            branch_name="main",
            user_id=user.id,
            db=db,
            repo_dir=repo_dir,
            settings=tmp_settings,
            approval_id=approval.id,
            approved_by_user_id=user.id,
        )
        assert registry.execute("create_branch", {"branch_name": "difflore/safe"}, ctx).ok
        assert not registry.execute(
            "write_file", {"file_path": "../escape.py", "content": "x"}, ctx
        ).ok
        assert not registry.execute(
            "write_file", {"file_path": ".git/config", "content": "x"}, ctx
        ).ok

        # Write a secret into app.py and verify git_commit blocks it
        assert registry.execute(
            "write_file",
            {"file_path": "app.py", "content": "TOKEN = 'ghp_1234567890abcdefghij123456'\n"},
            ctx,
        ).ok
        commit_res = registry.execute("git_commit", {"message": "feat: secret test"}, ctx)
        assert not commit_res.ok
        assert "secret" in (commit_res.error_message or "").lower()


def test_run_tests_allowlist_network_and_home_isolation(
    tmp_path: Path,
    tmp_settings: Settings,
    db_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with pytest.raises(ValidationError):
        validate_test_command("rm -rf /")
    with pytest.raises(ValidationError):
        validate_test_command("pytest -q && echo pwned")
    assert validate_test_command("pytest -q") == [sys.executable, "-m", "pytest", "-q"]

    repo_dir = tmp_path / "repo"
    _init_git_repo(repo_dir)
    (repo_dir / "test_env.py").write_text(
        "import os\n"
        "import socket\n"
        "import subprocess\n"
        "import sys\n"
        "import pytest\n\n"
        "def test_isolated_env_and_network_blocked() -> None:\n"
        "    assert 'GITHUB_TOKEN' not in os.environ\n"
        "    assert os.environ.get('DIFFLORE_TEST_OFFLINE') == '1'\n"
        "    assert os.environ.get('HOME', '') != '/root'\n"
        "    with pytest.raises(OSError):\n"
        "        socket.socket(socket.AF_INET, socket.SOCK_STREAM).connect(('127.0.0.1', 80))\n"
        "    with pytest.raises(OSError):\n"
        "        socket.socket(socket.AF_INET, socket.SOCK_DGRAM).sendto(b'x', ('127.0.0.1', 9))\n"
        "    with pytest.raises(OSError):\n"
        "        socket.socket(socket.AF_INET, socket.SOCK_STREAM).bind(('127.0.0.1', 0))\n"
        "    proc = subprocess.run(\n"
        "        [\n"
        "            sys.executable, '-I', '-c',\n"
        "            'import socket; socket.socket(socket.AF_INET, socket.SOCK_DGRAM)',\n"
        "        ],\n"
        "        capture_output=True,\n"
        "        text=True,\n"
        "        check=False,\n"
        "    )\n"
        "    assert proc.returncode != 0\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_supersecret123456789012345")

    registry = build_mutating_tool_registry()
    with db_session_factory() as db:
        ws, repo, _branch, user = _seed_db(db)
        approval = ActionApproval(
            request_id="req-tests",
            workspace_id=ws.id,
            repository_id=repo.id,
            branch_name="main",
            working_branch="difflore/tests",
            requested_by_user_id=user.id,
            approved_by_user_id=user.id,
            status="approved",
            task_description="test",
            proposed_diff="",
            action_bundle_json={"test_command": "pytest -q test_env.py"},
            expires_at=datetime.now(UTC) + timedelta(minutes=10),
        )
        db.add(approval)
        db.commit()
        ctx = ToolExecutionContext(
            request_id="req-tests",
            workspace_id=ws.id,
            repository_id=repo.id,
            repo_full_name="acme/demo",
            branch_name="main",
            db=db,
            repo_dir=repo_dir,
            settings=tmp_settings,
            approval_id=approval.id,
            approved_by_user_id=user.id,
        )
        res = registry.execute("run_tests", {"command": "pytest -q test_env.py"}, ctx)
        assert res.ok, res.output

        # Unavailable seccomp host/arch must fail closed
        monkeypatch.setattr("difflore.tools.mutating.platform.machine", lambda: "unsupported-arch")
        fail_res = registry.execute("run_tests", {"command": "pytest -q test_env.py"}, ctx)
        assert not fail_res.ok
        assert fail_res.error_code == "service_unavailable"


def test_run_tests_npm_with_default_settings_and_network_blocked(
    tmp_path: Path,
    db_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if shutil.which("npm") is None:
        nvm_bins = sorted((Path.home() / ".nvm/versions/node").glob("*/bin"), reverse=True)
        npm_bin = next((b for b in nvm_bins if (b / "npm").is_file()), None)
        if npm_bin is None:
            pytest.skip("npm not installed in environment")
        monkeypatch.setenv("PATH", f"{npm_bin}{os.pathsep}{os.environ.get('PATH', '')}")

    repo_dir = tmp_path / "node_repo"
    _init_git_repo(repo_dir)
    (repo_dir / "package.json").write_text(
        '{\n  "name": "node-net-test",\n  "scripts": {\n'
        '    "test": "node -e \\"const net=require(\'net\'); '
        "const s=net.connect(80,'127.0.0.1'); "
        "s.on('error', e => { if (e.code !== 'EACCES') process.exit(2); "
        "console.log('NODE_NET_BLOCKED'); process.exit(0); });\\\"\"\n"
        "  }\n}\n",
        encoding="utf-8",
    )

    default_settings = Settings()
    registry = build_mutating_tool_registry()
    with db_session_factory() as db:
        ws, repo, _branch, user = _seed_db(db)
        approval = ActionApproval(
            request_id="req-node",
            workspace_id=ws.id,
            repository_id=repo.id,
            branch_name="main",
            working_branch="difflore/node-tests",
            requested_by_user_id=user.id,
            approved_by_user_id=user.id,
            status="approved",
            task_description="node test",
            proposed_diff="",
            action_bundle_json={"test_command": "npm test"},
            expires_at=datetime.now(UTC) + timedelta(minutes=10),
        )
        db.add(approval)
        db.commit()
        ctx = ToolExecutionContext(
            request_id="req-node",
            workspace_id=ws.id,
            repository_id=repo.id,
            repo_full_name="acme/demo",
            branch_name="main",
            db=db,
            repo_dir=repo_dir,
            settings=default_settings,
            approval_id=approval.id,
            approved_by_user_id=user.id,
        )
        res = registry.execute("run_tests", {"command": "npm test"}, ctx)
        assert res.ok, res.output
        assert "NODE_NET_BLOCKED" in res.output


def test_github_client_create_pr_and_discord_components() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            201,
            json={
                "number": 42,
                "html_url": "https://github.com/acme/demo/pull/42",
                "url": "https://api.github.com/repos/acme/demo/pulls/42",
                "state": "open",
                "title": "feat: add retry logic",
            },
        )

    client = GitHubClient(
        token="ghp_test", http_client=httpx.Client(transport=httpx.MockTransport(handler))
    )
    pr = client.create_pull_request(
        repo_full_name="acme/demo",
        title="feat: add retry logic",
        body="Adds exponential backoff",
        head="difflore/pr-123",
        base="main",
    )
    assert pr.number == 42
    assert pr.html_url == "https://github.com/acme/demo/pull/42"

    def err_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(422, text="Validation Failed")

    bad_client = GitHubClient(
        token="ghp_test", http_client=httpx.Client(transport=httpx.MockTransport(err_handler))
    )
    with pytest.raises(ServiceUnavailableError):
        bad_client.create_pull_request(
            repo_full_name="acme/demo", title="x", body="y", head="h", base="main"
        )

    assert build_pr_command_definition()["name"] == "pr"
    comps = build_pr_approval_components("prop-1")
    assert comps[0]["components"][0]["custom_id"] == "pr_approve:prop-1"
    assert comps[0]["components"][1]["custom_id"] == "pr_reject:prop-1"
    reply = format_discord_pr_reply(
        {
            "proposal_id": "prop-1",
            "repository": "acme/demo",
            "base_branch": "main",
            "working_branch": "difflore/pr-123",
            "status": "awaiting_approval",
            "touched_files": ["app.py"],
            "action_bundle": {"test_command": "pytest -q"},
        }
    )
    assert "app.py" in reply
    assert "pytest -q" in reply
    assert len(reply) <= 2000


def test_task_git_workspace_leaves_original_branch_untouched(tmp_path: Path) -> None:
    origin_dir = tmp_path / "origin"
    _init_git_repo(origin_dir)
    base_head = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=str(origin_dir),
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()

    with TaskGitWorkspace(str(origin_dir), base_branch="main", allow_local=True) as ws:
        ws.create_working_branch("difflore/retry-logic")
        assert ws.repo_dir is not None
        (ws.repo_dir / "app.py").write_text(
            "def greet() -> str:\n    return 'hello'\n", encoding="utf-8"
        )
        commit_sha = ws.commit_changes("feat: update greeting")
        assert commit_sha != base_head

    after_head = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=str(origin_dir),
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    assert after_head == base_head
