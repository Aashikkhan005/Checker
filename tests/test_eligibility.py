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


# ---------------------------------------------------------------------------
# Required Fields Gate, Answered "No" Disqualifications, and State Filter Tests
# ---------------------------------------------------------------------------


def test_required_fields_gate_all_five_fields_required():
    """Verify check_required_fields gate requires age, income, category, gender, and state."""
    from app.services.eligibility import check_required_fields

    # Complete valid profile
    user_complete = UserProfile(
        age=22,
        income=200_000,
        category="OBC",
        community="BC",
        gender="FEMALE",
        state="Tamil Nadu",
    )
    is_complete, missing = check_required_fields(user_complete)
    assert is_complete is True
    assert len(missing) == 0

    # Missing age
    user_no_age = UserProfile(
        income=200_000,
        category="OBC",
        community="BC",
        gender="FEMALE",
        state="Tamil Nadu",
    )
    is_complete, missing = check_required_fields(user_no_age)
    assert is_complete is False
    assert "age" in missing

    # Missing income
    user_no_income = UserProfile(age=22, category="OBC", gender="FEMALE", state="Tamil Nadu")
    is_complete, missing = check_required_fields(user_no_income)
    assert is_complete is False
    assert "annual income" in missing

    # Missing category (for non-TN state)
    user_no_cat = UserProfile(age=22, income=200_000, gender="FEMALE", state="Maharashtra")
    is_complete, missing = check_required_fields(user_no_cat)
    assert is_complete is False
    assert "category" in missing

    # Missing community (for Tamil Nadu)
    user_tn_no_comm = UserProfile(age=22, income=200_000, gender="FEMALE", state="Tamil Nadu")
    is_complete, missing = check_required_fields(user_tn_no_comm)
    assert is_complete is False
    assert "Community (Tamil Nadu)" in missing

    # Missing gender
    user_no_gender = UserProfile(age=22, income=200_000, category="OBC", state="Tamil Nadu")
    is_complete, missing = check_required_fields(user_no_gender)
    assert is_complete is False
    assert "gender" in missing

    # Missing state
    user_no_state = UserProfile(age=22, income=200_000, category="OBC", gender="FEMALE")
    is_complete, missing = check_required_fields(user_no_state)
    assert is_complete is False
    assert "state" in missing


def test_answered_no_marks_restricted_schemes_not_eligible():
    """Verify that an answered 'No' (known value) causes a scheme requiring that group to be Not eligible."""
    base_user = UserProfile(
        age=25,
        income=200_000,
        category="GENERAL",
        gender="MALE",
        state="Maharashtra",
        student=False,
        disability=False,
        bpl=False,
        minority=False,
        widow=False,
        senior_citizen=False,
        farmer=False,
        rural=False,  # Urban
    )

    # 1. Scheme requiring disability: user answered No -> Not eligible
    disability_scheme = Scheme(
        id="dis-scheme",
        name="Divyangjan Support Scheme",
        disability_required=True,
        for_individuals=True,
    )
    res_dis = evaluate_scheme(base_user, disability_scheme)
    assert res_dis.status == "Not eligible"
    assert any("strictly requires disability certification" in f for f in res_dis.failed_reasons)

    # 2. Scheme requiring student status: user answered No -> Not eligible
    student_scheme = Scheme(
        id="stu-scheme",
        name="Higher Education Fellowship",
        student_required=True,
        for_individuals=True,
    )
    res_stu = evaluate_scheme(base_user, student_scheme)
    assert res_stu.status == "Not eligible"
    assert any("strictly requires current student status" in f for f in res_stu.failed_reasons)

    # 3. Scheme requiring BPL status: user answered No -> Not eligible
    bpl_scheme = Scheme(
        id="bpl-scheme",
        name="Antyodaya BPL Grain Scheme",
        bpl_required=True,
        for_individuals=True,
    )
    res_bpl = evaluate_scheme(base_user, bpl_scheme)
    assert res_bpl.status == "Not eligible"
    assert any("Below Poverty Line" in f for f in res_bpl.failed_reasons)

    # 4. Scheme requiring minority community: user answered No -> Not eligible
    minority_scheme = Scheme(
        id="min-scheme",
        name="NMDFC Educational Loan Scheme",
        categories=["MINORITY"],
        for_individuals=True,
    )
    res_min = evaluate_scheme(base_user, minority_scheme)
    assert res_min.status == "Not eligible"
    assert any("minority community membership" in f for f in res_min.failed_reasons)

    # 5. Scheme requiring widow status: user answered No -> Not eligible
    widow_scheme = Scheme(
        id="wid-scheme",
        name="Destitute Widow Pension",
        description="Assistance for destitute widows",
        for_individuals=True,
    )
    res_wid = evaluate_scheme(base_user, widow_scheme)
    assert res_wid.status == "Not eligible"
    assert any("widow or destitute" in f for f in res_wid.failed_reasons)

    # 6. Scheme requiring farmer status: user answered No -> Not eligible
    farmer_scheme = Scheme(
        id="far-scheme",
        name="PM Kisan Samman Nidhi",
        description="Income support for small farmers and cultivators",
        for_individuals=True,
    )
    res_far = evaluate_scheme(base_user, farmer_scheme)
    assert res_far.status == "Not eligible"
    assert any("farmer or agricultural worker" in f for f in res_far.failed_reasons)

    # 7. Scheme requiring rural residence: user answered No (urban) -> Not eligible
    rural_scheme = Scheme(
        id="rur-scheme",
        name="Rural Gramin Housing Scheme",
        residence="rural",
        for_individuals=True,
    )
    res_rur = evaluate_scheme(base_user, rural_scheme)
    assert res_rur.status == "Not eligible"
    assert any("rural residence" in f for f in res_rur.failed_reasons)


