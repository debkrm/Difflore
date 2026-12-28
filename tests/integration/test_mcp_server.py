"""Integration tests for DiffloreMcpServer, workspace isolation, approvals, and audits."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from difflore.core.config import Settings
from difflore.db.base import Base
from difflore.db.models import (
    ActionApproval,
    AuditEvent,
    Branch,
    CodeChunk,
    IndexedFile,
    IndexingJob,
    JobStatus,
    Repository,
    ToolExecution,
    User,
    Workspace,
)
from difflore.integrations.github_mcp import GitHubMcpAdapter
from difflore.mcp.server import DiffloreMcpServer

pytestmark = pytest.mark.integration


def _make_db() -> Session:
    engine = create_engine("sqlite+pysqlite:///:memory:", future=True)
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, future=True)()


def _seed_workspaces(
    db: Session, repo_dir: Path
) -> tuple[Workspace, Workspace, User, Repository, Repository]:
    user_a = User(external_id="user-a", username="alice", display_name="Alice")
    db.add(user_a)
    db.flush()

    ws_a = Workspace(name="Workspace A", slug="ws-a", owner_user_id=user_a.id)
    ws_b = Workspace(name="Workspace B", slug="ws-b", owner_user_id=user_a.id)
    db.add_all([ws_a, ws_b])
    db.flush()

    repo_a = Repository(
        workspace_id=ws_a.id,
        provider="github",
        owner="org",
        name="alpha",
        full_name="org/alpha",
        default_branch="main",
    )
    repo_b = Repository(
        workspace_id=ws_b.id,
        provider="github",
        owner="org",
        name="beta",
        full_name="org/beta",
        default_branch="main",
    )
    db.add_all([repo_a, repo_b])
    db.flush()

    branch_a = Branch(repository_id=repo_a.id, name="main", head_commit_sha="abc1234")
    db.add(branch_a)
    db.flush()

    indexed_file = IndexedFile(
        repository_id=repo_a.id,
        branch_id=branch_a.id,
        file_path="app.py",
        language="python",
        content_sha256="deadbeef",
        commit_sha="abc1234",
        size_bytes=42,
    )
    db.add(indexed_file)
    db.flush()

    db.add(
        CodeChunk(
            repository_id=repo_a.id,
            branch_id=branch_a.id,
            indexed_file_id=indexed_file.id,
            chunk_index=0,
            file_path="app.py",
            language="python",
            symbol_name="hello",
            symbol_type="function",
            start_line=1,
            end_line=2,
            content="def hello() -> str:\n    return 'hi'\n",
            content_sha256="cafebabe",
            commit_sha="abc1234",
        )
    )
    db.add(
        IndexingJob(
            workspace_id=ws_a.id,
            repository_id=repo_a.id,
            branch_id=branch_a.id,
            job_type="repo_index",
            status=JobStatus.SUCCEEDED,
        )
    )
    db.commit()

    (repo_dir / "app.py").write_text("def hello() -> str:\n    return 'hi'\n", encoding="utf-8")
    return ws_a, ws_b, user_a, repo_a, repo_b


def test_mcp_server_resources_isolation_approvals_and_audit(tmp_path: Path) -> None:
    db = _make_db()
    repo_dir = tmp_path / "alpha"
    repo_dir.mkdir()
    ws_a, ws_b, user_a, repo_a, repo_b = _seed_workspaces(db, repo_dir)

    tokens = json.dumps(
        [
            {
                "token": "tok-writer-a",
                "workspace_id": str(ws_a.id),
                "user_id": str(user_a.id),
                "role": "writer",
                "subject": "client-a",
            }
        ]
    )
    settings = Settings(_env_file=None, mcp_auth_tokens=tokens, mcp_github_enabled=True)

    def gh_handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path == "/repos/org/alpha/issues/5/comments":
            return httpx.Response(
                201,
                json={
                    "id": 99,
                    "html_url": "https://github.com/org/alpha/issues/5#issuecomment-99",
                    "body": "LGTM",
                },
            )
        return httpx.Response(
            200,
            json={"full_name": "org/alpha", "default_branch": "main", "private": False},
        )

    gh_adapter = GitHubMcpAdapter(
        token="ghp_test_token_1234567890",
        http_client=httpx.Client(transport=httpx.MockTransport(gh_handler)),
    )
    server = DiffloreMcpServer(
        settings=settings,
        db=db,
        github_adapter=gh_adapter,
        repo_dirs={"org/alpha": repo_dir},
    )

    # 1. Resources list only shows workspace A resources
    res_list = server.handle_request(
        {"jsonrpc": "2.0", "id": 1, "method": "resources/list"},
        bearer_token="Bearer tok-writer-a",
    )
    assert res_list is not None and res_list.result is not None
    uris = {r["uri"] for r in res_list.result["resources"]}
    assert "difflore://repositories/org/alpha/summary" in uris
    assert "difflore://repositories/org/alpha/symbols" in uris
    assert "difflore://repositories/org/alpha/reports" in uris
    assert "difflore://repositories/org/beta/summary" not in uris

    # 2. Read summary & symbols
    sym_resp = server.handle_request(
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "resources/read",
            "params": {"uri": "difflore://repositories/org/alpha/symbols"},
        },
        bearer_token="Bearer tok-writer-a",
    )
    assert sym_resp is not None and sym_resp.result is not None
    sym_data = json.loads(sym_resp.result["contents"][0]["text"])
    assert sym_data["symbols"][0]["symbol_name"] == "hello"

    # 3. Cross-workspace resource read is rejected
    denied_resp = server.handle_request(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "resources/read",
            "params": {"uri": "difflore://repositories/org/beta/summary"},
        },
        bearer_token="Bearer tok-writer-a",
    )
    assert denied_resp is not None and denied_resp.error is not None
    assert denied_resp.error.code == -32003

    # 4. Native read-only tool call works and records ToolExecution + AuditEvent
    read_resp = server.handle_request(
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {
                "name": "read_file",
                "arguments": {"repository": "org/alpha", "file_path": "app.py"},
            },
        },
        bearer_token="Bearer tok-writer-a",
    )
    assert read_resp is not None and read_resp.result is not None
    assert read_resp.result["isError"] is False
    assert "def hello" in read_resp.result["content"][0]["text"]

    # 5. External side-effect tool without approval_id is rejected
    unapproved = server.handle_request(
        {
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {
                "name": "github_create_issue_comment",
                "arguments": {"repository": "org/alpha", "issue_number": 5, "body": "LGTM"},
            },
        },
        bearer_token="Bearer tok-writer-a",
    )
    assert unapproved is not None and unapproved.result is not None
    assert unapproved.result["isError"] is True
    assert unapproved.result["metadata"]["error_code"] == "approval_required"

    # 6. With persisted ActionApproval, external side-effect tool succeeds and audits
    approval = ActionApproval(
        request_id="req-approval-1",
        workspace_id=ws_a.id,
        repository_id=repo_a.id,
        branch_name="main",
        working_branch="main",
        approved_by_user_id=user_a.id,
        task_description="Comment on issue #5",
        proposed_diff="",
        status="approved",
        approved_at=datetime.now(UTC),
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )
    db.add(approval)
    db.commit()

    approved = server.handle_request(
        {
            "jsonrpc": "2.0",
            "id": 6,
            "method": "tools/call",
            "params": {
                "name": "github_create_issue_comment",
                "arguments": {
                    "repository": "org/alpha",
                    "issue_number": 5,
                    "body": "LGTM",
                    "approval_id": str(approval.id),
                },
            },
        },
        bearer_token="Bearer tok-writer-a",
    )
    assert approved is not None and approved.result is not None
    assert approved.result["isError"] is False
    assert "issuecomment-99" in approved.result["content"][0]["text"]

    audits = (
        db.execute(select(AuditEvent).where(AuditEvent.request_id.startswith("mcp-")))
        .scalars()
        .all()
    )
    assert len(audits) >= 4
    executions = db.execute(select(ToolExecution)).scalars().all()
    assert any(e.tool_name == "read_file" and e.status == "succeeded" for e in executions)
    assert any(
        e.tool_name == "github_create_issue_comment" and e.status == "succeeded" for e in executions
    )
    assert any(
        a.tool_name == "mcp:github_create_issue_comment"
        and a.approval_id == approval.id
        and a.approved_by_user_id == user_a.id
        and a.outcome == "succeeded"
        for a in audits
    )


def test_mcp_security_scoping_approvals_validation_and_mutating_workspace(
    tmp_path: Path,
) -> None:
    import subprocess

    db = _make_db()
    # Create a real local git repository so TaskGitWorkspace provisions without manual repo_dirs.
    origin_repo = tmp_path / "origin-alpha"
    origin_repo.mkdir()
    subprocess.run(["git", "init", "-b", "main"], cwd=origin_repo, check=True, capture_output=True)
    subprocess.run(
        ["git", "config", "user.email", "ci@example.com"],
        cwd=origin_repo,
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "config", "user.name", "CI"],
        cwd=origin_repo,
        check=True,
        capture_output=True,
    )
    (origin_repo / "app.py").write_text("x = 1\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=origin_repo, check=True, capture_output=True)
    subprocess.run(
        ["git", "commit", "-m", "initial commit"],
        cwd=origin_repo,
        check=True,
        capture_output=True,
    )

    ws_a, ws_b, user_a, repo_a, _ = _seed_workspaces(db, origin_repo)
    user_b = User(external_id="user-b", username="bob", display_name="Bob")
    db.add(user_b)
    db.commit()

    tokens = json.dumps(
        [
            {
                "token": "tok-user-a",
                "workspace_id": str(ws_a.id),
                "user_id": str(user_a.id),
                "role": "writer",
            },
            {
                "token": "tok-no-user",
                "workspace_id": str(ws_a.id),
                "role": "writer",
            },
            {
                "token": "tok-write-only",
                "workspace_id": str(ws_a.id),
                "user_id": str(user_a.id),
                "scopes": ["write"],
            },
        ]
    )
    settings = Settings(
        _env_file=None,
        mcp_auth_tokens=tokens,
        mcp_github_enabled=True,
        ingestion_allow_local_clone=True,
        artifact_storage_path=tmp_path / "artifacts",
    )
    gh_adapter = GitHubMcpAdapter(
        token="ghp_test_token_1234567890",
        http_client=httpx.Client(
            transport=httpx.MockTransport(lambda req: httpx.Response(200, json={}))
        ),
    )
    # Production-shaped server: no repo_dirs passed; uses real ORM Repository + clone_urls.
    server = DiffloreMcpServer(
        settings=settings,
        db=db,
        github_adapter=gh_adapter,
        clone_urls={"org/alpha": str(origin_repo)},
    )

    # Finding 3: workspace repositories resource read succeeds & audits
    ws_repos = server.handle_request(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "resources/read",
            "params": {"uri": f"difflore://workspaces/{ws_a.id}/repositories"},
        },
        bearer_token="Bearer tok-user-a",
    )
    assert ws_repos is not None and ws_repos.result is not None
    ws_payload = json.loads(ws_repos.result["contents"][0]["text"])
    assert ws_payload["repositories"][0]["full_name"] == "org/alpha"

    # Finding 1: GitHub tool rejects unregistered and cross-workspace repositories
    unreg = server.handle_request(
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {
                "name": "github_get_repository",
                "arguments": {"repository": "secretcorp/private"},
            },
        },
        bearer_token="Bearer tok-user-a",
    )
    assert unreg is not None and unreg.error is not None
    assert unreg.error.code == -32602

    cross_gh = server.handle_request(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {
                "name": "github_get_repository",
                "arguments": {"repository": "org/beta"},
            },
        },
        bearer_token="Bearer tok-user-a",
    )
    assert cross_gh is not None and cross_gh.error is not None
    assert cross_gh.error.code == -32003

    # Finding 8: denied cross-workspace native tool call writes AuditEvent
    before_count = len(db.execute(select(AuditEvent)).scalars().all())
    cross_native = server.handle_request(
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {
                "name": "read_file",
                "arguments": {"repository": "org/beta", "file_path": "app.py"},
            },
        },
        bearer_token="Bearer tok-user-a",
    )
    assert cross_native is not None and cross_native.error is not None
    assert cross_native.error.code == -32003
    after_audits = db.execute(select(AuditEvent)).scalars().all()
    assert len(after_audits) == before_count + 1
    assert after_audits[-1].outcome == "failed:forbidden"

    # Finding 6: write-only token cannot read resources
    write_only_res = server.handle_request(
        {
            "jsonrpc": "2.0",
            "id": 5,
            "method": "resources/read",
            "params": {"uri": "difflore://repositories/org/alpha/summary"},
        },
        bearer_token="Bearer tok-write-only",
    )
    assert write_only_res is not None and write_only_res.error is not None
    assert write_only_res.error.code == -32003
    res_audits = (
        db.execute(select(AuditEvent).where(AuditEvent.tool_name == "mcp.resources/read"))
        .scalars()
        .all()
    )
    assert any(a.outcome == "failed:forbidden" for a in res_audits)

    # Finding 5: get_git_history rejects invalid branch '--all' via GetGitHistoryInput
    bad_branch = server.handle_request(
        {
            "jsonrpc": "2.0",
            "id": 6,
            "method": "tools/call",
            "params": {
                "name": "get_git_history",
                "arguments": {"repository": "org/alpha", "branch": "--all"},
            },
        },
        bearer_token="Bearer tok-user-a",
    )
    assert bad_branch is not None and bad_branch.result is not None
    assert bad_branch.result["isError"] is True
    assert bad_branch.result["metadata"]["error_code"] == "invalid_tool_input"

    # Finding 2: token without user_id cannot consume another user's approval
    approval_b = ActionApproval(
        request_id="req-approval-b",
        workspace_id=ws_a.id,
        repository_id=repo_a.id,
        branch_name="main",
        working_branch="difflore/mcp-fix",
        approved_by_user_id=user_b.id,
        task_description="Write note",
        proposed_diff="",
        status="approved",
        approved_at=datetime.now(UTC),
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )
    db.add(approval_b)
    db.commit()

    no_user_call = server.handle_request(
        {
            "jsonrpc": "2.0",
            "id": 7,
            "method": "tools/call",
            "params": {
                "name": "write_file",
                "arguments": {
                    "repository": "org/alpha",
                    "file_path": "note.txt",
                    "content": "hi",
                    "approval_id": str(approval_b.id),
                },
            },
        },
        bearer_token="Bearer tok-no-user",
    )
    assert no_user_call is not None and no_user_call.error is not None
    assert no_user_call.error.code == -32003

    # Finding 4: production-shaped server provisions TaskGitWorkspace for approved write_file
    approval_a = ActionApproval(
        request_id="req-approval-a",
        workspace_id=ws_a.id,
        repository_id=repo_a.id,
        branch_name="main",
        working_branch="difflore/mcp-note",
        approved_by_user_id=user_a.id,
        task_description="Write note via MCP",
        proposed_diff="",
        status="approved",
        approved_at=datetime.now(UTC),
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )
    db.add(approval_a)
    db.commit()

    write_ok = server.handle_request(
        {
            "jsonrpc": "2.0",
            "id": 8,
            "method": "tools/call",
            "params": {
                "name": "write_file",
                "arguments": {
                    "repository": "org/alpha",
                    "file_path": "app.py",
                    "content": "x = 2\n",
                    "approval_id": str(approval_a.id),
                },
            },
        },
        bearer_token="Bearer tok-user-a",
    )
    assert write_ok is not None and write_ok.result is not None
    assert write_ok.result["isError"] is False
    assert (origin_repo / "app.py").read_text(
        encoding="utf-8"
    ) == "def hello() -> str:\n    return 'hi'\n"  # original repo untouched

    # Finding 10: sequential git_diff with same approval_id sees the persisted write
    diff_ok = server.handle_request(
        {
            "jsonrpc": "2.0",
            "id": 9,
            "method": "tools/call",
            "params": {
                "name": "git_diff",
                "arguments": {
                    "repository": "org/alpha",
                    "approval_id": str(approval_a.id),
                },
            },
        },
        bearer_token="Bearer tok-user-a",
    )
    assert diff_ok is not None and diff_ok.result is not None
    assert diff_ok.result["isError"] is False
    assert "app.py" in diff_ok.result["content"][0]["text"]
    assert "x = 2" in diff_ok.result["content"][0]["text"]


def test_mcp_cross_workspace_approval_isolation_and_poisoning(tmp_path: Path) -> None:
    import subprocess

    def _init_repo(path: Path, filename: str, content: str) -> None:
        path.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "init", "-b", "main"], cwd=path, check=True, capture_output=True)
        subprocess.run(
            ["git", "config", "user.email", "ci@example.com"],
            cwd=path,
            check=True,
            capture_output=True,
        )
        subprocess.run(
            ["git", "config", "user.name", "CI"],
            cwd=path,
            check=True,
            capture_output=True,
        )
        (path / filename).write_text(content, encoding="utf-8")
        subprocess.run(["git", "add", "."], cwd=path, check=True, capture_output=True)
        subprocess.run(
            ["git", "commit", "-m", "init"],
            cwd=path,
            check=True,
            capture_output=True,
        )

    origin_a = tmp_path / "origin-a"
    origin_b = tmp_path / "origin-b"
    _init_repo(origin_a, "a.py", "a = 1\n")
    _init_repo(origin_b, "b.py", "b = 1\n")

    db = _make_db()
    ws_a, ws_b, user_a, repo_a, repo_b = _seed_workspaces(db, origin_a)
    user_b = User(external_id="user-b", username="bob", display_name="Bob")
    db.add(user_b)
    db.flush()
    ws_b.owner_user_id = user_b.id

    approval_b = ActionApproval(
        request_id="req-ws-b-1",
        workspace_id=ws_b.id,
        repository_id=repo_b.id,
        branch_name="main",
        working_branch="difflore/b-fix",
        approved_by_user_id=user_b.id,
        task_description="Update b.py",
        proposed_diff="",
        status="approved",
        approved_at=datetime.now(UTC),
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )
    db.add(approval_b)
    db.commit()

    tokens = json.dumps(
        [
            {
                "token": "tok-a",
                "workspace_id": str(ws_a.id),
                "user_id": str(user_a.id),
                "role": "writer",
            },
            {
                "token": "tok-b",
                "workspace_id": str(ws_b.id),
                "user_id": str(user_b.id),
                "role": "writer",
            },
        ]
    )
    artifacts_dir = tmp_path / "artifacts"
    settings = Settings(
        _env_file=None,
        mcp_auth_tokens=tokens,
        ingestion_allow_local_clone=True,
        artifact_storage_path=artifacts_dir,
    )
    server = DiffloreMcpServer(
        settings=settings,
        db=db,
        clone_urls={"org/alpha": str(origin_a), "org/beta": str(origin_b)},
    )

    # (a) Workspace A cannot use Workspace B's approval_id for git_diff
    cross_diff = server.handle_request(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {
                "name": "git_diff",
                "arguments": {"repository": "org/alpha", "approval_id": str(approval_b.id)},
            },
        },
        bearer_token="Bearer tok-a",
    )
    assert cross_diff is not None and cross_diff.error is not None
    assert cross_diff.error.code == -32003

    # (b) Workspace A cannot poison Workspace B's approval workspace directory via write_file
    cross_write = server.handle_request(
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {
                "name": "write_file",
                "arguments": {
                    "repository": "org/alpha",
                    "file_path": "a.py",
                    "content": "poisoned\n",
                    "approval_id": str(approval_b.id),
                },
            },
        },
        bearer_token="Bearer tok-a",
    )
    assert cross_write is not None and cross_write.error is not None
    assert cross_write.error.code == -32003
    assert not (artifacts_dir / "mcp_workspaces" / str(ws_b.id) / str(approval_b.id)).exists()
    assert not (artifacts_dir / "mcp_workspaces" / str(ws_a.id) / str(approval_b.id)).exists()

    # Workspace B's subsequent write_file with approval_b succeeds in B's own repo
    b_write = server.handle_request(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {
                "name": "write_file",
                "arguments": {
                    "repository": "org/beta",
                    "file_path": "b.py",
                    "content": "b = 2\n",
                    "approval_id": str(approval_b.id),
                },
            },
        },
        bearer_token="Bearer tok-b",
    )
    assert b_write is not None and b_write.result is not None
    assert b_write.result["isError"] is False
    b_ws_dir = artifacts_dir / "mcp_workspaces" / str(ws_b.id) / str(approval_b.id)
    assert (b_ws_dir / "b.py").read_text(encoding="utf-8") == "b = 2\n"
    assert not (b_ws_dir / "a.py").exists()
