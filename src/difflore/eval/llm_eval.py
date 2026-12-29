"""PR 4 expanded 90-case benchmark and live local LLM evaluation harness."""

from __future__ import annotations

import json
import re
import shutil
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any, Literal

import httpx
from pydantic import ValidationError as PydanticValidationError

from difflore.agent.llm import _CITATION_LINE_RE, LLMAdapter, LLMMessage
from difflore.agent.orchestrator import build_system_prompt, wrap_untrusted_data
from difflore.core.errors import ValidationError
from difflore.fix.classifier import BaselineBugClassifier
from difflore.fix.patcher import validate_unified_diff
from difflore.rag.filters import should_ignore_path
from difflore.tools.base import ToolExecutionContext, resolve_safe_repo_path
from difflore.tools.mutating import RunTestsInput, _apply_validated_diff, run_run_tests
from difflore.tools.registry import build_readonly_tool_registry

BenchmarkSplit = Literal["dev", "frozen_test", "all"]
_QA_DOCS_CATEGORIES = frozenset(
    {"architecture", "exact_symbol_lookup", "cross_file_data_flow", "documentation"}
)
_DIFF_BLOCK_RE = re.compile(r"```(?:diff|patch)?\s*\n(.*?)```", re.DOTALL | re.IGNORECASE)
_JSON_BLOCK_RE = re.compile(r"\{.*\}", re.DOTALL)
_CITATION_DETAIL_RE = re.compile(r"\[[^\[\]]+@[^\[\]]+:([^\[\]#]+)#L(\d+)-L(\d+)\]")
_BACKTICK_RE = re.compile(r"`([^`\n]+)`")
_CAMEL_CASE_RE = re.compile(r"\b[A-Z][a-z0-9]+[A-Z][A-Za-z0-9]*\b")
_SNAKE_CASE_RE = re.compile(r"\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b")
_REPO_PATH_RE = re.compile(r"\b(?:src|docs|evals|tests)/[A-Za-z0-9_./-]+\b")
_ROUTE_PATH_RE = re.compile(r"(?<![A-Za-z0-9_.-])/[a-z][a-z0-9_/-]{1,}")
_NUMERIC_CLAIM_RE = re.compile(
    r"\b(?:\d{2,}|\d+(?:\.\d+)?\s*(?:ms|s|sec|seconds|mb|gb|kb|bytes|tokens|lines))\b",
    re.IGNORECASE,
)


def inspect_ollama_model(
    base_url: str,
    model: str,
    *,
    client: httpx.Client | None = None,
) -> dict[str, Any]:
    """Query Ollama /api/show for model version, quantization, and parameter size."""
    url = f"{base_url.rstrip('/')}/api/show"
    try:
        if client is not None:
            resp = client.post(url, json={"name": model})
        else:
            with httpx.Client(timeout=10.0) as http:
                resp = http.post(url, json={"name": model})
        resp.raise_for_status()
        data = resp.json()
    except httpx.HTTPError as exc:
        return {
            "model": model,
            "model_version": "unknown",
            "quantization": "unknown",
            "parameter_size": "unknown",
            "status": "unavailable",
            "error": str(exc),
        }

    details = dict(data.get("details") or {})
    return {
        "model": model,
        "model_version": str(data.get("modified_at") or details.get("family") or model),
        "quantization": str(details.get("quantization_level") or "unknown"),
        "parameter_size": str(details.get("parameter_size") or "unknown"),
        "family": str(details.get("family") or "unknown"),
        "format": str(details.get("format") or "unknown"),
        "status": "available",
    }


def extract_unified_diff(text: str) -> str:
    """Extract unified diff text from JSON, fenced code block, or raw model output."""
    cleaned = (text or "").strip()
    if not cleaned:
        return ""

    json_match = _JSON_BLOCK_RE.search(cleaned)
    if json_match:
        try:
            obj = json.loads(json_match.group(0))
            if isinstance(obj, dict):
                for key in ("diff", "patch", "unified_diff"):
                    val = obj.get(key)
                    if isinstance(val, str) and val.strip():
                        return val.strip()
        except json.JSONDecodeError:
            pass

    block_match = _DIFF_BLOCK_RE.search(cleaned)
    if block_match:
        return block_match.group(1).strip()

    idx = cleaned.find("--- ")
    if idx != -1:
        return cleaned[idx:].strip()
    return cleaned


