# Ranking-quality baseline — Step 4.5B

Status: protocol and metric utilities only. **Precision@5/10 and NDCG@5/10 are unavailable for the current benchmark.** Its eight eligibility cases contain no independent relevance labels and have unsupported facts. No model-quality claim follows from unit-test arithmetic.

This implements the evaluation contract from [ML improvement planning](ML_IMPROVEMENT_PLAN.md), with the exclusions in [benchmark compatibility](ML_BENCHMARK.md) and [scoring comparison](ML_COMPARISON.md). Production scoring and eligibility remain unchanged.

## Small labeling protocol

1. Begin with approximately 6–10 new fictional citizen profiles, each with an explicit need, confirmed facts and explicit missing answers. Select a fixed, manageable universe of 5–10 official-source schemes before inspecting rankings. Review the full citizen × scheme grid, including schemes the engine may omit. This is a pilot, not a statistically representative final evaluation.
2. Give a human reviewer the stated need, facts and dated official scheme evidence. Hide model/heuristic scores, engine results, synthetic labels and historical benchmark judgments. Record citizen/scheme IDs and family IDs, source URL/date, evidence, reviewer identity, need rationale, eligibility judgment, relevance grade, support audit and review status. Do not copy labels from `is_eligible`, relevance badges, rule outcomes or training data.
3. Label eligibility separately as `eligible`, `ineligible` or `unknown`. Eligible means source-reviewed entry conditions are satisfied, not guaranteed administrative approval. Use relevance 0 (unsuitable), 1 (potential/indirect usefulness), or 2 (directly useful for the stated need). Ineligible pairs must have relevance 0. Grade 1 may be recorded for an unresolved case, as proposed in the improvement plan, but unresolved eligibility is excluded from scored metrics. Never infer grade 2 merely from eligibility.
4. A second reviewer should resolve disagreements and check all final holdout labels. Record both initial judgments and adjudication; unresolved cases stay `pending_review`. If only one reviewer is available, disclose that limitation and treat the pilot as preliminary. AI-only source inspection does not satisfy this baseline's `independent_human_review` gate.
5. Audit whether every decision-relevant fact can be represented **and evaluated**, and whether catalog rules agree with the dated source. Set `facts_supported=true` only after documenting field-to-rule mappings and checking missing restrictions. Merely adding a profile field is insufficient. Freeze and hash the profile, catalog, label and support-audit files before comparison.

`evaluate_query` consumes a mapping from scheme ID to reviewed records with fields `review_status`, `label_origin`, `facts_supported`, `eligibility`, `relevance`, `source_url`, `source_date`, `evidence`, `reviewer`, and `need_rationale`. Accepted origin is `independent_human_review`. These attestations require real review: code checks their presence/values, not the truth of evidence or reviewer independence. Additional record fields retain citizen IDs, family IDs, adjudication and audit details. No real labels are created by this step.

## Eligibility and support boundaries

| Source judgment / engine output | Treatment |
| --- | --- |
| Source-reviewed eligible | May receive relevance 0, 1 or 2 based on independently assessed need |
| Source-reviewed ineligible | Grade 0; retain in the judged universe to expose false recommendations |
| Source Unknown / pending review | Exclude the entire affected query from scored quality metrics |
| Engine Likely eligible | Provisional prediction, not proof or a label |
| Engine Possible | Uncertain recommendation; retain its tier and report uncertainty coverage separately |
| Engine Not eligible | Excluded from recommendations by the rules; never restore via scoring |

An engine Possible result does not automatically invalidate a separately confirmed, supported human judgment. Conversely, `is_eligible=true` cannot make it confirmed. If an independently relevant scheme is rejected by the engine, retain its judgment in the full evaluation universe: it lowers end-to-end ranking quality without authorizing an eligibility override.

Current unsupported facts include citizenship/residence proof, identity and BPL document verification, NRI status, account type, deposit/existing balance, retirement qualification/benefits/date/certificate. See the complete field inventory in the benchmark review. SCSS also has a catalog/source investment-window discrepancy. All current cases remain excluded; do not infer support from their six `reviewed` flags.

