#!/usr/bin/env python3
"""Hardened evidence-based scheme data correction proposal workflow (Step 4.8B).

Provides:
- Official-source HTTPS + boundary-safe .gov.in/.nic.in validation (with explicit exceptions).
- Structured human approval attestations bound to exact proposal payloads.
- SHA-256 record revision hashing to block stale edits, duplicate IDs, and conflicting batches.
- Explicit field allowlist (protecting derived fields like has_parsed_rule and verified).
- Advisory local file locking, non-clobbering backups, durable transaction journal,
  staged atomic writes, post-write byte/chain verification, and rollback/recovery.
"""

from __future__ import annotations

import argparse
import copy
import datetime
import fcntl
import hashlib
import json
import os
import sys
import tempfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

# Ensure project root is in sys.path when executed directly
ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator  # noqa: E402

from app.schemas import SchemeSchema  # noqa: E402
from app.services.eligibility import ALL_STATES  # noqa: E402

ALLOWED_REVIEW_STATUSES = {"pending_review", "approved", "rejected", "applied"}
ALLOWED_SOURCE_TYPES = {
    "pending_review",
    "official_portal",
    "government_gazette",
    "department_guideline",
    "myscheme_listing",
}
APPROVED_GOV_DOMAIN_SUFFIXES: tuple[str, ...] = ("gov.in", "nic.in")
# Explicitly reviewed non-.gov.in/.nic.in official institutional domains (exact hostname match)
DEFAULT_DOMAIN_EXCEPTIONS: frozenset[str] = frozenset(
    {
        "licindia.in",
        "www.licindia.in",
        "aicte-india.org",
        "www.aicte-india.org",
        "nabard.org",
        "www.nabard.org",
    }
)

PROTECTED_FIELDS: frozenset[str] = frozenset(
    {
        "id",
        "verified",
        "last_verified",
        "scraped_at",
        "imported_at",
        "has_parsed_rule",
        "needs_review",
    }
)

ALLOWED_EDITABLE_FIELDS: frozenset[str] = frozenset(
    {
        "name",
        "description",
        "ministry",
        "department",
        "level_or_state",
        "category",
        "beneficiary_type",
        "benefits",
        "eligibility_text",
        "documents",
        "application_process",
        "official_url",
        "apply_url",
        "source",
        "status",
        "min_age",
        "max_age",
        "max_income",
        "gender",
        "categories",
        "states",
        "residence",
        "disability_required",
        "bpl_required",
        "for_individuals",
        "education_related",
        "student_required",
    }
)

VALID_CATEGORIES = {"GENERAL", "OBC", "SC", "ST", "EWS", "MINORITY", "ALL"}
VALID_STATES_LOWER = {s.lower() for s in ALL_STATES} | {"all"}
SEVERITY_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3}

CODE_TO_FIELD: dict[str, str] = {
    "missing_content_fields": "description",
    "missing_ministry_or_department": "ministry",
    "invalid_official_url": "official_url",
    "invalid_apply_url": "apply_url",
    "empty_states": "states",
    "unknown_states": "states",
    "unknown_categories": "categories",
    "level_state_mismatch": "level_or_state",
    "duplicate_exact_name": "name",
    "near_duplicate_name": "name",
    "confirmed_closed": "status",
    "suspected_outdated_text": "status",
    "unparsed_eligibility_criteria": "eligibility_text",
}


class ApprovalAttestation(BaseModel):
    """Structured human reviewer attestation bound to a specific proposal payload."""

    model_config = ConfigDict(extra="forbid")

    approved_by: str = Field(..., min_length=1)
    approval_date: str = Field(..., min_length=10)
    evidence_reference: str = Field(..., min_length=1)
    approval_digest: str = Field(..., min_length=64, max_length=64)

    @field_validator("approved_by", "evidence_reference")
    @classmethod
    def reject_whitespace_only(cls, v: str) -> str:
        """Ensure reviewer identity and evidence reference contain non-whitespace characters."""
        if not v.strip():
            raise ValueError("Field must not be empty or whitespace-only.")
        return v


class CorrectionProposal(BaseModel):
    """Structured correction proposal requiring human approval and official evidence."""

    model_config = ConfigDict(extra="forbid")

    proposal_id: str = Field(..., min_length=1)
    scheme_id: str = Field(..., min_length=1)
    field: str = Field(..., min_length=1)
    record_sha256: str = Field(..., min_length=64, max_length=64)
    old_value: Any = None
    proposed_value: Any = None
    evidence_url: str | None = None
    evidence_date: str | None = None
    source_type: str = Field(default="pending_review")
    review_status: str = Field(default="pending_review")
    approval_attestation: ApprovalAttestation | None = None
    rationale: str = Field(..., min_length=1)
    severity: str = Field(default="medium")
    certainty: str = Field(default="suspected")
    audit_code: str = Field(default="manual_review")


