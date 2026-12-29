"""PR 2 retrieval diagnostics and BGE query-instruction experiment harness."""

from __future__ import annotations

import json
import random
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from qdrant_client import QdrantClient

from difflore.db.models import CodeChunk
from difflore.eval.benchmark import (
    _corpus_snapshot_hash,
    _hardware_info,
    _score_hits,
    _summarize_latencies,
)
from difflore.rag.chunker import get_chunking_config
from difflore.rag.embeddings import EmbeddingAdapter
from difflore.rag.eval import build_repo_chunks_for_eval
from difflore.rag.parsers import get_parser_version
from difflore.rag.qdrant_store import (
    ExperimentCollectionConfig,
    QdrantChunkStore,
    RetrievalFilters,
    RetrievalStrategy,
)


@dataclass(frozen=True)
class RetrievalConfiguration:
    """Named retrieval/fusion configuration evaluated in PR 2."""

    name: str
    strategy: RetrievalStrategy
    vector_weight: float = 0.5
    bm25_weight: float = 0.5


def default_pr2_configurations(
    *,
    vector_weight: float = 0.5,
    bm25_weight: float = 0.5,
) -> list[RetrievalConfiguration]:
    """Return the 5 PR 2 retrieval configurations in canonical comparison order."""
    return [
        RetrievalConfiguration(name="bm25_only", strategy="bm25_only"),
        RetrievalConfiguration(name="vector_only", strategy="vector_only"),
        RetrievalConfiguration(name="hybrid_rrf", strategy="hybrid_rrf"),
        RetrievalConfiguration(
            name="hybrid_weighted",
            strategy="hybrid_weighted",
            vector_weight=vector_weight,
            bm25_weight=bm25_weight,
        ),
        RetrievalConfiguration(
            name="bm25_candidates_vector_rescore",
            strategy="bm25_candidates_vector_rescore",
        ),
    ]


def bootstrap_ci(
    values: list[float],
    *,
    n_resamples: int = 1000,
    seed: int = 42,
) -> dict[str, float | int] | None:
    """Compute a deterministic 95% percentile bootstrap CI when n >= 2."""
    n = len(values)
    if n < 2:
        return None
    rng = random.Random(seed)
    means: list[float] = []
    for _ in range(n_resamples):
        sample_sum = sum(values[rng.randrange(n)] for _ in range(n))
        means.append(sample_sum / n)
    means.sort()
    lo_idx = max(0, int(0.025 * (n_resamples - 1)))
    hi_idx = min(n_resamples - 1, int(0.975 * (n_resamples - 1)))
    return {
        "low": round(means[lo_idx], 4),
        "high": round(means[hi_idx], 4),
        "n_resamples": n_resamples,
    }


def load_retrieval_experiment_cases(dataset_path: Path) -> list[dict[str, Any]]:
    """Load dev or frozen retrieval cases into a unified schema."""
    data = json.loads(dataset_path.read_text(encoding="utf-8"))
    normalized: list[dict[str, Any]] = []
    for case in data.get("cases", []):
        if "query" in case:
            normalized.append(
                {
                    "id": str(case["id"]),
                    "category": str(case["category"]),
                    "query": str(case["query"]),
                    "expected_files": list(case.get("expected_files", [])),
                    "expected_symbols": list(case.get("expected_symbols", [])),
                }
            )
        elif case.get("category") == "architecture_question":
            normalized.append(
                {
                    "id": str(case["id"]),
                    "category": "natural_language_architecture",
                    "query": str(case["input"]["question"]),
                    "expected_files": list(case.get("expected", {}).get("expected_files", [])),
                    "expected_symbols": list(case.get("expected", {}).get("expected_symbols", [])),
                }
            )
    return normalized


def _build_indexed_store(
    chunks: list[CodeChunk],
    embedder: EmbeddingAdapter,
) -> tuple[QdrantClient, QdrantChunkStore, ExperimentCollectionConfig]:
    exp_config = ExperimentCollectionConfig(
        model_name=embedder.model_name,
        revision=getattr(embedder, "revision", "unspecified"),
        dimension=embedder.dimension,
        prefix_config=embedder.prefix_config(),
        corpus_snapshot=_corpus_snapshot_hash(chunks),
        chunking_config=get_chunking_config(),
        parser_version=get_parser_version(),
        normalization=bool(getattr(embedder, "normalization", True)),
        distance_metric="cosine",
    )
    client = QdrantClient(":memory:")
    store = QdrantChunkStore(
        client,
        collection_name=exp_config.collection_name("m11_exp"),
        embedding_dimension=embedder.dimension,
        experiment_config=exp_config,
    )
    store.ensure_collection()
    vectors = embedder.embed_documents([c.content for c in chunks])
    store.upsert_chunks(
        chunks,
        vectors,
        repo_full_name="debkrm/difflore",
        branch_names={str(c.branch_id): "main" for c in chunks},
    )
    return client, store, exp_config


