# Checker 2.0 candidate training and evaluation — Step 4.6 A–D

Experiment date: 2026-12-10. **Production decision: NO-GO.** A separate v2.0-compatible logistic-regression candidate was trained and evaluated. It remains an offline rule surrogate, not a validated relevance ranker. Independent ranking quality is unavailable; the existing production model, metadata, rule engine and fallback were not replaced.

## A. Strategy and acceptance criteria

This experiment follows [ML evaluation](ML_EVALUATION.md), [improvement planning](ML_IMPROVEMENT_PLAN.md), [benchmark review](ML_BENCHMARK.md), [comparison](ML_COMPARISON.md) and [ranking baseline](ML_RANKING_BASELINE.md).

Use 120 fictional citizens and a deterministic sample of 240 catalog schemes. Generate citizens with a run-local seed (42), known age/income/category/student/gender/state, and Yes/No/Unknown BPL, disability, widow and farmer answers. Preserve the existing age-dependent student sampling. Exclude the public benchmark's scheme families before sampling. No real citizen records or benchmark relevance labels enter training.

The target is explicitly rule-derived: `Likely eligible=1`, `Not eligible=0`; exclude `Possible` from binary training and metrics, while recording its count. Remove the former 5% random label flips. A definite failed constraint is a negative even if other facts are unknown. These are synthetic surrogate labels, never independent ground truth or approval outcomes.

Keep the production ten-feature `FEATURE_VERSION="2.0"` extractor exactly as implemented. It correctly avoids domain-string quota iteration, but empty quota lists still alias unrestricted ALL; missing student aliases No; missing numeric values receive scheme/default fills without missing indicators. Do not silently change these semantics under the same feature version. Core numeric/student inputs are supplied during generation; other missing facts can still affect rule labels without corresponding features. A future explicit-missingness feature schema needs a new version and separate evaluation. `student_required` is constant in this run. No feature correctness or calibration claim is inferred from metadata compatibility.

Split citizen families and scheme families independently, approximately 60/20/20, before constructing pairs. Citizen identity is a hash of the full normalized profile, keeping exact duplicates together. Scheme grouping transitively joins normalized names (ignoring parenthesized text/numbers) or identical normalized eligibility text, using the full catalog before sampling. This prevents detected duplicates crossing splits; semantic scheme-family review remains outstanding. Do not claim exhaustive leakage elimination for paraphrased schemes.

Fit scaling and LogisticRegression only on train-citizen × train-scheme rows. Fixed parameters: C=1, balanced class weights, max_iter=1000, random_state=42. No hyperparameter or threshold tuning was performed. Development uses development citizens × development schemes. Final scenarios separately cover test citizens × train schemes, train citizens × test schemes, and test citizens × test schemes. The both-unseen partition shares neither citizen IDs nor detected scheme families with training. Other unused grid cells are not used for fitting or selection.

Acceptance criteria (the independent-quality criterion comes from the existing improvement plan):

| Gate | Result |
| --- | --- |
| Reproducible data/splits/fitted predictions; compatible feature metadata | Passed local checks and repeated run |
| Rules remain authoritative; candidate never overwrites or activates production artifacts | Passed; separate outputs and strict ML comparison |
| Sufficient supported, independently reviewed relevance labels on an untouched holdout | Failed; zero usable benchmark queries |
| Positive paired confidence interval for NDCG@5 improvement over corrected heuristic, with no eligibility invariant violations | Unavailable; cannot calculate independent ranking quality |
| Adequate positive/negative support for both-unseen generalization | Failed; no positive examples in that test cell |

Passing engineering checks alone cannot authorize activation. The NO-GO decision is not based on choosing a favorable synthetic metric threshold after evaluation.

## B. Implementation and reproducibility

