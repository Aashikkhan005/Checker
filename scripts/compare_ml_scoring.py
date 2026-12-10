"""Offline diagnostic comparison. Run from the root with python -m scripts.compare_ml_scoring."""

import hashlib
import json
import platform
from dataclasses import fields
from importlib.metadata import version
from pathlib import Path

import numpy as np

from app.models import Scheme, UserProfile
from app.schemas import SchemeSchema
from app.services.eligibility import evaluate_all
from app.services.scoring import FEATURE_NAMES, SchemeScorer, extract_features

ROOT = Path(__file__).resolve().parents[1]


def corrected_heuristic(user, scheme):
    """Offline proposal: award only known targeted evidence; unknown/unrestricted earn zero."""
    income = 0.0
    if user.income is not None and scheme.max_income is not None and scheme.max_income > 0:
        income = max(0.0, 1 - user.income / scheme.max_income) * 45
    categories = {c.strip().upper() for c in scheme.categories}
    category = (
        30
        if (user.category and categories and "ALL" not in categories and user.category.strip().upper() in categories)
        else 0
    )
    student = 25 if scheme.student_required is True and user.student is True else 0
    return round(min(100.0, max(0.0, income + category + student)), 1)


def strict_ml_scores(scorer, pairs):
    """Never call score(): its automatic fallback would contaminate the ML arm."""
    if not scorer._is_metadata_compatible(scorer.metadata):
        return None, "incompatible or missing feature metadata"
    model = scorer.model
    if model is None:
        return None, "model missing or failed to load"
    try:
        if list(model.classes_) != [0, 1] or model.n_features_in_ != len(FEATURE_NAMES):
            return None, "incompatible classes or feature count"
        if not pairs:
            return [], "available; no candidates"
        features = np.vstack([extract_features(u, s) for u, s in pairs])
        probabilities = np.asarray(model.predict_proba(features))
        if (
            probabilities.shape != (len(pairs), 2)
            or not np.isfinite(probabilities).all()
            or (probabilities < 0).any()
            or (probabilities > 1).any()
            or not np.allclose(probabilities.sum(axis=1), 1)
        ):
            return None, "invalid prediction probabilities"
        return [round(float(p * 100), 1) for p in probabilities[:, 1]], "available"
    except Exception as error:
        return None, f"inference failed: {type(error).__name__}"


def ordered_ids(rows, scores):
    tiers = {"Likely eligible": 0, "Possible": 1}
    return [
        rows[i]["scheme_id"]
        for i in sorted(
            range(len(rows)),
            key=lambda i: (
                tiers[rows[i]["status"]],
                -rows[i]["concrete_matches"],
                -scores[i],
                rows[i]["scheme_id"],
            ),
        )
    ]


def metric_exclusions(case):
    # Conservative fail-closed policy: no silent dropping of unsupported facts.
    reasons = []
    if case["review_status"] != "reviewed":
        reasons.append("pending_review")
    supported = {f.name for f in fields(UserProfile)}
    if set(case["applicant_inputs"]) - supported or case["additional_facts"]:
        reasons.append("unsupported additional facts or applicant inputs")
    reasons.append("no independently reviewed ranking relevance labels in v1")
    return reasons


def compare(benchmark, schemes, scorer):
    queries, pairs = [], []
    for case in benchmark["cases"]:
        user = UserProfile(**case["applicant_inputs"])
        likely, possible, rejected = evaluate_all(user, schemes)
        rows = []
        for result in likely + possible:
            pairs.append((user, result.scheme))
            rows.append(
                {
                    "scheme_id": result.scheme.id,
                    "status": result.status,
                    "uncertain": result.status == "Possible",
                    "concrete_matches": result.concrete_matches,
                    "matched_reasons": result.matched_reasons,
                    "failed_reasons": result.failed_reasons,
                    "unknown_reasons": result.unknown_reasons,
                    "existing_heuristic": scorer.compute_heuristic_score(user, result.scheme),
                    "corrected_heuristic": corrected_heuristic(user, result.scheme),
                }
            )
        queries.append(
            {
                "case_id": case["case_id"],
                "candidates": rows,
                "rejected_ids": sorted(r.scheme.id for r in rejected),
                "metric_exclusions": metric_exclusions(case),
            }
        )
    ml, ml_status = strict_ml_scores(scorer, pairs)
    offset = 0
    for query in queries:
        rows = query["candidates"]
        for i, row in enumerate(rows):
            row["ml"] = None if ml is None else ml[offset + i]
        offset += len(rows)
        query["rankings"] = {
            mode: ordered_ids(rows, [row[mode] for row in rows])
            for mode in ("existing_heuristic", "corrected_heuristic")
        }
        query["rankings"]["ml"] = None if ml is None else ordered_ids(rows, [r["ml"] for r in rows])
    comparable = [q for q in queries if len(q["candidates"]) >= 2]
    return {
        "scope": "Unlabelled diagnostics: eight profiles crossed with two benchmark schemes",
        "ml_status": ml_status,
        "ranking_quality_metrics": None,
        "metric_case_count": 0,
        "diagnostic_queries_with_multiple_candidates": len(comparable),
        "diagnostic_changed_orders_corrected_vs_existing": sum(
            q["rankings"]["existing_heuristic"] != q["rankings"]["corrected_heuristic"] for q in comparable
        ),
        "diagnostic_changed_orders_ml_vs_existing": None
        if ml is None
        else sum(q["rankings"]["existing_heuristic"] != q["rankings"]["ml"] for q in comparable),
        "queries": queries,
    }


def main():
    benchmark_path = ROOT / "data/benchmarks/eligibility_v1.json"
    catalog_path = ROOT / "data/schemes.json"
    benchmark = json.loads(benchmark_path.read_text())
    wanted = {c["scheme_id"] for c in benchmark["cases"]}
    schemes = [
        Scheme.from_dict(SchemeSchema.model_validate(s).model_dump())
        for s in json.loads(catalog_path.read_text())
        if s["id"] in wanted
    ]
    if {s.id for s in schemes} != wanted:
        raise ValueError("Benchmark scheme IDs do not match the loaded catalog")
    scorer = SchemeScorer()
    report = compare(benchmark, schemes, scorer)
    paths = [
        benchmark_path,
        catalog_path,
        Path(__file__),
        ROOT / "app/models.py",
        ROOT / "app/schemas.py",
        ROOT / "app/services/eligibility.py",
        ROOT / "app/services/scoring.py",
        scorer.model_path,
        scorer.metadata_path,
    ]
    report["sha256"] = {
        str(p.relative_to(ROOT)) if p.is_relative_to(ROOT) else str(p): hashlib.sha256(p.read_bytes()).hexdigest()
        if p.exists()
        else None
        for p in paths
    }
    report["environment"] = {
        "python": platform.python_version(),
        **{name: version(name) for name in ("numpy", "scikit-learn", "joblib", "pydantic")},
    }
    print(json.dumps(report, indent=2, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
