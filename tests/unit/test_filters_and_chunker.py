"""Unit tests for file filtering and Tree-sitter semantic/fallback chunking."""

from __future__ import annotations

from pathlib import Path

import pytest

from difflore.core.errors import ValidationError
from difflore.rag.chunker import chunk_file
from difflore.rag.filters import detect_language, should_ignore_path
from difflore.rag.git_workspace import validate_clone_url

pytestmark = pytest.mark.unit


def test_should_ignore_vendored_secrets_binaries_and_oversized() -> None:
    assert should_ignore_path(Path("node_modules/pkg/index.js"), max_size_bytes=10_000) == (
        True,
        "ignored_dir:node_modules",
    )
    assert should_ignore_path(Path(".venv/lib/site.py"), max_size_bytes=10_000) == (
        True,
        "ignored_dir:.venv",
    )
    assert should_ignore_path(Path("package-lock.json"), max_size_bytes=10_000) == (
        True,
        "generated_file",
    )
    assert should_ignore_path(Path(".env"), max_size_bytes=10_000) == (True, "secret_file")
    assert should_ignore_path(Path(".env.production"), max_size_bytes=10_000) == (
        True,
        "secret_file",
    )
    assert should_ignore_path(Path("keys/server.pem"), max_size_bytes=10_000) == (
        True,
        "secret_file",
    )
    assert should_ignore_path(Path(".env.example"), max_size_bytes=10_000) == (False, None)
    assert should_ignore_path(Path("assets/logo.png"), max_size_bytes=10_000) == (
        True,
        "binary_extension",
    )
    assert should_ignore_path(
        Path("data/blob.dat"), max_size_bytes=10_000, sample_bytes=b"abc\x00def"
    ) == (True, "binary_content")
    assert should_ignore_path(Path("big.py"), max_size_bytes=100, file_size=500) == (
        True,
        "oversized_file",
    )
    assert should_ignore_path(Path("src/app.py"), max_size_bytes=10_000, file_size=120) == (
        False,
        None,
    )


def test_chunk_python_class_method_function_and_tests() -> None:
    source = (
        b"import os\n"
        b"from pathlib import Path\n\n"
        b"class Greeter:\n"
        b"    def hello(self, name: str) -> str:\n"
        b"        return f'hi {name}'\n\n"
        b"def top_fn() -> int:\n"
        b"    return 42\n"
    )

    chunks = chunk_file(Path("src/greeter.py"), source)
    names = [c.symbol_name for c in chunks]
    assert names == ["Greeter", "Greeter.hello", "top_fn"]
    assert chunks[0].symbol_type == "class"
    assert chunks[1].symbol_type == "method"
    assert chunks[1].parent_index == 0
    assert chunks[2].symbol_type == "function"
    assert chunks[1].start_line == 5
    assert chunks[1].end_line == 6
    assert "import os" in chunks[0].imports

    test_source = b"def test_smoke():\n    assert True\n"
    test_chunks = chunk_file(Path("tests/test_smoke.py"), test_source)
    assert test_chunks[0].symbol_type == "test"
    assert test_chunks[0].metadata["is_test"] is True


def test_chunk_typescript_and_javascript() -> None:
    ts_source = (
        b"import { Request } from 'express';\n\n"
        b"export class Service {\n"
        b"  run(x: number): number {\n"
        b"    return x + 1;\n"
        b"  }\n"
        b"}\n\n"
        b"export const helper = (v: string) => v.trim();\n"
    )

    chunks = chunk_file(Path("src/service.ts"), ts_source)
    assert [c.symbol_name for c in chunks] == ["Service", "Service.run", "helper"]
    assert chunks[1].parent_index == 0
    assert chunks[1].symbol_type == "method"
    assert chunks[2].symbol_type == "function"
    assert chunks[0].language == "typescript"


def test_chunk_markdown_headings_and_hierarchy() -> None:
    md_source = (
        b"# Title\n\nIntro\n\n"
        b"```bash\n# install deps\npip install x\n```\n\n"
        b"## Setup\n\nStep 1\n\n### Env\n\nVars\n\n## Usage\n\nRun\n"
    )
    chunks = chunk_file(Path("README.md"), md_source)
    assert [c.symbol_name for c in chunks] == ["Title", "Setup", "Env", "Usage"]
    assert chunks[1].parent_index == 0
    assert chunks[2].parent_index == 1
    assert chunks[3].parent_index == 0
    assert "# install deps" in chunks[0].content
    assert "## Usage" not in chunks[2].content
    assert "## Setup" not in chunks[0].content

    preamble_source = b"Intro text before heading.\n\n# Title\n\nBody\n"
    preamble_chunks = chunk_file(Path("README.md"), preamble_source)
    assert [c.symbol_name for c in preamble_chunks] == ["README (preamble)", "Title"]
    assert "# Title" not in preamble_chunks[0].content

    setext_source = b"Overview\n========\n\nDetails\n"
    setext_chunks = chunk_file(Path("GUIDE.md"), setext_source)
    assert [c.symbol_name for c in setext_chunks] == ["Overview"]


def test_validate_clone_url_rejects_option_injection_and_local_by_default() -> None:
    assert validate_clone_url("https://github.com/debkrm/Difflore.git")
    assert validate_clone_url("ssh://git@github.com/debkrm/Difflore.git")
    assert validate_clone_url("git@github.com:debkrm/Difflore.git")
    assert validate_clone_url("/tmp/local-repo", allow_local=True) == "/tmp/local-repo"

    with pytest.raises(ValidationError):
        validate_clone_url("--upload-pack=evil")
    with pytest.raises(ValidationError):
        validate_clone_url("/tmp/local-repo", allow_local=False)
    with pytest.raises(ValidationError):
        validate_clone_url("file:///etc/passwd", allow_local=False)


def test_chunk_json_yaml_and_openapi_spec() -> None:
    openapi_yaml = (
        b"openapi: 3.1.0\n"
        b"info:\n"
        b"  title: Difflore API\n"
        b"paths:\n"
        b"  /health:\n"
        b"    get:\n"
        b"      summary: Health\n"
    )
    chunks = chunk_file(Path("docs/openapi.yaml"), openapi_yaml)
    assert len(chunks) == 3
    assert all(c.symbol_type == "api_spec" for c in chunks)
    assert [c.symbol_name for c in chunks] == ["openapi", "info", "paths"]

    cfg_json = b'{\n  "name": "difflore",\n  "version": "0.1.0"\n}\n'
    cfg_chunks = chunk_file(Path("package.json"), cfg_json)
    assert all(c.symbol_type == "config" for c in cfg_chunks)
    assert [c.symbol_name for c in cfg_chunks] == ["name", "version"]


def test_chunk_text_fallback_preserves_line_ranges() -> None:
    lines = "\n".join(f"line {i}" for i in range(1, 31)).encode("utf-8")
    assert detect_language(Path("notes.txt")) == "text"
    chunks = chunk_file(
        Path("notes.txt"),
        lines,
        fallback_max_lines=15,
        fallback_overlap_lines=5,
    )
    assert len(chunks) >= 2
    assert chunks[0].start_line == 1
    assert chunks[0].end_line == 15
    assert chunks[1].start_line == 11
    assert chunks[-1].end_line == 30