def _canonical_json(data: Any) -> str:
    return json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def compute_record_hash(record: dict[str, Any]) -> str:
    """Return deterministic SHA-256 hex digest of a scheme record."""
    return hashlib.sha256(_canonical_json(record).encode("utf-8")).hexdigest()


def compute_bytes_hash(raw_bytes: bytes) -> str:
    """Return SHA-256 hex digest of raw file bytes."""
    return hashlib.sha256(raw_bytes).hexdigest()


def compute_approval_digest(
    proposal: CorrectionProposal,
    approved_by: str,
    approval_date: str,
    evidence_reference: str,
) -> str:
    """Bind human approval to the exact proposal payload, record revision, and evidence."""
    payload = {
        "proposal_id": proposal.proposal_id,
        "scheme_id": proposal.scheme_id,
        "field": proposal.field,
        "record_sha256": proposal.record_sha256,
        "old_value": proposal.old_value,
        "proposed_value": proposal.proposed_value,
        "evidence_url": proposal.evidence_url,
        "evidence_date": proposal.evidence_date,
        "source_type": proposal.source_type,
        "approved_by": approved_by.strip(),
        "approval_date": approval_date.strip(),
        "evidence_reference": evidence_reference.strip(),
    }
    return hashlib.sha256(_canonical_json(payload).encode("utf-8")).hexdigest()


def validate_official_evidence_url(
    url: Any,
    domain_exceptions: frozenset[str] = DEFAULT_DOMAIN_EXCEPTIONS,
) -> tuple[bool, str]:
    """Validate HTTPS URL, port, and boundary-safe .gov.in/.nic.in hostname."""
    if not isinstance(url, str) or not url.strip():
        return False, "Evidence URL is missing or empty."

    cleaned = url.strip()
    if any(ch.isspace() for ch in cleaned):
        return False, "Evidence URL contains whitespace."

    try:
        parsed = urlparse(cleaned)
        port = parsed.port
    except ValueError as exc:
        return False, f"Malformed evidence URL or port: {exc}"

    if port is not None and (port < 1 or port > 65535):
        return False, f"Evidence URL port out of range: {port}"

    if parsed.scheme.lower() != "https":
        return False, f"Evidence URL must use HTTPS (got {parsed.scheme!r})."

    if parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:
        return False, "Evidence URL must not contain embedded credentials."

    hostname = (parsed.hostname or "").lower().rstrip(".")
    if not hostname or ".." in hostname or "." not in hostname:
        return False, f"Evidence URL has invalid hostname {hostname!r}."

    if hostname in domain_exceptions:
        return True, ""

    for suffix in APPROVED_GOV_DOMAIN_SUFFIXES:
        if hostname == suffix or hostname.endswith(f".{suffix}"):
            return True, ""

    return False, f"Hostname {hostname!r} is not an approved .gov.in/.nic.in domain or reviewed exception."


def _parse_iso_date(
    date_str: str | None, field_name: str, ref_date: datetime.date
) -> tuple[datetime.date | None, str | None]:
    if not date_str or not isinstance(date_str, str) or not date_str.strip():
        return None, f"{field_name} is required in YYYY-MM-DD format."
    try:
        parsed = datetime.date.fromisoformat(date_str.strip())
    except ValueError:
        return None, f"{field_name} has invalid ISO date format: {date_str!r}."
    if parsed > ref_date:
        return None, f"{field_name} ({date_str}) cannot be in the future."
    return parsed, None


def _resolve_target_field(finding: dict[str, Any], queue_flags: list[str]) -> str:
    code = str(finding.get("code") or "")
    if code == "verification_queue_flag":
        if "scheme_name_changed" in queue_flags:
            return "name"
        if "conflicting_income_criteria" in queue_flags:
            return "max_income"
        if "stipend_amount_mismatch" in queue_flags:
            return "benefits"
    return CODE_TO_FIELD.get(code, "description")


