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
    RuleEngine,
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
        "name": "PM Scholarship",
        "type": "Scholarship",
        "min_age": 18,
        "max_age": 25,
        "max_income": 250000,
        "category": ["SC", "ST"],
        "student": True,
        "gender": ["ALL"],
        "state": ["ALL"],
        "documents": ["Aadhaar"],
        "description": "Scholarship scheme for higher education.",
        "official_url": "https://scholarships.gov.in",
    }
    validated = SchemeSchema.model_validate(payload)
    assert validated.name == "PM Scholarship"
    assert validated.min_age == 18


def test_pydantic_rejects_max_age_less_than_min_age():
    payload = {
        "name": "Invalid Age Scheme",
        "type": "General",
        "min_age": 30,
        "max_age": 20,  # Invalid: max_age < min_age
        "description": "A valid long description for testing boundaries.",
        "official_url": "https://example.gov.in",
    }
    with pytest.raises(ValidationError):
        SchemeSchema.model_validate(payload)


def test_pydantic_rejects_negative_income():
    payload = {
        "name": "Invalid Income",
        "type": "General",
        "max_income": -500,
        "description": "A valid long description for testing boundaries.",
        "official_url": "https://example.gov.in",
    }
    with pytest.raises(ValidationError):
        SchemeSchema.model_validate(payload)


def test_load_all_production_schemes():
    """Verify that all 25 real government schemes in data/schemes.json validate cleanly."""
    schemes = load_schemes()
    assert len(schemes) >= 20
    for scheme in schemes:
        assert len(scheme.name) > 0
        assert scheme.min_age >= 0
        assert len(scheme.official_url) > 0
        assert len(scheme.description) > 0
