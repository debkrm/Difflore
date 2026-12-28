# Difflore Cost and Usage Report

## 1. Tracked Telemetry (`usage_records` & `/metrics`)

Every `/ask`, `/fix`, `/pr`, `/docs`, and `repo_index` / `repo_reindex` task records a `UsageRecord` row in PostgreSQL and updates Prometheus counters/summaries:

- **Attribution:** `request_id`, `workspace_id`, `user_id`, `repository_id`, `commit_sha`
- **Model & Task:** `task_type`, `provider`, `model`
- **Consumption:** `prompt_tokens`, `completion_tokens`, `total_tokens`, `tool_calls_count`, `indexing_chunks`, `latency_ms`
- **Cost:** `estimated_cost_micros` (reported in USD via `estimated_cost_usd`)

## 2. Free-Build Local Cost Model

In accordance with the Difflore Free-Build Rule, local adapters (`ollama`, `hash`, `sentence_transformers`, `local`) default to `$0.00` USD. Optional hosted providers (`openai`, `anthropic`) use configurable per-1M-token rates in `src/difflore/core/cost.py`.

## 3. Querying Cost, Usage, and Attribution

- **Aggregated Cost & Usage Summary:**
  `GET /api/v1/usage/summary?workspace_id=<uuid>&repository_id=<uuid>`
  Returns `total_tasks`, `total_tokens`, `total_tool_calls`, `total_indexing_chunks`, `avg_latency_ms`, `estimated_cost_usd`, and `by_task_type` breakdown.
- **Per-Task Records:**
  `GET /api/v1/usage/records?workspace_id=<uuid>`
- **Who Did What, Against Which Repository & Commit:**
  `GET /api/v1/audit/events?workspace_id=<uuid>&repository_id=<uuid>`
- **Prometheus Scrape:**
  `GET /metrics` (`difflore_llm_tokens_total`, `difflore_llm_cost_usd_total`, `difflore_tool_calls_total`, `difflore_task_latency_ms`)
