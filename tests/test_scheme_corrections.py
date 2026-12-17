"""Focused regression tests for the hardened Step 4.8B correction workflow."""

from __future__ import annotations

import datetime
import fcntl
import json
import os
from pathlib import Path
from typing import Any

import pytest

from scripts.scheme_corrections import (
    ApprovalAttestation,
    CorrectionProposal,
    apply_approved_proposals,
    build_prioritized_queue,
    compute_approval_digest,
    compute_bytes_hash,
    compute_record_hash,
    dry_run_proposals,
    recover_interrupted_transaction,
    validate_official_evidence_url,
    verify_audit_log,
)


def _sample_scheme(sid: str = "s1", desc: str | None = "Old desc") -> dict[str, Any]:
    return {
        "id": sid,
        "name": "Sample Scheme",
        "official_url": f"https://www.myscheme.gov.in/schemes/{sid}",
        "description": desc,
        "eligibility_text": "Open to residents.",
        "ministry": "MoE",
        "states": ["All"],
        "level_or_state": "Central",
        "min_age": 18,
        "max_age": 35,
        "has_parsed_rule": False,
        "verified": False,
    }


def _approved_proposal(
    record: dict[str, Any] | None = None,
    field: str = "description",
    proposed_value: Any = "Verified official description.",
    approved_by: str = "reviewer@example.org",
    approval_date: str = "2026-12-10",
    evidence_reference: str = "myScheme Section 1",
    tamper_digest: bool = False,
    **overrides: Any,
) -> CorrectionProposal:
    rec = record or _sample_scheme()
    sid = str(rec["id"])
    data: dict[str, Any] = {
        "proposal_id": f"{sid}:{field}",
        "scheme_id": sid,
        "field": field,
        "record_sha256": compute_record_hash(rec),
        "old_value": rec.get(field),
        "proposed_value": proposed_value,
        "evidence_url": "https://www.myscheme.gov.in/schemes/s1",
        "evidence_date": "2026-12-09",
        "source_type": "myscheme_listing",
        "review_status": "approved",
        "approval_attestation": None,
        "rationale": "Matched official portal text.",
        "severity": "high",
        "certainty": "confirmed",
        "audit_code": "missing_content_fields",
    }
    data.update(overrides)
    att_less = CorrectionProposal.model_validate(data)
    digest = compute_approval_digest(att_less, approved_by, approval_date, evidence_reference)
    if tamper_digest:
        digest = "0" * 64
    att_less.approval_attestation = ApprovalAttestation(
        approved_by=approved_by,
        approval_date=approval_date,
        evidence_reference=evidence_reference,
        approval_digest=digest,
    )
    return att_less


def test_official_url_validation_rejects_deceptive_ports_and_broad_ac_in() -> None:
    """Reject HTTP, credentials, malformed ports, broad .ac.in/.edu.in, and fake gov domains."""
    assert validate_official_evidence_url("https://scholarships.gov.in/portal")[0] is True
    assert validate_official_evidence_url("https://rural.nic.in")[0] is True
    assert validate_official_evidence_url("https://licindia.in/plan")[0] is True
    # Explicit reviewed exception allows specific .ac.in domain, while broad .ac.in is rejected
    assert validate_official_evidence_url("https://random-college.ac.in/page")[0] is False
    assert validate_official_evidence_url("https://random.edu.in/page")[0] is False
    assert (
        validate_official_evidence_url("https://ugc.ac.in/schemes", domain_exceptions=frozenset({"ugc.ac.in"}))[0]
        is True
    )

    for bad_url in (
        "http://scholarships.gov.in",
        "https://user:pass@scholarships.gov.in",
        "https://scholarships.gov.in:99999/apply",
        "https://scholarships.gov.in:abc/apply",
        "https://gov.in.evil.com",
        "https://mygov.in.attacker.org/apply",
        "https://evil.com/?x=.gov.in",
        "https://government-fake.com",
        "blob:https://scholarships.gov.in/123",
    ):
        ok, _ = validate_official_evidence_url(bad_url)
        assert ok is False, f"Expected rejection for {bad_url}"