def test_state_filter_never_lists_schemes_from_other_states():
    """Verify that evaluate_all only retains nationwide ('All') and user's state schemes."""
    from app.services.eligibility import evaluate_all

    schemes = [
        Scheme(id="s-central", name="Central All Scheme", states=["All"], level_or_state="Central"),
        Scheme(id="s-tn", name="Tamil Nadu State Scheme", states=["Tamil Nadu"]),
        Scheme(id="s-delhi", name="Delhi State Scheme", states=["Delhi"]),
        Scheme(id="s-kerala", name="Kerala State Scheme", states=["Kerala"]),
    ]

    user_tn = UserProfile(
        age=22,
        income=200_000,
        category="OBC",
        gender="FEMALE",
        state="Tamil Nadu",
    )

    likely, possible, not_eligible = evaluate_all(user_tn, schemes)
    all_returned_ids = [r.scheme.id for r in (likely + possible + not_eligible)]

    assert "s-central" in all_returned_ids
    assert "s-tn" in all_returned_ids
    assert "s-delhi" not in all_returned_ids
    assert "s-kerala" not in all_returned_ids


def test_satisfied_criteria_contains_only_concrete_matches():
    """Verify that trivial checks (active status, gender 'all', states 'All') never appear in matched_reasons."""
    scheme = Scheme(
        id="general-test",
        name="Broad Program",
        status="active",
        gender="all",
        states=["All"],
        min_age=18,
        max_age=30,
        for_individuals=True,
    )
    user = UserProfile(
        age=22,
        income=200_000,
        category="GENERAL",
        gender="FEMALE",
        state="Maharashtra",
    )
    result = evaluate_scheme(user, scheme)

    # Satisfied criteria should ONLY contain concrete matches
    for reason in result.matched_reasons:
        assert "active" not in reason.lower()
        assert "all genders" not in reason.lower()
        assert "across all indian states" not in reason.lower()

    # The concrete match was the age constraint
    assert any("age" in r.lower() for r in result.matched_reasons)


# ---------------------------------------------------------------------------
# Tamil Nadu Community & Specific Income Rule Tests
# ---------------------------------------------------------------------------


def test_pmsp_mbc_user_with_income_3_lakh_not_rejected():
    """Verify that under PMSP text, an MBC student with income 3L is NOT rejected ('Not eligible'),

    whereas a BC student with income 3L IS rejected.
    """
    schemes = load_schemes()
    pmsp = next((s for s in schemes if s.id == "pmsp"), None)
    assert pmsp is not None, "pmsp scheme must exist in data/schemes.json"

    # MBC applicant with 3 Lakh income
    user_mbc = UserProfile(
        age=14,
        income=300_000,
        community="MBC/DNC",
        category="OBC",
        gender="MALE",
        state="Tamil Nadu",
        student=True,
    )
    res_mbc = evaluate_scheme(user_mbc, pmsp)
    assert res_mbc.status != "Not eligible"
    assert res_mbc.status == "Possible"
    assert any("Income limit applies to BC students only" in u for u in res_mbc.unknown_reasons)

    # BC applicant with 3 Lakh income (exceeds ₹1,00,000 BC ceiling)
    user_bc = UserProfile(
        age=14,
        income=300_000,
        community="BC",
        category="OBC",
        gender="MALE",
        state="Tamil Nadu",
        student=True,
    )
    res_bc = evaluate_scheme(user_bc, pmsp)
    assert res_bc.status == "Not eligible"
    assert any("exceeds maximum threshold" in f for f in res_bc.failed_reasons)


def test_curated_post_matric_scheme_income_rules():
    """Verify curated-tn-bc-post-matric applies 2.5L limit to BC, but MBC with 3L gets 'Possible'."""
    schemes = load_schemes()
    post_matric = next((s for s in schemes if s.id == "curated-tn-bc-post-matric"), None)
    assert post_matric is not None, "curated-tn-bc-post-matric must exist in data/schemes.json"

    # MBC applicant with 3 Lakh income -> Possible with note
    user_mbc = UserProfile(
        age=20,
        income=300_000,
        community="MBC/DNC",
        category="OBC",
        gender="FEMALE",
        state="Tamil Nadu",
        student=True,
    )
    res_mbc = evaluate_scheme(user_mbc, post_matric)
    assert res_mbc.status == "Possible"
    assert any("Income limit applies to BC students only" in u for u in res_mbc.unknown_reasons)

    # BC applicant with 3 Lakh income -> Not eligible (exceeds 2.50 lakh limit)
    user_bc = UserProfile(
        age=20,
        income=300_000,
        community="BC",
        category="OBC",
        gender="FEMALE",
        state="Tamil Nadu",
        student=True,
    )
    res_bc = evaluate_scheme(user_bc, post_matric)
    assert res_bc.status == "Not eligible"
    assert any("exceeds maximum threshold" in f for f in res_bc.failed_reasons)


