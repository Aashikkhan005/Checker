"""Comprehensive regression tests for Step 4.8C extended eligibility rules and parser."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app import create_app
from app.models import Scheme, UserProfile
from app.schemas import RecommendationRequest
from app.services.eligibility import (
    AcademicCriteriaRule,
    LandholdingRule,
    ResidencyDurationRule,
    evaluate_scheme,
)
from app.services.parser import parse_user_input


def test_academic_explicit_and_vs_or_and_same_line_disability_preservation() -> None:
    """Distinguish explicit AND from OR, never assume interchangeability, and keep mandatory marks alongside disability."""
    rule = AcademicCriteriaRule()

    # 1. Explicit OR on same line
    scheme_or = Scheme(
        id="acad-or",
        name="Merit Scheme",
        official_url="https://www.myscheme.gov.in/schemes/acad-or",
        eligibility_text="- Minimum 60% marks or a CGPA of 6.0 on a scale of 10.",
    )
    assert rule.evaluate(UserProfile(academic_percentage=60.0), scheme_or).passed
    assert rule.evaluate(UserProfile(cgpa=6.0, cgpa_scale=10.0), scheme_or).passed
    assert rule.evaluate(UserProfile(academic_percentage=59.9, cgpa=5.9, cgpa_scale=10.0), scheme_or).failed
    res_missing = rule.evaluate(UserProfile(), scheme_or)
    assert res_missing.status == "unknown" and res_missing.missing_answer is True

    # 2. Explicit AND (separate lines or joined by 'and') - passing only percentage is NOT enough
    scheme_and = Scheme(
        id="acad-and",
        name="Strict Merit",
        official_url="https://www.myscheme.gov.in/schemes/acad-and",
        eligibility_text="- Minimum 60% marks.\n- Minimum CGPA of 7.0 out of 10.",
    )
    assert rule.evaluate(UserProfile(academic_percentage=80.0), scheme_and).status == "unknown"
    assert rule.evaluate(UserProfile(academic_percentage=80.0, cgpa=6.5, cgpa_scale=10.0), scheme_and).failed
    assert rule.evaluate(UserProfile(academic_percentage=80.0, cgpa=7.0, cgpa_scale=10.0), scheme_and).passed

    # 3. Disability/subsidy wording on same line must NOT discard mandatory academic marks
    scheme_same_line = Scheme(
        id="acad-dis-line",
        name="Scholarship with Subsidy Note",
        official_url="https://www.myscheme.gov.in/schemes/acad-dis-line",
        eligibility_text="- Applicant must have at least 60% marks (40% disability beneficiaries also eligible for fee subsidy).",
    )
    assert rule.evaluate(UserProfile(academic_percentage=55.0), scheme_same_line).failed
    assert rule.evaluate(UserProfile(academic_percentage=65.0), scheme_same_line).passed


def test_academic_false_positives_multi_stage_upper_bound_and_negation() -> None:
    """Reject non-academic % false positives and treat multi-stage/upper-bound/negation conservatively as unknown."""
    rule = AcademicCriteriaRule()

    # False-positive % without academic context (e.g. 50% subsidy or 40% disability)
    subsidy_pct = Scheme(
        id="sub-pct",
        name="Equipment Subsidy",
        official_url="https://www.myscheme.gov.in/schemes/sub-pct",
        eligibility_text="- Eligible for 50% subsidy on farm tools.\n- Minimum 40% disability required.",
    )
    assert rule.evaluate(UserProfile(), subsidy_pct).passed

    # Multi-stage academic criteria -> unknown (not oversimplified to one threshold)
    multi_stage = Scheme(
        id="multi-stage",
        name="Multi-Stage Merit",
        official_url="https://www.myscheme.gov.in/schemes/multi-stage",
        eligibility_text="- 60% marks in Class 10th and 60% marks in Class 12th.",
    )
    assert rule.evaluate(UserProfile(academic_percentage=75.0), multi_stage).status == "unknown"

    # Upper bound / negation -> unknown
    upper_bound = Scheme(
        id="upper-pct",
        name="Remedial Aid",
        official_url="https://www.myscheme.gov.in/schemes/upper-pct",
        eligibility_text="- Applicants scoring below 50% marks in qualifying exam.",
    )
    assert rule.evaluate(UserProfile(academic_percentage=45.0), upper_bound).status == "unknown"


def test_landholding_units_multiple_thresholds_and_unsupported_units() -> None:
    """Verify exact converted-unit boundaries, multi-threshold conflict safety, and unsupported unit rejection."""
    rule = LandholdingRule()
    scheme = Scheme(
        id="land-1",
        name="Small Farmer Scheme",
        official_url="https://www.myscheme.gov.in/schemes/land-1",
        eligibility_text="1. Must have agricultural land a minimum of 0.25 acres and a maximum of 5 acres.",
    )
    assert rule.evaluate(UserProfile(land_size=0.25, land_unit="acres"), scheme).passed
    # Exact conversion boundary: 2.02343 hectares * 2.47105 = 5.00000... acres
    assert rule.evaluate(UserProfile(land_size=2.0, land_unit="hectares"), scheme).passed
    assert rule.evaluate(UserProfile(land_size=2.03, land_unit="hectares"), scheme).failed
    assert rule.evaluate(UserProfile(land_size=0.24, land_unit="acres"), scheme).failed
    assert rule.evaluate(UserProfile(land_size=2.0, land_unit="bigha"), scheme).status == "unknown"
    assert rule.evaluate(UserProfile(), scheme).status == "unknown"

    # Multiple distinct thresholds on different lines must NOT silently overwrite each other
    multi_land = Scheme(
        id="land-multi",
        name="Category Land",
        official_url="https://www.myscheme.gov.in/schemes/land-multi",
        eligibility_text="- Up to 5 acres for SC/ST.\n- Up to 2 acres for General.",
    )
    assert rule.evaluate(UserProfile(land_size=3.0, land_unit="acres"), multi_land).status == "unknown"

    # Unsupported units in scheme text must return unknown, not silently pass
    bigha_scheme = Scheme(
        id="land-bigha",
        name="Bigha Scheme",
        official_url="https://www.myscheme.gov.in/schemes/land-bigha",
        eligibility_text="- Farmer must own less than 10 bigha of land.",
    )
    assert rule.evaluate(UserProfile(land_size=2.0, land_unit="acres"), bigha_scheme).status == "unknown"

    # Subsidy cap wording must NOT disqualify eligibility
    subsidy_cap_scheme = Scheme(
        id="land-cap",
        name="Subsidy Cap",
        official_url="https://www.myscheme.gov.in/schemes/land-cap",
        eligibility_text="- The maximum area for which subsidy is eligible is 1 hectare.",
    )
    assert rule.evaluate(UserProfile(land_size=5.0, land_unit="hectares"), subsidy_cap_scheme).passed


def test_residency_duration_exclusive_family_and_multiple_requirements() -> None:
    """Verify 'for more than', family-member residency distinction, and multiple residency rules."""
    rule = ResidencyDurationRule()

    # Exclusive "for more than 5 years" -> 5.0 fails, 5.1 passes
    more_than_scheme = Scheme(
        id="res-excl",
        name="Exclusive Residency",
        official_url="https://www.myscheme.gov.in/schemes/res-excl",
        eligibility_text="1. Applicant must be a resident of the state for more than 5 years.",
    )
    assert rule.evaluate(UserProfile(residency_years=5.0), more_than_scheme).failed
    assert rule.evaluate(UserProfile(residency_years=5.1), more_than_scheme).passed

    # Inclusive "for at least 5 years" -> 5.0 passes
    at_least_scheme = Scheme(
        id="res-incl",
        name="Inclusive Residency",
        official_url="https://www.myscheme.gov.in/schemes/res-incl",
        eligibility_text="1. Resident of Puducherry for at least 5 years.",
    )
    assert rule.evaluate(UserProfile(residency_years=5.0), at_least_scheme).passed
    assert rule.evaluate(UserProfile(residency_years=4.9), at_least_scheme).failed

    # Family-member residency -> unknown (never falsely disqualifies applicant)
    family_res_scheme = Scheme(
        id="res-family",
        name="Parents Residency",
        official_url="https://www.myscheme.gov.in/schemes/res-family",
        eligibility_text="1. Parents of the student must be residing in the state for at least 10 years.",
    )
    assert rule.evaluate(UserProfile(residency_years=2.0), family_res_scheme).status == "unknown"

    # Multiple distinct residency requirements -> unknown
    multi_res_scheme = Scheme(
        id="res-multi",
        name="Multi Residency",
        official_url="https://www.myscheme.gov.in/schemes/res-multi",
        eligibility_text="- Resident of state for at least 5 years.\n- Living in district for at least 2 years.",
    )
    assert rule.evaluate(UserProfile(residency_years=3.0), multi_res_scheme).status == "unknown"


def test_missing_mandatory_extended_criteria_prevents_likely_eligible() -> None:
    """Full evaluate_scheme returns Possible when mandatory criteria are missing, Likely eligible when met."""
    scheme = Scheme(
        id="merit-state",
        name="State Merit Scholarship",
        official_url="https://www.myscheme.gov.in/schemes/merit-state",
        min_age=18,
        max_age=25,
        max_income=300_000,
        states=["Maharashtra"],
        level_or_state="Maharashtra",
        eligibility_text="- Minimum 60% marks in Class 12.\n- Resident of Maharashtra for at least 5 years.",
    )
    incomplete_user = UserProfile(age=20, income=100_000, state="Maharashtra", category="GENERAL")
    assert evaluate_scheme(incomplete_user, scheme).status == "Possible"

    complete_user = UserProfile(
        age=20,
        income=100_000,
        state="Maharashtra",
        category="GENERAL",
        academic_percentage=72.0,
        residency_years=6,
    )
    assert evaluate_scheme(complete_user, scheme).status == "Likely eligible"


def test_parser_finite_validation_and_api_consistency() -> None:
    """Verify finite numeric validation, 'for more than' residency parsing, and API/NLP parity."""
    profile, _ = parse_user_input(
        "20 year old student in Maharashtra, income 1.5 lakh, 78.5% marks, 8.2/10 CGPA, "
        "2.5 acres land, resident for more than 6 years"
    )
    assert profile.academic_percentage == 78.5
    assert profile.cgpa == 8.2
    assert profile.cgpa_scale == 10.0
    assert profile.land_size == 2.5
    assert profile.land_unit == "acres"
    assert profile.residency_years == 6.0

    # Non-finite floats rejected by RecommendationRequest and sanitized by UserProfile
    with pytest.raises(ValidationError):
        RecommendationRequest(age=20, income=100_000, academic_percentage=float("nan"))
    with pytest.raises(ValidationError):
        RecommendationRequest(age=20, income=100_000, land_size=float("inf"), land_unit="acres")

    sanitized_profile = UserProfile(academic_percentage=float("nan"), residency_years=float("inf"))
    assert sanitized_profile.academic_percentage is None
    assert sanitized_profile.residency_years is None

    # Backward-compatible API call
    app = create_app()
    app.config["TESTING"] = True
    client = app.test_client()
    resp = client.post(
        "/api/recommend",
        json={"age": 22, "income": 200_000, "category": "OBC", "state": "Tamil Nadu", "student": True},
    )
    assert resp.status_code == 200
    assert resp.get_json()["status"] == "success"


def test_targeted_regression_fixes_land_negation_cgpa_exclusive_multiliners_and_optional_clauses() -> None:
    """Verify fixes for 'not more than' landholding, 'CGPA more than' operator, multiline OR/ambiguous, and optional clauses."""
    acad_rule = AcademicCriteriaRule()
    land_rule = LandholdingRule()

    # 1. "not more than 2 acres" must NOT match lower bound "more than 2 acres"
    not_more_land = Scheme(
        id="land-not-more",
        name="Smallholder Grant",
        official_url="https://www.myscheme.gov.in/schemes/land-not-more",
        eligibility_text="1. Applicant must own not more than 2 acres of land.",
    )
    assert land_rule.evaluate(UserProfile(land_size=1.5, land_unit="acres"), not_more_land).passed
    assert land_rule.evaluate(UserProfile(land_size=2.0, land_unit="acres"), not_more_land).passed
    assert land_rule.evaluate(UserProfile(land_size=2.01, land_unit="acres"), not_more_land).failed

    # 2. Exclusive CGPA operator in second regex branch ("CGPA more than 7 out of 10")
    cgpa_excl = Scheme(
        id="cgpa-more-than",
        name="Exclusive CGPA",
        official_url="https://www.myscheme.gov.in/schemes/cgpa-more-than",
        eligibility_text="1. Must have CGPA more than 7 out of 10.",
    )
    assert acad_rule.evaluate(UserProfile(cgpa=7.0, cgpa_scale=10.0), cgpa_excl).failed
    assert acad_rule.evaluate(UserProfile(cgpa=7.01, cgpa_scale=10.0), cgpa_excl).passed

    # 3. Multiline OR alternative vs ambiguous comma-joined relationship
    multiline_or = Scheme(
        id="acad-multi-or",
        name="Multiline OR",
        official_url="https://www.myscheme.gov.in/schemes/acad-multi-or",
        eligibility_text="- Minimum 60% marks.\n- Or CGPA of 6.0 out of 10.",
    )
    assert acad_rule.evaluate(UserProfile(academic_percentage=62.0), multiline_or).passed
    assert acad_rule.evaluate(UserProfile(cgpa=6.2, cgpa_scale=10.0), multiline_or).passed
    assert acad_rule.evaluate(UserProfile(academic_percentage=55.0, cgpa=5.5, cgpa_scale=10.0), multiline_or).failed

    ambiguous_rel = Scheme(
        id="acad-ambig-rel",
        name="Ambiguous Relationship",
        official_url="https://www.myscheme.gov.in/schemes/acad-ambig-rel",
        eligibility_text="60% marks, CGPA 6.0 out of 10.",
    )
    assert acad_rule.evaluate(UserProfile(academic_percentage=70.0), ambiguous_rel).status == "unknown"

    # 4. Optional / benefit wording must not suppress unrelated mandatory criteria on same line
    acad_with_opt = Scheme(
        id="acad-opt-note",
        name="Mandatory Marks with Optional Note",
        official_url="https://www.myscheme.gov.in/schemes/acad-opt-note",
        eligibility_text="Applicant must have at least 60% marks (research experience optional).",
    )
    assert acad_rule.evaluate(UserProfile(academic_percentage=55.0), acad_with_opt).failed
    assert acad_rule.evaluate(UserProfile(academic_percentage=65.0), acad_with_opt).passed

    land_with_benefit = Scheme(
        id="land-ben-note",
        name="Mandatory Land with Benefit Note",
        official_url="https://www.myscheme.gov.in/schemes/land-ben-note",
        eligibility_text="Farmer must own at least 1 acre (maximum grant up to 1 hectare optional).",
    )
    assert land_rule.evaluate(UserProfile(land_size=0.5, land_unit="acres"), land_with_benefit).failed
    assert land_rule.evaluate(UserProfile(land_size=1.0, land_unit="acres"), land_with_benefit).passed