If any pair in a frozen query universe lacks complete, supported, reviewed judgments, exclude that **whole query** and report the reason. Do not remove an unsupported returned item and move lower items up. Do not treat an unjudged item as irrelevant. This conservative pilot policy sacrifices coverage rather than improving metrics through selective deletion.

## Metrics and denominators

Use K=5 and K=10, declared before evaluation. Functions are in [scripts/ranking_metrics.py](../scripts/ranking_metrics.py); they require unique ranked scheme IDs and integer grades 0–2.

- **Precision@K:** number of grade-2 items among the first K results, divided by K. Unfilled slots count as misses; the denominator stays K even for short lists. Grade 1 is not a confirmed directly useful hit. Empty predictions with available judgments score zero; absent judgments return `None`.
- **NDCG@K:** DCG uses gain `2^grade - 1` and discount `log2(rank + 1)` for one-based ranks. Divide by ideal DCG from **all schemes in the frozen judged universe**, including omitted relevant schemes. An ideal gain of zero yields `None`, not zero or one. Report the number of such queries separately.
- Macro-average each metric over its available citizen-level values, recording both the denominator and exclusions; never replace `None` with zero. Multiple variants of one citizen family must not overweight that family. If no reliable queries remain, report unavailable, not a zero score. Aggregation and confidence intervals are future runner work, not implemented here.
- Also report returned counts, supported-query coverage, Possible share, rule exclusions and relevant retrieval omissions as diagnostics. These are not independent relevance labels. Report metrics for the full production ordering; any candidate-only tie-break analysis must be separately named with its restricted ideal universe.

The arithmetic functions assume validated independent labels; use `evaluate_query` for the fail-closed provenance/support gate. Unknown IDs, duplicate predictions, invalid K and invalid grades raise errors. A valid empty recommendation list scores zero when relevant gold items exist. An unavailable model must pass no ranking to a runner and receive unavailable metrics, **not** an empty list that would be scored as a real prediction.

## Independent holdouts and repeatable comparison

Group variations of a citizen into one citizen family, and duplicate/related schemes into scheme families. Assign citizen families and scheme families independently to train/development/test before pair generation (initial target 60/20/20, fixed seed 42). Save explicit IDs and family assignments; the tiny pilot cannot substantiate population-level generalization. `validate_holdouts` rejects overlap/duplicates/empty partitions independently in both dimensions. The caller must audit family grouping and membership against the actual data; the helper cannot discover semantic duplicates.

Train only on train-citizen × train-scheme pairs. Fit preprocessing on training data only; tune using development partitions. Report test citizens × train schemes, train citizens × test schemes, and test citizens × test schemes separately. Only the last is unseen in both dimensions. Never reuse final labels in synthetic generation, prompt examples, tuning or rule fixes. The existing public benchmark is a development diagnostic, not an untouched holdout. Historical training identities are not reconstructable from metadata, so do not claim the old artifact has independent holdout coverage without a verified manifest.

Reuse Step 4.5A's candidate generation: evaluate rules once, keep tiers/reasons/evidence fixed, and compare identical profiles and candidate sets. Order by eligibility tier, evidence count, score, then stable scheme ID. Keep a rules-plus-ID baseline, existing heuristic, offline corrected heuristic, and strictly validated ML arm. Report unavailable ML distinctly; never score fallback as ML. Freeze K, label thresholds, exclusions, split IDs and hashes before running. Save environment, artifact, rule, catalog, label and utility versions. Compare paired per-citizen scores; later bootstrap by citizen family only when there are enough independent families. No retraining is part of this step.

## Targeted validation

```sh
.venv/bin/python -m pytest -o addopts= -q tests/test_ranking_metrics.py
```

Tests use invented **unit-test arithmetic fixtures only**, never applicant–scheme ground truth. They cover ideal/reversed/missing rankings, fixed denominators, unavailable values, invalid inputs, provenance/support exclusions, incomplete judgments, both holdout dimensions and rejection of the existing benchmark as relevance labels. The utility imports no production code and loads no model.