def test_tn_community_matching_and_name_restriction():
    """Test concrete match for community match, 'Possible' when text mentions, and 'Not eligible' on name restriction."""
    # 1. Concrete match when user matches mentioned community
    scheme_mbc = Scheme(
        id="tn-mbc-hostel",
        name="Free Hostel Facility for MBC and DNC College Students",
        description="Hostel accommodation provided by BC, MBC and Minorities Welfare Department.",
        states=["Tamil Nadu"],
        student_required=True,
        for_individuals=True,
    )
    user_mbc = UserProfile(
        age=19,
        income=150_000,
        community="MBC/DNC",
        category="OBC",
        gender="FEMALE",
        state="Tamil Nadu",
        student=True,
    )
    res_mbc = evaluate_scheme(user_mbc, scheme_mbc)
    assert any("Tamil Nadu Community" in r or "matches scheme criteria" in r for r in res_mbc.matched_reasons)

    # 2. Scheme with name restricted to SC(A) Arunthathiyar: non-SC(A) applicant is 'Not eligible'
    scheme_sca = Scheme(
        id="tn-sca-incentive",
        name="Special Incentive Award for SC(A) Arunthathiyar Students",
        states=["Tamil Nadu"],
        for_individuals=True,
    )
    user_sc = UserProfile(
        age=19,
        income=150_000,
        community="SC",
        category="SC",
        gender="FEMALE",
        state="Tamil Nadu",
        student=True,
    )
    res_sc = evaluate_scheme(user_sc, scheme_sca)
    assert res_sc.status == "Not eligible"
    assert any("Scheme restricted to SC(A)" in f for f in res_sc.failed_reasons)

    # 3. Scheme mentions communities only in description/eligibility_text, but name is general:
    # Non-matching user gets 'Possible' with 'Mentions communities: <list>'
    scheme_gen_name = Scheme(
        id="tn-gen-scholarship",
        name="Higher Education Special Scholarship",
        description="Priority assistance for Backward Classes (BC) and Most Backward Classes (MBC).",
        states=["Tamil Nadu"],
        for_individuals=True,
    )
    res_gen = evaluate_scheme(user_sc, scheme_gen_name)
    assert res_gen.status == "Possible"
    assert any("Mentions communities:" in u for u in res_gen.unknown_reasons)


def test_tn_community_required_gate_when_state_is_tamil_nadu():
    """Verify that check_required_fields requires Community (Tamil Nadu) only when state is Tamil Nadu."""
    from app.services.eligibility import check_required_fields

    # Tamil Nadu with community -> passes
    user_tn_ok = UserProfile(
        age=22,
        income=200_000,
        category="OBC",
        community="MBC/DNC",
        gender="MALE",
        state="Tamil Nadu",
    )
    ok, missing = check_required_fields(user_tn_ok)
    assert ok is True
    assert missing == []

    # Tamil Nadu without community -> fails with Community (Tamil Nadu)
    user_tn_missing = UserProfile(
        age=22,
        income=200_000,
        category="OBC",
        community=None,
        gender="MALE",
        state="Tamil Nadu",
    )
    ok, missing = check_required_fields(user_tn_missing)
    assert ok is False
    assert "Community (Tamil Nadu)" in missing

    # Other state (e.g. Kerala) without community -> passes
    user_kerala = UserProfile(
        age=22,
        income=200_000,
        category="OBC",
        community=None,
        gender="MALE",
        state="Kerala",
    )
    ok, missing = check_required_fields(user_kerala)
    assert ok is True
    assert missing == []


def test_tn_community_derivation_to_central_category():
    """Verify that when state is Tamil Nadu, central category is derived from Community."""
    mappings = [
        ("OC", "GENERAL"),
        ("BC", "OBC"),
        ("BCM", "OBC"),
        ("MBC/DNC", "OBC"),
        ("SC", "SC"),
        ("SC(A) Arunthathiyar", "SC"),
        ("ST", "ST"),
    ]
    for comm, expected_cat in mappings:
        u = UserProfile(
            age=22,
            income=200_000,
            gender="FEMALE",
            state="Tamil Nadu",
            community=comm,
        )
        assert u.category == expected_cat, f"Community '{comm}' should derive category '{expected_cat}'"


def test_reject_contradictory_community_category_combinations():
    """Verify server-side validation rejects contradictory combinations with clear messages."""
    from app.services.eligibility import validate_community_category

    # Contradictory: EWS with reserved communities
    for res_comm in ["BC", "BCM", "MBC/DNC", "SC", "SC(A) Arunthathiyar", "ST"]:
        valid, err = validate_community_category(res_comm, "EWS", "Tamil Nadu")
        assert valid is False
        assert err is not None
        assert "EWS category cannot be combined with reserved community" in err

    # Contradictory: Mismatched communities
    valid, err = validate_community_category("OC", "OBC", "Tamil Nadu")
    assert valid is False
    assert err is not None
    assert "OC community belongs to General category" in err

    valid, err = validate_community_category("BC", "SC", "Tamil Nadu")
    assert valid is False
    assert err is not None
    assert "Community 'BC' maps to central category 'OBC'" in err

    # Valid combinations
    valid, err = validate_community_category("BC", "OBC", "Tamil Nadu")
    assert valid is True
    assert err is None

    valid, err = validate_community_category("OC", "GENERAL", "Tamil Nadu")
    assert valid is True
    assert err is None

    valid, err = validate_community_category("OC", "EWS", "Tamil Nadu")
    assert valid is True
    assert err is None


def test_non_tn_states_keep_category():
    """Verify other states retain their selected Category without forced derivation."""
    user = UserProfile(
        age=25,
        income=400_000,
        category="EWS",
        gender="MALE",
        state="Maharashtra",
    )
    assert user.category == "EWS"
    assert user.state == "Maharashtra"


# ---------------------------------------------------------------------------
# Education Level & Sanity Tests
# ---------------------------------------------------------------------------