def test_build_prioritized_queue_preserves_pending_review_and_record_hashes() -> None:
    """Generated queue must have record_sha256, pending_review status, and zero auto-approvals."""
    proposals = build_prioritized_queue(limit=10)
    assert len(proposals) == 10
    assert all(p.review_status == "pending_review" for p in proposals)
    assert all(p.approval_attestation is None for p in proposals)
    assert all(len(p.record_sha256) == 64 for p in proposals)
    assert proposals[0].certainty == "confirmed"
    assert proposals[0].severity == "high"


def test_dry_run_rejects_unsafe_proposals_and_preserves_original_file(tmp_path: Path) -> None:
    """Reject missing attestation, whitespace fields, earlier approval_date, stale hash, and protected fields."""
    rec = _sample_scheme()
    schemes_file = tmp_path / "schemes.json"
    original_bytes = json.dumps([rec]).encode("utf-8")
    schemes_file.write_bytes(original_bytes)
    ref_date = datetime.date(2026, 12, 11)

    p_no_att = _approved_proposal(rec)
    p_no_att.approval_attestation = None

    with pytest.raises(ValueError, match="whitespace"):
        ApprovalAttestation(
            approved_by="   ",
            approval_date="2026-12-10",
            evidence_reference="Ref",
            approval_digest="a" * 64,
        )

    unsafe_cases = [
        p_no_att,
        _approved_proposal(rec, tamper_digest=True),
        _approved_proposal(rec, approval_date="2026-12-01", evidence_date="2026-12-09"),  # approval < evidence
        _approved_proposal(rec, record_sha256="a" * 64),
        _approved_proposal(rec, field="has_parsed_rule", proposed_value=True),
        _approved_proposal(rec, field="verified", proposed_value=True),
        _approved_proposal(rec, evidence_url="https://gov.in.evil.com"),
        _approved_proposal(rec, evidence_date="2026-12-25"),
        _approved_proposal(rec, field="states", proposed_value=["Tamil Nadu"]),
    ]

    preview = dry_run_proposals(unsafe_cases, schemes_path=schemes_file, reference_date=ref_date)
    assert preview["batch_valid"] is False
    assert preview["applicable_count"] == 0
    assert preview["rejected_count"] == len(unsafe_cases)
    assert schemes_file.read_bytes() == original_bytes


def test_batch_rejects_duplicate_ids_and_combined_cross_field_conflicts(tmp_path: Path) -> None:
    """Duplicate proposal IDs or multi-proposal combined conflicts must reject the entire batch."""
    rec = _sample_scheme()
    schemes_file = tmp_path / "schemes.json"
    backup_file = tmp_path / "backup.json"
    audit_file = tmp_path / "audit.json"
    schemes_file.write_text(json.dumps([rec]), encoding="utf-8")
    ref_date = datetime.date(2026, 12, 11)

    p1 = _approved_proposal(rec)
    p2 = _approved_proposal(rec, field="ministry", proposed_value="MoF", proposal_id=p1.proposal_id)
    res_dup = apply_approved_proposals([p1, p2], schemes_file, backup_file, audit_file, reference_date=ref_date)
    assert res_dup["applied_count"] == 0
    assert not backup_file.exists()

    # Multi-proposal combined conflict: min_age=40 and max_age=30
    p_min = _approved_proposal(rec, field="min_age", proposed_value=40)
    p_max = _approved_proposal(rec, field="max_age", proposed_value=30)
    res_conflict = apply_approved_proposals(
        [p_min, p_max], schemes_file, backup_file, audit_file, reference_date=ref_date
    )
    assert res_conflict["applied_count"] == 0
    assert json.loads(schemes_file.read_text())[0]["min_age"] == 18


