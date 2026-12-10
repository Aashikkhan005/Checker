# Checker 2.0 ML evaluation

Review date — 10 December 2026. Scope is source inspection, catalog counts, saved model inspection and arithmetic verification of recorded metrics. No training, dataset generation, benchmark run or test suite was performed.

## Current ML architecture

The local artifact contains a StandardScaler followed by binary LogisticRegression, with C=1, balanced class weights, lbfgs solver, max_iter=1000 and random_state=42. It accepts ten numeric features and predicts classes 0 and 1. The inspected scaler reports 600,704 fitted rows. The classifier reports 11 iterations. The training script fits the scaler inside the pipeline after splitting the data. [Training implementation](../ml/train.py#L194)

| Features | Representation |
| --- | --- |
| age_norm, age_to_min_diff, age_to_max_diff | Age divided by 100 and distances from scheme age bounds divided by 50 |
| income_ratio, income_headroom_norm | Income/ceiling capped at 3 and positive headroom/500,000 capped at 5 |
| category_targeted | Quota alignment encoded as 0, 0.5 or 1 |
| student_required, user_is_student | Binary scheme requirement and applicant enrollment |
| gender_match, state_match | Gender and jurisdiction alignment |

Missing age is replaced by the scheme minimum or 25. Missing income becomes the ceiling or ₹250,000. Missing student status becomes 0. No feature identifies these imputations. [Feature extraction](../app/services/scoring.py#L39)

Inference uses predict_proba's class-1 column, multiplies by 100 and rounds to one decimal place. The rules determine Likely eligible, Possible and Not eligible first. Within each recommended tier, independent evidence count sorts first and ML score breaks ties. High/Medium/Low relevance also uses score thresholds or evidence counts. Missing or failing model inference uses a weighted income/category/student heuristic. Model metadata loads separately from the artifact. [Scoring and fallback](../app/services/scoring.py#L140), [recommendation assembly](../app/routes.py#L717)

## Findings and evidence

### Recorded performance

The metadata reports a run dated 17 November 2026 with 750,880 pairs, including 150,176 test rows. Its confusion matrix is TN=117,391, FP=6,951, FN=6,092 and TP=19,742. Recalculation agrees with the rounded classification metrics below. These are historical synthetic-test results whose arithmetic is verifiable. Current-model performance on new applicants has not been measured here. [Saved metadata](../ml/model_metadata.json)

| Metric | Recorded value | Verification |
| --- | --- | --- |
| Accuracy | 91.31% | Recomputed from confusion matrix |
| Precision | 73.96% | Recomputed from confusion matrix |
| Recall | 76.42% | Recomputed from confusion matrix |
| F1 | 0.7517 | Recomputed from confusion matrix |
| ROC-AUC | 0.8647 | Recorded only, needs saved scores to reproduce |

An always-negative classifier would obtain 82.80% accuracy on that recorded test distribution, calculated from TN+FP. This comparison establishes the importance of class imbalance. It does not establish ranking improvement.

The existing ML guide describes 4,000 pairs, 25 schemes and different metrics. Today's 160 citizens × 4,698 catalog records would yield 751,680 pairs. The metadata total equals 160 × 4,693. This is consistent with an older catalog, but neither the artifact nor metadata identifies its exact catalog or rule revision. The matching scaler row count supports consistency with the reported training size without proving artifact/metric identity. [Existing guide](ML.md#L33), [dataset construction](../ml/train.py#L124)

### Data quality and labels

Inspection counted 4,698 catalog records, all marked unverified, with 2,290 marked needs_review. There are 3,974 empty quota lists and zero explicit student_required values. The CSV importer derives structured thresholds from upstream columns and defaults several missing restrictions. This limits the quality of both deterministic decisions and synthetic labels. [Catalog](../data/schemes.json), [import conversion](../scripts/import_schemes.py#L67)

The generator creates only 160 citizens, pairs each with every scheme, and labels is_eligible as positive. Both Possible and Likely eligible are positive under the current engine. Five percent of labels are randomly flipped. There is no observed application outcome or independently reviewed relevance target. Random flips do not model documented administrative rejection mechanisms. Current Unknown and alternative-path handling also changes the target relative to earlier rules. [Label generation](../ml/train.py#L141), [current outcome aggregation](../app/services/eligibility.py#L1400)

### Critical limitations

1. **Feature correctness and missingness.** For an empty quota list, extraction falls back to the scheme's domain category string and iterates its characters. This generally encodes a mismatch. The heuristic handles empty quotas differently. The saved scaler has zero variance in column 6, student_required, consistent with the current catalog's absent values. Missing student status and explicit No share the same feature despite the rule engine's three-valued handling. Disability, residence, community and alternative qualification facts have no direct features. [Feature code](../app/services/scoring.py#L52)

2. **Evaluation dependence and target circularity.** Row-level splitting allows repeated citizen and scheme identities across train and test. Hundreds of thousands of pairs therefore do not demonstrate generalization to hundreds of thousands of independent people. Continuous features still encode thresholds used to generate labels. This is a rule-surrogate experiment. Feature naming alone cannot establish freedom from leakage. The scaler's training-only fit is appropriate. [Split](../ml/train.py#L194)

3. **Calibration and overfitting are unmeasured.** There is no calibration assessment, grouped cross-validation, train/test gap, learning curve or external evaluation. Logistic regression's limited capacity and regularization do not establish generalization. Calling the model calibrated is unsupported by the recorded evaluation. The ten-feature representation may also underfit conditional exceptions and interactions. [Model and metrics](../ml/train.py#L197)

4. **Coverage and possible bias.** Sampling covers 14 states, two genders and ages 15–75, with hand-chosen category/income weights. Citizens omit community, disability, BPL, farmer, widow and residence answers. Independence assumptions can create unrealistic combinations. Training includes all citizen/scheme pairs, while serving first filters jurisdiction and excludes rule failures. Aggregate historical metrics therefore describe a different candidate distribution. Subgroup error or disparate impact has not been quantified. [Citizen generation](../ml/train.py#L45), [serving filter](../app/services/eligibility.py#L1557)

5. **Unproven added value.** ML cannot recover a scheme excluded by a rule. It can change ordering among equal-evidence candidates and affect relevance labels, but there is no independent ranking benchmark or comparison against the existing heuristic. The displayed reasons describe rule matches, so they do not explain the model's tie-breaking contribution. Rule and catalog errors remain the main constraint on trustworthy recommendations.

6. **Reproducibility gaps.** Metadata omits catalog hash, rule revision, package versions, split identities and artifact hash. Random generators are seeded at module import, so repeated generation within one process advances their state. The saved artifact predates the current rule changes. Its metrics cannot establish Checker 2.0 quality. [Seeds](../ml/train.py#L39), [metadata writing](../ml/train.py#L228)

## Prioritized improvement recommendations

| Priority | Action | Acceptance evidence |
| --- | --- | --- |
| P0 | Correct quota encoding and represent Unknown explicitly. Version features before subsequently rebuilding artifacts. | Focused checks for empty, unrestricted and targeted quotas, missing versus No, and constant columns |
| P0 | Define a small, source-reviewed evaluation set with complete, incomplete and alternative-path profiles. Keep unresolved cases explicit. | Each expected decision and relevance judgment traces to a dated scheme source |
| P1 | Compare independent-evidence ordering, the current heuristic and ML on identical candidate sets. | Per-profile ranking results and uncertainty intervals show whether ML improves useful recommendations |
| P1 | Split by citizen and separately test held-out schemes or newer catalog snapshots. Keep final evaluation independent of tuning. | Disjoint identifiers and a saved split manifest, with errors reported for each scenario |
| P1 | Record model, feature, catalog and rule versions together. Use run-local random generators. | Reproducible inputs, hashes, parameters and metric generation |
| P2 | Evaluate calibration only if a meaningful probability target is defined. Inspect subgroup coverage and inference cost. | Reliability plots and subgroup sample counts, plus model-versus-heuristic latency measurements |

## Suggested evaluation metrics

- **Rule quality** — false exclusions, false Likely eligible outcomes, Unknown rate and coverage, measured against reviewed eligibility cases.
- **Ranking usefulness** — nDCG@5/10 for graded relevance, Precision@5 and Recall@10 for independently judged relevant schemes. Average per citizen and bootstrap by citizen.
- **Synthetic classifier diagnostics** — precision, recall, F1, confusion matrix, PR-AUC and ROC-AUC alongside class balance and the majority baseline. Report grouped holdout results separately.
- **Calibration, if justified** — Brier score, log loss and reliability curves against an independently defensible target.
- **Coverage and robustness** — subgroup sample sizes and errors by state, gender, income, community and missingness, plus threshold and alternative-path cases.
- **Operational value** — ranking changes within tied evidence groups, stable results with incomplete inputs, and p50/p95 scoring latency versus the heuristic.

No ranking uplift, fairness score, calibration score or current production accuracy is established by this review.

## Inspection fingerprints

- Model SHA-256 — `e6fd3aeef90e19000a2121036314d5115a045c6d4351b8e67249b0437c059912`
- Catalog SHA-256 — `b6bdebe31f0622b063a0658310151eb14cdf180e352d320dd1d326633bb100f8`

These identify the locally inspected files. They do not reconstruct the historical training inputs.