def build_prioritized_queue(
    audit_report_path: Path = Path("data/catalog_audit_report.json"),
    schemes_path: Path = Path("data/schemes.json"),
    queue_path: Path | None = Path("data/verification_queue.json"),
    limit: int = 30,
) -> list[CorrectionProposal]:
    """Build a deterministic pending_review proposal queue (confirmed high-severity first)."""
    report = json.loads(audit_report_path.read_text(encoding="utf-8"))
    schemes = json.loads(schemes_path.read_text(encoding="utf-8"))
    schemes_by_id = {s["id"]: s for s in schemes if isinstance(s, dict) and s.get("id")}

    queue_by_id: dict[str, dict[str, Any]] = {}
    if queue_path and queue_path.exists():
        for entry in json.loads(queue_path.read_text(encoding="utf-8")):
            if isinstance(entry, dict) and entry.get("id"):
                queue_by_id[str(entry["id"])] = entry

    findings = list(report.get("prioritized_verification_queue") or report.get("findings") or [])
    findings.sort(
        key=lambda f: (
            0 if f.get("certainty") == "confirmed" else 1,
            SEVERITY_ORDER.get(str(f.get("severity")), 9),
            str(f.get("scheme_id", "")),
            str(f.get("code", "")),
        )
    )

    proposals: list[CorrectionProposal] = []
    seen_targets: set[tuple[str, str]] = set()

    for finding in findings:
        raw_sid = str(finding.get("scheme_id") or "")
        sid = raw_sid.split(",")[0].strip()
        record = schemes_by_id.get(sid)
        if not record:
            continue

        q_entry = queue_by_id.get(sid, {})
        q_flags = [str(x) for x in (q_entry.get("flags") or [])]
        field = _resolve_target_field(finding, q_flags)
        if field not in ALLOWED_EDITABLE_FIELDS:
            continue

        key = (sid, field)
        if key in seen_targets:
            continue
        seen_targets.add(key)

        official_sources = q_entry.get("official_sources") or (
            [record["official_url"]] if record.get("official_url") else []
        )
        evidence_url = official_sources[0] if official_sources else None

        proposals.append(
            CorrectionProposal(
                proposal_id=f"{sid}:{field}",
                scheme_id=sid,
                field=field,
                record_sha256=compute_record_hash(record),
                old_value=record.get(field),
                proposed_value=None,
                evidence_url=evidence_url,
                evidence_date=q_entry.get("research_date"),
                source_type="pending_review",
                review_status="pending_review",
                approval_attestation=None,
                rationale=(
                    f"[{finding.get('certainty', 'suspected')}] {finding.get('message', '')} "
                    f"Action: {finding.get('suggested_action', '')}"
                ).strip(),
                severity=str(finding.get("severity") or "medium"),
                certainty=str(finding.get("certainty") or "suspected"),
                audit_code=str(finding.get("code") or "manual_review"),
            )
        )
        if len(proposals) >= limit:
            break

    return proposals


def _validate_combined_record_consistency(rec: dict[str, Any]) -> list[str]:
    """Validate SchemeSchema and all cross-field consistency rules on a combined record."""
    errs: list[str] = []
    try:
        SchemeSchema.model_validate(rec)
    except ValidationError as exc:
        errs.append(f"SchemeSchema validation failed: {exc.errors()[0].get('msg')}")

    min_age = rec.get("min_age")
    max_age = rec.get("max_age")
    if isinstance(min_age, int) and isinstance(max_age, int) and max_age < min_age:
        errs.append(f"Cross-field conflict: max_age ({max_age}) < min_age ({min_age}).")

    states = rec.get("states")
    if not isinstance(states, list) or not states:
        errs.append("Cross-field conflict: states must be a non-empty list.")
    else:
        if any(str(st).strip().lower() not in VALID_STATES_LOWER for st in states):
            errs.append(f"Unsupported state/UT value(s) in states: {states!r}.")
        los = str(rec.get("level_or_state") or "").strip()
        if los.lower() == "central" and states != ["All"]:
            errs.append(f"Cross-field conflict: level_or_state='Central' conflicts with states={states!r}.")
        elif los and los.lower() != "central" and (states == ["All"] or los not in states):
            errs.append(f"Cross-field conflict: level_or_state={los!r} conflicts with states={states!r}.")

    cats = rec.get("categories") or []
    if not isinstance(cats, list) or any(str(c).strip().upper() not in VALID_CATEGORIES for c in cats):
        errs.append(f"Unsupported category value(s) in categories: {cats!r}.")

    return errs