def test_apply_prevents_backup_overwrite_and_concurrent_lock(tmp_path: Path) -> None:
    """Refuse to overwrite an existing backup and block concurrent locked transactions."""
    rec = _sample_scheme()
    schemes_file = tmp_path / "schemes.json"
    backup_file = tmp_path / "backup.json"
    audit_file = tmp_path / "audit.json"
    lock_file = tmp_path / ".schemes.json.lock"
    schemes_file.write_text(json.dumps([rec]), encoding="utf-8")
    backup_file.write_text("existing-backup", encoding="utf-8")
    ref_date = datetime.date(2026, 12, 11)

    with pytest.raises(FileExistsError, match="Refusing to overwrite"):
        apply_approved_proposals(
            [_approved_proposal(rec)],
            schemes_file,
            backup_file,
            audit_file,
            lock_path=lock_file,
            reference_date=ref_date,
        )

    backup_file.unlink()
    fd = os.open(lock_file, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with pytest.raises(BlockingIOError, match="Another correction transaction"):
            apply_approved_proposals(
                [_approved_proposal(rec)],
                schemes_file,
                backup_file,
                audit_file,
                lock_path=lock_file,
                reference_date=ref_date,
            )
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def test_apply_creates_verified_backup_and_detects_audit_tampering(tmp_path: Path) -> None:
    """Successful batch verifies backup/output/audit hashes and detects audit-log tampering."""
    rec = _sample_scheme()
    schemes_file = tmp_path / "schemes.json"
    backup_file = tmp_path / "backup.json"
    audit_file = tmp_path / "audit.json"
    schemes_file.write_bytes((json.dumps([rec], indent=2) + "\n").encode("utf-8"))

    res = apply_approved_proposals(
        [_approved_proposal(rec)],
        schemes_file,
        backup_file,
        audit_file,
        reference_date=datetime.date(2026, 12, 11),
    )

    assert res["applied_count"] == 1
    assert compute_bytes_hash(backup_file.read_bytes()) == res["backup_sha256"]
    assert compute_bytes_hash(schemes_file.read_bytes()) == res["output_sha256"]
    assert compute_bytes_hash(audit_file.read_bytes()) == res["audit_log_sha256"]

    ok, errs = verify_audit_log(audit_file)
    assert ok is True and errs == []

    log_data = json.loads(audit_file.read_text())
    log_data[0]["new_value"] = "Tampered text"
    audit_file.write_text(json.dumps(log_data), encoding="utf-8")
    ok_after, errs_after = verify_audit_log(audit_file)
    assert ok_after is False
    assert any("tampering" in e.lower() for e in errs_after)


def test_failure_restores_both_catalog_and_preexisting_audit_log(tmp_path: Path) -> None:
    """Failed audit write must restore both catalog and original pre-existing audit log."""
    rec1 = _sample_scheme()
    schemes_file = tmp_path / "schemes.json"
    backup1 = tmp_path / "backup1.json"
    backup2 = tmp_path / "backup2.json"
    audit_file = tmp_path / "audit.json"
    schemes_file.write_bytes((json.dumps([rec1], indent=2) + "\n").encode("utf-8"))
    ref_date = datetime.date(2026, 12, 11)

    # First valid transaction establishes a pre-existing audit log
    apply_approved_proposals([_approved_proposal(rec1)], schemes_file, backup1, audit_file, reference_date=ref_date)
    pre_tx2_catalog_bytes = schemes_file.read_bytes()
    pre_tx2_audit_bytes = audit_file.read_bytes()

    rec2 = json.loads(pre_tx2_catalog_bytes.decode("utf-8"))[0]

    def fail_on_audit_write(target: Path, payload: bytes) -> None:
        if target == audit_file:
            raise OSError("Simulated disk full on audit write")
        target.write_bytes(payload)

    with pytest.raises(RuntimeError, match="rolled back cleanly"):
        apply_approved_proposals(
            [_approved_proposal(rec2, field="ministry", proposed_value="MoF")],
            schemes_file,
            backup2,
            audit_file,
            reference_date=ref_date,
            _write_hook=fail_on_audit_write,
        )

    assert schemes_file.read_bytes() == pre_tx2_catalog_bytes
    assert audit_file.read_bytes() == pre_tx2_audit_bytes


def test_interrupted_journal_blocks_writes_and_recovers_both_files(tmp_path: Path) -> None:
    """An interrupted transaction journal blocks new writes until recover_interrupted_transaction runs."""
    rec = _sample_scheme()
    schemes_file = tmp_path / "schemes.json"
    backup_file = tmp_path / "backup.json"
    audit_file = tmp_path / "audit.json"
    audit_backup = backup_file.with_suffix(backup_file.suffix + ".audit.bak")
    journal_file = tmp_path / ".schemes.json.tx_journal.json"
    lock_file = tmp_path / ".schemes.json.lock"

    orig_cat = (json.dumps([rec], indent=2) + "\n").encode("utf-8")
    orig_aud = b"[]"
    schemes_file.write_bytes(orig_cat)
    backup_file.write_bytes(orig_cat)
    audit_file.write_bytes(b"corrupted-partial-audit")
    audit_backup.write_bytes(orig_aud)

    journal_file.write_text(
        json.dumps(
            {
                "status": "in_progress",
                "schemes_path": str(schemes_file),
                "backup_path": str(backup_file),
                "audit_log_path": str(audit_file),
                "audit_backup_path": str(audit_backup),
                "lock_path": str(lock_file),
                "original_catalog_sha256": compute_bytes_hash(orig_cat),
                "audit_existed_before": True,
                "original_audit_sha256": compute_bytes_hash(orig_aud),
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(RuntimeError, match="Interrupted transaction journal"):
        apply_approved_proposals(
            [_approved_proposal(rec)],
            schemes_file,
            backup_file,
            audit_file,
            journal_path=journal_file,
            lock_path=lock_file,
            reference_date=datetime.date(2026, 12, 11),
        )

    rec_res = recover_interrupted_transaction(journal_file)
    assert rec_res["recovered"] is True
    assert not journal_file.exists()
    assert schemes_file.read_bytes() == orig_cat
    assert audit_file.read_bytes() == orig_aud


def test_phase_5_5d4b_apply_url_null_proposals_require_human_approval_and_fresh_hashes(tmp_path: Path) -> None:
    """Verify null apply_url proposals require human approval, attestation, fresh hash, and matching old_value."""
    dmr_rec = _sample_scheme(sid="dmrnicmasii")
    dmr_rec["apply_url"] = "https://cms.tn.gov.in/sites/default/files/documents/swwe_e_cc_2022_23.pdf"
    gnc_rec = _sample_scheme(sid="gnc")
    gnc_rec["apply_url"] = "https://poompuhar.com/tnhdc/downloads/1697107607445135746.pdf"

    schemes_file = tmp_path / "schemes.json"
    backup_file = tmp_path / "backup.json"
    audit_file = tmp_path / "audit.json"
    orig_bytes = (json.dumps([dmr_rec, gnc_rec], indent=2) + "\n").encode("utf-8")
    schemes_file.write_bytes(orig_bytes)
    ref_date = datetime.date(2026, 12, 17)

    # 1. pending_review proposals cannot be applied
    pending_dmr = CorrectionProposal(
        proposal_id="dmrnicmasii:apply_url",
        scheme_id="dmrnicmasii",
        field="apply_url",
        record_sha256=compute_record_hash(dmr_rec),
        old_value=dmr_rec["apply_url"],
        proposed_value=None,
        evidence_url="https://tirupathur.nic.in/scheme/dr-muthulakshmi-reddy-ninaivu-inter-caste-marriage-assistance-scheme/",
        evidence_date="2026-12-17",
        source_type="official_portal",
        review_status="pending_review",
        approval_attestation=None,
        rationale="Pending human review for broken apply_url.",
    )
    pending_gnc = CorrectionProposal(
        proposal_id="gnc:apply_url",
        scheme_id="gnc",
        field="apply_url",
        record_sha256=compute_record_hash(gnc_rec),
        old_value=gnc_rec["apply_url"],
        proposed_value=None,
        evidence_url="https://www.myscheme.gov.in/schemes/gnc",
        evidence_date="2026-12-17",
        source_type="official_portal",
        review_status="pending_review",
        approval_attestation=None,
        rationale="Pending human review for broken apply_url.",
    )
    res_pending = apply_approved_proposals(
        [pending_dmr, pending_gnc],
        schemes_file,
        backup_file,
        audit_file,
        reference_date=ref_date,
    )
    assert res_pending["applied_count"] == 0
    assert res_pending["rejected_count"] == 2
    assert schemes_file.read_bytes() == orig_bytes
    # 2. Missing approval_attestation is rejected even if status is approved
    no_att = pending_dmr.model_copy(update={"review_status": "approved", "approval_attestation": None})
    dry_no_att = dry_run_proposals([no_att], schemes_path=schemes_file, reference_date=ref_date)
    assert dry_no_att["batch_valid"] is False
    assert any("approval_attestation" in e for e in dry_no_att["rejected"][0]["errors"])

    # 3. Stale record_sha256 is rejected
    stale_hash = _approved_proposal(
        dmr_rec,
        field="apply_url",
        proposed_value=None,
        evidence_url="https://tirupathur.nic.in/scheme/dr-muthulakshmi-reddy-ninaivu-inter-caste-marriage-assistance-scheme/",
        evidence_date="2026-12-17",
        approval_date="2026-12-17",
        record_sha256="0" * 64,
    )
    stale_digest = compute_approval_digest(
        stale_hash,
        approved_by="reviewer@example.org",
        approval_date="2026-12-17",
        evidence_reference="Tirupathur NIC",
    )
    stale_hash = stale_hash.model_copy(
        update={
            "approval_attestation": ApprovalAttestation(
                approved_by="reviewer@example.org",
                approval_date="2026-12-17",
                evidence_reference="Tirupathur NIC",
                approval_digest=stale_digest,
            )
        }
    )
    dry_stale = dry_run_proposals([stale_hash], schemes_path=schemes_file, reference_date=ref_date)
    assert dry_stale["batch_valid"] is False
    assert any("Stale record hash" in e for e in dry_stale["rejected"][0]["errors"])

    # 4. Mismatched old_value is rejected
    bad_old = _approved_proposal(
        gnc_rec,
        field="apply_url",
        proposed_value=None,
        evidence_url="https://www.myscheme.gov.in/schemes/gnc",
        evidence_date="2026-12-17",
        approval_date="2026-12-17",
        old_value="https://example.com/different.pdf",
    )
    bad_old_digest = compute_approval_digest(
        bad_old,
        approved_by="reviewer@example.org",
        approval_date="2026-12-17",
        evidence_reference="TNHDC PDF",
    )
    bad_old = bad_old.model_copy(
        update={
            "approval_attestation": ApprovalAttestation(
                approved_by="reviewer@example.org",
                approval_date="2026-12-17",
                evidence_reference="TNHDC PDF",
                approval_digest=bad_old_digest,
            )
        }
    )
    dry_bad_old = dry_run_proposals([bad_old], schemes_path=schemes_file, reference_date=ref_date)
    assert dry_bad_old["batch_valid"] is False
    assert any("Stale field value" in e for e in dry_bad_old["rejected"][0]["errors"])

    # 5. Valid test-only human-attested proposals pass dry-run only without mutating catalog
    valid_dmr = _approved_proposal(
        dmr_rec,
        field="apply_url",
        proposed_value=None,
        evidence_url="https://tirupathur.nic.in/scheme/dr-muthulakshmi-reddy-ninaivu-inter-caste-marriage-assistance-scheme/",
        evidence_date="2026-12-17",
        approval_date="2026-12-17",
        evidence_reference="Tirupathur NIC",
    )
    valid_gnc = _approved_proposal(
        gnc_rec,
        field="apply_url",
        proposed_value=None,
        evidence_url="https://www.myscheme.gov.in/schemes/gnc",
        evidence_date="2026-12-17",
        approval_date="2026-12-17",
        evidence_reference="TNHDC 2026-27 PDF",
    )
    dry_ok = dry_run_proposals([valid_dmr, valid_gnc], schemes_path=schemes_file, reference_date=ref_date)
    assert dry_ok["batch_valid"] is True
    assert dry_ok["applicable_count"] == 2
    assert dry_ok["affected_scheme_ids"] == ["dmrnicmasii", "gnc"]
    assert all(ch["proposed_value"] is None for ch in dry_ok["changes"])
    assert schemes_file.read_bytes() == orig_bytes
