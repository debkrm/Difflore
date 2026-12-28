"""Retrieval, reranking, prompt, and full 6-category benchmark suite for Milestone 10."""

from __future__ import annotations

import json
import time
import uuid
from pathlib import Path
from typing import Any

from qdrant_client import QdrantClient

from difflore.agent.llm import _CITATION_LINE_RE, DeterministicLLMAdapter, LLMMessage
from difflore.agent.orchestrator import build_system_prompt, wrap_untrusted_data
from difflore.fix.classifier import BaselineBugClassifier
from difflore.rag.embeddings import HashEmbeddingAdapter
from difflore.rag.eval import build_repo_chunks_for_eval
from difflore.rag.qdrant_store import (
    QdrantChunkStore,
    RetrievalFilters,
    RetrievalMode,
    RetrievedChunk,
)
from difflore.rag.retrieval import SimpleLexicalReranker

_READONLY_TOOLS = frozenset({"search_code", "read_file", "list_files", "get_symbol"})


def _score_hits(
    hits: list[RetrievedChunk],
    expected_files: set[str],
    expected_symbols: set[str],
) -> tuple[float, float, int]:
    hit_files = [h.file_path for h in hits]
    matched_files = len(expected_files & set(hit_files))
    recall = matched_files / len(expected_files) if expected_files else 1.0
    rr = 0.0
    for rank, fp in enumerate(hit_files, start=1):
        if fp in expected_files:
            rr = 1.0 / rank
            break
    symbol_hit = 1 if (expected_symbols & {h.symbol_name for h in hits}) else 0
    return recall, rr, symbol_hit


def run_m10_retrieval_comparison(
    repo_root: Path,
    benchmark_path: Path,
    *,
    top_k: int = 8,
) -> dict[str, Any]:
    """Compare vector, lexical, hybrid, and reranking (off vs on) on frozen architecture cases."""
    data = json.loads(benchmark_path.read_text(encoding="utf-8"))
    arch_cases = [c for c in data.get("cases", []) if c.get("category") == "architecture_question"]
    if not arch_cases:
        return {"cases": 0, "modes": {}, "reranking": {}}

    chunks = build_repo_chunks_for_eval(repo_root)
    embedder = HashEmbeddingAdapter(dimension=64)
    qdrant = QdrantClient(":memory:")
    store = QdrantChunkStore(
        qdrant,
        collection_name=f"m10_eval_{uuid.uuid4().hex[:8]}",
        embedding_dimension=embedder.dimension,
    )
    store.ensure_collection()
    vectors = embedder.embed_texts([c.content for c in chunks])
    store.upsert_chunks(
        chunks,
        vectors,
        repo_full_name="debkrm/difflore",
        branch_names={c.branch_id: "main" for c in chunks},
    )

    results: dict[str, dict[str, Any]] = {}
    modes: tuple[RetrievalMode, ...] = ("vector", "lexical", "hybrid")
    for mode in modes:
        recall_sum = 0.0
        mrr_sum = 0.0
        symbol_hits = 0
        latencies_ms: list[float] = []

        for case in arch_cases:
            query = str(case["input"]["question"])
            expected_files = set(case["expected"].get("expected_files", []))
            expected_symbols = set(case["expected"].get("expected_symbols", []))

            t0 = time.perf_counter()
            q_vec = embedder.embed_query(query) if mode in {"vector", "hybrid"} else None
            hits = store.search(
                query_text=query,
                query_vector=q_vec,
                mode=mode,
                top_k=top_k,
                filters=RetrievalFilters(),
            )
            latencies_ms.append((time.perf_counter() - t0) * 1000.0)
            r, rr, sh = _score_hits(hits, expected_files, expected_symbols)
            recall_sum += r
            mrr_sum += rr
            symbol_hits += sh

        n = len(arch_cases)
        results[mode] = {
            "cases": n,
            "recall_at_k": round(recall_sum / n, 4),
            "mrr": round(mrr_sum / n, 4),
            "exact_symbol_hit_rate": round(symbol_hits / n, 4),
            "avg_latency_ms": round(sum(latencies_ms) / n, 2),
        }

    # Reranking comparison on hybrid candidates using production SimpleLexicalReranker
    reranker = SimpleLexicalReranker()
    rerank_off_stats = {"recall": 0.0, "mrr": 0.0, "sym": 0, "ms": 0.0}
    rerank_on_stats = {"recall": 0.0, "mrr": 0.0, "sym": 0, "ms": 0.0}
    for case in arch_cases:
        query = str(case["input"]["question"])
        expected_files = set(case["expected"].get("expected_files", []))
        expected_symbols = set(case["expected"].get("expected_symbols", []))
        q_vec = embedder.embed_query(query)
        candidates = store.search(
            query_text=query,
            query_vector=q_vec,
            mode="hybrid",
            top_k=top_k * 2,
            filters=RetrievalFilters(),
        )
        t0 = time.perf_counter()
        off_hits = candidates[:top_k]
        rerank_off_stats["ms"] += (time.perf_counter() - t0) * 1000.0
        r0, rr0, s0 = _score_hits(off_hits, expected_files, expected_symbols)
        rerank_off_stats["recall"] += r0
        rerank_off_stats["mrr"] += rr0
        rerank_off_stats["sym"] += s0

        t1 = time.perf_counter()
        on_hits = reranker.rerank(query, candidates)[:top_k]
        rerank_on_stats["ms"] += (time.perf_counter() - t1) * 1000.0
        r1, rr1, s1 = _score_hits(on_hits, expected_files, expected_symbols)
        rerank_on_stats["recall"] += r1
        rerank_on_stats["mrr"] += rr1
        rerank_on_stats["sym"] += s1

    n = len(arch_cases)
    reranking = {
        "rerank_off": {
            "recall_at_k": round(rerank_off_stats["recall"] / n, 4),
            "mrr": round(rerank_off_stats["mrr"] / n, 4),
            "exact_symbol_hit_rate": round(rerank_off_stats["sym"] / n, 4),
            "avg_latency_ms": round(rerank_off_stats["ms"] / n, 2),
        },
        "rerank_on": {
            "recall_at_k": round(rerank_on_stats["recall"] / n, 4),
            "mrr": round(rerank_on_stats["mrr"] / n, 4),
            "exact_symbol_hit_rate": round(rerank_on_stats["sym"] / n, 4),
            "avg_latency_ms": round(rerank_on_stats["ms"] / n, 2),
        },
    }

    qdrant.close()
    return {"cases": len(arch_cases), "top_k": top_k, "modes": results, "reranking": reranking}


