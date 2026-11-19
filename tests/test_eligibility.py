"""Unit tests for every discrete eligibility rule and Pydantic schema validation."""

import pytest
from pydantic import ValidationError

from app.models import Scheme, UserProfile
from app.schemas import SchemeSchema
from app.services.eligibility import (
    AgeRule,
    CategoryRule,
    GenderRule,
    IncomeRule,
    StateRule,
    StudentRule,
    evaluate_scheme,
    load_schemes,
)


@pytest.fixture
def base_scheme() -> Scheme:
    return Scheme(
        name="Pragati Scholarship for Girls",
        scheme_type="Technical Scholarship",
        min_age=16,
        max_age=30,
        max_income=800_000,
        category=["ALL"],
        student=True,
        gender=["FEMALE"],
        state=["ALL"],
        documents=["College Admission Letter", "Income Certificate"],
        description="Scholarship for women studying technical diploma or degree courses.",
        official_url="https://www.aicte-india.org",
    )


# ---------------------------------------------------------------------------
# 1. AgeRule Unit Tests
# ---------------------------------------------------------------------------


def test_age_rule_within_range(base_scheme):
    rule = AgeRule()
    user = UserProfile(age=20, income=200_000, student=True)
    res = rule.evaluate(user, base_scheme)
    assert res.passed is True
    assert "satisfies age requirement" in res.message


def test_age_rule_below_minimum(base_scheme):
    rule = AgeRule()
    user = UserProfile(age=14, income=200_000, student=True)
    res = rule.evaluate(user, base_scheme)
    assert res.passed is False
    assert "below minimum requirement" in res.message


def test_age_rule_above_maximum(base_scheme):
    rule = AgeRule()
    user = UserProfile(age=35, income=200_000, student=True)
    res = rule.evaluate(user, base_scheme)
    assert res.passed is False
    assert "exceeds maximum limit" in res.message


def test_age_rule_no_upper_bound():
    rule = AgeRule()
    scheme = Scheme(name="Open Scheme", scheme_type="General", min_age=18, max_age=None)
    user = UserProfile(age=75, income=200_000, student=False)
    res = rule.evaluate(user, scheme)
    assert res.passed is True


def test_age_rule_missing_user_age(base_scheme):
    rule = AgeRule()
    user = UserProfile(age=None, income=200_000, student=True)
    res = rule.evaluate(user, base_scheme)
    assert res.passed is False
    assert "Age not provided" in res.message


# ---------------------------------------------------------------------------
# 2. IncomeRule Unit Tests
# ---------------------------------------------------------------------------


def test_income_rule_within_ceiling(base_scheme):
    rule = IncomeRule()
    user = UserProfile(age=20, income=500_000, student=True)
    res = rule.evaluate(user, base_scheme)
    assert res.passed is True
    assert "within ceiling" in res.message


def test_income_rule_exceeded(base_scheme):
    rule = IncomeRule()
    user = UserProfile(age=20, income=1_000_000, student=True)
    res = rule.evaluate(user, base_scheme)
    assert res.passed is False
    assert "exceeds maximum threshold" in res.message


def test_income_rule_missing_user_income(base_scheme):
    rule = IncomeRule()
    user = UserProfile(age=20, income=None, student=True)
    res = rule.evaluate(user, base_scheme)
    assert res.passed is False
    assert "Annual income not provided" in res.message


# ---------------------------------------------------------------------------
# 3. CategoryRule Unit Tests
# ---------------------------------------------------------------------------


def test_category_rule_all_allowed(base_scheme):
    rule = CategoryRule()
    user = UserProfile(age=20, income=200_000, student=True, category="GENERAL")
    res = rule.evaluate(user, base_scheme)
    assert res.passed is True
    assert "Open to all" in res.message


def test_category_rule_specific_match():
    rule = CategoryRule()
    scheme = Scheme(name="SC Scheme", scheme_type="Welfare", category=["SC"])
    user = UserProfile(age=20, income=200_000, student=True, category="SC")
    res = rule.evaluate(user, scheme)
    assert res.passed is True
    assert "qualifies for scheme reservation" in res.message


