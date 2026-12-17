"""Focused mocked tests for Phase 5.5D.3B opt-in live application link checker."""

from __future__ import annotations

import hashlib
import json
import socket
import ssl
from pathlib import Path
from unittest.mock import patch

import pytest

from scripts.link_live_check import (
    HARD_MAX_URLS,
    _PinnedHTTPSConnection,
    main,
    probe_url,
    run_live_check,
)


def _mock_public_dns(host: str, port: int, type: int = 0):
    """Deterministic public IP DNS resolution for mocked tests."""
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]


def test_network_disabled_by_default():
    """Default invocation (live=False) makes zero network or DNS calls."""
    records = [
        {"id": "s1", "apply_url": "https://scholarships.gov.in/apply"},
        {"id": "s2", "apply_url": "https://cms.tn.gov.in/doc.pdf"},
    ]
    with (
        patch("socket.getaddrinfo", side_effect=AssertionError("DNS must not run in default mode")),
        patch("socket.create_connection", side_effect=AssertionError("Socket must not open in default mode")),
    ):
        report = run_live_check(records, live=False)

    assert report["live_checking_enabled"] is False
    assert report["checked_count"] == 2
    assert all(r["status"] == "unverified" for r in report["results"])
    assert all(r["checked_at"] is None for r in report["results"])


def test_request_cap_and_deduplication_with_variants_and_determinism():
    """Verify hard cap (25), deduplication, original_url_variants, and deterministic ordering."""
    with pytest.raises(ValueError, match="max_urls"):
        run_live_check([], live=False, max_urls=HARD_MAX_URLS + 1)

    records = [
        {"id": "s-dup-1", "apply_url": "https://cms.tn.gov.in/doc.pdf"},
        {"id": "s-dup-2", "apply_url": "HTTPS://CMS.TN.GOV.IN/doc.pdf"},
    ] + [{"id": f"s-{i:02d}", "apply_url": f"https://example{i:02d}.gov.in/apply"} for i in range(15)]

    calls: list[str] = []

    def fake_transport(url, scheme, host, port, pinned_ip, timeout):
        calls.append(url)
        return 200, None, "text/html"

    with patch("socket.getaddrinfo", side_effect=_mock_public_dns), patch("time.sleep"):
        rep1 = run_live_check(records, live=True, max_urls=10, delay_seconds=0.1, transport=fake_transport)
        calls.clear()
        rep2 = run_live_check(
            list(reversed(records)), live=True, max_urls=10, delay_seconds=0.1, transport=fake_transport
        )

    assert len(calls) == 10
    assert rep1["checked_count"] == 10
    assert rep1["total_candidate_groups"] == 16  # 2 duplicates merged + 14 remaining (17 total - 1 merged)

    # First entry is the duplicate group with both variants & scheme IDs preserved
    first = rep1["results"][0]
    assert first["affected_scheme_ids"] == ["s-dup-1", "s-dup-2"]
    assert len(first["original_url_variants"]) == 2
    assert first["status"] == "reachable"
    assert "not independently verified" in first["note"]

    # Deterministic ordering across reversed input (ignoring varying checked_at timestamps)
    for item in rep1["results"] + rep2["results"]:
        item["checked_at"] = "FIXED"
    assert rep1 == rep2


def test_http_status_classifications():
    """Verify 200->reachable, 404/410->needs_review, 403/429/SSL/Timeout->inconclusive."""
    with patch("socket.getaddrinfo", side_effect=_mock_public_dns):
        r200 = probe_url(
            "https://example.gov.in/ok",
            transport=lambda *a: (200, None, "application/pdf"),
        )
        assert r200.status == "reachable"
        assert r200.http_status == 200
        assert r200.content_type == "application/pdf"

        for code in (404, 410):
            r_missing = probe_url(
                f"https://example.gov.in/{code}",
                transport=lambda *a, c=code: (c, None, "text/html"),
            )
            assert r_missing.status == "needs_review"
            assert r_missing.http_status == code

        for code in (403, 429, 503):
            r_inc = probe_url(
                f"https://example.gov.in/{code}",
                transport=lambda *a, c=code: (c, None, "text/html"),
            )
            assert r_inc.status == "inconclusive"
            assert r_inc.http_status == code

        def raise_ssl(*a):
            raise ssl.SSLError("cert error")

        def raise_timeout(*a):
            raise TimeoutError("timed out")

        assert probe_url("https://example.gov.in/ssl", transport=raise_ssl).status == "inconclusive"
        assert probe_url("https://example.gov.in/to", transport=raise_timeout).status == "inconclusive"


