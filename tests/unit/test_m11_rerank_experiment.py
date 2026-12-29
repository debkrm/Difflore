"""Unit tests for PR 3 CrossEncoderReranker, multi-pool experiment, and acceptance gate."""

from __future__ import annotations

import sys
import types
import uuid
from pathlib import Path
from typing import Any

import pytest
from qdrant_client import QdrantClient

from difflore.core.errors import ServiceUnavailableError, ValidationError
from difflore.core.redis_client import CacheStore
from difflore.eval.rerank_experiment import run_pr3_rerank_experiment
from difflore.rag.embeddings import HashEmbeddingAdapter
from difflore.rag.qdrant_store import QdrantChunkStore, RetrievalFilters, RetrievedChunk
from difflore.rag.retrieval import CrossEncoderReranker, RetrievalService, SimpleLexicalReranker
from tests.conftest import FakeRedis

pytestmark = pytest.mark.unit


def _chunk(file_path: str, symbol: str, content: str, score: float = 0.5) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=str(uuid.uuid4()),
        repository_id="r1",
        repo_full_name="debkrm/difflore",
        branch_id="b1",
        branch_name="main",
        commit_sha="abc123",
        file_path=file_path,
        symbol_name=symbol,
        symbol_type="function",
        language="python",
        start_line=1,
        end_line=20,
        content=content,
        score=score,
        source_mode="hybrid",
    )


def test_cross_encoder_reranker_forwards_revision_truncates_and_sorts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    init_calls: list[tuple[str, dict[str, Any]]] = []
    seen_pairs: list[list[tuple[str, str]]] = []

    class _FakeCrossEncoder:
        def __init__(self, model_name: str, **kwargs: Any) -> None:
            init_calls.append((model_name, kwargs))

        def predict(
            self,
            pairs: list[tuple[str, str]],
            batch_size: int = 32,
            show_progress_bar: bool = False,
        ) -> list[float]:
            assert batch_size == 16
            assert show_progress_bar is False
            seen_pairs.append(pairs)
            return [0.1, 0.95]

    fake_mod = types.ModuleType("sentence_transformers")
    fake_mod.CrossEncoder = _FakeCrossEncoder  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "sentence_transformers", fake_mod)

    reranker = CrossEncoderReranker(
        model_name="cross-encoder/ms-marco-MiniLM-L6-v2",
        revision="8b00112233445566778899aabbccddeeff001122",
        max_length=256,
        max_input_chars=120,
        truncation_policy="head_chars_with_header",
        batch_size=16,
    )
    c1 = _chunk("src/a.py", "fn_a", "a" * 500, score=0.9)
    c2 = _chunk("src/b.py", "fn_b", "relevant target", score=0.2)

    reranked = reranker.rerank("find relevant target", [c1, c2])
    assert [c.file_path for c in reranked] == ["src/b.py", "src/a.py"]
    assert reranked[0].score == 0.95
    assert init_calls == [
        (
            "cross-encoder/ms-marco-MiniLM-L6-v2",
            {
                "max_length": 256,
                "revision": "8b00112233445566778899aabbccddeeff001122",
            },
        )
    ]
    assert len(seen_pairs[0][0][1]) == 120
    assert seen_pairs[0][0][1].startswith("fn_a (function) in src/a.py\n")
    assert reranker.config_metadata()["truncation_policy"] == "head_chars_with_header"

    rr_only = CrossEncoderReranker(
        model_name="cross-encoder/ms-marco-MiniLM-L6-v2",
        max_length=128,
        max_input_chars=80,
        truncation_policy="head_chars_only",
    )
    formatted_only = rr_only.format_candidate(c1)
    assert formatted_only == "a" * 80
    assert rr_only.config_metadata()["truncation_policy"] == "head_chars_only"