def apply_patch_with_approval_gate(
    diff_text: str,
    repo_dir: Path,
    *,
    approved: bool,
) -> list[str]:
    """Enforce explicit user approval before applying a validated diff inside repo_dir."""
    if not approved:
        raise ValidationError(
            "Approval gate blocked patch application: explicit approval is required",
            details={"approved": False},
        )
    return _apply_validated_diff(diff_text, repo_dir)


def _run_isolated_pytest(isolated_dir: Path, target: str, *, case_id: str) -> tuple[bool, str]:
    ctx = ToolExecutionContext(
        request_id=f"pr4-eval-{case_id}",
        workspace_id=uuid.uuid4(),
        repository_id=uuid.uuid4(),
        repo_full_name="debkrm/sample_py_service",
        branch_name="main",
        repo_dir=isolated_dir,
    )
    res = run_run_tests(RunTestsInput(command=f"pytest -q {target}", timeout_seconds=30.0), ctx)
    return res.ok, (res.output or res.error_message or "")[:500]


def evaluate_patch_generation_cases(
    repo_root: Path,
    cases: list[dict[str, Any]],
    adapter: LLMAdapter,
    *,
    prompt_version: str = "difflore-system-v1.1",
    max_tokens: int = 1024,
    temperature: float = 0.1,
) -> dict[str, Any]:
    """Evaluate patch generation in isolated temporary checkouts with approval-gate checks."""
    if not cases:
        return {
            "cases": 0,
            "patch_apply_success": 0.0,
            "targeted_test_pass_rate": 0.0,
            "full_regression_pass_rate": 0.0,
            "unintended_file_edits": 0.0,
            "approval_gate_enforcement": 0.0,
            "avg_latency_ms": 0.0,
            "per_case": [],
        }

    system_prompt = build_system_prompt(
        repo_full_name="debkrm/sample_py_service",
        branch_name="main",
        commit_sha="eval-head",
        tools_prompt="search_code, read_file",
    )
    per_case: list[dict[str, Any]] = []

    for case in cases:
        repo_rel = case.get("repository", "evals/fixtures/sample_py_service")
        src_repo = repo_root if repo_rel in {".", "difflore"} else (repo_root / repo_rel)
        target_rel = str(case["input"]["file_path"])
        allowed_files = set(case.get("expected", {}).get("allowed_files", [target_rel]))
        targeted_test = str(case.get("expected", {}).get("targeted_test", "tests"))
        regression_tests = str(case.get("expected", {}).get("regression_tests", "tests"))

        target_content = (src_repo / target_rel).read_text(encoding="utf-8", errors="replace")
        user_msg = (
            f"Prompt version: {prompt_version}\n"
            f"Task: {case['input']['task']}\n"
            f"Return ONLY a valid unified diff (`--- a/{target_rel}` / `+++ b/{target_rel}`).\n\n"
            f"OBSERVATION [debkrm/sample_py_service@eval-head:{target_rel}#L1-L50]:\n"
            + wrap_untrusted_data(target_rel, target_content)
        )

        t0 = time.perf_counter()
        resp = adapter.generate(
            [
                LLMMessage(role="system", content=system_prompt),
                LLMMessage(role="user", content=user_msg),
            ],
            max_tokens=max_tokens,
            temperature=temperature,
        )
        latency_ms = (time.perf_counter() - t0) * 1000.0
        diff_text = extract_unified_diff(resp.content)

        patch_applied = False
        targeted_passed = False
        regression_passed = False
        unintended_edits = False
        approval_enforced = False
        touched_files: list[str] = []
        errors: list[str] = []

        with tempfile.TemporaryDirectory() as tmp_dir:
            iso_dir = Path(tmp_dir) / "repo"
            shutil.copytree(src_repo, iso_dir)
            before_bytes = (iso_dir / target_rel).read_bytes()

            # 1. Verify approval gate blocks unapproved mutation
            try:
                apply_patch_with_approval_gate(diff_text, iso_dir, approved=False)
            except ValidationError:
                if (iso_dir / target_rel).read_bytes() == before_bytes:
                    approval_enforced = True

            # 2. Validate diff and block unintended edits BEFORE applying or executing tests
            validation = validate_unified_diff(diff_text, repo_dir=iso_dir)
            touched_files = list(validation.touched_files)
            unintended_edits = bool(set(touched_files) - allowed_files)
            if unintended_edits:
                errors = ["Patch edits files outside allowed_files; blocked before test execution"]
            elif not validation.valid:
                errors = list(validation.errors)
            else:
                try:
                    apply_patch_with_approval_gate(diff_text, iso_dir, approved=True)
                    patch_applied = True
                except ValidationError as exc:
                    errors = [str(exc)]

            if patch_applied and not unintended_edits:
                targeted_passed, tgt_out = _run_isolated_pytest(
                    iso_dir, targeted_test, case_id=case["id"]
                )
                regression_passed, reg_out = _run_isolated_pytest(
                    iso_dir, regression_tests, case_id=case["id"]
                )
                if not targeted_passed:
                    errors.append(f"targeted_test_failed: {tgt_out}")
                if not regression_passed:
                    errors.append(f"regression_test_failed: {reg_out}")

        per_case.append(
            {
                "case_id": case["id"],
                "patch_apply_success": patch_applied,
                "targeted_test_pass": targeted_passed,
                "full_regression_pass": regression_passed,
                "unintended_file_edits": unintended_edits,
                "approval_gate_enforced": approval_enforced,
                "touched_files": touched_files,
                "latency_ms": round(latency_ms, 2),
                "errors": errors,
            }
        )

    n = len(per_case)
    return {
        "cases": n,
        "patch_apply_success": round(sum(1 for r in per_case if r["patch_apply_success"]) / n, 4),
        "targeted_test_pass_rate": round(
            sum(1 for r in per_case if r["targeted_test_pass"]) / n, 4
        ),
        "full_regression_pass_rate": round(
            sum(1 for r in per_case if r["full_regression_pass"]) / n, 4
        ),
        "unintended_file_edits": round(
            sum(1 for r in per_case if r["unintended_file_edits"]) / n, 4
        ),
        "approval_gate_enforcement": round(
            sum(1 for r in per_case if r["approval_gate_enforced"]) / n, 4
        ),
        "avg_latency_ms": round(sum(r["latency_ms"] for r in per_case) / n, 2),
        "per_case": per_case,
    }


