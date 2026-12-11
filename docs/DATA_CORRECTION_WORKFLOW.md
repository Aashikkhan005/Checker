# Scheme Data Correction Workflow (Hardened Step 4.8B)

This workflow governs how findings from [DATA_QUALITY_AUDIT.md](file:///Users/aashikkhan/Desktop/checker/docs/DATA_QUALITY_AUDIT.md) and [catalog_audit_report.json](file:///Users/aashikkhan/Desktop/checker/data/catalog_audit_report.json) are reviewed and converted into auditable catalog corrections without silent edits or unverified claims.

## 1. Proposal Schema (`CorrectionProposal`)

Proposals are stored in [correction_proposals.json](file:///Users/aashikkhan/Desktop/checker/data/correction_proposals.json) and validated by `CorrectionProposal` in [scheme_corrections.py](file:///Users/aashikkhan/Desktop/checker/scripts/scheme_corrections.py):

- `proposal_id`, `scheme_id`, `field`: Target record and field from `ALLOWED_EDITABLE_FIELDS`. Protected fields (`id`, `verified`, `last_verified`, `scraped_at`, `imported_at`, `has_parsed_rule`, `needs_review`) cannot be modified.
- `record_sha256` & `old_value`: Deterministic SHA-256 hash of the reviewed scheme record and exact prior value to detect stale revisions.
- `proposed_value`: Replacement value validated against `SchemeSchema` and cross-field consistency rules (`min_age <= max_age`, `level_or_state` vs. `states`, valid `ALL_STATES`, valid `categories`) on the final combined record.
- `evidence_url`, `evidence_date`, `source_type`: Requires HTTPS URLs on boundary-safe `.gov.in` / `.nic.in` domains or explicitly reviewed exceptions (`DEFAULT_DOMAIN_EXCEPTIONS`), rejecting embedded credentials, malformed ports, whitespace, and broad `.ac.in`/`.edu.in`/`.res.in` domains unless explicitly listed.
- `approval_attestation`: Required for `review_status="approved"`, containing non-whitespace `approved_by`, `approval_date` (`>= evidence_date`, not in the future), non-whitespace `evidence_reference`, and a SHA-256 `approval_digest` bound to the exact proposal payload and `record_sha256`.

## 2. Safeguards, Recovery & Realistic Limitations

- **Domain validation vs. factual verification:** Hostname validation confirms `.gov.in`/`.nic.in` or an explicit exception syntactically; it does **not** verify factual accuracy.
- **No identity authentication:** Local `approval_attestation` fields record structured accountability and payload binding; they do **not** independently authenticate human identity (e.g., via SSO or PKI).
- **Concurrency & backup protection:** `apply_approved_proposals()` acquires a non-blocking advisory `fcntl.flock` lock, refuses to overwrite existing backup files (`overwrite_backup=False` default), and requires distinct paths for catalog, catalog backup, audit backup, audit log, and transaction journal.
- **Durable journal & rollback:** Before modifying files, a transaction journal (`in_progress`) and verified backups of both the original catalog and pre-existing audit log are written. Any write or post-write SHA-256 / hash-chain verification failure restores both files; interrupted runs can be restored via `recover_interrupted_transaction(journal_path)`.
- **Limitations (no absolute transaction guarantee):** Advisory `flock` protects cooperating local processes on POSIX filesystems, not external non-locking writers or mid-kernel-flush hardware/power loss. Local JSON audit logs are tamper-evident via SHA-256 hash chaining, not hardware-immutable.

## 3. Operating Instructions

```bash
# 1. Generate prioritized pending_review queue from audit report
python3 scripts/scheme_corrections.py generate-queue

# 2. Preview approved proposals without modifying data/schemes.json
python3 scripts/scheme_corrections.py dry-run

# 3. Recover catalog and audit log after an interrupted transaction
python3 scripts/scheme_corrections.py recover --journal path/to/.schemes.json.tx_journal.json
```
