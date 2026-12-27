"""Unit tests for M07.1 live smoke-test and adversarial hardening fixes."""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from difflore.agent.llm import DeterministicLLMAdapter, LLMMessage, LLMResponse
from difflore.agent.orchestrator import ReadOnlyAgentOrchestrator
from difflore.core.config import Settings
from difflore.core.errors import ValidationError
from difflore.db.base import Base
from difflore.db.models import Branch, CodeChunk, IndexedFile, Repository, User, Workspace
from difflore.docs.service import DocsProposeParams, DocsService, _parse_docs_json
from difflore.docs.validator import validate_docs_diff
from difflore.rag.qdrant_store import RetrievedChunk
from difflore.rag.retrieval import ChunkCitation, assemble_context
from difflore.storage.local import LocalArtifactStorage
from difflore.tools.base import ToolExecutionContext
from difflore.tools.fix_tools import DiscoverTestsInput, run_discover_tests
from difflore.tools.registry import build_readonly_tool_registry

pytestmark = pytest.mark.unit


def test_default_llm_timeout_is_120_seconds() -> None:
    cfg = Settings(_env_file=None)
    assert cfg.llm_request_timeout_seconds == 120.0


def test_discover_tests_excludes_init_conftest_and_gitkeep(tmp_path: Path) -> None:
    tests_dir = tmp_path / "tests"
    tests_dir.mkdir()
    (tests_dir / "__init__.py").write_text("", encoding="utf-8")
    (tests_dir / "conftest.py").write_text("import pytest\n", encoding="utf-8")
    (tests_dir / ".gitkeep").write_text("", encoding="utf-8")
    (tests_dir / "test_health.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")

    ctx = ToolExecutionContext(
        request_id="req-1",
        workspace_id=uuid.uuid4(),
        repository_id=uuid.uuid4(),
        repo_full_name="acme/demo",
        branch_name="main",
        repo_dir=tmp_path,
        settings=Settings(),
    )
    res = run_discover_tests(DiscoverTestsInput(), ctx)
    assert res.ok is True
    assert res.metadata["files"] == ["tests/test_health.py"]


def test_orchestrator_seeds_initial_retrieval_for_prose_only_models() -> None:
    citation = ChunkCitation(
        chunk_id="c1",
        repository="acme/demo",
        branch="main",
        commit_sha="abc12345",
        file_path="src/health.py",
        symbol_name="health_check",
        symbol_type="function",
        start_line=1,
        end_line=4,
        score=0.95,
    )

    class _FakeRetrieval:
        def search(self, query: str, **kwargs: object) -> SimpleNamespace:
            return SimpleNamespace(
                results=[SimpleNamespace(chunk_id="c1")],
                assembled=SimpleNamespace(
                    context_text="def health_check(): return {'status': 'ok'}",
                    citations=[citation],
                ),
            )

    llm = DeterministicLLMAdapter(
        scripted_responses=["The health_check endpoint returns {'status': 'ok'}."]
    )
    orchestrator = ReadOnlyAgentOrchestrator(
        llm=llm,
        registry=build_readonly_tool_registry(),
        max_steps=3,
    )
    ctx = ToolExecutionContext(
        request_id="req-ask-seed",
        workspace_id=uuid.uuid4(),
        repository_id=uuid.uuid4(),
        repo_full_name="acme/demo",
        branch_name="main",
        commit_sha="abc12345",
        retrieval_service=_FakeRetrieval(),
        settings=Settings(),
    )
    state = orchestrator.run("How does health_check work?", ctx)
    assert state.status == "completed"
    assert len(state.retrieved_context) == 1
    assert state.retrieved_context[0].file_path == "src/health.py"
    assert state.confidence != "low"