def test_cross_encoder_reranker_validation_and_missing_package(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with pytest.raises(ValidationError, match="max_length"):
        CrossEncoderReranker(max_length=8)
    with pytest.raises(ValidationError, match="max_input_chars"):
        CrossEncoderReranker(max_input_chars=10)
    with pytest.raises(ValidationError, match="Unsupported truncation_policy"):
        CrossEncoderReranker(truncation_policy="invalid_policy")

    monkeypatch.setitem(sys.modules, "sentence_transformers", None)  # type: ignore[arg-type]
    rr = CrossEncoderReranker()
    with pytest.raises(ServiceUnavailableError, match="sentence-transformers is not installed"):
        rr.rerank("q", [_chunk("src/a.py", "fn_a", "code")])


def test_live_rerank_runner_requires_immutable_revisions() -> None:
    from scripts.run_cross_encoder_rerank_experiment import build_rerank_experiment_adapters

    with pytest.raises(ValueError, match="embedder-revision"):
        build_rerank_experiment_adapters(
            offline=False,
            embedder_model="BAAI/bge-small-en-v1.5",
            embedder_dimension=384,
            embedder_revision="unspecified",
            use_bge_instruction=True,
            reranker_model="cross-encoder/ms-marco-MiniLM-L6-v2",
            reranker_revision="abc123",
            max_length=512,
            max_input_chars=2000,
            truncation_policy="head_chars_with_header",
        )
    with pytest.raises(ValueError, match="reranker-revision"):
        build_rerank_experiment_adapters(
            offline=False,
            embedder_model="BAAI/bge-small-en-v1.5",
            embedder_dimension=384,
            embedder_revision="5c38ec7c405ec4b44b94cc5a9bb96e735b38267a",
            use_bge_instruction=True,
            reranker_model="cross-encoder/ms-marco-MiniLM-L6-v2",
            reranker_revision="",
            max_length=512,
            max_input_chars=2000,
            truncation_policy="head_chars_with_header",
        )


def test_pr3_rerank_experiment_pools_and_acceptance_gate() -> None:
    embedder = HashEmbeddingAdapter(dimension=64)
    reranker = SimpleLexicalReranker()

    # Standard budget: evaluates bm25_only + hybrid_rrf across top-16, top-32, top-50
    report = run_pr3_rerank_experiment(
        Path("."),
        dev_dataset_path=Path("evals/datasets/m11_retrieval_dev.json"),
        frozen_dataset_path=Path("evals/datasets/m10_frozen_benchmark.json"),
        embedder=embedder,
        reranker=reranker,
        candidate_pool_sizes=(16, 32, 50),
        top_k=8,
        warmup_queries=1,
        latency_budget_ms=500.0,
    )
    assert report["selection_policy"] == "strictly_dev_only"
    assert set(report["dev_results"]["baselines"].keys()) == {"bm25_only", "hybrid_rrf"}
    assert set(report["dev_results"]["reranked"].keys()) == {
        "bm25_only_top_16",
        "bm25_only_top_32",
        "bm25_only_top_50",
        "hybrid_rrf_top_16",
        "hybrid_rrf_top_32",
        "hybrid_rrf_top_50",
    }
    sample = report["dev_results"]["reranked"]["bm25_only_top_16"]
    assert set(sample["overall"]["latency"].keys()) == {"retrieval", "reranking", "end_to_end"}
    assert set(sample["by_category"].keys()) == {
        "exact_identifier",
        "natural_language_architecture",
    }
    assert report["acceptance_gate"]["within_latency_budget"] is True
    assert report["acceptance_gate"]["dev_gate_passed"] is True
    assert report["acceptance_gate"]["frozen_confirmed"] is False
    assert report["acceptance_gate"]["adopted"] is False
    assert report["frozen_confirmation"]["cases"] == 2

    # Tiny budget must fail latency gate and block adoption
    tight_report = run_pr3_rerank_experiment(
        Path("."),
        dev_dataset_path=Path("evals/datasets/m11_retrieval_dev.json"),
        frozen_dataset_path=Path("evals/datasets/m10_frozen_benchmark.json"),
        embedder=embedder,
        reranker=reranker,
        candidate_pool_sizes=(16,),
        top_k=8,
        warmup_queries=0,
        latency_budget_ms=0.0001,
    )
    assert tight_report["acceptance_gate"]["within_latency_budget"] is False
    assert tight_report["acceptance_gate"]["dev_gate_passed"] is False
    assert tight_report["acceptance_gate"]["adopted"] is False


def test_retrieval_service_cache_key_isolates_rerankers() -> None:
    store = QdrantChunkStore(
        QdrantClient(":memory:"), collection_name="test_rr_cache", embedding_dimension=16
    )
    embedder = HashEmbeddingAdapter(dimension=16)
    cache = CacheStore(FakeRedis())

    svc_lex = RetrievalService(store, embedder, cache=cache, reranker=SimpleLexicalReranker())
    svc_ce_a = RetrievalService(
        store,
        embedder,
        cache=cache,
        reranker=CrossEncoderReranker(revision="rev-a", truncation_policy="head_chars_with_header"),
    )
    svc_ce_b = RetrievalService(
        store,
        embedder,
        cache=cache,
        reranker=CrossEncoderReranker(revision="rev-b", truncation_policy="head_chars_only"),
    )

    k_lex = svc_lex._retrieval_cache_key("q", "hybrid", 8, True, 16000, RetrievalFilters())
    k_ce_a = svc_ce_a._retrieval_cache_key("q", "hybrid", 8, True, 16000, RetrievalFilters())
    k_ce_b = svc_ce_b._retrieval_cache_key("q", "hybrid", 8, True, 16000, RetrievalFilters())
    k_no_rr_1 = svc_lex._retrieval_cache_key("q", "hybrid", 8, False, 16000, RetrievalFilters())
    k_no_rr_2 = svc_ce_a._retrieval_cache_key("q", "hybrid", 8, False, 16000, RetrievalFilters())

    assert len({k_lex, k_ce_a, k_ce_b}) == 3
    assert k_no_rr_1 == k_no_rr_2


def test_cli_runner_handles_cross_encoder_validation_error_cleanly(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from scripts.run_cross_encoder_rerank_experiment import main

    monkeypatch.setattr(
        sys,
        "argv",
        [
            "run_cross_encoder_rerank_experiment.py",
            "--embedder-revision",
            "5c38ec7c405ec4b44b94cc5a9bb96e735b38267a",
            "--reranker-revision",
            "233902d25c440f23af6f7d6e94d2946bac0bee0a",
            "--max-length",
            "4",
        ],
    )
    with pytest.raises(SystemExit) as exc_info:
        main()
    assert exc_info.value.code == 2
