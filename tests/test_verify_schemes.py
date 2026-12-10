"""Taverrgeted tests for the 5-scheme verification workflow."""

import json
from pathlib import Path

from scripts.verify_schemes import load_verification_queue, main


def test_verification_queue_step_3_3c_metadata():
    """Verify all 5 schemes record 2026-12-09 research, partial verification, flags, and remain verified=False."""
    queue_path = Path("data/verification_queue.json")
    raw_queue = json.loads(queue_path.read_text(encoding="utf-8"))
    by_id = {entry["id"]: entry for entry in raw_queue}

    assert set(by_id) == {"fpgsdau", "ifticmwstc", "imspesy", "ahst", "ahstc-dc"}
    for entry in raw_queue:
        assert entry["verified"] is False
        assert entry["last_verified"] is None
        assert entry["research_date"] == "2026-12-09"
        assert entry["review_status"] == "partially_verified"
        assert entry["confirmed_eligibility"]
        assert entry["confirmed_benefits"]
        assert len(entry["official_sources"]) >= 2
        assert len(entry["unresolved_questions"]) >= 1

    assert "conflicting_income_criteria" in by_id["ifticmwstc"]["flags"]
    assert "scheme_name_changed" in by_id["imspesy"]["flags"]


def test_verification_queue_cross_check_against_catalog():
    """Verify 5 active schemes cross-check cleanly against data/schemes.json."""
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
        assert row["review_status"] == "partially_verified"


def test_verify_schemes_cli_runs_cleanly():
    """Verify CLI exits with 0."""
    assert main(["--queue-path", "data/verification_queue.json", "--schemes-path", "data/schemes.json"]) == 0