def test_redirects_and_ssrf_and_dns_rebinding_protection():
    """Verify redirect limits, unsafe/private/metadata IP rejection, and pinned-IP connection enforcement."""
    # 1. Unsafe scheme, embedded credentials, localhost
    for bad_url in (
        "javascript:alert(1)",
        "https://user:pass@example.gov.in/apply",
        "http://localhost/apply",
        "http://127.0.0.1/apply",
    ):
        assert probe_url(bad_url).status == "unsafe_skipped"

    # 2. Private / cloud metadata resolved IPs rejected before connection
    for bad_ip in ("127.0.0.1", "10.0.0.5", "169.254.169.254", "192.168.1.1", "::1"):
        with patch(
            "socket.getaddrinfo",
            return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", (bad_ip, 443))],
        ):
            res = probe_url("https://rebind.example.com/apply")
            assert res.status == "unsafe_skipped"

    # 3. Redirect to private/metadata IP is blocked on the redirect hop
    def redirect_to_metadata(url, scheme, host, port, pinned_ip, timeout):
        return 302, "http://169.254.169.254/latest/meta-data/", None

    with patch("socket.getaddrinfo", side_effect=_mock_public_dns):
        res_redir_bad = probe_url("https://example.gov.in/start", transport=redirect_to_metadata)
        assert res_redir_bad.status == "unsafe_skipped"

    # 4. Redirect loop / limit exceeded -> inconclusive
    def redirect_loop(url, scheme, host, port, pinned_ip, timeout):
        return 302, "https://example.gov.in/hop", None

    with patch("socket.getaddrinfo", side_effect=_mock_public_dns):
        res_loop = probe_url("https://example.gov.in/start", max_redirects=2, transport=redirect_loop)
        assert res_loop.status == "inconclusive"

    # 5. Valid redirect followed and final_url recorded
    def valid_redirect(url, scheme, host, port, pinned_ip, timeout):
        if url.endswith("/old"):
            return 301, "https://example.gov.in/new", None
        return 200, None, "text/html"

    with patch("socket.getaddrinfo", side_effect=_mock_public_dns):
        res_ok = probe_url("https://example.gov.in/old", transport=valid_redirect)
        assert res_ok.status == "reachable"
        assert res_ok.final_url == "https://example.gov.in/new"

    # 6. PinnedHTTPSConnection connects strictly to pinned_ip, never host (prevents DNS rebinding TOCTOU)
    ctx = ssl.create_default_context()
    conn = _PinnedHTTPSConnection("example.gov.in", 443, "93.184.216.34", timeout=5.0, context=ctx)
    with (
        patch("socket.create_connection") as mock_conn,
        patch.object(ctx, "wrap_socket", return_value=mock_conn.return_value) as mock_wrap,
    ):
        conn.connect()
        mock_conn.assert_called_once_with(("93.184.216.34", 443), 5.0)
        mock_wrap.assert_called_once()


def test_cli_does_not_modify_catalog(tmp_path: Path):
    """CLI dry-run writes report without modifying the source catalog."""
    src_path = tmp_path / "schemes.json"
    out_path = tmp_path / "live_report.json"
    src_path.write_text(
        json.dumps([{"id": "s1", "apply_url": "https://scholarships.gov.in"}]),
        encoding="utf-8",
    )
    before = hashlib.sha256(src_path.read_bytes()).hexdigest()

    rc = main(["--input", str(src_path), "--output", str(out_path)])
    assert rc == 0
    assert hashlib.sha256(src_path.read_bytes()).hexdigest() == before
    report = json.loads(out_path.read_text(encoding="utf-8"))
    assert report["live_checking_enabled"] is False
    assert report["results"][0]["status"] == "unverified"


