# Checker 2.0 ML improvement plan

Planning baseline — 10 December 2026. This plan follows the [ML evaluation](ML_EVALUATION.md). Implementation and training are future steps. Use the existing Flask application, scikit-learn pipeline and local JSON artifacts.

## Design boundary

The eligibility engine remains authoritative. Ranking receives its candidate IDs, tiers, reasons and independent evidence counts. Preserve tier ordering and evidence-count ordering, allowing scoring to break ties. Every scoring mode must return the same candidate set, eligibility status, reasons and counts. Relevance labels describe ranking utility. Approval probabilities require a separate, suitable outcome dataset.

## Ordered implementation steps

### 1. P0 — specify and version corrected features

**Affected code** — [feature extraction](../app/services/scoring.py#L25), scoring tests, model manifest.

- Read reservation quotas from `scheme.categories`. Treat an empty list as unknown and explicit ALL as unrestricted. Never fall back to the scheme's domain category string.
- Replace the single ambiguous quota value with explicit indicators for restriction known, unrestricted, applicant category known and targeted match. A known mismatch has no targeted match and both sides known.
- For applicant student status, use a value plus a known indicator, distinguishing Yes, No and Unknown. Represent scheme student requirement the same way.
- Give numeric inputs and their scheme thresholds separate missing indicators. Use fixed neutral numeric fills only with those indicators. Fit any learned imputation on training data alone. Represent missing gender/state separately from a confirmed mismatch.
- Preserve unknown values in the heuristic as well. Document any revised weights and compare the original heuristic as its own baseline.
- Assign a new feature-schema version and ordered feature list. An old ten-feature artifact must fall back safely when the extractor changes. Keep its original extractor available only for the offline historical comparison.

**Acceptance** — Targeted tests distinguish empty quotas, ALL, targeted match/mismatch, missing category, student Yes/No/Unknown and absent thresholds. Changing a domain label cannot change quota features. Vectors are finite, reproducibly ordered and compatible only with their declared schema. Report constant columns and their causes. A missing or incompatible model still serves recommendations through the heuristic.

### 2. P0 — create a small independent benchmark

**Affected artifacts** — proposed local evaluation JSON and a small evaluation script.

Start with approximately 30 fictional citizens and 20 source-reviewed schemes covering central/state scope, Tamil Nadu community conditions, income boundaries and alternative qualification paths. These are planning targets, to be adjusted to review capacity.

For each citizen, record a stated need, relevant confirmed facts and unknown answers. Review the full citizen/scheme grid so relevant schemes omitted by the engine can be detected. Record eligibility judgment separately from ranking relevance. Use a simple relevance scale of 0 unsuitable, 1 potentially useful with unresolved conditions, and 2 directly useful for the stated need. Each judgment needs a brief rationale and dated source reference. The model and heuristic scores must be hidden during labeling. Have a mentor review ambiguous cases if available, and disclose sole-author review otherwise.

**Acceptance** — All judgments have evidence, independent citizen IDs, scheme IDs and review status. Ambiguity remains explicit. Freeze a development portion and a final holdout before tuning. Do not reuse final holdout judgments to generate training labels.

### 3. P1 — improve synthetic coverage and label meaning

**Affected code** — [citizen generation and pairing](../ml/train.py#L45).

- Use run-local random generators. Generate a manageable initial pool, such as 500–1,000 distinct citizens, with stable IDs and a recorded sampling specification.
- Cover supported jurisdictions and gender inputs, children/adults/seniors, missing fields, zero income and values immediately below/at/above scheme thresholds.
- Include community, education, disability, BPL, residence, farmer and widow answers with Yes/No/Unknown coverage. Use coherent scenarios without assuming one sensitive attribute determines another.
- Keep variants of the same fictional citizen in one group. Group duplicate schemes and closely related variants into scheme families before splitting.
- Preserve all three rule outcomes in generated records. For an initial binary rule-surrogate experiment, train on clear Likely eligible and Not eligible cases and retain Possible for separate uncertainty analysis. Record the resulting selection bias.
- Disable arbitrary label flips in the main experiment. If noise is studied, make it a separately named stress test with its own seed and report.
- Sample bounded numbers of candidates per citizen instead of blindly expanding every pair. Retain enough positives, negatives and unknowns to measure coverage. Record sampling rates.

**Acceptance** — The same seed and inputs produce identical profiles, labels and IDs on repeated calls. A coverage report exposes unsupported or sparse groups, class balance, duplicates and constant features. Generated labels are described as rule-derived. Records retain rule/catalog versions and outcome reasons. Unknown cases never silently become supervised positive examples.

### 4. P1 — split citizens and schemes before generating pairs

**Affected code** — [current row split](../ml/train.py#L194), evaluation script and split manifest.

Partition citizen families and scheme families independently into train/development/test groups, initially 60/20/20 with fixed seeds. Train only on train-citizen × train-scheme pairs. Tune on development groups, using only training data to fit scaling and imputation.

Report three final scenarios separately.

| Scenario | Test pairs | Generalization measured |
| --- | --- | --- |
| New citizens | Test citizens × training schemes | New applicants for known programs |
| New schemes | Training citizens × test schemes | New programs for known applicant profiles |
| Both unseen | Test citizens × test schemes | New applicants and programs together |

All these pair sets are disjoint from training. The first two intentionally share one entity dimension with training. Check disjoint citizens and schemes independently for the both-unseen result. Never rely only on a combined pair ID. Use the independent reviewed benchmark for real-world relevance claims and synthetic splits for surrogate diagnostics.

**Acceptance** — Saved split manifests and assertions prove the intended entity separation, including variants. Test data cannot enter fit or tuning. Publish sample counts, class balance and unsupported classes for each split. Precision/recall/F1 are reported with explicit labels, and undefined AUC is marked unavailable. Compare training and holdout performance to assess overfitting.

### 5. P1 — compare ranking methods on identical candidates

**Affected code** — [heuristic and ranking](../app/services/scoring.py#L179), evaluation script.

Run four small offline comparisons with a fixed catalog and rule engine.

1. Tier and independent evidence count, with stable ID tie-breaking.
2. Existing heuristic within the same evidence ties.
3. Corrected heuristic with explicit unknown handling.
4. Corrected ML model within those same ties.

The saved historical ML artifact can be an additional explicitly labeled comparison using its original features. Generate candidates once per citizen and copy result objects before scoring because `score_results` mutates scores. Use one final tie-break convention across methods.

**Acceptance** — Candidate IDs, statuses, reasons and evidence counts are identical across methods. Report nDCG@5/10 as the primary relevance measure, Precision@5 and Recall@10, plus paired per-citizen changes. Exclude queries with no relevant item from normalized ranking averages and report their count. Measure retrieval omissions separately using the full reviewed grid.

Bootstrap by citizen family for uncertainty intervals. Report subgroup sample sizes and errors only where support is sufficient. Time scoring separately from catalog loading and rule evaluation, using the same machine and warmup.

Predeclare the decision rule. Retain ML as the preferred ranker only if final-holdout nDCG@5 improves over the corrected heuristic with a positive paired confidence interval and no eligibility invariant violations. Treat an inconclusive result as insufficient evidence and keep the simpler heuristic available. A negative result remains a valid portfolio finding.

### 6. P1 — package reproducible artifacts and publish results

**Affected code** — [artifact loading](../app/services/scoring.py#L140), [metadata export](../ml/train.py#L228), ML documentation.

Store each candidate model and manifest in a versioned local directory. Record model version, feature-schema version and order, class order, hyperparameters, Python/library versions, source commit and dirty-worktree status, rule revision, catalog/input checksums, generator settings, seeds, split IDs, label definition, benchmark version and metrics with evaluation date. Hash the model file in its manifest.

Validate feature order, class order and supported library compatibility at load time. Publish the model and manifest together after validation. Keep the previous artifact for rollback. A rule/catalog revision change must be visible as an evaluation-version mismatch, with re-evaluation required before claiming new quality.

**Acceptance** — A documented command reproduces profiles, splits and metrics within stated numeric tolerances in the recorded environment. Two runs in the same environment agree. Loading a mismatched or corrupt artifact triggers the tested fallback. The report separates historical, synthetic and independently reviewed results and includes errors and limitations.

## Minimum portfolio deliverable

Finish feature correctness, the reviewed benchmark, grouped splits and the heuristic comparison before trying larger models. Keep LogisticRegression as the first candidate. Present one reproducible comparison table and a few source-backed failure cases. Accuracy, precision, recall and F1 describe the surrogate experiment. Calibration metrics are optional only after defining a defensible probability target. No paid services, experiment server or deployment redesign is needed.
