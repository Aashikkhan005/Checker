"""Unit tests for government scheme data freshness and compliance audit script."""

from __future__ import annotations

import datetime
import json
from pathlib import Path

from scripts.audit_schemes import audit_scheme, audit_schemes_file, main


def test_audit_scheme_fresh_and_active():
    """Verify that a recently verified active scheme passes audit with no issues."""
    ref_date = datetime.date(2026, 11, 17)
    scheme = {
        "id": "valid-scheme",
        "name": "Pradhan Mantri Valid Scheme",
        "description": "Valid scheme description for auditing.",
        "benefits": "Financial benefit and grant assistance.",
        "ministry": "Ministry of Finance",
        "official_url": "https://valid.gov.in",
        "last_verified": "2026-10-01",  # ~47 days old
        "status": "active",
    }
    result = audit_scheme(scheme, max_age_days=180, reference_date=ref_date)
    assert result.is_stale is False
    assert result.is_unverified is False
    assert result.is_closed is False
    assert len(result.issues) == 0
    assert result.age_days == 47


def test_audit_scheme_unverified_is_not_an_issue():
    """Verify that missing optional last_verified is tracked as unverified, not an error."""
    scheme = {
        "id": "unverified-scheme",
        "name": "Imported Public Scheme",
        "official_url": "https://myscheme.gov.in/schemes/test",
        "last_verified": None,
        "status": "active",
    }
    result = audit_scheme(scheme, max_age_days=180)
    assert result.is_unverified is True
    assert result.is_stale is False
    assert len(result.issues) == 0


def test_audit_scheme_flags_older_than_six_months():
    """Verify that schemes verified older than 180 days are flagged as stale."""
    ref_date = datetime.date(2026, 11, 17)
    scheme = {
        "id": "stale-scheme",
        "name": "Old Verified Scheme",
        "official_url": "https://stale.gov.in",
        "last_verified": "2026-03-01",  # > 260 days old
        "status": "active",
    }
    result = audit_scheme(scheme, max_age_days=180, reference_date=ref_date)
    assert result.is_stale is True
    assert any("is 261 days old (> 180 days" in issue for issue in result.issues)


def test_audit_scheme_flags_closed_program():
    """Verify that discontinued/closed schemes are flagged."""
    ref_date = datetime.date(2026, 11, 17)
    scheme = {
        "id": "closed-scheme",
        "name": "Discontinued Subsidy Scheme",
        "official_url": "https://agri.gov.in",
        "last_verified": "2026-11-01",
        "status": "closed",
    }
    result = audit_scheme(scheme, max_age_days=180, reference_date=ref_date)
    assert result.is_closed is True
    assert any("marked as 'closed'" in issue for issue in result.issues)


def test_audit_scheme_flags_missing_official_url_or_invalid_date():
    """Verify missing mandatory fields and future dates are caught."""
    ref_date = datetime.date(2026, 11, 17)
    scheme = {
        "id": "bad-scheme",
        "name": "Bad Scheme",
        # missing official_url
        "last_verified": "2027-01-01",  # Future date relative to 2026-11-17
        "status": "active",
    }
    result = audit_scheme(scheme, max_age_days=180, reference_date=ref_date)
    assert any("official_url" in issue for issue in result.issues)
    assert any("in the future" in issue for issue in result.issues)


def test_audit_schemes_file_production_catalog():
    """Verify auditing of real production catalog data/schemes.json."""
    results, summary = audit_schemes_file(Path("data/schemes.json"))
    assert summary["total"] >= 4000
    assert summary["unverified"] >= 4000
    assert summary["stale"] == 0
    assert summary["closed"] == 1
    assert summary["with_issues"] == 1
    flagged = [r for r in results if r.issues]
    assert len(flagged) == 1
    assert flagged[0].id == "vpby"
    assert flagged[0].issues == ["Scheme status is marked as 'closed' / inactive"]


def test_audit_cli_entrypoint():
    """Verify audit CLI returns 0 normally and 1 under --strict due to the 1 known closed scheme."""
    assert main(["--data-path", "data/schemes.json", "--days", "180"]) == 0
    assert main(["--data-path", "data/schemes.json", "--strict", "--days", "180"]) == 1


def test_audit_cli_entrypoint_strict_failure(tmp_path: Path):
    """Verify audit main function returns 1 under --strict when stale schemes are detected."""
    stale_file = tmp_path / "stale_schemes.json"
    stale_data = [
        {
            "id": "stale-1",
            "name": "Stale Scheme",
            "official_url": "https://example.gov.in",
            "last_verified": "2020-01-01",
            "status": "active",
        }
    ]
    stale_file.write_text(json.dumps(stale_data))
    exit_code = main(["--data-path", str(stale_file), "--strict", "--days", "180"])
    assert exit_code == 1


def test_audit_cli_entrypoint_file_error():
    """Verify audit main function handles file errors gracefully and returns exit code 2."""
    exit_code = main(["--data-path", "data/non_existent_path.json"])
    assert exit_code == 2
