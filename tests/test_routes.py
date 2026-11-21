"""Integration tests for HTTP routes, security hardening, and JSON REST API."""

import unittest
from unittest.mock import patch

from app import create_app


class TestRoutesAndHardening(unittest.TestCase):
    """Test web responses, security controls, error pages, and REST API."""

    def setUp(self) -> None:
        self.app = create_app()
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()

    def test_health_check(self):
        """Ensure /health returns 200 with diagnostics."""
        response = self.client.get("/health")
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertEqual(data.get("status"), "healthy")
        self.assertTrue(data.get("model_loaded"))
        self.assertGreaterEqual(data.get("schemes_catalog_count"), 4000)

    def test_health_check_catalog_failure_fallback(self):
        """Ensure /health gracefully reports 0 if schemes cannot be loaded."""
        with patch("app.routes.load_schemes", side_effect=Exception("Disk error")):
            response = self.client.get("/health")
            self.assertEqual(response.status_code, 200)
            data = response.get_json()
            self.assertEqual(data.get("schemes_catalog_count"), 0)

    def test_get_index(self):
        """Ensure GET / returns 200 with primary checker form, statutory snapshot footer, and no '2025' or 'verified'."""
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Government Scheme Finder", response.data)
        self.assertIn(b"Citizen Eligibility Form", response.data)
        # Snapshot footer verification
        self.assertIn(
            b"Data from myscheme.gov.in, snapshot July 2026. Please confirm on the official website.",
            response.data,
        )
        # Ensure neither "2025" nor "verified" appears in rendered user-facing HTML
        html_lower = response.data.lower()
        self.assertNotIn(b"2025", html_lower)
        self.assertNotIn(b"verified", html_lower)

    def test_404_not_found_html_page(self):
        """Ensure nonexistent route returns 404 with custom error page."""
        response = self.client.get("/non-existent-page-url")
        self.assertEqual(response.status_code, 404)
        self.assertIn(b"404", response.data)
        self.assertIn(b"Page Not Found", response.data)

    def test_404_not_found_json_api(self):
        """Ensure nonexistent API route returns 404 in JSON format."""
        response = self.client.get("/api/non-existent-endpoint")
        self.assertEqual(response.status_code, 404)
        data = response.get_json()
        self.assertEqual(data.get("error"), "Not Found")

    # -----------------------------------------------------------------------
    # Web Form Submissions (CSRF disabled for isolated route tests)
    # -----------------------------------------------------------------------

    def test_web_form_nlp_submission(self):
        """Ensure POST / with NLP query pre-fills all 5 required fields and evaluates schemes."""
        self.app.config["WTF_CSRF_ENABLED"] = False
        client = self.app.test_client()

        response = client.post(
            "/",
            data={
                "form_type": "nlp",
                "details": "I am a 22-year-old female student from Maharashtra, income 2 lakh, OBC category",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Likely Eligible", response.data)
        self.assertIn(b"Possible Schemes", response.data)
        self.assertIn(b"Ineligible Schemes", response.data)

    def test_web_form_structured_submission(self):
        """Ensure POST / with structured form fields evaluates and renders properly with new outcome tiers."""
        self.app.config["WTF_CSRF_ENABLED"] = False
        client = self.app.test_client()

        response = client.post(
            "/",
            data={
                "form_type": "structured",
                "age": "20",
                "income": "2,50,000",
                "category": "SC",
                "student": "yes",
                "gender": "FEMALE",
                "state": "Maharashtra",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Likely Eligible", response.data)
        self.assertIn(b"Possible Schemes", response.data)
        self.assertIn(b"Ineligible Schemes", response.data)

    def test_web_form_structured_with_missing_fields(self):
        """Ensure POST / with blank structured inputs blocks search and identifies missing fields."""
        self.app.config["WTF_CSRF_ENABLED"] = False
        client = self.app.test_client()

        response = client.post(
            "/",
            data={
                "form_type": "structured",
                "age": "",
                "income": "",
                "category": "",
                "gender": "",
                "state": "",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Incomplete Profile", response.data)
        self.assertIn(b"Search blocked", response.data)

    def test_web_form_structured_excessive_length_rejected(self):
        """Ensure excessively long category or state strings in web form return 400."""
        self.app.config["WTF_CSRF_ENABLED"] = False
        client = self.app.test_client()

        response = client.post(
            "/",
            data={
                "form_type": "structured",
                "age": "20",
                "income": "200000",
                "category": "A" * 60,  # Exceeds 50 chars
            },
        )
        self.assertEqual(response.status_code, 400)

    # -----------------------------------------------------------------------
    # JSON REST API (POST /api/recommend)
    # -----------------------------------------------------------------------

    def test_api_recommend_nlp_query(self):
        """Ensure POST /api/recommend with NLP query returns structured results."""
        response = self.client.post(
            "/api/recommend",
            json={"query": "I am a 22 years old student, income 2 lakh, OBC category"},
        )
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertEqual(data.get("status"), "success")
        self.assertEqual(data["citizen_profile"]["age"], 22)
        self.assertEqual(data["citizen_profile"]["category"], "OBC")
        self.assertGreater(data["total_eligible"], 0)
        self.assertGreater(data["likely_eligible_count"], 0)
        self.assertGreater(data["possible_count"], 0)
        self.assertIsInstance(data["likely_eligible"], list)
        self.assertIsInstance(data["possible"], list)
        self.assertIsInstance(data["eligible_schemes"], list)

    def test_api_recommend_structured_payload(self):
        """Ensure POST /api/recommend with structured parameters executes accurately."""
        payload = {
            "age": 20,
            "income": 250000,
            "category": "SC",
            "student": True,
            "gender": "FEMALE",
            "state": "Maharashtra",
        }
        response = self.client.post("/api/recommend", json=payload)
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertEqual(data.get("status"), "success")
        self.assertEqual(data["citizen_profile"]["gender"], "FEMALE")
        self.assertGreater(data["total_eligible"], 0)
        self.assertGreater(data["likely_eligible_count"], 0)
        self.assertGreater(data["possible_count"], 0)
        self.assertIsInstance(data["likely_eligible"], list)
        self.assertIsInstance(data["possible"], list)
        self.assertGreater(data["total_eligible"], 0)

    def test_api_recommend_structured_missing_fields(self):
        """Ensure POST /api/recommend with partial profile meeting gate populates missing_fields list."""
        # Updated: Gate requires >=2 of {age, income, category, state}. With category and state known,
        # missing age and annual income are correctly reported in response.
        payload = {
            "category": "OBC",
            "state": "Delhi",
            "gender": "FEMALE",
        }
        response = self.client.post("/api/recommend", json=payload)
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertIn("age", data["missing_fields"])
        self.assertIn("annual income", data["missing_fields"])

    def test_api_recommend_insufficient_profile_returns_422(self):
        """Ensure POST /api/recommend returns 422 when fewer than 2 of {age, income, category, state} are known."""
        # Only 1 field known (state)
        response = self.client.post("/api/recommend", json={"gender": "FEMALE", "state": "Delhi"})
        self.assertEqual(response.status_code, 422)
        data = response.get_json()
        self.assertEqual(data.get("error"), "Insufficient Profile")
        self.assertIn("missing_fields", data)
        self.assertIn("age", data["missing_fields"])
        self.assertIn("annual income", data["missing_fields"])

        # Completely empty profile / "hi" query
        response_hi = self.client.post("/api/recommend", json={"query": "hi"})
        self.assertEqual(response_hi.status_code, 422)
        data_hi = response_hi.get_json()
        self.assertEqual(data_hi.get("error"), "Insufficient Profile")
        self.assertIn("missing_fields", data_hi)

    def test_web_form_empty_profile_runs_no_matching(self):
        """Ensure query 'hi' on web interface runs no matching and displays profile gate message."""
        self.app.config["WTF_CSRF_ENABLED"] = False
        client = self.app.test_client()

        response = client.post(
            "/",
            data={
                "form_type": "nlp",
                "details": "hi",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Search is blocked", response.data)
        self.assertNotIn(b"Likely Eligible Schemes (", response.data)

    def test_api_recommend_validation_error_over_age(self):
        """Ensure invalid field values (age > 120) return 400 Bad Request with details."""
        response = self.client.post(
            "/api/recommend",
            json={"age": 150},
        )
        self.assertEqual(response.status_code, 400)
        data = response.get_json()
        self.assertEqual(data.get("error"), "Validation Error")
        self.assertIn("details", data)

    def test_api_recommend_validation_error_forbidden_field(self):
        """Ensure unexpected extra fields are rejected under strict schema contract."""
        response = self.client.post(
            "/api/recommend",
            json={"query": "test query", "unknown_extra_field": "hacker"},
        )
        self.assertEqual(response.status_code, 400)
        data = response.get_json()
        self.assertEqual(data.get("error"), "Validation Error")

    def test_api_recommend_non_json_content_type(self):
        """Ensure requests without application/json Content-Type are rejected with 400."""
        response = self.client.post(
            "/api/recommend",
            data="plain text body",
            content_type="text/plain",
        )
        self.assertEqual(response.status_code, 400)
        data = response.get_json()
        self.assertEqual(data.get("error"), "Bad Request")

    def test_api_recommend_malformed_json_body(self):
        """Ensure invalid/malformed JSON string triggers 400 Bad Request."""
        response = self.client.post(
            "/api/recommend",
            data="{ malformed json",
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 400)
        data = response.get_json()
        self.assertEqual(data.get("error"), "Bad Request")

    # -----------------------------------------------------------------------
    # Form CSRF Protection & Query Length Validation
    # -----------------------------------------------------------------------

    def test_form_submission_without_csrf_is_blocked(self):
        """Ensure web form submissions lacking valid CSRF token fail with 400."""
        response = self.client.post(
            "/",
            data={"details": "Hello without CSRF"},
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn(b"Security Verification Failed", response.data)

    def test_query_length_limit_exceeded(self):
        """Ensure freeform query exceeding 1000 characters is rejected."""
        self.app.config["WTF_CSRF_ENABLED"] = False
        client = self.app.test_client()

        oversized_query = "a " * 501  # 1002 characters
        response = client.post(
            "/",
            data={"form_type": "nlp", "details": oversized_query},
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn(b"Bad Request", response.data)

    def test_form_submission_contradictory_combination_rejected(self):
        """Ensure web form rejects contradictory demographic combinations (e.g. EWS with BC)."""
        self.app.config["WTF_CSRF_ENABLED"] = False
        client = self.app.test_client()

        response = client.post(
            "/",
            data={
                "form_type": "structured",
                "age": "22",
                "income": "200000",
                "state": "Tamil Nadu",
                "community": "BC",
                "category": "EWS",
                "gender": "FEMALE",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Contradictory selection: EWS category cannot be combined", response.data)

    def test_api_recommend_contradictory_combination_rejected(self):
        """Ensure POST /api/recommend returns 400 on contradictory demographic combinations."""
        response = self.client.post(
            "/api/recommend",
            json={
                "age": 22,
                "income": 200000,
                "state": "Tamil Nadu",
                "community": "BC",
                "category": "EWS",
                "gender": "FEMALE",
            },
        )
        self.assertEqual(response.status_code, 400)
        data = response.get_json()
        self.assertEqual(data.get("error"), "Contradictory Selection")
        self.assertIn("EWS category cannot be combined", data.get("message", ""))

    def test_form_submission_tamil_nadu_derives_category_from_community(self):
        """Ensure web form derives central category when state is Tamil Nadu without Category input."""
        self.app.config["WTF_CSRF_ENABLED"] = False
        client = self.app.test_client()

        response = client.post(
            "/",
            data={
                "form_type": "structured",
                "age": "22",
                "income": "200000",
                "state": "Tamil Nadu",
                "community": "MBC/DNC",
                "category": "",
                "gender": "FEMALE",
            },
        )
        self.assertEqual(response.status_code, 200)
        # Should evaluate with category OBC
        self.assertIn(b"Category: <strong>OBC</strong>", response.data)
        self.assertIn(b"Community (TN): <strong>MBC/DNC</strong>", response.data)


if __name__ == "__main__":
    unittest.main()
