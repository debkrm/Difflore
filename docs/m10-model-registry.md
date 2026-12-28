# Milestone 10 — Model Registry, Versioning & Deployment Recommendation

## 1. Model Registry & Versioning

Difflore tracks baseline model versions in `ModelRegistry` (`src/difflore/eval/registry.py`) and supports instant rollback to `v1.0.0-baseline` without data migration:

| Version | Type | Provider | Status |
| --- | --- | --- | --- |
| `v1.0.0-baseline` | `baseline` | Local (`BaselineBugClassifier` + configured LLM/embedding adapters) | Active |

## 2. Separation of Neural Network / Transformer Fine-Tuning

Neural network / transformer fine-tuning is **not** part of Difflore v1 and is maintained as a **separate standalone project**. Difflore v1 provides:
- Frozen benchmark datasets (`evals/datasets/m10_frozen_benchmark.json`, `evals/datasets/m10_bug_logs_extended.json`)
- Curated, license- and secret-filtered, repository-split JSONL corpus (`evals/datasets/m10_training_corpus/`)

## 3. Deployment Recommendation

Deploy **baseline models + hybrid/lexical retrieval**:
- **Chat / Patch / Docs LLM:** Local Ollama (`llama3.1:8b`) or optional hosted OpenAI/Anthropic behind `LLMAdapter`, grounded via Tree-sitter chunking and Qdrant BM25/hybrid retrieval.
- **Bug-Type Classifier:** `v1.0.0-baseline` (`BaselineBugClassifier`) with `$0.00` cost and `< 0.1 ms` latency.
