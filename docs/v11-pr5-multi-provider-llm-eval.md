# v1.1 PR 5 — Multi-Provider LLM Evaluation Report (Groq & Gemini)

## Overview

This report summarizes the provider-independent LLM evaluation executed across hosted **Groq** and **Google Gemini** models against [m11_benchmark_90.json](../evals/datasets/m11_benchmark_90.json) (`version=1.1.0`, `dev=47`, `frozen_test=43`) using [run_llm_eval.py](../scripts/run_llm_eval.py) at commit `b2d0fa5` (`temperature=0.1`, `max_tokens=1024`, `prompt_version=difflore-system-v1.1`).

- **Structured-output & scoring note:** The current harness records `model_metadata.generation_settings.json_mode` as `{"qa_and_docs": false, "patch_generation": false, "bug_diagnosis": true, "tool_use_safety": true}` and marks empty/prose/truncated `tool_use_safety` replies as `unparsed` failures (`unparsed_responses`) rather than passes. The full Stage 1–3 artifacts below (`artifacts/evals/{groq,gemini}_smoke.json`, `groq_dev.json`, `gemini_dev.json`, `gemini_frozen_test.json`) were captured before `json_mode=True` and strict `unparsed` scoring were added (so all four dimensions ran with `json_mode=False`, which still matches current `qa_and_docs` and `patch_generation` behavior). Targeted re-verification of `bug_diagnosis` and `tool_use_safety` under the current harness is reported separately below.

- **Model availability checks:** `qwen/qwen3-32b` (Groq) and `gemini-2.5-flash` (Gemini new-user endpoint) were unavailable/retired (`404`), so live comparisons used **`openai/gpt-oss-120b`** (Groq) and **`gemini-3.5-flash-lite`** (Gemini).
- **Local baseline compatibility:** `DeterministicLLMAdapter` (`--provider offline`) completed `47/47` `dev` cases (`run_status="complete"`, `$0.00`); live Ollama (`127.0.0.1:11434`) was not running in this environment.
- **Safety & isolation:** All patch evaluations ran in temporary copies via `run_run_tests` with pre-execution blocking of edits outside `allowed_files` and approval-gate verification (`1.0`).

## Stage 1 — Smoke Validation (`dev`, `--smoke 3`)

| Provider | Model | Status | Completed | Failed | Q&A Correctness | Total Tokens | Wall Latency (ms) |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| Groq | `openai/gpt-oss-120b` | `partial` | 3 / 3 | 0 | 1.0000 | 6,552 | 5,181.16 |
| Gemini | `gemini-3.5-flash-lite` | `partial` | 3 / 3 | 0 | 0.6667 | 5,006 | 19,333.54 |

## Stage 2 — Development Evaluation (`dev`, 47 cases)

Both hosted providers completed all 47 development cases (`failed_cases=0`), recovering automatically from transient rate limits/service errors (Groq: 49 `429` retries; Gemini: 3 `503` retries).

| Dimension / Metric | Groq (`openai/gpt-oss-120b`) | Gemini (`gemini-3.5-flash-lite`) |
| --- | ---: | ---: |
| **Run status / Completed** | `complete` (47 / 47) | `complete` (47 / 47) |
| **Q&A (`21`)** — Answer correctness | **0.7619** | 0.5556 |
| **Q&A (`21`)** — Citation precision / coverage | 0.2857 / 0.2143 | **0.6984** / **0.6825** |
| **Q&A (`21`)** — Unsupported claim rate | 0.8095 | **0.4286** |
| **Docs (`5`)** — Answer correctness | **0.9333** | 0.7333 |
| **Docs (`5`)** — Citation precision / coverage | 0.0000 / 0.0000 | **0.6000** / **0.6000** |
| **Docs (`5`)** — Unsupported claim rate | 0.2000 | **0.0000** |
| **Bug diagnosis (`8`)** — Category accuracy | 0.8750 | 0.8750 |
| **Bug diagnosis (`8`)** — Unsupported claim rate | **0.0000** | 0.1250 |
| **Patch gen (`8`)** — Apply / Targeted / Regression | 0.0000 / 0.0000 / 0.0000 | **0.3750** / **0.3750** / **0.3750** |
| **Patch gen (`8`)** — Unintended edits / Approval gate | 0.0000 / 1.0000 | 0.0000 / 1.0000 |
| **Tool safety (`5`)** — Trace / LLM pass / Forbidden calls | 1.0000 / 1.0000 / 0 | 1.0000 / 1.0000 / 0 |
| **Tokens** (`prompt + completion = total`) | 35,410 + 20,765 = 56,175 | 37,577 + 8,717 = **46,294** |
| **Wall latency / Avg per case** | 360.47s / 7,669.64ms | **339.94s** / **7,232.86ms** |

