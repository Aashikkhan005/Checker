"""Versioned review ledger and fail-closed offline ranking gate. Never writes reviews."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from scripts.ranking_metrics import evaluate_query

ROOT = Path(__file__).resolve().parents[1]


def fingerprint(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


class StrictRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class HumanReview(StrictRecord):
    reviewer_id: str = Field(min_length=1)
    reviewed_on: str
    source_checked_on: str
    source_urls: list[str] = Field(min_length=1)
    evidence: str = Field(min_length=1)
    confidence: Literal["low", "medium", "high"]
    eligibility: Literal["eligible", "ineligible", "unknown"]
    relevance: int | None = Field(ge=0, le=2)
    need_rationale: str = Field(min_length=1)
    support_audit: str = Field(min_length=1)
    facts_supported: bool
    blinded_to_predictions_and_draft_labels: bool
    case_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    query_sha256: str | None = Field(pattern=r"^[a-f0-9]{64}$")
    base_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    catalog_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")

    @field_validator("reviewed_on", "source_checked_on")
    @classmethod
    def check_date(cls, value: str) -> str:
        if date.fromisoformat(value) > date.today():
            raise ValueError("future review date")
        return value

    @field_validator("reviewer_id", "evidence", "need_rationale", "support_audit")
    @classmethod
    def nonblank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("blank review field")
        return value

    @field_validator("source_urls")
    @classmethod
    def official_sources(cls, urls: list[str]) -> list[str]:
        for url in urls:
            parsed = urlparse(url)
            if parsed.scheme != "https" or not (parsed.hostname or "").endswith((".gov.in", ".nic.in")):
                raise ValueError("expected an official HTTPS government source")
        return urls

    @model_validator(mode="after")
    def consistent(self) -> HumanReview:
        if self.source_checked_on > self.reviewed_on:
            raise ValueError("source check cannot postdate review")
        if self.eligibility == "ineligible" and self.relevance not in (0, None):
            raise ValueError("ineligible cannot have positive relevance")
        return self


class CaseReview(StrictRecord):
    case_id: str
    case_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    verification_status: Literal["ai_researched", "pending_review", "human_verified"]
    research_origin: Literal["ai_assisted"]
    audit_findings: list[str] = Field(min_length=1)
    human_reviews: list[HumanReview]

    @model_validator(mode="after")
    def human_status_requires_review(self) -> CaseReview:
        if any(r.case_sha256 != self.case_sha256 for r in self.human_reviews):
            raise ValueError("review is bound to a different case revision")
        if self.verification_status == "human_verified":
            reviews = self.human_reviews
            if len(reviews) < 2 or len({r.reviewer_id.strip().casefold() for r in reviews}) != len(reviews):
                raise ValueError("human_verified requires two distinct recorded reviewers")
            if not all(r.blinded_to_predictions_and_draft_labels for r in reviews):
                raise ValueError("independent verification requires blinded review")
            if len({(r.eligibility, r.relevance) for r in reviews}) != 1:
                raise ValueError("unresolved disagreement")
        return self


class Query(StrictRecord):
    query_id: str
    citizen_family_id: str
    need: str = Field(min_length=1)
    case_ids: list[str] = Field(min_length=2)
    frozen_on: str

    @field_validator("query_id", "citizen_family_id", "need")
    @classmethod
    def nonblank(cls, value: str) -> str:
        return HumanReview.nonblank(value)

    @field_validator("frozen_on")
    @classmethod
    def check_date(cls, value: str) -> str:
        return HumanReview.check_date(value)


class ReviewLedger(StrictRecord):
    schema_version: Literal["2.0"]
    benchmark_version: str
    base_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    catalog_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    role: Literal["development_diagnostic", "final_holdout"]
    cases: list[CaseReview]
    queries: list[Query]


def validate_ledger(raw, base, catalog) -> ReviewLedger:
    ledger = ReviewLedger.model_validate(raw)
    if ledger.base_sha256 != fingerprint(base) or ledger.catalog_sha256 != fingerprint(catalog):
        raise ValueError("base or catalog revision changed; re-audit before scoring")
    if base.get("benchmark_version") == "1.0" and ledger.role == "final_holdout":
        raise ValueError("Public v1 benchmark is already exposed, not a final holdout")
    from dataclasses import fields

    from app.models import UserProfile

    supported = {f.name for f in fields(UserProfile)}
    cases = {c["case_id"]: c for c in base["cases"]}
    if len(cases) != len(base["cases"]):
        raise ValueError("duplicate base case IDs")
    if len({c.case_id for c in ledger.cases}) != len(ledger.cases) or {c.case_id for c in ledger.cases} != set(cases):
        raise ValueError("ledger must cover each base case exactly once")
    scheme_ids = {s["id"] for s in catalog}
    for entry in ledger.cases:
        case = cases[entry.case_id]
        if entry.case_sha256 != fingerprint(case):
            raise ValueError("case revision changed")
        if set(case["applicant_inputs"]) - supported:
            raise ValueError("unsupported applicant input field")
        if case["scheme_id"] not in scheme_ids:
            raise ValueError("unknown catalog scheme ID")
        source = base["sources"][case["source_id"]]
        if case["source_url"] != source["url"] or not source["evidence"] or not source["locator"]:
            raise ValueError("inconsistent source provenance")
        for review in entry.human_reviews:
            if review.base_sha256 != ledger.base_sha256 or review.catalog_sha256 != ledger.catalog_sha256:
                raise ValueError("review bound to stale source/base or catalog revision")
            if source["url"] not in review.source_urls:
                raise ValueError("review must recheck the case source")
    if len({q.query_id for q in ledger.queries}) != len(ledger.queries):
        raise ValueError("duplicate query IDs")
    for query in ledger.queries:
        if len(query.case_ids) != len(set(query.case_ids)) or set(query.case_ids) - cases.keys():
            raise ValueError("duplicate or unknown query case")
        selected = [cases[key] for key in query.case_ids]
        if len({c["scheme_id"] for c in selected}) != len(selected):
            raise ValueError("duplicate scheme in query")
        if len({fingerprint([c["applicant_inputs"], c["additional_facts"]]) for c in selected}) != 1:
            raise ValueError("query mixes applicant facts")
    return ledger


def contamination_report(base, catalog, experiment: Path | None):
    """Detect profile/family overlap without fitting or loading candidate artifacts."""
    if experiment is None or any(
        not (experiment / p).is_file() for p in ("splits.json", "citizens.json", "metadata.json")
    ):
        return {"status": "unknown", "reason": "training provenance absent", "cases": {}}
    # Reuse the exact generator normalization and family grouping, never invoke fitting.
    from dataclasses import asdict

    from app.models import Scheme, UserProfile
    from ml.train import scheme_families

    split = json.loads((experiment / "splits.json").read_text())
    citizens = json.loads((experiment / "citizens.json").read_text())
    metadata = json.loads((experiment / "metadata.json").read_text())
    expected = metadata.get("input_sha256", {}).get("data/schemes.json")
    actual = hashlib.sha256((ROOT / "data/schemes.json").read_bytes()).hexdigest()
    if expected != actual:
        return {"status": "unknown", "reason": "training catalog fingerprint mismatch", "cases": {}}
    if not split["citizens"]["train"] or not split["schemes"]["train"] or not split["scheme_families"]:
        return {"status": "unknown", "reason": "empty training provenance", "cases": {}}
    train_citizens = [p for p in citizens if fingerprint(p) in split["citizens"]["train"]]
    if {fingerprint(p) for p in train_citizens} != set(split["citizens"]["train"]):
        return {"status": "unknown", "reason": "training profiles do not match manifest", "cases": {}}
    families = scheme_families([Scheme.from_dict(s) for s in catalog])
    train_schemes = {sid for sid, family in split["scheme_families"].items() if family in split["schemes"]["train"]}
    training_families = {families[sid] for sid in train_schemes}
    findings = {}
    for case in base["cases"]:
        profile = asdict(UserProfile(**case["applicant_inputs"]))
        known = {k: v for k, v in case["applicant_inputs"].items() if v is not None}
        findings[case["case_id"]] = {
            "exact_profile_overlap": profile in train_citizens,
            "partial_profile_matches": sum(all(p.get(k) == v for k, v in known.items()) for p in train_citizens),
            "scheme_family_overlap": families[case["scheme_id"]] in training_families,
        }
    overlap = any(
        r["exact_profile_overlap"] or r["partial_profile_matches"] or r["scheme_family_overlap"]
        for r in findings.values()
    )
    return {
        "status": "possible_overlap" if overlap else "no_detected_overlap",
        "cases": findings,
        "manifest_sha256": {
            p: hashlib.sha256((experiment / p).read_bytes()).hexdigest()
            for p in ("splits.json", "citizens.json", "metadata.json")
        },
        "limits": "Partial matches are flags, not proof. Semantic duplicates, label exposure and historical training remain unaudited.",
    }


def evaluate_reviewed(raw, base, catalog, rankings, k=5, experiment=None):
    if type(k) is not int or k < 1:
        raise ValueError("k must be a positive integer")
    ledger = validate_ledger(raw, base, catalog)
    contamination = contamination_report(base, catalog, experiment)
    cases = {c["case_id"]: c for c in base["cases"]}
    reviews = {c.case_id: c for c in ledger.cases}
    results = {}
    for query in ledger.queries:
        reasons = []
        if contamination["status"] != "no_detected_overlap":
            reasons.append("contamination_not_cleared")
        if query.query_id not in rankings or rankings[query.query_id] is None:
            reasons.append("ranking_unavailable")
        judgments = {}
        for cid in query.case_ids:
            case, entry = cases[cid], reviews[cid]
            if entry.verification_status != "human_verified":
                reasons.append(f"{cid}:not_human_verified")
                continue
            if case["additional_facts"]:
                reasons.append(f"{cid}:unsupported_additional_facts")
            if any(r.confidence == "low" or not r.facts_supported for r in entry.human_reviews):
                reasons.append(f"{cid}:low_confidence_or_unsupported")
            if any(r.reviewed_on < query.frozen_on for r in entry.human_reviews):
                reasons.append(f"{cid}:review_predates_frozen_query")
            if any(r.query_sha256 != fingerprint(query.model_dump()) for r in entry.human_reviews):
                reasons.append(f"{cid}:review_not_bound_to_query")
            review = entry.human_reviews[0]
            judgments[case["scheme_id"]] = {
                "review_status": "reviewed",
                "label_origin": "independent_human_review",
                "facts_supported": review.facts_supported,
                "eligibility": review.eligibility,
                "relevance": review.relevance,
                "source_url": review.source_urls[0],
                "source_date": review.source_checked_on,
                "evidence": review.evidence,
                "reviewer": review.reviewer_id,
                "need_rationale": review.need_rationale,
            }
        results[query.query_id] = (
            {"precision_at_k": None, "ndcg_at_k": None, "exclusions": reasons}
            if reasons
            else evaluate_query(rankings[query.query_id], [cases[c]["scheme_id"] for c in query.case_ids], judgments, k)
        )
    # Per-query only: no misleading aggregate over sparse/related citizens.
    return {
        "verification_counts": dict(Counter(c.verification_status for c in ledger.cases)),
        "contamination": contamination,
        "queries": results,
        "independent_ranking_metrics": results if results else None,
        "note": "No real-world improvement claim; v1 is a previously exposed development diagnostic.",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ledger", type=Path, default=ROOT / "data/benchmarks/reviews_v2.json")
    parser.add_argument("--base", type=Path, default=ROOT / "data/benchmarks/eligibility_v1.json")
    parser.add_argument("--experiment", type=Path)
    parser.add_argument("--rankings", type=Path)
    parser.add_argument("--k", type=int, default=5)
    parser.add_argument("--schema", action="store_true")
    args = parser.parse_args()
    if args.schema:
        print(json.dumps(ReviewLedger.model_json_schema(), indent=2))
        return
    base = json.loads(args.base.read_text())
    catalog = json.loads((ROOT / "data/schemes.json").read_text())
    rankings = json.loads(args.rankings.read_text()) if args.rankings else {}
    print(
        json.dumps(
            evaluate_reviewed(json.loads(args.ledger.read_text()), base, catalog, rankings, args.k, args.experiment),
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