def _validate_semantic_field_value(
    proposal: CorrectionProposal,
    domain_exceptions: frozenset[str],
) -> list[str]:
    """Enforce semantic rules on editable fields beyond basic Pydantic types."""
    errs: list[str] = []
    field = proposal.field
    val = proposal.proposed_value

    if field in ("min_age", "max_age"):
        if val is not None and (isinstance(val, bool) or not isinstance(val, int) or val < 0 or val > 120):
            errs.append(f"Field '{field}' must be an integer between 0 and 120 or null.")
    elif field == "max_income":
        if val is not None and (isinstance(val, bool) or not isinstance(val, int) or val < 0):
            errs.append("Field 'max_income' must be a non-negative integer or null.")
    elif field == "status":
        if str(val).strip().lower() not in ("active", "closed"):
            errs.append(f"Field 'status' must be 'active' or 'closed' (got {val!r}).")
    elif field == "official_url":
        ok, msg = validate_official_evidence_url(val, domain_exceptions=domain_exceptions)
        if not ok:
            errs.append(f"Invalid proposed official_url: {msg}")
    elif field == "apply_url" and val is not None:
        try:
            parsed = urlparse(str(val).strip())
            port = parsed.port
        except ValueError:
            errs.append("Proposed apply_url has a malformed port or URL.")
            return errs
        if parsed.scheme.lower() != "https" or not parsed.hostname or (port is not None and not (1 <= port <= 65535)):
            errs.append("Proposed apply_url must be a valid HTTPS URL or null.")

    return errs


def validate_proposal_for_apply(
    proposal: CorrectionProposal,
    schemes_by_id: dict[str, dict[str, Any]],
    seen_proposal_ids: set[str] | None = None,
    seen_targets: set[tuple[str, str]] | None = None,
    reference_date: datetime.date | None = None,
    domain_exceptions: frozenset[str] = DEFAULT_DOMAIN_EXCEPTIONS,
) -> list[str]:
    """Validate that a proposal is approved, attested, evidence-backed, non-stale, and schema-safe."""
    errors: list[str] = []
    ref_date = reference_date or datetime.date.today()

    if seen_proposal_ids is not None:
        if proposal.proposal_id in seen_proposal_ids:
            errors.append(f"Duplicate proposal_id detected: {proposal.proposal_id!r}.")
        seen_proposal_ids.add(proposal.proposal_id)

    if proposal.review_status != "approved":
        errors.append(f"Proposal '{proposal.proposal_id}' is not approved (status={proposal.review_status!r}).")

    if proposal.source_type not in ALLOWED_SOURCE_TYPES or proposal.source_type == "pending_review":
        errors.append(f"Proposal '{proposal.proposal_id}' requires a verified official source_type.")

    ok_url, url_msg = validate_official_evidence_url(proposal.evidence_url, domain_exceptions=domain_exceptions)
    if not ok_url:
        errors.append(f"Proposal '{proposal.proposal_id}' invalid evidence_url: {url_msg}")

    ev_date, ev_date_err = _parse_iso_date(proposal.evidence_date, "evidence_date", ref_date)
    if ev_date_err:
        errors.append(f"Proposal '{proposal.proposal_id}' {ev_date_err}")

    if proposal.approval_attestation is None:
        errors.append(f"Proposal '{proposal.proposal_id}' requires structured human approval_attestation.")
    else:
        att = proposal.approval_attestation
        if not att.approved_by.strip() or not att.evidence_reference.strip():
            errors.append(f"Proposal '{proposal.proposal_id}' attestation fields must not be whitespace-only.")
        app_date, app_date_err = _parse_iso_date(att.approval_date, "approval_date", ref_date)
        if app_date_err:
            errors.append(f"Proposal '{proposal.proposal_id}' {app_date_err}")
        elif ev_date is not None and app_date is not None and app_date < ev_date:
            errors.append(
                f"Proposal '{proposal.proposal_id}' approval_date ({att.approval_date}) "
                f"cannot be earlier than evidence_date ({proposal.evidence_date})."
            )
        expected_digest = compute_approval_digest(
            proposal,
            approved_by=att.approved_by,
            approval_date=att.approval_date,
            evidence_reference=att.evidence_reference,
        )
        if att.approval_digest != expected_digest:
            errors.append(
                f"Proposal '{proposal.proposal_id}' approval_digest mismatch (payload modified after approval)."
            )

    if proposal.field in PROTECTED_FIELDS:
        errors.append(f"Field '{proposal.field}' is protected and cannot be modified by correction proposals.")
    elif proposal.field not in ALLOWED_EDITABLE_FIELDS:
        errors.append(f"Field '{proposal.field}' is not in the explicit editable allowlist.")

    target_key = (proposal.scheme_id, proposal.field)
    if seen_targets is not None and target_key in seen_targets:
        errors.append(f"Conflicting/duplicate proposal for ({proposal.scheme_id}, {proposal.field}).")

    record = schemes_by_id.get(proposal.scheme_id)
    if record is None:
        errors.append(f"Scheme ID '{proposal.scheme_id}' not found in catalog.")
        return errors

    current_hash = compute_record_hash(record)
    if current_hash != proposal.record_sha256:
        errors.append(
            f"Stale record hash for '{proposal.proposal_id}': "
            f"catalog has {current_hash[:12]}, proposal expected {proposal.record_sha256[:12]}."
        )

    if record.get(proposal.field) != proposal.old_value:
        errors.append(
            f"Stale field value for '{proposal.proposal_id}': "
            f"catalog has {record.get(proposal.field)!r}, proposal old_value is {proposal.old_value!r}."
        )

    if proposal.proposed_value == proposal.old_value:
        errors.append(f"Proposal '{proposal.proposal_id}' makes no change (proposed_value equals old_value).")

    if proposal.field in ALLOWED_EDITABLE_FIELDS:
        errors.extend(_validate_semantic_field_value(proposal, domain_exceptions))
        candidate = copy.deepcopy(record)
        candidate[proposal.field] = proposal.proposed_value
        errors.extend(_validate_combined_record_consistency(candidate))

    if seen_targets is not None and not errors:
        seen_targets.add(target_key)

    return errors


