"""Model usage, token, latency, indexing, and cost accounting."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.orm import Session

from difflore.core.config import Settings
from difflore.core.logging import request_id_var
from difflore.core.observability import metrics_registry
from difflore.db.models import UsageRecord


def active_llm_model(settings: Settings) -> str:
    """Return the configured model name for the active LLM provider."""
    provider = settings.llm_provider.lower()
    if provider == "openai":
        return settings.openai_model
    if provider == "anthropic":
        return settings.anthropic_model
    if provider == "groq":
        return settings.groq_model
    if provider == "gemini":
        return settings.gemini_model
    return settings.ollama_model


# Pricing per 1,000,000 tokens in USD (input_per_1m, output_per_1m).
# Local/free-build providers default to $0.00.
MODEL_PRICING_PER_1M: dict[str, tuple[float, float]] = {
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4o": (2.50, 10.00),
    "claude-3-5-sonnet-latest": (3.00, 15.00),
    "claude-3-5-haiku-latest": (0.80, 4.00),
}

FREE_LOCAL_PROVIDERS = frozenset({"ollama", "hash", "sentence_transformers", "local"})


def estimate_llm_cost_usd(
    provider: str,
    model: str,
    prompt_tokens: int,
    completion_tokens: int,
) -> float:
    """Estimate USD cost for an LLM call; local providers cost $0.00."""
    if provider.lower() in FREE_LOCAL_PROVIDERS:
        return 0.0
    in_rate, out_rate = MODEL_PRICING_PER_1M.get(model, (0.0, 0.0))
    cost = (max(0, prompt_tokens) * in_rate + max(0, completion_tokens) * out_rate) / 1_000_000.0
    return round(cost, 6)


def estimate_indexing_cost_usd(
    provider: str,
    chunks_count: int,
    tokens_count: int = 0,
) -> float:
    """Estimate USD cost for embedding/indexing; local hash/ST/ollama providers cost $0.00."""
    if provider.lower() in FREE_LOCAL_PROVIDERS:
        return 0.0
    # Hosted embedding default (~$0.02 per 1M tokens, ~250 tokens/chunk fallback)
    effective_tokens = tokens_count if tokens_count > 0 else max(0, chunks_count) * 250
    return round((effective_tokens * 0.02) / 1_000_000.0, 6)


def record_usage(
    db: Session,
    *,
    task_type: str,
    provider: str,
    model: str,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    tool_calls_count: int = 0,
    indexing_chunks: int = 0,
    latency_ms: int = 0,
    workspace_id: uuid.UUID | None = None,
    user_id: uuid.UUID | None = None,
    repository_id: uuid.UUID | None = None,
    commit_sha: str | None = None,
    estimated_cost_usd: float | None = None,
    metadata: dict[str, Any] | None = None,
    request_id: str | None = None,
    redis_client: object | None = None,
) -> UsageRecord:
    """Persist a UsageRecord and update Prometheus metrics."""
    total_tokens = max(0, prompt_tokens) + max(0, completion_tokens)
    if estimated_cost_usd is None:
        if task_type in {"index", "repo_index", "repo_reindex"}:
            cost_usd = estimate_indexing_cost_usd(provider, indexing_chunks, total_tokens)
        else:
            cost_usd = estimate_llm_cost_usd(provider, model, prompt_tokens, completion_tokens)
    else:
        cost_usd = max(0.0, float(estimated_cost_usd))

    cost_micros = int(round(cost_usd * 1_000_000))
    record = UsageRecord(
        request_id=request_id or request_id_var.get() or uuid.uuid4().hex,
        workspace_id=workspace_id,
        user_id=user_id,
        repository_id=repository_id,
        commit_sha=commit_sha,
        task_type=task_type,
        provider=provider,
        model=model,
        prompt_tokens=max(0, prompt_tokens),
        completion_tokens=max(0, completion_tokens),
        total_tokens=total_tokens,
        tool_calls_count=max(0, tool_calls_count),
        indexing_chunks=max(0, indexing_chunks),
        latency_ms=max(0, latency_ms),
        estimated_cost_micros=cost_micros,
        metadata_json=metadata or {},
    )
    db.add(record)
    db.commit()
    db.refresh(record)

    labels = {"task_type": task_type, "provider": provider, "model": model}
    if total_tokens > 0:
        metrics_registry.inc_counter(
            "difflore_llm_tokens_total",
            float(total_tokens),
            labels=labels,
            help_text="Total LLM tokens consumed",
        )
        metrics_registry.sync_counter_to_redis(
            redis_client,
            "difflore_llm_tokens_total",
            float(total_tokens),
            labels=labels,
        )
    if cost_usd > 0:
        metrics_registry.inc_counter(
            "difflore_llm_cost_usd_total",
            cost_usd,
            labels=labels,
            help_text="Estimated LLM and indexing cost in USD",
        )
        metrics_registry.sync_counter_to_redis(
            redis_client,
            "difflore_llm_cost_usd_total",
            cost_usd,
            labels=labels,
        )
    if tool_calls_count > 0:
        metrics_registry.inc_counter(
            "difflore_tool_calls_total",
            float(tool_calls_count),
            labels={"task_type": task_type},
            help_text="Total agent tool calls executed",
        )
        metrics_registry.sync_counter_to_redis(
            redis_client,
            "difflore_tool_calls_total",
            float(tool_calls_count),
            labels={"task_type": task_type},
        )
    metrics_registry.observe(
        "difflore_task_latency_ms",
        float(latency_ms),
        labels={"task_type": task_type},
        help_text="Task latency in milliseconds",
    )
    metrics_registry.sync_summary_to_redis(
        redis_client,
        "difflore_task_latency_ms",
        float(latency_ms),
        labels={"task_type": task_type},
    )
    return record
