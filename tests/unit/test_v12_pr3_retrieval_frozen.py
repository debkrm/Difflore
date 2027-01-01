"""Unit tests for v1.2 PR 3 expanded frozen retrieval benchmark and runner defaults."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from difflore.eval.rerank_experiment import run_pr3_rerank_experiment
from difflore.eval.retrieval_experiment import load_retrieval_experiment_cases
from difflore.rag.embeddings import HashEmbeddingAdapter
from difflore.rag.eval import build_repo_chunks_for_eval
from difflore.rag.retrieval import SimpleLexicalReranker

pytestmark = pytest.mark.unit


def test_m12_frozen_retrieval_dataset_integrity_and_disjoint_from_dev() -> None:
    dev_path = Path("evals/datasets/m11_retrieval_dev.json")
    frozen_path = Path("evals/datasets/m12_retrieval_frozen.json")
    m10_path = Path("evals/datasets/m10_frozen_benchmark.json")

    frozen_raw = json.loads(frozen_path.read_text(encoding="utf-8"))
    assert frozen_raw["split"] == "frozen_test"
    assert frozen_raw["version"] == "1.2.0"

    dev_cases = load_retrieval_experiment_cases(dev_path)
    frozen_cases = load_retrieval_experiment_cases(frozen_path)
    m10_cases = load_retrieval_experiment_cases(m10_path)

    # Backward compatibility: m10_frozen_benchmark.json retains its 2 architecture cases
    assert len(m10_cases) == 2

    # Expanded frozen retrieval benchmark has 30 cases across 5 categories
    counts: dict[str, int] = {}
    for case in frozen_cases:
        counts[case["category"]] = counts.get(case["category"], 0) + 1
        assert case["query"].strip()
        assert case["expected_files"]
        for rel in case["expected_files"]:
            assert Path(rel).is_file(), f"Missing frozen expected file: {rel}"

    assert counts == {
        "architecture": 6,
        "exact_symbol_lookup": 6,
        "error_message_lookup": 6,
        "cross_file_data_flow": 6,
        "documentation": 6,
    }

    # Strict disjointness from development retrieval split
    dev_queries = {c["query"].strip().lower() for c in dev_cases}
    frozen_queries = {c["query"].strip().lower() for c in frozen_cases}
    assert dev_queries.isdisjoint(frozen_queries)

    dev_files = {f for c in dev_cases for f in c["expected_files"]}
    frozen_files = {f for c in frozen_cases for f in c["expected_files"]}
    assert dev_files.isdisjoint(frozen_files)

    dev_symbols = {s for c in dev_cases for s in c["expected_symbols"]}
    frozen_symbols = {s for c in frozen_cases for s in c["expected_symbols"]}
    assert dev_symbols.isdisjoint(frozen_symbols)

    # Every expected symbol exists in indexed repository chunks for its expected files
    chunks = build_repo_chunks_for_eval(Path("."))
    symbols_by_file: dict[str, set[str]] = {}
    for chunk in chunks:
        symbols_by_file.setdefault(chunk.file_path, set()).add(chunk.symbol_name)

    for case in frozen_cases:
        available_symbols: set[str] = set()
        for fp in case["expected_files"]:
            assert fp in symbols_by_file, f"Expected file not indexed for eval: {fp}"
            available_symbols |= symbols_by_file[fp]
        for sym in case["expected_symbols"]:
            assert sym in available_symbols, (
                f"Expected symbol {sym!r} missing in {case['expected_files']} for {case['id']}"
            )


def test_pr3_rerank_experiment_reports_five_frozen_categories() -> None:
    report = run_pr3_rerank_experiment(
        Path("."),
        dev_dataset_path=Path("evals/datasets/m11_retrieval_dev.json"),
        frozen_dataset_path=Path("evals/datasets/m12_retrieval_frozen.json"),
        embedder=HashEmbeddingAdapter(dimension=64),
        reranker=SimpleLexicalReranker(),
        candidate_pool_sizes=(16,),
        top_k=8,
        warmup_queries=0,
        latency_budget_ms=500.0,
    )
    frozen = report["frozen_confirmation"]
    assert frozen["cases"] == 30
    expected_categories = {
        "architecture",
        "exact_symbol_lookup",
        "error_message_lookup",
        "cross_file_data_flow",
        "documentation",
    }
    assert set(frozen["baseline"]["by_category"].keys()) == expected_categories
    assert set(frozen["reranked"]["by_category"].keys()) == expected_categories
    for cat in expected_categories:
        assert frozen["baseline"]["by_category"][cat]["count"] == 6
        assert frozen["reranked"]["by_category"][cat]["count"] == 6

    gate = report["acceptance_gate"]
    assert gate["improves_dev_quality"] is True
    assert gate["within_latency_budget"] is True
    assert gate["dev_gate_passed"] is True
    assert gate["frozen_confirmed"] is True
    assert gate["adopted"] is True

    # Tight latency budget must block adoption even when expanded frozen confirmation passes
    tight_report = run_pr3_rerank_experiment(
        Path("."),
        dev_dataset_path=Path("evals/datasets/m11_retrieval_dev.json"),
        frozen_dataset_path=Path("evals/datasets/m12_retrieval_frozen.json"),
        embedder=HashEmbeddingAdapter(dimension=64),
        reranker=SimpleLexicalReranker(),
        candidate_pool_sizes=(16,),
        top_k=8,
        warmup_queries=0,
        latency_budget_ms=0.0001,
    )
    tight_gate = tight_report["acceptance_gate"]
    assert tight_gate["improves_dev_quality"] is True
    assert tight_gate["within_latency_budget"] is False
    assert tight_gate["dev_gate_passed"] is False
    assert tight_gate["frozen_confirmed"] is True
    assert tight_gate["adopted"] is False


def test_experiment_runners_default_to_expanded_frozen_dataset() -> None:
    for script in (
        "scripts/run_bge_retrieval_experiment.py",
        "scripts/run_cross_encoder_rerank_experiment.py",
    ):
        proc = subprocess.run(
            [sys.executable, script, "--help"],
            capture_output=True,
            text=True,
            check=True,
        )
        assert "m12_retrieval_frozen.json" in proc.stdout
