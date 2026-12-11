#!/usr/bin/env python3
"""Comprehensive, reproducible data-quality audit for the government scheme catalog.

Inspects all scheme records against SchemeSchema and RuleEngine assumptions,
distinguishes confirmed problems from suspected issues, identifies records at
risk of misleading eligibility recommendations, and produces:
1. A machine-readable JSON audit report (including a prioritized verification queue).
2. A readable Markdown summary documenting counts, limitations, and recommendations.

Does not modify scheme records or fabricate verification metadata.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

# Ensure project root is in sys.path when executed directly
ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from pydantic import ValidationError  # noqa: E402

from app.schemas import SchemeSchema  # noqa: E402
from app.services.eligibility import ALL_STATES  # noqa: E402
from scripts.audit_schemes import audit_scheme  # noqa: E402

MANDATORY_CORE_FIELDS = ("id", "name", "official_url")
MANDATORY_CONTENT_FIELDS = ("description", "eligibility_text")
VALID_CATEGORIES = {"GENERAL", "OBC", "SC", "ST", "EWS", "MINORITY", "ALL"}
VALID_STATES_LOWER = {s.lower() for s in ALL_STATES} | {"all"}

SEVERITY_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3}

# Patterns for suspected outdated/closed schemes and unparsed/unsupported eligibility rules
OUTDATED_TEXT_RE = re.compile(
    r"\b(discontinued|closed to new|no longer accepting|withdrawn|201[4-9]|2020-21|2021-22|2022-23)\b",
    re.IGNORECASE,
)
AGE_TEXT_RE = re.compile(r"\b(age|years old|years of age|minimum age|maximum age)\b", re.IGNORECASE)
INCOME_TEXT_RE = re.compile(r"\b(income|lakh|lakhs|rupees|rs\.?|₹|annum|per year)\b", re.IGNORECASE)
CASTE_TEXT_RE = re.compile(
    r"\b(scheduled caste|scheduled tribe|other backward class|obc|ews|minority|sc/st)\b",
    re.IGNORECASE,
)
UNSUPPORTED_TEXT_RE = re.compile(
    r"\b(cgpa|percentage|marks|landholding|hectare|acre|domicile for \d+ years|continuous resident|marital|unmarried|institution|registered ngo|university)\b",
    re.IGNORECASE,
)


@dataclass
class AuditFinding:
    """Single data-quality finding for a scheme record or group."""

    scheme_id: str
    scheme_name: str
    category: str
    severity: str  # critical, high, medium, low
    certainty: str  # confirmed, suspected
    code: str
    message: str
    suggested_action: str


def _is_valid_http_url(url: Any) -> bool:
    if not isinstance(url, str) or not url.strip():
        return False
    parsed = urlparse(url.strip())
    return parsed.scheme in ("http", "https") and bool(parsed.netloc)


def _normalize_name(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", name.lower()).strip()


def _check_record_fields(
    item: dict[str, Any],
    idx: int,
    queue_flags_by_id: dict[str, list[str]],
) -> tuple[list[AuditFinding], dict[str, int]]:
    """Inspect a single raw scheme dictionary for schema, metadata, URL, and engine-gap issues."""
    findings: list[AuditFinding] = []
    stats: dict[str, int] = Counter()

    sid = str(item.get("id") or f"index-{idx}").strip()
    name = str(item.get("name") or "").strip() or "Unnamed Scheme"
    official_url = item.get("official_url")
    apply_url = item.get("apply_url")

    # 1. Core and content mandatory fields
    missing_core = [f for f in MANDATORY_CORE_FIELDS if not str(item.get(f) or "").strip()]
    if missing_core:
        stats["missing_core_fields"] += 1
        findings.append(
            AuditFinding(
                scheme_id=sid,
                scheme_name=name,
                category="mandatory_fields",
                severity="critical",
                certainty="confirmed",
                code="missing_core_fields",
                message=f"Missing required core field(s): {', '.join(missing_core)}",
                suggested_action="Populate missing core fields from official myscheme.gov.in source.",
            )
        )

    missing_content = [f for f in MANDATORY_CONTENT_FIELDS if not str(item.get(f) or "").strip()]
    if missing_content:
        stats["missing_content_fields"] += 1
        findings.append(
            AuditFinding(
                scheme_id=sid,
                scheme_name=name,
                category="mandatory_fields",
                severity="high",
                certainty="confirmed",
                code="missing_content_fields",
                message=f"Missing mandatory content field(s): {', '.join(missing_content)}",
                suggested_action="Retrieve official description and eligibility text from myscheme.gov.in.",
            )
        )

    if not str(item.get("ministry") or "").strip() and not str(item.get("department") or "").strip():
        stats["missing_authority"] += 1
        findings.append(
            AuditFinding(
                scheme_id=sid,
                scheme_name=name,
                category="metadata_consistency",
                severity="medium",
                certainty="confirmed",
                code="missing_ministry_or_department",
                message="Both ministry and department are missing.",
                suggested_action="Verify implementing ministry or state department on official portal.",
            )
        )

    if not str(item.get("source") or "").strip():
        stats["missing_source"] += 1
        findings.append(
            AuditFinding(
                scheme_id=sid,
                scheme_name=name,
                category="metadata_consistency",
                severity="medium",
                certainty="confirmed",
                code="missing_source",
                message="Data provenance 'source' field is missing.",
                suggested_action="Record official data provenance string.",
            )
        )

    # 2. URL validation
    if official_url and not _is_valid_http_url(official_url):
        stats["invalid_official_url"] += 1
        findings.append(
            AuditFinding(
                scheme_id=sid,
                scheme_name=name,
                category="invalid_url",
                severity="critical",
                certainty="confirmed",
                code="invalid_official_url",
                message=f"Invalid official_url: {official_url!r}",
                suggested_action="Replace with valid http(s) myscheme.gov.in or department URL.",
            )
        )

    if apply_url is not None and str(apply_url).strip() and not _is_valid_http_url(apply_url):
        stats["invalid_apply_url"] += 1
        findings.append(
            AuditFinding(
                scheme_id=sid,
                scheme_name=name,
                category="invalid_url",
                severity="high",
                certainty="confirmed",
                code="invalid_apply_url",
                message=f"Malformed apply_url: {apply_url!r}",
                suggested_action="Repair URL scheme or clear unrecoverable local/blob URL.",
            )
        )
    elif not apply_url:
        stats["missing_apply_url"] += 1

    # 3. Pydantic SchemeSchema & existing audit_scheme reuse
    try:
        SchemeSchema.model_validate(item)
    except ValidationError as exc:
        stats["schema_errors"] += 1
        findings.append(
            AuditFinding(
                scheme_id=sid,
                scheme_name=name,
                category="schema_validation",
                severity="critical",
                certainty="confirmed",
                code="schema_validation_error",
                message=f"SchemeSchema validation failed: {exc.errors()[0].get('msg', 'invalid')}",
                suggested_action="Fix field types or boundary constraints to satisfy SchemeSchema.",
            )
        )

    base_audit = audit_scheme(item)
    if base_audit.is_closed:
        stats["confirmed_closed"] += 1
        findings.append(
            AuditFinding(
                scheme_id=sid,
                scheme_name=name,
                category="status_freshness",
                severity="medium",
                certainty="confirmed",
                code="confirmed_closed",
                message="Scheme status is marked 'closed' (excluded from active recommendations).",
                suggested_action="Keep status='closed' and confirm no successor scheme needs linking.",
            )
        )
    if base_audit.is_stale:
        stats["stale_verification"] += 1
    if base_audit.is_unverified:
        stats["unverified"] += 1
    if item.get("needs_review"):
        stats["needs_review"] += 1

    # 4. Eligibility field consistency (states, categories, level_or_state, age/income)
    states = item.get("states")
    if not isinstance(states, list) or not states:
        stats["empty_states"] += 1
        findings.append(
            AuditFinding(
                scheme_id=sid,
                scheme_name=name,
                category="eligibility_consistency",
                severity="high",
                certainty="confirmed",
                code="empty_states",
                message="Eligibility 'states' list is empty or non-list.",
                suggested_action="Set states to ['All'] or explicit state/UT names.",
            )
        )
    else:
        unknown_states = [st for st in states if str(st).strip().lower() not in VALID_STATES_LOWER]
        if unknown_states:
            stats["unknown_states"] += 1
            findings.append(
                AuditFinding(
                    scheme_id=sid,
                    scheme_name=name,
                    category="eligibility_consistency",
                    severity="high",
                    certainty="confirmed",
                    code="unknown_states",
                    message=f"Unrecognized state/UT value(s): {unknown_states}",
                    suggested_action="Map state names to canonical ALL_STATES values.",
                )
            )

        los = str(item.get("level_or_state") or "").strip()
        if (los.lower() == "central" and states != ["All"]) or (
            los and los.lower() != "central" and (states == ["All"] or los not in states)
        ):
            stats["level_state_mismatch"] += 1
            findings.append(
                AuditFinding(
                    scheme_id=sid,
                    scheme_name=name,
                    category="metadata_consistency",
                    severity="medium",
                    certainty="confirmed",
                    code="level_state_mismatch",
                    message=f"level_or_state={los!r} conflicts with states={states!r}.",
                    suggested_action="Align level_or_state and states against official jurisdiction.",
                )
            )

    cats = item.get("categories") or []
    bad_cats = [c for c in cats if str(c).strip().upper() not in VALID_CATEGORIES]
    if bad_cats:
        stats["unknown_categories"] += 1
        findings.append(
            AuditFinding(
                scheme_id=sid,
                scheme_name=name,
                category="eligibility_consistency",
                severity="medium",
                certainty="confirmed",
                code="unknown_categories",
                message=f"Unrecognized category quota(s): {bad_cats}",
                suggested_action="Normalize category quotas to General/OBC/SC/ST/EWS/Minority/All.",
            )
        )

    if not item.get("scraped_at"):
        stats["null_scraped_at"] += 1
        findings.append(
            AuditFinding(
                scheme_id=sid,
                scheme_name=name,
                category="status_freshness",
                severity="low",
                certainty="confirmed",
                code="null_scraped_at",
                message="scraped_at timestamp is null (snapshot freshness unknown).",
                suggested_action="Confirm scheme currency directly on official portal.",
            )
        )

    # 5. Verification queue flags (confirmed review discrepancies)
    if sid in queue_flags_by_id and queue_flags_by_id[sid]:
        stats["queue_flagged"] += 1
        findings.append(
            AuditFinding(
                scheme_id=sid,
                scheme_name=name,
                category="verification_conflict",
                severity="high",
                certainty="confirmed",
                code="verification_queue_flag",
                message=f"Flagged during manual review: {', '.join(queue_flags_by_id[sid])}",
                suggested_action="Resolve flagged discrepancy against official state/central guidelines.",
            )
        )

    # 6. Suspected outdated/closed indicators in text (only when not already confirmed closed)
    elig_text = str(item.get("eligibility_text") or "")
    desc_text = str(item.get("description") or "")
    combined_text = f"{name} {desc_text} {elig_text}"
    if not base_audit.is_closed and OUTDATED_TEXT_RE.search(combined_text):
        stats["suspected_outdated"] += 1
        findings.append(
            AuditFinding(
                scheme_id=sid,
                scheme_name=name,
                category="status_freshness",
                severity="medium",
                certainty="suspected",
                code="suspected_outdated_text",
                message="Text references historical year or discontinuation/closure wording.",
                suggested_action="Check official portal to confirm whether scheme is still open.",
            )
        )

    # 7. Misleading eligibility recommendation risks (absent or unsupported criteria)
    has_parsed_rule = bool(item.get("has_parsed_rule", False))
    for_individuals = bool(item.get("for_individuals", True))

    if not for_individuals:
        stats["non_individual_scheme"] += 1

    if not has_parsed_rule:
        stats["unparsed_rules"] += 1
        unparsed_signals: list[str] = []
        if AGE_TEXT_RE.search(elig_text) and item.get("min_age") is None and item.get("max_age") is None:
            unparsed_signals.append("age")
        if INCOME_TEXT_RE.search(elig_text) and item.get("max_income") is None:
            unparsed_signals.append("income")
        if CASTE_TEXT_RE.search(elig_text) and not (item.get("categories") or []):
            unparsed_signals.append("category")

        if unparsed_signals:
            stats["unparsed_text_criteria_risk"] += 1
            findings.append(
                AuditFinding(
                    scheme_id=sid,
                    scheme_name=name,
                    category="recommendation_risk",
                    severity="high",
                    certainty="suspected",
                    code="unparsed_eligibility_criteria",
                    message=(
                        f"has_parsed_rule=False despite eligibility_text mentioning {', '.join(unparsed_signals)}; "
                        "engine defaults to 'Possible' and may over-recommend."
                    ),
                    suggested_action="Review and parse missing structured rules or verify eligibility_text.",
                )
            )

    if UNSUPPORTED_TEXT_RE.search(elig_text):
        stats["unsupported_criteria_text"] += 1

    return findings, stats


def audit_catalog(
    data_path: Path = Path("data/schemes.json"),
    queue_path: Path | None = Path("data/verification_queue.json"),
) -> dict[str, Any]:
    """Run full deterministic data-quality audit on the scheme catalog."""
    if not data_path.exists():
        raise FileNotFoundError(f"Catalog file not found: {data_path}")

    raw_data = json.loads(data_path.read_text(encoding="utf-8"))
    if not isinstance(raw_data, list):
        raise ValueError(f"Expected JSON list in {data_path}")

    queue_flags_by_id: dict[str, list[str]] = {}
    if queue_path and queue_path.exists():
        raw_queue = json.loads(queue_path.read_text(encoding="utf-8"))
        if isinstance(raw_queue, list):
            for entry in raw_queue:
                if isinstance(entry, dict) and entry.get("id"):
                    queue_flags_by_id[str(entry["id"])] = [str(f) for f in (entry.get("flags") or [])]

    all_findings: list[AuditFinding] = []
    totals: Counter[str] = Counter()
    id_index: dict[str, list[int]] = defaultdict(list)
    exact_name_index: dict[str, list[str]] = defaultdict(list)
    norm_name_index: dict[str, list[str]] = defaultdict(list)
    official_url_index: dict[str, list[str]] = defaultdict(list)

    for idx, item in enumerate(raw_data):
        if not isinstance(item, dict):
            totals["non_dict_records"] += 1
            all_findings.append(
                AuditFinding(
                    scheme_id=f"index-{idx}",
                    scheme_name="Invalid Record",
                    category="schema_validation",
                    severity="critical",
                    certainty="confirmed",
                    code="non_dict_record",
                    message=f"Record at index {idx} is {type(item).__name__}, expected object.",
                    suggested_action="Remove or repair malformed JSON entry.",
                )
            )
            continue

        sid = str(item.get("id") or f"index-{idx}").strip()
        name = str(item.get("name") or "").strip()
        if item.get("id"):
            id_index[sid].append(idx)
        if name:
            exact_name_index[name.lower()].append(sid)
            norm_name_index[_normalize_name(name)].append(sid)
        if item.get("official_url"):
            official_url_index[str(item["official_url"]).strip().lower()].append(sid)

        item_findings, item_stats = _check_record_fields(item, idx, queue_flags_by_id)
        all_findings.extend(item_findings)
        totals.update(item_stats)

    # Duplicate IDs (confirmed)
    duplicate_ids = {k: v for k, v in id_index.items() if len(v) > 1}
    for dup_id, indices in sorted(duplicate_ids.items()):
        totals["duplicate_ids"] += 1
        all_findings.append(
            AuditFinding(
                scheme_id=dup_id,
                scheme_name=dup_id,
                category="duplicates",
                severity="critical",
                certainty="confirmed",
                code="duplicate_id",
                message=f"Scheme ID '{dup_id}' appears {len(indices)} times (indices {indices}).",
                suggested_action="Deduplicate or assign distinct canonical IDs.",
            )
        )

    # Duplicate exact names (confirmed) & near-duplicate normalized names (suspected)
    duplicate_exact_names = {k: v for k, v in exact_name_index.items() if len(v) > 1}
    for dup_name, sids in sorted(duplicate_exact_names.items()):
        totals["duplicate_exact_names"] += 1
        all_findings.append(
            AuditFinding(
                scheme_id=", ".join(sids),
                scheme_name=dup_name,
                category="duplicates",
                severity="high",
                certainty="confirmed",
                code="duplicate_exact_name",
                message=f"Exact scheme name '{dup_name}' shared by IDs: {sids}",
                suggested_action="Confirm on myscheme.gov.in whether records are duplicates or distinct state variants.",
            )
        )

    near_duplicate_names = {
        k: v
        for k, v in norm_name_index.items()
        if len(v) > 1 and tuple(v) not in {tuple(x) for x in duplicate_exact_names.values()}
    }
    for norm_name, sids in sorted(near_duplicate_names.items()):
        totals["near_duplicate_names"] += 1
        all_findings.append(
            AuditFinding(
                scheme_id=", ".join(sids),
                scheme_name=norm_name,
                category="duplicates",
                severity="medium",
                certainty="suspected",
                code="near_duplicate_name",
                message=f"Near-duplicate normalized name '{norm_name}' across IDs: {sids}",
                suggested_action="Inspect both records to determine if one is an alias or duplicate import.",
            )
        )

    shared_official_urls = {k: v for k, v in official_url_index.items() if len(v) > 1}
    totals["shared_official_urls"] = len(shared_official_urls)

    # Sort findings deterministically by severity, certainty (confirmed first), scheme_id, code
    all_findings.sort(
        key=lambda f: (
            SEVERITY_ORDER.get(f.severity, 9),
            0 if f.certainty == "confirmed" else 1,
            f.scheme_id,
            f.code,
        )
    )

    severity_counts = Counter(f.severity for f in all_findings)
    certainty_counts = Counter(f.certainty for f in all_findings)

    # Build prioritized verification queue (top 50 actionable items, excluding low-severity null_scraped_at noise)
    prioritized_queue = [
        asdict(f)
        for f in all_findings
        if f.severity in ("critical", "high") or (f.severity == "medium" and f.certainty == "confirmed")
    ][:50]

    return {
        "total_schemes": len(raw_data),
        "summary": {
            "total_findings": len(all_findings),
            "by_severity": {
                "critical": severity_counts.get("critical", 0),
                "high": severity_counts.get("high", 0),
                "medium": severity_counts.get("medium", 0),
                "low": severity_counts.get("low", 0),
            },
            "by_certainty": {
                "confirmed": certainty_counts.get("confirmed", 0),
                "suspected": certainty_counts.get("suspected", 0),
            },
            "catalog_metrics": {
                "unverified_schemes": totals.get("unverified", 0),
                "needs_review_flagged": totals.get("needs_review", 0),
                "confirmed_closed": totals.get("confirmed_closed", 0),
                "unparsed_rules": totals.get("unparsed_rules", 0),
                "unparsed_text_criteria_risk": totals.get("unparsed_text_criteria_risk", 0),
                "non_individual_schemes": totals.get("non_individual_scheme", 0),
                "unsupported_criteria_text": totals.get("unsupported_criteria_text", 0),
                "suspected_outdated": totals.get("suspected_outdated", 0),
                "duplicate_ids": totals.get("duplicate_ids", 0),
                "duplicate_exact_names": totals.get("duplicate_exact_names", 0),
                "near_duplicate_names": totals.get("near_duplicate_names", 0),
                "shared_official_urls": totals.get("shared_official_urls", 0),
                "missing_core_fields": totals.get("missing_core_fields", 0),
                "missing_content_fields": totals.get("missing_content_fields", 0),
                "missing_authority": totals.get("missing_authority", 0),
                "invalid_official_url": totals.get("invalid_official_url", 0),
                "invalid_apply_url": totals.get("invalid_apply_url", 0),
                "missing_apply_url": totals.get("missing_apply_url", 0),
                "empty_states": totals.get("empty_states", 0),
                "unknown_states": totals.get("unknown_states", 0),
                "unknown_categories": totals.get("unknown_categories", 0),
                "level_state_mismatch": totals.get("level_state_mismatch", 0),
                "schema_errors": totals.get("schema_errors", 0),
                "null_scraped_at": totals.get("null_scraped_at", 0),
            },
        },
        "prioritized_verification_queue": prioritized_queue,
        "findings": [asdict(f) for f in all_findings],
    }


def render_markdown_summary(report: dict[str, Any]) -> str:
    """Render a concise, evidence-based Markdown audit summary."""
    s = report["summary"]
    m = s["catalog_metrics"]
    sev = s["by_severity"]
    cert = s["by_certainty"]

    lines = [
        "# Government Scheme Data Quality Audit (Step 4.8A)",
        "",
        f"- **Total schemes examined:** {report['total_schemes']}",
        f"- **Total actionable findings:** {s['total_findings']} "
        f"(Confirmed: {cert['confirmed']}, Suspected: {cert['suspected']})",
        f"- **Severity breakdown:** Critical: {sev['critical']}, High: {sev['high']}, "
        f"Medium: {sev['medium']}, Low: {sev['low']}",
        "",
        "## 1. Confirmed Findings vs. Suspected Issues",
        "",
        "| Metric | Count | Certainty | Notes |",
        "| --- | ---: | --- | --- |",
        f"| Schema validation errors | {m['schema_errors']} | Confirmed | Validated via `SchemeSchema` |",
        f"| Duplicate scheme IDs | {m['duplicate_ids']} | Confirmed | Exact ID collisions |",
        f"| Duplicate exact names | {m['duplicate_exact_names']} | Confirmed | Identical lowercased titles |",
        f"| Near-duplicate names | {m['near_duplicate_names']} | Suspected | Normalized alphanumeric match |",
        f"| Missing core fields (`id`/`name`/`official_url`) | {m['missing_core_fields']} | Confirmed | Required by schema |",
        f"| Missing content (`description`/`eligibility_text`) | {m['missing_content_fields']} | Confirmed | Cannot evaluate or display fully |",
        f"| Missing ministry & department | {m['missing_authority']} | Confirmed | Implementing authority absent |",
        f"| Invalid `official_url` / `apply_url` | {m['invalid_official_url']} / {m['invalid_apply_url']} | Confirmed | Non-HTTP(S) or missing host |",
        f"| Confirmed closed schemes (`status='closed'`) | {m['confirmed_closed']} | Confirmed | Excluded from open recommendations |",
        f"| Unverified records (`verified=false`) | {m['unverified_schemes']} | Confirmed | No official-source sign-off recorded |",
        f"| Suspected outdated/closed text cues | {m['suspected_outdated']} | Suspected | Historical year or closure wording in text |",
        f"| Unparsed rules (`has_parsed_rule=false`) | {m['unparsed_rules']} | Confirmed | Engine defaults to `Possible` |",
        f"| Unparsed age/income/category in text | {m['unparsed_text_criteria_risk']} | Suspected | May over-recommend as `Possible` |",
        f"| Non-individual schemes (`for_individuals=false`) | {m['non_individual_schemes']} | Confirmed | Institution/organization targets |",
        f"| Unsupported criteria cues in text | {m['unsupported_criteria_text']} | Suspected | Marks/CGPA, landholding, residency duration |",
        f"| Null `scraped_at` timestamps | {m['null_scraped_at']} | Confirmed | Snapshot date unknown |",
        "",
        "## 2. Top-Priority Verification Queue (Sample)",
        "",
        "| Severity | Certainty | Scheme ID | Code | Finding | Suggested Action |",
        "| --- | --- | --- | --- | --- | --- |",
    ]

    for item in report["prioritized_verification_queue"][:20]:
        msg = item["message"].replace("|", "/")
        act = item["suggested_action"].replace("|", "/")
        lines.append(
            f"| {item['severity']} | {item['certainty']} | `{item['scheme_id']}` | `{item['code']}` | {msg} | {act} |"
        )

    lines.extend(
        [
            "",
            "## 3. Limitations & Recommendations",
            "",
            "- **Verification limitation:** All 4,698 records currently have `verified=false` and `last_verified=null`; "
            "live application status cannot be inferred from static JSON snapshots.",
            "- **Parser/engine gap:** Schemes with `has_parsed_rule=false` and unparsed age/income/category text "
            "fall back to `Possible`, requiring user confirmation on `myscheme.gov.in`.",
            "- **Next steps:** Prioritize resolving `missing_content_fields`, `verification_queue_flag`, "
            "`duplicate_exact_name` / `near_duplicate_name`, and `unparsed_eligibility_criteria` items via official portals.",
            "",
        ]
    )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint to run the catalog audit and write JSON + Markdown reports."""
    parser = argparse.ArgumentParser(description="Run comprehensive government scheme data-quality audit.")
    parser.add_argument("--data-path", type=Path, default=Path("data/schemes.json"))
    parser.add_argument("--queue-path", type=Path, default=Path("data/verification_queue.json"))
    parser.add_argument("--json-out", type=Path, default=Path("data/catalog_audit_report.json"))
    parser.add_argument("--md-out", type=Path, default=Path("docs/DATA_QUALITY_AUDIT.md"))
    args = parser.parse_args(argv)

    report = audit_catalog(data_path=args.data_path, queue_path=args.queue_path)
    args.json_out.parent.mkdir(parents=True, exist_ok=True)
    args.json_out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    args.md_out.parent.mkdir(parents=True, exist_ok=True)
    args.md_out.write_text(render_markdown_summary(report), encoding="utf-8")

    s = report["summary"]
    print(
        f"Audit complete: {report['total_schemes']} schemes examined, "
        f"{s['total_findings']} findings ({s['by_certainty']['confirmed']} confirmed, "
        f"{s['by_certainty']['suspected']} suspected)."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
