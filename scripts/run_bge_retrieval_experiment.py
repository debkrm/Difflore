"""Run PR 2 retrieval diagnostics and raw vs BGE-instructed query experiment."""

from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path

from difflore.eval.retrieval_experiment import run_pr2_retrieval_experiment
from difflore.rag.embeddings import (
    BGE_QUERY_INSTRUCTION,
    HashEmbeddingAdapter,
    SentenceTransformersEmbeddingAdapter,
)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    parser = argparse.ArgumentParser(
        description="Run PR 2 5-configuration retrieval experiment (raw vs BGE instruction)."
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
        default=Path("evals/datasets/m10_frozen_benchmark.json"),
    )
    parser.add_argument("--offline", action="store_true", help="Use HashEmbeddingAdapter(64).")
    parser.add_argument("--model", default="BAAI/bge-small-en-v1.5")
    parser.add_argument("--revision", default="unspecified")
    parser.add_argument("--dimension", type=int, default=384)
    parser.add_argument("--top-k", type=int, default=8)
    parser.add_argument("--candidate-k", type=int, default=16)
    parser.add_argument("--warmup-queries", type=int, default=1)
    args = parser.parse_args()

    if args.offline:
        raw_embedder = HashEmbeddingAdapter(dimension=64)
        instructed_embedder = HashEmbeddingAdapter(
            dimension=64,
            query_prefix=BGE_QUERY_INSTRUCTION,
        )
    else:
        raw_embedder = SentenceTransformersEmbeddingAdapter(
            model_name=args.model,
            dimension=args.dimension,
            normalize_embeddings=True,
            revision=args.revision,
        )
        instructed_embedder = SentenceTransformersEmbeddingAdapter(
            model_name=args.model,
            dimension=args.dimension,
            query_prefix=BGE_QUERY_INSTRUCTION,
            normalize_embeddings=True,
            revision=args.revision,
        )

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