def test_education_level_defaulting_by_age():
    """Verify education level defaults to age level when not provided ('no guess')."""
    # Age <= 15: School (up to 10th)
    u_school = UserProfile(age=14)
    assert u_school.education_level == "School (up to 10th)"

    # Age 16-17: Higher secondary (11th-12th)
    u_hs = UserProfile(age=17)
    assert u_hs.education_level == "Higher secondary (11th-12th)"

    # Age >= 18 and not student: Not studying
    u_working = UserProfile(age=25, student=False)
    assert u_working.education_level == "Not studying"

    # Age >= 18 and student: None (no guess between ITI, UG, PG, PhD)
    u_student = UserProfile(age=25, student=True)
    assert u_student.education_level is None


def test_age_education_level_sanity_check():
    """Verify sanity rule: age under 18 cannot be combined with Postgraduate or PhD."""
    from app.models import validate_age_education_level

    # Under 18 with PG or PhD -> rejected
    valid, msg = validate_age_education_level(17, "Postgraduate")
    assert valid is False
    assert "Age under 18 cannot be combined with Postgraduate or PhD" in (msg or "")

    valid, msg = validate_age_education_level(16, "PhD")
    assert valid is False
    assert "Age under 18 cannot be combined with Postgraduate or PhD" in (msg or "")

    # Under 18 with other levels -> allowed
    valid, msg = validate_age_education_level(17, "Higher secondary (11th-12th)")
    assert valid is True
    assert msg is None

    # 18 or older with PG or PhD -> allowed
    valid, msg = validate_age_education_level(23, "Postgraduate")
    assert valid is True
    assert msg is None


def test_dr_ambedkar_overseas_loan_17yo_not_likely_eligible():
    """Dr Ambedkar overseas loan scheme: 17yo at school level must NOT be 'Likely eligible'."""
    from app.services.eligibility import default_rule_engine

    schemes = load_schemes()
    ambedkar = next((s for s in schemes if s.id == "dacssiselosobcebc"), None)
    assert ambedkar is not None, "Dr Ambedkar overseas loan scheme dacssiselosobcebc must exist in catalog"

    # 17-year-old student at higher secondary school level
    u17 = UserProfile(
        age=17,
        income=200_000,
        category="OBC",
        community="BC",
        gender="MALE",
        state="Tamil Nadu",
        student=True,
        education_level="Higher secondary (11th-12th)",
    )

    res = default_rule_engine.evaluate(u17, ambedkar)
    # Must NOT be 'Likely eligible'; it must be 'Possible' due to mentions levels
    assert res.status == "Possible"
    assert any("Mentions levels:" in u for u in res.unknown_reasons)
    assert "Postgraduate" in str(res.unknown_reasons)


def test_dr_ambedkar_overseas_loan_23yo_postgraduate_likely_eligible():
    """Dr Ambedkar overseas loan scheme: 23yo postgraduate student IS 'Likely eligible'."""
    from app.services.eligibility import default_rule_engine

    schemes = load_schemes()
    ambedkar = next((s for s in schemes if s.id == "dacssiselosobcebc"), None)
    assert ambedkar is not None

    u23 = UserProfile(
        age=23,
        income=200_000,
        category="OBC",
        community="BC",
        gender="MALE",
        state="Tamil Nadu",
        student=True,
        education_level="Postgraduate",
    )

    res = default_rule_engine.evaluate(u23, ambedkar)
    assert res.status == "Likely eligible"
    assert any("Education level matches scheme criteria" in m for m in res.matched_reasons)


def test_post_matric_scheme_name_restriction_for_school_student():
    """Post-Matric explicit name restriction: School student is 'Not eligible'."""
    from app.services.eligibility import default_rule_engine

    schemes = load_schemes()
    pm_scheme = next((s for s in schemes if "Post-Matric" in s.name and "SC" in s.name), None)
    assert pm_scheme is not None

    u_school = UserProfile(
        age=14,
        income=100_000,
        category="SC",
        gender="MALE",
        state="Tamil Nadu",
        student=True,
        education_level="School (up to 10th)",
    )

    res = default_rule_engine.evaluate(u_school, pm_scheme)
    assert res.status == "Not eligible"
    assert any("Scheme is restricted to" in f for f in res.failed_reasons)


@pytest.mark.parametrize(
    ("field", "criteria", "expected_yes", "expected_no"),
    [
        ("student", {"student_required": True}, "Likely eligible", "Not eligible"),
        ("disability", {"disability_required": True}, "Likely eligible", "Not eligible"),
        ("bpl", {"bpl_required": True}, "Likely eligible", "Not eligible"),
        ("minority", {"description": "Minority assistance"}, "Likely eligible", "Not eligible"),
        ("widow", {"description": "Assistance for widows"}, "Likely eligible", "Not eligible"),
        ("senior_citizen", {"description": "Senior citizen assistance"}, "Likely eligible", "Not eligible"),
        ("farmer", {"description": "Assistance for farmers"}, "Likely eligible", "Not eligible"),
        ("rural", {"residence": "rural"}, "Likely eligible", "Not eligible"),
        ("rural", {"residence": "urban"}, "Not eligible", "Likely eligible"),
    ],
)
def test_unanswered_required_question_keeps_scheme_possible(field, criteria, expected_yes, expected_no):
    scheme = Scheme(name="Grant", states=["Kerala"], max_income=100_000, **criteria)
    profile = {"state": "Kerala", "income": 50_000}
    unanswered = evaluate_scheme(UserProfile(**profile), scheme)
    assert unanswered.status == "Possible"
    assert unanswered.concrete_matches == 2
    assert unanswered.failed_reasons == []
    assert any(
        "not specified" in reason and field.split("_")[0] in reason.lower() for reason in unanswered.unknown_reasons
    )
    assert evaluate_scheme(UserProfile(**profile, **{field: True}), scheme).status == expected_yes
    assert evaluate_scheme(UserProfile(**profile, **{field: False}), scheme).status == expected_no
    assert evaluate_scheme(UserProfile(state="Kerala", income=100_001), scheme).status == "Not eligible"


