"""Review gates use explicit toy identities/labels only; never certify real cases."""

import copy
import hashlib
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from scripts import benchmark_review as br

ROOT = Path(__file__).resolve().parents[1]


def current():
    return tuple(
        json.loads((ROOT / path).read_text())
        for path in ("data/benchmarks/reviews_v2.json", "data/benchmarks/eligibility_v1.json", "data/schemes.json")
    )


def toy():
    raw, base, catalog = current()
    base = copy.deepcopy(base)
    base["cases"] = [base["cases"][0], base["cases"][4]]
    for case in base["cases"]:
        case["applicant_inputs"] = {"age": 65, "state": "Tamil Nadu"}
        case["additional_facts"] = {}
    selected = {c["case_id"] for c in base["cases"]}
    raw["cases"] = [c for c in raw["cases"] if c["case_id"] in selected]
    query = {
        "query_id": "toy-query",
        "citizen_family_id": "toy-family",
        "need": "Unit-test need only",
        "case_ids": [c["case_id"] for c in base["cases"]],
        "frozen_on": "2026-12-10",
    }
    raw["queries"] = [query]
    raw["base_sha256"] = br.fingerprint(base)
    for entry, case in zip(raw["cases"], base["cases"], strict=True):
        entry["case_sha256"] = br.fingerprint(case)
        entry["verification_status"] = "human_verified"
        entry["human_reviews"] = [
            {
                "reviewer_id": f"unit-test-only-{identity}",
                "reviewed_on": "2026-12-10",
                "source_checked_on": "2026-12-10",
                "source_urls": [case["source_url"]],
                "evidence": "Toy evidence",
                "confidence": "high",
                "eligibility": "eligible",
                "relevance": 2,
                "need_rationale": "Toy rationale",
                "support_audit": "Toy audit",
                "facts_supported": True,
                "blinded_to_predictions_and_draft_labels": True,
                "case_sha256": entry["case_sha256"],
                "query_sha256": br.fingerprint(query),
                "base_sha256": raw["base_sha256"],
                "catalog_sha256": raw["catalog_sha256"],
            }
            for identity in ("A", "B")
        ]
    return raw, base, catalog


def test_current_ledger_schema_and_no_promotion():
    raw, base, catalog = current()
    before = copy.deepcopy(raw)
    result = br.evaluate_reviewed(raw, base, catalog, {})
    assert result["verification_counts"] == {"ai_researched": 6, "pending_review": 2}
    assert result["independent_ranking_metrics"] is None
    assert raw == before
    assert all(not c["human_reviews"] for c in raw["cases"])
    assert (
        json.loads((ROOT / "data/benchmarks/reviews_v2.schema.json").read_text()) == br.ReviewLedger.model_json_schema()
    )


@pytest.mark.parametrize("change", ["status", "hash", "duplicate", "catalog", "holdout", "version"])
def test_fail_closed_revision_and_status_validation(change):
    raw, base, catalog = current()
    if change == "status":
        raw["cases"][0]["verification_status"] = "human_verified"
    elif change == "hash":
        base["cases"][0]["applicant_inputs"]["age"] = 99
    elif change == "duplicate":
        raw["cases"].append(raw["cases"][0])
    elif change == "catalog":
        catalog.pop()
    elif change == "version":
        raw["schema_version"] = "3.0"
    else:
        raw["role"] = "final_holdout"
    with pytest.raises((ValueError, ValidationError)):
        br.validate_ledger(raw, base, catalog)


@pytest.mark.parametrize("change", ["identity", "disagree", "future", "source", "unblinded", "boolean_grade"])
def test_invalid_human_attestations(change):
    raw, base, catalog = toy()
    reviews = raw["cases"][0]["human_reviews"]
    if change == "identity":
        reviews[1]["reviewer_id"] = reviews[0]["reviewer_id"]
    elif change == "disagree":
        reviews[1]["relevance"] = 1
    elif change == "future":
        reviews[0]["reviewed_on"] = "2999-01-01"
    elif change == "source":
        reviews[0]["source_urls"] = ["https://example.com"]
    elif change == "boolean_grade":
        reviews[0]["relevance"] = True
    else:
        reviews[0]["blinded_to_predictions_and_draft_labels"] = False
    with pytest.raises((ValueError, ValidationError)):
        br.validate_ledger(raw, base, catalog)


def test_metrics_only_after_complete_bound_reviews(monkeypatch):
    raw, base, catalog = toy()
    monkeypatch.setattr(br, "contamination_report", lambda *args: {"status": "no_detected_overlap"})
    ranking = {"toy-query": [c["scheme_id"] for c in base["cases"]]}
    result = br.evaluate_reviewed(raw, base, catalog, ranking, k=2)
    assert result["queries"]["toy-query"] == {"precision_at_k": 1.0, "ndcg_at_k": 1.0, "exclusions": []}
    raw["queries"][0]["need"] = "Changed after review"
    result = br.evaluate_reviewed(raw, base, catalog, ranking, k=2)
    assert result["queries"]["toy-query"]["precision_at_k"] is None


@pytest.mark.parametrize("change", ["pending", "unsupported", "low", "unknown", "missing_ranking", "contamination"])
def test_unreliable_queries_are_not_scored(monkeypatch, change):
    raw, base, catalog = toy()
    monkeypatch.setattr(
        br,
        "contamination_report",
        lambda *args: {"status": "possible_overlap" if change == "contamination" else "no_detected_overlap"},
    )
    ranking = {"toy-query": [c["scheme_id"] for c in base["cases"]]}
    if change == "pending":
        raw["cases"][0]["verification_status"] = "pending_review"
    elif change == "missing_ranking":
        ranking = {}
    elif change != "contamination":
        for review in raw["cases"][0]["human_reviews"]:
            if change == "unsupported":
                review["facts_supported"] = False
            elif change == "low":
                review["confidence"] = "low"
            else:
                review["eligibility"] = "unknown"
    result = br.evaluate_reviewed(raw, base, catalog, ranking)
    assert result["queries"]["toy-query"]["precision_at_k"] is None
    assert result["queries"]["toy-query"]["ndcg_at_k"] is None


def test_contamination_detects_training_overlap_and_missing_provenance(tmp_path):
    from dataclasses import asdict

    from app.models import UserProfile

    _, base, catalog = current()
    assert br.contamination_report(base, catalog, tmp_path)["status"] == "unknown"
    citizen = asdict(UserProfile(**base["cases"][0]["applicant_inputs"]))
    (tmp_path / "citizens.json").write_text(json.dumps([citizen]))
    (tmp_path / "splits.json").write_text(
        json.dumps(
            {
                "citizens": {"train": [br.fingerprint(citizen)]},
                "schemes": {"train": ["test-family"]},
                "scheme_families": {"nsap-ignoaps": "test-family"},
            }
        )
    )
    (tmp_path / "metadata.json").write_text(
        json.dumps(
            {
                "input_sha256": {
                    "data/schemes.json": hashlib.sha256((ROOT / "data/schemes.json").read_bytes()).hexdigest()
                }
            }
        )
    )
    result = br.contamination_report(base, catalog, tmp_path)
    assert result["status"] == "possible_overlap"
    case = result["cases"]["pension_age_boundary"]
    assert case["exact_profile_overlap"] and case["scheme_family_overlap"]
    assert case["partial_profile_matches"] == 1