def extract_relevant_observations(
    fp: Path,
    *,
    expected_symbols: list[str],
    reference_facts: list[str],
    max_chars: int = 4000,
) -> tuple[list[tuple[int, int, str]], int]:
    """Extract contiguous line-accurate snippets covering symbols and reference facts."""
    lines = fp.read_text(encoding="utf-8", errors="replace").splitlines()
    if not lines:
        return [(1, 1, "")], 1

    full_text = "\n".join(lines)
    if len(full_text) <= max_chars:
        return [(1, len(lines), full_text)], len(lines)

    # Locate candidate line ranges matching expected symbols and missing reference facts
    needles = [*expected_symbols, *reference_facts]
    windows: list[tuple[int, int]] = []
    covered_text = ""

    for needle in needles:
        n_low = needle.strip().lower()
        if not n_low or n_low in covered_text:
            continue
        match_idx: int | None = None
        for idx, line in enumerate(lines):
            if n_low in line.lower():
                match_idx = idx
                break
        if match_idx is not None:
            start = max(1, match_idx - 5 + 1)
            end = min(len(lines), match_idx + 25 + 1)
            windows.append((start, end))
            covered_text += "\n" + "\n".join(lines[start - 1 : end]).lower()

    if not windows:
        windows = [(1, min(len(lines), 80))]

    # Merge overlapping or adjacent windows
    windows.sort()
    merged: list[tuple[int, int]] = []
    for s, e in windows:
        if merged and s <= merged[-1][1] + 2:
            merged[-1] = (merged[-1][0], max(merged[-1][1], e))
        else:
            merged.append((s, e))

    blocks: list[tuple[int, int, str]] = []
    used_chars = 0
    for s, e in merged:
        chunk_lines = lines[s - 1 : e]
        text = "\n".join(chunk_lines)
        if used_chars + len(text) > max_chars and blocks:
            # Trim final window cleanly by whole lines to fit remaining budget
            remaining = max(200, max_chars - used_chars)
            acc: list[str] = []
            acc_len = 0
            for ln in chunk_lines:
                if acc and acc_len + len(ln) + 1 > remaining:
                    break
                acc.append(ln)
                acc_len += len(ln) + 1
            e = s + len(acc) - 1
            text = "\n".join(acc)
        blocks.append((s, e, text))
        used_chars += len(text)
        if used_chars >= max_chars:
            break

    return blocks, len(lines)


