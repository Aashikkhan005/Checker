# Independent eligibility benchmark v1

Step 4.7: use the [versioned review ledger and audit](ML_BENCHMARK_REVIEW.md) for verification status and metric admission. Legacy `reviewed` means AI research only; no existing case is human-verified. The original fixture remains unchanged for provenance.

[Fixture](../data/benchmarks/eligibility_v1.json) contains eight fictional applicant–scheme pairs: six source-reviewed labels and two `pending_review` Unknown cases. Review means AI inspection of official evidence, not government certification or independent human review. Sources, section locators, access dates and rationales are recorded in the fixture. No synthetic training labels, model predictions or engine outputs were used to assign labels.

IGNOAPS cases use Ladakh's published entry requirements. SCSS cases deliberately use the Department of Posts October 2024 snapshot; they do not assert that every condition remains current in 2026. Financial approval, document authenticity and administrative discretion are outside scope. Revalidate sources before making current-policy claims.

## Use and exclusions

- `scored_case_ids` identifies source-reviewed, known labels only; it does **not** certify engine compatibility. Any future metric must additionally disclose supported-input coverage and abstentions. Pending cases remain excluded from scored metrics and available for qualitative Unknown checks. Never convert Unknown to a positive or negative label.
- Preserve `null` inputs. `additional_facts` records evidence that the present application cannot fully accept, including retirement and NRI status. Never silently discard those facts and claim a complete end-to-end evaluation. A future runner must report unsupported-input coverage separately.
- `eligible` means the cited entry conditions are satisfied. It is not automatically equivalent to the engine's `Likely eligible`: the engine also uses evidence counts and catalog review flags. `Possible` is not a ground-truth positive. Predeclare a status mapping before reporting metrics.
- The rule engine remains authoritative in production. This fixture neither changes its decisions nor permits ML to override them. Current scoring only ranks candidates; these eligibility labels are not relevance judgments.
- Keep this fixture out of training and synthetic label generation. Case variants share scheme families; do not split them randomly across training and evaluation. This public diagnostic set is not an untouched holdout after developers use it to fix rules.

## Validation and limitations

Run `.venv/bin/python -m pytest -o addopts= -q tests/test_ml_benchmark.py`.
Tests check IDs, source provenance, explicit labels, boundary/alternative facts and exclusion of unresolved cases. They do not evaluate model accuracy or certify that external pages remain unchanged. No model is loaded or trained.

Eight cases across two schemes are a seed benchmark, not a representative population or ranking evaluation. Two cases need missing applicant facts resolved; a human reviewer should review all labels before publication as independently validated ground truth. Next steps are source revalidation, broader scheme coverage and separately reviewed relevance labels. Do not report precision, recall, F1 or ranking uplift from structure-test success.

## Step 4.4C — interface compatibility review

Inspected on 2026-12-10 against [UserProfile and Scheme](../app/models.py), [catalog](../data/schemes.json), and [eligibility engine](../app/services/eligibility.py). Both `nsap-ignoaps` and `scss` exist and pass the production `SchemeSchema` → `Scheme.from_dict` conversion. Both have `states=["All"]`, `min_age=60`, `verified=false`, and `needs_review=false`; IGNOAPS also has `bpl_required=true`. All eight cases pass the engine's state filter.

### Input coverage

All `applicant_inputs` keys (`age`, `state`, `bpl`) are accepted by `UserProfile`. Missing fields default to Unknown, and explicit `bpl=false` remains distinct from `null`. State is normalized; a missing state does not establish NRI status. Profile construction can infer education from age, but that is not independently supplied benchmark evidence.

Every `additional_facts` key lacks a direct `UserProfile` field:

| Cases | Unsupported fields | Evaluation consequence |
| --- | --- | --- |
| All pension cases | `citizenship`, `resident_in`, `photograph_aadhaar_bank_details_available`, `bpl_ration_card_available` | `resident_in` duplicates the supplied state geographically, but state is not proof of residence. Citizenship and documents are not verified. BPL answer is evaluated, not ration-card authenticity. |
| All savings cases | `citizenship`, `non_resident_indian`, `account_type`, `deposit_inr`, `existing_scss_balance_inr`, `identity_documents_available`, `retired_civilian`, `retirement_benefits_inr`, `days_since_benefits_received`, `retirement_certificate_available` | No executable checks for these facts. Do not map deposit to household income, NRI to missing state, or retirement to senior-citizen status. |

`Scheme` can retain descriptive eligibility/document text but has no structured citizenship, NRI, deposit, retirement-window or document-validation constraints. Text retention does not imply evaluation support. The SCSS catalog also says one month for investment, while the benchmark's 2024 source says three months. The ten-day reviewed example avoids that timing discrepancy, but the catalog cannot be treated as equivalent to the source snapshot. Retirement text currently defers under-60 age failures to Unknown; it does not validate the alternative.

### Observed outcomes, not replacement labels

These observations use only `applicant_inputs`, the two production catalog records and `evaluate_scheme`; no source labels were changed to match implementation.

| Case | Source label | Review | Engine status | Distinct evidence |
| --- | --- | --- | --- | --- |
| pension_age_boundary | eligible | reviewed | Likely eligible | 2 |
| pension_under_age | ineligible | reviewed | Not eligible | 1 |
| pension_not_bpl | ineligible | reviewed | Not eligible | 1 |
| pension_bpl_unknown | unknown | pending_review | Possible | 1 |
| savings_senior | eligible | reviewed | Possible | 1 |
| savings_retired_civilian | eligible | reviewed | Possible | 0 |
| savings_alternative_nri | ineligible | reviewed | Possible | 0 |
| savings_retirement_unknown | unknown | pending_review | Possible | 0 |

For a future diagnostic comparison, interpret `Not eligible` as a negative decision, `Likely eligible` as a provisional positive, and `Possible` as abstention. `is_eligible=true` includes both Likely eligible and Possible, so it cannot be used as a binary gold-label prediction. Unknown source labels describe missing facts; Possible also covers insufficient evidence and catalog review, so they are not interchangeable meanings.

The six reviewed cases are **not six fully supported evaluations**. Pension age and BPL checks can be compared directly: both negative cases have decisive supported failures, while the positive still assumes unevaluated citizenship/document facts. The three reviewed savings cases cannot be resolved reliably end to end; the senior has insufficient distinct evidence and the retirement/NRI cases lack necessary inputs/rules. Preserve all labels and report these limitations rather than dropping hard cases to improve metrics. Both pending cases remain outside `scored_case_ids`. No accuracy or ranking metric is established by this review.