def test_category_rule_specific_mismatch():
    rule = CategoryRule()
    scheme = Scheme(name="SC Scheme", scheme_type="Welfare", category=["SC"])
    user = UserProfile(age=20, income=200_000, student=True, category="OBC")
    res = rule.evaluate(user, scheme)
    assert res.passed is False
    assert "is not eligible" in res.message


def test_category_rule_missing_user_category():
    rule = CategoryRule()
    scheme = Scheme(name="SC Scheme", scheme_type="Welfare", category=["SC"])
    user = UserProfile(age=20, income=200_000, student=True, category=None)
    res = rule.evaluate(user, scheme)
    assert res.passed is False
    assert "Category not specified" in res.message


# ---------------------------------------------------------------------------
# 4. StudentRule Unit Tests (Critical Fix Verification)
# ---------------------------------------------------------------------------


def test_student_rule_general_scheme_does_not_reject_students():
    """CRITICAL: Schemes with student=False should NOT reject enrolled students."""
    rule = StudentRule()
    general_scheme = Scheme(name="PM Kaushal Vikas", scheme_type="Skill", student=False)

    # Student applies for general scheme -> MUST PASS
    user_student = UserProfile(age=20, income=200_000, student=True)
    res_student = rule.evaluate(user_student, general_scheme)
    assert res_student.passed is True
    assert "student status not required" in res_student.message

    # Non-student applies for general scheme -> MUST PASS
    user_non_student = UserProfile(age=30, income=200_000, student=False)
    res_non_student = rule.evaluate(user_non_student, general_scheme)
    assert res_non_student.passed is True


def test_student_rule_student_mandated_scheme(base_scheme):
    rule = StudentRule()

    # Enrolled student -> passes
    user_student = UserProfile(age=20, income=200_000, student=True)
    res_pass = rule.evaluate(user_student, base_scheme)
    assert res_pass.passed is True

    # Non-student -> fails
    user_non_student = UserProfile(age=20, income=200_000, student=False)
    res_fail = rule.evaluate(user_non_student, base_scheme)
    assert res_fail.passed is False
    assert "strictly requires current student status" in res_fail.message

    # Undetected student status -> fails
    user_unknown = UserProfile(age=20, income=200_000, student=None)
    res_unknown = rule.evaluate(user_unknown, base_scheme)
    assert res_unknown.passed is False
    assert "Student status not specified" in res_unknown.message


# ---------------------------------------------------------------------------
# 5. GenderRule Unit Tests
# ---------------------------------------------------------------------------


def test_gender_rule_female_only(base_scheme):
    rule = GenderRule()

    user_female = UserProfile(age=20, income=200_000, student=True, gender="FEMALE")
    assert rule.evaluate(user_female, base_scheme).passed is True

    user_male = UserProfile(age=20, income=200_000, student=True, gender="MALE")
    res_male = rule.evaluate(user_male, base_scheme)
    assert res_male.passed is False
    assert "does not match scheme quota" in res_male.message

    user_no_gender = UserProfile(age=20, income=200_000, student=True, gender=None)
    res_none = rule.evaluate(user_no_gender, base_scheme)
    assert res_none.passed is False
    assert "Gender not specified" in res_none.message


def test_gender_rule_all_genders():
    rule = GenderRule()
    scheme = Scheme(name="Open Scheme", scheme_type="General", gender=["ALL"])
    user = UserProfile(age=20, income=200_000, student=True, gender="MALE")
    assert rule.evaluate(user, scheme).passed is True


# ---------------------------------------------------------------------------
# 6. StateRule Unit Tests
# ---------------------------------------------------------------------------


def test_state_rule_all_states(base_scheme):
    rule = StateRule()
    user = UserProfile(age=20, income=200_000, student=True, state="Maharashtra")
    assert rule.evaluate(user, base_scheme).passed is True


def test_state_rule_state_specific():
    rule = StateRule()
    scheme = Scheme(name="Delhi Scheme", scheme_type="State Welfare", state=["Delhi"])

    user_delhi = UserProfile(age=20, income=200_000, student=True, state="Delhi")
    assert rule.evaluate(user_delhi, scheme).passed is True

    user_other = UserProfile(age=20, income=200_000, student=True, state="Maharashtra")
    res_other = rule.evaluate(user_other, scheme)
    assert res_other.passed is False
    assert "outside scheme coverage area" in res_other.message

    user_none = UserProfile(age=20, income=200_000, student=True, state=None)
    res_none = rule.evaluate(user_none, scheme)
    assert res_none.passed is False
    assert "State not specified" in res_none.message


