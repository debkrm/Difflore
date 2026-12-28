"""Reproducible CLI script to build the Milestone 10 curated training corpus."""

from __future__ import annotations

import json
from pathlib import Path

from difflore.eval.corpus import RepoCorpusSource, build_safe_training_corpus


def main() -> None:
    manifest = build_safe_training_corpus(
        [
            RepoCorpusSource("difflore-core", Path("src/difflore")),
            RepoCorpusSource("difflore-docs", Path("docs")),
            RepoCorpusSource("sample-py-service", Path("evals/fixtures/sample_py_service")),
        ],
        Path("evals/datasets/m10_training_corpus"),
        require_permissive_license=True,
    )
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
