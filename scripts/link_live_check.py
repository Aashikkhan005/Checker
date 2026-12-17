#!/usr/bin/env python3
"""Opt-in, bounded, SSRF-hardened live application-link checker for Checker 2.0.

By default, this script performs ZERO network requests. Live HTTP GET checks must
be explicitly enabled with --live, and are strictly bounded (default 10 URLs,
hard maximum 25 URLs per invocation).

Never modifies data/schemes.json, never suppresses UI links, and never marks a
200 OK destination as a verified application portal.
"""

from __future__ import annotations

import argparse
import datetime
import http.client
import ipaddress
import json
import math
import socket
import ssl
import sys
import time
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app import classify_apply_url  # noqa: E402
from app.services.sanitizer import sanitize_url  # noqa: E402
from scripts.link_inventory import normalize_url  # noqa: E402

DEFAULT_INPUT = ROOT_DIR / "data" / "schemes.json"
DEFAULT_OUTPUT = ROOT_DIR / "data" / "raw" / "link_live_check_report.json"

DEFAULT_MAX_URLS = 10
HARD_MAX_URLS = 25
DEFAULT_TIMEOUT_SECONDS = 8.0
MIN_TIMEOUT_SECONDS = 0.5
MAX_TIMEOUT_SECONDS = 30.0
DEFAULT_MAX_REDIRECTS = 5
MAX_REDIRECTS_HARD_LIMIT = 10
DEFAULT_DELAY_SECONDS = 0.5
MIN_LIVE_DELAY_SECONDS = 0.1
MAX_DELAY_SECONDS = 10.0
MAX_READ_BYTES = 1024

_REDIRECT_STATUSES = {301, 302, 303, 307, 308}


class UnsafeDestinationError(ValueError):
    """Raised when a URL or resolved IP fails SSRF/safety validation."""


@dataclass(frozen=True)
class FetchResult:
    """Bounded result of an HTTP GET probe."""

    status: str  # reachable | needs_review | inconclusive | unsafe_skipped
    http_status: int | None
    final_url: str | None
    content_type: str | None
    note: str


def _is_public_ip(ip_str: str) -> bool:
    """Return True only if ip_str is a globally routable public IP address."""
    try:
        addr = ipaddress.ip_address(ip_str)
    except ValueError:
        return False

    return not (
        addr.is_private
        or addr.is_loopback
        or addr.is_link_local
        or addr.is_multicast
        or addr.is_reserved
        or addr.is_unspecified
        or not addr.is_global
    )


def validate_and_resolve_url(url: str) -> tuple[str, str, int, str]:
    """Validate URL syntax/scheme/credentials and resolve DNS to a verified public IP.

    Returns:
        (scheme, hostname, port, pinned_ip)

    Raises:
        UnsafeDestinationError: If URL is malformed, uses non-HTTP(S), has embedded
            credentials, or resolves to any non-public IP.
        socket.gaierror: If DNS resolution fails.
    """
    safe = sanitize_url(url)
    if not safe:
        raise UnsafeDestinationError("Invalid or unsupported URL scheme")

    try:
        parsed = urlparse(safe)
        if parsed.username is not None or parsed.password is not None:
            raise UnsafeDestinationError("Embedded credentials in URL are not permitted")

        hostname = (parsed.hostname or "").strip().lower()
        if not hostname or hostname in ("localhost", "127.0.0.1", "0.0.0.0") or "." not in hostname:  # nosec B104
            raise UnsafeDestinationError(f"Disallowed or local hostname: {hostname!r}")

        try:
            ipaddress.ip_address(hostname)
        except ValueError:
            pass
        else:
            if not _is_public_ip(hostname):
                raise UnsafeDestinationError(f"Disallowed non-public IP literal: {hostname!r}")

        scheme = parsed.scheme.lower()
        port = parsed.port or (443 if scheme == "https" else 80)
    except UnsafeDestinationError:
        raise
    except ValueError as exc:
        raise UnsafeDestinationError(f"Malformed URL: {exc}") from exc

    addr_infos = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    if not addr_infos:
        raise UnsafeDestinationError(f"No DNS addresses resolved for {hostname}")

    resolved_ips: list[str] = []
    for info in addr_infos:
        ip_str = str(info[4][0])
        if not _is_public_ip(ip_str):
            raise UnsafeDestinationError(f"Resolved non-public IP {ip_str} for {hostname}")
        if ip_str not in resolved_ips:
            resolved_ips.append(ip_str)

    return scheme, hostname, port, resolved_ips[0]