def _aggregate_case_rows(rows: list[dict[str, Any]]) -> dict[str, Any]:
    count = len(rows)
    if count == 0:
        return {
            "count": 0,
            "recall_at_k": 0.0,
            "recall_at_k_ci_95": None,
            "candidate_recall_at_16": 0.0,
            "candidate_recall_at_16_ci_95": None,
            "mrr": 0.0,
            "mrr_ci_95": None,
            "exact_symbol_hit_rate": 0.0,
            "exact_symbol_hit_rate_ci_95": None,
            "latency": {"end_to_end": _summarize_latencies([])},
        }
    recalls = [float(r["recall_at_k"]) for r in rows]
    cand_recalls = [float(r["candidate_recall_at_16"]) for r in rows]
    mrrs = [float(r["mrr"]) for r in rows]
    sym_hits = [float(r["exact_symbol_hit"]) for r in rows]
    latencies = [float(r["latency_ms"]) for r in rows]
    return {
        "count": count,
        "recall_at_k": round(sum(recalls) / count, 4),
        "recall_at_k_ci_95": bootstrap_ci(recalls),
        "candidate_recall_at_16": round(sum(cand_recalls) / count, 4),
        "candidate_recall_at_16_ci_95": bootstrap_ci(cand_recalls),
        "mrr": round(sum(mrrs) / count, 4),
        "mrr_ci_95": bootstrap_ci(mrrs),
        "exact_symbol_hit_rate": round(sum(sym_hits) / count, 4),
        "exact_symbol_hit_rate_ci_95": bootstrap_ci(sym_hits),
        "latency": {"end_to_end": _summarize_latencies(latencies)},
    }


def _evaluate_configuration(
    store: QdrantChunkStore,
    embedder: EmbeddingAdapter,
    cases: list[dict[str, Any]],
    cfg: RetrievalConfiguration,
    *,
    top_k: int,
    candidate_k: int,
) -> dict[str, Any]:
    per_case: list[dict[str, Any]] = []
    needs_vector = cfg.strategy != "bm25_only"

    for case in cases:
        query = case["query"]
        expected_files = set(case["expected_files"])
        expected_symbols = set(case["expected_symbols"])

        t0 = time.perf_counter()
        q_vec = embedder.embed_query(query) if needs_vector else None
        hits = store.search_strategy(
            query,
            q_vec,
            strategy=cfg.strategy,
            top_k=top_k,
            candidate_k=candidate_k,
            vector_weight=cfg.vector_weight,
            bm25_weight=cfg.bm25_weight,
            filters=RetrievalFilters(),
        )
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        recall, rr, sym_hit = _score_hits(hits, expected_files, expected_symbols)

        cand_strategy: RetrievalStrategy = (
            "bm25_only" if cfg.strategy == "bm25_candidates_vector_rescore" else cfg.strategy
        )
        cand_hits = store.search_strategy(
            query,
            q_vec if cand_strategy != "bm25_only" else None,
            strategy=cand_strategy,
            top_k=candidate_k,
            candidate_k=candidate_k,
            vector_weight=cfg.vector_weight,
            bm25_weight=cfg.bm25_weight,
            filters=RetrievalFilters(),
        )
        cand_recall_16, _, _ = _score_hits(cand_hits, expected_files, expected_symbols)
        per_case.append(
            {
                "case_id": case["id"],
                "category": case["category"],
                "recall_at_k": recall,
                "candidate_recall_at_16": cand_recall_16,
                "mrr": rr,
                "exact_symbol_hit": float(sym_hit),
                "latency_ms": elapsed_ms,
            }
        )

    categories = sorted({row["category"] for row in per_case})
    by_category = {
        cat: _aggregate_case_rows([row for row in per_case if row["category"] == cat])
        for cat in categories
    }
    return {
        "name": cfg.name,
        "strategy": cfg.strategy,
        "vector_weight": cfg.vector_weight,
        "bm25_weight": cfg.bm25_weight,
        "overall": _aggregate_case_rows(per_case),
        "by_category": by_category,
    }


