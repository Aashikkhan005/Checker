"""Integration tests for HTTP routes and blueprint handling."""

import unittest

from app import create_app


class TestRoutes(unittest.TestCase):
    """Test web responses, health check, form submissions, and UI state."""

    def setUp(self) -> None:
        self.app = create_app()
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()

    def test_health_check(self):
        """Ensure /health returns 200 with JSON payload."""
        response = self.client.get("/health")
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertEqual(data.get("status"), "healthy")

    def test_get_index(self):
        """Ensure GET / returns 200 with search form and navigation tabs."""
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"AI Government Scheme Finder", response.data)
        self.assertIn(b"Freeform AI Search", response.data)
        self.assertIn(b"Structured Filter Form", response.data)

    def test_post_nlp_submission_returns_results(self):
        """Ensure POST / with NLP query renders qualified schemes."""
        response = self.client.post(
            "/",
            data={
                "form_type": "nlp",
                "details": "I am 22 years old student, income 2 lakh, OBC category",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Qualified Schemes", response.data)
        self.assertIn(b"Post Matric Scholarship for OBC Students", response.data)
        self.assertIn(b"Match Score:", response.data)

    def test_post_structured_form_submission(self):
        """Ensure POST / with structured form inputs evaluates and renders properly."""
        response = self.client.post(
            "/",
            data={
                "form_type": "structured",
                "age": "20",
                "income": "250000",
                "category": "SC",
                "student": "true",
                "gender": "ALL",
                "state": "ALL",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Qualified Schemes", response.data)
        self.assertIn(b"Post Matric Scholarship for SC Students", response.data)

    def test_empty_results_state(self):
        """Ensure empty state is displayed when candidate qualifies for zero schemes."""
        # Age 115 with 5 crore income qualifies for 0 schemes
        response = self.client.post(
            "/",
            data={
                "form_type": "structured",
                "age": "115",
                "income": "50000000",
                "category": "GENERAL",
                "student": "true",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"No Matching Schemes Found", response.data)


if __name__ == "__main__":
    unittest.main()
