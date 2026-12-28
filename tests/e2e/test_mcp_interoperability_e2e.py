"""End-to-end MCP interoperability tests (HTTP /api/v1/mcp and stdio client)."""

from __future__ import annotations

import io
import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from difflore.api.deps import get_mcp_server
from difflore.api.main import create_app
from difflore.core.config import Settings
from difflore.db.base import Base
from difflore.db.models import Repository, User, Workspace
from difflore.integrations.github_mcp import GitHubMcpAdapter
from difflore.mcp.server import DiffloreMcpServer, run_stdio_server

pytestmark = pytest.mark.e2e


def _build_test_server(tmp_path: Path) -> tuple[DiffloreMcpServer, Settings]:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    Base.metadata.create_all(engine)
    db: Session = sessionmaker(bind=engine, future=True)()

    user = User(external_id="u-demo", username="demo", display_name="Demo User")
    db.add(user)
    db.flush()

    ws = Workspace(name="Demo WS", slug="demo-ws", owner_user_id=user.id)
    db.add(ws)
    db.flush()

    repo = Repository(
        workspace_id=ws.id,
        provider="github",
        owner="acme",
        name="service",
        full_name="acme/service",
        default_branch="main",
    )
    db.add(repo)
    db.commit()

    repo_dir = tmp_path / "service"
    repo_dir.mkdir()
    (repo_dir / "README.md").write_text("# Service\n", encoding="utf-8")

    settings = Settings(
        _env_file=None,
        mcp_auth_tokens=json.dumps(
            [
                {
                    "token": "e2e-mcp-token",
                    "workspace_id": str(ws.id),
                    "user_id": str(user.id),
                    "role": "reader",
                }
            ]
        ),
        mcp_github_enabled=True,
    )

    def gh_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"full_name": "acme/service", "default_branch": "main", "language": "Python"},
        )

    gh_adapter = GitHubMcpAdapter(
        token="ghp_e2e_token_1234567890",
        http_client=httpx.Client(transport=httpx.MockTransport(gh_handler)),
    )
    server = DiffloreMcpServer(
        settings=settings,
        db=db,
        github_adapter=gh_adapter,
        repo_dirs={"acme/service": repo_dir},
    )
    return server, settings


def test_http_mcp_client_handshake_and_tool_calls_e2e(tmp_path: Path) -> None:
    server, settings = _build_test_server(tmp_path)
    app = create_app(settings=settings)
    app.dependency_overrides[get_mcp_server] = lambda: server
    client = TestClient(app)

    # Unauthenticated client is rejected with 401
    unauth = client.post(
        "/api/v1/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
    )
    assert unauth.status_code == 401

    headers = {"Authorization": "Bearer e2e-mcp-token"}

    init_resp = client.post(
        "/api/v1/mcp",
        headers=headers,
        json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
    )
    assert init_resp.status_code == 200
    assert init_resp.json()["result"]["serverInfo"]["name"] == "difflore-mcp"

    notif = client.post(
        "/api/v1/mcp",
        headers=headers,
        json={"jsonrpc": "2.0", "method": "notifications/initialized"},
    )
    assert notif.status_code == 204

    tools_resp = client.post(
        "/api/v1/mcp",
        headers=headers,
        json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
    )
    assert tools_resp.status_code == 200
    tool_names = {t["name"] for t in tools_resp.json()["result"]["tools"]}
    assert {"search_code", "read_file", "list_repository", "github_get_repository"} <= tool_names

    gh_call = client.post(
        "/api/v1/mcp",
        headers=headers,
        json={
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {
                "name": "github_get_repository",
                "arguments": {"repository": "acme/service"},
            },
        },
    )
    assert gh_call.status_code == 200
    assert gh_call.json()["result"]["isError"] is False
    assert "acme/service" in gh_call.json()["result"]["content"][0]["text"]


def test_stdio_mcp_client_interoperability_e2e(tmp_path: Path) -> None:
    server, _ = _build_test_server(tmp_path)
    requests = (
        "\n".join(
            [
                json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}),
                json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
                json.dumps({"jsonrpc": "2.0", "id": 2, "method": "resources/list"}),
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 3,
                        "method": "tools/call",
                        "params": {
                            "name": "list_repository",
                            "arguments": {"repository": "acme/service"},
                        },
                    }
                ),
            ]
        )
        + "\n"
    )

    stdin = io.StringIO(requests)
    stdout = io.StringIO()
    exit_code = run_stdio_server(
        token="e2e-mcp-token",
        stdin=stdin,
        stdout=stdout,
        server=server,
    )
    assert exit_code == 0

    lines = [json.loads(line) for line in stdout.getvalue().strip().splitlines()]
    assert len(lines) == 3  # notification produces no response
    assert lines[0]["id"] == 1
    assert lines[1]["id"] == 2
    assert any(
        r["uri"] == "difflore://repositories/acme/service/summary"
        for r in lines[1]["result"]["resources"]
    )
    assert lines[2]["id"] == 3
    assert lines[2]["result"]["isError"] is False
    assert "README.md" in lines[2]["result"]["content"][0]["text"]
