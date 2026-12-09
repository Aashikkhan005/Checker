"""Comprehensive security test suite.

Validates defense-in-depth protections:
1. XSS prevention on untrusted scraped text (scripts stripped, entities unescaped).
2. Markdown table parsing with strict tag allow-list.
3. Malicious link neutralization (javascript: / data: / file: dropped).
4. Production SECRET_KEY enforcement and session cookie hardening.
5. Rate limiting with HTTP 429 responses on API and web forms.
6. HTTP security headers (CSP nonces, X-Content-Type-Options, X-Frame-Options).
7. Request body size limits (HTTP 413).
8. PII scrubbing from application log streams.
"""

from __future__ import annotations

import logging

import pytest
from flask import Flask

from app import create_app
from app.config import DEFAULT_DEV_SECRET, Config
from app.services.sanitizer import (
    decode_html_entities_stable,
    normalize_linebreaks,
    sanitize_markdown,
    sanitize_plain_text,
    sanitize_url,
)


@pytest.fixture
def sec_app() -> Flask:
    """Create test application instance configured for security verification."""
    cfg = Config(
        APP_ENV="testing",
        SECRET_KEY="test-security-suite-secret-key-12345",
        WTF_CSRF_ENABLED=False,  # disabled in test client fixture for direct endpoint testing
        RATE_LIMIT_DEFAULT="1000 per day",
        RATE_LIMIT_FORM="30 per minute",
        RATE_LIMIT_API="30 per minute",
    )
    return create_app(cfg)


@pytest.fixture
def client(sec_app: Flask):
    """Flask test client."""
    return sec_app.test_client()


# ---------------------------------------------------------------------------
# 1. Sanitizer & XSS Tests
# ---------------------------------------------------------------------------


def test_decode_html_entities_stable_multilevel() -> None:
    """Verify recursive unescaping resolves nested entities like &amp;amp;amp;."""
    raw = "&amp;amp;amp;lt;b&amp;amp;amp;gt;Hello&amp;amp;amp;lt;/b&amp;amp;amp;gt;"
    decoded = decode_html_entities_stable(raw)
    assert decoded == "<b>Hello</b>"


def test_normalize_linebreaks_variants() -> None:
    """Verify all <br> variations are normalized to newlines."""
    text = "Line 1<br>Line 2<br/>Line 3<br />Line 4<BR>Line 5"
    normalized = normalize_linebreaks(text)
    assert normalized == "Line 1\nLine 2\nLine 3\nLine 4\nLine 5"


def test_sanitize_markdown_strips_scripts_and_event_handlers() -> None:
    """Verify script tags, iframes, and inline event handlers are neutralized."""
    malicious_inputs = [
        "<script>alert('XSS')</script>Hello",
        '<img src="x" onerror="alert(1)">Image description',
        '<a href="javascript:alert(1)">Click Me</a>',
        '<iframe src="https://attacker.com"></iframe>Injected',
        '<p onclick="steal()">Clickable text</p>',
    ]
    for raw in malicious_inputs:
        cleaned = sanitize_markdown(raw)
        assert "<script>" not in cleaned.lower()
        assert "onerror" not in cleaned.lower()
        assert "javascript:" not in cleaned.lower()
        assert "<iframe>" not in cleaned.lower()
        assert "onclick" not in cleaned.lower()


def test_sanitize_markdown_preserves_tables_and_formatting() -> None:
    """Verify markdown tables, strong, lists, and safe links are cleanly preserved."""
    md_sample = (
        "### Key Entitlements\n\n"
        "Here are the **official benefits**:\n\n"
        "| Component | Amount (₹) |\n"
        "| :--- | :--- |\n"
        "| Tuition Fee | 50,000 |\n"
        "| Maintenance | 12,000 |\n\n"
        "- Document 1\n"
        "- Document 2\n\n"
        "Visit [Official Portal](https://myscheme.gov.in) for details."
    )
    cleaned = sanitize_markdown(md_sample)

    assert "<table>" in cleaned
    assert "<thead>" in cleaned
    assert "<tbody>" in cleaned
    assert "<th>Component</th>" in cleaned
    assert "<td>50,000</td>" in cleaned
    assert "<strong>official benefits</strong>" in cleaned
    assert "<ul>" in cleaned
    assert "<li>Document 1</li>" in cleaned
    assert '<a href="https://myscheme.gov.in">Official Portal</a>' in cleaned