def _validate_batch(
    proposals: list[CorrectionProposal],
    schemes: list[dict[str, Any]],
    reference_date: datetime.date | None = None,
    domain_exceptions: frozenset[str] = DEFAULT_DOMAIN_EXCEPTIONS,
) -> tuple[list[CorrectionProposal], list[dict[str, Any]], list[dict[str, Any]]]:
    """Validate an entire proposal batch and all final combined records before any disk write."""
    schemes_by_id = {s["id"]: s for s in schemes if isinstance(s, dict) and s.get("id")}
    seen_ids: set[str] = set()
    seen_targets: set[tuple[str, str]] = set()
    valid_props: list[CorrectionProposal] = []
    rejected: list[dict[str, Any]] = []

    for prop in proposals:
        errs = validate_proposal_for_apply(
            prop,
            schemes_by_id,
            seen_proposal_ids=seen_ids,
            seen_targets=seen_targets,
            reference_date=reference_date,
            domain_exceptions=domain_exceptions,
        )
        if errs:
            rejected.append({"proposal_id": prop.proposal_id, "scheme_id": prop.scheme_id, "errors": errs})
        else:
            valid_props.append(prop)

    combined = copy.deepcopy(schemes)
    if valid_props and not rejected:
        combined_by_id = {s["id"]: s for s in combined if isinstance(s, dict) and s.get("id")}
        touched_ids: set[str] = set()
        for prop in valid_props:
            combined_by_id[prop.scheme_id][prop.field] = prop.proposed_value
            touched_ids.add(prop.scheme_id)

        for sid in sorted(touched_ids):
            rec_errs = _validate_combined_record_consistency(combined_by_id[sid])
            if rec_errs:
                rejected.append({"proposal_id": f"combined:{sid}", "scheme_id": sid, "errors": rec_errs})

    return valid_props, rejected, combined


def dry_run_proposals(
    proposals: list[CorrectionProposal],
    schemes_path: Path = Path("data/schemes.json"),
    reference_date: datetime.date | None = None,
    domain_exceptions: frozenset[str] = DEFAULT_DOMAIN_EXCEPTIONS,
) -> dict[str, Any]:
    """Preview exactly what a batch would change without modifying any catalog file."""
    schemes = json.loads(schemes_path.read_text(encoding="utf-8"))
    valid_props, rejected, _ = _validate_batch(
        proposals,
        schemes,
        reference_date=reference_date,
        domain_exceptions=domain_exceptions,
    )
    batch_approved = len(valid_props) > 0 and len(rejected) == 0
    changes = [
        {
            "proposal_id": prop.proposal_id,
            "scheme_id": prop.scheme_id,
            "field": prop.field,
            "record_sha256": prop.record_sha256,
            "old_value": prop.old_value,
            "proposed_value": prop.proposed_value,
            "evidence_url": prop.evidence_url,
            "evidence_date": prop.evidence_date,
            "approved_by": prop.approval_attestation.approved_by if prop.approval_attestation else None,
        }
        for prop in valid_props
    ]
    return {
        "dry_run": True,
        "batch_valid": batch_approved,
        "total_proposals": len(proposals),
        "applicable_count": len(valid_props) if batch_approved else 0,
        "rejected_count": len(rejected),
        "affected_scheme_ids": sorted({p.scheme_id for p in valid_props}) if batch_approved else [],
        "changes": changes if batch_approved else [],
        "rejected": rejected,
    }