# ---------------------------------------------------------------------------
# 7. Integration & Result Structure Tests
# ---------------------------------------------------------------------------


def test_evaluate_scheme_returns_matched_and_failed_reasons(base_scheme):
    user = UserProfile(age=20, income=200_000, student=True, gender="FEMALE")
    result = evaluate_scheme(user, base_scheme)

    assert result.is_eligible is True
    assert len(result.failed_reasons) == 0
    assert len(result.matched_reasons) > 0
    assert any("satisfies age requirement" in m for m in result.matched_reasons)


def test_evaluate_scheme_failure_reasons(base_scheme):
    # Over income and male
    user = UserProfile(age=20, income=1_500_000, student=True, gender="MALE")
    result = evaluate_scheme(user, base_scheme)

    assert result.is_eligible is False
    assert len(result.failed_reasons) == 2
    assert any("exceeds maximum threshold" in f for f in result.failed_reasons)
    assert any("does not match scheme quota" in f for f in result.failed_reasons)
    # Matched reasons still record what passed (age, category, student, state)
    assert len(result.matched_reasons) > 0


# ---------------------------------------------------------------------------
# 8. Pydantic Schema Validation Tests
# ---------------------------------------------------------------------------


def test_pydantic_valid_scheme():
    payload = {
        "id": "pm-scholarship",
        "name": "PM Scholarship",
        "short_description": "Scholarship scheme for higher education in technical programs.",
        "benefits": "Tuition fee waiver and maintenance allowance.",
        "ministry": "Ministry of Education",
        "level": "central",
        "state": None,
        "type": "Scholarship",
        "min_age": 18,
        "max_age": 25,
        "max_income": 250000,
        "categories": ["SC", "ST"],
        "gender": None,
        "student_required": True,
        "documents": ["Aadhaar", "Marksheet"],
        "application_steps": ["Register online", "Upload documents"],
        "official_url": "https://scholarships.gov.in",
        "source_url": "https://www.education.gov.in",
        "last_verified": "2026-11-15",
        "status": "active",
    }
    validated = SchemeSchema.model_validate(payload)
    assert validated.name == "PM Scholarship"
    assert validated.min_age == 18
    assert validated.official_url == "https://scholarships.gov.in"
    assert validated.last_verified == "2026-11-15"


def test_pydantic_fails_missing_official_url():
    """Verify validation strictly fails if official_url is missing or empty."""
    payload = {
        "id": "scheme-test",
        "name": "Test Scheme",
        "short_description": "A valid scheme overview for testing.",
        "benefits": "Financial benefit",
        "ministry": "Ministry of Social Justice",
        "level": "central",
        "source_url": "https://example.gov.in",
        "last_verified": "2026-11-15",
    }
    with pytest.raises(ValidationError) as exc_info:
        SchemeSchema.model_validate(payload)
    assert "official_url" in str(exc_info.value)


def test_pydantic_fails_missing_last_verified_when_verified_is_true():
    """Verify validation strictly fails if verified=True but last_verified is missing, or invalid."""
    # Outdated Prompt 10 assumed last_verified was unconditionally mandatory;
    # in the production MyScheme dataset, last_verified is optional unless verified=True.
    payload = {
        "id": "scheme-test",
        "name": "Test Scheme",
        "official_url": "https://example.gov.in",
        "verified": True,
        "last_verified": None,
    }
    with pytest.raises(ValidationError) as exc_info:
        SchemeSchema.model_validate(payload)
    assert "verified=True requires last_verified" in str(exc_info.value)

    # Also test invalid date format when provided
    payload["last_verified"] = "not-a-date"
    with pytest.raises(ValidationError) as exc_info:
        SchemeSchema.model_validate(payload)
    assert "last_verified" in str(exc_info.value)