def test_missing_community_for_restricted_scheme():
    scheme = Scheme(name="Grant for BC students", states=["Tamil Nadu"], min_age=18)
    result = evaluate_scheme(UserProfile(state="Tamil Nadu", age=22), scheme)
    assert result.status == "Possible"
    assert "Tamil Nadu community not specified" in result.unknown_reasons


@pytest.mark.parametrize("age", [60, 65, 80])
def test_age_and_senior_checks_supply_one_fact(age):
    scheme = Scheme(name="Senior citizen grant", min_age=60)
    result = evaluate_scheme(UserProfile(age=age, senior_citizen=True), scheme)
    assert result.concrete_matches == 1
    assert len(result.matched_reasons) == 2
    assert result.status == "Possible"


def test_duplicate_rules_do_not_hide_failures_or_missing_answers():
    from app.services.eligibility import RuleEngine, SeniorCitizenRule

    engine = RuleEngine([AgeRule(), SeniorCitizenRule(), IncomeRule(), StudentRule()])
    scheme = Scheme(name="Senior grant", min_age=60, max_income=100_000, student_required=True)
    unknown = engine.evaluate(UserProfile(age=65, income=50_000), scheme)
    assert unknown.concrete_matches == 2
    assert unknown.status == "Possible"
    assert any("Student status not specified" in reason for reason in unknown.unknown_reasons)
    rejected = engine.evaluate(UserProfile(age=65, income=50_000, student=False), scheme)
    assert rejected.status == "Not eligible"
    assert rejected.failed_reasons
    accepted = engine.evaluate(UserProfile(age=65, income=50_000, student=True), scheme)
    assert accepted.status == "Likely eligible"
    assert accepted.concrete_matches == 3
    repeated = RuleEngine([AgeRule(), AgeRule()]).evaluate(UserProfile(age=65), scheme)
    assert repeated.concrete_matches == 1
    assert repeated.status == "Possible"


@pytest.mark.parametrize(
    ("profile", "criteria"),
    [
        ({"age": 14}, {"name": "School grant", "min_age": 10}),
        ({"age": 17}, {"name": "Higher secondary grant", "min_age": 16}),
        ({"category": "Minority"}, {"name": "Minority grant", "categories": ["Minority"]}),
        ({"community": "BC"}, {"name": "BC grant", "categories": ["OBC"]}),
    ],
)
def test_overlapping_profile_facts_do_not_promote_scheme(profile, criteria):
    result = evaluate_scheme(UserProfile(**profile), Scheme(**criteria))
    assert result.concrete_matches == 1
    assert result.status == "Possible"


def test_unrestricted_rules_add_no_evidence_with_known_answers():
    scheme = Scheme(name="General grant", categories=["ALL"], states=["All"], gender="all", student_required=False)
    user = UserProfile(age=65, student=True, senior_citizen=True, rural=False, category="GENERAL")
    result = evaluate_scheme(user, scheme)
    assert result.concrete_matches == 0
    assert result.matched_reasons == []
    assert result.status == "Possible"


@pytest.mark.parametrize(
    ("widow", "farmer", "student", "expected"),
    [
        (True, False, False, "Likely eligible"),
        (False, True, True, "Likely eligible"),
        (False, True, False, "Not eligible"),
        (False, None, True, "Possible"),
        (False, False, True, "Not eligible"),
    ],
)
def test_alternative_paths_keep_conjunctions(widow, farmer, student, expected):
    scheme = Scheme(name="Grant", min_age=18, eligibility_text="Applicant must be a widow or a farmer and a student.")
    result = evaluate_scheme(UserProfile(age=25, widow=widow, farmer=farmer, student=student), scheme)
    assert result.status == expected


def test_alternative_does_not_override_mandatory_requirements():
    user = UserProfile(age=25, widow=True, farmer=False, bpl=False, income=500_000)
    for criteria in (
        {"bpl_required": True},
        {"max_income": 100_000},
        {"eligibility_text": "Must be a widow or a farmer. Must be a farmer."},
    ):
        scheme = Scheme(name="Grant", min_age=18, **({"eligibility_text": "Must be a widow or a farmer."} | criteria))
        assert evaluate_scheme(user, scheme).status == "Not eligible"


def test_alternative_evidence_is_counted_once():
    scheme = Scheme(name="Grant", eligibility_text="Must be a widow or a farmer. Must be a widow or a student.")
    result = evaluate_scheme(UserProfile(widow=True), scheme)
    assert result.concrete_matches == 1
    assert result.status == "Possible"


def test_unrepresented_alternative_remains_unknown():
    scheme = Scheme(name="Grant", min_age=65, eligibility_text="Must be a non-pensioner ESM or his widow.")
    result = evaluate_scheme(UserProfile(age=70, widow=False), scheme)
    assert result.status == "Possible"
    assert result.failed_reasons == []