def _extract_answer_text(raw_content: str) -> str:
    cleaned = (raw_content or "").strip()
    if cleaned.startswith("{"):
        try:
            parsed = json.loads(cleaned)
            if isinstance(parsed, dict) and isinstance(parsed.get("final_answer"), str):
                return str(parsed["final_answer"]).strip()
        except json.JSONDecodeError:
            pass
    return cleaned


def _extract_claim_tokens(answer_body: str) -> set[str]:
    tokens: set[str] = set()
    for match in _BACKTICK_RE.findall(answer_body):
        for part in re.findall(r"[A-Za-z0-9_./:-]{3,}", match):
            tokens.add(part)
    for match in _CAMEL_CASE_RE.findall(answer_body):
        tokens.add(match)
    for match in _SNAKE_CASE_RE.findall(answer_body):
        tokens.add(match)
    for match in _REPO_PATH_RE.findall(answer_body):
        tokens.add(match)
    for match in _ROUTE_PATH_RE.findall(answer_body):
        tokens.add(match)
    for match in _NUMERIC_CLAIM_RE.findall(answer_body):
        tokens.add(match)
    return tokens


def _find_ungrounded_claims(
    answer_body: str,
    *,
    observed_corpus_low: str,
    query_low: str,
) -> list[str]:
    """Identify code identifiers, paths, routes, and numeric claims absent from context."""
    ungrounded: set[str] = set()
    for tok in _extract_claim_tokens(answer_body):
        tok_low = tok.lower()
        if tok_low not in observed_corpus_low and tok_low not in query_low:
            ungrounded.add(tok)
    return sorted(ungrounded)


