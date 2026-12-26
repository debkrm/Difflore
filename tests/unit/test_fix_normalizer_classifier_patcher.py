"""Unit tests for M05 log normalizer, bug classifier, static patch validator, and Discord /fix."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from difflore.bot.discord_bot import (
    DiscordAskBot,
    build_fix_command_definition,
    format_discord_fix_reply,
)
from difflore.fix.classifier import BaselineBugClassifier, evaluate_bug_classifier
from difflore.fix.log_normalizer import normalize_error_log
from difflore.fix.patcher import validate_unified_diff

pytestmark = pytest.mark.unit


def test_normalize_error_log_redacts_secrets_and_extracts_frames() -> None:
    raw = (
        "\x1b[31m2026-12-26T21:00:00Z ERROR\x1b[0m API_KEY=supersecretvalue123\n"
        "Traceback (most recent call last):\n"
        '  File "/app/src/difflore/billing.py", line 14, in compute_total\n'
        "    return subtotal + tax\n"
        "TypeError: unsupported operand type(s) for +: 'int' and 'str'\n"
    )
    norm = normalize_error_log(raw)
    assert "supersecretvalue123" not in norm.raw_excerpt
    assert "[REDACTED]" in norm.raw_excerpt
    assert "<TIMESTAMP>" in norm.normalized_text
    assert "\x1b" not in norm.normalized_text
    assert norm.error_type == "TypeError"
    assert norm.candidate_files == ["src/difflore/billing.py"]
    assert "compute_total" in norm.candidate_symbols


def test_baseline_classifier_and_dataset_eval() -> None:
    clf = BaselineBugClassifier()
    res = clf.classify("AssertionError: expected 10, got 5")
    assert res.category == "assertion_test_failure"
    assert res.is_unknown is False
    assert res.confidence >= 0.45

    unk = clf.classify("Something failed unexpectedly.")
    assert unk.category == "unknown"
    assert unk.label == "unknown/needs investigation"
    assert unk.is_unknown is True

    metrics = evaluate_bug_classifier("evals/datasets/m05_bug_logs.json")
    assert metrics["total_cases"] == 16
    assert metrics["accuracy"] == 1.0
    assert metrics["macro_f1"] == 1.0

    holdout = evaluate_bug_classifier("evals/datasets/m05_bug_logs_holdout.json")
    assert holdout["total_cases"] == 8
    assert holdout["accuracy"] == 1.0
    assert holdout["macro_f1"] == 1.0


def test_validate_unified_diff_checks_safety_context_and_ast(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "calc.py").write_text(
        "def add(a: int, b: int) -> int:\n    return a - b\n",
        encoding="utf-8",
    )

    good_diff = (
        "--- a/calc.py\n"
        "+++ b/calc.py\n"
        "@@ -1,2 +1,2 @@\n"
        " def add(a: int, b: int) -> int:\n"
        "-    return a - b\n"
        "+    return a + b\n"
    )
    ok = validate_unified_diff(good_diff, repo_dir=repo)
    assert ok.valid is True
    assert ok.touched_files == ["calc.py"]
    assert len(ok.diff_sha256) == 64

    bad_syntax_diff = (
        "--- a/calc.py\n"
        "+++ b/calc.py\n"
        "@@ -1,2 +1,2 @@\n"
        " def add(a: int, b: int) -> int:\n"
        "-    return a - b\n"
        "+    return a +\n"
    )
    syntax_res = validate_unified_diff(bad_syntax_diff, repo_dir=repo)
    assert syntax_res.valid is False
    assert any("syntax error" in err.lower() for err in syntax_res.errors)

    traversal_diff = (
        "--- a/../../etc/passwd\n+++ b/../../etc/passwd\n@@ -1,1 +1,1 @@\n-root:x:0:0\n+hacked\n"
    )
    trav_res = validate_unified_diff(traversal_diff, repo_dir=repo)
    assert trav_res.valid is False

    secret_diff = "--- a/.env\n+++ b/.env\n@@ -1,1 +1,1 @@\n-SECRET=1\n+SECRET=2\n"
    sec_res = validate_unified_diff(secret_diff, repo_dir=repo)
    assert sec_res.valid is False

    ghost_diff = (
        "--- a/src/ghost.py\n+++ b/src/ghost.py\n@@ -1,1 +1,1 @@\n-def broken(:\n+def fixed():\n"
    )
    ghost_res = validate_unified_diff(
        ghost_diff,
        indexed_files={"calc.py": "def add(a: int, b: int) -> int:\n    return a - b\n"},
    )
    assert ghost_res.valid is False
    assert any("not found" in err.lower() for err in ghost_res.errors)


def test_discord_fix_command_and_interaction() -> None:
    cmd = build_fix_command_definition()
    assert cmd["name"] == "fix"
    assert cmd["options"][0]["name"] == "error_input"

    interaction = {
        "id": "fix-int-1",
        "token": "tok-fix-1",
        "channel_id": "chan-1",
        "member": {"user": {"id": "user-9"}},
        "data": {
            "name": "fix",
            "options": [
                {"name": "error_input", "value": "AssertionError: assert 1 == 2"},
                {"name": "repository", "value": "debkrm/calc"},
            ],
        },
    }

    def discord_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"ok": True})

    def api_handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v1/fix"
        return httpx.Response(
            200,
            json={
                "repository": "debkrm/calc",
                "branch": "main",
                "commit_sha": "abc12345",
                "bug_category_label": "assertion/test failure",
                "classifier_confidence": 0.91,
                "root_cause": "Subtraction used instead of addition.",
                "proposed_diff": "--- a/calc.py\n+++ b/calc.py\n@@ -1,1 +1,1 @@\n-a-b\n+a+b",
                "test_plan": ["Run pytest tests/test_calc.py"],
            },
        )

    bot = DiscordAskBot(
        bot_token="tok",
        application_id="app",
        discord_client=httpx.Client(transport=httpx.MockTransport(discord_handler)),
        api_client=httpx.Client(transport=httpx.MockTransport(api_handler)),
    )
    reply = bot.handle_interaction(interaction)
    assert "`/fix` Proposal" in reply
    assert "assertion/test failure" in reply
    assert "```diff" in reply

    long_reply = format_discord_fix_reply(
        {
            "repository": "a/b",
            "branch": "main",
            "root_cause": "x" * 3000,
            "proposed_diff": "",
            "test_plan": [],
        }
    )
    assert len(long_reply) <= 2000