def test_retirement_alternative_does_not_override_income():
    scheme = Scheme(
        name="Senior citizen savings",
        min_age=60,
        max_income=100_000,
        eligibility_text="Retirees in the age bracket of 55-60 years who opted for VRS.",
    )
    assert evaluate_scheme(UserProfile(age=58, income=50_000), scheme).status == "Possible"
    assert evaluate_scheme(UserProfile(age=58, income=200_000), scheme).status == "Not eligible"


def test_phase_5_5b1_dmrnicmasii_and_tncmfp_not_likely_eligible_without_education():
    """Phase 5.5B.1: dmrnicmasii and tncmfp must be Possible (never Likely or Not eligible) when education is unverified."""
    schemes = load_schemes()
    dmr = next((s for s in schemes if s.id == "dmrnicmasii"), None)
    tncmfp = next((s for s in schemes if s.id == "tncmfp"), None)
    assert dmr is not None
    assert tncmfp is not None

    qa_profile = UserProfile(
        age=22,
        income=200_000,
        category="OBC",
        community="BC",
        gender="MALE",
        state="Tamil Nadu",
    )

    dmr_res = evaluate_scheme(qa_profile, dmr)
    assert dmr_res.status == "Possible"
    assert dmr_res.failed_reasons == []
    assert any("Mentions levels:" in u for u in dmr_res.unknown_reasons)

    # Even if male applicant provides Undergraduate, bride's education is unrepresented -> stays Possible
    qa_with_ug = UserProfile(
        age=22,
        income=200_000,
        category="OBC",
        community="BC",
        gender="MALE",
        state="Tamil Nadu",
        education_level="Undergraduate",
    )
    dmr_ug_res = evaluate_scheme(qa_with_ug, dmr)
    assert dmr_ug_res.status == "Possible"

    # tncmfp: missing education -> Possible; Undergraduate without verified first-class academic result -> still Possible!
    tncmfp_missing = evaluate_scheme(qa_profile, tncmfp)
    assert tncmfp_missing.status == "Possible"
    assert tncmfp_missing.failed_reasons == []
    assert any("Mentions levels:" in u for u in tncmfp_missing.unknown_reasons)

    tncmfp_ug = evaluate_scheme(qa_with_ug, tncmfp)
    assert tncmfp_ug.status == "Possible"
    assert tncmfp_ug.failed_reasons == []
    assert any("additional academic/class qualification" in u for u in tncmfp_ug.unknown_reasons)

    # Simple explicit qualification without first-class/merit qualifier matches Undergraduate,
    # while incidental "school" in description cannot satisfy mandatory Undergraduate requirement.
    simple_ug_scheme = Scheme(
        id="simple-ug",
        name="Graduate Skill Stipend",
        description="Supports youth after school who completed higher education.",
        min_age=18,
        max_income=300_000,
        states=["Tamil Nadu"],
        eligibility_text="Applicant must hold an Undergraduate degree.",
    )
    assert evaluate_scheme(qa_with_ug, simple_ug_scheme).status == "Likely eligible"
    school_user = UserProfile(
        age=22,
        income=200_000,
        category="OBC",
        community="BC",
        gender="MALE",
        state="Tamil Nadu",
        education_level="School (up to 10th)",
    )
    assert evaluate_scheme(school_user, simple_ug_scheme).status == "Possible"


def test_phase_5_5b1_age_inferred_education_does_not_satisfy_mandatory_prerequisite():
    """Age-inferred education must not satisfy an explicit mandatory qualification without user input."""
    scheme = Scheme(
        id="hs-mandatory",
        name="State Merit Support",
        min_age=16,
        max_income=300_000,
        states=["Tamil Nadu"],
        eligibility_text="Applicant must have passed 12th standard.",
    )
    inferred_user = UserProfile(age=17, income=200_000, state="Tamil Nadu")
    assert inferred_user.education_level == "Higher secondary (11th-12th)"
    assert inferred_user.education_level_inferred is True

    res_inferred = evaluate_scheme(inferred_user, scheme)
    assert res_inferred.status == "Possible"
    assert any("inferred from age" in u for u in res_inferred.unknown_reasons)

    # Copying/reconstructing via dataclasses.replace or copy.copy must preserve education_level_inferred
    import copy
    import dataclasses

    replaced_user = dataclasses.replace(inferred_user, income=150_000)
    copied_user = copy.copy(inferred_user)
    assert replaced_user.education_level_inferred is True
    assert copied_user.education_level_inferred is True
    assert evaluate_scheme(replaced_user, scheme).status == "Possible"
    assert evaluate_scheme(copied_user, scheme).status == "Possible"

    explicit_user = UserProfile(
        age=17,
        income=200_000,
        state="Tamil Nadu",
        education_level="Higher secondary (11th-12th)",
    )
    assert explicit_user.education_level_inferred is False
    res_explicit = evaluate_scheme(explicit_user, scheme)
    assert res_explicit.status == "Likely eligible"


def test_phase_5_5b1_control_and_incidental_education_mentions_remain_likely_eligible():
    """Control schemes and incidental education mentions must not be downgraded to Possible."""
    qa_profile = UserProfile(
        age=22,
        income=200_000,
        category="OBC",
        community="BC",
        gender="MALE",
        state="Tamil Nadu",
    )

    control_scheme = Scheme(
        id="control-no-edu",
        name="General Livelihood Grant",
        min_age=18,
        max_income=300_000,
        states=["Tamil Nadu"],
    )
    assert evaluate_scheme(qa_profile, control_scheme).status == "Likely eligible"

    incidental_scheme = Scheme(
        id="incidental-edu",
        name="Family Welfare Assistance",
        description="This scheme supports households with school-going children and promotes education.",
        min_age=18,
        max_income=300_000,
        states=["Tamil Nadu"],
        eligibility_text="Annual family income should not exceed Rs. 3,00,000.",
    )
    res_incidental = evaluate_scheme(qa_profile, incidental_scheme)
    assert res_incidental.status == "Likely eligible"

    negated_scheme = Scheme(
        id="negated-edu",
        name="Open Artisan Allowance",
        min_age=18,
        max_income=300_000,
        states=["Tamil Nadu"],
        eligibility_text="No minimum educational qualification is required; open to all.",
    )
    assert evaluate_scheme(qa_profile, negated_scheme).status == "Likely eligible"


