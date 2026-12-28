"""Unit tests for Milestone 10 evaluation, safe corpus curation, and baseline registry."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from difflore.eval.benchmark import run_m10_benchmark_suite
from difflore.eval.corpus import RepoCorpusSource, build_safe_training_corpus
from difflore.eval.registry import ModelRegistry, ModelVersionRecord


@pytest.mark.unit
def test_frozen_benchmark_covers_all_six_categories() -> None:
    data = json.loads(Path("evals/datasets/m10_frozen_benchmark.json").read_text(encoding="utf-8"))
    categories = {c["category"] for c in data["cases"]}
    assert categories == {
        "code_completion",
        "architecture_question",
        "bug_report",
        "patch_generation",
        "documentation",
        "tool_use_trace",
    }


@pytest.mark.unit
def test_safe_corpus_filters_licenses_secrets_and_splits_by_repo(tmp_path: Path) -> None:
    # Repo 1: MIT, clean code + a secret file that must be filtered
    r1 = tmp_path / "repo_mit_1"
    r1.mkdir()
    (r1 / "LICENSE").write_text("MIT License\nPermission is hereby granted...", encoding="utf-8")
    (r1 / "app.py").write_text(
        "def add(a: int, b: int) -> int:\n    return a + b\n", encoding="utf-8"
    )
    (r1 / "leak.py").write_text('TOKEN = "ghp_1234567890abcdefghij1234567890"\n', encoding="utf-8")

    # Repo 2: Apache-2.0, clean
    r2 = tmp_path / "repo_apache_2"
    r2.mkdir()
    (r2 / "LICENSE").write_text("Apache License\nVersion 2.0", encoding="utf-8")
    (r2 / "util.py").write_text("def greet(name: str) -> str:\n    return name\n", encoding="utf-8")

    # Repo 3: BSD-3-Clause, clean
    r3 = tmp_path / "repo_bsd_3"
    r3.mkdir()
    (r3 / "LICENSE").write_text("BSD 3-Clause License", encoding="utf-8")
    (r3 / "math_mod.py").write_text(
        "def mul(a: int, b: int) -> int:\n    return a * b\n", encoding="utf-8"
    )

    # Repo 4: GPL-3.0 (must be rejected)
    r4 = tmp_path / "repo_gpl_rejected"
    r4.mkdir()
    (r4 / "LICENSE").write_text("GNU GENERAL PUBLIC LICENSE\nVersion 3", encoding="utf-8")
    (r4 / "gpl.py").write_text("x = 1\n", encoding="utf-8")

    # Repo 5: Unknown license (must be rejected)
    r5 = tmp_path / "repo_unknown_rejected"
    r5.mkdir()
    (r5 / "code.py").write_text("y = 2\n", encoding="utf-8")

    out_dir = tmp_path / "corpus"
    manifest = build_safe_training_corpus(
        [
            RepoCorpusSource("repo-mit-1", r1),
            RepoCorpusSource("repo-apache-2", r2),
            RepoCorpusSource("repo-bsd-3", r3),
            RepoCorpusSource("repo-gpl", r4),
            RepoCorpusSource("repo-unknown", r5),
        ],
        out_dir,
    )

    rejected_ids = {r["repo_id"] for r in manifest["rejected_license_repositories"]}
    assert rejected_ids == {"repo-gpl", "repo-unknown"}
    assert manifest["filtered_secret_files"] >= 1

    # Verify zero repository overlap across train/val/test
    train_r = set(manifest["split_repositories"]["train"])
    val_r = set(manifest["split_repositories"]["val"])
    test_r = set(manifest["split_repositories"]["test"])
    assert train_r.isdisjoint(val_r)
    assert train_r.isdisjoint(test_r)
    assert val_r.isdisjoint(test_r)

    # Verify no secret leaked into any JSONL split
    for split in ("train", "val", "test"):
        content = (out_dir / f"{split}.jsonl").read_text(encoding="utf-8")
        assert "ghp_1234567890" not in content


@pytest.mark.unit
def test_baseline_model_registry_versioning_and_rollback(tmp_path: Path) -> None:
    reg_path = tmp_path / "registry.json"
    reg = ModelRegistry(active_version="v1.0.0-baseline", fallback_version="v1.0.0-baseline")
    reg.register_version(
        ModelVersionRecord(
            version="v1.0.1-baseline-tuned-patterns",
            model_type="baseline",
            provider="local",
            notes="Updated baseline pattern weights",
        )
    )
    reg.active_version = "v1.0.1-baseline-tuned-patterns"
    reg.save(reg_path)

    loaded = ModelRegistry.load(reg_path)
    res = loaded.classify("AssertionError: expected 200, got 500")
    assert res.served_by_version == "v1.0.1-baseline-tuned-patterns"
    assert res.result.category == "assertion_test_failure"

    rolled_back = loaded.rollback_to_baseline()
    assert rolled_back == "v1.0.0-baseline"
    assert loaded.classify("AssertionError: expected 200, got 500").served_by_version == (
        "v1.0.0-baseline"
    )


@pytest.mark.unit
def test_m10_retrieval_comparison_runs_on_frozen_cases() -> None:
    suite = run_m10_benchmark_suite(
        Path("."),
        Path("evals/datasets/m10_frozen_benchmark.json"),
    )
    assert suite["missing_files"] == []
    assert suite["total_cases"] == 12

    ret = suite["retrieval_and_reranking"]
    assert set(ret["modes"].keys()) == {"vector", "lexical", "hybrid"}
    assert ret["modes"]["lexical"]["recall_at_k"] == 1.0
    assert (
        ret["reranking"]["rerank_on"]["recall_at_k"]
        >= ret["reranking"]["rerank_off"]["recall_at_k"]
    )

    prompts = suite["prompt_comparison"]
    assert (
        prompts["structured_citation_prompt"]["citation_rate"]
        > prompts["baseline_prompt"]["citation_rate"]
    )
    assert prompts["structured_citation_prompt"]["final_answer_rate"] == 1.0
    assert suite["tool_use_trace"]["pass_rate"] == 1.0