Updated [ml/train.py](../ml/train.py) replaces the old row-split, noisy-label, production-overwriting entry point. It requires `--output`, refuses existing output directories, and uses the unchanged production extractor and rules. Small generated model/metadata/split/profile/comparison files are retained locally under ignored `ml/experiments/`; no generated pair dataset is added to Git.

```sh
.venv/bin/python -m ml.train --output ml/experiments/v2-candidate-42-final
.venv/bin/python -m ml.train --output ml/experiments/v2-candidate-42-repeat
```

These directories already exist locally; use new directory names to repeat. Defaults are `--citizens 120 --schemes 240 --seed 42`. Metadata includes candidate version `2.0.0-candidate.1`, feature version/order, class order, parameters, seed, package versions, input/source hashes, dataset/model hashes, constant columns, split metrics and NO-GO status. `splits.json` records selected scheme IDs/families and citizen partitions; `citizens.json` saves the synthetic profiles. Source hashes identify the working implementation without claiming a clean committed revision.

Local final artifacts: [metadata](../ml/experiments/v2-candidate-42-final/metadata.json), [split manifest](../ml/experiments/v2-candidate-42-final/splits.json), [comparison](../ml/experiments/v2-candidate-42-final/comparison.json). These links require regeneration after a clean checkout. An earlier exploratory directory `v2-candidate-42` remains local; use the final directory for reporting because it marks unsupported positive-class metrics unavailable.

- Dataset SHA-256: `4285a85f13cbd19c73372597f28805570f9f32a59931c57e2db8ebcc691d47a1`.
- Candidate model SHA-256: `b6bfe5ec390efd202734eb470dd834e67f31f53c17f48e734d41d0be32d3a7c2`.
- Citizen partitions: 72 train / 24 development / 24 test.
- Selected scheme families: 142 train / 47 development / 48 test; 237 families cover 240 schemes.
- Python 3.12.16, numpy 2.5.5, scikit-learn 1.8.0, joblib 1.6.0, pydantic 2.14.4. Cross-version bitwise reproducibility is not promised.

## C. Actual synthetic results

Binary metrics below compare candidate predictions with synthetic rule labels only. Precision/recall/F1/AUC are fractions; accuracy and majority accuracy are percentages. AUC and positive-class recall/F1 are unavailable when the evaluation partition has no positives. Precision is zero in that partition because the candidate made false-positive predictions. No test cell was resampled to improve its class balance after inspecting results.

| Partition | Clear rows | Positives | Possible excluded | Accuracy | Majority accuracy | Precision | Recall | F1 | ROC-AUC |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Train | 9,288 | 44 | 1,080 | 98.22% | 99.53% | 0.2105 | 1.0000 | 0.3478 | 0.9972 |
| Development | 998 | 3 | 130 | 99.30% | 99.70% | 0.3000 | 1.0000 | 0.4615 | 0.9990 |
| New citizens | 3,118 | 13 | 338 | 98.20% | 99.58% | 0.1791 | 0.9231 | 0.3000 | 0.9951 |
| New schemes | 2,898 | 13 | 630 | 96.76% | 99.55% | 0.1215 | 1.0000 | 0.2167 | 0.9921 |
| Both unseen | 971 | 0 | 205 | 97.22% | 100.00% | 0.0000 | Unavailable | Unavailable | Unavailable |

Confusion matrices (rows actual 0/1; columns predicted 0/1): new citizens `[[3050,55],[1,12]]`; new schemes `[[2791,94],[0,13]]`; both unseen `[[944,27],[0,0]]`. Full train/development matrices are in metadata. High ROC-AUC does not offset low precision or demonstrate relevance. Every partition's accuracy is below its always-negative majority baseline. These imbalanced rows are dependent within citizens and schemes; they are not thousands of independently reviewed people.

### Existing versus corrected heuristic versus candidate ML

The strict comparison utility loads the explicit candidate paths, checks feature metadata/classes/dimension and calls `predict_proba` directly. The production singleton may print its existing incompatible-artifact fallback warning on import; that is not the candidate arm. Candidate ML status was **available** and no heuristic fallback was counted as ML.