def test_phase_5_5b1_percentage_qualifiers_and_degree_abbreviations():
    """Verify percentage thresholds (minimum 60%, at least 75%) and degree abbreviations (B.Tech., B.E., M.Tech.)."""
    ug_user = UserProfile(
        age=22,
        income=200_000,
        category="OBC",
        community="BC",
        gender="MALE",
        state="Tamil Nadu",
        education_level="Undergraduate",
    )
    hs_user = UserProfile(
        age=18,
        income=200_000,
        category="OBC",
        community="BC",
        gender="MALE",
        state="Tamil Nadu",
        education_level="Higher secondary (11th-12th)",
    )
    pg_user = UserProfile(
        age=24,
        income=200_000,
        category="OBC",
        community="BC",
        gender="MALE",
        state="Tamil Nadu",
        education_level="Postgraduate",
    )
    missing_edu_user = UserProfile(
        age=22,
        income=200_000,
        category="OBC",
        community="BC",
        gender="MALE",
        state="Tamil Nadu",
    )

    # 1. Percentage thresholds followed by whitespace, punctuation, or end-of-sentence stay Possible
    pct_min60 = Scheme(
        id="pct-min60",
        name="Merit Grant",
        min_age=18,
        max_income=300_000,
        states=["Tamil Nadu"],
        eligibility_text="Applicant must hold an Undergraduate degree with minimum 60%.",
    )
    res_min60 = evaluate_scheme(ug_user, pct_min60)
    assert res_min60.status == "Possible"
    assert any("additional academic/class qualification" in u for u in res_min60.unknown_reasons)

    pct_75 = Scheme(
        id="pct-at-least-75",
        name="Higher Secondary Merit Grant",
        min_age=17,
        max_income=300_000,
        states=["Tamil Nadu"],
        eligibility_text="Applicant must have passed 12th standard with at least 75% marks.",
    )
    res_75 = evaluate_scheme(hs_user, pct_75)
    assert res_75.status == "Possible"
    assert any("additional academic/class qualification" in u for u in res_75.unknown_reasons)

    # 2. Degree abbreviations with trailing periods must not split mandatory clauses
    for sid, text, matching_user in (
        ("btech-req", "Applicant must have a B.Tech. degree.", ug_user),
        ("be-req", "Applicant must have a B.E. degree.", ug_user),
        ("mtech-req", "Applicant must hold an M.Tech. qualification.", pg_user),
    ):
        sch = Scheme(
            id=sid,
            name=f"Scheme {sid}",
            min_age=18,
            max_income=300_000,
            states=["Tamil Nadu"],
            eligibility_text=text,
        )
        assert evaluate_scheme(missing_edu_user, sch).status == "Possible"
        assert evaluate_scheme(matching_user, sch).status == "Likely eligible"

    # 3. Normal multi-sentence text splits cleanly without leaking other-beneficiary flag from unrelated sentence
    multi_sentence = Scheme(
        id="multi-sentence-edu",
        name="Engineering Grant",
        min_age=18,
        max_income=300_000,
        states=["Tamil Nadu"],
        eligibility_text="Applicant must have a B.Tech. degree. The spouse must be a resident of Tamil Nadu.",
    )
    assert evaluate_scheme(ug_user, multi_sentence).status == "Likely eligible"
    assert evaluate_scheme(missing_edu_user, multi_sentence).status == "Possible"


