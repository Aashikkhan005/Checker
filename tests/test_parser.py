"""Pytest suite for natural language entity extraction in services/parser.py.

Includes over 15 tricky real-world scenarios testing word boundaries, currency variations,
age formats, category isolation, state/gender detection, and missing-field reporting.
"""

import pytest

from app.services.parser import (
    parse_age,
    parse_category,
    parse_income,
    parse_user_input,
)

# ---------------------------------------------------------------------------
# Individual Component Unit Tests
# ---------------------------------------------------------------------------


def test_sc_does_not_match_inside_words():
    """Ensure 'sc' does not match inside 'scholarship', 'science', or 'scheme'."""
    assert parse_category("looking for a scholarship scheme in computer science") is None
    assert parse_category("scholarship applicant, open category") == "GENERAL"
    assert parse_category("I belong to SC category and need a scholarship") == "SC"


def test_st_does_not_match_inside_words():
    """Ensure 'st' does not match inside 'student', 'studying', 'state', or 'start'."""
    assert parse_category("student studying in state college for a startup") is None
    assert parse_category("college student from general quota") == "GENERAL"
    assert parse_category("I am a student from ST category") == "ST"


def test_bc_does_not_match_inside_words():
    """Ensure 'bc' does not match inside 'bcom', 'bca', 'because', 'btech', 'abc', or 'bcg'."""
    assert parse_category("bcom graduate looking for scholarship") is None
    assert parse_category("bca student studying engineering") is None
    assert parse_category("applying because I need financial assistance") is None
    assert parse_category("btech student from computer science") is None
    assert parse_category("abc corporation scholarship") is None
    assert parse_category("bcg matrix research") is None

    # Should match standalone BC
    assert parse_category("I belong to BC community") == "OBC"
    assert parse_category("BC category candidate") == "OBC"


def test_parse_tn_communities():
    """Verify Tamil Nadu specific community parsing and central mapping."""
    # MBC/DNC
    user1, _ = parse_user_input("22yo student from Tamil Nadu, MBC category, income 2 lakh")
    assert user1.community == "MBC/DNC"
    assert user1.category == "OBC"
    assert user1.state == "Tamil Nadu"

    # DNC
    user2, _ = parse_user_input("20 years old, DNC community, income 1.5 lakh, female, Tamil Nadu")
    assert user2.community == "MBC/DNC"
    assert user2.category == "OBC"

    # BCM
    user3, _ = parse_user_input("BCM candidate, 20yo, income 1.5L, student from Tamil Nadu")
    assert user3.community == "BCM"
    assert user3.category == "OBC"

    # SC(A) / Arunthathiyar
    user4, _ = parse_user_input("Arunthathiyar youth, SC(A), 23yo, Tamil Nadu, income 50000")
    assert user4.community == "SC(A) Arunthathiyar"
    assert user4.category == "SC"

    # OC
    user5, _ = parse_user_input("OC category applicant, 25 years old, income 4 lakh, Tamil Nadu")
    assert user5.community == "OC"
    assert user5.category == "GENERAL"


def test_income_representations():
    """Verify all required income formats parse to correct integer INR values."""
    assert parse_income("income 2 lakh") == 200_000
    assert parse_income("family income 2.5 lakh") == 250_000
    assert parse_income("200000 per year") == 200_000
    assert parse_income("Rs 2,00,000") == 200_000
    assert parse_income("₹ 2,00,000") == 200_000
    assert parse_income("salary 50k") == 50_000
    assert parse_income("income 3 LPA") == 300_000
    assert parse_income("earning 3.5 lpa") == 350_000
    assert parse_income("no income mentioned here") is None


def test_age_representations():
    """Verify varied phrasing and hyphenation for age."""
    assert parse_age("22 years") == 22
    assert parse_age("22 yrs") == 22
    assert parse_age("age 22") == 22
    assert parse_age("age: 22") == 22
    assert parse_age("22-year-old") == 22
    assert parse_age("22yo") == 22
    assert parse_age("i am 22") == 22
    assert parse_age("no age given") is None


