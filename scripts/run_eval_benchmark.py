"""Configurable M10 evaluation runner injecting EmbeddingAdapter from Settings."""

from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path

from difflore.core.config import get_settings
from difflore.eval.benchmark import run_m10_benchmark_suite
from difflore.rag.embeddings import HashEmbeddingAdapter, create_embedding_adapter


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    parser = argparse.ArgumentParser(description="Run Difflore evaluation benchmark suite.")
    parser.add_argument("--repo-root", type=Path, default=Path("."))
    parser.add_argument(
        "--benchmark-path",
        type=Path,
        default=Path("evals/datasets/m10_frozen_benchmark.json"),
    )
    parser.add_argument("--offline", action="store_true", help="Use HashEmbeddingAdapter(64).")
    parser.add_argument("--top-k", type=int, default=8)
    parser.add_argument("--candidate-k", type=int, default=16)
    parser.add_argument("--warmup-queries", type=int, default=1)
    args = parser.parse_args()

    embedder = (
        HashEmbeddingAdapter(dimension=64)
        if args.offline
        else create_embedding_adapter(get_settings())
    )
    report = run_m10_benchmark_suite(
        args.repo_root,
        args.benchmark_path,
        embedder=embedder,
        top_k=args.top_k,
        candidate_k=args.candidate_k,
        warmup_queries=args.warmup_queries,
    )
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