def test_phase_5_5b2_unmodeled_marriage_and_occupation_preconditions():
    """Phase 5.5B.2: verify dmrnicmasii (marriage) and gnc (artisan) are Possible without downgrading unrelated schemes."""
    schemes = load_schemes()
    dmr = next((s for s in schemes if s.id == "dmrnicmasii"), None)
    gnc = next((s for s in schemes if s.id == "gnc"), None)
    assert dmr is not None
    assert gnc is not None

    qa_profile = UserProfile(
        age=22,
        income=200_000,
        category="OBC",
        community="BC",
        gender="MALE",
        state="Tamil Nadu",
    )

    # 1. dmrnicmasii remains Possible with specific marriage/couple confirmation reason + preserved education check
    dmr_res = evaluate_scheme(qa_profile, dmr)
    assert dmr_res.status == "Possible"
    assert dmr_res.failed_reasons == []
    assert any("inter-caste marriage" in u.lower() for u in dmr_res.unknown_reasons)
    assert any("Mentions levels:" in u for u in dmr_res.unknown_reasons)

    # 2. gnc becomes Possible with specific artisan occupation confirmation reason
    gnc_res = evaluate_scheme(qa_profile, gnc)
    assert gnc_res.status == "Possible"
    assert gnc_res.failed_reasons == []
    assert any("artisan occupation" in u.lower() for u in gnc_res.unknown_reasons)

    # 3. Supplying unrelated education does not satisfy marriage or artisan prerequisites
    qa_with_edu = UserProfile(
        age=22,
        income=200_000,
        category="OBC",
        community="BC",
        gender="MALE",
        state="Tamil Nadu",
        education_level="Undergraduate",
    )
    assert evaluate_scheme(qa_with_edu, dmr).status == "Possible"
    assert evaluate_scheme(qa_with_edu, gnc).status == "Possible"

    # 4. Failed independent conditions still produce Not eligible
    wrong_state = UserProfile(
        age=22,
        income=200_000,
        category="OBC",
        gender="MALE",
        state="Karnataka",
    )
    assert evaluate_scheme(wrong_state, dmr).status == "Not eligible"
    assert evaluate_scheme(wrong_state, gnc).status == "Not eligible"

    over_age_gnc = UserProfile(
        age=35,
        income=200_000,
        category="OBC",
        community="BC",
        gender="MALE",
        state="Tamil Nadu",
    )
    assert evaluate_scheme(over_age_gnc, gnc).status == "Not eligible"

    # 5 & 6. Ordinary schemes and incidental marriage/artisan mentions in description remain Likely eligible
    ordinary = Scheme(
        id="ordinary-tn",
        name="General Tamil Nadu Support",
        min_age=18,
        max_income=300_000,
        states=["Tamil Nadu"],
    )
    assert evaluate_scheme(qa_profile, ordinary).status == "Likely eligible"

    incidental = Scheme(
        id="incidental-marriage-artisan",
        name="Community Credit Support",
        description="Provides low-interest credit for family needs, marriage expenses, or artisan tool purchases.",
        min_age=18,
        max_income=300_000,
        states=["Tamil Nadu"],
    )
    assert evaluate_scheme(qa_profile, incidental).status == "Likely eligible"


def test_phase_5_5b3_actionable_vs_informational_unknown_reasons():
    """Phase 5.5B.3: separate actionable confirmation warnings from informational catalog notices without duplicates."""
    schemes = load_schemes()
    dmr = next((s for s in schemes if s.id == "dmrnicmasii"), None)
    gnc = next((s for s in schemes if s.id == "gnc"), None)
    tncmfp = next((s for s in schemes if s.id == "tncmfp"), None)
    assert dmr is not None and gnc is not None and tncmfp is not None

    qa_profile = UserProfile(
        age=22,
        income=200_000,
        category="OBC",
        community="BC",
        gender="MALE",
        state="Tamil Nadu",
    )

    for scheme, expected_substrings in (
        (dmr, ["inter-caste marriage", "Mentions levels:"]),
        (gnc, ["artisan occupation"]),
        (tncmfp, ["Mentions levels:"]),
    ):
        res = evaluate_scheme(qa_profile, scheme)
        assert res.status == "Possible"
        for sub in expected_substrings:
            assert any(sub.lower() in r.lower() for r in res.actionable_unknown_reasons)
        # Informational notices must stay out of actionable_unknown_reasons
        assert not any("No disability requirement" in r for r in res.actionable_unknown_reasons)
        assert any("No disability requirement" in r for r in res.informational_unknown_reasons)
        # No duplicates and no overlap between actionable and informational
        assert len(res.unknown_reasons) == len(set(res.unknown_reasons))
        assert len(res.actionable_unknown_reasons) == len(set(res.actionable_unknown_reasons))
        assert len(res.informational_unknown_reasons) == len(set(res.informational_unknown_reasons))
        assert set(res.actionable_unknown_reasons).isdisjoint(set(res.informational_unknown_reasons))
        assert set(res.unknown_reasons) == set(res.actionable_unknown_reasons) | set(res.informational_unknown_reasons)

    # Legacy unknown_reasons preserves rule-evaluation order (interleaved informational + actionable)
    dmr_res = evaluate_scheme(qa_profile, dmr)
    income_idx = dmr_res.unknown_reasons.index("Income ceiling not specified in scheme data (UNKNOWN)")
    edu_idx = next(i for i, u in enumerate(dmr_res.unknown_reasons) if "Mentions levels:" in u)
    marriage_idx = next(i for i, u in enumerate(dmr_res.unknown_reasons) if "inter-caste marriage" in u.lower())
    disability_idx = dmr_res.unknown_reasons.index("No disability requirement specified")
    assert income_idx < disability_idx < edu_idx < marriage_idx

    # Incidental education mention in description with explicit education_level must stay informational, not actionable
    incidental_with_ug = UserProfile(
        age=22,
        income=200_000,
        category="OBC",
        community="BC",
        gender="MALE",
        state="Tamil Nadu",
        education_level="Undergraduate",
    )
    incidental_scheme = Scheme(
        id="incidental-school-desc",
        name="Household Support",
        description="Supports families with school-going children.",
        min_age=18,
        max_income=300_000,
        states=["Tamil Nadu"],
    )
    inc_res = evaluate_scheme(incidental_with_ug, incidental_scheme)
    assert inc_res.actionable_unknown_reasons == []
    assert any("Mentions levels:" in u for u in inc_res.informational_unknown_reasons)

    # Ordinary Likely eligible scheme has 0 actionable reasons, keeping informational notices separate
    ordinary = Scheme(
        id="ordinary-tn",
        name="General Tamil Nadu Support",
        min_age=18,
        max_income=300_000,
        states=["Tamil Nadu"],
    )
    ord_res = evaluate_scheme(qa_profile, ordinary)
    assert ord_res.status == "Likely eligible"
    assert ord_res.actionable_unknown_reasons == []
    assert len(ord_res.informational_unknown_reasons) > 0
    assert ord_res.unknown_reasons == ord_res.informational_unknown_reasons