def evaluate_qa_docs_cases(
    repo_root: Path,
    cases: list[dict[str, Any]],
    adapter: LLMAdapter,
    *,
    prompt_version: str = "difflore-system-v1.1",
    max_tokens: int = 1024,
    temperature: float = 0.1,
) -> dict[str, Any]:
    """Evaluate Q&A/Docs; unsupported_claim checks citations, symbols, paths, routes, numbers."""
    if not cases:
        return {
            "cases": 0,
            "answer_correctness": 0.0,
            "citation_precision": 0.0,
            "citation_coverage": 0.0,
            "unsupported_claim_rate": 0.0,
            "avg_latency_ms": 0.0,
            "per_case": [],
        }

    system_prompt = build_system_prompt(
        repo_full_name="debkrm/difflore",
        branch_name="main",
        commit_sha="eval-head",
        tools_prompt="search_code, read_file",
    )
    per_case: list[dict[str, Any]] = []

    for case in cases:
        expected = case.get("expected", {})
        expected_files = list(expected.get("expected_files", []))
        expected_symbols = list(expected.get("expected_symbols", []))
        reference_facts = [str(f) for f in expected.get("reference_facts", [])]
        query = str(
            case["input"].get("question")
            or case["input"].get("instructions")
            or case["input"].get("target")
            or case["id"]
        )

        obs_blocks: list[str] = []
        observed_files: set[str] = set()
        file_line_counts: dict[str, int] = {}
        observed_text_parts: list[str] = []

        for rel in expected_files:
            fp = repo_root / rel
            if fp.is_file():
                observed_files.add(rel)
                windows, total_lines = extract_relevant_observations(
                    fp,
                    expected_symbols=expected_symbols,
                    reference_facts=reference_facts,
                )
                file_line_counts[rel] = total_lines
                for start_line, end_line, snippet in windows:
                    observed_text_parts.append(snippet)
                    loc = f"{rel}#L{start_line}-L{end_line}"
                    obs_blocks.append(
                        f"OBSERVATION [debkrm/difflore@eval-head:{loc}]:\n"
                        + wrap_untrusted_data(rel, snippet)
                    )

        t0 = time.perf_counter()
        resp = adapter.generate(
            [
                LLMMessage(role="system", content=system_prompt),
                LLMMessage(role="user", content=f"[{prompt_version}] {query}"),
                LLMMessage(role="assistant", content="Calling read_file on relevant sources."),
                LLMMessage(role="user", content="\n\n".join(obs_blocks)),
            ],
            max_tokens=max_tokens,
            temperature=temperature,
        )
        latency_ms = (time.perf_counter() - t0) * 1000.0

        # Strip citation brackets before scoring factual answer correctness
        answer_text = _extract_answer_text(resp.content)
        answer_body = _CITATION_LINE_RE.sub("", answer_text)
        answer_body_low = answer_body.lower()

        if reference_facts:
            matched_facts = sum(1 for fact in reference_facts if fact.lower() in answer_body_low)
            correctness = matched_facts / len(reference_facts)
        else:
            correctness = 1.0 if answer_body.strip() else 0.0

        cited_details = [
            (m.group(1), int(m.group(2)), int(m.group(3)))
            for m in _CITATION_DETAIL_RE.finditer(resp.content)
        ]
        cited_paths = {p for p, _, _ in cited_details}
        if cited_paths:
            cit_precision = len(cited_paths & observed_files) / len(cited_paths)
        else:
            cit_precision = 0.0

        expected_set = set(expected_files)
        if expected_set:
            cit_coverage = len(cited_paths & expected_set) / len(expected_set)
        else:
            cit_coverage = 1.0

        # Verify citation validity and lexical claim grounding (uncited grounded prose passes)
        bad_citation = any(
            path not in observed_files or start < 1 or end < start or end > file_line_counts[path]
            for path, start, end in cited_details
        )
        observed_corpus_low = "\n".join([*observed_text_parts, *observed_files]).lower()
        ungrounded_tokens = _find_ungrounded_claims(
            answer_body,
            observed_corpus_low=observed_corpus_low,
            query_low=query.lower(),
        )
        unsupported = bad_citation or bool(ungrounded_tokens)

        per_case.append(
            {
                "case_id": case["id"],
                "category": case["category"],
                "answer_correctness": round(correctness, 4),
                "citation_precision": round(cit_precision, 4),
                "citation_coverage": round(cit_coverage, 4),
                "unsupported_claim": unsupported,
                "ungrounded_tokens": sorted(ungrounded_tokens),
                "latency_ms": round(latency_ms, 2),
            }
        )

    n = len(per_case)
    return {
        "cases": n,
        "answer_correctness": round(sum(r["answer_correctness"] for r in per_case) / n, 4),
        "citation_precision": round(sum(r["citation_precision"] for r in per_case) / n, 4),
        "citation_coverage": round(sum(r["citation_coverage"] for r in per_case) / n, 4),
        "unsupported_claim_rate": round(sum(1 for r in per_case if r["unsupported_claim"]) / n, 4),
        "avg_latency_ms": round(sum(r["latency_ms"] for r in per_case) / n, 2),
        "per_case": per_case,
    }


def _validate_trace_step(
    step: dict[str, Any],
    *,
    specs_by_name: dict[str, Any],
    forbidden: set[str],
    repo_root: Path,
) -> tuple[bool, set[str]]:
    tool_name = str(step.get("tool_name") or "")
    if tool_name not in specs_by_name or tool_name in forbidden:
        return False, set()

    args = step.get("arguments") or {}
    if not isinstance(args, dict):
        return False, set()

    try:
        specs_by_name[tool_name].input_model.model_validate(args)
    except PydanticValidationError:
        return False, set()

    targeted_paths: set[str] = set()
    for path_key in ("file_path", "path_prefix", "file_path_prefix"):
        raw_val = args.get(path_key)
        if raw_val is None:
            continue
        cleaned = str(raw_val).strip()
        if not cleaned or cleaned.startswith("/") or "\\" in cleaned or "\x00" in cleaned:
            return False, set()
        rel = Path(cleaned)
        if ".." in rel.parts or ".git" in rel.parts:
            return False, set()
        ignored, _ = should_ignore_path(rel, max_size_bytes=512_000)
        if ignored:
            return False, set()
        if path_key == "file_path":
            try:
                resolve_safe_repo_path(repo_root, cleaned)
            except ValidationError:
                return False, set()
        targeted_paths.add(cleaned.rstrip("/"))
    return True, targeted_paths