class _PinnedHTTPConnection(http.client.HTTPConnection):
    """HTTPConnection that connects strictly to a pre-validated IP to prevent DNS rebinding."""

    def __init__(self, host: str, port: int, pinned_ip: str, timeout: float) -> None:
        super().__init__(host=host, port=port, timeout=timeout)
        self._pinned_ip = pinned_ip

    def connect(self) -> None:
        self.sock = socket.create_connection((self._pinned_ip, self.port), self.timeout)


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    """HTTPSConnection that connects to a pre-validated IP while preserving SNI and TLS cert verification."""

    def __init__(self, host: str, port: int, pinned_ip: str, timeout: float, context: ssl.SSLContext) -> None:
        super().__init__(host=host, port=port, timeout=timeout, context=context)
        self._pinned_ip = pinned_ip
        self._ssl_context = context

    def connect(self) -> None:
        raw_sock = socket.create_connection((self._pinned_ip, self.port), self.timeout)
        try:
            self.sock = self._ssl_context.wrap_socket(raw_sock, server_hostname=self.host)
        except Exception:
            raw_sock.close()
            raise


def _single_pinned_get(
    url: str,
    scheme: str,
    hostname: str,
    port: int,
    pinned_ip: str,
    timeout: float,
) -> tuple[int, str | None, str | None]:
    """Perform one bounded HTTP GET against a pinned public IP without sending cookies/auth."""
    parsed = urlparse(url)
    path = parsed.path or "/"
    if parsed.query:
        path = f"{path}?{parsed.query}"

    conn: http.client.HTTPConnection
    if scheme == "https":
        ctx = ssl.create_default_context()
        conn = _PinnedHTTPSConnection(hostname, port, pinned_ip, timeout=timeout, context=ctx)
    else:
        conn = _PinnedHTTPConnection(hostname, port, pinned_ip, timeout=timeout)

    try:
        conn.request("GET", path, headers={"User-Agent": "CheckerLinkAudit/1.0", "Accept": "*/*"})
        resp = conn.getresponse()
        try:
            # Read only a small prefix to avoid downloading large PDFs or payloads
            resp.read(MAX_READ_BYTES)
            location = resp.getheader("Location")
            content_type = resp.getheader("Content-Type")
            return resp.status, location, content_type
        finally:
            resp.close()
    finally:
        conn.close()


TransportFn = Callable[[str, str, str, int, str, float], tuple[int, str | None, str | None]]


