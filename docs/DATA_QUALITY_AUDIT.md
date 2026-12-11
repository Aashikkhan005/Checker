# Government Scheme Data Quality Audit (Step 4.8A)

- **Total schemes examined:** 4698
- **Total actionable findings:** 646 (Confirmed: 12, Suspected: 634)
- **Severity breakdown:** Critical: 0, High: 294, Medium: 347, Low: 5

## 1. Confirmed Findings vs. Suspected Issues

| Metric | Count | Certainty | Notes |
| --- | ---: | --- | --- |
| Schema validation errors | 0 | Confirmed | Validated via `SchemeSchema` |
| Duplicate scheme IDs | 0 | Confirmed | Exact ID collisions |
| Duplicate exact names | 1 | Confirmed | Identical lowercased titles |
| Near-duplicate names | 2 | Suspected | Normalized alphanumeric match |
| Missing core fields (`id`/`name`/`official_url`) | 0 | Confirmed | Required by schema |
| Missing content (`description`/`eligibility_text`) | 1 | Confirmed | Cannot evaluate or display fully |
| Missing ministry & department | 1 | Confirmed | Implementing authority absent |
| Invalid `official_url` / `apply_url` | 0 / 0 | Confirmed | Non-HTTP(S) or missing host |
| Confirmed closed schemes (`status='closed'`) | 1 | Confirmed | Excluded from open recommendations |
| Unverified records (`verified=false`) | 4698 | Confirmed | No official-source sign-off recorded |
| Suspected outdated/closed text cues | 343 | Suspected | Historical year or closure wording in text |
| Unparsed rules (`has_parsed_rule=false`) | 2283 | Confirmed | Engine defaults to `Possible` |
| Unparsed age/income/category in text | 289 | Suspected | May over-recommend as `Possible` |
| Non-individual schemes (`for_individuals=false`) | 600 | Confirmed | Institution/organization targets |
| Unsupported criteria cues in text | 1001 | Suspected | Marks/CGPA, landholding, residency duration |
| Null `scraped_at` timestamps | 5 | Confirmed | Snapshot date unknown |

## 2. Top-Priority Verification Queue (Sample)

| Severity | Certainty | Scheme ID | Code | Finding | Suggested Action |
| --- | --- | --- | --- | --- | --- |
| high | confirmed | `ahstc-dc` | `verification_queue_flag` | Flagged during manual review: stipend_amount_mismatch | Resolve flagged discrepancy against official state/central guidelines. |
| high | confirmed | `fafmftcwd` | `missing_content_fields` | Missing mandatory content field(s): description, eligibility_text | Retrieve official description and eligibility text from myscheme.gov.in. |
| high | confirmed | `free-ug-students-only, freeship-ug-students-only` | `duplicate_exact_name` | Exact scheme name 'freeship less than ₹1,00,000 (ug students only)' shared by IDs: ['free-ug-students-only', 'freeship-ug-students-only'] | Confirm on myscheme.gov.in whether records are duplicates or distinct state variants. |
| high | confirmed | `ifticmwstc` | `verification_queue_flag` | Flagged during manual review: conflicting_income_criteria | Resolve flagged discrepancy against official state/central guidelines. |
| high | confirmed | `imspesy` | `verification_queue_flag` | Flagged during manual review: scheme_name_changed | Resolve flagged discrepancy against official state/central guidelines. |
| high | suspected | `aass` | `unparsed_eligibility_criteria` | has_parsed_rule=False despite eligibility_text mentioning category; engine defaults to 'Possible' and may over-recommend. | Review and parse missing structured rules or verify eligibility_text. |
| high | suspected | `ab-pmjay` | `unparsed_eligibility_criteria` | has_parsed_rule=False despite eligibility_text mentioning income, category; engine defaults to 'Possible' and may over-recommend. | Review and parse missing structured rules or verify eligibility_text. |
| high | suspected | `abvky` | `unparsed_eligibility_criteria` | has_parsed_rule=False despite eligibility_text mentioning age; engine defaults to 'Possible' and may over-recommend. | Review and parse missing structured rules or verify eligibility_text. |
| high | suspected | `adbs-pbaocwwb` | `unparsed_eligibility_criteria` | has_parsed_rule=False despite eligibility_text mentioning age; engine defaults to 'Possible' and may over-recommend. | Review and parse missing structured rules or verify eligibility_text. |
| high | suspected | `adps` | `unparsed_eligibility_criteria` | has_parsed_rule=False despite eligibility_text mentioning income; engine defaults to 'Possible' and may over-recommend. | Review and parse missing structured rules or verify eligibility_text. |
| high | suspected | `aelss` | `unparsed_eligibility_criteria` | has_parsed_rule=False despite eligibility_text mentioning income; engine defaults to 'Possible' and may over-recommend. | Review and parse missing structured rules or verify eligibility_text. |
| high | suspected | `agr2fmsfotscst` | `unparsed_eligibility_criteria` | has_parsed_rule=False despite eligibility_text mentioning category; engine defaults to 'Possible' and may over-recommend. | Review and parse missing structured rules or verify eligibility_text. |
| high | suspected | `agy` | `unparsed_eligibility_criteria` | has_parsed_rule=False despite eligibility_text mentioning income; engine defaults to 'Possible' and may over-recommend. | Review and parse missing structured rules or verify eligibility_text. |
| high | suspected | `ahwc` | `unparsed_eligibility_criteria` | has_parsed_rule=False despite eligibility_text mentioning age; engine defaults to 'Possible' and may over-recommend. | Review and parse missing structured rules or verify eligibility_text. |
| high | suspected | `aispmis` | `unparsed_eligibility_criteria` | has_parsed_rule=False despite eligibility_text mentioning category; engine defaults to 'Possible' and may over-recommend. | Review and parse missing structured rules or verify eligibility_text. |
| high | suspected | `anishi` | `unparsed_eligibility_criteria` | has_parsed_rule=False despite eligibility_text mentioning income; engine defaults to 'Possible' and may over-recommend. | Review and parse missing structured rules or verify eligibility_text. |
| high | suspected | `aos` | `unparsed_eligibility_criteria` | has_parsed_rule=False despite eligibility_text mentioning age, income; engine defaults to 'Possible' and may over-recommend. | Review and parse missing structured rules or verify eligibility_text. |
| high | suspected | `arrs` | `unparsed_eligibility_criteria` | has_parsed_rule=False despite eligibility_text mentioning age; engine defaults to 'Possible' and may over-recommend. | Review and parse missing structured rules or verify eligibility_text. |
| high | suspected | `asttpsu` | `unparsed_eligibility_criteria` | has_parsed_rule=False despite eligibility_text mentioning income; engine defaults to 'Possible' and may over-recommend. | Review and parse missing structured rules or verify eligibility_text. |
| high | suspected | `asygsw` | `unparsed_eligibility_criteria` | has_parsed_rule=False despite eligibility_text mentioning age; engine defaults to 'Possible' and may over-recommend. | Review and parse missing structured rules or verify eligibility_text. |

## 3. Limitations & Recommendations

- **Verification limitation:** All 4,698 records currently have `verified=false` and `last_verified=null`; live application status cannot be inferred from static JSON snapshots.
- **Parser/engine gap:** Schemes with `has_parsed_rule=false` and unparsed age/income/category text fall back to `Possible`, requiring user confirmation on `myscheme.gov.in`.
- **Next steps:** Prioritize resolving `missing_content_fields`, `verification_queue_flag`, `duplicate_exact_name` / `near_duplicate_name`, and `unparsed_eligibility_criteria` items via official portals.