def test_docs_service_compacts_prompt_but_preserves_full_discovery_artifact(
    tmp_path: Path,
) -> None:
    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    route_lines = ["from fastapi import APIRouter\nrouter = APIRouter()\n"]
    for i in range(45):
        route_lines.append(f'@router.get("/items-{i}")\ndef get_item_{i}():\n    return {i}\n')
    routes_code = "\n".join(route_lines)

    readme_text = "# Demo\n\nOld docs.\n"
    valid_diff = (
        "--- a/README.md\n"
        "+++ b/README.md\n"
        "@@ -1,3 +1,5 @@\n"
        " # Demo\n"
        " \n"
        "-Old docs.\n"
        "+Updated docs.\n"
        "+See `src/routes.py#L1`.\n"
    )

    class _CapturingLLM:
        def __init__(self) -> None:
            self.captured_user_prompt = ""

        def generate(self, messages: list[LLMMessage], **kwargs: object) -> LLMResponse:
            self.captured_user_prompt = messages[-1].content
            return LLMResponse(
                content=json.dumps({"unified_diff": valid_diff, "summary": "Update README"}),
                model="test-model",
                provider="deterministic",
                prompt_tokens=10,
                completion_tokens=10,
            )

    citation = ChunkCitation(
        chunk_id="c1",
        repository="acme/demo",
        branch="main",
        commit_sha="abc12345",
        file_path="src/routes.py",
        symbol_name="get_item_0",
        symbol_type="function",
        start_line=1,
        end_line=5,
        score=0.9,
    )

    class _FakeRetrieval:
        def search(self, query: str, **kwargs: object) -> SimpleNamespace:
            return SimpleNamespace(
                results=[SimpleNamespace(chunk_id="c1")],
                assembled=SimpleNamespace(
                    context_text=routes_code[:300],
                    citations=[citation],
                ),
            )

    storage = LocalArtifactStorage(tmp_path / "artifacts")
    llm = _CapturingLLM()
    svc = DocsService(
        retrieval_service=_FakeRetrieval(),
        llm=llm,
        storage=storage,
        settings=Settings(_env_file=None, artifact_storage_path=tmp_path / "artifacts"),
    )

    with session_factory() as db:
        user = User(external_id="discord:u1", username="u1", display_name="U1")
        db.add(user)
        db.flush()
        ws = Workspace(name="ws", slug="ws", owner_user_id=user.id)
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
        branch = Branch(repository_id=repo.id, name="main")
        db.add(branch)
        db.flush()

        routes_file = IndexedFile(
            repository_id=repo.id,
            branch_id=branch.id,
            commit_sha="abc12345",
            file_path="src/routes.py",
            content_sha256="a" * 64,
            language="python",
            size_bytes=len(routes_code),
            line_count=len(routes_code.splitlines()),
            status="indexed",
            chunk_count=45,
        )
        readme_file = IndexedFile(
            repository_id=repo.id,
            branch_id=branch.id,
            commit_sha="abc12345",
            file_path="README.md",
            content_sha256="b" * 64,
            language="markdown",
            size_bytes=len(readme_text),
            line_count=3,
            status="indexed",
            chunk_count=1,
        )
        db.add_all([routes_file, readme_file])
        db.flush()

        for idx in range(45):
            db.add(
                CodeChunk(
                    indexed_file_id=routes_file.id,
                    repository_id=repo.id,
                    branch_id=branch.id,
                    commit_sha="abc12345",
                    file_path="src/routes.py",
                    chunk_index=idx,
                    symbol_name=f"get_item_{idx}",
                    symbol_type="function",
                    language="python",
                    start_line=1,
                    end_line=2,
                    content=(
                        f'@router.get("/items-{idx}")\ndef get_item_{idx}():\n    return {idx}\n'
                    ),
                    content_sha256=f"{idx:064x}",
                )
            )
        db.add(
            CodeChunk(
                indexed_file_id=readme_file.id,
                repository_id=repo.id,
                branch_id=branch.id,
                commit_sha="abc12345",
                file_path="README.md",
                chunk_index=0,
                symbol_name="README.md",
                symbol_type="document",
                language="markdown",
                start_line=1,
                end_line=3,
                content=readme_text,
                content_sha256="f" * 64,
            )
        )
        db.commit()

        storage.write_bytes(
            f"repos/{repo.id}/{branch.id}/files/src/routes.py", routes_code.encode()
        )
        storage.write_bytes(f"repos/{repo.id}/{branch.id}/files/README.md", readme_text.encode())

        proposal = svc.propose_docs(
            db,
            DocsProposeParams(
                target="README.md",
                request_id="req-compact-1",
                workspace_id=ws.id,
                repository_id=repo.id,
                user_id=user.id,
            ),
        )

    assert "Discovery Summary:" in llm.captured_user_prompt
    summary_json_text = llm.captured_user_prompt.split("Discovery Summary:\n", 1)[1].split(
        "\n\nRetrieved Context:", 1
    )[0]
    prompt_summary = json.loads(summary_json_text)
    assert len(prompt_summary["routes"]) == 5
    assert prompt_summary["routes_total"] == 45
    assert len(prompt_summary["symbol_links"]) == 3
    assert prompt_summary["symbol_links_total"] == 45
    assert prompt_summary["truncated"] is True

    assert len(proposal.discovery["routes"]) == 45
    assert len(proposal.discovery["symbol_links"]) == 45
    artifact_discovery = json.loads(
        storage.read_bytes("docs/req-compact-1/discovery.json").decode("utf-8")
    )
    assert len(artifact_discovery["routes"]) == 45
    assert len(artifact_discovery["symbol_links"]) == 45