# ---------------------------------------------------------------------------
# 17 Tricky Integrated Query Scenarios
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "query, expected_age, expected_income, expected_student, expected_category, expected_gender, expected_state, expected_missing",
    [
        # 1. Classic case with clean entities
        (
            "I am 22 years old student, income 2 lakh, OBC",
            22,
            200_000,
            True,
            "OBC",
            None,
            None,
            [],
        ),
        # 2. Scholarship word boundary check: 'scholarship' must NOT trigger SC
        (
            "Looking for PM scholarship for college student, age 20, income 2.5 lakh, General category",
            20,
            250_000,
            True,
            "GENERAL",
            None,
            None,
            [],
        ),
        # 3. 'student' + 'studying' must NOT trigger ST category
        (
            "I am a 21 yrs old student studying engineering, income 200000",
            21,
            200_000,
            True,
            None,
            None,
            None,
            ["category (General, OBC, SC, ST, EWS, Minority)"],
        ),
        # 4. Currency format with Rs and commas + daughter gender
        (
            "Looking for schemes for my daughter, 19yo college student, income Rs 2,00,000, OBC",
            19,
            200_000,
            True,
            "OBC",
            "FEMALE",
            None,
            [],
        ),
        # 5. LPA format + hyphenated age + state abbreviation (UP)
        (
            "22-year-old boy from UP earning 3 LPA, OBC category",
            22,
            300_000,
            None,
            "OBC",
            "MALE",
            "Uttar Pradesh",
            ["student status"],
        ),
        # 6. Negative student assertion ("not a student", "working professional") + 50k income
        (
            "I am 25 yrs old working professional, not a student, salary 50k, General category from Maharashtra",
            25,
            50_000,
            False,
            "GENERAL",
            None,
            "Maharashtra",
            [],
        ),
        # 7. Valid ST candidate with student status (verifying word boundary handles real ST)
        (
            "Age 22, studying in Delhi, ST category, family income 2.5 lakh",
            22,
            250_000,
            True,
            "ST",
            None,
            "Delhi",
            [],
        ),
        # 8. Decimal lacs with EWS category
        (
            "Student studying for civil services, 24 years old, EWS category, income 1.8 lacs",
            24,
            180_000,
            True,
            "EWS",
            None,
            None,
            [],
        ),
        # 9. Farmer negative student context with raw numbers and state
        (
            "Farmer from Punjab, age: 45, income 300000, not studying",
            45,
            300_000,
            False,
            None,
            None,
            "Punjab",
            ["category (General, OBC, SC, ST, EWS, Minority)"],
        ),
        # 10. Religious minority + girl + LPA
        (
            "Christian girl aged 21 years pursuing btech in Kerala, income 3.5 lpa",
            21,
            350_000,
            True,
            "Minority",
            "FEMALE",
            "Kerala",
            [],
        ),
        # 11. Undergraduate from Karnataka with missing category
        (
            "I am 20, college undergraduate from Karnataka with 200000 annual income",
            20,
            200_000,
            True,
            None,
            None,
            "Karnataka",
            ["category (General, OBC, SC, ST, EWS, Minority)"],
        ),
        # 12. Employed & graduated + real SC candidate
        (
            "23 year old male graduated and employed, earning 4.5 lakh, SC category",
            23,
            450_000,
            False,
            "SC",
            "MALE",
            None,
            [],
        ),
        # 13. Empty / completely uninformative query testing missing fields
        (
            "Hello sir please help me find government schemes",
            None,
            None,
            None,
            None,
            None,
            None,
            ["age", "annual income", "student status", "category (General, OBC, SC, ST, EWS, Minority)"],
        ),
        # 14. Science word boundary check: 'science' must NOT trigger SC
        (
            "Studying science in Tamil Nadu, female, income 50 thousand, OBC",
            None,
            50_000,
            True,
            "OBC",
            "FEMALE",
            "Tamil Nadu",
            ["age"],
        ),
        # 15. Rupee symbol with commas and open category
        (
            "Age-28, income ₹2,50,000, open category from Bihar, non-student",
            28,
            250_000,
            False,
            "GENERAL",
            None,
            "Bihar",
            [],
        ),
        # 16. State abbreviation (WB) + Muslim minority + k format
        (
            "I'm 19, student, 75k income, Muslim minority from WB",
            19,
            75_000,
            True,
            "Minority",
            None,
            "West Bengal",
            [],
        ),
        # 17. 'State government employee' must NOT trigger ST category from 'state'
        (
            "State government employee, aged 35, income 6 LPA, general quota",
            35,
            600_000,
            None,
            "GENERAL",
            None,
            None,
            ["student status"],
        ),
    ],
)
def test_tricky_user_queries(
    query,
    expected_age,
    expected_income,
    expected_student,
    expected_category,
    expected_gender,
    expected_state,
    expected_missing,
):
    profile, missing_fields = parse_user_input(query)

    assert profile.age == expected_age
    assert profile.income == expected_income
    assert profile.student == expected_student
    assert profile.category == expected_category
    assert profile.gender == expected_gender
    assert profile.state == expected_state
    assert missing_fields == expected_missing


def test_employment_does_not_answer_student_question():
    for description, expected in (
        ("I am 24 and employed", None),
        ("I am 24 and employed and studying", True),
        ("I am 24 and employed and not studying", False),
    ):
        profile, _ = parse_user_input(description)
        assert profile.student is expected
        if expected is None:
            assert profile.education_level is None
