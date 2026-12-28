"""Baseline model versioning registry for Milestone 10."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal

from difflore.fix.classifier import BaselineBugClassifier, ClassificationResult


@dataclass(frozen=True)
class ModelVersionRecord:
    """Versioned model metadata tracked in the registry."""

    version: str
    model_type: Literal["baseline"]
    provider: str = "local"
    notes: str | None = None
    metrics: dict[str, Any] | None = None


@dataclass(frozen=True)
class RoutedClassification:
    """Classification result with model version attribution."""

    result: ClassificationResult
    served_by_version: str


class ModelRegistry:
    """Tracks baseline model versions and supports rollback without data migration."""

    def __init__(
        self,
        *,
        active_version: str = "v1.0.0-baseline",
        fallback_version: str = "v1.0.0-baseline",
    ) -> None:
        self.active_version = active_version
        self.fallback_version = fallback_version
        self.versions: dict[str, ModelVersionRecord] = {
            fallback_version: ModelVersionRecord(
                version=fallback_version,
                model_type="baseline",
                notes="Built-in deterministic baseline classifier",
            )
        }
        self._baseline = BaselineBugClassifier()

    def register_version(self, record: ModelVersionRecord) -> None:
        """Register or update a baseline model version in the registry."""
        self.versions[record.version] = record

    def rollback_to_baseline(self) -> str:
        """Switch active_version back to fallback_version without data migration."""
        self.active_version = self.fallback_version
        return self.active_version

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "active_version": self.active_version,
            "fallback_version": self.fallback_version,
            "versions": {k: asdict(v) for k, v in self.versions.items()},
        }
        path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> ModelRegistry:
        data = json.loads(path.read_text(encoding="utf-8"))
        reg = cls(
            active_version=str(data.get("active_version", "v1.0.0-baseline")),
            fallback_version=str(data.get("fallback_version", "v1.0.0-baseline")),
        )
        for ver, raw_rec in data.get("versions", {}).items():
            reg.versions[ver] = ModelVersionRecord(**raw_rec)
        return reg

    def classify(self, error_log: str) -> RoutedClassification:
        """Classify an error log using the active baseline version (or fallback)."""
        served = (
            self.active_version if self.active_version in self.versions else self.fallback_version
        )
        return RoutedClassification(
            result=self._baseline.classify(error_log),
            served_by_version=served,
        )
