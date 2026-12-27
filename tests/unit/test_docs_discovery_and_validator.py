"""Unit tests for M7 documentation discovery and Markdown/diff validation."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pytest

from difflore.docs.discovery import (
    discover_repository_docs,
    is_doc_file,
    reconstruct_files_from_chunks,
)
from difflore.docs.validator import validate_docs_diff
from difflore.rag.chunker import chunk_file

pytestmark = pytest.mark.unit


@dataclass
class _FakeChunk:
    file_path: str
    symbol_name: str
    symbol_type: str
    start_line: int
    end_line: int
    content: str
    chunk_index: int = 0


def test_is_doc_file_rejects_source_files_with_doc_prefixes() -> None:
    assert is_doc_file("README.md") is True
    assert is_doc_file("docs/api.md") is True
    assert is_doc_file("README") is True
    assert is_doc_file("api.py") is False
    assert is_doc_file("src/api.py") is False
    assert is_doc_file("api_keys.py") is False
    assert is_doc_file("usage.py") is False
    assert is_doc_file("readme.py") is False


def test_discover_routes_schemas_links_and_table_staleness() -> None:
    chunks = [
        _FakeChunk(
            file_path="src/api/router.py",
            symbol_name="v1_router",
            symbol_type="module",
            start_line=1,
            end_line=6,
            content=(
                "from fastapi import APIRouter\n"
                "from api import routes\n"
                'v1_router = APIRouter(prefix="/api/v1")\n'
                "v1_router.include_router(routes.router)\n"
            ),
        ),
        _FakeChunk(
            file_path="src/api/routes.py",
            symbol_name="list_items",
            symbol_type="function",
            start_line=1,
            end_line=8,
            content=(
                "from fastapi import APIRouter\n"
                "router = APIRouter()\n\n"
                '@router.get("/items", response_model=ItemListResponse)\n'
                "def list_items() -> ItemListResponse:\n"
                "    return ItemListResponse(items=[])\n"
            ),
        ),
        _FakeChunk(
            file_path="src/api/schemas.py",
            symbol_name="ItemListResponse",
            symbol_type="class",
            start_line=1,
            end_line=3,
            content="class ItemListResponse(BaseModel):\n    items: list[str]\n",
        ),
        _FakeChunk(
            file_path="tests/test_routes.py",
            symbol_name="test_list_items",
            symbol_type="function",
            start_line=1,
            end_line=4,
            content=(
                "from src.api.routes import list_items\n"
                "def test_list_items():\n"
                "    assert list_items()\n"
            ),
        ),
        _FakeChunk(
            file_path="README.md",
            symbol_name="README.md",
            symbol_type="document",
            start_line=1,
            end_line=9,
            content=(
                "# Demo Service\n\n"
                "## API Endpoints\n\n"
                "| Method | Path | Description |\n"
                "| --- | --- | --- |\n"
                "| GET | /api/v1/legacy-items | Old endpoint |\n"
            ),
        ),
    ]

    report = discover_repository_docs(chunks)
    assert len(report.routes) == 1
    assert report.routes[0].method == "GET"
    assert report.routes[0].full_path == "/api/v1/items"
    assert report.routes[0].response_model == "ItemListResponse"

    assert len(report.schemas) == 1
    assert report.schemas[0].name == "ItemListResponse"
    assert report.schemas[0].fields == ["items: list[str]"]

    links_by_name = {link.symbol_name: link for link in report.symbol_links}
    assert "list_items" in links_by_name
    assert links_by_name["list_items"].test_refs == ["tests/test_routes.py"]
    assert links_by_name["list_items"].doc_refs == []

    assert "GET /api/v1/items" in report.missing_routes
    assert "GET /api/v1/legacy-items" in report.stale_routes
    assert "ItemListResponse" in report.missing_schemas
    assert "Testing" in report.missing_sections


def test_reconstruct_multi_section_readme_preserves_blank_lines_for_validation() -> None:
    readme_text = (
        "# Project\n"
        "\n"
        "Intro paragraph.\n"
        "\n"
        "## Architecture\n"
        "\n"
        "Details here.\n"
        "\n"
        "## Local Development\n"
        "\n"
        "Run pytest.\n"
    )
    chunk_candidates = chunk_file(Path("README.md"), readme_text.encode("utf-8"))
    fake_chunks = [
        _FakeChunk(
            file_path="README.md",
            symbol_name=c.symbol_name,
            symbol_type=c.symbol_type,
            start_line=c.start_line,
            end_line=c.end_line,
            content=c.content,
            chunk_index=idx,
        )
        for idx, c in enumerate(chunk_candidates)
    ]
    reconstructed = reconstruct_files_from_chunks(fake_chunks)
    assert reconstructed["README.md"] == readme_text

    later_section_diff = (
        "--- a/README.md\n"
        "+++ b/README.md\n"
        "@@ -9,3 +9,4 @@\n"
        " ## Local Development\n"
        " \n"
        " Run pytest.\n"
        "+See `src/app.py#L1`.\n"
    )
    reconstructed["src/app.py"] = "def main():\n    pass\n"
    res = validate_docs_diff(
        later_section_diff,
        indexed_files=reconstructed,
        require_citations=True,
    )
    assert res.valid is True, res.errors


def test_validate_docs_diff_accepts_valid_markdown_with_citations() -> None:
    indexed = {
        "README.md": "# Demo\n\nOld text.\n",
        "src/api/routes.py": "def list_items():\n    pass\n",
    }
    diff = (
        "--- a/README.md\n"
        "+++ b/README.md\n"
        "@@ -1,3 +1,6 @@\n"
        " # Demo\n"
        " \n"
        "-Old text.\n"
        "+## API Endpoints\n"
        "+\n"
        "+- `GET /api/v1/items` (see `src/api/routes.py#L1`)\n"
    )
    res = validate_docs_diff(diff, indexed_files=indexed, require_citations=True)
    assert res.valid is True
    assert res.errors == []
    assert res.touched_files == ["README.md"]


def test_validate_docs_diff_rejects_non_doc_files_bad_markdown_and_hallucinated_citations() -> None:
    indexed = {
        "src/api.py": "x = 1\n",
        "README.md": "# Demo\n",
    }
    non_doc_diff = "--- a/src/api.py\n+++ b/src/api.py\n@@ -1 +1 @@\n-x = 1\n+x = 2\n"
    res_non_doc = validate_docs_diff(non_doc_diff, indexed_files=indexed)
    assert res_non_doc.valid is False
    assert any("only modify documentation files" in err for err in res_non_doc.errors)

    bad_md_diff = (
        "--- a/README.md\n"
        "+++ b/README.md\n"
        "@@ -1 +1,6 @@\n"
        " # Demo\n"
        "+#NoSpaceHeading\n"
        "+[broken]()\n"
        "+See `does/not/exist.py#L99`\n"
        "+```python\n"
        "+print('unclosed')\n"
    )
    res_bad_md = validate_docs_diff(bad_md_diff, indexed_files=indexed, require_citations=True)
    assert res_bad_md.valid is False
    assert any("heading missing space" in err for err in res_bad_md.errors)
    assert any("empty markdown link" in err for err in res_bad_md.errors)
    assert any("unbalanced fenced code block" in err for err in res_bad_md.errors)
    assert any("does not exist in indexed repository" in err for err in res_bad_md.errors)


def test_discover_mounted_routes_from_real_chunk_file_output_and_custom_router_name() -> None:
    router_src = (
        "from fastapi import APIRouter\n"
        "from api import items\n\n"
        'v1_router = APIRouter(prefix="/api/v1")\n\n'
        '@v1_router.get("/info", response_model=ApiInfoResponse)\n'
        "def api_info() -> ApiInfoResponse:\n"
        "    return ApiInfoResponse()\n\n"
        "v1_router.include_router(items.router)\n"
    )
    items_src = (
        "from fastapi import APIRouter\n\n"
        "custom_router = APIRouter()\n\n"
        '@custom_router.get("/items")\n'
        "def list_items() -> list[str]:\n"
        "    return []\n"
    )
    # Note: v1_router.include_router(items.router) resolves module `api.items`
    all_chunks = []
    for rel_path, src in (
        ("src/api/router.py", router_src),
        ("src/api/items.py", items_src),
    ):
        for idx, c in enumerate(chunk_file(Path(rel_path), src.encode("utf-8"))):
            all_chunks.append(
                _FakeChunk(
                    file_path=rel_path,
                    symbol_name=c.symbol_name,
                    symbol_type=c.symbol_type,
                    start_line=c.start_line,
                    end_line=c.end_line,
                    content=c.content,
                    chunk_index=idx,
                )
            )

    report = discover_repository_docs(all_chunks)
    discovered = {(r.method, r.full_path, r.handler_name) for r in report.routes}
    assert ("GET", "/api/v1/info", "api_info") in discovered
    assert ("GET", "/api/v1/items", "list_items") in discovered
