"""Validate source fixtures and compatibility; never derive gold labels from the engine."""

import json
from dataclasses import fields
from datetime import date
from pathlib import Path
from urllib.parse import urlparse

import pytest

ROOT = Path(__file__).resolve().parents[1]
BENCHMARK = json.loads((ROOT / "data/benchmarks/eligibility_v1.json").read_text())
CASES = {case["case_id"]: case for case in BENCHMARK["cases"]}


def test_structure_and_catalog_identity():
    assert 5 <= len(CASES) <= 10
    assert len(CASES) == len(BENCHMARK["cases"])
    assert len({c["citizen_id"] for c in CASES.values()}) == len(CASES)
    catalog = json.loads((ROOT / "data/schemes.json").read_text())
    if isinstance(catalog, dict):
        catalog = catalog["schemes"]
    assert {c["scheme_id"] for c in CASES.values()} <= {s["id"] for s in catalog}
    assert {c["expected_outcome"] for c in CASES.values()} == {"eligible", "ineligible", "unknown"}
    assert BENCHMARK["label_origin"].startswith("Fictional profiles manually specified")


@pytest.mark.parametrize("case", BENCHMARK["cases"], ids=CASES)
def test_case_evidence_and_review(case):
    source = BENCHMARK["sources"][case["source_id"]]
    url = urlparse(case["source_url"])
    assert url.scheme == "https"
    assert url.hostname in {"helphub.ladakh.gov.in", "www.indiapost.gov.in"}
    assert case["source_url"] == source["url"]
    for field in ("publisher", "locator", "evidence", "effective_snapshot"):
        assert source[field].strip()
    assert date.fromisoformat(source["accessed_on"])
    assert date.fromisoformat(case["reviewed_on"])
    assert case["evidence"].strip() and case["reviewer"].strip()
    assert case["review_status"] in {"reviewed", "pending_review"}
    assert isinstance(case["applicant_inputs"], dict)
    assert isinstance(case["additional_facts"], dict)
    if case["review_status"] == "pending_review":
        assert case["pending_reason"]
    else:
        assert case["expected_outcome"] != "unknown"
        assert case["pending_reason"] is None


def test_only_reviewed_known_labels_are_scored():
    scored = BENCHMARK["scored_case_ids"]
    assert len(scored) == len(set(scored)) == 6
    assert set(scored) == {
        key
        for key, case in CASES.items()
        if case["review_status"] == "reviewed" and case["expected_outcome"] != "unknown"
    }
    assert {key for key in CASES if key not in scored} == {"pension_bpl_unknown", "savings_retirement_unknown"}


def test_pension_labels_match_source_conditions():
    # Independently transcribed official age/BPL conjunction, not the engine.
    expected = {
        "pension_age_boundary": (60, True, "eligible"),
        "pension_under_age": (59, True, "ineligible"),
        "pension_not_bpl": (70, False, "ineligible"),
        "pension_bpl_unknown": (70, None, "unknown"),
    }
    for key, (age, bpl, outcome) in expected.items():
        case = CASES[key]
        assert case["source_id"] == "ladakh_ignoaps"
        assert case["applicant_inputs"]["age"] == age
        assert case["applicant_inputs"]["bpl"] is bpl
        assert case["expected_outcome"] == outcome


def test_alternative_path_keeps_mandatory_exclusion():
    senior = CASES["savings_senior"]
    alternative = CASES["savings_retired_civilian"]
    excluded = CASES["savings_alternative_nri"]
    unknown = CASES["savings_retirement_unknown"]
    assert senior["applicant_inputs"]["age"] == 65
    assert senior["additional_facts"]["retired_civilian"] is False
    assert senior["expected_outcome"] == "eligible"
    assert alternative["applicant_inputs"]["age"] == 58
    assert alternative["additional_facts"]["retired_civilian"] is True
    assert alternative["additional_facts"]["days_since_benefits_received"] == 10
    assert alternative["expected_outcome"] == "eligible"
    assert excluded["additional_facts"] == dict(alternative["additional_facts"], non_resident_indian=True)
    assert excluded["expected_outcome"] == "ineligible"
    assert unknown["additional_facts"]["retired_civilian"] is None
    assert unknown["expected_outcome"] == "unknown"
    for case in (senior, alternative, excluded, unknown):
        assert case["source_id"] == "post_scss_2024"
        facts = case["additional_facts"]
        assert facts["deposit_inr"] <= facts["retirement_benefits_inr"]
        assert facts["deposit_inr"] % 1000 == 0
        assert facts["deposit_inr"] + facts["existing_scss_balance_inr"] <= 3000000
        assert facts["identity_documents_available"] is True


def test_benchmark_profile_and_scheme_interfaces():
    from app.models import Scheme, UserProfile
    from app.schemas import SchemeSchema
    from app.services.eligibility import evaluate_scheme, is_scheme_for_user_state

    profile_fields = {field.name for field in fields(UserProfile)}
    unsupported = {
        "nsap-ignoaps": {
            "citizenship",
            "resident_in",
            "photograph_aadhaar_bank_details_available",
            "bpl_ration_card_available",
        },
        "scss": {
            "citizenship",
            "non_resident_indian",
            "account_type",
            "deposit_inr",
            "existing_scss_balance_inr",
            "identity_documents_available",
            "retired_civilian",
            "retirement_benefits_inr",
            "days_since_benefits_received",
            "retirement_certificate_available",
        },
    }
    catalog = json.loads((ROOT / "data/schemes.json").read_text())
    schemes = {
        item["id"]: Scheme.from_dict(SchemeSchema.model_validate(item).model_dump())
        for item in catalog
        if item["id"] in unsupported
    }
    assert set(schemes) == set(unsupported)
    for case in CASES.values():
        inputs = case["applicant_inputs"]
        assert set(inputs) <= profile_fields
        assert set(case["additional_facts"]) == unsupported[case["scheme_id"]]
        assert not (set(case["additional_facts"]) & profile_fields)
        user = UserProfile(**inputs)
        for key, value in inputs.items():
            assert getattr(user, key) == value
        assert user.bpl is inputs.get("bpl")
        scheme = schemes[case["scheme_id"]]
        assert is_scheme_for_user_state(scheme, user.state)
        result = evaluate_scheme(user, scheme)
        # Check the real result contract, not equality with unsupported gold facts.
        assert result.status in {"Likely eligible", "Possible", "Not eligible"}
        assert result.is_eligible is (result.status != "Not eligible")
        assert result.scheme.id == case["scheme_id"]