def test_output_path_overwrite_protection(tmp_path: Path):
    """Reject identical input/output paths, symlink aliases, and default catalog targets without modifying files."""
    from scripts.link_live_check import DEFAULT_INPUT

    src_path = tmp_path / "custom_schemes.json"
    src_bytes = json.dumps([{"id": "s1", "apply_url": "https://scholarships.gov.in"}]).encode("utf-8")
    src_path.write_bytes(src_bytes)
    before_custom = hashlib.sha256(src_bytes).hexdigest()
    before_default = hashlib.sha256(DEFAULT_INPUT.read_bytes()).hexdigest()

    # 1. Identical input and output
    with pytest.raises(SystemExit) as exc1:
        main(["--input", str(src_path), "--output", str(src_path)])
    assert exc1.value.code != 0
    assert hashlib.sha256(src_path.read_bytes()).hexdigest() == before_custom

    # 2. Symlink alias pointing to input catalog
    symlink_out = tmp_path / "alias_schemes.json"
    symlink_out.symlink_to(src_path)
    with pytest.raises(SystemExit) as exc2:
        main(["--input", str(src_path), "--output", str(symlink_out)])
    assert exc2.value.code != 0
    assert hashlib.sha256(src_path.read_bytes()).hexdigest() == before_custom

    # 3. Output targeting default data/schemes.json via traversal even with custom --input
    traversal_default = DEFAULT_INPUT.parent / "raw" / ".." / "schemes.json"
    with pytest.raises(SystemExit) as exc3:
        main(["--input", str(src_path), "--output", str(traversal_default)])
    assert exc3.value.code != 0
    assert hashlib.sha256(DEFAULT_INPUT.read_bytes()).hexdigest() == before_default


def test_runtime_parameter_safety_and_malformed_ipv6():
    """Enforce bounds on timeout, delay_seconds, max_redirects, max_urls and safely skip malformed IPv6 URLs."""
    records = [{"id": "s1", "apply_url": "https://scholarships.gov.in"}]

    with patch("socket.getaddrinfo", side_effect=AssertionError("Network must not run on invalid params")):
        # Invalid timeout (negative, excessive, NaN, inf)
        for bad_timeout in (-1.0, 0.0, 0.1, 60.0, float("nan"), float("inf")):
            with pytest.raises(ValueError, match="timeout"):
                run_live_check(records, live=False, timeout=bad_timeout)

        # Invalid delay_seconds (negative, excessive, NaN, inf, and < min in live mode)
        for bad_delay in (-0.5, 25.0, float("nan"), float("inf")):
            with pytest.raises(ValueError, match="delay_seconds"):
                run_live_check(records, live=False, delay_seconds=bad_delay)
        with pytest.raises(ValueError, match="delay_seconds"):
            run_live_check(records, live=True, delay_seconds=0.0)

        # Invalid max_redirects
        for bad_redir in (-1, 11, True):
            with pytest.raises(ValueError, match="max_redirects"):
                run_live_check(records, live=False, max_redirects=bad_redir)

        # Invalid max_urls
        for bad_max in (0, 26, True):
            with pytest.raises(ValueError, match="max_urls"):
                run_live_check(records, live=False, max_urls=bad_max)

    # Malformed IPv6 URLs and malformed redirect destinations must not crash
    for bad_ipv6 in ("https://[::1", "https://[invalid-ipv6]/apply"):
        res = probe_url(bad_ipv6)
        assert res.status == "unsafe_skipped"

    def bad_redirect_transport(url, scheme, host, port, pinned_ip, timeout):
        return 302, "http://[::1", None

    with patch("socket.getaddrinfo", side_effect=_mock_public_dns):
        res_bad_redir = probe_url("https://example.gov.in/start", transport=bad_redirect_transport)
        assert res_bad_redir.status == "unsafe_skipped"
