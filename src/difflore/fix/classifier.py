"""Classical baseline bug-type classifier and evaluation harness for /fix."""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path

from difflore.fix.log_normalizer import NormalizedErrorLog, normalize_error_log

BUG_CATEGORY_LABELS: dict[str, str] = {
    "assertion_test_failure": "assertion/test failure",
    "type_error": "type error",
    "dependency_import_issue": "dependency/import issue",
    "configuration_environment_issue": "configuration/environment issue",
    "timeout_performance_issue": "timeout/performance issue",
    "authentication_authorization_issue": "authentication/authorization issue",
    "database_data_issue": "database/data issue",
    "unknown": "unknown/needs investigation",
}


@dataclass(frozen=True)
class ClassificationResult:
    """Bug-type classification output with calibrated confidence and evidence."""

    category: str
    label: str
    confidence: float
    is_unknown: bool
    evidence_signals: list[str] = field(default_factory=list)


_CATEGORY_PATTERNS: dict[str, tuple[tuple[re.Pattern[str], float, str], ...]] = {
    "assertion_test_failure": (
        (re.compile(r"\bAssertionError\b", re.I), 3.0, "AssertionError"),
        (re.compile(r"\bassert\s+.+\s*==|\bexpected\b.*\bgot\b", re.I), 2.2, "assertion mismatch"),
        (re.compile(r"\bFAILED\b.*test_|pytest.*failed", re.I), 2.0, "test failure"),
        (re.compile(r"\bAssertionFailedError\b|\bexpect\(.+\)\.to", re.I), 2.5, "test expectation"),
    ),
    "type_error": (
        (re.compile(r"\bTypeError\b", re.I), 3.2, "TypeError"),
        (re.compile(r"\bAttributeError\b.*NoneType", re.I), 2.4, "NoneType AttributeError"),
        (
            re.compile(r"argument.*expected.*got|unsupported operand type", re.I),
            2.2,
            "type mismatch",
        ),
        (re.compile(r"\bValidationError\b.*Input should be", re.I), 1.8, "schema type error"),
    ),
    "dependency_import_issue": (
        (
            re.compile(r"\b(ModuleNotFoundError|ImportError)\b", re.I),
            3.4,
            "Import/ModuleNotFoundError",
        ),
        (re.compile(r"No module named\s+['\"]?[A-Za-z0-9_.-]+", re.I), 2.8, "missing module"),
        (
            re.compile(r"Cannot find module\s+['\"]|ERR_MODULE_NOT_FOUND", re.I),
            2.8,
            "missing JS module",
        ),
        (
            re.compile(r"cannot import name\s+['\"]?[A-Za-z0-9_]+", re.I),
            2.6,
            "broken import symbol",
        ),
    ),
    "configuration_environment_issue": (
        (
            re.compile(r"\bKeyError\b.*(?:ENV|URL|TOKEN|SECRET|PORT|HOST)", re.I),
            2.6,
            "missing env key",
        ),
        (
            re.compile(r"environment variable\b.*\b(not set|missing|required)", re.I),
            2.8,
            "missing env var",
        ),
        (
            re.compile(r"\.env\b|SettingsError|ValidationError.*Settings", re.I),
            2.4,
            "settings/config error",
        ),
        (
            re.compile(r"FileNotFoundError.*(?:\.ya?ml|\.json|\.toml|\.ini|\.env)", re.I),
            2.2,
            "missing config file",
        ),
    ),
    "timeout_performance_issue": (
        (
            re.compile(r"\b(TimeoutError|TimeoutExpired|ReadTimeout|ConnectTimeout)\b", re.I),
            3.2,
            "TimeoutError",
        ),
        (
            re.compile(r"timed out after\s+\d+|deadline exceeded|504 Gateway Time-out", re.I),
            2.8,
            "timeout exceeded",
        ),
        (re.compile(r"\bMemoryError\b|out of memory|OOMKilled", re.I), 2.4, "resource exhaustion"),
    ),
    "authentication_authorization_issue": (
        (
            re.compile(r"\b(401|403)\b.*(Unauthorized|Forbidden)|InvalidToken|JWT", re.I),
            3.0,
            "401/403 auth failure",
        ),
        (
            re.compile(r"\bPermissionError\b|unauthorized|forbidden|invalid credentials", re.I),
            2.5,
            "permission/auth denied",
        ),
        (
            re.compile(r"signature verification failed|token expired|invalid_api_key", re.I),
            2.8,
            "token/signature error",
        ),
    ),
    "database_data_issue": (
        (
            re.compile(r"\b(IntegrityError|OperationalError|ProgrammingError|DataError)\b", re.I),
            3.2,
            "SQLAlchemy/DB error",
        ),
        (
            re.compile(
                r"UNIQUE constraint failed|duplicate key value violates|foreign key constraint",
                re.I,
            ),
            3.0,
            "DB constraint violation",
        ),
        (
            re.compile(r"relation .* does not exist|no such table|alembic", re.I),
            2.6,
            "schema/migration mismatch",
        ),
        (
            re.compile(r"connection refused.*5432|psycopg|sqlite3\.", re.I),
            2.2,
            "database connection/driver",
        ),
    ),
}


