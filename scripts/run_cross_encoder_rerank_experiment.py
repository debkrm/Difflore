"""Run PR 3 cross-encoder reranking experiment across pool sizes 16, 32, and 50."""

from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path

from difflore.core.errors import ValidationError
from difflore.eval.rerank_experiment import run_pr3_rerank_experiment
from difflore.rag.embeddings import (
    BGE_QUERY_INSTRUCTION,
    EmbeddingAdapter,
    HashEmbeddingAdapter,
    SentenceTransformersEmbeddingAdapter,
)
from difflore.rag.retrieval import CrossEncoderReranker, Reranker, SimpleLexicalReranker


def build_rerank_experiment_adapters(
    *,
    offline: bool,
    embedder_model: str,
    embedder_dimension: int,
    embedder_revision: str,
    use_bge_instruction: bool,
    reranker_model: str,
    reranker_revision: str,
    max_length: int,
    max_input_chars: int,
    truncation_policy: str,
) -> tuple[EmbeddingAdapter, Reranker]:
    """Build embedder + reranker pair, enforcing immutable revisions in live mode."""
    if offline:
        return (
            HashEmbeddingAdapter(
                dimension=64,
                query_prefix=BGE_QUERY_INSTRUCTION if use_bge_instruction else "",
            ),
            SimpleLexicalReranker(),
        )

    emb_rev = embedder_revision.strip()
    rr_rev = reranker_revision.strip()
    if not emb_rev or emb_rev == "unspecified":
        raise ValueError(
            "An explicit immutable --embedder-revision is required for live runs; "
            "'unspecified' is not allowed."
        )
    if not rr_rev or rr_rev == "unspecified":
        raise ValueError(
            "An explicit immutable --reranker-revision is required for live runs; "
            "'unspecified' is not allowed."
        )

    embedder = SentenceTransformersEmbeddingAdapter(
        model_name=embedder_model,
        dimension=embedder_dimension,
        query_prefix=BGE_QUERY_INSTRUCTION if use_bge_instruction else "",
        normalize_embeddings=True,
        revision=emb_rev,
    )
    reranker = CrossEncoderReranker(
        model_name=reranker_model,
        revision=rr_rev,
        max_length=max_length,
        max_input_chars=max_input_chars,
        truncation_policy=truncation_policy,
    )
    return embedder, reranker


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    parser = argparse.ArgumentParser(
        description="Run PR 3 cross-encoder reranking experiment with dev/frozen acceptance gate.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--repo-root", type=Path, default=Path("."))
    parser.add_argument(
        "--dev-dataset",
        type=Path,
        default=Path("evals/datasets/m11_retrieval_dev.json"),
    )
    parser.add_argument(
        "--frozen-dataset",
        type=Path,
        default=Path("evals/datasets/m12_retrieval_frozen.json"),
        help="Path to frozen retrieval benchmark dataset.",
    )
    parser.add_argument("--offline", action="store_true", help="Use Hash + SimpleLexicalReranker.")
    parser.add_argument("--embedder-model", default="BAAI/bge-small-en-v1.5")
    parser.add_argument("--embedder-revision", default="")
    parser.add_argument("--embedder-dimension", type=int, default=384)
    parser.add_argument("--no-bge-instruction", action="store_true")
    parser.add_argument("--reranker-model", default="cross-encoder/ms-marco-MiniLM-L6-v2")
    parser.add_argument("--reranker-revision", default="")
    parser.add_argument("--max-length", type=int, default=512)
    parser.add_argument("--max-input-chars", type=int, default=2000)
    parser.add_argument("--truncation-policy", default="head_chars_with_header")
    parser.add_argument("--pool-sizes", default="16,32,50")
    parser.add_argument("--top-k", type=int, default=8)
    parser.add_argument("--warmup-queries", type=int, default=1)
    parser.add_argument("--latency-budget-ms", type=float, default=250.0)
    args = parser.parse_args()

    pool_sizes = tuple(int(part.strip()) for part in args.pool_sizes.split(",") if part.strip())
    if not pool_sizes:
        parser.error("--pool-sizes must contain at least one integer")

    try:
        embedder, reranker = build_rerank_experiment_adapters(
            offline=args.offline,
            embedder_model=args.embedder_model,
            embedder_dimension=args.embedder_dimension,
            embedder_revision=args.embedder_revision,
            use_bge_instruction=not args.no_bge_instruction,
            reranker_model=args.reranker_model,
            reranker_revision=args.reranker_revision,
            max_length=args.max_length,
            max_input_chars=args.max_input_chars,
            truncation_policy=args.truncation_policy,
        )
    except (ValueError, ValidationError) as exc:
        parser.error(str(exc))

    report = run_pr3_rerank_experiment(
        args.repo_root,
        dev_dataset_path=args.dev_dataset,
        frozen_dataset_path=args.frozen_dataset,
        embedder=embedder,
        reranker=reranker,
        candidate_pool_sizes=pool_sizes,
        top_k=args.top_k,
        warmup_queries=args.warmup_queries,
        latency_budget_ms=args.latency_budget_ms,
    )
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