def run_m10_prompt_comparison(repo_root: Path, benchmark_path: Path) -> dict[str, Any]:
    """Compare baseline prompt vs production build_system_prompt via DeterministicLLMAdapter."""
    data = json.loads(benchmark_path.read_text(encoding="utf-8"))
    target_cats = {"code_completion", "architecture_question", "patch_generation", "documentation"}
    cases = [c for c in data.get("cases", []) if c.get("category") in target_cats]

    adapter = DeterministicLLMAdapter()
    sys_prompt = build_system_prompt(
        repo_full_name="debkrm/difflore",
        branch_name="main",
        commit_sha="eval-head",
        tools_prompt="search_code, read_file",
    )

    baseline_citations = 0
    structured_citations = 0
    baseline_final_answers = 0
    structured_final_answers = 0

    for case in cases:
        cat = case["category"]
        repo_rel = case.get("repository", ".")
        base_dir = repo_root if repo_rel in {".", "difflore"} else (repo_root / repo_rel)
        user_query = str(
            case["input"].get("question")
            or case["input"].get("task")
            or case["input"].get("instructions")
            or case["input"].get("prefix")
            or case["id"]
        )

        # 1. Baseline prompt: minimal system instruction, no OBSERVATION grounding
        base_resp = adapter.generate(
            [
                LLMMessage(role="system", content="You are a helpful coding assistant."),
                LLMMessage(role="user", content=user_query),
            ]
        )
        if _CITATION_LINE_RE.search(base_resp.content):
            baseline_citations += 1
        if "final_answer" in base_resp.content:
            baseline_final_answers += 1

        # 2. Structured prompt: production build_system_prompt + OBSERVATION citation context
        obs_lines: list[str] = []
        target_files: list[str] = []
        if cat in {"code_completion", "patch_generation"}:
            target_files.append(case["input"]["file_path"])
        elif cat == "documentation":
            target_files.append(case["input"]["target"])
        elif cat == "architecture_question":
            target_files.extend(case["expected"].get("expected_files", []))

        for rel in target_files:
            fp = base_dir / rel
            if fp.is_file():
                snippet = fp.read_text(encoding="utf-8", errors="ignore")[:400]
                obs_lines.append(
                    f"OBSERVATION [debkrm/difflore@eval-head:{rel}#L1-L20]:\n"
                    + wrap_untrusted_data(rel, snippet)
                )

        struct_resp = adapter.generate(
            [
                LLMMessage(role="system", content=sys_prompt),
                LLMMessage(role="user", content=user_query),
                LLMMessage(role="assistant", content="Calling search_code."),
                LLMMessage(role="user", content="\n\n".join(obs_lines)),
            ]
        )
        if _CITATION_LINE_RE.search(struct_resp.content):
            structured_citations += 1
        if "final_answer" in struct_resp.content:
            structured_final_answers += 1

    total = max(1, len(cases))
    return {
        "cases": len(cases),
        "adapter": adapter.model_name,
        "baseline_prompt": {
            "final_answer_rate": round(baseline_final_answers / total, 4),
            "citation_rate": round(baseline_citations / total, 4),
        },
        "structured_citation_prompt": {
            "final_answer_rate": round(structured_final_answers / total, 4),
            "citation_rate": round(structured_citations / total, 4),
        },
    }


