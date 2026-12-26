"""File filtering, secret/binary exclusion, and language classification."""

from __future__ import annotations

import hashlib
from pathlib import Path

IGNORED_DIRS: frozenset[str] = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        ".venv",
        "venv",
        "env",
        "node_modules",
        "__pycache__",
        ".pytest_cache",
        ".ruff_cache",
        ".mypy_cache",
        ".tox",
        "dist",
        "build",
        "target",
        "vendor",
        ".next",
        ".nuxt",
        "coverage",
        "htmlcov",
    }
)

BINARY_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".webp",
        ".ico",
        ".bmp",
        ".pdf",
        ".zip",
        ".tar",
        ".gz",
        ".bz2",
        ".xz",
        ".7z",
        ".rar",
        ".exe",
        ".dll",
        ".so",
        ".dylib",
        ".bin",
        ".pyc",
        ".pyo",
        ".whl",
        ".egg",
        ".class",
        ".jar",
        ".woff",
        ".woff2",
        ".ttf",
        ".otf",
        ".eot",
        ".mp3",
        ".mp4",
        ".wav",
        ".avi",
        ".mov",
        ".sqlite",
        ".sqlite3",
        ".db",
    }
)

GENERATED_LOCKFILES: frozenset[str] = frozenset(
    {
        "package-lock.json",
        "yarn.lock",
        "pnpm-lock.yaml",
        "poetry.lock",
        "uv.lock",
        "Pipfile.lock",
        "Cargo.lock",
        "composer.lock",
        "Gemfile.lock",
    }
)

SECRET_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".pem",
        ".key",
        ".p12",
        ".pfx",
        ".crt",
        ".cer",
        ".der",
        ".jks",
        ".keystore",
    }
)

SECRET_FILENAMES: frozenset[str] = frozenset(
    {
        ".env",
        ".npmrc",
        ".pypirc",
        ".netrc",
        "id_rsa",
        "id_dsa",
        "id_ecdsa",
        "id_ed25519",
        "credentials.json",
        "secrets.json",
        "secrets.yaml",
        "secrets.yml",
    }
)

SAFE_ENV_TEMPLATES: frozenset[str] = frozenset({".env.example", ".env.template", ".env.sample"})

LANGUAGE_BY_EXTENSION: dict[str, str] = {
    ".py": "python",
    ".pyi": "python",
    ".js": "javascript",
    ".jsx": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".ts": "typescript",
    ".tsx": "tsx",
    ".md": "markdown",
    ".mdx": "markdown",
    ".json": "json",
    ".yaml": "yaml",
    ".yml": "yaml",
    ".toml": "toml",
    ".ini": "ini",
    ".cfg": "ini",
}


def compute_sha256(data: bytes) -> str:
    """Return hex-encoded SHA-256 digest of raw bytes."""
    return hashlib.sha256(data).hexdigest()


def detect_language(rel_path: Path) -> str:
    """Detect canonical language identifier from file path."""
    return LANGUAGE_BY_EXTENSION.get(rel_path.suffix.lower(), "text")


def is_test_file(rel_path: Path) -> bool:
    """Return True if path matches common unit/integration/e2e test file conventions."""
    parts = {part.lower() for part in rel_path.parts}
    name = rel_path.name.lower()
    if parts & {"tests", "test", "__tests__", "spec"}:
        return True
    return (
        name.startswith("test_")
        or name.endswith("_test.py")
        or name.endswith((".test.js", ".spec.js", ".test.ts", ".spec.ts", ".test.tsx", ".spec.tsx"))
    )


def should_ignore_path(
    rel_path: Path,
    *,
    max_size_bytes: int,
    file_size: int | None = None,
    sample_bytes: bytes | None = None,
) -> tuple[bool, str | None]:
    """Return (ignored, reason) for generated, binary, vendored, secret, or oversized files."""
    for part in rel_path.parts[:-1]:
        if part in IGNORED_DIRS:
            return True, f"ignored_dir:{part}"

    name = rel_path.name
    lower_name = name.lower()
    suffix = rel_path.suffix.lower()

    if lower_name in GENERATED_LOCKFILES or lower_name.endswith((".min.js", ".min.css", ".map")):
        return True, "generated_file"

    if lower_name not in SAFE_ENV_TEMPLATES and (
        lower_name in SECRET_FILENAMES
        or lower_name.startswith(".env.")
        or suffix in SECRET_EXTENSIONS
    ):
        return True, "secret_file"

    if suffix in BINARY_EXTENSIONS:
        return True, "binary_extension"

    if file_size is not None and file_size > max_size_bytes:
        return True, "oversized_file"

    if sample_bytes is not None and b"\x00" in sample_bytes:
        return True, "binary_content"

    return False, None
