"""Run PR 2 retrieval diagnostics and raw vs BGE-instructed query experiment."""

from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path

from difflore.eval.retrieval_experiment import run_pr2_retrieval_experiment
from difflore.rag.embeddings import (
    BGE_QUERY_INSTRUCTION,
    EmbeddingAdapter,
    HashEmbeddingAdapter,
    SentenceTransformersEmbeddingAdapter,
)


def build_experiment_embedders(
    *,
    offline: bool,
    model_name: str,
    dimension: int,
    revision: str,
) -> tuple[EmbeddingAdapter, EmbeddingAdapter]:
    """Build raw and BGE-instructed embedders, requiring an explicit revision for live runs."""
    if offline:
        return (
            HashEmbeddingAdapter(dimension=64),
            HashEmbeddingAdapter(dimension=64, query_prefix=BGE_QUERY_INSTRUCTION),
        )
    rev = revision.strip()
    if not rev or rev == "unspecified":
        raise ValueError(
            "An explicit immutable --revision (e.g. commit SHA) is required for live "
            "experiments; 'unspecified' is not allowed."
        )
    return (
        SentenceTransformersEmbeddingAdapter(
            model_name=model_name,
            dimension=dimension,
            normalize_embeddings=True,
            revision=rev,
        ),
        SentenceTransformersEmbeddingAdapter(
            model_name=model_name,
            dimension=dimension,
            query_prefix=BGE_QUERY_INSTRUCTION,
            normalize_embeddings=True,
            revision=rev,
        ),
    )


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    parser = argparse.ArgumentParser(
        description="Run PR 2 5-configuration retrieval experiment (raw vs BGE instruction).",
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
    parser.add_argument("--offline", action="store_true", help="Use HashEmbeddingAdapter(64).")
    parser.add_argument("--model", default="BAAI/bge-small-en-v1.5")
    parser.add_argument(
        "--revision",
        default="",
        help="Required immutable Hugging Face commit SHA for live runs.",
    )
    parser.add_argument("--dimension", type=int, default=384)
    parser.add_argument("--top-k", type=int, default=8)
    parser.add_argument("--candidate-k", type=int, default=16)
    parser.add_argument("--warmup-queries", type=int, default=1)
    args = parser.parse_args()

    try:
        raw_embedder, instructed_embedder = build_experiment_embedders(
            offline=args.offline,
            model_name=args.model,
            dimension=args.dimension,
            revision=args.revision,
        )
    except ValueError as exc:
        parser.error(str(exc))

    report = run_pr2_retrieval_experiment(
        args.repo_root,
        dev_dataset_path=args.dev_dataset,
        frozen_dataset_path=args.frozen_dataset,
        raw_embedder=raw_embedder,
        instructed_embedder=instructed_embedder,
        top_k=args.top_k,
        candidate_k=args.candidate_k,
        warmup_queries=args.warmup_queries,
    )
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
