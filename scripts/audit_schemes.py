#!/usr/bin/env python3
"""Audit script for government scheme data freshness and statutory compliance.

Scans scheme records in the data repository, validates schema integrity and
flags schemes whose verification date is older than 6 months (180 days).
Because last_verified is optional in imported data, unverified schemes are tracked
and reported separately rather than flagged as validation errors.
"""

from __future__ import annotations

import argparse
import datetime
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# Ensure project root is in sys.path when executed directly
ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from pydantic import ValidationError  # noqa: E402

from app.schemas import SchemeSchema  # noqa: E402


@dataclass
class SchemeAuditResult:
    """Audit evaluation for an individual scheme entry."""

    id: str
    name: str
    status: str
    last_verified: str | None
    age_days: int | None
    is_stale: bool
    is_unverified: bool
    is_closed: bool
    issues: list[str]


def audit_scheme(
    raw_scheme: dict[str, Any],
    max_age_days: int = 180,
    reference_date: datetime.date | None = None,
) -> SchemeAuditResult:
    """Audit a single scheme dictionary for freshness, active status, and schema compliance.

    Args:
        raw_scheme: Raw scheme dictionary loaded from JSON.
        max_age_days: Maximum allowable age in days before flagging as stale (default 180).
        reference_date: Optional reference date for testing (defaults to today).

    Returns:
        SchemeAuditResult detailing validity, age, staleness, and any issues.
    """
    ref_date = reference_date or datetime.date.today()
    scheme_id = str(raw_scheme.get("id") or raw_scheme.get("name", "unknown"))
    scheme_name = str(raw_scheme.get("name", "Unnamed Scheme"))
    status = str(raw_scheme.get("status", "active")).lower()
    last_verified_str = raw_scheme.get("last_verified")

    issues: list[str] = []

    # 1. Schema Validation Check
    try:
        SchemeSchema.model_validate(raw_scheme)
    except ValidationError as e:
        for err in e.errors():
            loc = ".".join(str(p) for p in err.get("loc", []))
            msg = err.get("msg", "invalid")
            issues.append(f"Validation error at '{loc}': {msg}")

    # 2. Status Check
    is_closed = status == "closed"
    if is_closed:
        issues.append("Scheme status is marked as 'closed' / inactive")

    # 3. Staleness & Verification Check
    age_days: int | None = None
    is_stale = False
    is_unverified = False

    if not last_verified_str:
        # last_verified is optional in imported datasets
        is_unverified = True
    else:
        try:
            verified_date = datetime.date.fromisoformat(str(last_verified_str).strip())
            age_days = (ref_date - verified_date).days
            if age_days < 0:
                issues.append(f"Verification date '{last_verified_str}' is in the future")
            elif age_days > max_age_days:
                is_stale = True
                issues.append(
                    f"Verification date '{last_verified_str}' is {age_days} days old (> {max_age_days} days / ~6 months)"
                )
        except ValueError:
            issues.append(f"Invalid date format for 'last_verified': '{last_verified_str}'")

    return SchemeAuditResult(
        id=scheme_id,
        name=scheme_name,
        status=status,
        last_verified=str(last_verified_str) if last_verified_str else None,
        age_days=age_days,
        is_stale=is_stale,
        is_unverified=is_unverified,
        is_closed=is_closed,
        issues=issues,
    )