class BaselineBugClassifier:
    """Weighted pattern + calibrated-margin baseline classifier with abstention."""

    def __init__(
        self,
        *,
        min_score: float = 1.8,
        confidence_threshold: float = 0.45,
    ) -> None:
        self._min_score = min_score
        self._confidence_threshold = confidence_threshold

    def classify(self, error_log: str | NormalizedErrorLog) -> ClassificationResult:
        """Classify a raw or normalized error log into a bug category or `unknown`."""
        norm = (
            error_log
            if isinstance(error_log, NormalizedErrorLog)
            else normalize_error_log(error_log)
        )
        text = (
            f"{norm.error_type or ''}: {norm.error_message or ''}\n{norm.normalized_text}".strip()
        )
        if not text:
            return ClassificationResult(
                category="unknown",
                label=BUG_CATEGORY_LABELS["unknown"],
                confidence=0.0,
                is_unknown=True,
                evidence_signals=[],
            )

        scores: dict[str, float] = {}
        signals: dict[str, list[str]] = {}
        for category, rules in _CATEGORY_PATTERNS.items():
            total = 0.0
            matched: list[str] = []
            for pattern, weight, desc in rules:
                if pattern.search(text):
                    total += weight
                    matched.append(desc)
            scores[category] = total
            signals[category] = matched

        ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
        best_cat, best_score = ranked[0]
        second_score = ranked[1][1] if len(ranked) > 1 else 0.0

        if best_score < self._min_score:
            conf = round(min(0.35, best_score / max(self._min_score, 1.0) * 0.35), 4)
            return ClassificationResult(
                category="unknown",
                label=BUG_CATEGORY_LABELS["unknown"],
                confidence=conf,
                is_unknown=True,
                evidence_signals=signals.get(best_cat, []),
            )

        # Calibrated confidence from softmax probability + saturation
        exp_scores = {k: math.exp(v) for k, v in scores.items()}
        total_exp = sum(exp_scores.values())
        softmax_prob = exp_scores[best_cat] / total_exp if total_exp else 0.0
        margin_factor = (
            min(1.0, (best_score - second_score) / 2.5) if best_score > second_score else 0.3
        )
        confidence = round(min(0.99, max(0.0, 0.6 * softmax_prob + 0.4 * margin_factor)), 4)

        if confidence < self._confidence_threshold:
            return ClassificationResult(
                category="unknown",
                label=BUG_CATEGORY_LABELS["unknown"],
                confidence=confidence,
                is_unknown=True,
                evidence_signals=signals.get(best_cat, []),
            )

        return ClassificationResult(
            category=best_cat,
            label=BUG_CATEGORY_LABELS[best_cat],
            confidence=confidence,
            is_unknown=False,
            evidence_signals=signals.get(best_cat, []),
        )


def evaluate_bug_classifier(dataset_path: str | Path) -> dict[str, object]:
    """Evaluate `BaselineBugClassifier` against a labeled bug-log JSON dataset."""
    path = Path(dataset_path)
    cases = json.loads(path.read_text(encoding="utf-8"))
    classifier = BaselineBugClassifier()

    total = len(cases)
    correct = 0
    per_class: dict[str, dict[str, int]] = {
        cat: {"tp": 0, "fp": 0, "fn": 0} for cat in BUG_CATEGORY_LABELS
    }

    for case in cases:
        expected = str(case["expected_category"])
        pred = classifier.classify(str(case["error_log"])).category
        if pred == expected:
            correct += 1
            per_class[expected]["tp"] += 1
        else:
            per_class.setdefault(pred, {"tp": 0, "fp": 0, "fn": 0})["fp"] += 1
            per_class.setdefault(expected, {"tp": 0, "fp": 0, "fn": 0})["fn"] += 1

    f1_scores: list[float] = []
    class_metrics: dict[str, dict[str, float]] = {}
    for cat, counts in per_class.items():
        tp, fp, fn = counts["tp"], counts["fp"], counts["fn"]
        if tp + fp + fn == 0:
            continue
        prec = tp / (tp + fp) if (tp + fp) else 0.0
        rec = tp / (tp + fn) if (tp + fn) else 0.0
        f1 = (2 * prec * rec / (prec + rec)) if (prec + rec) else 0.0
        f1_scores.append(f1)
        class_metrics[cat] = {
            "precision": round(prec, 4),
            "recall": round(rec, 4),
            "f1": round(f1, 4),
        }

    accuracy = round(correct / total, 4) if total else 0.0
    macro_f1 = round(sum(f1_scores) / len(f1_scores), 4) if f1_scores else 0.0
    return {
        "total_cases": total,
        "correct": correct,
        "accuracy": accuracy,
        "macro_f1": macro_f1,
        "per_class": class_metrics,
    }