Eight benchmark profiles × two schemes produce 16 diagnostic pairs; rules retain 11 and reject five. All methods use exactly the same retained IDs, tiers, reasons and distinct evidence counts. Possible remains uncertain. Only scoring within preserved tiers/evidence ties can affect order.

| Method | Scores on retained pairs | Changed orders versus existing heuristic |
| --- | --- | --- |
| Existing heuristic | 80.0 throughout | Reference |
| Offline corrected heuristic | 0.0 throughout | 0 of 3 multi-candidate queries |
| Candidate ML | 88.6–95.1 | 0 of 3 multi-candidate queries |

Candidate scores are surrogate class scores, not eligibility or approval probabilities. In particular, the unsupported NRI exclusion example still receives 88.6; the model has no NRI feature and cannot fix that limitation. All methods keep the rule result Possible. No label was invented to evaluate this score.

**Independent Precision@5/10, NDCG@5/10, accuracy, calibration and ranking uplift: unavailable.** Both pending cases and all six reviewed-but-unsupported cases remain excluded from scored quality metrics. The reviewed labels are eligibility judgments, not relevance judgments; crossing profiles with a second scheme creates no new gold labels. Zero order changes on three diagnostics is not evidence of equivalence or improvement.

## D. Limitations and production decision

**NO-GO — do not activate the candidate.** The model learns current rule/catalog behavior; negative predominance, constant features, missing-value aliases and unsupported conditions materially limit it. Fourteen sampled states and hand-selected demographic distributions are not population-representative. Optional BPL/disability/farmer/widow attributes are independently sampled and may be socially implausible; community/education and threshold-boundary coverage need a better specified generator. No demographic fairness, calibration, statistical significance or exhaustive semantic-family audit was completed. Excluding Possible changes the distribution from serving, which includes uncertain candidates.

The available data supports a reproducible synthetic experiment, **not** completion of independent ranking validation. Remaining work: human relevance review with support audits, unseen family holdout labels, a new feature schema for missingness/conditions, audited synthetic coverage and a powered paired ranking comparison. Do not reuse this now-inspected test split for tuning and still call it untouched. No production rule, scoring implementation or model selection was changed.

Production artifact SHA-256 remains `e6fd3aeef90e19000a2121036314d5115a045c6d4351b8e67249b0437c059912`; production metadata remains `e667c77acd35ae2075dd8e04c53c11f10cb43bef11ad7f303115f3e31107c5cc`. Existing fallback behavior remains in place. No commit or push was performed.

## Targeted verification

```sh
.venv/bin/python -m pytest -o addopts= -q tests/test_ml_training.py tests/test_scoring.py tests/test_ml_comparison.py tests/test_ranking_metrics.py tests/test_ml_benchmark.py
.venv/bin/ruff check ml/train.py tests/test_ml_training.py
.venv/bin/ruff format --check ml/train.py tests/test_ml_training.py
.venv/bin/mypy --explicit-package-bases ml/train.py tests/test_ml_training.py
.venv/bin/bandit -q ml/train.py
.venv/bin/bandit -q tests/test_ml_training.py -s B101
```

Bandit excludes assertion warnings only for tests; seeded pseudo-random simulation is explicitly annotated B311 in training. No production security checks are disabled. Mypy uses explicit package bases because `ml` is a namespace directory; ML/tests are checked explicitly despite the default config exclusions. No full-suite run or aggregate application coverage claim is made.

Final results: **56 targeted tests passed in 1.47 seconds**. Ruff lint/format, Mypy (two explicitly selected files), Bandit and scoped diff whitespace checks passed. The final and repeat runs produced byte-identical model, metadata, split manifest, profiles and comparison output; all recorded input/source hashes match the current files. The existing production artifact and metadata fingerprints also remain unchanged.