def test_sanitize_plain_text_strips_all_tags() -> None:
    """Verify sanitize_plain_text strips all tags leaving clean text."""
    raw = "<p>Some <strong>bold</strong> text with <a href='https://example.com'>link</a> &amp; symbols.</p>"
    cleaned = sanitize_plain_text(raw)
    assert cleaned == "Some bold text with link & symbols."


# ---------------------------------------------------------------------------
# 2. URL Sanitization Tests
# ---------------------------------------------------------------------------


def test_sanitize_url_accepts_valid_http_and_https() -> None:
    """Verify valid http/https URLs are preserved."""
    assert sanitize_url("https://myscheme.gov.in/scheme") == "https://myscheme.gov.in/scheme"
    assert sanitize_url("http://example.org/path?q=1") == "http://example.org/path?q=1"


def test_sanitize_url_drops_dangerous_and_malformed_protocols() -> None:
    """Verify javascript:, data:, file:, and malformed URIs are discarded."""
    dangerous = [
        "javascript:alert(document.cookie)",
        "JAVASCRIPT:alert(1)",
        "data:text/html,<script>alert(1)</script>",
        "file:///etc/passwd",
        "vbscript:msgbox",
        "about:blank",
        "",
        "   ",
        None,
        "not-a-url",
    ]
    for url in dangerous:
        assert sanitize_url(url) is None  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# 3. Production Config & Secret Key Guard
# ---------------------------------------------------------------------------


def test_production_guard_refuses_default_secret_key() -> None:
    """Verify create_app refuses to start in production without a custom secret key."""
    prod_insecure_cfg = Config(
        APP_ENV="production",
        SECRET_KEY=DEFAULT_DEV_SECRET,
    )
    with pytest.raises(RuntimeError, match="Application running in production"):
        create_app(prod_insecure_cfg)


def test_production_guard_permits_strong_secret_key() -> None:
    """Verify create_app succeeds in production with a custom secret key."""
    prod_secure_cfg = Config(
        APP_ENV="production",
        SECRET_KEY="c2VjdXJlLXJhbmRvbS1zdHJvbmcta2V5LTMyLWNoYXJzLW1pbg==",
    )
    app = create_app(prod_secure_cfg)
    assert app.config["SECRET_KEY"] == "c2VjdXJlLXJhbmRvbS1zdHJvbmcta2V5LTMyLWNoYXJzLW1pbg=="
    assert app.config["SESSION_COOKIE_SECURE"] is True
    assert app.config["SESSION_COOKIE_HTTPONLY"] is True
    assert app.config["SESSION_COOKIE_SAMESITE"] == "Lax"


# ---------------------------------------------------------------------------
# 4. HTTP Security Headers & CSP Nonce Tests
# ---------------------------------------------------------------------------


def test_security_headers_present_on_response(client) -> None:
    """Verify Talisman injects CSP, X-Content-Type-Options, X-Frame-Options, and Permissions-Policy."""
    res = client.get("/")
    assert res.status_code == 200

    headers = res.headers
    assert "Content-Security-Policy" in headers
    csp = headers["Content-Security-Policy"]

    # Verify script-src has 'self' and nonce, but NO unsafe-inline
    assert "script-src 'self' 'nonce-" in csp
    assert "'unsafe-inline'" not in csp.split("script-src")[1].split(";")[0]

    # Verify frame-ancestors 'none' and other security headers
    assert "frame-ancestors 'none'" in csp
    assert headers.get("X-Content-Type-Options") == "nosniff"
    assert headers.get("X-Frame-Options") == "DENY"
    assert headers.get("Referrer-Policy") == "strict-origin-when-cross-origin"

    # Verify Permissions-Policy is set explicitly without unrecognised browsing-topics
    perm_policy = headers.get("Permissions-Policy", "")
    assert "geolocation=()" in perm_policy
    assert "camera=()" in perm_policy
    assert "microphone=()" in perm_policy
    assert "browsing-topics" not in perm_policy


