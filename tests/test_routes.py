"""Integration tests for HTTP routes and blueprint handling."""

import unittest

from app import create_app


class TestRoutes(unittest.TestCase):
    """Test web responses, health check, and form submission."""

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
        """Ensure GET / returns 200 with search form."""
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"AI Government Scheme Finder", response.data)

    def test_post_submission_returns_results(self):
        """Ensure POST / with citizen query renders eligible schemes."""
        response = self.client.post(
            "/",
            data={"details": "I am 22 years old student, income 2 lakh, OBC category"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Eligible Schemes", response.data)
        # Verify matched OBC scholarship from real central schemes catalog
        self.assertIn(b"Post Matric Scholarship for OBC Students", response.data)


if __name__ == "__main__":
    unittest.main()
