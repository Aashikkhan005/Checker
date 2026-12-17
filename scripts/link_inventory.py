#!/usr/bin/env python3
"""Offline application-link inventory and review queue generator for Checker 2.0.

Safely inventories apply_url and official_url metadata in data/schemes.json without
making any network requests or modifying the source catalog.

Produces aggregated statistics and a deterministic, bounded review queue under
an ignored output path (default: data/raw/link_inventory_report.json).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any
from urllib.parse import urlparse, urlunparse

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app import classify_apply_url  # noqa: E402
from app.services.sanitizer import sanitize_url  # noqa: E402

DEFAULT_INPUT = ROOT_DIR / "data" / "schemes.json"
DEFAULT_OUTPUT = ROOT_DIR / "data" / "raw" / "link_inventory_report.json"

# Explicit, reviewable heuristic for generic directory / citizen-charter URLs.
# Matching this heuristic flags a URL for human review; it never implies the link is broken.
_GENERIC_DIRECTORY_PATH_RE = re.compile(
    r"(?:^/$|/(?:schemeatoz|index|home|default|schemes)\.(?:aspx?|php|html?)$|"
    r"citizen[_-]?charter|_cc_\d{4})",
    re.IGNORECASE,
)


def normalize_url(url: str) -> str:
    """Conservatively normalize a valid HTTP(S) URL without altering its destination.

    - Strips surrounding whitespace.
    - Lowercases scheme and netloc/hostname.
    - Normalizes an empty path to '/' so root URLs with/without trailing slash group together.
    - Preserves path case, query parameters, and fragments verbatim.
    """
    parsed = urlparse(url.strip())
    scheme = parsed.scheme.lower()
    netloc = parsed.netloc.lower()
    path = parsed.path or "/"
    return urlunparse((scheme, netloc, path, parsed.params, parsed.query, parsed.fragment))


def is_generic_directory_url(url: str) -> bool:
    """Return True when a valid URL matches explicit generic-directory/charter heuristics."""
    parsed = urlparse(url.strip())
    path = parsed.path or "/"
    return bool(_GENERIC_DIRECTORY_PATH_RE.search(path))


def _is_valid_host(url: str) -> bool:
    parsed = urlparse(url.strip())
    host = (parsed.hostname or "").lower()
    if not host or host in ("localhost", "127.0.0.1", "0.0.0.0"):  # nosec B104
        return False
    return "." in host


def _suggested_action(reasons: list[str]) -> str:
    if "malformed_or_unsafe_url" in reasons:
        return "Inspect malformed or unsafe URL and replace only with an officially verified URL."
    if "missing_apply_url" in reasons:
        return "Check official_url to confirm whether a dedicated application URL or form exists."
    if "pdf_destination" in reasons and "duplicate_apply_url" in reasons:
        return "Verify live HTTP status and confirm whether this shared PDF is an application form or citizen charter."
    if "pdf_destination" in reasons:
        return "Verify live HTTP status and confirm whether the PDF is a fillable form or informational document."
    if "generic_directory_heuristic" in reasons or "duplicate_apply_url" in reasons:
        return "Confirm whether a scheme-specific application page exists instead of a shared or generic portal."
    return "Verify live HTTP status against official department sources."


def build_link_inventory(records: list[dict[str, Any]], queue_limit: int | None = 500) -> dict[str, Any]:
    """Build deterministic offline link statistics and a prioritized review queue."""
    total_schemes = 0
    nonempty_apply = 0
    missing_apply_ids: list[str] = []
    nonempty_official = 0
    missing_official_ids: list[str] = []

    malformed_by_raw: dict[str, list[str]] = defaultdict(list)
    valid_groups: dict[str, dict[str, Any]] = {}
    domain_counts: Counter[str] = Counter()
    pdf_count = 0
    generic_dir_count = 0

    for idx, item in enumerate(records):
        if not isinstance(item, dict):
            continue
        total_schemes += 1
        sid = str(item.get("id") or f"index-{idx}").strip()

        raw_official = item.get("official_url")
        if isinstance(raw_official, str) and raw_official.strip():
            nonempty_official += 1
        else:
            missing_official_ids.append(sid)

        raw_apply = item.get("apply_url")
        if not isinstance(raw_apply, str) or not raw_apply.strip():
            missing_apply_ids.append(sid)
            continue

        nonempty_apply += 1
        raw_trimmed = raw_apply.strip()
        safe = sanitize_url(raw_trimmed)
        if not safe or not _is_valid_host(safe):
            malformed_by_raw[raw_trimmed].append(sid)
            continue

        norm = normalize_url(safe)
        host = (urlparse(safe).hostname or "").lower()
        domain_counts[host] += 1

        is_pdf = classify_apply_url(safe) == "pdf"
        is_generic = is_generic_directory_url(safe)
        if is_pdf:
            pdf_count += 1
        if is_generic:
            generic_dir_count += 1

        if norm not in valid_groups:
            valid_groups[norm] = {
                "variant_scheme_ids": defaultdict(list),
                "scheme_ids": [],
                "is_pdf": is_pdf,
                "is_generic": is_generic,
            }
        valid_groups[norm]["variant_scheme_ids"][raw_apply].append(sid)
        valid_groups[norm]["scheme_ids"].append(sid)

    shared_groups = [g for g in valid_groups.values() if len(g["scheme_ids"]) > 1]
    shared_record_count = sum(len(g["scheme_ids"]) for g in shared_groups)

    queue_entries: list[dict[str, Any]] = []

    # 1. Malformed or unsafe URLs
    for raw_url, sids in sorted(malformed_by_raw.items()):
        sorted_ids = sorted(set(sids))
        reasons = ["malformed_or_unsafe_url"]
        queue_entries.append(
            {
                "original_url": raw_url,
                "normalized_url": None,
                "affected_scheme_ids": sorted_ids,
                "affected_count": len(sorted_ids),
                "reasons": reasons,
                "evidence_source": "offline_catalog_inventory",
                "verification_status": "unverified",
                "last_checked": None,
                "http_status": None,
                "suggested_action": _suggested_action(reasons),
                "_priority": 0,
            }
        )

    # 2. Missing apply_url records (grouped into one entry if any)
    if missing_apply_ids:
        sorted_missing = sorted(set(missing_apply_ids))
        reasons = ["missing_apply_url"]
        queue_entries.append(
            {
                "original_url": None,
                "normalized_url": None,
                "affected_scheme_ids": sorted_missing,
                "affected_count": len(sorted_missing),
                "reasons": reasons,
                "evidence_source": "offline_catalog_inventory",
                "verification_status": "unverified",
                "last_checked": None,
                "http_status": None,
                "suggested_action": _suggested_action(reasons),
                "_priority": 1,
            }
        )

    # 3. Valid URLs flagged for duplicate, PDF, or generic-directory review
    for norm, grp in valid_groups.items():
        sorted_ids = sorted(set(grp["scheme_ids"]))
        reasons: list[str] = []
        if len(sorted_ids) > 1:
            reasons.append("duplicate_apply_url")
        if grp["is_pdf"]:
            reasons.append("pdf_destination")
        if grp["is_generic"]:
            reasons.append("generic_directory_heuristic")
        if not reasons:
            continue

        reasons.sort()
        variants = [
            {
                "original_url": orig,
                "count": len(v_sids),
                "affected_scheme_ids": sorted(set(v_sids)),
            }
            for orig, v_sids in sorted(
                grp["variant_scheme_ids"].items(),
                key=lambda kv: (-len(kv[1]), kv[0]),
            )
        ]
        primary_original = variants[0]["original_url"]
        queue_entries.append(
            {
                "original_url": primary_original,
                "original_url_variants": variants,
                "normalized_url": norm,
                "affected_scheme_ids": sorted_ids,
                "affected_count": len(sorted_ids),
                "reasons": reasons,
                "evidence_source": "offline_catalog_inventory",
                "verification_status": "unverified",
                "last_checked": None,
                "http_status": None,
                "suggested_action": _suggested_action(reasons),
                "_priority": 2,
            }
        )

    queue_entries.sort(
        key=lambda e: (
            e["_priority"],
            -e["affected_count"],
            e["original_url"] or "",
            e["affected_scheme_ids"][0] if e["affected_scheme_ids"] else "",
        )
    )
    for entry in queue_entries:
        entry.pop("_priority", None)

    total_queue_items = len(queue_entries)
    bounded_queue = queue_entries[:queue_limit] if queue_limit is not None else queue_entries

    return {
        "evidence_source": "offline_catalog_inventory",
        "statistics": {
            "total_schemes": total_schemes,
            "nonempty_apply_url": nonempty_apply,
            "missing_apply_url": len(missing_apply_ids),
            "malformed_or_unsafe_apply_url": sum(len(v) for v in malformed_by_raw.values()),
            "nonempty_official_url": nonempty_official,
            "missing_official_url": len(missing_official_ids),
            "unique_normalized_apply_urls": len(valid_groups),
            "pdf_apply_url_count": pdf_count,
            "shared_apply_url_groups": len(shared_groups),
            "shared_apply_url_records": shared_record_count,
            "generic_directory_candidates": generic_dir_count,
            "top_apply_domains": [
                {"domain": d, "count": c} for d, c in sorted(domain_counts.items(), key=lambda x: (-x[1], x[0]))[:15]
            ],
            "total_review_queue_entries": total_queue_items,
            "returned_review_queue_entries": len(bounded_queue),
        },
        "review_queue": bounded_queue,
    }


def generate_report(
    input_path: Path = DEFAULT_INPUT,
    output_path: Path = DEFAULT_OUTPUT,
    queue_limit: int | None = 500,
) -> dict[str, Any]:
    """Read catalog JSON without modifying it and write deterministic inventory report."""
    with input_path.open("r", encoding="utf-8") as f:
        records = json.load(f)
    if not isinstance(records, list):
        raise ValueError(f"Expected JSON list in {input_path}")

    report = build_link_inventory(records, queue_limit=queue_limit)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8") as f:
        json.dump(report, f, indent=2, ensure_ascii=False)
        f.write("\n")
    return report


def main(argv: list[str] | None = None) -> int:
    """CLI entry point for offline link inventory generation."""
    parser = argparse.ArgumentParser(description="Generate offline application-link inventory and review queue.")
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT, help="Path to schemes.json catalog")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT, help="Path to write JSON inventory report")
    parser.add_argument("--limit", type=int, default=500, help="Maximum review queue entries to write")
    args = parser.parse_args(argv)

    report = generate_report(input_path=args.input, output_path=args.output, queue_limit=args.limit)
    stats = report["statistics"]
    print(
        f"Inventory complete: {stats['total_schemes']} schemes | "
        f"{stats['nonempty_apply_url']} apply_url ({stats['unique_normalized_apply_urls']} unique) | "
        f"{stats['pdf_apply_url_count']} PDFs | {stats['shared_apply_url_groups']} shared groups | "
        f"{stats['returned_review_queue_entries']}/{stats['total_review_queue_entries']} queue entries -> {args.output}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
