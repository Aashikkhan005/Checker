"""Unit tests for government scheme data freshness and compliance audit script."""

from __future__ import annotations

import datetime
from pathlib import Path

from scripts.audit_schemes import audit_scheme, audit_schemes_file, main


def test_audit_scheme_fresh_and_active():
    """Verify that a recently verified active scheme passes audit with no issues."""
    ref_date = datetime.date(2026, 11, 17)
    scheme = {
        "id": "valid-scheme",
        "name": "Pradhan Mantri Valid Scheme",
        "short_description": "Valid scheme description for auditing.",
        "benefits": "Financial benefit and grant assistance.",
        "ministry": "Ministry of Finance",
        "level": "central",
        "official_url": "https://valid.gov.in",
        "source_url": "https://valid.gov.in",
        "last_verified": "2026-10-01",  # ~47 days old
        "status": "active",
    }
    result = audit_scheme(scheme, max_age_days=180, reference_date=ref_date)
    assert result.is_stale is False
    assert result.is_closed is False
    assert len(result.issues) == 0
    assert result.age_days == 47


def test_audit_scheme_flags_older_than_six_months():
    """Verify that schemes verified older than 180 days are flagged as stale."""
    ref_date = datetime.date(2026, 11, 17)
    scheme = {
        "id": "stale-scheme",
        "name": "Old Unverified Scheme",
        "short_description": "Old scheme needing statutory re-verification.",
        "benefits": "Free training and stipend support.",
        "ministry": "Ministry of Skill Development",
        "level": "central",
        "official_url": "https://stale.gov.in",
        "source_url": "https://stale.gov.in",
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
        "short_description": "Discontinued government program.",
        "benefits": "Past subsidy support.",
        "ministry": "Ministry of Agriculture",
        "level": "central",
        "official_url": "https://agri.gov.in",
        "source_url": "https://agri.gov.in",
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
        "short_description": "Bad scheme description.",
        "benefits": "None",
        "ministry": "Ministry of Youth",
        "level": "central",
        # missing official_url
        "source_url": "https://example.gov.in",
        "last_verified": "2027-01-01",  # Future date relative to 2026-11-17
        "status": "active",
    }
    result = audit_scheme(scheme, max_age_days=180, reference_date=ref_date)
    assert any("official_url" in issue for issue in result.issues)
    assert any("in the future" in issue for issue in result.issues)


def test_audit_schemes_file_production_catalog():
    """Verify auditing of current production catalog data/schemes.json."""
    results, summary = audit_schemes_file(Path("data/schemes.json"))
    assert summary["total"] == 3
    assert summary["valid_and_fresh"] == 3
    assert summary["stale"] == 0
    assert summary["closed"] == 0


def test_audit_cli_entrypoint():
    """Verify audit main function returns 0 for healthy schemes catalog."""
    exit_code = main(["--data-path", "data/schemes.json", "--strict", "--days", "180"])
    assert exit_code == 0


def test_audit_cli_entrypoint_strict_failure():
    """Verify audit main function returns 1 under --strict when stale schemes are detected."""
    exit_code = main(["--data-path", "data/schemes.json", "--strict", "--days", "1"])
    assert exit_code == 1


def test_audit_cli_entrypoint_file_error():
    """Verify audit main function handles file errors gracefully and returns exit code 2."""
    exit_code = main(["--data-path", "data/non_existent_path.json"])
    assert exit_code == 2