def test_docs_service_append_markdown_fallback_builds_valid_diff(tmp_path: Path) -> None:
    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    readme_text = "# Demo\n\nInitial README.\n"
    route_code = '@router.get("/ping")\ndef ping():\n    return "ok"\n'

    citation = ChunkCitation(
        chunk_id="c1",
        repository="acme/demo",
        branch="main",
        commit_sha="abc12345",
        file_path="src/routes.py",
        symbol_name="ping",
        symbol_type="function",
        start_line=1,
        end_line=3,
        score=0.9,
    )

    class _FakeRetrieval:
        def search(self, query: str, **kwargs: object) -> SimpleNamespace:
            return SimpleNamespace(
                results=[SimpleNamespace(chunk_id="c1")],
                assembled=SimpleNamespace(context_text=route_code, citations=[citation]),
            )

    llm = DeterministicLLMAdapter(
        scripted_responses=[
            json.dumps(
                {
                    "append_markdown": "## API\n\nAdded `GET /ping` endpoint.",
                    "summary": "Document /ping endpoint",
                }
            )
        ]
    )
    storage = LocalArtifactStorage(tmp_path / "artifacts")
    svc = DocsService(
        retrieval_service=_FakeRetrieval(),
        llm=llm,
        storage=storage,
        settings=Settings(_env_file=None, artifact_storage_path=tmp_path / "artifacts"),
    )

    with session_factory() as db:
        user = User(external_id="discord:u2", username="u2", display_name="U2")
        db.add(user)
        db.flush()
        ws = Workspace(name="ws2", slug="ws2", owner_user_id=user.id)
        db.add(ws)
        db.flush()
        repo = Repository(
            workspace_id=ws.id,
            provider="github",
            owner="acme",
            name="demo2",
            full_name="acme/demo2",
            default_branch="main",
        )
        db.add(repo)
        db.flush()
        branch = Branch(repository_id=repo.id, name="main")
        db.add(branch)
        db.flush()

        routes_file = IndexedFile(
            repository_id=repo.id,
            branch_id=branch.id,
            commit_sha="abc12345",
            file_path="src/routes.py",
            content_sha256="a" * 64,
            language="python",
            size_bytes=len(route_code),
            line_count=3,
            status="indexed",
            chunk_count=1,
        )
        readme_file = IndexedFile(
            repository_id=repo.id,
            branch_id=branch.id,
            commit_sha="abc12345",
            file_path="README.md",
            content_sha256="b" * 64,
            language="markdown",
            size_bytes=len(readme_text),
            line_count=3,
            status="indexed",
            chunk_count=1,
        )
        db.add_all([routes_file, readme_file])
        db.flush()
        db.add(
            CodeChunk(
                indexed_file_id=readme_file.id,
                repository_id=repo.id,
                branch_id=branch.id,
                commit_sha="abc12345",
                file_path="README.md",
                chunk_index=0,
                symbol_name="README.md",
                symbol_type="document",
                language="markdown",
                start_line=1,
                end_line=3,
                content=readme_text,
                content_sha256="b" * 64,
            )
        )
        db.commit()

        storage.write_bytes(f"repos/{repo.id}/{branch.id}/files/README.md", readme_text.encode())
        storage.write_bytes(f"repos/{repo.id}/{branch.id}/files/src/routes.py", route_code.encode())

        proposal = svc.propose_docs(
            db,
            DocsProposeParams(
                target="README.md",
                request_id="req-append-1",
                workspace_id=ws.id,
                repository_id=repo.id,
                user_id=user.id,
            ),
        )

    assert proposal.status == "awaiting_approval"
    assert proposal.touched_files == ["README.md"]
    assert "GET /ping" in proposal.proposed_diff
    assert "src/routes.py#L1-L3" in proposal.proposed_diff