def test_csp_header_contains_no_external_hosts(client) -> None:
    """Verify CSP header strictly restricts all directives to 'self' with zero external CDNs or hosts."""
    res = client.get("/")
    assert res.status_code == 200

    csp = res.headers.get("Content-Security-Policy", "")
    assert csp, "Content-Security-Policy header is missing"

    # Ensure no external hosts or protocol prefixes exist anywhere in the policy
    assert "cdn.jsdelivr.net" not in csp
    assert "http://" not in csp
    assert "https://" not in csp

    # Ensure style-src, font-src, connect-src only permit 'self'
    for directive in csp.split(";"):
        directive = directive.strip()
        if not directive:
            continue
        parts = directive.split()
        name, sources = parts[0], parts[1:]
        if name in ("style-src", "font-src", "connect-src"):
            assert sources == ["'self'"], f"Directive {name} allows non-self source: {sources}"
        elif name == "script-src":
            for src in sources:
                assert src == "'self'" or src.startswith("'nonce-"), f"script-src has disallowed source: {src}"


def test_rendered_results_page_contains_no_inline_style_attributes(client) -> None:
    """Verify rendered results page and home page contain no inline ' style=' attributes."""
    # 1. Check home page
    res_get = client.get("/")
    assert res_get.status_code == 200
    html_get = res_get.data.decode().lower()
    assert " style=" not in html_get
    assert "style =" not in html_get

    # 2. Check search results page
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
    assert res_post.status_code == 200
    html_post = res_post.data.decode().lower()
    assert " style=" not in html_post
    assert "style =" not in html_post


# ---------------------------------------------------------------------------
# 5. Rate Limiting Tests (30 requests/minute)
# ---------------------------------------------------------------------------