def audit_schemes_file(
    file_path: Path,
    max_age_days: int = 180,
    reference_date: datetime.date | None = None,
) -> tuple[list[SchemeAuditResult], dict[str, int]]:
    """Audit all schemes contained in a target JSON file.

    Args:
        file_path: Path to the JSON file containing schemes.
        max_age_days: Maximum allowable age in days before flagging as stale.
        reference_date: Optional reference date for staleness evaluation.

    Returns:
        Tuple of (list of audit results, summary statistics dict).
    """
    if not file_path.exists():
        raise FileNotFoundError(f"Schemes file not found: {file_path}")

    with file_path.open("r", encoding="utf-8") as f:
        data = json.load(f)

    if not isinstance(data, list):
        raise ValueError(f"Expected a JSON list of schemes in {file_path}")

    results = [audit_scheme(item, max_age_days=max_age_days, reference_date=reference_date) for item in data]

    summary = {
        "total": len(results),
        "valid_and_fresh": sum(
            1 for r in results if not r.issues and not r.is_stale and not r.is_closed and not r.is_unverified
        ),
        "unverified": sum(1 for r in results if r.is_unverified),
        "stale": sum(1 for r in results if r.is_stale),
        "closed": sum(1 for r in results if r.is_closed),
        "with_issues": sum(1 for r in results if r.issues),
    }

    return results, summary


def print_audit_report(results: list[SchemeAuditResult], summary: dict[str, int], max_age_days: int) -> None:
    """Render a formatted terminal report of audit findings."""
    print("=" * 80)
    print("          AI GOVERNMENT SCHEME FINDER - DATA AUDIT & FRESHNESS REPORT")
    print("=" * 80)
    print(f"Max Allowable Verification Age: {max_age_days} days (~6 months)\n")

    header_fmt = "{:<32} {:<10} {:<14} {:<10} {:<12}"
    print(header_fmt.format("Scheme ID", "Status", "Last Verified", "Age (days)", "Audit Result"))
    print("-" * 80)

    # Print first 20 records or any records with issues/staleness
    sample_records = [r for r in results if r.issues or r.is_stale][:25]
    if not sample_records:
        sample_records = results[:10]

    for r in sample_records:
        age_str = str(r.age_days) if r.age_days is not None else "N/A"
        date_str = r.last_verified or "Unverified"

        if not r.issues and not r.is_stale:
            verdict = "[PASS] Fresh" if not r.is_unverified else "[INFO] Unverified"
        elif r.is_stale and not r.is_closed:
            verdict = "[WARN] Stale"
        elif r.is_closed:
            verdict = "[WARN] Closed"
        else:
            verdict = "[FAIL] Invalid"

        print(header_fmt.format(r.id[:30], r.status[:8], date_str[:12], age_str[:8], verdict))
        if r.issues:
            for issue in r.issues:
                print(f"    -> {issue}")

    if len(results) > len(sample_records):
        print(f"... and {len(results) - len(sample_records)} additional schemes in catalog.")

    print("-" * 80)
    print("SUMMARY AUDIT METRICS:")
    print(f"  Total Catalog Schemes : {summary['total']}")
    print(f"  Fresh & Verified      : {summary['valid_and_fresh']}")
    print(f"  Unverified Schemes    : {summary['unverified']}")
    print(f"  Stale (> {max_age_days} days)   : {summary['stale']}")
    print(f"  Closed Schemes        : {summary['closed']}")
    print(f"  Schemes With Issues   : {summary['with_issues']}")
    print("=" * 80)


def main(argv: list[str] | None = None) -> int:
    """CLI entry point for scheme auditing."""
    parser = argparse.ArgumentParser(
        description="Audit scheme metadata freshness, active status, and schema compliance."
    )
    parser.add_argument(
        "--data-path",
        type=Path,
        default=Path("data/schemes.json"),
        help="Path to schemes JSON file (default: data/schemes.json)",
    )
    parser.add_argument(
        "--days",
        type=int,
        default=180,
        help="Staleness threshold in days (default: 180 days / ~6 months)",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Exit with code 1 if any scheme is stale or invalid",
    )

    args = parser.parse_args(argv)

    try:
        results, summary = audit_schemes_file(file_path=args.data_path, max_age_days=args.days)
    except Exception as e:
        print(f"Audit error: {e}", file=sys.stderr)
        return 2

    print_audit_report(results, summary, max_age_days=args.days)

    if args.strict and (summary["stale"] > 0 or summary["with_issues"] > 0):
        print("\n[STRICT CHECK FAILED] Stale or invalid scheme data detected.", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