def _atomic_write_bytes(target_path: Path, payload: bytes) -> None:
    """Write bytes to a staged temp file in target_path.parent and atomically replace target_path."""
    target_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{target_path.name}.", suffix=".tmp", dir=str(target_path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, target_path)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink()
        raise


@contextmanager
def _acquire_lock(lock_path: Path) -> Iterator[None]:
    """Acquire a non-blocking advisory exclusive file lock to prevent concurrent updates."""
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise BlockingIOError(f"Another correction transaction holds lock {lock_path}.") from exc
        yield
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


def _compute_audit_entry_hash(entry_without_hash: dict[str, Any]) -> str:
    return hashlib.sha256(_canonical_json(entry_without_hash).encode("utf-8")).hexdigest()


def verify_audit_log(audit_log_path: Path) -> tuple[bool, list[str]]:
    """Verify hash-chain integrity of a tamper-evident correction audit log."""
    if not audit_log_path.exists():
        return False, ["Audit log file does not exist."]
    try:
        entries = json.loads(audit_log_path.read_text(encoding="utf-8"))
    except Exception as exc:
        return False, [f"Malformed audit log JSON: {exc}"]
    if not isinstance(entries, list):
        return False, ["Audit log must be a JSON list."]

    errors: list[str] = []
    expected_prev = "GENESIS"
    for idx, entry in enumerate(entries):
        if not isinstance(entry, dict):
            errors.append(f"Entry {idx} is not a JSON object.")
            continue
        if entry.get("sequence") != idx:
            errors.append(f"Entry {idx} has unexpected sequence={entry.get('sequence')!r}.")
        if entry.get("prev_entry_hash") != expected_prev:
            errors.append(f"Entry {idx} prev_entry_hash mismatch.")
        recorded_hash = entry.get("entry_hash")
        body = {k: v for k, v in entry.items() if k != "entry_hash"}
        expected_hash = _compute_audit_entry_hash(body)
        if recorded_hash != expected_hash:
            errors.append(f"Entry {idx} entry_hash mismatch (tampering detected).")
        expected_prev = str(recorded_hash or "")

    return len(errors) == 0, errors


def _restore_from_journal(journal: dict[str, Any]) -> None:
    """Restore both original catalog and original audit log from verified backups."""
    schemes_path = Path(journal["schemes_path"])
    backup_path = Path(journal["backup_path"])
    orig_cat_sha = str(journal["original_catalog_sha256"])

    backup_bytes = backup_path.read_bytes()
    if compute_bytes_hash(backup_bytes) != orig_cat_sha:
        raise RuntimeError("Catalog backup hash mismatch during recovery.")
    _atomic_write_bytes(schemes_path, backup_bytes)
    if compute_bytes_hash(schemes_path.read_bytes()) != orig_cat_sha:
        raise RuntimeError("Restored catalog hash verification failed.")

    audit_log_path = Path(journal["audit_log_path"])
    if journal.get("audit_existed_before"):
        audit_backup_path = Path(journal["audit_backup_path"])
        orig_audit_sha = str(journal["original_audit_sha256"])
        audit_backup_bytes = audit_backup_path.read_bytes()
        if compute_bytes_hash(audit_backup_bytes) != orig_audit_sha:
            raise RuntimeError("Audit-log backup hash mismatch during recovery.")
        _atomic_write_bytes(audit_log_path, audit_backup_bytes)
        if compute_bytes_hash(audit_log_path.read_bytes()) != orig_audit_sha:
            raise RuntimeError("Restored audit-log hash verification failed.")
    elif audit_log_path.exists():
        audit_log_path.unlink()


def recover_interrupted_transaction(journal_path: Path) -> dict[str, Any]:
    """Recover from an interrupted transaction using its durable journal and backups."""
    if not journal_path.exists():
        return {"recovered": False, "reason": "No transaction journal found."}

    journal = json.loads(journal_path.read_text(encoding="utf-8"))
    lock_path = Path(journal["lock_path"])
    with _acquire_lock(lock_path):
        _restore_from_journal(journal)
        journal_path.unlink()
    return {
        "recovered": True,
        "schemes_path": journal["schemes_path"],
        "audit_log_path": journal["audit_log_path"],
    }


