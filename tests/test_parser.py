"""Unit tests for natural language profile parsing."""

import unittest

from app.services.parser import (
    parse_age,
    parse_category,
    parse_income,
    parse_student_status,
    parse_user_input,
)


class TestParser(unittest.TestCase):
    """Test cases verifying regex robustness and edge-case handling."""

    def test_student_st_collision_bug_fixed(self):
        """CRITICAL: Ensure the word 'student' does not accidentally trigger the 'ST' category."""
        text_general = "I am a 22 year old student with income 2 lakh, general category"
        profile_gen = parse_user_input(text_general)
        self.assertTrue(profile_gen.student)
        self.assertEqual(profile_gen.category, "GENERAL")

        text_obc = "I am a student, income 3 lakh, OBC"
        profile_obc = parse_user_input(text_obc)
        self.assertTrue(profile_obc.student)
        self.assertEqual(profile_obc.category, "OBC")

        text_st = "I am a student from ST category"
        profile_st = parse_user_input(text_st)
        self.assertTrue(profile_st.student)
        self.assertEqual(profile_st.category, "ST")

    def test_age_parsing_variations(self):
        """Verify various phrasings of age are correctly extracted."""
        self.assertEqual(parse_age("I am 22 years old"), 22)
        self.assertEqual(parse_age("25 yrs, student"), 25)
        self.assertEqual(parse_age("age: 30, income 5 lakh"), 30)
        self.assertEqual(parse_age("i am 19"), 19)
        self.assertEqual(parse_age("random text with no age"), 0)

    def test_income_parsing_variations(self):
        """Verify integer, decimal, and suffix forms of income."""
        self.assertEqual(parse_income("income 2 lakh"), 200_000)
        self.assertEqual(parse_income("income 2.5 lakh"), 250_000)
        self.assertEqual(parse_income("earning 1.2 lacs"), 120_000)
        self.assertEqual(parse_income("salary 50k"), 50_000)
        self.assertEqual(parse_income("income 2,50,000"), 250_000)
        self.assertEqual(parse_income("300000"), 300_000)

    def test_student_negation(self):
        """Verify negative student status expressions are honored."""
        self.assertTrue(parse_student_status("I am a college student"))
        self.assertFalse(parse_student_status("I am employed and not a student"))
        self.assertFalse(parse_student_status("graduated and working professional"))


if __name__ == "__main__":
    unittest.main()
