"""Focused tests for Phase 5.5D.3A offline link inventory and review queue."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from unittest.mock import patch

from scripts.link_inventory import build_link_inventory, generate_report, is_generic_directory_url, normalize_url


def test_normalize_url_conservative():
    """Conservative normalization lowercases scheme/host and normalizes empty root path without changing destination."""
    assert normalize_url("  HTTPS://Scholarships.GOV.IN ") == "https://scholarships.gov.in/"
    assert normalize_url("https://scholarships.gov.in/") == "https://scholarships.gov.in/"
    assert normalize_url("https://example.gov.in/Portal/Apply?id=12") == "https://example.gov.in/Portal/Apply?id=12"


def test_build_link_inventory_counts_duplicates_pdfs_unsafe_missing_and_determinism():
    """Verify URL counting, duplicate grouping, PDFs, unsafe/malformed URLs, missing links, and deterministic order."""
    records = [
        {
            "id": "s-dup-1",
            "name": "Scheme Dup 1",
            "official_url": "https://www.myscheme.gov.in/schemes/s-dup-1",
            "apply_url": "https://cms.tn.gov.in/sites/default/files/documents/swwe_e_cc_2022_23.pdf",
        },
        {
            "id": "s-dup-2",
            "name": "Scheme Dup 2",
            "official_url": "https://www.myscheme.gov.in/schemes/s-dup-2",
            "apply_url": "HTTPS://CMS.TN.GOV.IN/sites/default/files/documents/swwe_e_cc_2022_23.pdf",
        },
        {
            "id": "s-pdf-unique",
            "name": "Unique PDF",
            "official_url": "https://www.myscheme.gov.in/schemes/s-pdf-unique",
            "apply_url": "https://example.gov.in/forms/application.pdf",
        },
        {
            "id": "s-generic",
            "name": "Generic Dir",
            "official_url": "https://www.myscheme.gov.in/schemes/s-generic",
            "apply_url": "https://mariyojana.gujarat.gov.in/Schemeatoz.aspx",
        },
        {
            "id": "s-unsafe",
            "name": "Unsafe",
            "official_url": "https://www.myscheme.gov.in/schemes/s-unsafe",
            "apply_url": "javascript:alert(1)",
        },
        {
            "id": "s-localhost",
            "name": "Localhost",
            "official_url": "https://www.myscheme.gov.in/schemes/s-localhost",
            "apply_url": "http://localhost:8080/apply",
        },
        {
            "id": "s-missing",
            "name": "Missing",
            "official_url": "https://www.myscheme.gov.in/schemes/s-missing",
            "apply_url": None,
        },
        {
            "id": "s-clean",
            "name": "Clean Specific",
            "official_url": "https://www.myscheme.gov.in/schemes/s-clean",
            "apply_url": "https://scholarships.gov.in/fresh/login",
        },
    ]

    report_1 = build_link_inventory(records, queue_limit=500)
    report_2 = build_link_inventory(list(reversed(records)), queue_limit=500)

    # Deterministic output regardless of input record ordering
    assert json.dumps(report_1, sort_keys=True) == json.dumps(report_2, sort_keys=True)

    stats = report_1["statistics"]
    assert stats["total_schemes"] == 8
    assert stats["nonempty_apply_url"] == 7
    assert stats["missing_apply_url"] == 1
    assert stats["malformed_or_unsafe_apply_url"] == 2
    assert stats["nonempty_official_url"] == 8
    assert stats["missing_official_url"] == 0
    assert stats["pdf_apply_url_count"] == 3
    assert stats["shared_apply_url_groups"] == 1
    assert stats["shared_apply_url_records"] == 2

    queue = report_1["review_queue"]
    # Every entry stays unverified offline (never confirmed_broken)
    assert all(e["verification_status"] == "unverified" for e in queue)
    assert all(e["last_checked"] is None and e["http_status"] is None for e in queue)

    # Unsafe/malformed entries present with normalized_url=None
    unsafe_entries = [e for e in queue if "malformed_or_unsafe_url" in e["reasons"]]
    assert {e["original_url"] for e in unsafe_entries} == {"javascript:alert(1)", "http://localhost:8080/apply"}
    assert all(e["normalized_url"] is None for e in unsafe_entries)

    # Missing apply_url entry
    missing_entries = [e for e in queue if "missing_apply_url" in e["reasons"]]
    assert len(missing_entries) == 1
    assert missing_entries[0]["original_url"] is None
    assert missing_entries[0]["affected_scheme_ids"] == ["s-missing"]

    # Duplicate PDF entry maps to both affected scheme IDs and preserves original_url_variants
    dup_pdf = next(e for e in queue if "duplicate_apply_url" in e["reasons"])
    assert dup_pdf["affected_scheme_ids"] == ["s-dup-1", "s-dup-2"]
    assert "pdf_destination" in dup_pdf["reasons"]
    assert "confirmed_broken" not in dup_pdf["verification_status"]
    assert dup_pdf["original_url_variants"] == [
        {
            "original_url": "HTTPS://CMS.TN.GOV.IN/sites/default/files/documents/swwe_e_cc_2022_23.pdf",
            "count": 1,
            "affected_scheme_ids": ["s-dup-2"],
        },
        {
            "original_url": "https://cms.tn.gov.in/sites/default/files/documents/swwe_e_cc_2022_23.pdf",
            "count": 1,
            "affected_scheme_ids": ["s-dup-1"],
        },
    ]

    # Query parameters remain distinct when they differ
    query_records = [
        {
            "id": "q1",
            "name": "Query 1",
            "official_url": "https://www.myscheme.gov.in/schemes/q1",
            "apply_url": "https://example.gov.in/apply?scheme=1",
        },
        {
            "id": "q2",
            "name": "Query 2",
            "official_url": "https://www.myscheme.gov.in/schemes/q2",
            "apply_url": "https://example.gov.in/apply?scheme=2",
        },
    ]
    q_report = build_link_inventory(query_records)
    assert q_report["statistics"]["unique_normalized_apply_urls"] == 2
    assert q_report["statistics"]["shared_apply_url_groups"] == 0

    # Generic directory heuristic
    assert is_generic_directory_url("https://mariyojana.gujarat.gov.in/Schemeatoz.aspx") is True
    assert is_generic_directory_url("https://scholarships.gov.in/fresh/login") is False


def test_generate_report_is_offline_and_leaves_catalog_untouched(tmp_path: Path):
    """Ensure generate_report makes zero network calls and never modifies the source catalog."""
    src_path = tmp_path / "schemes.json"
    out_path = tmp_path / "out" / "link_inventory_report.json"
    payload = [
        {
            "id": "a1",
            "name": "Scheme A1",
            "official_url": "https://www.myscheme.gov.in/schemes/a1",
            "apply_url": "https://example.gov.in/form.pdf",
        }
    ]
    src_path.write_text(json.dumps(payload), encoding="utf-8")
    before_hash = hashlib.sha256(src_path.read_bytes()).hexdigest()

    with patch("socket.create_connection", side_effect=AssertionError("Network access is forbidden")):
        report = generate_report(input_path=src_path, output_path=out_path, queue_limit=50)

    after_hash = hashlib.sha256(src_path.read_bytes()).hexdigest()
    assert before_hash == after_hash
    assert out_path.exists()
    written = json.loads(out_path.read_text(encoding="utf-8"))
    assert written == report