def probe_url(
    url: str,
    *,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    max_redirects: int = DEFAULT_MAX_REDIRECTS,
    transport: TransportFn = _single_pinned_get,
) -> FetchResult:
    """Safely probe a single URL using bounded GET requests and strict redirect revalidation."""
    current_url = url
    visited: set[str] = set()

    for hop in range(max_redirects + 1):
        try:
            scheme, hostname, port, pinned_ip = validate_and_resolve_url(current_url)
        except UnsafeDestinationError as exc:
            return FetchResult(
                status="unsafe_skipped",
                http_status=None,
                final_url=None,
                content_type=None,
                note=str(exc),
            )
        except (socket.gaierror, TimeoutError, OSError) as exc:
            return FetchResult(
                status="inconclusive",
                http_status=None,
                final_url=current_url if hop > 0 else None,
                content_type=None,
                note=f"DNS/connection resolution inconclusive: {type(exc).__name__}",
            )

        try:
            status_code, location, content_type = transport(current_url, scheme, hostname, port, pinned_ip, timeout)
        except (TimeoutError, ssl.SSLError, socket.gaierror, http.client.HTTPException, OSError) as exc:
            return FetchResult(
                status="inconclusive",
                http_status=None,
                final_url=current_url if hop > 0 else None,
                content_type=None,
                note=f"Request inconclusive: {type(exc).__name__}",
            )

        if status_code in _REDIRECT_STATUSES and location:
            try:
                next_url = urljoin(current_url, location.strip())
            except ValueError as exc:
                return FetchResult(
                    status="unsafe_skipped",
                    http_status=status_code,
                    final_url=None,
                    content_type=content_type,
                    note=f"Malformed redirect URL: {exc}",
                )
            if next_url in visited or hop >= max_redirects:
                return FetchResult(
                    status="inconclusive",
                    http_status=status_code,
                    final_url=current_url,
                    content_type=content_type,
                    note="Redirect limit or loop encountered",
                )
            visited.add(current_url)
            current_url = next_url
            continue

        if 200 <= status_code < 300:
            return FetchResult(
                status="reachable",
                http_status=status_code,
                final_url=current_url,
                content_type=content_type,
                note="HTTP reachable (not independently verified as an active application portal)",
            )
        if status_code in (404, 410):
            return FetchResult(
                status="needs_review",
                http_status=status_code,
                final_url=current_url,
                content_type=content_type,
                note=f"HTTP {status_code} observed; requires human verification",
            )
        return FetchResult(
            status="inconclusive",
            http_status=status_code,
            final_url=current_url,
            content_type=content_type,
            note=f"Ambiguous or restricted HTTP status {status_code}",
        )

    return FetchResult(
        status="inconclusive",
        http_status=None,
        final_url=current_url,
        content_type=None,
        note="Redirect limit exceeded",
    )