def test_pydantic_rejects_max_age_less_than_min_age():
    payload = {
        "id": "invalid-age",
        "name": "Invalid Age Scheme",
        "short_description": "A valid long description for testing boundaries.",
        "benefits": "Stipend",
        "ministry": "Ministry of Youth",
        "level": "central",
        "type": "General",
        "min_age": 30,
        "max_age": 20,  # Invalid: max_age < min_age
        "official_url": "https://example.gov.in",
        "source_url": "https://example.gov.in",
        "last_verified": "2026-11-15",
    }
    with pytest.raises(ValidationError):
        SchemeSchema.model_validate(payload)


def test_pydantic_rejects_negative_income():
    payload = {
        "id": "invalid-income",
        "name": "Invalid Income",
        "short_description": "A valid long description for testing boundaries.",
        "benefits": "Stipend",
        "ministry": "Ministry of Finance",
        "level": "central",
        "type": "General",
        "max_income": -500,
        "official_url": "https://example.gov.in",
        "source_url": "https://example.gov.in",
        "last_verified": "2026-11-15",
    }
    with pytest.raises(ValidationError):
        SchemeSchema.model_validate(payload)


def test_status_rule_active_and_closed():
    from app.services.eligibility import StatusRule

    rule = StatusRule()
    active_scheme = Scheme(name="Active", status="active")
    closed_scheme = Scheme(name="Closed", status="closed")
    user = UserProfile(age=25)

    assert rule.evaluate(user, active_scheme).passed is True
    closed_res = rule.evaluate(user, closed_scheme)
    assert closed_res.passed is False
    assert "closed" in closed_res.message.lower()


def test_null_rules_treatment_yields_unknown_and_possible_outcome():
    """Verify that null criteria act as UNKNOWN rather than unrestricted pass, yielding 'Possible'."""
    # Outdated Prompt 10 assumed null criteria meant 'no restriction'; in real data with
    # thousands of unparsed rules, null represents UNKNOWN, resulting in outcome tier 'Possible'.
    scheme_all_null = Scheme(
        id="all-null",
        name="Universal Scheme",
        min_age=None,
        max_age=None,
        max_income=None,
        categories=[],
        gender="all",
        student_required=None,
        level_or_state="Central",
        states=["All"],
        has_parsed_rule=False,
        needs_review=True,
        status="active",
    )
    user = UserProfile(age=65, income=5_000_000, category="GENERAL", student=False, gender="MALE", state="Goa")
    result = evaluate_scheme(user, scheme_all_null)
    assert result.status == "Possible"
    assert result.is_eligible is True
    assert len(result.failed_reasons) == 0
    assert len(result.unknown_reasons) > 0


def test_load_all_production_schemes():
    """Verify that real government schemes in data/schemes.json load and validate cleanly."""
    # Updated: Prompt 10 tested 3 placeholder templates; now validates 4,600+ real MyScheme records.
    schemes = load_schemes()
    assert len(schemes) >= 4000
    for scheme in schemes[:50]:
        assert len(scheme.id) > 0
        assert len(scheme.name) > 0
        assert scheme.official_url.startswith("https://") or scheme.official_url.startswith("http://")
        assert scheme.status in ("active", "closed")
        assert scheme.status in ("active", "closed")


# ---------------------------------------------------------------------------
# 9. Hardened Eligibility Rules: Profile Gate, Trivial Checks, 2-Rule Minimum, Blank Fields
# ---------------------------------------------------------------------------


def test_empty_profile_fails_gate():
    """Ensure empty or near-empty profile fails minimum profile gate."""
    from app.services.eligibility import has_minimum_profile

    # Completely empty profile (e.g. from query 'hi')
    user_empty = UserProfile(raw_text="hi")
    passed, missing = has_minimum_profile(user_empty)
    assert passed is False
    assert len(missing) == 4
    assert "age" in missing
    assert "category" in missing

    # Profile with only 1 known field (e.g. only state known)
    user_one = UserProfile(state="Tamil Nadu")
    passed_one, missing_one = has_minimum_profile(user_one)
    assert passed_one is False
    assert len(missing_one) == 3

    # Profile with 2 known fields (e.g. age + category) passes gate
    user_two = UserProfile(age=22, category="OBC")
    passed_two, _ = has_minimum_profile(user_two)
    assert passed_two is True


