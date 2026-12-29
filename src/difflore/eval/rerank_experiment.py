"""PR 3 cross-encoder reranking experiment harness and acceptance gate."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from difflore.eval.benchmark import _hardware_info, _score_hits, _summarize_latencies
from difflore.eval.retrieval_experiment import (
    _build_indexed_store,
    bootstrap_ci,
    load_retrieval_experiment_cases,
)
from difflore.rag.embeddings import EmbeddingAdapter
from difflore.rag.eval import build_repo_chunks_for_eval
from difflore.rag.qdrant_store import QdrantChunkStore, RetrievalFilters, RetrievalStrategy
from difflore.rag.retrieval import Reranker


def _reranker_metadata(reranker: Reranker) -> dict[str, Any]:
    meta_fn = getattr(reranker, "config_metadata", None)
    if callable(meta_fn):
        return dict(meta_fn())
    return {"reranker_type": type(reranker).__name__}


def _aggregate_rerank_rows(rows: list[dict[str, Any]]) -> dict[str, Any]:
    count = len(rows)
    if count == 0:
        empty_lat = _summarize_latencies([])
        return {
            "count": 0,
            "recall_at_k": 0.0,
            "recall_at_k_ci_95": None,
            "candidate_recall_at_k": 0.0,
            "candidate_recall_at_k_ci_95": None,
            "mrr": 0.0,
            "mrr_ci_95": None,
            "exact_symbol_hit_rate": 0.0,
            "exact_symbol_hit_rate_ci_95": None,
            "latency": {
                "retrieval": empty_lat,
                "reranking": empty_lat,
                "end_to_end": empty_lat,
            },
        }
    recalls = [float(r["recall_at_k"]) for r in rows]
    cand_recalls = [float(r["candidate_recall_at_k"]) for r in rows]
    mrrs = [float(r["mrr"]) for r in rows]
    sym_hits = [float(r["exact_symbol_hit"]) for r in rows]
    ret_lat = [float(r["retrieval_ms"]) for r in rows]
    rr_lat = [float(r["reranking_ms"]) for r in rows]
    e2e_lat = [float(r["end_to_end_ms"]) for r in rows]
    return {
        "count": count,
        "recall_at_k": round(sum(recalls) / count, 4),
        "recall_at_k_ci_95": bootstrap_ci(recalls),
        "candidate_recall_at_k": round(sum(cand_recalls) / count, 4),
        "candidate_recall_at_k_ci_95": bootstrap_ci(cand_recalls),
        "mrr": round(sum(mrrs) / count, 4),
        "mrr_ci_95": bootstrap_ci(mrrs),
        "exact_symbol_hit_rate": round(sum(sym_hits) / count, 4),
        "exact_symbol_hit_rate_ci_95": bootstrap_ci(sym_hits),
        "latency": {
            "retrieval": _summarize_latencies(ret_lat),
            "reranking": _summarize_latencies(rr_lat),
            "end_to_end": _summarize_latencies(e2e_lat),
        },
    }


def _evaluate_rerank_config(
    store: QdrantChunkStore,
    embedder: EmbeddingAdapter,
    reranker: Reranker,
    cases: list[dict[str, Any]],
    *,
    candidate_source: RetrievalStrategy,
    candidate_k: int,
    top_k: int,
    rerank: bool,
) -> dict[str, Any]:
    per_case: list[dict[str, Any]] = []
    needs_vector = candidate_source != "bm25_only"
    fetch_k = candidate_k if rerank else top_k

    for case in cases:
        query = case["query"]
        expected_files = set(case["expected_files"])
        expected_symbols = set(case["expected_symbols"])

        t_ret = time.perf_counter()
        q_vec = embedder.embed_query(query) if needs_vector else None
        candidates = store.search_strategy(
            query,
            q_vec,
            strategy=candidate_source,
            top_k=fetch_k,
            candidate_k=fetch_k,
            filters=RetrievalFilters(),
        )
        retrieval_ms = (time.perf_counter() - t_ret) * 1000.0

        t_rr = time.perf_counter()
        final_hits = reranker.rerank(query, candidates)[:top_k] if rerank else candidates[:top_k]
        rerank_ms = (time.perf_counter() - t_rr) * 1000.0
        e2e_ms = retrieval_ms + rerank_ms

        recall, rr, sym_hit = _score_hits(final_hits, expected_files, expected_symbols)
        cand_recall, _, _ = _score_hits(candidates, expected_files, expected_symbols)
        per_case.append(
            {
                "case_id": case["id"],
                "category": case["category"],
                "recall_at_k": recall,
                "candidate_recall_at_k": cand_recall,
                "mrr": rr,
                "exact_symbol_hit": float(sym_hit),
                "retrieval_ms": retrieval_ms,
                "reranking_ms": rerank_ms,
                "end_to_end_ms": e2e_ms,
            }
        )

    categories = sorted({row["category"] for row in per_case})
    by_category = {
        cat: _aggregate_rerank_rows([row for row in per_case if row["category"] == cat])
        for cat in categories
    }
    return {
        "candidate_source": candidate_source,
        "candidate_k": candidate_k if rerank else top_k,
        "top_k": top_k,
        "rerank": rerank,
        "overall": _aggregate_rerank_rows(per_case),
        "by_category": by_category,
    }


def _quality_improved(candidate: dict[str, Any], baseline: dict[str, Any]) -> bool:
    c_mrr = float(candidate["overall"]["mrr"])
    c_rec = float(candidate["overall"]["recall_at_k"])
    b_mrr = float(baseline["overall"]["mrr"])
    b_rec = float(baseline["overall"]["recall_at_k"])
    return c_mrr >= b_mrr and c_rec >= b_rec and (c_mrr > b_mrr or c_rec > b_rec)


def run_pr3_rerank_experiment(
    repo_root: Path,
    *,
    dev_dataset_path: Path,
    frozen_dataset_path: Path,
    embedder: EmbeddingAdapter,
    reranker: Reranker,
    candidate_sources: tuple[RetrievalStrategy, ...] = ("bm25_only", "hybrid_rrf"),
    candidate_pool_sizes: tuple[int, ...] = (16, 32, 50),
    top_k: int = 8,
    warmup_queries: int = 1,
    latency_budget_ms: float = 250.0,
) -> dict[str, Any]:
    """Evaluate cross-encoder reranking across pool sizes and enforce dev/frozen gate."""
    dev_cases = load_retrieval_experiment_cases(dev_dataset_path)
    frozen_cases = load_retrieval_experiment_cases(frozen_dataset_path)
    if not dev_cases:
        raise ValueError(f"No development retrieval cases found in {dev_dataset_path}")

    chunks = build_repo_chunks_for_eval(repo_root)
    client, store, exp_config = _build_indexed_store(chunks, embedder)
    try:
        for idx in range(max(0, warmup_queries)):
            warm_q = dev_cases[idx % len(dev_cases)]["query"]
            warm_vec = embedder.embed_query(warm_q)
            warm_hits = store.search_strategy(
                warm_q,
                warm_vec,
                strategy=candidate_sources[-1],
                top_k=max(candidate_pool_sizes),
                candidate_k=max(candidate_pool_sizes),
                filters=RetrievalFilters(),
            )
            reranker.rerank(warm_q, warm_hits)

        baselines: dict[str, dict[str, Any]] = {}
        for source in candidate_sources:
            baselines[source] = _evaluate_rerank_config(
                store,
                embedder,
                reranker,
                dev_cases,
                candidate_source=source,
                candidate_k=top_k,
                top_k=top_k,
                rerank=False,
            )

        reranked: dict[str, dict[str, Any]] = {}
        for source in candidate_sources:
            for pool_k in candidate_pool_sizes:
                key = f"{source}_top_{pool_k}"
                reranked[key] = _evaluate_rerank_config(
                    store,
                    embedder,
                    reranker,
                    dev_cases,
                    candidate_source=source,
                    candidate_k=pool_k,
                    top_k=top_k,
                    rerank=True,
                )

        # Select best unreranked dev baseline
        best_base_name = max(
            baselines,
            key=lambda k: (
                float(baselines[k]["overall"]["mrr"]),
                float(baselines[k]["overall"]["recall_at_k"]),
                float(baselines[k]["overall"]["exact_symbol_hit_rate"]),
            ),
        )
        best_baseline = baselines[best_base_name]

        # Select best reranked dev config (preferring configs within latency budget)
        def _rank_key(cfg: dict[str, Any]) -> tuple[float, float, float, int, float]:
            ov = cfg["overall"]
            p95 = float(ov["latency"]["end_to_end"]["p95_ms"])
            return (
                float(ov["mrr"]),
                float(ov["recall_at_k"]),
                float(ov["exact_symbol_hit_rate"]),
                -int(cfg["candidate_k"]),
                -p95,
            )

        within_budget_keys = [
            k
            for k, cfg in reranked.items()
            if float(cfg["overall"]["latency"]["end_to_end"]["p95_ms"]) <= latency_budget_ms
        ]
        candidate_pool = within_budget_keys if within_budget_keys else list(reranked.keys())
        best_rerank_name = max(candidate_pool, key=lambda k: _rank_key(reranked[k]))
        best_rerank = reranked[best_rerank_name]

        improves_dev = _quality_improved(best_rerank, best_baseline)
        e2e_p95 = float(best_rerank["overall"]["latency"]["end_to_end"]["p95_ms"])
        within_budget = e2e_p95 <= latency_budget_ms
        dev_gate_passed = improves_dev and within_budget

        # Confirm on frozen test cases (no tuning performed here)
        frozen_confirmation: dict[str, Any] = {
            "cases": len(frozen_cases),
            "confirmed_improvement": False,
        }
        if frozen_cases:
            frozen_baseline = _evaluate_rerank_config(
                store,
                embedder,
                reranker,
                frozen_cases,
                candidate_source=best_baseline["candidate_source"],
                candidate_k=top_k,
                top_k=top_k,
                rerank=False,
            )
            frozen_reranked = _evaluate_rerank_config(
                store,
                embedder,
                reranker,
                frozen_cases,
                candidate_source=best_rerank["candidate_source"],
                candidate_k=int(best_rerank["candidate_k"]),
                top_k=top_k,
                rerank=True,
            )
            frozen_confirmed = _quality_improved(frozen_reranked, frozen_baseline)
            frozen_confirmation = {
                "cases": len(frozen_cases),
                "baseline_configuration": best_base_name,
                "selected_configuration": best_rerank_name,
                "baseline": frozen_baseline,
                "reranked": frozen_reranked,
                "confirmed_improvement": frozen_confirmed,
            }

        adopted = dev_gate_passed and bool(frozen_confirmation["confirmed_improvement"])

        return {
            "selection_policy": "strictly_dev_only",
            "dev_dataset": str(dev_dataset_path),
            "frozen_dataset": str(frozen_dataset_path),
            "embedder": {
                "model_name": embedder.model_name,
                "revision": getattr(embedder, "revision", "unspecified"),
                "dimension": embedder.dimension,
                "prefix_config": embedder.prefix_config(),
            },
            "reranker": _reranker_metadata(reranker),
            "collection": {
                "name": store.collection_name,
                "fingerprint": exp_config.fingerprint(),
                "metadata": store.get_collection_metadata(),
            },
            "dev_results": {
                "baselines": baselines,
                "reranked": reranked,
            },
            "acceptance_gate": {
                "latency_budget_ms": latency_budget_ms,
                "best_dev_baseline": best_base_name,
                "selected_dev_reranked": best_rerank_name,
                "dev_e2e_p95_ms": e2e_p95,
                "improves_dev_quality": improves_dev,
                "within_latency_budget": within_budget,
                "dev_gate_passed": dev_gate_passed,
                "frozen_confirmed": bool(frozen_confirmation["confirmed_improvement"]),
                "adopted": adopted,
            },
            "frozen_confirmation": frozen_confirmation,
            "environment": {
                "top_k": top_k,
                "candidate_pool_sizes": list(candidate_pool_sizes),
                "warmup_queries": max(0, warmup_queries),
                "indexed_chunks": len(chunks),
                "hardware": _hardware_info(),
            },
        }
    finally:
        client.close()
