"""Unit tests for PR 2 retrieval strategies, dev dataset integrity, and BGE experiment."""

from __future__ import annotations

import json
import sys
import types
import uuid
from pathlib import Path
from typing import Any

import pytest
from qdrant_client import QdrantClient

from difflore.core.errors import ValidationError
from difflore.db.models import CodeChunk
from difflore.eval.retrieval_experiment import (
    bootstrap_ci,
    load_retrieval_experiment_cases,
    run_pr2_retrieval_experiment,
)
from difflore.rag.embeddings import (
    BGE_QUERY_INSTRUCTION,
    HashEmbeddingAdapter,
    SentenceTransformersEmbeddingAdapter,
)
from difflore.rag.qdrant_store import QdrantChunkStore

pytestmark = pytest.mark.unit


def _make_chunk(
    *,
    repo_id: uuid.UUID,
    branch_id: uuid.UUID,
    file_path: str,
    symbol_name: str,
    content: str,
) -> CodeChunk:
    return CodeChunk(
        id=uuid.uuid4(),
        indexed_file_id=uuid.uuid4(),
        repository_id=repo_id,
        branch_id=branch_id,
        commit_sha="abc123",
        file_path=file_path,
        chunk_index=0,
        symbol_name=symbol_name,
        symbol_type="function",
        language="python",
        start_line=1,
        end_line=10,
        content=content,
        content_sha256="deadbeef",
        imports_json=[],
        related_symbols_json=[],
        metadata_json={},
    )


def test_qdrant_search_strategies_weighted_and_bm25_rescore() -> None:
    repo_id = uuid.uuid4()
    branch_id = uuid.uuid4()
    client = QdrantClient(":memory:")
    store = QdrantChunkStore(client, collection_name="test_pr2_strategies", embedding_dimension=4)

    c_bm25_top = _make_chunk(
        repo_id=repo_id,
        branch_id=branch_id,
        file_path="src/a.py",
        symbol_name="fn_a",
        content="token_alpha token_alpha token_alpha",
    )
    c_vec_top = _make_chunk(
        repo_id=repo_id,
        branch_id=branch_id,
        file_path="src/b.py",
        symbol_name="fn_b",
        content="token_alpha semantic match",
    )
    # Orthogonal vector for c_bm25_top, aligned vector for c_vec_top
    store.upsert_chunks(
        [c_bm25_top, c_vec_top],
        [[0.0, 1.0, 0.0, 0.0], [1.0, 0.0, 0.0, 0.0]],
        repo_full_name="debkrm/difflore",
        branch_names={str(branch_id): "main"},
    )

    q_vec = [1.0, 0.0, 0.0, 0.0]

    bm25_hits = store.search_strategy("token_alpha", None, strategy="bm25_only", top_k=2)
    assert [h.file_path for h in bm25_hits] == ["src/a.py", "src/b.py"]

    vec_hits = store.search_strategy("token_alpha", q_vec, strategy="vector_only", top_k=2)
    assert [h.file_path for h in vec_hits] == ["src/b.py", "src/a.py"]

    # BM25 candidates rescored by dense vector similarity must promote src/b.py
    rescored = store.search_strategy(
        "token_alpha",
        q_vec,
        strategy="bm25_candidates_vector_rescore",
        top_k=2,
        candidate_k=2,
    )
    assert [h.file_path for h in rescored] == ["src/b.py", "src/a.py"]

    # Weighted fusion with bm25_weight=0.9 keeps src/a.py first; vector_weight=0.9 promotes src/b.py
    bm25_heavy = store.search_strategy(
        "token_alpha",
        q_vec,
        strategy="hybrid_weighted",
        top_k=2,
        vector_weight=0.1,
        bm25_weight=0.9,
    )
    assert bm25_heavy[0].file_path == "src/a.py"

    vec_heavy = store.search_strategy(
        "token_alpha",
        q_vec,
        strategy="hybrid_weighted",
        top_k=2,
        vector_weight=0.9,
        bm25_weight=0.1,
    )
    assert vec_heavy[0].file_path == "src/b.py"

    with pytest.raises(ValidationError, match="Unsupported retrieval strategy"):
        store.search_strategy("token_alpha", None, strategy="unknown_strategy")  # type: ignore[arg-type]
    for vec_strategy in (
        "vector_only",
        "hybrid_rrf",
        "hybrid_weighted",
        "bm25_candidates_vector_rescore",
    ):
        with pytest.raises(ValidationError, match="query_vector is required"):
            store.search_strategy("token_alpha", None, strategy=vec_strategy)  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        store.search_strategy(
            "token_alpha",
            q_vec,
            strategy="hybrid_weighted",
            vector_weight=0.0,
            bm25_weight=0.0,
        )