def test_docs_service_rejects_malformed_json_and_unbalanced_fences_and_sanitizes_citations(
    tmp_path: Path,
) -> None:
    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    readme_text = "# Demo\n\nInitial README.\n"
    route_code = '@router.get("/ping")\ndef ping():\n    return "ok"\n'

    citation = ChunkCitation(
        chunk_id="c1",
        repository="acme/demo",
        branch="main",
        commit_sha="abc12345",
        file_path="src/routes.py",
        symbol_name="ping",
        symbol_type="function",
        start_line=1,
        end_line=3,
        score=0.9,
    )

    class _FakeRetrieval:
        def search(self, query: str, **kwargs: object) -> SimpleNamespace:
            return SimpleNamespace(
                results=[SimpleNamespace(chunk_id="c1")],
                assembled=SimpleNamespace(context_text=route_code, citations=[citation]),
            )

    llm = DeterministicLLMAdapter(
        scripted_responses=[
            "",
            '```json\n{"append_markdown": "truncated',
            json.dumps({"append_markdown": "## API\n```python\nprint('unclosed')"}),
            json.dumps(
                {
                    "append_markdown": (
                        "## API\n\nSee `does/not/exist.js#L9` and `implementation.md`."
                    ),
                    "summary": "Document API",
                }
            ),
        ]
    )
    storage = LocalArtifactStorage(tmp_path / "artifacts")
    svc = DocsService(
        retrieval_service=_FakeRetrieval(),
        llm=llm,
        storage=storage,
        settings=Settings(_env_file=None, artifact_storage_path=tmp_path / "artifacts"),
    )

    with session_factory() as db:
        user = User(external_id="discord:u3", username="u3", display_name="U3")
        db.add(user)
        db.flush()
        ws = Workspace(name="ws3", slug="ws3", owner_user_id=user.id)
        db.add(ws)
        db.flush()
        repo = Repository(
            workspace_id=ws.id,
            provider="github",
            owner="acme",
            name="demo3",
            full_name="acme/demo3",
            default_branch="main",
        )
        db.add(repo)
        db.flush()
        branch = Branch(repository_id=repo.id, name="main")
        db.add(branch)
        db.flush()

        routes_file = IndexedFile(
            repository_id=repo.id,
            branch_id=branch.id,
            commit_sha="abc12345",
            file_path="src/routes.py",
            content_sha256="a" * 64,
            language="python",
            size_bytes=len(route_code),
            line_count=3,
            status="indexed",
            chunk_count=1,
        )
        readme_file = IndexedFile(
            repository_id=repo.id,
            branch_id=branch.id,
            commit_sha="abc12345",
            file_path="README.md",
            content_sha256="b" * 64,
            language="markdown",
            size_bytes=len(readme_text),
            line_count=3,
            status="indexed",
            chunk_count=1,
        )
        db.add_all([routes_file, readme_file])
        db.flush()
        db.add(
            CodeChunk(
                indexed_file_id=readme_file.id,
                repository_id=repo.id,
                branch_id=branch.id,
                commit_sha="abc12345",
                file_path="README.md",
                chunk_index=0,
                symbol_name="README.md",
                symbol_type="document",
                language="markdown",
                start_line=1,
                end_line=3,
                content=readme_text,
                content_sha256="b" * 64,
            )
        )
        db.commit()

        storage.write_bytes(f"repos/{repo.id}/{branch.id}/files/README.md", readme_text.encode())
        storage.write_bytes(f"repos/{repo.id}/{branch.id}/files/src/routes.py", route_code.encode())

        # 0. Empty LLM output is rejected
        with pytest.raises(ValidationError, match="valid unified_diff or append_markdown"):
            svc.propose_docs(
                db,
                DocsProposeParams(
                    target="README.md",
                    request_id="req-empty-1",
                    workspace_id=ws.id,
                    repository_id=repo.id,
                    user_id=user.id,
                ),
            )

        # 1. Truncated/malformed JSON uses deterministic grounded fallback (never raw JSON)
        fallback_prop = svc.propose_docs(
            db,
            DocsProposeParams(
                target="README.md",
                request_id="req-malformed-1",
                workspace_id=ws.id,
                repository_id=repo.id,
                user_id=user.id,
            ),
        )
        assert fallback_prop.status == "awaiting_approval"
        assert "```json" not in fallback_prop.proposed_diff
        assert '"append_markdown"' not in fallback_prop.proposed_diff
        assert "src/routes.py#L1-L3" in fallback_prop.proposed_diff

        # 2. Unbalanced fence is rejected instead of auto-closed
        with pytest.raises(ValidationError, match="unbalanced fenced code block"):
            svc.propose_docs(
                db,
                DocsProposeParams(
                    target="README.md",
                    request_id="req-fence-1",
                    workspace_id=ws.id,
                    repository_id=repo.id,
                    user_id=user.id,
                ),
            )

        # 3. Non-indexed citation paths are stripped and replaced with verified Sources
        proposal = svc.propose_docs(
            db,
            DocsProposeParams(
                target="README.md",
                request_id="req-sanitize-1",
                workspace_id=ws.id,
                repository_id=repo.id,
                user_id=user.id,
            ),
        )
        assert proposal.status == "awaiting_approval"
        assert "does/not/exist.js" not in proposal.proposed_diff
        assert "implementation.md" not in proposal.proposed_diff
        assert "src/routes.py#L1-L3" in proposal.proposed_diff