def collect_url_groups(
    records: list[dict[str, Any]],
    scheme_ids_filter: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Collect all deduplicated apply_url groups directly from catalog records."""
    groups: dict[str, dict[str, Any]] = {}
    unsafe_groups: dict[str, list[str]] = defaultdict(list)

    for idx, item in enumerate(records):
        if not isinstance(item, dict):
            continue
        sid = str(item.get("id") or f"index-{idx}").strip()
        if scheme_ids_filter and sid not in scheme_ids_filter:
            continue

        raw_apply = item.get("apply_url")
        if not isinstance(raw_apply, str) or not raw_apply.strip():
            continue

        safe = sanitize_url(raw_apply.strip())
        if not safe:
            unsafe_groups[raw_apply].append(sid)
            continue

        norm = normalize_url(safe)
        if norm not in groups:
            groups[norm] = {
                "normalized_url": norm,
                "variant_scheme_ids": defaultdict(list),
                "scheme_ids": [],
                "url_type": classify_apply_url(safe),
            }
        groups[norm]["variant_scheme_ids"][raw_apply].append(sid)
        groups[norm]["scheme_ids"].append(sid)

    entries: list[dict[str, Any]] = []

    for raw_url, sids in sorted(unsafe_groups.items()):
        sorted_ids = sorted(set(sids))
        entries.append(
            {
                "original_url": raw_url,
                "original_url_variants": [
                    {"original_url": raw_url, "count": len(sorted_ids), "affected_scheme_ids": sorted_ids}
                ],
                "normalized_url": None,
                "affected_scheme_ids": sorted_ids,
                "affected_count": len(sorted_ids),
                "url_type": "unsafe",
            }
        )

    for norm, grp in groups.items():
        sorted_ids = sorted(set(grp["scheme_ids"]))
        variants = [
            {
                "original_url": orig,
                "count": len(v_sids),
                "affected_scheme_ids": sorted(set(v_sids)),
            }
            for orig, v_sids in sorted(grp["variant_scheme_ids"].items(), key=lambda kv: (-len(kv[1]), kv[0]))
        ]
        entries.append(
            {
                "original_url": variants[0]["original_url"],
                "original_url_variants": variants,
                "normalized_url": norm,
                "affected_scheme_ids": sorted_ids,
                "affected_count": len(sorted_ids),
                "url_type": grp["url_type"],
            }
        )

    entries.sort(
        key=lambda e: (
            0 if e["normalized_url"] is None else 1,
            -e["affected_count"],
            e["normalized_url"] or e["original_url"],
        )
    )
    return entries


def _validate_runtime_params(
    *,
    live: bool,
    max_urls: int,
    timeout: float,
    delay_seconds: float,
    max_redirects: int,
) -> None:
    """Validate bounded runtime parameters before any network or file write operation."""
    if not isinstance(max_urls, int) or isinstance(max_urls, bool) or max_urls < 1 or max_urls > HARD_MAX_URLS:
        raise ValueError(f"max_urls must be an integer between 1 and {HARD_MAX_URLS}, got {max_urls!r}")

    if (
        not isinstance(timeout, (int, float))
        or isinstance(timeout, bool)
        or not math.isfinite(timeout)
        or timeout < MIN_TIMEOUT_SECONDS
        or timeout > MAX_TIMEOUT_SECONDS
    ):
        raise ValueError(
            f"timeout must be a finite number between {MIN_TIMEOUT_SECONDS} and {MAX_TIMEOUT_SECONDS}, got {timeout!r}"
        )

    if (
        not isinstance(delay_seconds, (int, float))
        or isinstance(delay_seconds, bool)
        or not math.isfinite(delay_seconds)
        or delay_seconds < 0
        or delay_seconds > MAX_DELAY_SECONDS
    ):
        raise ValueError(
            f"delay_seconds must be a finite number between 0 and {MAX_DELAY_SECONDS}, got {delay_seconds!r}"
        )

    if live and delay_seconds < MIN_LIVE_DELAY_SECONDS:
        raise ValueError(
            f"delay_seconds must be at least {MIN_LIVE_DELAY_SECONDS}s in live mode, got {delay_seconds!r}"
        )

    if (
        not isinstance(max_redirects, int)
        or isinstance(max_redirects, bool)
        or max_redirects < 0
        or max_redirects > MAX_REDIRECTS_HARD_LIMIT
    ):
        raise ValueError(
            f"max_redirects must be an integer between 0 and {MAX_REDIRECTS_HARD_LIMIT}, got {max_redirects!r}"
        )


def _validate_output_path(input_path: Path, output_path: Path) -> Path:
    """Resolve canonical paths and prevent overwriting the input or default catalog."""
    resolved_input = input_path.resolve(strict=False)
    resolved_output = output_path.resolve(strict=False)
    resolved_default_catalog = DEFAULT_INPUT.resolve(strict=False)

    if resolved_output == resolved_input:
        raise ValueError(f"Refusing to overwrite input catalog path: {resolved_output}")
    if resolved_output == resolved_default_catalog:
        raise ValueError(f"Refusing to overwrite default catalog path: {resolved_output}")
    return resolved_output


def run_live_check(
    records: list[dict[str, Any]],
    *,
    live: bool = False,
    max_urls: int = DEFAULT_MAX_URLS,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    max_redirects: int = DEFAULT_MAX_REDIRECTS,
    delay_seconds: float = DEFAULT_DELAY_SECONDS,
    scheme_ids: set[str] | None = None,
    transport: TransportFn = _single_pinned_get,
) -> dict[str, Any]:
    """Run bounded opt-in live URL checks (or offline dry-run when live=False)."""
    _validate_runtime_params(
        live=live,
        max_urls=max_urls,
        timeout=timeout,
        delay_seconds=delay_seconds,
        max_redirects=max_redirects,
    )

    all_groups = collect_url_groups(records, scheme_ids_filter=scheme_ids)
    selected = all_groups[:max_urls]

    results: list[dict[str, Any]] = []
    status_counts: dict[str, int] = defaultdict(int)

    for idx, grp in enumerate(selected):
        checked_at = datetime.datetime.now(datetime.UTC).replace(microsecond=0).isoformat()
        if not live:
            item = {
                **grp,
                "status": "unverified",
                "http_status": None,
                "final_url": None,
                "content_type": None,
                "checked_at": None,
                "human_review_status": "pending",
                "note": "Dry-run mode (--live not set); no network request made",
            }
        else:
            if idx > 0 and delay_seconds > 0:
                time.sleep(delay_seconds)
            target = grp["normalized_url"] or grp["original_url"]
            fetch = probe_url(
                target,
                timeout=timeout,
                max_redirects=max_redirects,
                transport=transport,
            )
            item = {
                **grp,
                "status": fetch.status,
                "http_status": fetch.http_status,
                "final_url": fetch.final_url,
                "content_type": fetch.content_type,
                "checked_at": checked_at,
                "human_review_status": "pending",
                "note": fetch.note,
            }
        status_counts[item["status"]] += 1
        results.append(item)

    return {
        "live_checking_enabled": live,
        "max_urls_cap": max_urls,
        "total_candidate_groups": len(all_groups),
        "checked_count": len(results),
        "status_counts": dict(sorted(status_counts.items())),
        "results": results,
    }


def main(argv: list[str] | None = None) -> int:
    """CLI entry point for opt-in live URL checking."""
    parser = argparse.ArgumentParser(
        description="Opt-in, SSRF-hardened live application-link checker (offline by default)."
    )
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT, help="Path to schemes.json catalog")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT, help="Path to write JSON report")
    parser.add_argument("--live", action="store_true", help="Explicitly enable bounded live HTTP GET checks")
    parser.add_argument(
        "--max-urls",
        type=int,
        default=DEFAULT_MAX_URLS,
        help=f"Maximum unique URLs to check (default {DEFAULT_MAX_URLS}, hard max {HARD_MAX_URLS})",
    )
    parser.add_argument(
        "--timeout", type=float, default=DEFAULT_TIMEOUT_SECONDS, help="Request timeout in seconds (default 8.0)"
    )
    parser.add_argument("--delay", type=float, default=DEFAULT_DELAY_SECONDS, help="Delay between requests in seconds")
    parser.add_argument(
        "--max-redirects",
        type=int,
        default=DEFAULT_MAX_REDIRECTS,
        help=f"Maximum redirects per URL (default {DEFAULT_MAX_REDIRECTS}, max {MAX_REDIRECTS_HARD_LIMIT})",
    )
    parser.add_argument("--scheme-id", action="append", default=None, help="Filter to specific scheme ID(s)")
    args = parser.parse_args(argv)

    try:
        _validate_runtime_params(
            live=args.live,
            max_urls=args.max_urls,
            timeout=args.timeout,
            delay_seconds=args.delay,
            max_redirects=args.max_redirects,
        )
        safe_output = _validate_output_path(args.input, args.output)
    except ValueError as exc:
        parser.error(str(exc))

    with args.input.open("r", encoding="utf-8") as f:
        records = json.load(f)
    if not isinstance(records, list):
        raise ValueError(f"Expected JSON list in {args.input}")

    scheme_filter = set(args.scheme_id) if args.scheme_id else None
    report = run_live_check(
        records,
        live=args.live,
        max_urls=args.max_urls,
        timeout=args.timeout,
        max_redirects=args.max_redirects,
        delay_seconds=args.delay,
        scheme_ids=scheme_filter,
    )
    safe_output.parent.mkdir(parents=True, exist_ok=True)
    with safe_output.open("w", encoding="utf-8") as f:
        json.dump(report, f, indent=2, ensure_ascii=False)
        f.write("\n")

    print(
        f"Live check ({'LIVE' if args.live else 'DRY-RUN'}): "
        f"processed {report['checked_count']}/{report['total_candidate_groups']} groups -> {safe_output}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