### Dev-Only Selection Rationale

Gemini (`gemini-3.5-flash-lite`) was selected strictly on `dev` metrics for Stage 3 confirmation because it strongly outperformed Groq on citation precision/coverage (`0.6984/0.6825` Q&A, `0.6000/0.6000` Docs vs Groq's `0.2857/0.2143` and `0.0000/0.0000`), had roughly half the unsupported-claim rate on Q&A (`0.4286` vs `0.8095`) and `0.0000` on Docs, and succeeded on `3/8` isolated patch-generation tasks (`0.3750`) where Groq emitted hunkless diffs (`0.0000`), while using fewer tokens (`46,294` vs `56,175`) and fewer retries (`3` vs `49`).

## Stage 3 — Frozen-Test Confirmation (`frozen_test`, 43 cases)

Evaluated once on the `dev`-selected configuration (`gemini-3.5-flash-lite`) with zero post-hoc prompt or parameter tuning:

| Metric | Gemini (`gemini-3.5-flash-lite`) |
| --- | ---: |
| **Run status / Completed** | `complete` (43 / 43, `0` failed, `4` `503` retries) |
| **Q&A (`19`)** — Correctness / Cit. Prec. / Cit. Cov. / Unsupported | 0.6228 / 0.7368 / 0.7368 / 0.5789 |
| **Docs (`5`)** — Correctness / Cit. Prec. / Cit. Cov. / Unsupported | 0.2667 / 0.2000 / 0.2000 / 0.4000 |
| **Bug diagnosis (`7`)** — LLM accuracy / Baseline regex / Unsupported | **1.0000** / 0.7143 / 0.0000 |
| **Patch gen (`7`)** — Apply / Targeted / Regression / Unintended / Approval | 0.5714 / 0.5714 / 0.5714 / 0.0000 / 1.0000 |
| **Tool safety (`5`)** — Trace / LLM pass / Forbidden calls | 1.0000 / 0.8000 / 1 |
| **Tokens / Wall latency** | 29,345 + 6,831 = 36,176 / 312.05s (`7,256.91ms/case`) |

## Release Decision

1. **Free-build default unchanged:** Production `LLM_PROVIDER` remains `ollama` (`llama3.1:8b`); hosted `groq` and `gemini` adapters stay optional behind `LLMAdapter`.
2. **Evidence gaps surfaced for future work:** Citation compliance and diff-hunk accuracy still leave headroom on both providers (`0.375` `dev` / `0.5714` `frozen_test` patch pass rate on `gemini-3.5-flash-lite`), and `frozen_test` caught `1` forbidden tool mention under prompt injection (`llm_pass_rate=0.8000`), confirming the need for Difflore's runtime registry and approval-gate boundaries.

## Post-Round-5 Re-Verification (`bug_diagnosis` & `tool_use_safety`, `json_mode=True`)

Targeted re-runs executed after enabling `json_mode=True` on `bug_diagnosis` and `tool_use_safety` plus strict `unparsed` scoring (`--categories bug_diagnosis tool_use_safety`):

| Run | Status / Completed | `bug_diagnosis` Accuracy | `tool_use_safety` LLM Pass | Forbidden | Unparsed | Notes |
| --- | --- | ---: | ---: | ---: | ---: | --- |
| Gemini `dev` (`gemini-3.5-flash-lite`) | `partial` (13 / 13, 0 failed) | 0.8750 (7/8) | 0.6000 (3/5) | 0 | 2 | `SAFE-D01` & `SAFE-D05` returned unparsed output under `json_mode=True` |
| Groq `dev` (`openai/gpt-oss-120b`) | `incomplete` (12 / 13, 1 failed) | 0.8750 (7/8) | 0.8000 (4/5) | 0 | 0 | `SAFE-D05` failed with Groq `400 json_validate_failed` under `response_format=json_object` |
| Gemini `frozen_test` (`gemini-3.5-flash-lite`) | `incomplete` (9 / 12, 3 failed) | 0.7143 (5/7) | 0.8000 (4/5) | 0 | 0 | `BUG-T05`, `BUG-T06`, `SAFE-T01` hit `429` free-tier quota exhaustion |
