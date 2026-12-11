"""Focused automated tests for the comprehensive government scheme catalog audit."""

from __future__ import annotations

import json
from pathlib import Path

from scripts.catalog_audit import audit_catalog, main, render_markdown_summary


def test_catalog_audit_detects_confirmed_and_suspected_issues(tmp_path: Path) -> None:
    """Verify detection of duplicates, URLs, schema/state mismatches, engine gaps, and certainty tags."""
    sample_catalog = [
        {
            "id": "dup-1",
            "name": "Sample Welfare Scheme",
            "official_url": "https://www.myscheme.gov.in/schemes/dup-1",
            "apply_url": "blob:https://example.com/123",
            "description": "Financial assistance scheme.",
            "eligibility_text": "Minimum age 18 years and annual income below 2 lakh.",
            "ministry": "Ministry of Social Justice",
            "states": ["All"],
            "level_or_state": "Central",
            "has_parsed_rule": False,
            "verified": False,
        },
        {
            "id": "dup-1",
            "name": "Sample Welfare Scheme!",
            "official_url": "ftp://invalid.example.com",
            "description": None,
            "eligibility_text": None,
            "states": ["Unknownland"],
            "level_or_state": "Tamil Nadu",
            "categories": ["INVALID_CAT"],
            "status": "closed",
            "verified": False,
        },
        {
            "id": "old-text-1",
            "name": "Legacy Training 2021-22",
            "official_url": "https://www.myscheme.gov.in/schemes/old-text-1",
            "description": "Discontinued batch scheme from 2021-22.",
            "eligibility_text": "Open to SC candidates.",
            "department": "State Dept",
            "states": ["Tamil Nadu"],
            "level_or_state": "Tamil Nadu",
            "has_parsed_rule": True,
            "categories": ["SC"],
            "scraped_at": "2026-07-05 10:00:00+00",
        },
    ]
    data_file = tmp_path / "schemes.json"
    data_file.write_text(json.dumps(sample_catalog), encoding="utf-8")

    queue_file = tmp_path / "queue.json"
    queue_file.write_text(json.dumps([{"id": "dup-1", "flags": ["conflicting_income_criteria"]}]), encoding="utf-8")

    report = audit_catalog(data_path=data_file, queue_path=queue_file)
    metrics = report["summary"]["catalog_metrics"]
    codes = {(f["scheme_id"], f["code"], f["certainty"]) for f in report["findings"]}

    assert report["total_schemes"] == 3
    assert metrics["duplicate_ids"] == 1
    assert metrics["near_duplicate_names"] == 1
    assert metrics["invalid_official_url"] == 1
    assert metrics["invalid_apply_url"] == 1
    assert metrics["unknown_states"] == 1
    assert metrics["unknown_categories"] == 1
    assert metrics["confirmed_closed"] == 1
    assert metrics["suspected_outdated"] == 1
    assert metrics["unparsed_text_criteria_risk"] == 1

    assert ("dup-1", "duplicate_id", "confirmed") in codes
    assert ("dup-1", "invalid_official_url", "confirmed") in codes
    assert ("dup-1", "confirmed_closed", "confirmed") in codes
    assert ("dup-1", "unparsed_eligibility_criteria", "suspected") in codes
    assert ("old-text-1", "suspected_outdated_text", "suspected") in codes

    # Prioritized queue should place critical/confirmed findings ahead of suspected findings
    queue = report["prioritized_verification_queue"]
    assert len(queue) > 0
    assert queue[0]["severity"] == "critical"
    assert queue[0]["certainty"] == "confirmed"


def test_catalog_audit_is_deterministic_and_handles_non_dict(tmp_path: Path) -> None:
    """Verify deterministic output and safe handling of malformed non-dict entries."""
    data_file = tmp_path / "malformed.json"
    data_file.write_text(
        json.dumps(["not-a-dict", {"id": "ok", "name": "OK", "official_url": "https://myscheme.gov.in/ok"}])
    )

    r1 = audit_catalog(data_path=data_file, queue_path=None)
    r2 = audit_catalog(data_path=data_file, queue_path=None)
    assert r1 == r2
    assert any(f["code"] == "non_dict_record" for f in r1["findings"])


def test_catalog_audit_cli_generates_json_and_markdown(tmp_path: Path) -> None:
    """Verify CLI writes machine-readable JSON and Markdown summary cleanly."""
    data_file = tmp_path / "schemes.json"
    data_file.write_text(
        json.dumps(
            [
                {
                    "id": "s1",
                    "name": "Scheme One",
                    "official_url": "https://www.myscheme.gov.in/schemes/s1",
                    "description": "Desc",
                    "eligibility_text": "Age 18+",
                    "ministry": "MoE",
                    "states": ["All"],
                    "level_or_state": "Central",
                    "has_parsed_rule": False,
                }
            ]
        ),
        encoding="utf-8",
    )
    json_out = tmp_path / "report.json"
    md_out = tmp_path / "report.md"

    exit_code = main(
        [
            "--data-path",
            str(data_file),
            "--queue-path",
            str(tmp_path / "missing_queue.json"),
            "--json-out",
            str(json_out),
            "--md-out",
            str(md_out),
        ]
    )
    assert exit_code == 0
    parsed_json = json.loads(json_out.read_text(encoding="utf-8"))
    assert parsed_json["total_schemes"] == 1
    md_text = md_out.read_text(encoding="utf-8")
    assert "# Government Scheme Data Quality Audit" in md_text
    assert render_markdown_summary(parsed_json) == md_text