def apply_approved_proposals(
    proposals: list[CorrectionProposal],
    schemes_path: Path,
    backup_path: Path,
    audit_log_path: Path,
    journal_path: Path | None = None,
    lock_path: Path | None = None,
    overwrite_backup: bool = False,
    reference_date: datetime.date | None = None,
    domain_exceptions: frozenset[str] = DEFAULT_DOMAIN_EXCEPTIONS,
    _write_hook: Callable[[Path, bytes], None] | None = None,
) -> dict[str, Any]:
    """Transactionally apply a fully valid, human-approved batch with locking, journal, and rollback."""
    j_path = journal_path or schemes_path.parent / f".{schemes_path.name}.tx_journal.json"
    l_path = lock_path or schemes_path.parent / f".{schemes_path.name}.lock"
    audit_backup_path = backup_path.with_suffix(backup_path.suffix + ".audit.bak")

    resolved = {
        schemes_path.resolve(),
        backup_path.resolve(),
        audit_log_path.resolve(),
        audit_backup_path.resolve(),
        j_path.resolve(),
    }
    if len(resolved) != 5:
        raise ValueError("Catalog, backup, audit backup, audit log, and journal paths must be distinct.")

    with _acquire_lock(l_path):
        if j_path.exists():
            raise RuntimeError(
                f"Interrupted transaction journal exists at {j_path}; run recover_interrupted_transaction() first."
            )

        if not overwrite_backup and (backup_path.exists() or audit_backup_path.exists()):
            raise FileExistsError(
                f"Refusing to overwrite existing recovery backup ({backup_path} / {audit_backup_path})."
            )

        original_bytes = schemes_path.read_bytes()
        original_sha256 = compute_bytes_hash(original_bytes)
        schemes = json.loads(original_bytes.decode("utf-8"))

        valid_props, rejected, combined_schemes = _validate_batch(
            proposals,
            schemes,
            reference_date=reference_date,
            domain_exceptions=domain_exceptions,
        )
        if rejected or not valid_props:
            return {
                "applied_count": 0,
                "rejected_count": len(rejected),
                "applied": [],
                "rejected": rejected,
                "rolled_back": False,
            }

        audit_existed_before = audit_log_path.exists()
        original_audit_bytes: bytes | None = None
        original_audit_sha256: str | None = None
        existing_log: list[dict[str, Any]] = []

        if audit_existed_before:
            ok_log, log_errs = verify_audit_log(audit_log_path)
            if not ok_log:
                raise ValueError(f"Existing audit log failed integrity check: {log_errs}")
            original_audit_bytes = audit_log_path.read_bytes()
            original_audit_sha256 = compute_bytes_hash(original_audit_bytes)
            existing_log = json.loads(original_audit_bytes.decode("utf-8"))

        # 1. Write and verify backups of original catalog and original audit log
        _atomic_write_bytes(backup_path, original_bytes)
        if compute_bytes_hash(backup_path.read_bytes()) != original_sha256:
            raise RuntimeError("Catalog backup integrity verification failed.")

        if audit_existed_before and original_audit_bytes is not None:
            _atomic_write_bytes(audit_backup_path, original_audit_bytes)
            if compute_bytes_hash(audit_backup_path.read_bytes()) != original_audit_sha256:
                raise RuntimeError("Audit-log backup integrity verification failed.")

        # 2. Write durable transaction journal before mutating catalog or audit log
        journal = {
            "status": "in_progress",
            "started_at": datetime.datetime.now(datetime.UTC).isoformat(),
            "schemes_path": str(schemes_path),
            "backup_path": str(backup_path),
            "audit_log_path": str(audit_log_path),
            "audit_backup_path": str(audit_backup_path),
            "lock_path": str(l_path),
            "original_catalog_sha256": original_sha256,
            "audit_existed_before": audit_existed_before,
            "original_audit_sha256": original_audit_sha256,
        }
        _atomic_write_bytes(j_path, (json.dumps(journal, indent=2) + "\n").encode("utf-8"))

        # 3. Build final catalog bytes and hash-chained audit entries
        new_catalog_bytes = (json.dumps(combined_schemes, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
        new_catalog_sha256 = compute_bytes_hash(new_catalog_bytes)

        combined_by_id = {s["id"]: s for s in combined_schemes if isinstance(s, dict) and s.get("id")}
        applied_at = datetime.datetime.now(datetime.UTC).isoformat()
        prev_hash = existing_log[-1]["entry_hash"] if existing_log else "GENESIS"
        seq = len(existing_log)
        new_log_entries: list[dict[str, Any]] = []

        for prop in valid_props:
            body: dict[str, Any] = {
                "sequence": seq,
                "applied_at": applied_at,
                "proposal_id": prop.proposal_id,
                "scheme_id": prop.scheme_id,
                "field": prop.field,
                "old_value": prop.old_value,
                "new_value": prop.proposed_value,
                "old_record_sha256": prop.record_sha256,
                "new_record_sha256": compute_record_hash(combined_by_id[prop.scheme_id]),
                "evidence_url": prop.evidence_url,
                "evidence_date": prop.evidence_date,
                "source_type": prop.source_type,
                "approval_attestation": prop.approval_attestation.model_dump() if prop.approval_attestation else None,
                "rationale": prop.rationale,
                "prev_entry_hash": prev_hash,
            }
            entry_hash = _compute_audit_entry_hash(body)
            entry = {**body, "entry_hash": entry_hash}
            new_log_entries.append(entry)
            prev_hash = entry_hash
            seq += 1

        full_log = existing_log + new_log_entries
        new_log_bytes = (json.dumps(full_log, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
        new_log_sha256 = compute_bytes_hash(new_log_bytes)

        writer = _write_hook or _atomic_write_bytes

        # 4. Staged atomic write + post-write byte/chain verification + rollback on any failure
        try:
            writer(schemes_path, new_catalog_bytes)
            if compute_bytes_hash(schemes_path.read_bytes()) != new_catalog_sha256:
                raise RuntimeError("Output catalog SHA-256 verification failed.")
            writer(audit_log_path, new_log_bytes)
            if compute_bytes_hash(audit_log_path.read_bytes()) != new_log_sha256:
                raise RuntimeError("Output audit-log SHA-256 verification failed.")
            ok_final, final_errs = verify_audit_log(audit_log_path)
            if not ok_final:
                raise RuntimeError(f"Post-write audit-log hash-chain check failed: {final_errs}")
        except Exception as exc:
            _restore_from_journal(journal)
            if j_path.exists():
                j_path.unlink()
            raise RuntimeError(f"Transactional apply failed and was rolled back cleanly: {exc}") from exc

        if j_path.exists():
            j_path.unlink()

        for prop in valid_props:
            prop.review_status = "applied"

        return {
            "applied_count": len(new_log_entries),
            "rejected_count": 0,
            "backup_sha256": original_sha256,
            "output_sha256": new_catalog_sha256,
            "audit_log_sha256": new_log_sha256,
            "applied": new_log_entries,
            "rejected": [],
            "rolled_back": False,
        }


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for generating prioritized proposals, dry-run previews, or recovery."""
    parser = argparse.ArgumentParser(description="Hardened evidence-based scheme correction proposal workflow.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    gen_p = subparsers.add_parser("generate-queue", help="Generate prioritized pending_review correction proposals.")
    gen_p.add_argument("--audit-report", type=Path, default=Path("data/catalog_audit_report.json"))
    gen_p.add_argument("--schemes-path", type=Path, default=Path("data/schemes.json"))
    gen_p.add_argument("--queue-path", type=Path, default=Path("data/verification_queue.json"))
    gen_p.add_argument("--out", type=Path, default=Path("data/correction_proposals.json"))
    gen_p.add_argument("--limit", type=int, default=30)

    dry_p = subparsers.add_parser("dry-run", help="Preview approved proposals without modifying schemes.json.")
    dry_p.add_argument("--proposals", type=Path, default=Path("data/correction_proposals.json"))
    dry_p.add_argument("--schemes-path", type=Path, default=Path("data/schemes.json"))

    rec_p = subparsers.add_parser("recover", help="Recover catalog and audit log from an interrupted transaction.")
    rec_p.add_argument("--journal", type=Path, required=True)

    args = parser.parse_args(argv)

    if args.command == "generate-queue":
        proposals = build_prioritized_queue(
            audit_report_path=args.audit_report,
            schemes_path=args.schemes_path,
            queue_path=args.queue_path,
            limit=args.limit,
        )
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(
            json.dumps([p.model_dump() for p in proposals], indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        print(f"Generated {len(proposals)} pending_review correction proposals -> {args.out}")
        return 0

    if args.command == "dry-run":
        raw = json.loads(args.proposals.read_text(encoding="utf-8"))
        proposals = [CorrectionProposal.model_validate(item) for item in raw]
        preview = dry_run_proposals(proposals, schemes_path=args.schemes_path)
        print(json.dumps(preview, indent=2, ensure_ascii=False))
        return 0

    if args.command == "recover":
        res = recover_interrupted_transaction(args.journal)
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0

    return 1


if __name__ == "__main__":
    sys.exit(main())