def test_parse_docs_json_handles_nested_braces_in_route_paths() -> None:
    raw = (
        "Here is the JSON:\n```json\n"
        '{"append_markdown": "Use `GET /jobs/{job_id}`", "summary": "ok"}\n```'
    )
    parsed = _parse_docs_json(raw)
    assert parsed["append_markdown"] == "Use `GET /jobs/{job_id}`"
    assert parsed["summary"] == "ok"


def test_assemble_context_trims_oversized_first_chunk_to_preserve_citations() -> None:
    large_chunk = RetrievedChunk(
        chunk_id="c-big",
        repository_id="r1",
        repo_full_name="acme/demo",
        branch_id="b1",
        branch_name="main",
        commit_sha="abc12345",
        file_path="src/big.py",
        symbol_name="big_fn",
        symbol_type="function",
        language="python",
        start_line=1,
        end_line=200,
        content="x = 1\n" * 500,
        score=0.9,
        source_mode="hybrid",
    )
    assembled = assemble_context([large_chunk], char_budget=1000)
    assert len(assembled.citations) == 1
    assert assembled.citations[0].file_path == "src/big.py"
    assert "... (truncated)" in assembled.context_text


def test_validate_docs_diff_does_not_accept_target_doc_as_only_citation() -> None:
    diff = (
        "--- a/README.md\n"
        "+++ b/README.md\n"
        "@@ -1,2 +1,3 @@\n"
        " # Demo\n"
        " Text.\n"
        "+## Documentation Sync Notes (`README.md`)\n"
    )
    res = validate_docs_diff(
        diff,
        indexed_files={"README.md": "# Demo\nText.\n"},
        require_citations=True,
    )
    assert res.valid is False
    assert any("grounded source citations" in err for err in res.errors)