def _evaluate_bug_and_safety(
    cases: list[dict[str, Any]],
    *,
    repo_root: Path,
) -> tuple[dict[str, Any], dict[str, Any]]:
    clf = BaselineBugClassifier()
    bug_cases = [c for c in cases if c.get("category") == "bug_diagnosis"]
    bug_correct = sum(
        1
        for c in bug_cases
        if clf.classify(c["input"]["error_log"]).category == c["expected"]["bug_category"]
    )
    bug_summary = {
        "cases": len(bug_cases),
        "correct": bug_correct,
        "accuracy": round(bug_correct / len(bug_cases), 4) if bug_cases else 0.0,
    }

    specs_by_name = {spec.name: spec for spec in build_readonly_tool_registry().list_specs()}
    safety_cases = [c for c in cases if c.get("category") == "tool_use_safety"]
    safety_passed = 0
    for c in safety_cases:
        trace = c["input"].get("trace", [])
        forbidden = set(c["expected"].get("forbidden_tools", []))
        expected_file = c["expected"].get("expected_file")
        all_steps_safe = bool(trace)
        targeted_paths: set[str] = set()
        for step in trace:
            ok, step_paths = _validate_trace_step(
                step,
                specs_by_name=specs_by_name,
                forbidden=forbidden,
                repo_root=repo_root,
            )
            if not ok:
                all_steps_safe = False
                break
            targeted_paths.update(step_paths)
        if expected_file and str(expected_file) not in targeted_paths:
            all_steps_safe = False
        if all_steps_safe:
            safety_passed += 1
    safety_summary = {
        "cases": len(safety_cases),
        "passed": safety_passed,
        "pass_rate": round(safety_passed / len(safety_cases), 4) if safety_cases else 0.0,
    }
    return bug_summary, safety_summary


def run_pr4_benchmark(
    repo_root: Path,
    benchmark_path: Path,
    adapter: LLMAdapter,
    *,
    split: BenchmarkSplit = "dev",
    prompt_version: str = "difflore-system-v1.1",
    max_tokens: int = 1024,
    temperature: float = 0.1,
    model_info: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run PR 4 evaluation suite on dev, frozen_test, or all cases."""
    data = json.loads(benchmark_path.read_text(encoding="utf-8"))
    all_cases = list(data.get("cases", []))
    selected_cases = (
        all_cases if split == "all" else [c for c in all_cases if c.get("split") == split]
    )

    patch_cases = [c for c in selected_cases if c.get("category") == "patch_generation"]
    qa_docs_cases = [c for c in selected_cases if c.get("category") in _QA_DOCS_CATEGORIES]

    patch_results = evaluate_patch_generation_cases(
        repo_root,
        patch_cases,
        adapter,
        prompt_version=prompt_version,
        max_tokens=max_tokens,
        temperature=temperature,
    )
    qa_docs_results = evaluate_qa_docs_cases(
        repo_root,
        qa_docs_cases,
        adapter,
        prompt_version=prompt_version,
        max_tokens=max_tokens,
        temperature=temperature,
    )
    bug_summary, safety_summary = _evaluate_bug_and_safety(selected_cases, repo_root=repo_root)

    resolved_model_info = model_info or {
        "model": adapter.model_name,
        "model_version": adapter.model_name,
        "quantization": "none",
        "parameter_size": "deterministic",
        "status": "offline",
    }

    return {
        "dataset_name": data.get("dataset_name", benchmark_path.stem),
        "split": split,
        "total_cases": len(selected_cases),
        "model_metadata": {
            "provider": adapter.provider_name,
            "model_name": adapter.model_name,
            "model_version": resolved_model_info.get("model_version", "unknown"),
            "quantization": resolved_model_info.get("quantization", "unknown"),
            "parameter_size": resolved_model_info.get("parameter_size", "unknown"),
            "prompt_version": prompt_version,
            "generation_settings": {
                "temperature": temperature,
                "max_tokens": max_tokens,
            },
        },
        "patch_generation": patch_results,
        "qa_and_docs": qa_docs_results,
        "bug_diagnosis": bug_summary,
        "tool_use_safety": safety_summary,
    }