def test_rate_limiting_on_api_recommend(sec_app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify exceeding 30 requests/minute on /api/recommend returns HTTP 429."""
    from app.models import Scheme

    dummy_schemes = [
        Scheme(id="s1", name="Scheme 1", official_url="https://gov.in/1"),
        Scheme(id="s2", name="Scheme 2", official_url="https://gov.in/2"),
    ]
    monkeypatch.setattr("app.routes.load_schemes", lambda: dummy_schemes)

    test_client = sec_app.test_client()
    payload = {"query": "I am a 22 year old student, income 2 lakh, OBC"}

    # Execute requests up to the 30/minute limit
    for i in range(30):
        resp = test_client.post("/api/recommend", json=payload)
        assert resp.status_code == 200, f"Request {i + 1} failed with status {resp.status_code}"

    # 31st request must trigger HTTP 429
    rate_limited_resp = test_client.post("/api/recommend", json=payload)
    assert rate_limited_resp.status_code == 429
    data = rate_limited_resp.get_json()
    assert data["error"] == "Too Many Requests"
    assert "30 requests per minute" in data["message"]


# ---------------------------------------------------------------------------
# 6. Request Body Size Limits (MAX_CONTENT_LENGTH)
# ---------------------------------------------------------------------------


def test_request_entity_too_large_returns_413(sec_app: Flask) -> None:
    """Verify submitting a request body exceeding 1 MB triggers HTTP 413."""
    client = sec_app.test_client()
    # 1.5 MB oversized string
    large_query = "A" * (1024 * 1024 + 500_000)
    res = client.post(
        "/api/recommend",
        data=large_query,
        headers={"Content-Type": "application/json"},
    )
    assert res.status_code == 413
    data = res.get_json()
    assert data["error"] == "Payload Too Large"


# ---------------------------------------------------------------------------
# 7. PII Logging Scrubbing Test
# ---------------------------------------------------------------------------


def test_logs_do_not_contain_user_pii(client, caplog) -> None:
    """Verify citizen age, income, and category are never logged in plain text."""
    with caplog.at_level(logging.INFO, logger="scheme_finder.routes"):
        client.post(
            "/",
            data={
                "form_type": "structured",
                "age": "24",
                "income": "240000",
                "category": "OBC",
                "student": "true",
                "gender": "FEMALE",
                "state": "Maharashtra",
            },
        )

    log_messages = [record.message for record in caplog.records]
    full_log_text = " ".join(log_messages)

    # Sensitive personal inputs should NOT appear in log output
    assert "age=24" not in full_log_text
    assert "inc=240000" not in full_log_text
    assert "cat=OBC" not in full_log_text
    assert "Evaluation complete:" in full_log_text


def test_pagination_posts_profile_with_csrf(sec_app, monkeypatch):
    import html
    import re

    from app.models import Scheme

    sec_app.config["WTF_CSRF_ENABLED"] = True
    schemes = [Scheme(id=f"grant-{i}", name=f"Grant {i}", min_age=18, max_income=900000) for i in range(45)] + [
        Scheme(id=f"possible-{i}", name=f"Possible {i}") for i in range(45)
    ]
    monkeypatch.setattr("app.routes.load_schemes", lambda: schemes)
    client = sec_app.test_client()
    landing = client.get("/").get_data(as_text=True)
    token = re.search(r'name="csrf_token" value="([^"]+)"', landing)[1]
    payload = {
        "csrf_token": token,
        "form_type": "prefill",
        "details": "I am 22 years old male from Tamil Nadu, BC community, income 876543. privacy_marker_25",
    }
    response = client.post("/", data=payload)
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    assert response.headers["Referrer-Policy"] == "no-referrer"
    markup = response.get_data(as_text=True)
    urls = re.findall(r'(?:href|action)="([^"]*)"', markup)
    assert all("?" not in url for url in urls)
    assert all("876543" not in url and "privacy_marker_25" not in url for url in urls)
    cookie = client.get_cookie("session")
    session_data = sec_app.session_interface.get_signing_serializer(sec_app).loads(cookie.value)
    assert set(session_data) == {"csrf_token"}

    forms = re.findall(r'<form method="POST" action="/">([\s\S]*?)</form>', markup)
    pagers = [body for body in forms if 'name="page_possible"' in body]
    assert len(pagers) == 2
    for body in pagers:
        fields = {name: html.unescape(value) for name, value in re.findall(r'name="([^"]+)" value="([^"]*)"', body)}
        assert fields["details"] == payload["details"]
        missing_csrf = {key: value for key, value in fields.items() if key != "csrf_token"}
        assert client.post("/", data=missing_csrf).status_code == 400
        page = client.post("/", data=fields)
        assert page.status_code == 200
        assert "Showing 21-40 of 45" in page.get_data(as_text=True)
        assert page.headers["Cache-Control"] == "no-store"


def test_legacy_profile_urls_redirect_without_evaluation(client, monkeypatch):
    def forbidden():
        pytest.fail("Legacy URL must not evaluate a profile")

    monkeypatch.setattr("app.routes.load_schemes", forbidden)
    response = client.get("/?income=876543&community=BC&disability=yes&details=privacy_marker_25")
    assert response.status_code == 303
    assert response.headers["Location"] == "/"
    assert response.headers["Cache-Control"] == "no-store"


def test_invalid_api_profile_not_logged_or_echoed(client, caplog):
    marker = "privacy_marker_25"
    with caplog.at_level(logging.WARNING):
        response = client.post("/api/recommend", json={"income": marker, "community": marker * 10})
    assert response.status_code == 400
    assert marker not in response.get_data(as_text=True)
    assert marker not in caplog.text
    assert response.get_json()["details"][0]["loc"] == ["income"]
    assert response.headers["Cache-Control"] == "no-store"