def _tune_weighted_fusion_on_dev(
    store: QdrantChunkStore,
    embedder: EmbeddingAdapter,
    dev_cases: list[dict[str, Any]],
    *,
    top_k: int,
    candidate_k: int,
    vector_weight_grid: tuple[float, ...],
) -> tuple[float, float, list[dict[str, Any]]]:
    trials: list[dict[str, Any]] = []
    best_score = (-1.0, -1.0)
    best_weights = (0.5, 0.5)

    for w_vec in vector_weight_grid:
        w_bm25 = round(1.0 - w_vec, 4)
        cfg = RetrievalConfiguration(
            name=f"hybrid_weighted_v{w_vec:.2f}_b{w_bm25:.2f}",
            strategy="hybrid_weighted",
            vector_weight=w_vec,
            bm25_weight=w_bm25,
        )
        res = _evaluate_configuration(
            store,
            embedder,
            dev_cases,
            cfg,
            top_k=top_k,
            candidate_k=candidate_k,
        )
        overall = res["overall"]
        trials.append(
            {
                "vector_weight": w_vec,
                "bm25_weight": w_bm25,
                "mrr": overall["mrr"],
                "recall_at_k": overall["recall_at_k"],
            }
        )
        score_key = (float(overall["mrr"]), float(overall["recall_at_k"]))
        if score_key > best_score:
            best_score = score_key
            best_weights = (w_vec, w_bm25)

    return best_weights[0], best_weights[1], trials


def _evaluate_variant(
    chunks: list[CodeChunk],
    dev_cases: list[dict[str, Any]],
    embedder: EmbeddingAdapter,
    *,
    top_k: int,
    candidate_k: int,
    warmup_queries: int,
    weighted_vector_grid: tuple[float, ...],
) -> tuple[dict[str, Any], RetrievalConfiguration]:
    client, store, exp_config = _build_indexed_store(chunks, embedder)
    try:
        for idx in range(max(0, warmup_queries)):
            warm_q = dev_cases[idx % len(dev_cases)]["query"]
            warm_vec = embedder.embed_query(warm_q)
            store.search_strategy(
                warm_q,
                warm_vec,
                strategy="hybrid_rrf",
                top_k=top_k,
                candidate_k=candidate_k,
                filters=RetrievalFilters(),
            )

        best_w_vec, best_w_bm25, tuning_trials = _tune_weighted_fusion_on_dev(
            store,
            embedder,
            dev_cases,
            top_k=top_k,
            candidate_k=candidate_k,
            vector_weight_grid=weighted_vector_grid,
        )

        configs = default_pr2_configurations(
            vector_weight=best_w_vec,
            bm25_weight=best_w_bm25,
        )
        results: dict[str, dict[str, Any]] = {}
        best_cfg = configs[0]
        best_key = (-1.0, -1.0, -1.0)

        for cfg in configs:
            res = _evaluate_configuration(
                store,
                embedder,
                dev_cases,
                cfg,
                top_k=top_k,
                candidate_k=candidate_k,
            )
            results[cfg.name] = res
            ov = res["overall"]
            key = (
                float(ov["mrr"]),
                float(ov["recall_at_k"]),
                float(ov["exact_symbol_hit_rate"]),
            )
            if key > best_key:
                best_key = key
                best_cfg = cfg

        payload = {
            "embedder": {
                "model_name": embedder.model_name,
                "dimension": embedder.dimension,
                "prefix_config": embedder.prefix_config(),
                "normalization": bool(getattr(embedder, "normalization", True)),
            },
            "collection": {
                "name": store.collection_name,
                "fingerprint": exp_config.fingerprint(),
                "metadata": store.get_collection_metadata(),
            },
            "weighted_tuning": {
                "tuned_on": "dev",
                "selected_vector_weight": best_w_vec,
                "selected_bm25_weight": best_w_bm25,
                "trials": tuning_trials,
            },
            "configurations": results,
        }
        return payload, best_cfg
    finally:
        client.close()


