#!/usr/bin/env python3
"""Lightweight dataset quality validation script for government schemes."""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

MANDATORY_FIELDS = ("id", "name", "description", "eligibility_text", "official_url")
VALID_GENDERS = {"all", "male", "female", "other"}
VALID_RESIDENCES = {None, "both", "rural", "urban"}


def _is_valid_http_url(url: Any) -> bool:
    if not isinstance(url, str) or not url.strip():
        return False
    parsed = urlparse(url.strip())
    return parsed.scheme in ("http", "https") and bool(parsed.netloc)


def validate_dataset(data_path: Path) -> dict[str, Any]:
    """Run lightweight quality checks across all scheme records without modifying data."""
    if not data_path.exists():
        raise FileNotFoundError(f"Dataset not found: {data_path}")

    with data_path.open("r", encoding="utf-8") as f:
        records = json.load(f)

    if not isinstance(records, list):
        raise ValueError(f"Expected a JSON list in {data_path}")

    id_counts: Counter[str] = Counter()
    name_counts: Counter[str] = Counter()

    missing_mandatory: list[tuple[str, list[str]]] = []
    invalid_urls: list[tuple[str, list[str]]] = []
    invalid_eligibility: list[tuple[str, list[str]]] = []
    missing_sources: list[tuple[str, list[str]]] = []
    unverified_count = 0

    for idx, item in enumerate(records):
        if not isinstance(item, dict):
            continue

        sid = str(item.get("id") or f"index-{idx}").strip()
        name = str(item.get("name") or "").strip()

        if item.get("id"):
            id_counts[str(item["id"]).strip()] += 1
        if name:
            name_counts[name.lower()] += 1

        # 1. Missing mandatory fields
        missing = [field for field in MANDATORY_FIELDS if not str(item.get(field) or "").strip()]
        if missing:
            missing_mandatory.append((sid, missing))

        # 2. Invalid URLs
        url_errs: list[str] = []
        official_url = item.get("official_url")
        if official_url and not _is_valid_http_url(official_url):
            url_errs.append(f"official_url={official_url!r}")
        apply_url = item.get("apply_url")
        if apply_url is not None and str(apply_url).strip() and not _is_valid_http_url(apply_url):
            url_errs.append(f"apply_url={apply_url!r}")
        if url_errs:
            invalid_urls.append((sid, url_errs))

        # 3. Invalid eligibility values
        elig_errs: list[str] = []
        min_age = item.get("min_age")
        max_age = item.get("max_age")
        max_income = item.get("max_income")
        gender = str(item.get("gender") or "all").strip().lower()
        residence = item.get("residence")
        if isinstance(residence, str):
            residence = residence.strip().lower() or None
        states = item.get("states")

        if min_age is not None and (not isinstance(min_age, int) or min_age < 0 or min_age > 120):
            elig_errs.append(f"min_age={min_age!r}")
        if max_age is not None and (not isinstance(max_age, int) or max_age < 0 or max_age > 120):
            elig_errs.append(f"max_age={max_age!r}")
        if isinstance(min_age, int) and isinstance(max_age, int) and max_age < min_age:
            elig_errs.append(f"max_age({max_age}) < min_age({min_age})")
        if max_income is not None and (not isinstance(max_income, (int, float)) or max_income < 0):
            elig_errs.append(f"max_income={max_income!r}")
        if gender not in VALID_GENDERS:
            elig_errs.append(f"gender={gender!r}")
        if residence not in VALID_RESIDENCES:
            elig_errs.append(f"residence={residence!r}")
        if not isinstance(states, list) or len(states) == 0:
            elig_errs.append("empty states")
        if elig_errs:
            invalid_eligibility.append((sid, elig_errs))

        # 4. Missing official sources
        src_errs: list[str] = []
        if not str(official_url or "").strip():
            src_errs.append("missing official_url")
        if not str(item.get("source") or "").strip():
            src_errs.append("missing source")
        if not str(item.get("ministry") or "").strip() and not str(item.get("department") or "").strip():
            src_errs.append("missing ministry/department")
        if src_errs:
            missing_sources.append((sid, src_errs))

        # 5. Unverified records
        if not bool(item.get("verified")) or not str(item.get("last_verified") or "").strip():
            unverified_count += 1

    duplicate_ids = {k: v for k, v in id_counts.items() if v > 1}
    duplicate_names = {k: v for k, v in name_counts.items() if v > 1}

    return {
        "total_records": len(records),
        "duplicate_ids": duplicate_ids,
        "duplicate_names": duplicate_names,
        "missing_mandatory": missing_mandatory,
        "invalid_urls": invalid_urls,
        "invalid_eligibility": invalid_eligibility,
        "missing_sources": missing_sources,
        "unverified_count": unverified_count,
    }


def print_report(report: dict[str, Any]) -> None:
    """Print a concise dataset quality report."""
    print("DATASET QUALITY REPORT")
    print("=" * 60)
    print(f"Total records            : {report['total_records']}")
    print(f"Duplicate IDs            : {len(report['duplicate_ids'])}")
    print(f"Duplicate names          : {len(report['duplicate_names'])}")
    print(f"Missing mandatory fields : {len(report['missing_mandatory'])}")
    print(f"Invalid URLs             : {len(report['invalid_urls'])}")
    print(f"Invalid eligibility vals : {len(report['invalid_eligibility'])}")
    print(f"Missing official sources : {len(report['missing_sources'])}")
    print(f"Unverified records       : {report['unverified_count']}")
    print("=" * 60)

    if report["duplicate_ids"]:
        print("Sample duplicate IDs:", list(report["duplicate_ids"].items())[:5])
    if report["duplicate_names"]:
        print("Sample duplicate names:", list(report["duplicate_names"].items())[:5])
    if report["missing_mandatory"]:
        print("Sample missing mandatory:", report["missing_mandatory"][:5])
    if report["invalid_urls"]:
        print("Sample invalid URLs:", report["invalid_urls"][:5])
    if report["invalid_eligibility"]:
        print("Sample invalid eligibility:", report["invalid_eligibility"][:5])
    if report["missing_sources"]:
        print("Sample missing sources:", report["missing_sources"][:5])


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for dataset quality validation."""
    parser = argparse.ArgumentParser(description="Validate government scheme dataset quality.")
    parser.add_argument(
        "--data-path",
        type=Path,
        default=Path("data/schemes.json"),
        help="Path to schemes JSON file (default: data/schemes.json)",
    )
    args = parser.parse_args(argv)
    report = validate_dataset(args.data_path)
    print_report(report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
