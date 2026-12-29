"""Run provider-independent 90-case LLM evaluations (offline, Ollama, Groq, Gemini, etc.)."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

from difflore.core.config import get_settings
from difflore.core.errors import ValidationError
from difflore.core.logging import redact_secrets
from difflore.eval.llm_eval import build_eval_llm_adapter, run_llm_benchmark


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    parser = argparse.ArgumentParser(
        description="Run provider-independent 90-case LLM benchmark across local/hosted providers."
    )
    parser.add_argument("--repo-root", type=Path, default=Path("."))
    parser.add_argument(
        "--benchmark-path",
        type=Path,
        default=Path("evals/datasets/m11_benchmark_90.json"),
    )
    parser.add_argument(
        "--provider",
        choices=("offline", "deterministic", "ollama", "groq", "gemini", "openai", "anthropic"),
        default="offline",
    )
    parser.add_argument(
        "--model",
        default=None,
        help="Provider model ID (defaults to the configured model for --provider).",
    )
    parser.add_argument("--base-url", default=None, help="Optional provider API base URL.")
    parser.add_argument(
        "--split",
        choices=("dev", "frozen_test", "all"),
        default="dev",
    )
    parser.add_argument(
        "--categories",
        nargs="+",
        default=None,
        help="Optional subset of benchmark categories to execute.",
    )
    parser.add_argument(
        "--smoke",
        type=int,
        default=None,
        help="Run a partial smoke test with at most N cases (marks run_status='partial').",
    )
    parser.add_argument("--prompt-version", default="difflore-system-v1.1")
    parser.add_argument("--temperature", type=float, default=0.1)
    parser.add_argument("--max-tokens", type=int, default=1024)
    parser.add_argument("--timeout-seconds", type=float, default=120.0)
    parser.add_argument("--max-retries", type=int, default=2)
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Optional path to write the JSON evaluation report.",
    )
    args = parser.parse_args()

    settings = get_settings()
    try:
        adapter, model_info = build_eval_llm_adapter(
            args.provider,
            model=args.model,
            settings=settings,
            base_url=args.base_url,
            timeout_seconds=args.timeout_seconds,
            max_retries=args.max_retries,
        )
    except ValidationError as exc:
        print(f"Configuration error: {redact_secrets(str(exc))}", file=sys.stderr)
        sys.exit(2)

    report = run_llm_benchmark(
        args.repo_root,
        args.benchmark_path,
        adapter,
        split=args.split,
        prompt_version=args.prompt_version,
        max_tokens=args.max_tokens,
        temperature=args.temperature,
        timeout_seconds=args.timeout_seconds,
        max_retries=args.max_retries,
        model_info=model_info,
        categories=args.categories,
        smoke_limit=args.smoke,
    )
    rendered = redact_secrets(json.dumps(report, indent=2))
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)


if __name__ == "__main__":
    main()