def test_trivial_checks_do_not_count_as_concrete():
    """Ensure active status, gender 'all', and states 'All' do not count as concrete matches."""
    universal_scheme = Scheme(
        id="universal-scheme",
        name="Universal Nationwide Scheme",
        status="active",
        gender="all",
        states=["All"],
        min_age=None,
        max_age=None,
        max_income=None,
        categories=["ALL"],
        for_individuals=True,
    )
    user = UserProfile(age=25, income=200_000, category="GENERAL", state="Maharashtra")
    result = evaluate_scheme(user, universal_scheme)

    # Trivial passes do not constitute concrete evidence
    assert result.concrete_matches == 0
    assert result.status == "Possible"
    assert result.is_eligible is True


def test_two_rule_minimum_for_likely_eligible():
    """Ensure at least 2 concrete matches are strictly required for 'Likely eligible'."""
    # Scheme with only 1 concrete constraint: age 18-30 (other fields unrestricted)
    one_rule_scheme = Scheme(
        id="one-rule-scheme",
        name="Age Restricted Only Scheme",
        min_age=18,
        max_age=30,
        max_income=None,
        gender="all",
        states=["All"],
        categories=["ALL"],
        for_individuals=True,
    )
    user = UserProfile(age=22, income=200_000, category="GENERAL", state="Maharashtra")
    res_one = evaluate_scheme(user, one_rule_scheme)
    assert res_one.concrete_matches == 1
    assert res_one.status == "Possible"

    # Scheme with 2 concrete constraints: age 18-30 AND income ceiling 300,000
    two_rule_scheme = Scheme(
        id="two-rule-scheme",
        name="Age and Income Constrained Scheme",
        min_age=18,
        max_age=30,
        max_income=300_000,
        gender="all",
        states=["All"],
        categories=["ALL"],
        for_individuals=True,
    )
    res_two = evaluate_scheme(user, two_rule_scheme)
    assert res_two.concrete_matches == 2
    assert res_two.status == "Likely eligible"


def test_blank_field_for_restricted_scheme_forces_possible():
    """Ensure applicant leaving a restricted field blank forces 'Possible' outcome."""
    # Scheme restricts category to SC/ST and has age range 18-25
    category_restricted_scheme = Scheme(
        id="sc-st-scheme",
        name="SC ST Welfare Scheme",
        min_age=18,
        max_age=25,
        categories=["SC", "ST"],
        gender="all",
        states=["All"],
        for_individuals=True,
    )

    # User satisfies age (20) but left category blank (None)
    user_no_category = UserProfile(age=20, income=100_000, category=None, state="Maharashtra")
    res_blank_cat = evaluate_scheme(user_no_category, category_restricted_scheme)
    assert res_blank_cat.status == "Possible"

    # User provides category "SC" -> now meets both constraints -> Likely eligible
    user_with_sc = UserProfile(age=20, income=100_000, category="SC", state="Maharashtra")
    res_sc = evaluate_scheme(user_with_sc, category_restricted_scheme)
    assert res_sc.status == "Likely eligible"

    # Scheme restricts income ceiling to 200,000 and age 18-30
    income_restricted_scheme = Scheme(
        id="income-scheme",
        name="Low Income Subsidy",
        min_age=18,
        max_age=30,
        max_income=200_000,
        gender="all",
        states=["All"],
        for_individuals=True,
    )
    user_no_income = UserProfile(age=22, income=None, category="OBC", state="Maharashtra")
    res_blank_inc = evaluate_scheme(user_no_income, income_restricted_scheme)
    assert res_blank_inc.status == "Possible"


def test_known_false_positive_schemes_not_likely_eligible():
    """Verify known false positives for profile (22y, student, 2L, OBC, TN) are not 'Likely eligible'."""
    schemes = load_schemes()
    user = UserProfile(age=22, income=200_000, student=True, category="OBC", state="Tamil Nadu")

    false_positive_keywords = [
        "vikaas",
        "nmdfc",
        "credit linked subsidy scheme for middle income group",
        "capacity building for service providers",
        "mitacs",
    ]

    for s in schemes:
        name_lower = s.name.lower()
        if any(kw in name_lower for kw in false_positive_keywords):
            result = evaluate_scheme(user, s)
            assert result.status != "Likely eligible", (
                f"Scheme '{s.name}' should NOT be 'Likely eligible' for profile, but got '{result.status}'"
            )
