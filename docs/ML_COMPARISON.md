# ML versus heuristic comparison — Step 4.5A

Run date: 2026-12-10. **This benchmark cannot establish ML improvement.** The local model is incompatible with the current feature metadata, and the benchmark has no independent ranking relevance judgments or fully supported profiles.

## Reproduce

From the repository root:

```sh
.venv/bin/python -m scripts.compare_ml_scoring > /tmp/checker_ml_comparison.json
.venv/bin/python -m pytest -o addopts= -q tests/test_ml_comparison.py tests/test_ml_benchmark.py
```

The JSON includes per-profile candidate IDs, rule statuses/reasons/evidence counts, scores, orders, exclusions, Python/package versions and SHA-256 fingerprints of inputs, relevant implementation, model and metadata. No random sampling or training occurs. A stable scheme-ID tie-break makes equal scores reproducible. Dependencies and local artifacts must match those fingerprints to reproduce this run.

Observed environment: Python 3.12.16; numpy 2.5.5; scikit-learn 1.8.0; joblib 1.6.0; pydantic 2.14.4. Benchmark SHA-256: `0cce41aefcd6493a74c3f26bc241a88ff03dc9193d574928d202d76a8475acf6`. Catalog SHA-256: `b6bdebe31f0622b063a0658310151eb14cdf180e352d320dd1d326633bb100f8`.

## Comparison contract

Read alongside [evaluation](ML_EVALUATION.md), [plan](ML_IMPROVEMENT_PLAN.md) and [benchmark compatibility review](ML_BENCHMARK.md).

The script crosses the same eight benchmark applicant profiles with the same two catalog schemes (16 diagnostic pairs). Each profile has one additional unlabeled pair, for eight additional pairs total. This cross-product is strictly a behavioral diagnostic, not an expanded gold benchmark. Additional facts are not silently presented as engine inputs: their absence is recorded as a metric exclusion.

For each profile, `evaluate_all` runs once. Rejected schemes remain excluded; Likely eligible and Possible retain separate tiers. All methods share the resulting IDs, statuses, reasons and distinct evidence counts. Sorting is tier first, descending evidence second, descending score third, stable ID last. Scores are kept separately without mutating eligibility results. Possible means uncertainty, never confirmed eligibility.

| Arm | Implementation and interpretation |
| --- | --- |
| Existing heuristic | Calls the production `compute_heuristic_score` directly, avoiding automatic ML selection. |
| Corrected heuristic proposal | Offline only: retains 45/30/25 component maxima; awards income headroom only with known income and a positive ceiling, category points only for a known targeted match, and student points only for a confirmed required student. Missing/unrestricted components earn zero. No artificial five-point floor. Zero denotes no scoring evidence, not ineligibility. |
| ML | Requires production-compatible feature metadata, loaded model, classes `[0,1]`, and ten features. Calls `predict_proba` directly; invalid probabilities or any inference failure disable the entire ML arm. Never calls the fallback-enabled `score()` method. |

The heuristic proposal corrects unsupported default rewards; its weights and quality are **not validated**. Unknown and explicit No both earn no points, but remain distinct profile values evaluated by the authoritative rules. These scores are neither approval probabilities nor ground-truth relevance. Historical documentation describes an earlier quota bug; current production extraction already avoids iterating domain strings. Production code is unchanged.

## Actual results

| Observation | Result |
| --- | --- |
| Retained diagnostic pairs | 11 of 16; five rejected by rules |
| Queries with at least two retained candidates | 3 of 8 |
| Existing heuristic scores | 80.0 for all 11 retained pairs |
| Offline corrected heuristic scores | 0.0 for all 11 retained pairs |
| Changed orders, corrected versus existing | 0 of 3 multi-candidate diagnostic queries |
| ML availability | Unavailable: metadata lacks required feature version 2.0 |
| ML scores and order changes | Unavailable, represented by JSON `null`, not fallback scores |
| Cases admitted to quality metrics | 0 |
| Targeted tests | 22 passed in 0.57 seconds |

The three multi-candidate profiles are `pension_age_boundary`, `pension_bpl_unknown`, and `savings_senior`; both heuristic arms order `nsap-ignoaps` before `scss`. This agreement is explained by preserved tiers/evidence and deterministic ties, not evidence of equal recommendation quality. Pending profiles appear only in explicitly unlabelled diagnostics.

## Exclusions and next evaluation

Both pending cases are excluded from quality metrics. All six reviewed cases also have unsupported additional facts, so this conservative comparison excludes them from quality metrics rather than inferring complete compatibility from partial negative checks. The v1-specific script deliberately refuses quality metrics even if someone adds an ad hoc relevance field; a separately reviewed relevance contract is needed first.

No nDCG, Precision@k, Recall@k, eligibility accuracy, F1, calibration or uplift is reported. Source eligibility labels cannot substitute for relevance. The one-pair-per-profile benchmark is insufficient for ranking evaluation, and the diagnostic cross-product adds no labels. Review relevant candidate sets per citizen, resolve unsupported inputs, freeze independent relevance judgments, and supply a compatible artifact before evaluating quality. Then compare within identical rule tiers/evidence groups, report abstention/coverage and per-citizen ranking metrics, and retain an untouched holdout. No retraining or artifact replacement was performed here.
