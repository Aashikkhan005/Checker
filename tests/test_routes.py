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
        """Report a healthy catalog and the scorer's model availability in both modes."""
        for model, expected_loaded in ((None, False), (object(), True)):
            with self.subTest(model_loaded=expected_loaded), patch("app.routes.default_scorer.model", model):
                response = self.client.get("/health")
                self.assertEqual(response.status_code, 200)
                data = response.get_json()
                self.assertEqual(data.get("status"), "healthy")
                self.assertIs(data["model_loaded"], expected_loaded)
                self.assertGreaterEqual(data.get("schemes_catalog_count"), 4000)
                self.assertEqual(data.get("snapshot_month"), "July 2026")

    def test_health_check_catalog_failure_fallback(self):
        """Ensure /health gracefully reports 0 and null snapshot_month if schemes cannot be loaded."""
        with patch("app.routes.load_schemes", side_effect=Exception("Disk error")):
            response = self.client.get("/health")
            self.assertEqual(response.status_code, 200)
            data = response.get_json()
            self.assertEqual(data.get("schemes_catalog_count"), 0)
            self.assertIsNone(data.get("snapshot_month"))

    def test_get_index(self):
        """Ensure GET / returns 200 with primary checker form, statutory snapshot footer, and no '2025' or 'verified'."""
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Government Scheme Finder", response.data)
        self.assertIn(b"Your details", response.data)
        self.assertNotIn(b"Citizen Eligibility Form", response.data)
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
        self.assertIn(b"schemes were excluded because a stated condition does not match", response.data)
        self.assertNotIn(b"Ineligible Schemes", response.data)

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
        self.assertIn(b"schemes were excluded because a stated condition does not match", response.data)
        self.assertNotIn(b"Ineligible Schemes", response.data)

    def test_unanswered_student_question_in_web_and_api(self):
        from app.models import Scheme

        self.app.config["WTF_CSRF_ENABLED"] = False
        scheme = Scheme(name="Study grant", min_age=18, max_income=200_000, student_required=True)
        profile = {"age": 22, "income": 100_000, "category": "GENERAL", "gender": "FEMALE", "state": "Kerala"}
        with patch("app.routes.load_schemes", return_value=[scheme]):
            for extra, tier, display in (
                ({}, "Possible", "Not specified"),
                ({"student": None}, "Possible", "Not specified"),
                ({"student": False}, "Not eligible", "No"),
                ({"student": True}, "Likely eligible", "Yes"),
            ):
                with self.subTest(extra=extra):
                    api = self.client.post("/api/recommend", json={**profile, **extra})
                    self.assertEqual(api.status_code, 200)
                    result = api.get_json()
                    self.assertIs(result["citizen_profile"]["student"], extra.get("student"))
                    self.assertEqual(result["possible_count"], int(tier == "Possible"))
                    self.assertEqual(result["likely_eligible_count"], int(tier == "Likely eligible"))
                    self.assertEqual(result["not_eligible_count"], int(tier == "Not eligible"))
                    if tier == "Possible":
                        self.assertIsNone(result["citizen_profile"]["education_level"])
                    answers = {"student": "" if display == "Not specified" else display} if extra else {}
                    web = self.client.post("/", data={**profile, **answers})
                    self.assertEqual(web.status_code, 200)
                    import re

                    html = web.get_data(as_text=True)
                    self.assertRegex(html, rf"<dt>Enrolled student</dt>\s*<dd>{re.escape(display)}</dd>")
                    if tier == "Not eligible":
                        self.assertIn("1 schemes were excluded", html)
                    else:
                        self.assertIn(f'data-outcome="{tier}"', html)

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
        self.assertIn(b"check those details", response.data)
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
        self.assertNotIn("likely_eligible", data)
        self.assertNotIn("possible", data)
        self.assertLessEqual(len(data["eligible_schemes"]), data["page_size"])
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
        self.assertNotIn("likely_eligible", data)
        self.assertNotIn("possible", data)
        self.assertLessEqual(len(data["eligible_schemes"]), data["page_size"])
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
        html_tn = response.get_data(as_text=True)
        self.assertRegex(html_tn, r"<dt>Category</dt>\s*<dd>OBC</dd>")
        self.assertRegex(html_tn, r"<dt>Community \(Tamil Nadu\)</dt>\s*<dd>MBC/DNC</dd>")

    def test_each_section_contains_only_own_schemes_and_heading_count_equals_card_count(self):
        """Ensure each outcome group has its own section containing only its own schemes.

        The number in each heading must equal the number of cards in that section.
        """
        import re
        from html.parser import HTMLParser

        class SectionInspector(HTMLParser):
            def __init__(self):
                super().__init__()
                self.sections = []
                self.current_section = None
                self.capture_h2 = False
                self.h2_text = ""

            def handle_starttag(self, tag, attrs):
                attr_dict = dict(attrs)
                if tag == "section":
                    sec_id = attr_dict.get("id")
                    if sec_id in ("likely-eligible-section", "possible-section", "not-eligible-section"):
                        self.current_section = {
                            "id": sec_id,
                            "heading": "",
                            "cards": [],
                        }
                        self.sections.append(self.current_section)
                elif tag == "h2" and self.current_section is not None and not self.current_section["heading"]:
                    self.capture_h2 = True
                    self.h2_text = ""
                elif tag == "article" and self.current_section is not None:
                    cls = attr_dict.get("class", "").split()
                    if "scheme-card" in cls:
                        outcome = attr_dict.get("data-outcome", "")
                        self.current_section["cards"].append(outcome)

            def handle_endtag(self, tag):
                if tag == "h2" and self.capture_h2:
                    self.capture_h2 = False
                    if self.current_section:
                        self.current_section["heading"] = self.h2_text.strip()
                elif tag == "section" and self.current_section:
                    self.current_section = None

            def handle_data(self, data):
                if self.capture_h2:
                    self.h2_text += data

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

        inspector = SectionInspector()
        inspector.feed(response.data.decode())

        self.assertGreaterEqual(len(inspector.sections), 2)
        section_ids = [sec["id"] for sec in inspector.sections]
        self.assertIn("likely-eligible-section", section_ids)
        self.assertIn("possible-section", section_ids)
        self.assertNotIn("not-eligible-section", section_ids)
        self.assertNotIn('data-outcome="Not eligible"', response.data.decode())

        for sec in inspector.sections:
            sec_id = sec["id"]
            heading = sec["heading"]
            cards = sec["cards"]

            # Extract count in heading, e.g. "(26)" or "(494)"
            m = re.search(r"\((\d+)\)", heading)
            self.assertIsNotNone(m, f"Heading '{heading}' must contain a parenthesized count")
            total_in_heading = int(m.group(1))

            # The cards rendered on the page must equal min(20, total_in_heading)
            expected_card_count = min(20, total_in_heading)
            self.assertEqual(
                len(cards),
                expected_card_count,
                f"Section {sec_id} has {len(cards)} cards but expected {expected_card_count} (heading: {heading})",
            )

            # Ensure every card in the section belongs strictly to that outcome group
            if sec_id == "likely-eligible-section":
                for outcome in cards:
                    self.assertEqual(outcome, "Likely eligible")
            elif sec_id == "possible-section":
                for outcome in cards:
                    self.assertEqual(outcome, "Possible")

    def test_relevance_label_and_removal_of_match_score(self):
        """Ensure Match Score and High Match Fit are removed, and Rules matched + Relevance label appear."""
        self.app.config["WTF_CSRF_ENABLED"] = False
        client = self.app.test_client()

        # Check HTML view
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
        html = response.data.decode()
        self.assertNotIn("Match Score:", html)
        self.assertNotIn("High Match Fit", html)
        self.assertIn("Rules matched:", html)
        self.assertIn("Relevance:", html)
        self.assertIn('title="a ranking aid, not a probability"', html)

        # Check API response
        api_res = self.client.post(
            "/api/recommend",
            json={
                "age": 20,
                "income": 250000,
                "category": "SC",
                "student": True,
                "gender": "FEMALE",
                "state": "Maharashtra",
            },
        )
        self.assertEqual(api_res.status_code, 200)
        api_data = api_res.get_json()
        self.assertGreater(len(api_data.get("eligible_schemes", [])), 0)
        for scheme_item in api_data["eligible_schemes"][:5]:
            self.assertIn("rules_matched", scheme_item)
            self.assertIn("relevance", scheme_item)
            self.assertIn(scheme_item["relevance"], ("Low", "Medium", "High"))
            self.assertNotIn("score", scheme_item)

    def test_pagination_page_count_page_2_and_out_of_range(self):
        """Ensure 20 results per page, page 2 slicing, out-of-range clamping, and form preservation."""
        self.app.config["WTF_CSRF_ENABLED"] = False
        client = self.app.test_client()

        # Submit initial search (page 1)
        res1 = client.post(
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
        self.assertEqual(res1.status_code, 200)
        html1 = res1.data.decode()
        self.assertIn("Showing 1-20 of", html1)

        # Request page 2 via POST with preserved form params
        res2 = client.post(
            "/",
            data={
                "page_possible": "2",
                "age": "20",
                "income": "250000",
                "category": "SC",
                "student": "yes",
                "gender": "FEMALE",
                "state": "Maharashtra",
                "form_type": "structured",
            },
        )
        self.assertEqual(res2.status_code, 200)
        html2 = res2.data.decode()
        self.assertIn("Showing 21-40 of", html2)
        # Form values preserved
        self.assertIn('value="20"', html2)
        self.assertIn('value="250000"', html2)

        # Request out-of-range high page (e.g. page 9999) - should clamp safely to last page
        res_high = client.post(
            "/",
            data={
                "page_possible": "9999",
                "age": "20",
                "income": "250000",
                "category": "SC",
                "student": "yes",
                "gender": "FEMALE",
                "state": "Maharashtra",
                "form_type": "structured",
            },
        )
        self.assertEqual(res_high.status_code, 200)
        self.assertIn("Possible Schemes", res_high.data.decode())

        # Request out-of-range negative page - should clamp safely to page 1
        res_neg = client.post(
            "/",
            data={
                "page_possible": "-5",
                "age": "20",
                "income": "250000",
                "category": "SC",
                "student": "yes",
                "gender": "FEMALE",
                "state": "Maharashtra",
                "form_type": "structured",
            },
        )
        self.assertEqual(res_neg.status_code, 200)
        self.assertIn("Showing 1-20 of", res_neg.data.decode())

    def test_favicon_route_and_link(self):
        """Ensure /favicon.ico returns 200 and link tag is in templates/index.html."""
        # Route test
        res = self.client.get("/favicon.ico")
        self.assertEqual(res.status_code, 200)
        self.assertIn("icon", res.content_type)

        # HTML link test
        res_page = self.client.get("/")
        self.assertEqual(res_page.status_code, 200)
        self.assertIn(b'<link rel="icon" type="image/x-icon" href="/static/favicon.ico">', res_page.data)

    def test_sanity_rule_form_rejection(self):
        """Age under 18 with Postgraduate level in web form is rejected with clear gate message."""
        self.app.config["WTF_CSRF_ENABLED"] = False
        client = self.app.test_client()
        res = client.post(
            "/",
            data={
                "form_type": "structured",
                "age": "17",
                "income": "200000",
                "category": "GENERAL",
                "gender": "MALE",
                "state": "Maharashtra",
                "student": "yes",
                "education_level": "Postgraduate",
            },
        )
        self.assertEqual(res.status_code, 200)
        html = res.data.decode()
        self.assertIn("Age under 18 cannot be combined with Postgraduate or PhD education level", html)

    def test_sanity_rule_api_rejection(self):
        """Age under 18 with Postgraduate level in REST API is rejected with HTTP 400."""
        payload = {
            "age": 16,
            "income": 200000,
            "category": "GENERAL",
            "gender": "MALE",
            "state": "Maharashtra",
            "student": True,
            "education_level": "PhD",
        }
        res = self.client.post("/api/recommend", json=payload)
        self.assertEqual(res.status_code, 400)
        data = res.get_json()
        self.assertTrue(
            "Invalid Education Level" in data.get("error", "") or "Validation Error" in data.get("error", "")
        )

    def test_dr_ambedkar_overseas_loan_search_web_integration(self):
        """17yo student from Tamil Nadu with BC community: Ambedkar scheme is in Possible, not Likely."""
        self.app.config["WTF_CSRF_ENABLED"] = False
        client = self.app.test_client()
        res = client.post(
            "/",
            data={
                "form_type": "structured",
                "age": "17",
                "income": "200000",
                "state": "Tamil Nadu",
                "community": "BC",
                "gender": "MALE",
                "student": "yes",
                "education_level": "Higher secondary (11th-12th)",
            },
        )
        self.assertEqual(res.status_code, 200)
        html = res.data.decode()
        self.assertIn("Likely Eligible Schemes", html)
        self.assertIn("Possible Schemes", html)
        # Verify Ambedkar overseas loan is NOT rendered under Likely Eligible Schemes
        parts = html.split("Possible Schemes")
        likely_part = parts[0]
        self.assertNotIn("Dr Ambedkar Central Sector Scheme of Interest Subsidy", likely_part)

    def test_rendered_results_page_contains_no_inline_style_attributes(self):
        """Ensure rendered results page HTML strictly contains zero inline style attributes for strict CSP."""
        self.app.config["WTF_CSRF_ENABLED"] = False
        client = self.app.test_client()

        # 1. Test initial GET / page
        res_get = client.get("/")
        self.assertEqual(res_get.status_code, 200)
        html_get = res_get.data.decode().lower()
        self.assertNotIn(" style=", html_get)
        self.assertNotIn("style =", html_get)

        # 2. Test search results POST / page
        res_post = client.post(
            "/",
            data={
                "form_type": "structured",
                "age": "22",
                "income": "200000",
                "category": "OBC",
                "gender": "FEMALE",
                "state": "Tamil Nadu",
                "community": "BC",
                "student": "yes",
                "education_level": "Undergraduate",
            },
        )
        self.assertEqual(res_post.status_code, 200)
        html_post = res_post.data.decode().lower()
        self.assertIn("likely eligible schemes", html_post)
        self.assertNotIn(" style=", html_post)
        self.assertNotIn("style =", html_post)

    def test_no_not_eligible_cards_rendered_in_html(self):
        """Ensure Not eligible schemes are completely excluded from HTML cards and only shown in summary line."""
        self.app.config["WTF_CSRF_ENABLED"] = False
        client = self.app.test_client()

        res = client.post(
            "/",
            data={
                "form_type": "structured",
                "age": "20",
                "income": "250000",
                "category": "SC",
                "gender": "FEMALE",
                "state": "Maharashtra",
            },
        )
        self.assertEqual(res.status_code, 200)
        html = res.data.decode()
        # Verify 0 not-eligible cards rendered
        self.assertNotIn('data-outcome="Not eligible"', html)
        self.assertNotIn('id="not-eligible-section"', html)
        # Verify summary line is present
        self.assertIn("schemes were excluded because a stated condition does not match", html)

    def test_possible_schemes_visible_without_js(self):
        """Phase 5.4C1: Ensure Possible section is visible and accessible without JS when likely > 0."""
        self.app.config["WTF_CSRF_ENABLED"] = False
        client = self.app.test_client()

        res = client.post(
            "/",
            data={
                "form_type": "structured",
                "age": "20",
                "income": "250000",
                "category": "SC",
                "gender": "FEMALE",
                "state": "Maharashtra",
            },
        )
        self.assertEqual(res.status_code, 200)
        html = res.data.decode()
        self.assertIn('id="likely-eligible-section"', html)
        self.assertIn('id="possible-section"', html)
        self.assertNotIn('id="toggle-possible-btn"', html)
        self.assertNotIn("possible-collapsed", html)

    def test_possible_schemes_auto_expand_when_likely_is_zero(self):
        """Ensure Possible section auto-expands and displays clear message when likely eligible count is 0."""
        self.app.config["WTF_CSRF_ENABLED"] = False
        client = self.app.test_client()

        res = client.post(
            "/",
            data={
                "form_type": "structured",
                "age": "35",
                "income": "10000000",
                "category": "General",
                "gender": "MALE",
                "state": "Ladakh",
            },
        )
        self.assertEqual(res.status_code, 200)
        html = res.data.decode()
        self.assertIn("No schemes clearly match your profile. These may apply - please read the conditions.", html)
        # Should NOT be collapsed
        self.assertNotIn("possible-collapsed", html)
        self.assertNotIn('id="toggle-possible-btn"', html)

    def test_api_recommend_ineligible_flag_and_response_fields(self):
        """Verify catalog-wide group counts and bounded opt-in disqualified details."""
        # 1. include_ineligible default (False)
        payload_default = {
            "age": 20,
            "income": 250000,
            "category": "SC",
            "gender": "FEMALE",
            "state": "Maharashtra",
        }
        res_default = self.client.post("/api/recommend", json=payload_default)
        self.assertEqual(res_default.status_code, 200)
        data_default = res_default.get_json()
        self.assertEqual(data_default["status"], "success")
        self.assertIsInstance(data_default["eligible_schemes"], list)
        self.assertEqual(len(data_default["eligible_schemes"]), 20)
        self.assertNotIn("likely_eligible_schemes", data_default)
        self.assertNotIn("possible_schemes", data_default)

        # Three group counts
        self.assertIn("likely_eligible_count", data_default)
        self.assertIn("possible_count", data_default)
        self.assertIn("not_eligible_count", data_default)
        self.assertGreater(data_default["likely_eligible_count"], 0)
        self.assertGreater(data_default["possible_count"], 0)
        self.assertGreater(data_default["not_eligible_count"], 0)

        # Ineligible schemes list should be empty by default
        self.assertEqual(data_default["ineligible_schemes"], [])

        # 2. include_ineligible = True
        payload_with_ineligible = {
            **payload_default,
            "include_ineligible": True,
            "page": 1000000,
        }
        res_with_ineligible = self.client.post("/api/recommend", json=payload_with_ineligible)
        self.assertEqual(res_with_ineligible.status_code, 200)
        data_with_ineligible = res_with_ineligible.get_json()
        self.assertGreater(len(data_with_ineligible["ineligible_schemes"]), 0)
        self.assertLessEqual(len(data_with_ineligible["ineligible_schemes"]), 20)
        self.assertEqual(data_with_ineligible["page"], data_with_ineligible["total_pages"])
        self.assertEqual(data_with_ineligible["not_eligible_count"], data_default["not_eligible_count"])

    def test_hero_text_and_no_ai_or_verified_wording(self):
        """Ensure hero text matches new copy and user-facing text contains no AI or verified wording."""
        res = self.client.get("/")
        self.assertEqual(res.status_code, 200)
        html = res.data.decode()
        self.assertIn(
            "Check which Indian government schemes you may qualify for, using data from myscheme.gov.in.",
            html,
        )
        self.assertNotIn("based on official statutory guidelines", html)
        self.assertNotIn("AI Government Scheme Finder", html)

    def test_scheme_card_links_and_badges_in_results(self):
        """Ensure scheme cards render MyScheme official portal link, apply link with badges, and footer note."""
        self.app.config["WTF_CSRF_ENABLED"] = False
        client = self.app.test_client()

        res = client.post(
            "/",
            data={
                "form_type": "structured",
                "age": "20",
                "income": "250000",
                "category": "SC",
                "gender": "FEMALE",
                "state": "Maharashtra",
            },
        )
        self.assertEqual(res.status_code, 200)
        html = res.data.decode()

        # Official information label (neutral)
        self.assertIn("Official information", html)
        self.assertNotIn("View on MyScheme (official portal)", html)
        # Honest apply/document labels (never claim unverified link is a direct apply portal or PDF form)
        self.assertIn("Department / related link", html)
        self.assertIn("Department document (PDF)", html)
        self.assertNotIn("Apply / department link", html)
        self.assertNotIn("PDF form", html)
        # Card footer note
        self.assertIn(
            "Confirm current conditions with the responsible department. Check destination URLs carefully; apply only through official government websites.",
            html,
        )
        # Badges present in search results
        self.assertIn("Government site", html)
        self.assertIn("PDF document", html)
        self.assertIn("External site - check before entering personal details", html)

    def test_apply_badge_classification_rules(self):
        """Ensure Government site, PDF form, and External site badges use hostname/path parsing safely."""
        from flask import render_template_string

        from app import classify_apply_url

        # Direct unit checks on classify_apply_url
        self.assertEqual(classify_apply_url("https://scholarships.gov.in"), "gov")
        self.assertEqual(classify_apply_url("https://rural.nic.in/page"), "gov")
        self.assertEqual(classify_apply_url("https://service.gov/apply"), "gov")
        self.assertEqual(classify_apply_url("https://gov.in/scheme"), "gov")
        self.assertEqual(classify_apply_url("https://nic.in/scheme"), "gov")
        self.assertEqual(classify_apply_url("https://evil.com/?x=.gov.in"), "external")
        self.assertEqual(classify_apply_url("https://gov.in.evil.com"), "external")
        self.assertEqual(classify_apply_url("https://mygov.in.evil.com"), "external")
        self.assertEqual(classify_apply_url("https://government-fake.com"), "external")
        self.assertEqual(classify_apply_url("https://example.com/file.pdf?x=.gov.in"), "pdf")

        template_snippet = """
        {% set s = scheme %}
        {% if s.apply_url and (s.apply_url|safe_url) %}
        {% set safe_apply = s.apply_url|safe_url %}
        {% set url_type = safe_apply|apply_url_type %}
        {% if url_type == 'pdf' %}
            {% set apply_label = 'Department document (PDF)' %}
            {% set badge_text = 'PDF document' %}
        {% elif url_type == 'gov' %}
            {% set apply_label = 'Department / related link' %}
            {% set badge_text = 'Government site' %}
        {% else %}
            {% set apply_label = 'Department / related link' %}
            {% set badge_text = 'External site - check before entering personal details' %}
        {% endif %}
        <span class="badge">{{ badge_text }}</span>
        <a href="{{ safe_apply }}">{{ apply_label }}</a>
        {% endif %}
        """

        with self.app.test_request_context("/"):
            # 1. Government portal (.gov.in)
            h_gov = render_template_string(template_snippet, scheme={"apply_url": "https://scholarships.gov.in"})
            self.assertIn("Government site", h_gov)
            self.assertIn("Department / related link", h_gov)

            # 2. Spoofed query/subdomain/prefix domains must be External site
            for spoof_url in (
                "https://evil.com/?x=.gov.in",
                "https://gov.in.evil.com",
                "https://mygov.in.evil.com",
                "https://government-fake.com",
            ):
                h_spoof = render_template_string(template_snippet, scheme={"apply_url": spoof_url})
                self.assertIn("External site - check before entering personal details", h_spoof)

            # 3. PDF document with .gov.in in query string
            h_pdf = render_template_string(
                template_snippet, scheme={"apply_url": "https://example.com/file.pdf?x=.gov.in"}
            )
            self.assertIn("PDF document", h_pdf)
            self.assertIn("Department document (PDF)", h_pdf)

            # 4. Invalid URL (javascript:)
            h_inv = render_template_string(template_snippet, scheme={"apply_url": "javascript:alert(1)"})
            self.assertNotIn("Department / related link", h_inv)
            self.assertNotIn("Department document (PDF)", h_inv)
            self.assertNotIn("badge", h_inv)

            # 5. None / missing apply_url
            h_none = render_template_string(template_snippet, scheme={"apply_url": None})
            self.assertNotIn("Department / related link", h_none)
            self.assertNotIn("Department document (PDF)", h_none)

    def test_snapshot_month_calculation_and_footer_text(self):
        """Ensure snapshot month ignores null scraped_at, never uses imported_at, and renders in footer."""
        from app.models import Scheme
        from app.services.eligibility import compute_snapshot_month

        schemes = [
            Scheme(
                id="s1",
                name="S1",
                official_url="https://myscheme.gov.in/s1",
                scraped_at=None,
                imported_at="2025-01-15",
            ),
            Scheme(
                id="s2",
                name="S2",
                official_url="https://myscheme.gov.in/s2",
                scraped_at=None,
                imported_at="2025-01-15",
            ),
            Scheme(
                id="s3",
                name="S3",
                official_url="https://myscheme.gov.in/s3",
                scraped_at="2026-07-05 10:07:38.558+00",
                imported_at="2025-01-15",
            ),
            Scheme(
                id="s4",
                name="S4",
                official_url="https://myscheme.gov.in/s4",
                scraped_at="2026-08-10 09:00:00+00",
                imported_at="2025-01-15",
            ),
            Scheme(
                id="s5",
                name="S5",
                official_url="https://myscheme.gov.in/s5",
                scraped_at="2026-08-12 11:30:00+00",
                imported_at="2025-01-15",
            ),
        ]
        self.assertEqual(compute_snapshot_month(schemes), "August 2026")

        # All null scraped_at returns None (never falls back to imported_at)
        null_only = [schemes[0], schemes[1]]
        self.assertIsNone(compute_snapshot_month(null_only))

        # Dynamic footer rendering reflects get_snapshot_month()
        with patch("app.services.eligibility.get_snapshot_month", return_value="August 2026"):
            res = self.client.get("/")
            self.assertEqual(res.status_code, 200)
            self.assertIn(
                b"Data from myscheme.gov.in, snapshot August 2026. Please confirm on the official website.",
                res.data,
            )

    def test_phase_5_4b_discovery_form_structure_and_disclosure(self):
        """Phase 5.4B: verify discovery hero, field order, Not sure defaults, disclosure state, and CSP safety."""
        res = self.client.get("/")
        self.assertEqual(res.status_code, 200)
        html = res.get_data(as_text=True)

        # Discovery hero & 3-step reference sheet
        self.assertIn("Find support. Know what matters.", html)
        self.assertIn("A clearer path", html)

        # Core field order: State -> Age -> Income -> Category/Community -> Gender
        state_pos = html.index('id="struct-state"')
        age_pos = html.index('id="struct-age"')
        income_pos = html.index('id="struct-income"')
        category_pos = html.index('id="struct-category"')
        community_pos = html.index('id="struct-community"')
        gender_pos = html.index('id="struct-gender"')
        self.assertLess(state_pos, age_pos)
        self.assertLess(age_pos, income_pos)
        self.assertLess(income_pos, category_pos)
        self.assertLess(category_pos, community_pos)
        self.assertLess(community_pos, gender_pos)

        # Native <details> progressive disclosure & accessible fieldsets
        self.assertIn("Describe your situation (optional)", html)
        self.assertIn("More about you (optional)", html)
        self.assertIn('<legend class="form-legend">Education</legend>', html)
        self.assertIn('<legend class="form-legend">Household and status</legend>', html)
        self.assertIn('<legend class="form-legend">Work and residence</legend>', html)

        # Education level remains visible inside Education group (no d-none)
        self.assertIn('<div class="field-group" id="education-level-group">', html)

        # Unanswered optional fields default to Not sure (value="") and optional <details> is collapsed
        self.assertIn('<option value="" selected>Not sure</option>', html)
        self.assertIn('<details class="optional-disclosure" >', html)

        # Deferred extended criteria must NOT be in the HTML form
        for forbidden in ('name="academic_percentage"', 'name="cgpa"', 'name="land_size"', 'name="residency_years"'):
            self.assertNotIn(forbidden, html)

        # Strict CSP: no inline styles
        self.assertNotIn(" style=", html)

        # Mobile/DOM reading order: hero -> applicant form -> 3-step process sheet
        hero_pos = html.index("Find support. Know what matters.")
        form_pos = html.index('id="checker-form"')
        process_pos = html.index("A clearer path")
        self.assertLess(hero_pos, form_pos)
        self.assertLess(form_pos, process_pos)

        # No-JS Tamil Nadu flow: Community dropdown is accessible in initial HTML (not d-none)
        self.assertIn('<div class="field-group " id="tn-community-group">', html)

        # Submitting an optional field reopens the "More about you (optional)" <details>
        import re

        csrf_match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
        self.assertIsNotNone(csrf_match)
        csrf_token = csrf_match.group(1)
        post_res = self.client.post(
            "/",
            data={
                "csrf_token": csrf_token,
                "form_type": "structured",
                "state": "Karnataka",
                "age": "22",
                "income": "200000",
                "category": "OBC",
                "gender": "FEMALE",
                "farmer": "yes",
            },
        )
        self.assertEqual(post_res.status_code, 200)
        post_html = post_res.get_data(as_text=True)
        self.assertIn('<details class="optional-disclosure" open>', post_html)

        # No-JS Tamil Nadu submission: empty category + TN community succeeds and derives OBC
        tn_res = self.client.post(
            "/",
            data={
                "csrf_token": csrf_token,
                "form_type": "structured",
                "state": "Tamil Nadu",
                "age": "22",
                "income": "200000",
                "category": "",
                "community": "BC",
                "gender": "FEMALE",
            },
        )
        self.assertEqual(tn_res.status_code, 200)
        tn_html = tn_res.get_data(as_text=True)
        self.assertRegex(tn_html, r"<dt>Community \(Tamil Nadu\)</dt>\s*<dd>BC</dd>")
        self.assertRegex(tn_html, r"<dt>Category</dt>\s*<dd>OBC</dd>")

    def test_phase_5_4c1_results_layout_macro_order_and_safety(self):
        """Phase 5.4C1: verify results layout, shared card macro, exact backend sequence/pagination order, source labels, safe links, and empty tiers."""
        import html as html_lib
        import re

        from app.models import Scheme, UserProfile
        from app.services.eligibility import evaluate_all, load_schemes
        from app.services.scoring import default_scorer

        # 1. Exact sequence order and pagination parity against backend evaluate_all + default_scorer
        self.app.config["WTF_CSRF_ENABLED"] = False
        client = self.app.test_client()
        payload = {
            "age": 20,
            "income": 250000,
            "category": "SC",
            "gender": "FEMALE",
            "state": "Maharashtra",
        }
        user = UserProfile(age=20, income=250000, category="SC", gender="FEMALE", state="Maharashtra")
        likely_res, possible_res, _ = evaluate_all(user, load_schemes())
        scored_likely = default_scorer.score_results(user, likely_res)
        scored_possible = default_scorer.score_results(user, possible_res)

        web_res = client.post("/", data={"form_type": "structured", **{k: str(v) for k, v in payload.items()}})
        self.assertEqual(web_res.status_code, 200)
        html = web_res.get_data(as_text=True)

        self.assertIn("Clarity for your next step.", html)
        self.assertIn('class="results-rail"', html)
        self.assertIn("Read the result, not a prediction.", html)
        self.assertIn(f"Likely Eligible Schemes ({len(scored_likely)})", html)
        self.assertIn(f"Possible Schemes ({len(scored_possible)})", html)
        self.assertNotIn(" style=", html)

        likely_sec = html.split('id="likely-eligible-section"')[1].split('id="possible-section"')[0]
        possible_sec = html.split('id="possible-section"')[1]
        rendered_likely_p1 = [
            html_lib.unescape(n) for n in re.findall(r'<h3 class="scheme-title">(.*?)</h3>', likely_sec)
        ]
        rendered_possible_p1 = [
            html_lib.unescape(n) for n in re.findall(r'<h3 class="scheme-title">(.*?)</h3>', possible_sec)
        ]
        self.assertEqual(rendered_likely_p1, [r.scheme.name for r in scored_likely[:20]])
        self.assertEqual(rendered_possible_p1, [r.scheme.name for r in scored_possible[:20]])

        # Page 2 independent pagination order parity
        web_res_p2 = client.post(
            "/",
            data={
                "form_type": "structured",
                **{k: str(v) for k, v in payload.items()},
                "page_likely": "2",
                "page_possible": "2",
            },
        )
        self.assertEqual(web_res_p2.status_code, 200)
        html_p2 = web_res_p2.get_data(as_text=True)
        likely_sec_p2 = html_p2.split('id="likely-eligible-section"')[1].split('id="possible-section"')[0]
        possible_sec_p2 = html_p2.split('id="possible-section"')[1]
        rendered_likely_p2 = [
            html_lib.unescape(n) for n in re.findall(r'<h3 class="scheme-title">(.*?)</h3>', likely_sec_p2)
        ]
        rendered_possible_p2 = [
            html_lib.unescape(n) for n in re.findall(r'<h3 class="scheme-title">(.*?)</h3>', possible_sec_p2)
        ]
        expected_likely_p2 = scored_likely[20:40] if len(scored_likely) > 20 else scored_likely[:20]
        expected_possible_p2 = scored_possible[20:40] if len(scored_possible) > 20 else scored_possible[:20]
        self.assertEqual(rendered_likely_p2, [r.scheme.name for r in expected_likely_p2])
        self.assertEqual(rendered_possible_p2, [r.scheme.name for r in expected_possible_p2])

        # 2. Controlled mock catalog: neutral source labels, external warnings, unsafe links, full details, unresolved conditions
        mock_schemes = [
            Scheme(
                id="likely-gov",
                name="Likely Gov Scheme",
                min_age=18,
                max_age=30,
                max_income=300000,
                description="Overview text for likely scheme.",
                benefits="Rs. 10000 annual grant",
                documents="Income certificate",
                application_process="Apply online at state portal",
                official_url="https://myscheme.gov.in/schemes/likely-full",
                apply_url="javascript:alert(1)",
                last_verified="2026-07-10",
            ),
            Scheme(
                id="likely-external",
                name="Likely External Source Scheme",
                min_age=18,
                max_age=30,
                max_income=300000,
                description="Third-party informational source.",
                official_url="https://example-ngo.org/scheme-info",
            ),
            Scheme(
                id="possible-missing",
                name="Possible Missing Link Scheme",
                min_age=18,
                student_required=True,
                description="Needs student verification.",
                official_url="javascript:alert(2)",
                apply_url=None,
            ),
        ]
        with patch("app.routes.load_schemes", return_value=mock_schemes):
            mock_res = client.post(
                "/",
                data={
                    "form_type": "structured",
                    "age": "22",
                    "income": "200000",
                    "category": "GENERAL",
                    "gender": "FEMALE",
                    "state": "Karnataka",
                },
            )
            self.assertEqual(mock_res.status_code, 200)
            mock_html = mock_res.get_data(as_text=True)

            # Full details preserved inside disclosure
            self.assertIn("Scheme details and requirements", mock_html)
            self.assertIn("Rs. 10000 annual grant", mock_html)
            self.assertIn("Income certificate", mock_html)
            self.assertIn("Apply online at state portal", mock_html)
            self.assertIn("Catalog review date: <strong>2026-07-10</strong>", mock_html)

            # Neutral source-link labels based on metadata
            self.assertIn("Official information &#8599;", mock_html)
            self.assertIn("Scheme information source &#8599;", mock_html)
            self.assertIn("External site - check before entering personal details", mock_html)
            self.assertNotIn("View on MyScheme (official portal)", mock_html)

            # Unresolved conditions shown clearly
            self.assertIn("Needs confirmation", mock_html)
            self.assertIn("Other criteria not established in the available data", mock_html)
            self.assertIn(
                "Some conditions need more information; others need confirmation from the department.", mock_html
            )

            # Unsafe links dropped; unavailable fallback rendered
            self.assertNotIn("javascript:alert", mock_html)
            self.assertIn("Official link unavailable in this record.", mock_html)

        # 3. Empty result tiers: honest limitation copy and Check your details action
        with patch("app.routes.load_schemes", return_value=[]):
            empty_res = client.post(
                "/",
                data={
                    "form_type": "structured",
                    "age": "22",
                    "income": "200000",
                    "category": "GENERAL",
                    "gender": "FEMALE",
                    "state": "Karnataka",
                },
            )
            self.assertEqual(empty_res.status_code, 200)
            empty_html = empty_res.get_data(as_text=True)
            self.assertNotIn('id="likely-eligible-section"', empty_html)
            self.assertNotIn('id="possible-section"', empty_html)
            self.assertIn("No matching schemes found in this check", empty_html)
            self.assertIn("Check your details", empty_html)
            self.assertNotIn("Based on statutory criteria", empty_html)
            self.assertNotIn("Try adjusting income", empty_html)

    def test_phase_5_4c2_profile_summary_and_dual_pagination(self):
        """Phase 5.4C2: verify profile summary rail, Yes/No/Not specified/Urban distinctions, edit-details collapse, and dual POST pagers."""
        import re

        # 1. Initial GET is form-first (no search-form-disclosure wrapper)
        get_res = self.client.get("/")
        self.assertEqual(get_res.status_code, 200)
        get_html = get_res.get_data(as_text=True)
        self.assertNotIn('id="search-form-disclosure"', get_html)

        # Extract CSRF token for full CSRF-protected round trips
        csrf_match = re.search(r'name="csrf_token"\s+value="([^"]+)"', get_html)
        self.assertIsNotNone(csrf_match)
        csrf_token = csrf_match.group(1)

        # 2. Successful search becomes result-first with collapsed form & profile summary rail
        res = self.client.post(
            "/",
            data={
                "csrf_token": csrf_token,
                "form_type": "structured",
                "state": "Maharashtra",
                "age": "22",
                "income": "200000",
                "category": "SC",
                "gender": "FEMALE",
                "student": "yes",
                "disability": "no",
                "rural": "no",
                # Leave bpl, minority, widow, senior_citizen, farmer unanswered -> Not specified
            },
        )
        self.assertEqual(res.status_code, 200)
        html = res.get_data(as_text=True)

        # Form collapsed by default after success, preserving entered values
        self.assertIn('<details class="search-form-collapse" id="search-form-disclosure">', html)
        self.assertIn('id="search-form-summary"', html)
        self.assertIn('value="200000"', html)
        self.assertIn('value="22"', html)
        self.assertIn(
            '<a href="#search-form-summary" class="btn-edit-details" id="edit-details-link">Edit details</a>', html
        )
        self.assertIn('<noscript class="edit-details-hint">', html)

        # No duplicate profile-pill-container
        self.assertNotIn("profile-pill-container", html)

        # Collapsed profile summary trigger hides sensitive values
        self.assertIn('<summary class="profile-summary-trigger">Show profile</summary>', html)

        # Definition list shows actual submitted values, Indian rupee grouping, Yes/No/Not specified, and Urban
        self.assertIn('<dl class="profile-dl">', html)
        self.assertIn("&#8377;2,00,000", html)
        self.assertIn("<dt>Enrolled student</dt>\n                                            <dd>Yes</dd>", html)
        self.assertIn("<dt>Disability (40%+)</dt>\n                                            <dd>No</dd>", html)
        self.assertIn(
            "<dt>Below Poverty Line (BPL)</dt>\n                                            <dd>Not specified</dd>",
            html,
        )
        self.assertIn("<dt>Area of residence</dt>\n                                            <dd>Urban</dd>", html)

        # 3. Controlled multi-page fixture (25 Likely + 25 Possible) to test both pagination directions independently
        from app.models import Scheme

        paginated_catalog = [
            Scheme(id=f"likely-{i:02d}", name=f"Likely Grant {i:02d}", min_age=18, max_income=300000) for i in range(25)
        ] + [
            Scheme(id=f"possible-{i:02d}", name=f"Possible Grant {i:02d}", min_age=18, bpl_required=True)
            for i in range(25)
        ]
        base_profile_data = {
            "csrf_token": csrf_token,
            "form_type": "structured",
            "state": "Maharashtra",
            "age": "22",
            "income": "200000",
            "category": "SC",
            "gender": "FEMALE",
            "student": "yes",
            "disability": "no",
            "rural": "no",
        }
        with patch("app.routes.load_schemes", return_value=paginated_catalog):
            # Initial page 1/1
            p1_res = self.client.post("/", data=base_profile_data)
            self.assertEqual(p1_res.status_code, 200)
            p1_html = p1_res.get_data(as_text=True)
            self.assertIn('aria-label="Likely eligible pages"', p1_html)
            self.assertIn('aria-label="Possible pages"', p1_html)
            self.assertIn(
                'class="pager-btn pager-btn-disabled" disabled aria-disabled="true">Previous</button>', p1_html
            )
            self.assertNotIn('action="/?', p1_html)
            self.assertIn("Page 1 of 2 &middot; items 1&ndash;20 of 25", p1_html)

            # Verify hidden profile fields + CSRF in pager forms
            for field_name, expected_val in (
                ("state", "Maharashtra"),
                ("age", "22"),
                ("income", "200000"),
                ("category", "SC"),
                ("gender", "FEMALE"),
                ("student", "yes"),
                ("disability", "no"),
                ("rural", "no"),
            ):
                self.assertIn(f'<input type="hidden" name="{field_name}" value="{expected_val}">', p1_html)
            self.assertIn('<input type="hidden" name="csrf_token"', p1_html)

            # Direction A: Possible page 1 -> page 2 preserves Likely page 1
            dir_a_res = self.client.post("/", data={**base_profile_data, "page_likely": "1", "page_possible": "2"})
            self.assertEqual(dir_a_res.status_code, 200)
            dir_a_html = dir_a_res.get_data(as_text=True)
            likely_a = dir_a_html.split('id="likely-eligible-section"')[1].split('id="possible-section"')[0]
            possible_a = dir_a_html.split('id="possible-section"')[1]
            self.assertIn("Page 1 of 2 &middot; items 1&ndash;20 of 25", likely_a)
            self.assertIn("Page 2 of 2 &middot; items 21&ndash;25 of 25", possible_a)
            # Likely still has page 1 items, Possible has page 2 items
            self.assertIn("Likely Grant 00", likely_a)
            self.assertNotIn("Likely Grant 24", likely_a)
            self.assertIn("Possible Grant 24", possible_a)
            self.assertNotIn("Possible Grant 00", possible_a)
            # Likely Next button preserves page_possible=2
            self.assertIn('<input type="hidden" name="page_possible" value="2">', likely_a)

            # Direction B: Likely page 1 -> page 2 preserves Possible page 2
            dir_b_res = self.client.post("/", data={**base_profile_data, "page_likely": "2", "page_possible": "2"})
            self.assertEqual(dir_b_res.status_code, 200)
            dir_b_html = dir_b_res.get_data(as_text=True)
            likely_b = dir_b_html.split('id="likely-eligible-section"')[1].split('id="possible-section"')[0]
            possible_b = dir_b_html.split('id="possible-section"')[1]
            self.assertIn("Page 2 of 2 &middot; items 21&ndash;25 of 25", likely_b)
            self.assertIn("Page 2 of 2 &middot; items 21&ndash;25 of 25", possible_b)
            self.assertIn("Likely Grant 24", likely_b)
            self.assertNotIn("Likely Grant 00", likely_b)
            self.assertIn("Possible Grant 24", possible_b)
            self.assertNotIn("Possible Grant 00", possible_b)
            # Both Previous buttons preserve the other tier's page=2
            self.assertIn('<input type="hidden" name="page_possible" value="2">', likely_b)
            self.assertIn('<input type="hidden" name="page_likely" value="2">', possible_b)

    def test_phase_5_4d_validation_summary_field_association_and_error_page(self):
        """Phase 5.4D: verify accessible validation summary, field association, empty/error states, and JS cleanup."""
        self.app.config["WTF_CSRF_ENABLED"] = False
        client = self.app.test_client()

        # 1. Incomplete structured submission shows validation summary before form with field links & aria-invalid
        err_res = client.post(
            "/",
            data={
                "form_type": "structured",
                "state": "Maharashtra",
                "age": "",
                "income": "",
                "category": "",
                "gender": "",
            },
        )
        self.assertEqual(err_res.status_code, 200)
        err_html = err_res.get_data(as_text=True)

        self.assertIn('id="validation-summary"', err_html)
        self.assertIn('role="alert"', err_html)
        self.assertLess(err_html.index('id="validation-summary"'), err_html.index('id="checker-form"'))
        self.assertNotIn('id="search-form-disclosure"', err_html)
        self.assertIn('<option value="Maharashtra" selected>Maharashtra</option>', err_html)
        self.assertIn('<a href="#struct-age">Enter your age in completed years.</a>', err_html)
        self.assertIn('aria-invalid="true" aria-describedby="error-struct-age"', err_html)
        self.assertIn('<p class="field-error" id="error-struct-age">', err_html)
        self.assertIn('aria-invalid="true" aria-describedby="help-struct-income error-struct-income"', err_html)
        self.assertIn('<p class="field-error" id="error-struct-income">', err_html)
        self.assertNotIn(" style=", err_html)

        # 2. 404 error page uses Forest Editorial error-card and clean recovery link
        res_404 = client.get("/nonexistent-page-5-4d")
        self.assertEqual(res_404.status_code, 404)
        html_404 = res_404.get_data(as_text=True)
        self.assertIn('class="error-card"', html_404)
        self.assertIn("Error 404", html_404)
        self.assertIn("Back to Checker", html_404)
        self.assertNotIn(" style=", html_404)

        # 3. Empty state uses approved copy, Check your details anchor, and no-falsification guidance
        with patch("app.routes.load_schemes", return_value=[]):
            empty_res = client.post(
                "/",
                data={
                    "form_type": "structured",
                    "state": "Karnataka",
                    "age": "22",
                    "income": "200000",
                    "category": "GENERAL",
                    "gender": "FEMALE",
                },
            )
            self.assertEqual(empty_res.status_code, 200)
            empty_html = empty_res.get_data(as_text=True)
            self.assertIn("We couldn&rsquo;t identify matches from the information available.", empty_html)
            self.assertIn("Do not change true income or status simply to find a match.", empty_html)
            self.assertIn('<a href="#search-form-summary" id="modify-query-btn"', empty_html)

        # 4. Education/age sanity error retains general validation summary, preserves values & keeps optional disclosure open
        edu_err_res = client.post(
            "/",
            data={
                "form_type": "structured",
                "state": "Karnataka",
                "age": "16",
                "income": "200000",
                "category": "GENERAL",
                "gender": "FEMALE",
                "student": "yes",
                "education_level": "Postgraduate",
            },
        )
        self.assertEqual(edu_err_res.status_code, 200)
        edu_err_html = edu_err_res.get_data(as_text=True)
        self.assertIn('id="validation-summary"', edu_err_html)
        self.assertIn('<details class="optional-disclosure" open>', edu_err_html)
        self.assertIn('<option value="Postgraduate" selected>Postgraduate</option>', edu_err_html)
        # No fragile substring-based field flagging when missing_fields is empty
        self.assertNotIn('id="error-struct-education"', edu_err_html)
        self.assertNotIn('id="error-struct-age"', edu_err_html)

        # 5. Pagination focus metadata & JS cleanup
        p_res = client.post(
            "/",
            data={
                "form_type": "structured",
                "state": "Maharashtra",
                "age": "20",
                "income": "250000",
                "category": "SC",
                "gender": "FEMALE",
                "page_likely": "1",
                "page_possible": "2",
            },
        )
        self.assertEqual(p_res.status_code, 200)
        p_html = p_res.get_data(as_text=True)
        self.assertIn('data-likely-page="1"', p_html)
        self.assertIn('data-possible-page="2"', p_html)
        self.assertIn('id="likely-eligible-schemes-heading" class="results-tier-title" tabindex="-1"', p_html)
        self.assertIn('id="possible-schemes-heading" class="results-tier-title" tabindex="-1"', p_html)

        with open("static/js/main.js", encoding="utf-8") as f:
            js_src = f.read()
        self.assertNotIn("initFormTabs", js_src)
        self.assertNotIn("initScoreChart", js_src)
        self.assertIn("prefers-reduced-motion: reduce", js_src)
        self.assertIn("pageshow", js_src)
        self.assertIn("data-likely-page", js_src)
        self.assertIn("data-possible-page", js_src)

    def test_phase_5_5b3_scheme_card_explanation_separation_and_api_compat(self):
        """Phase 5.5B.3: verify Needs confirmation vs collapsed informational criteria, no duplicates, escaping, and API compatibility."""
        from app.models import Scheme

        self.app.config["WTF_CSRF_ENABLED"] = False
        client = self.app.test_client()

        # 1. QA Tamil Nadu profile renders dmrnicmasii, gnc, tncmfp under Possible with Needs confirmation above fold
        res = client.post(
            "/",
            data={
                "form_type": "structured",
                "state": "Tamil Nadu",
                "age": "22",
                "income": "200000",
                "community": "BC",
                "gender": "MALE",
            },
        )
        self.assertEqual(res.status_code, 200)
        html = res.get_data(as_text=True)
        self.assertIn("Needs confirmation", html)
        self.assertIn("Other criteria not established in the available data", html)
        self.assertIn("Requires confirmation of inter-caste marriage", html)
        self.assertIn("Requires confirmation of artisan occupation", html)

        # Informational notices must not be duplicated in Needs confirmation (unconditional check on dmrnicmasii card)
        possible_sec = html.split('id="possible-section"')[1]
        dmr_card = next(
            c
            for c in possible_sec.split("<article ")[1:]
            if "Dr. Muthulakshmi Reddy Ninaivu Inter-caste Marriage Assistance Scheme-II" in c
        )
        self.assertIn("Needs confirmation", dmr_card)
        self.assertIn("Other criteria not established in the available data", dmr_card)
        needs_part = dmr_card.split("Needs confirmation")[1].split("Scheme details and requirements")[0]
        self.assertIn("Requires confirmation of inter-caste marriage", needs_part)
        self.assertNotIn("No disability requirement specified", needs_part)

        # 2. API response preserves all unknown_criteria in exact eligibility-engine order
        from app.models import UserProfile
        from app.services.eligibility import evaluate_scheme, load_schemes

        api_res = client.post(
            "/api/recommend",
            json={
                "state": "Tamil Nadu",
                "age": 22,
                "income": 200000,
                "community": "BC",
                "gender": "MALE",
                "page_size": 50,
            },
        )
        self.assertEqual(api_res.status_code, 200)
        api_data = api_res.get_json()
        self.assertGreater(len(api_data["eligible_schemes"]), 0)
        qa_user = UserProfile(state="Tamil Nadu", age=22, income=200000, community="BC", category="OBC", gender="MALE")
        catalog_by_id = {s.id: s for s in load_schemes()}
        first_item = api_data["eligible_schemes"][0]
        expected_engine_res = evaluate_scheme(qa_user, catalog_by_id[first_item["id"]])
        self.assertEqual(first_item["unknown_criteria"], expected_engine_res.unknown_reasons)

        # 3. HTML escaping on scheme card output
        xss_scheme = Scheme(
            id="xss-test",
            name="Safe <script>alert(1)</script> Grant",
            min_age=18,
            max_income=300000,
            states=["Tamil Nadu"],
            description="Details with <script>alert(2)</script>.",
        )
        with patch("app.routes.load_schemes", return_value=[xss_scheme]):
            xss_res = client.post(
                "/",
                data={
                    "form_type": "structured",
                    "state": "Tamil Nadu",
                    "age": "22",
                    "income": "200000",
                    "community": "BC",
                    "gender": "MALE",
                },
            )
            self.assertEqual(xss_res.status_code, 200)
            xss_html = xss_res.get_data(as_text=True)
            self.assertNotIn("<script>alert(", xss_html)

    def test_phase_5_5d2_honest_application_link_labels(self):
        """Phase 5.5D.2: verify honest PDF/department/missing/invalid link labels without changing API URLs or eligibility."""
        from app.models import Scheme

        self.app.config["WTF_CSRF_ENABLED"] = False
        client = self.app.test_client()

        mock_catalog = [
            Scheme(
                id="pdf-scheme",
                name="PDF Document Scheme",
                min_age=18,
                max_income=300000,
                states=["Tamil Nadu"],
                official_url="https://www.myscheme.gov.in/schemes/pdf-scheme",
                apply_url="https://cms.tn.gov.in/sites/default/files/documents/charter.pdf?x=1",
            ),
            Scheme(
                id="html-scheme",
                name="Directory HTML Scheme",
                min_age=18,
                max_income=300000,
                states=["Tamil Nadu"],
                official_url="https://www.myscheme.gov.in/schemes/html-scheme",
                apply_url="https://mariyojana.gujarat.gov.in/Schemeatoz.aspx",
            ),
            Scheme(
                id="empty-apply-scheme",
                name="Empty Apply Scheme",
                min_age=18,
                max_income=300000,
                states=["Tamil Nadu"],
                official_url="https://www.myscheme.gov.in/schemes/empty-apply",
                apply_url="",
            ),
            Scheme(
                id="unsafe-apply-scheme",
                name="Unsafe Apply Scheme",
                min_age=18,
                max_income=300000,
                states=["Tamil Nadu"],
                official_url="https://www.myscheme.gov.in/schemes/unsafe-apply",
                apply_url="javascript:alert(1)",
            ),
        ]

        with patch("app.routes.load_schemes", return_value=mock_catalog):
            res = client.post(
                "/",
                data={
                    "form_type": "structured",
                    "state": "Tamil Nadu",
                    "age": "22",
                    "income": "200000",
                    "community": "BC",
                    "gender": "MALE",
                },
            )
            self.assertEqual(res.status_code, 200)
            html = res.get_data(as_text=True)

            # Never claim unverified PDFs or links are direct apply portals or PDF forms
            self.assertNotIn("Apply / department link", html)
            self.assertNotIn("PDF form", html)
            self.assertNotIn("javascript:alert", html)
            self.assertNotIn(" style=", html)

            cards = {card.split('aria-label="')[1].split('"')[0]: card for card in html.split("<article ")[1:]}

            # 1. Generic .pdf -> Department document (PDF) + PDF document
            pdf_card = cards["PDF Document Scheme"]
            self.assertIn("Department document (PDF) &#8599;", pdf_card)
            self.assertIn("PDF document", pdf_card)
            self.assertIn("Official information &#8599;", pdf_card)
            self.assertIn('rel="noopener noreferrer"', pdf_card)

            # 2. Generic HTML -> Department / related link + Government site
            html_card = cards["Directory HTML Scheme"]
            self.assertIn("Department / related link &#8599;", html_card)
            self.assertIn("Government site", html_card)
            self.assertIn("Official information &#8599;", html_card)

            # 3. Empty apply_url -> no apply button, Official information kept
            empty_card = cards["Empty Apply Scheme"]
            self.assertNotIn("Department / related link", empty_card)
            self.assertNotIn("Department document (PDF)", empty_card)
            self.assertIn("Official information &#8599;", empty_card)

            # 4. Unsafe apply_url -> non-clickable (no button rendered)
            unsafe_card = cards["Unsafe Apply Scheme"]
            self.assertNotIn("Department / related link", unsafe_card)
            self.assertNotIn("Department document (PDF)", unsafe_card)
            self.assertIn("Official information &#8599;", unsafe_card)

            # 5. API contract & eligibility decisions preserved
            api_res = client.post(
                "/api/recommend",
                json={
                    "state": "Tamil Nadu",
                    "age": 22,
                    "income": 200000,
                    "community": "BC",
                    "gender": "MALE",
                },
            )
            self.assertEqual(api_res.status_code, 200)
            api_data = api_res.get_json()
            self.assertEqual(api_data["likely_eligible_count"], 4)
            by_id = {s["id"]: s for s in api_data["eligible_schemes"]}
            self.assertEqual(
                by_id["pdf-scheme"]["apply_url"],
                "https://cms.tn.gov.in/sites/default/files/documents/charter.pdf?x=1",
            )
            self.assertEqual(by_id["html-scheme"]["apply_url"], "https://mariyojana.gujarat.gov.in/Schemeatoz.aspx")
            self.assertIsNone(by_id["unsafe-apply-scheme"]["apply_url"])


if __name__ == "__main__":
    unittest.main()


def test_api_pagination_preserves_order_and_bounds():
    from app.models import Scheme

    app = create_app()
    app.config["RATELIMIT_ENABLED"] = False
    client = app.test_client()
    schemes = [Scheme(id=f"grant-{i}", name=f"Grant {i}", min_age=18, max_income=300000) for i in range(23)]
    with patch("app.routes.load_schemes", return_value=schemes):
        ids = []
        for page in range(1, 6):
            response = client.post("/api/recommend", json={"age": 22, "income": 200000, "page_size": 5, "page": page})
            assert response.status_code == 200
            data = response.get_json()
            assert data["total_items"] == data["total_eligible"] == 23
            assert data["total_pages"] == 5
            assert data["has_next"] is (page < 5)
            items = data["eligible_schemes"] + data["ineligible_schemes"]
            assert len(items) <= 5
            ids.extend(item["id"] for item in items)
            for alias in ("likely_eligible", "possible", "likely_eligible_schemes", "possible_schemes"):
                assert alias not in data
        assert ids == [scheme.id for scheme in schemes]
        for invalid in ({"page_size": 0}, {"page_size": 51}, {"page": 0}, {"page": -1}, {"page_size": True}):
            assert client.post("/api/recommend", json={"age": 22, "income": 200000, **invalid}).status_code == 400
        with patch("app.routes.load_schemes", return_value=[]):
            empty = client.post("/api/recommend", json={"age": 22, "income": 200000}).get_json()
            assert empty["total_items"] == 0
            assert empty["eligible_schemes"] == []
            assert empty["page"] == 1
            assert empty["has_next"] is False


def test_api_page_budget_includes_disqualified_records():
    from app.models import Scheme

    app = create_app()
    client = app.test_client()
    schemes = [
        Scheme(id="match", name="Grant", min_age=18, max_income=300000),
        Scheme(id="maybe", name="Other grant"),
        Scheme(id="excluded", name="Closed grant", status="closed"),
    ]
    with patch("app.routes.load_schemes", return_value=schemes):
        payload = {"age": 22, "income": 200000, "page_size": 2, "include_ineligible": True}
        first = client.post("/api/recommend", json=payload).get_json()
        second = client.post("/api/recommend", json={**payload, "page": 2}).get_json()
        assert first["total_items"] == second["total_items"] == 3
        assert [item["id"] for item in first["eligible_schemes"]] == ["match", "maybe"]
        assert first["ineligible_schemes"] == []
        assert second["eligible_schemes"] == []
        assert [item["id"] for item in second["ineligible_schemes"]] == ["excluded"]
        assert second["has_next"] is False


def test_phase_5_5d4b_missing_apply_url_hides_apply_link_and_preserves_official_url():
    """Verify apply_url=None hides department/apply links, keeps official_url, and serializes JSON null."""
    import re

    from app.models import Scheme

    app = create_app()
    app.config["RATELIMIT_ENABLED"] = False
    client = app.test_client()

    scheme = Scheme(
        id="null-apply-scheme",
        name="Null Apply Scheme",
        official_url="https://www.myscheme.gov.in/schemes/null-apply-scheme",
        apply_url=None,
        min_age=18,
        max_income=300000,
        states=["All"],
    )

    with patch("app.routes.load_schemes", return_value=[scheme]):
        home = client.get("/")
        assert home.status_code == 200
        csrf_match = re.search(r'name="csrf_token"\s+value="([^"]+)"', home.get_data(as_text=True))
        assert csrf_match is not None

        html_res = client.post(
            "/",
            data={
                "csrf_token": csrf_match.group(1),
                "state": "Tamil Nadu",
                "age": "22",
                "income": "200000",
                "community": "BC",
                "gender": "MALE",
            },
        )
        assert html_res.status_code == 200
        html = html_res.get_data(as_text=True)

        card_start = html.find('aria-label="Null Apply Scheme"')
        assert card_start != -1
        card_end = html.find("</article>", card_start)
        assert card_end != -1
        card_html = html[card_start:card_end]

        assert "Official information &#8599;" in card_html
        assert 'href="https://www.myscheme.gov.in/schemes/null-apply-scheme"' in card_html
        assert "Department / related link" not in card_html
        assert "Department document (PDF)" not in card_html
        assert "btn-source-secondary" not in card_html
        assert 'href=""' not in card_html
        assert 'href="None"' not in card_html
        assert ">None<" not in card_html

        api_res = client.post(
            "/api/recommend",
            json={
                "state": "Tamil Nadu",
                "age": 22,
                "income": 200000,
                "community": "BC",
                "gender": "MALE",
            },
        )
        assert api_res.status_code == 200
        api_text = api_res.get_data(as_text=True)
        api_data = api_res.get_json()
        assert len(api_data["eligible_schemes"]) == 1
        item = api_data["eligible_schemes"][0]
        assert item["id"] == "null-apply-scheme"
        assert item["official_url"] == "https://www.myscheme.gov.in/schemes/null-apply-scheme"
        assert item["apply_url"] is None
        assert '"apply_url":null' in api_text or '"apply_url": null' in api_text


def test_phase_5_6b_scheme_card_no_duplicate_overview_and_compact_evidence():
    """Phase 5.6B: verify overview appears once, matched preview is not duplicated, and disclosures stay flat."""
    import re
    from html.parser import HTMLParser

    import pytest

    from app.models import Scheme

    class _DetailsDepthChecker(HTMLParser):
        def __init__(self) -> None:
            super().__init__()
            self.depth = 0
            self.count = 0

        def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
            if tag.lower() == "details":
                assert self.depth == 0, "Nested <details> element detected"
                self.depth += 1
                self.count += 1

        def handle_endtag(self, tag: str) -> None:
            if tag.lower() == "details":
                assert self.depth > 0, "Unbalanced </details> element detected"
                self.depth -= 1

    def assert_flat_balanced_details(fragment: str) -> int:
        parser = _DetailsDepthChecker()
        parser.feed(fragment)
        parser.close()
        assert parser.depth == 0, "Unclosed <details> element detected"
        return parser.count

    with pytest.raises(AssertionError, match="Nested <details>"):
        assert_flat_balanced_details(
            "<details><summary>Outer</summary><details><summary>Inner</summary></details></details>"
        )

    app = create_app()
    app.config["RATELIMIT_ENABLED"] = False
    client = app.test_client()

    likely_scheme = Scheme(
        id="likely-compact",
        name="Likely Compact Scheme",
        description="Unique overview sentence for likely scheme.",
        benefits="Rs. 5,000 stipend",
        documents="Aadhaar card",
        application_process="Apply at district office",
        min_age=18,
        max_age=30,
        max_income=300000,
        states=["Tamil Nadu"],
        categories=["OBC"],
        official_url="https://www.myscheme.gov.in/schemes/likely-compact",
    )
    possible_scheme = Scheme(
        id="possible-compact",
        name="Possible Compact Scheme",
        description="Unique overview sentence for possible scheme.",
        eligibility_text="Applicant must hold a postgraduate degree and have minimum 60% marks.",
        min_age=None,
        max_income=None,
        states=["All"],
        official_url="https://www.myscheme.gov.in/schemes/possible-compact",
    )

    with patch("app.routes.load_schemes", return_value=[likely_scheme, possible_scheme]):
        home = client.get("/")
        csrf_match = re.search(r'name="csrf_token"\s+value="([^"]+)"', home.get_data(as_text=True))
        assert csrf_match is not None

        res = client.post(
            "/",
            data={
                "csrf_token": csrf_match.group(1),
                "state": "Tamil Nadu",
                "age": "22",
                "income": "200000",
                "community": "BC",
                "gender": "MALE",
            },
        )
        assert res.status_code == 200
        html = res.get_data(as_text=True)

        def extract_card(label: str) -> str:
            start = html.find(f'aria-label="{label}"')
            assert start != -1
            end = html.find("</article>", start)
            assert end != -1
            return html[start:end]

        likely_card = extract_card("Likely Compact Scheme")
        assert likely_card.count("Unique overview sentence for likely scheme.") == 1
        assert "Scheme overview" in likely_card
        assert "More matched conditions (" in likely_card
        # First matched preview must not be repeated inside the disclosure list
        lead_match = re.search(r'<p class="evidence-lead">.*?<span>(.*?)</span>', likely_card, re.S)
        assert lead_match is not None
        assert likely_card.count(lead_match.group(1)) == 1
        assert "Rs. 5,000 stipend" in likely_card
        assert "Aadhaar card" in likely_card
        assert "Apply at district office" in likely_card
        assert assert_flat_balanced_details(likely_card) >= 3

        possible_card = extract_card("Possible Compact Scheme")
        assert possible_card.count("Unique overview sentence for possible scheme.") == 1
        assert "No specific eligibility conditions were confirmed from your profile." in possible_card
        assert "Needs confirmation" in possible_card
        assert "Other criteria not established in the available data (" in possible_card
        assert assert_flat_balanced_details(possible_card) >= 3


def test_phase_5_6c_user_friendly_explanations_and_escaping():
    """Phase 5.6C: verify presentation-only wording, dynamic qualifiers, escaping, and untouched API outputs."""
    from flask import render_template_string

    from app.models import Scheme

    app = create_app()
    app.config["RATELIMIT_ENABLED"] = False
    client = app.test_client()

    with app.app_context():
        rendered = render_template_string(
            '{% from "_scheme_card.html" import render_scheme_card %}{{ render_scheme_card(s, outcome) }}',
            outcome="possible",
            s={
                "name": "Explanation Test Scheme",
                "benefits": "Rs. 2,000",
                "matched_reasons": ["State matches (Tamil Nadu)"],
                "actionable_unknown_reasons": [
                    "Mentions levels: Postgraduate, PhD",
                    "Mentions levels: Undergraduate (applies to another person/beneficiary; confirm qualification)",
                    "Mentions levels: Graduate (education level inferred from age; confirm qualification)",
                    "Mentions levels: Undergraduate (requires additional academic/class qualification; confirm criteria)",
                    "Mentions levels: <img src=x onerror=alert(1)> "
                    "(requires additional academic/class qualification; confirm criteria)",
                    "Unrecognized custom note <script>alert(1)</script>",
                ],
                "informational_unknown_reasons": [
                    "Age criteria not specified in scheme data (UNKNOWN)",
                    "Income ceiling not specified in scheme data (UNKNOWN)",
                    "Category quota not specified in scheme data (UNKNOWN)",
                    "Student status requirement not specified in scheme data (UNKNOWN)",
                    "Mentions communities: BC, BCM",
                    "Mentions communities: <b>BC</b><script>alert(2)</script>",
                ],
                "rules_matched": 1,
                "relevance": "Low",
            },
        )

    assert "Benefits listed in this record" in rendered
    assert "Official Entitlements" not in rendered
    assert "Age requirements are not listed in this record." in rendered
    assert "An income limit is not listed in this record." in rendered
    assert "Category requirements are not listed in this record." in rendered
    assert "Student status requirements are not listed in this record." in rendered
    assert (
        "Education levels mentioned in the record: Postgraduate, PhD. Confirm the qualification requirement."
        in rendered
    )
    assert (
        "Education levels mentioned in the record: Undergraduate "
        "(applies to another person/beneficiary; confirm qualification)."
    ) in rendered
    assert (
        "Education levels mentioned in the record: Graduate (education level inferred from age; confirm qualification)."
    ) in rendered
    assert (
        "Education levels mentioned in the record: Undergraduate "
        "(requires additional academic/class qualification; confirm criteria)."
    ) in rendered
    assert (
        "Education levels mentioned in the record: &lt;img src=x onerror=alert(1)&gt; "
        "(requires additional academic/class qualification; confirm criteria)."
    ) in rendered
    assert "Communities mentioned in the record: BC, BCM. Confirm community eligibility." in rendered
    assert (
        "Communities mentioned in the record: &lt;b&gt;BC&lt;/b&gt;&lt;script&gt;alert(2)&lt;/script&gt;. "
        "Confirm community eligibility."
    ) in rendered
    assert "Unrecognized custom note &lt;script&gt;alert(1)&lt;/script&gt;" in rendered
    assert "<script>" not in rendered
    assert "<img " not in rendered

    # Verify Likely eligible HTML card and API outputs
    import re

    scheme = Scheme(
        id="explain-likely",
        name="Explain Likely",
        benefits="Rs. 1,000",
        min_age=18,
        max_income=300000,
        states=["All"],
        official_url="https://www.myscheme.gov.in/schemes/explain-likely",
    )
    with patch("app.routes.load_schemes", return_value=[scheme]):
        home = client.get("/")
        csrf_match = re.search(r'name="csrf_token"\s+value="([^"]+)"', home.get_data(as_text=True))
        assert csrf_match is not None
        html_res = client.post(
            "/",
            data={
                "csrf_token": csrf_match.group(1),
                "state": "Tamil Nadu",
                "age": "22",
                "income": "200000",
                "community": "BC",
                "gender": "MALE",
            },
        )
        assert html_res.status_code == 200
        html = html_res.get_data(as_text=True)
        card_start = html.find('aria-label="Explain Likely"')
        assert card_start != -1
        card_end = html.find("</article>", card_start)
        assert card_end != -1
        likely_card = html[card_start:card_end]
        assert "Likely eligible" in likely_card
        assert "Benefits listed in this record" in likely_card
        assert "Official Entitlements" not in likely_card
        assert "Student status requirements are not listed in this record." in likely_card
        assert "Student status requirement not specified in scheme data (UNKNOWN)" not in likely_card

        api_res = client.post(
            "/api/recommend",
            json={"state": "Tamil Nadu", "age": 22, "income": 200000, "community": "BC", "gender": "MALE"},
        )
        assert api_res.status_code == 200
        api_item = api_res.get_json()["eligible_schemes"][0]
        assert "Student status requirement not specified in scheme data (UNKNOWN)" in api_item["unknown_criteria"]
