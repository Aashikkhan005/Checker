"""Targeted tests for the minimal 5-scheme verification workflow."""

from pathlib import Path

from scripts.verify_schemes import load_verification_queue, main


def test_verification_queue_has_five_active_unverified_schemes():
    """Verify 5 active schemes are tracked with valid URLs and remain verified=False."""
    rows = load_verification_queue(
        queue_path=Path("data/verification_queue.json"),
        schemes_path=Path("data/schemes.json"),
    )
    assert len(rows) == 5
    for row in rows:
        assert row["exists"] is True
        assert row["active"] is True
        assert row["urls_valid"] is True
        assert row["verified"] is False
        assert row["last_verified"] is None
        assert row["review_status"] == "pending_official_check"
        assert set(row["pending_checks"]) == {"eligibility", "benefits", "application_status"}


def test_verify_schemes_cli_runs_cleanly():
    """Verify CLI exits with 0."""
    assert main(["--queue-path", "data/verification_queue.json", "--schemes-path", "data/schemes.json"]) == 0