def run_pr2_retrieval_experiment(
    repo_root: Path,
    *,
    dev_dataset_path: Path,
    frozen_dataset_path: Path,
    raw_embedder: EmbeddingAdapter,
    instructed_embedder: EmbeddingAdapter,
    top_k: int = 8,
    candidate_k: int = 16,
    warmup_queries: int = 1,
    weighted_vector_grid: tuple[float, ...] = (0.2, 0.35, 0.5, 0.65, 0.8),
) -> dict[str, Any]:
    """Compare raw vs instructed queries across 5 configs on dev, then confirm on frozen test."""
    dev_cases = load_retrieval_experiment_cases(dev_dataset_path)
    frozen_cases = load_retrieval_experiment_cases(frozen_dataset_path)
    if not dev_cases:
        raise ValueError(f"No development retrieval cases found in {dev_dataset_path}")

    chunks = build_repo_chunks_for_eval(repo_root)

    raw_payload, raw_best_cfg = _evaluate_variant(
        chunks,
        dev_cases,
        raw_embedder,
        top_k=top_k,
        candidate_k=candidate_k,
        warmup_queries=warmup_queries,
        weighted_vector_grid=weighted_vector_grid,
    )
    inst_payload, inst_best_cfg = _evaluate_variant(
        chunks,
        dev_cases,
        instructed_embedder,
        top_k=top_k,
        candidate_k=candidate_k,
        warmup_queries=warmup_queries,
        weighted_vector_grid=weighted_vector_grid,
    )

    # Select winning (variant, configuration) strictly on dev metrics
    raw_ov = raw_payload["configurations"][raw_best_cfg.name]["overall"]
    inst_ov = inst_payload["configurations"][inst_best_cfg.name]["overall"]
    raw_key = (
        float(raw_ov["mrr"]),
        float(raw_ov["recall_at_k"]),
        float(raw_ov["exact_symbol_hit_rate"]),
    )
    inst_key = (
        float(inst_ov["mrr"]),
        float(inst_ov["recall_at_k"]),
        float(inst_ov["exact_symbol_hit_rate"]),
    )

    if inst_key > raw_key:
        selected_variant = "bge_instructed_query"
        selected_cfg = inst_best_cfg
        selected_embedder = instructed_embedder
        selected_dev_overall = inst_ov
    else:
        selected_variant = "raw_query"
        selected_cfg = raw_best_cfg
        selected_embedder = raw_embedder
        selected_dev_overall = raw_ov

    # Final confirmation on frozen test cases (no tuning performed here)
    frozen_confirmation: dict[str, Any] = {"cases": len(frozen_cases)}
    if frozen_cases:
        f_client, f_store, f_exp = _build_indexed_store(chunks, selected_embedder)
        try:
            baseline_frozen = _evaluate_configuration(
                f_store,
                selected_embedder,
                frozen_cases,
                RetrievalConfiguration(name="bm25_only", strategy="bm25_only"),
                top_k=top_k,
                candidate_k=candidate_k,
            )
            selected_frozen = _evaluate_configuration(
                f_store,
                selected_embedder,
                frozen_cases,
                selected_cfg,
                top_k=top_k,
                candidate_k=candidate_k,
            )
            frozen_confirmation = {
                "cases": len(frozen_cases),
                "collection": {
                    "name": f_store.collection_name,
                    "fingerprint": f_exp.fingerprint(),
                },
                "baseline_bm25": baseline_frozen,
                "selected_configuration": selected_frozen,
            }
        finally:
            f_client.close()

    return {
        "selection_policy": "strictly_dev_only",
        "dev_dataset": str(dev_dataset_path),
        "frozen_dataset": str(frozen_dataset_path),
        "variants": {
            "raw_query": raw_payload,
            "bge_instructed_query": inst_payload,
        },
        "dev_selected": {
            "variant": selected_variant,
            "configuration": selected_cfg.name,
            "strategy": selected_cfg.strategy,
            "vector_weight": selected_cfg.vector_weight,
            "bm25_weight": selected_cfg.bm25_weight,
            "dev_overall": selected_dev_overall,
        },
        "frozen_confirmation": frozen_confirmation,
        "environment": {
            "top_k": top_k,
            "candidate_k": candidate_k,
            "warmup_queries": max(0, warmup_queries),
            "indexed_chunks": len(chunks),
            "hardware": _hardware_info(),
        },
    }