def test_dev_retrieval_dataset_integrity_and_disjoint_from_frozen() -> None:
    dev_path = Path("evals/datasets/m11_retrieval_dev.json")
    frozen_path = Path("evals/datasets/m10_frozen_benchmark.json")

    dev_data = json.loads(dev_path.read_text(encoding="utf-8"))
    assert dev_data["split"] == "dev"
    dev_cases = load_retrieval_experiment_cases(dev_path)
    frozen_cases = load_retrieval_experiment_cases(frozen_path)

    counts: dict[str, int] = {}
    for case in dev_cases:
        counts[case["category"]] = counts.get(case["category"], 0) + 1
        assert case["expected_files"]
        for rel in case["expected_files"]:
            assert Path(rel).is_file(), f"Missing dev expected file: {rel}"

    assert counts == {"exact_identifier": 10, "natural_language_architecture": 10}
    dev_queries = {c["query"].strip().lower() for c in dev_cases}
    frozen_queries = {c["query"].strip().lower() for c in frozen_cases}
    assert dev_queries.isdisjoint(frozen_queries)

    frozen_raw = json.loads(frozen_path.read_text(encoding="utf-8"))
    frozen_all_files: set[str] = set()
    for case in frozen_raw.get("cases", []):
        for key in ("file_path", "target"):
            if key in case.get("input", {}):
                frozen_all_files.add(case["input"][key])
        frozen_all_files.update(case.get("expected", {}).get("expected_files", []))
        if "expected_file" in case.get("expected", {}):
            frozen_all_files.add(case["expected"]["expected_file"])
    dev_all_files = {f for c in dev_cases for f in c["expected_files"]}
    assert dev_all_files.isdisjoint(frozen_all_files)


def test_bootstrap_ci_edge_cases_and_determinism() -> None:
    assert bootstrap_ci([]) is None
    assert bootstrap_ci([1.0]) is None
    ci1 = bootstrap_ci([0.0, 0.5, 1.0, 1.0, 0.5])
    ci2 = bootstrap_ci([0.0, 0.5, 1.0, 1.0, 0.5])
    assert ci1 == ci2
    assert ci1 is not None
    assert 0.0 <= ci1["low"] <= ci1["high"] <= 1.0


