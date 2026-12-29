"""Run PR 4 90-case benchmark and live local Ollama LLM evaluations."""

from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path

from difflore.agent.llm import DeterministicLLMAdapter, LLMAdapter, OllamaLLMAdapter
from difflore.eval.llm_eval import inspect_ollama_model, run_pr4_benchmark


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    parser = argparse.ArgumentParser(
        description="Run PR 4 90-case benchmark with offline or live local Ollama LLM."
    )
    parser.add_argument("--repo-root", type=Path, default=Path("."))
    parser.add_argument(
        "--benchmark-path",
        type=Path,
        default=Path("evals/datasets/m11_benchmark_90.json"),
    )
    parser.add_argument(
        "--split",
        choices=("dev", "frozen_test", "all"),
        default="dev",
    )
    parser.add_argument("--offline", action="store_true", help="Use DeterministicLLMAdapter.")
    parser.add_argument("--model", default="llama3.1:8b")
    parser.add_argument("--ollama-url", default="http://127.0.0.1:11434")
    parser.add_argument("--prompt-version", default="difflore-system-v1.1")
    parser.add_argument("--temperature", type=float, default=0.1)
    parser.add_argument("--max-tokens", type=int, default=1024)
    parser.add_argument("--timeout-seconds", type=float, default=120.0)
    args = parser.parse_args()

    adapter: LLMAdapter
    model_info: dict[str, object] | None = None
    if args.offline:
        adapter = DeterministicLLMAdapter()
    else:
        adapter = OllamaLLMAdapter(
            base_url=args.ollama_url,
            model=args.model,
            timeout_seconds=args.timeout_seconds,
        )
        model_info = inspect_ollama_model(args.ollama_url, args.model)

    report = run_pr4_benchmark(
        args.repo_root,
        args.benchmark_path,
        adapter,
        split=args.split,
        prompt_version=args.prompt_version,
        max_tokens=args.max_tokens,
        temperature=args.temperature,
        model_info=model_info,
    )
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
