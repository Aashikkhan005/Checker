# Step 4.7 — independent benchmark review

Audit date: 2026-12-11. **No independent ranking metrics are available.** Eight existing cases remain six AI-researched and two pending; zero have human verification, human confidence ratings or relevance labels. No application outcomes have been observed.

## Architecture and scope

Flask's factory registers the main routes. Routes build `UserProfile`, load validated catalog records as `Scheme`, call `evaluate_all`, and score Likely eligible and Possible tiers separately. The engine controls rejection, Unknown handling and distinct evidence counts. Scoring ranks within those constraints and falls back to its heuristic if metadata/model inference is incompatible. The candidate remains offline and NO-GO, as documented in [training evaluation](ML_TRAINING_EVALUATION.md).

The new [review tool](../scripts/benchmark_review.py) is offline and reuses the metric functions from [ranking baseline](ML_RANKING_BASELINE.md). No route, eligibility rule, production scorer or model artifact was edited. The eligibility-v1 fixture is unchanged to preserve provenance and existing tests. Its `reviewed` flag and `scored_case_ids` are historical research fields, **not authorization for independent metrics**.

## Complete case audit

Both scheme IDs exist in the catalog. All applicant input keys are accepted by `UserProfile`, but additional facts cannot be evaluated by the engine. The full field inventory remains in [the compatibility review](ML_BENCHMARK.md). All eight cases lack a stated applicant need, a complete reviewed multi-scheme universe, independent human judgment and relevance grades.

| Case | Draft label retained | Verification | Missing conditions, consistency and follow-up |
| --- | --- | --- | --- |
| pension_age_boundary | eligible | ai_researched | Age60/BPL Yes are internally consistent. Citizenship, residence and documents are unsupported. Confirm full current conditions, not only the two entry criteria. |
| pension_under_age | ineligible | ai_researched | Age59 is a decisive draft failure. Requires independent review; the Ladakh source does not itself establish all other jurisdictions' implementation. |
| pension_not_bpl | ineligible | ai_researched | Explicit No is consistent with draft failure. The engine evaluates the answer, not documentary BPL certification. |
| pension_bpl_unknown | unknown | pending_review | BPL answer and card availability are null; no inference to Yes/No. Resolve fictional scenario facts before eligibility confirmation. |
| savings_senior | eligible | ai_researched | Age65 uses the age path. Retirement amounts/time coexist with retired_civilian=false: possibly extraneous or another retirement type; clarification required, not automatic correction. |
| savings_retired_civilian | eligible | ai_researched | Review retirement type, exact benefit/account dates, deposit conditions and documents. Ten days fits both recorded windows, but catalog says one month while the 2024 source summary says three. |
| savings_alternative_nri | ineligible | ai_researched | NRI is explicitly supplied only as an additional fact. State=null cannot establish it. The engine lacks NRI and account/retirement checks. |
| savings_retirement_unknown | unknown | pending_review | Type, elapsed time and certificate are unknown despite a specified benefit amount. Clarify the facts; do not infer an alternative-path qualification. |

This is a completeness audit of the recorded material, not certification that every statutory condition has been recovered. A human must consult the full governing rules and relevant exceptions before positive eligibility judgments are trusted. Negative age/BPL examples may have decisive failures while still failing the current conservative full-support metric gate.

The two previously recorded official URLs were re-opened on 2026-12-11, but the browsing tool could not access either. No new source verification date was asserted. Prior 2026-12-10 evidence remains AI research; the SCSS booklet is a historical 2024 snapshot. Reviewers must recheck current applicability, exact eligibility wording, documentary requirements and the one-/three-month discrepancy. No facts or draft labels were repaired by guessing.

## Versioned review schema and workflow

[reviews_v2.json](../data/benchmarks/reviews_v2.json) is a version-2.0 **review ledger over the original dataset**, not eight newly verified examples. It binds the base and catalog by canonical JSON SHA-256, and each case by its own hash. The executable Pydantic schema forbids unexpected fields and type coercion; [JSON Schema](../data/benchmarks/reviews_v2.schema.json) is exported from it for editors. Date ordering, future dates, official HTTPS URL domains, exact case coverage, catalog IDs and source consistency are checked.

Statuses have explicit meanings:

- `ai_researched`: draft source-based research, no human verification.
- `pending_review`: incomplete, conflicting or awaiting review; not scored.
- `human_verified`: explicit maintainer decision supported by at least two distinct, blinded, agreeing human submissions. The script validates this status; it never sets it.

All current human-review lists are empty. Confidence is collected from people only; no confidence values were invented. Use [the blank review worksheet](BENCHMARK_REVIEW_TEMPLATE.md). A reviewer sees the applicant need, facts and official sources, but no engine predictions, model scores, synthetic labels, AI hypotheses or another reviewer's judgment. The full grid must be judged, not just retrieved schemes. Record eligibility separately from relevance (0 unsuitable, 1 potentially useful, 2 directly useful). Preserve uncertainty and disagreements. Reviewers should resolve them before an explicit status change, retaining an external record of their original submissions.