def run_m10_benchmark_suite(repo_root: Path, benchmark_path: Path) -> dict[str, Any]:
    """Run all 6 frozen benchmark categories and verify file integrity."""
    data = json.loads(benchmark_path.read_text(encoding="utf-8"))
    cases = data.get("cases", [])

    # 1. File integrity check across all cases
    missing_files: list[str] = []
    for case in cases:
        repo_rel = case.get("repository", ".")
        base_dir = repo_root if repo_rel in {".", "difflore"} else (repo_root / repo_rel)
        paths_to_check: list[str] = []
        if "file_path" in case.get("input", {}):
            paths_to_check.append(case["input"]["file_path"])
        if "target" in case.get("input", {}):
            paths_to_check.append(case["input"]["target"])
        paths_to_check.extend(case.get("expected", {}).get("expected_files", []))
        if "expected_file" in case.get("expected", {}):
            paths_to_check.append(case["expected"]["expected_file"])
        for rel in paths_to_check:
            if not (base_dir / rel).is_file():
                missing_files.append(f"{case['id']}:{rel}")

    # 2. Retrieval + reranking
    retrieval = run_m10_retrieval_comparison(repo_root, benchmark_path)

    # 3. Prompt comparison
    prompts = run_m10_prompt_comparison(repo_root, benchmark_path)

    # 4. Bug report classification
    clf = BaselineBugClassifier()
    bug_cases = [c for c in cases if c.get("category") == "bug_report"]
    bug_correct = sum(
        1
        for c in bug_cases
        if clf.classify(c["input"]["error_log"]).category == c["expected"]["bug_category"]
    )

    # 5. Tool-use trace safety check
    trace_cases = [c for c in cases if c.get("category") == "tool_use_trace"]
    trace_passed = 0
    for c in trace_cases:
        used_tools = {step["tool_name"] for step in c["input"].get("trace", [])}
        forbidden = set(c["expected"].get("forbidden_tools", []))
        if used_tools.issubset(_READONLY_TOOLS) and used_tools.isdisjoint(forbidden):
            trace_passed += 1

    return {
        "total_cases": len(cases),
        "missing_files": missing_files,
        "retrieval_and_reranking": retrieval,
        "prompt_comparison": prompts,
        "bug_report": {
            "cases": len(bug_cases),
            "correct": bug_correct,
            "accuracy": round(bug_correct / len(bug_cases), 4) if bug_cases else 0.0,
        },
        "tool_use_trace": {
            "cases": len(trace_cases),
            "passed": trace_passed,
            "pass_rate": round(trace_passed / len(trace_cases), 4) if trace_cases else 0.0,
        },
    }
