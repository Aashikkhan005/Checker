"""Unit tests for deterministic eligibility rule evaluation."""

import unittest

from app.models import Scheme, UserProfile
from app.services.eligibility import evaluate_all, evaluate_scheme


class TestEligibility(unittest.TestCase):
    """Test verification rules for age, income, category, and student status."""

    def setUp(self) -> None:
        self.scholarship = Scheme(
            name="Test Scholarship",
            scheme_type="Student Scholarship",
            min_age=18,
            max_age=25,
            max_income=250_000,
            category=["SC", "ST", "OBC"],
            student=True,
            documents=["Aadhar Card", "College ID"],
        )

        self.startup_scheme = Scheme(
            name="Startup India",
            scheme_type="Business",
            min_age=18,
            max_income=1_000_000,
            category=["ALL"],
            student=False,
            documents=["Business Plan"],
        )

    def test_eligible_student(self):
        user = UserProfile(age=20, income=200_000, student=True, category="OBC")
        result = evaluate_scheme(user, self.scholarship)
        self.assertTrue(result.is_eligible)
        self.assertEqual(len(result.reasons), 0)

    def test_income_exceeded(self):
        user = UserProfile(age=20, income=500_000, student=True, category="OBC")
        result = evaluate_scheme(user, self.scholarship)
        self.assertFalse(result.is_eligible)
        self.assertTrue(any("exceeds maximum threshold" in r for r in result.reasons))

    def test_category_disqualified(self):
        user = UserProfile(age=20, income=200_000, student=True, category="GENERAL")
        result = evaluate_scheme(user, self.scholarship)
        self.assertFalse(result.is_eligible)
        self.assertTrue(any("not eligible" in r for r in result.reasons))

    def test_age_too_young(self):
        user = UserProfile(age=16, income=100_000, student=True, category="SC")
        result = evaluate_scheme(user, self.scholarship)
        self.assertFalse(result.is_eligible)
        self.assertTrue(any("below minimum requirement" in r for r in result.reasons))

    def test_evaluate_all_partitioning(self):
        user = UserProfile(age=20, income=200_000, student=True, category="OBC")
        schemes = [self.scholarship, self.startup_scheme]
        eligible, not_eligible = evaluate_all(user, schemes)
        self.assertEqual(len(eligible), 1)
        self.assertEqual(eligible[0].scheme.name, "Test Scholarship")
        self.assertEqual(len(not_eligible), 1)
        self.assertEqual(not_eligible[0].scheme.name, "Startup India")


if __name__ == "__main__":
    unittest.main()

