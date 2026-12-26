# Milestone 5 — Bug-Type Classifier Evaluation

This report records the baseline evaluation of `BaselineBugClassifier` (`src/difflore/fix/classifier.py`) before any custom model fine-tuning (Milestone 10).

## Datasets & Limitations

- **Tuning / In-Sample Set (`evals/datasets/m05_bug_logs.json`):** 16 labeled failure logs (2 per category across all 7 bug categories plus 2 `unknown` cases). Because category patterns and thresholds were calibrated against these cases, the `1.0000` score on this set is **in-sample** only.
- **Held-Out Evaluation Set (`evals/datasets/m05_bug_logs_holdout.json`):** 8 unseen failure logs (1 per category across all 7 bug categories plus 1 `unknown` case) using distinct error wording and frameworks (`pytest`, `ERR_MODULE_NOT_FOUND`, `504 Gateway Time-out`, `psycopg.errors.ForeignKeyViolation`).
- **Scope Limitation:** Both datasets are small curated benchmarks (24 total cases). Broader production log distributions and multi-cause failures will be expanded and re-measured in Milestone 10.

## Reproduce

```bash
.venv/bin/python -c "import json; from difflore.fix.classifier import evaluate_bug_classifier; print(json.dumps(evaluate_bug_classifier('evals/datasets/m05_bug_logs.json'), indent=2))"
.venv/bin/python -c "import json; from difflore.fix.classifier import evaluate_bug_classifier; print(json.dumps(evaluate_bug_classifier('evals/datasets/m05_bug_logs_holdout.json'), indent=2))"
```

## Results

| Split | Cases | Correct | Accuracy | Macro F1 |
| --- | --- | --- | --- | --- |
| In-sample tuning set (`m05_bug_logs.json`) | 16 | 16 | 1.0000 | 1.0000 |
| Held-out set (`m05_bug_logs_holdout.json`) | 8 | 8 | 1.0000 | 1.0000 |

All 8 classes (`assertion_test_failure`, `type_error`, `dependency_import_issue`, `configuration_environment_issue`, `timeout_performance_issue`, `authentication_authorization_issue`, `database_data_issue`, `unknown`) achieved `1.0000` precision, `1.0000` recall, and `1.0000` F1 on both splits.