Each human review is bound to case, base/source, catalog and frozen-query hashes. Editing facts, source evidence, catalog or need/universe invalidates prior review bindings. Identity strings and blinding attestations are not authentication: a maintainer must verify real participation and provenance. Neither the schema nor an AI can prove a human actually performed the review. Government-domain validation is likewise not proof that a page supports the judgment.

## Safe ranking gate

The ledger contains **no ranking queries yet**: inventing applicant needs or cross-scheme labels would fabricate ground truth. A future query must have a stated need, freeze date, citizen family and at least two distinct schemes with identical applicant facts. Freeze the universe before scoring; human reviews must reference its exact hash and not predate it.

`evaluate_reviewed` validates the ledger and contamination scan, then admits a whole query only when every pair has two human reviews, agreement, medium/high confidence, executable support, known eligibility, a valid relevance grade and complete provenance. Unknown eligibility, missing rankings, source/revision mismatches, unsupported additional facts, unavailable training provenance or possible overlap block scoring. Unsupported keys in applicant inputs are rejected. Additional facts currently block scoring conservatively, even if a human marks them supported; they cannot be silently dropped or mapped to unrelated fields. A known profile field still needs a human field-to-rule support audit.

It calls the existing `evaluate_query` only after these checks. Precision@K counts grade-2 hits with a fixed K denominator. NDCG@K uses exponential gains and the full frozen universe for its ideal ranking. No unjudged item becomes relevance 0; no excluded item is removed to compact the ranking. Possible remains an uncertain engine output, not ground-truth eligibility. Human-confirmed eligible and ineligible labels remain separate from engine decisions; this tooling cannot change them in production.

Metrics are descriptive **per query** only. Empty/no-positive ideals yield unavailable NDCG as before. No macro-average, statistical power or improvement assertion is manufactured from a small pilot. Report confidence intervals only after enough independent citizen families exist. A model's unavailable ranking must be absent or null, never substituted with heuristic fallback; use the existing strict ML path if rankings are supplied. The gate consumes supplied orders and cannot independently attest how an external caller generated them.

## Contamination audit and limitations

The tool checks the selected experiment's training-profile hashes against its manifest, normalizes benchmark profiles through `UserProfile`, checks exact and known-field partial profile matches, and recomputes the trainer's automatic scheme families. It compares against training members only, records manifest hashes and checks the training catalog fingerprint. Missing provenance is `unknown`, never clean. Partial matches are potential contamination flags, not proof of label copying. No candidate model is loaded or fitted for this scan; importing existing app/training helpers can emit the production fallback warning.

For `ml/experiments/v2-candidate-42-final`: **zero detected exact profile overlaps, zero known-field partial matches and zero automatic scheme-family overlaps across eight cases**. The trainer explicitly excluded these public scheme families. This result does not prove independence: paraphrased/related families, manual data access and copied labels cannot be exhaustively detected. Historical production-model split identities are unavailable; historical exposure remains unknown. Manifests are local records, not authenticated training attestations.

The public v1 benchmark has already influenced development and comparisons. The validator rejects marking it `final_holdout`. New unseen citizen/scheme families and separately collected blinded labels are required for a final evaluation; absence of a detected pair overlap does not make a public development set untouched.

## Commands and observed validation

```sh
.venv/bin/python -m scripts.benchmark_review --experiment ml/experiments/v2-candidate-42-final
.venv/bin/python -m scripts.benchmark_review --schema
.venv/bin/python -m scripts.benchmark_review --rankings /path/to/frozen-rankings.json --experiment /path/to/experiment --k 5
.venv/bin/python -m pytest -o addopts= -q tests/test_benchmark_review.py tests/test_ranking_metrics.py tests/test_ml_benchmark.py
.venv/bin/ruff check scripts/benchmark_review.py tests/test_benchmark_review.py
.venv/bin/mypy --explicit-package-bases scripts/benchmark_review.py tests/test_benchmark_review.py
.venv/bin/bandit -q scripts/benchmark_review.py
.venv/bin/bandit -q tests/test_benchmark_review.py -s B101
```

Rankings JSON maps frozen query IDs to ordered scheme-ID lists, or null for an unavailable method. The CLI accepts an alternative versioned base/ledger via `--base`/`--ledger`; default input remains unchanged v1 plus the v2 ledger. Missing local experiment files produce unknown contamination and block metrics. Commands print reports; they do not write statuses, source facts, labels or model artifacts.

The current ledger validates: 6 ai_researched, 2 pending_review, 0 human_verified, 0 ranking queries. Independent Precision@K and NDCG@K remain unavailable. Human source revalidation, scenario clarification, support audits, needs, complete relevance grids and independent submissions remain outstanding. Experimental model activation remains **NO-GO**.