def test_pr2_retrieval_experiment_runs_dev_selection_and_frozen_confirmation() -> None:
    raw_embedder = HashEmbeddingAdapter(dimension=64)
    instructed_embedder = HashEmbeddingAdapter(
        dimension=64,
        query_prefix=BGE_QUERY_INSTRUCTION,
    )
    report = run_pr2_retrieval_experiment(
        Path("."),
        dev_dataset_path=Path("evals/datasets/m11_retrieval_dev.json"),
        frozen_dataset_path=Path("evals/datasets/m10_frozen_benchmark.json"),
        raw_embedder=raw_embedder,
        instructed_embedder=instructed_embedder,
        top_k=8,
        candidate_k=16,
        warmup_queries=1,
        weighted_vector_grid=(0.2, 0.5, 0.8),
    )

    assert report["selection_policy"] == "strictly_dev_only"
    assert set(report["variants"].keys()) == {"raw_query", "bge_instructed_query"}

    raw_col = report["variants"]["raw_query"]["collection"]["fingerprint"]
    inst_col = report["variants"]["bge_instructed_query"]["collection"]["fingerprint"]
    assert raw_col != inst_col

    expected_configs = {
        "bm25_only",
        "vector_only",
        "hybrid_rrf",
        "hybrid_weighted",
        "bm25_candidates_vector_rescore",
    }
    for variant_data in report["variants"].values():
        assert variant_data["weighted_tuning"]["tuned_on"] == "dev"
        assert set(variant_data["configurations"].keys()) == expected_configs
        for cfg_data in variant_data["configurations"].values():
            overall = cfg_data["overall"]
            assert "candidate_recall_at_16" in overall
            assert overall["candidate_recall_at_16_ci_95"] is not None
            by_cat = cfg_data["by_category"]
            assert by_cat["exact_identifier"]["count"] == 10
            assert by_cat["natural_language_architecture"]["count"] == 10
            assert by_cat["exact_identifier"]["recall_at_k_ci_95"] is not None
            assert by_cat["exact_identifier"]["candidate_recall_at_16_ci_95"] is not None
            assert by_cat["natural_language_architecture"]["mrr_ci_95"] is not None
            assert (
                by_cat["natural_language_architecture"]["candidate_recall_at_16_ci_95"] is not None
            )

    assert report["dev_selected"]["configuration"] in expected_configs
    frozen = report["frozen_confirmation"]
    assert frozen["cases"] == 2
    assert frozen["baseline_bm25"]["overall"]["recall_at_k"] == 1.0
    assert frozen["selected_configuration"]["overall"]["count"] == 2


def test_sentence_transformers_adapter_forwards_immutable_revision_to_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    constructor_calls: list[tuple[str, dict[str, Any]]] = []
    pinned_rev = "5c38ec7c405ec4b44b94cc5a9bb96e735b38267a"

    class _FakeSentenceTransformer:
        def __init__(self, model_name: str, **kwargs: Any) -> None:
            constructor_calls.append((model_name, kwargs))
            self._inner = HashEmbeddingAdapter(dimension=384)

        def encode(
            self,
            texts: list[str],
            normalize_embeddings: bool = True,
            **_kwargs: Any,
        ) -> Any:
            import numpy as np

            assert normalize_embeddings is True
            return np.array(self._inner.embed_texts(texts), dtype=float)

    fake_mod = types.ModuleType("sentence_transformers")
    fake_mod.SentenceTransformer = _FakeSentenceTransformer  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "sentence_transformers", fake_mod)

    from scripts.run_bge_retrieval_experiment import build_experiment_embedders

    # Live runner must reject empty or unspecified revision
    for bad_rev in ("", "unspecified", "   "):
        with pytest.raises(ValueError, match="immutable --revision"):
            build_experiment_embedders(
                offline=False,
                model_name="BAAI/bge-small-en-v1.5",
                dimension=384,
                revision=bad_rev,
            )

    raw_emb, inst_emb = build_experiment_embedders(
        offline=False,
        model_name="BAAI/bge-small-en-v1.5",
        dimension=384,
        revision=pinned_rev,
    )
    assert isinstance(raw_emb, SentenceTransformersEmbeddingAdapter)
    assert isinstance(inst_emb, SentenceTransformersEmbeddingAdapter)

    raw_emb.embed_documents(["def foo(): pass"])
    inst_emb.embed_query("foo")

    assert constructor_calls == [
        ("BAAI/bge-small-en-v1.5", {"cache_folder": None, "revision": pinned_rev}),
        ("BAAI/bge-small-en-v1.5", {"cache_folder": None, "revision": pinned_rev}),
    ]

    report = run_pr2_retrieval_experiment(
        Path("."),
        dev_dataset_path=Path("evals/datasets/m11_retrieval_dev.json"),
        frozen_dataset_path=Path("evals/datasets/m10_frozen_benchmark.json"),
        raw_embedder=raw_emb,
        instructed_embedder=inst_emb,
        top_k=8,
        candidate_k=16,
        warmup_queries=0,
        weighted_vector_grid=(0.5,),
    )
    assert report["variants"]["raw_query"]["collection"]["metadata"]["revision"] == pinned_rev
    assert (
        report["variants"]["bge_instructed_query"]["collection"]["metadata"]["revision"]
        == pinned_rev
    )
