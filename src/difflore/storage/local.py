"""Local mounted filesystem artifact storage implementation."""

from __future__ import annotations

import os
from pathlib import Path, PurePosixPath

from difflore.core.errors import NotFoundError, ValidationError


class LocalArtifactStorage:
    """Stores artifacts under a mounted local directory with strict traversal checks."""

    def __init__(self, root_path: Path | str) -> None:
        self.root_path = Path(root_path).resolve()
        self.root_path.mkdir(parents=True, exist_ok=True)

    def _resolve_safe_path(self, relative_path: str) -> Path:
        if not relative_path or not relative_path.strip():
            raise ValidationError("Artifact path must not be empty")

        normalized = relative_path.replace("\\", "/")
        posix = PurePosixPath(normalized)
        if posix.is_absolute() or ".." in posix.parts:
            raise ValidationError(
                "Invalid artifact path: traversal outside storage root is forbidden",
                details={"path": relative_path},
            )

        candidate = self.root_path.joinpath(*posix.parts)
        resolved = Path(os.path.realpath(candidate))
        root_real = Path(os.path.realpath(self.root_path))

        try:
            resolved.relative_to(root_real)
        except ValueError as exc:
            raise ValidationError(
                "Invalid artifact path: resolved target escapes storage root",
                details={"path": relative_path},
            ) from exc

        return resolved

    def write_bytes(self, relative_path: str, data: bytes) -> str:
        target = self._resolve_safe_path(relative_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return relative_path.replace("\\", "/")

    def read_bytes(self, relative_path: str) -> bytes:
        target = self._resolve_safe_path(relative_path)
        if not target.is_file():
            raise NotFoundError(
                "Artifact not found",
                details={"path": relative_path},
            )
        return target.read_bytes()

    def exists(self, relative_path: str) -> bool:
        target = self._resolve_safe_path(relative_path)
        return target.is_file()

    def health_check(self) -> bool:
        self.root_path.mkdir(parents=True, exist_ok=True)
        probe = self.root_path / ".health_probe"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        return True
