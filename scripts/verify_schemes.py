#!/usr/bin/env python3
"""Minimal verification workflow for tracking manual official-source review of active schemes."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlparse


def _valid_http_url(url: Any) -> bool:
    if not isinstance(url, str) or not url.strip():
        return False
    parsed = urlparse(url.strip())
    return parsed.scheme in ("http", "https") and bool(parsed.netloc)


def load_verification_queue(
    queue_path: Path = Path("data/verification_queue.json"),
    schemes_path: Path = Path("data/schemes.json"),
) -> list[dict[str, Any]]:
    """Load the verification queue and cross-check against active records in schemes.json."""
    queue = json.loads(queue_path.read_text(encoding="utf-8"))
    schemes_by_id = {
        s.get("id"): s for s in json.loads(schemes_path.read_text(encoding="utf-8")) if isinstance(s, dict)
    }

    report: list[dict[str, Any]] = []
    for entry in queue:
        sid = entry["id"]
        record = schemes_by_id.get(sid)
        report.append(
            {
                "id": sid,
                "exists": record is not None,
                "active": (record or {}).get("status", "active") == "active",
                "official_url": entry.get("official_url"),
                "apply_url": entry.get("apply_url"),
                "urls_valid": _valid_http_url(entry.get("official_url"))
                and (not entry.get("apply_url") or _valid_http_url(entry.get("apply_url"))),
                "verified": bool((record or {}).get("verified", False)) and bool(entry.get("verified", False)),
                "last_verified": entry.get("last_verified") or (record or {}).get("last_verified"),
                "review_status": entry.get("review_status", "pending_official_check"),
                "pending_checks": entry.get("pending_checks", []),
            }
        )
    return report


def main(argv: list[str] | None = None) -> int:
    """Print verification queue status without mutating scheme records."""
    parser = argparse.ArgumentParser(description="Track official-source verification status for active schemes.")
    parser.add_argument("--queue-path", type=Path, default=Path("data/verification_queue.json"))
    parser.add_argument("--schemes-path", type=Path, default=Path("data/schemes.json"))
    args = parser.parse_args(argv)

    rows = load_verification_queue(args.queue_path, args.schemes_path)
    print(f"VERIFICATION WORKFLOW ({len(rows)} schemes)")
    for row in rows:
        print(
            f"- {row['id']}: active={row['active']} urls_valid={row['urls_valid']} "
            f"verified={row['verified']} last_verified={row['last_verified']} status={row['review_status']}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
