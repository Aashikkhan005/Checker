# Independent reviewer worksheet — leave unanswered fields blank

This is a template, not a completed review. Do not substitute an AI identity, confidence score or generated judgment for a person's review. A maintainer supplies a blinded packet containing facts, the applicant's stated need, official sources and a fixed scheme universe; omit draft labels, engine outputs, model/heuristic scores and the other reviewer's judgments.

## Frozen packet (maintainer)

- Packet ID / query ID / citizen family ID:
- Fictional applicant facts, explicit Unknowns and stated need:
- Scheme IDs and full fixed candidate universe (at least two schemes):
- Base version and canonical SHA-256:
- Case ID and canonical SHA-256:
- Catalog canonical SHA-256:
- Query canonical SHA-256 and freeze date:
- Source URLs, publication/effective dates (unknown if unavailable), section/page locators:
- Archived source copy or content fingerprint, if available:

Use `scripts.benchmark_review.fingerprint` for canonical JSON hashes. Source snapshots are not currently archived for v1; do not claim an archive exists.

## Independent human judgment (each reviewer separately)

- Reviewer identity or accountable pseudonym, with maintainer-held identity record:
- Review date / actual source-check date:
- Did you avoid seeing AI draft labels, engine predictions, scores and the other review? Yes / No:
- Official source URL(s) actually checked:
- Evidence and section locator; all mandatory conditions and exceptions considered:
- As-of date and applicable jurisdiction:
- Missing facts, conflicting sources or unanswered conditions:
- Eligibility: eligible / ineligible / unknown:
- Relevance for the stated need: 0 unsuitable / 1 potential or indirect usefulness / 2 directly useful / unassigned:
- Need-specific rationale (eligibility alone is insufficient):
- Confidence: low / medium / high; explain uncertainty:
- Field-to-rule support audit; are all decision-relevant facts representable AND evaluated? Yes / No:
- Application outcome: leave unassigned; this benchmark does not observe approvals:

Review the complete universe, including schemes the engine would reject. Explicitly record Unknown instead of filling facts by inference. Ineligible implies relevance 0; unresolved eligibility can retain a research relevance note but cannot enter scored metrics.

## Maintainer reconciliation (after independent submissions)

- Two independently submitted review references and identities:
- Agreement/disagreement on eligibility and relevance:
- Disagreement resolution and preserved original submissions:
- Outstanding source, support, confidence or contamination issues:
- Explicit status decision: ai_researched / pending_review / human_verified:

Do not set `human_verified` until two distinct reviewers independently agree and provenance is complete. Preserve initial disagreements externally; append only finalized, signed-off reviews to the ledger. Confidence below medium, unsupported facts or Unknown still block scoring, even for a human-verified record. Changing facts, sources, catalog or query requires new bound reviews. No script performs a status promotion.

## Machine record

Transcribe actual submissions into `human_reviews` using [the JSON Schema](../data/benchmarks/reviews_v2.schema.json). Required fields are `reviewer_id`, `reviewed_on`, `source_checked_on`, `source_urls`, `evidence`, `confidence`, `eligibility`, `relevance`, `need_rationale`, `support_audit`, `facts_supported`, `blinded_to_predictions_and_draft_labels`, `case_sha256`, `base_sha256`, `catalog_sha256` and `query_sha256`. For eligibility-only review without a frozen ranking query, use `query_sha256=null`; it cannot authorize ranking metrics. Do not copy placeholder values from this worksheet into the ledger.
