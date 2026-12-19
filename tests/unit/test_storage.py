"""Unit tests for LocalArtifactStorage and path traversal protections."""

from __future__ import annotations

from pathlib import Path

import pytest

from difflore.core.errors import NotFoundError, ValidationError
from difflore.storage.local import LocalArtifactStorage

pytestmark = pytest.mark.unit


def test_local_artifact_storage_write_read_and_health(tmp_path: Path) -> None:
    storage = LocalArtifactStorage(tmp_path / "artifacts")
    ref = storage.write_bytes("jobs/123/output.txt", b"hello artifact")
    assert ref == "jobs/123/output.txt"
    assert storage.exists(ref) is True
    assert storage.read_bytes(ref) == b"hello artifact"
    assert storage.health_check() is True


@pytest.mark.parametrize(
    "bad_path",
    [
        "",
        "   ",
        "/etc/passwd",
        "../secret.txt",
        "jobs/../../outside.txt",
    ],
)
def test_local_artifact_storage_rejects_traversal_and_absolute_paths(
    tmp_path: Path, bad_path: str
) -> None:
    storage = LocalArtifactStorage(tmp_path / "artifacts")
    with pytest.raises(ValidationError):
        storage.write_bytes(bad_path, b"nope")


def test_local_artifact_storage_missing_file_raises_not_found(tmp_path: Path) -> None:
    storage = LocalArtifactStorage(tmp_path / "artifacts")
    with pytest.raises(NotFoundError):
        storage.read_bytes("missing/file.json")
