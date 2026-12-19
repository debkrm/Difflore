"""Artifact storage interface for Difflore."""

from __future__ import annotations

from typing import Protocol


class ArtifactStorage(Protocol):
    """Abstract storage interface so local volume and future S3 adapters are interchangeable."""

    def write_bytes(self, relative_path: str, data: bytes) -> str:
        """Persist bytes at relative_path and return the stored artifact reference."""

    def read_bytes(self, relative_path: str) -> bytes:
        """Read bytes from relative_path."""

    def exists(self, relative_path: str) -> bool:
        """Return True if an artifact exists at relative_path."""

    def health_check(self) -> bool:
        """Verify storage root is accessible and writable."""
