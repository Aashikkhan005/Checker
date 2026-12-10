"""Targeted offline comparison checks; fake predictions are not measured model results."""

import json
from types import SimpleNamespace

import numpy as np
import pytest

from app.models import Scheme, UserProfile
from app.services.scoring import FEATURE_NAMES, FEATURE_VERSION, SchemeScorer
from scripts.compare_ml_scoring import (
    ROOT,
    compare,
    corrected_heuristic,
    metric_exclusions,
    ordered_ids,
    strict_ml_scores,
)


def scorer(model=None):
    instance = object.__new__(SchemeScorer)
    instance.metadata = {"feature_version": FEATURE_VERSION, "features": FEATURE_NAMES}
    instance.model = model
    return instance


def test_missing_and_incompatible_ml_do_not_use_fallback():
    instance = scorer()
    assert strict_ml_scores(instance, [])[0] is None
    instance.metadata = {}
    assert strict_ml_scores(instance, [])[1].startswith("incompatible")


@pytest.mark.parametrize("prediction", [[[np.nan, 0.5]], [[0.2, 0.2]], [[-1, 2]], [[0.5]]])
def test_invalid_ml_predictions_disable_entire_arm(prediction):
    model = SimpleNamespace(classes_=np.array([0, 1]), n_features_in_=10, predict_proba=lambda x: prediction)
    assert strict_ml_scores(scorer(model), [(UserProfile(), Scheme())])[0] is None


def test_ml_success_class_order_and_inference_failure():
    model = SimpleNamespace(classes_=np.array([0, 1]), n_features_in_=10, predict_proba=lambda x: [[0.2, 0.8]])
    pairs = [(UserProfile(), Scheme())]
    assert strict_ml_scores(scorer(model), pairs) == ([80.0], "available")
    model.classes_ = [1, 0]
    assert strict_ml_scores(scorer(model), pairs)[0] is None
    model.classes_ = [0, 1]

    def fail(x):
        raise RuntimeError("test inference failure")

    model.predict_proba = fail
    assert strict_ml_scores(scorer(model), pairs) == (None, "inference failed: RuntimeError")


def test_corrected_heuristic_uses_known_targeted_facts_only():
    scheme = Scheme(categories=["GENERAL"], student_required=True, max_income=100000)
    assert corrected_heuristic(UserProfile(), scheme) == 0
    assert corrected_heuristic(UserProfile(student=False), scheme) == 0
    assert corrected_heuristic(UserProfile(student=True), scheme) == 25
    assert corrected_heuristic(UserProfile(category="GENERAL"), scheme) == 30
    assert corrected_heuristic(UserProfile(income=0), scheme) == 45
    assert corrected_heuristic(UserProfile(), Scheme(categories=["ALL"])) == 0
    assert corrected_heuristic(UserProfile(), Scheme(categories=[])) == 0


def test_ranking_preserves_tiers_evidence_and_stable_ids():
    rows = [
        {"scheme_id": id, "status": status, "concrete_matches": n}
        for id, status, n in [
            ("b", "Possible", 2),
            ("a", "Possible", 2),
            ("c", "Likely eligible", 1),
            ("d", "Possible", 1),
        ]
    ]
    assert ordered_ids(rows, [10, 10, 0, 100]) == ["c", "a", "b", "d"]


def test_real_benchmark_exclusions_and_reproducibility():
    benchmark = json.loads((ROOT / "data/benchmarks/eligibility_v1.json").read_text())
    ids = {c["scheme_id"] for c in benchmark["cases"]}
    schemes = [Scheme.from_dict(s) for s in json.loads((ROOT / "data/schemes.json").read_text()) if s["id"] in ids]
    before = json.dumps(benchmark, sort_keys=True)
    first = compare(benchmark, schemes, scorer())
    assert first == compare(benchmark, schemes, scorer())
    assert before == json.dumps(benchmark, sort_keys=True)
    assert first["metric_case_count"] == 0
    assert first["ranking_quality_metrics"] is None
    for case, query in zip(benchmark["cases"], first["queries"], strict=True):
        assert "unsupported additional facts or applicant inputs" in metric_exclusions(case)
        assert ("pending_review" in metric_exclusions(case)) == (case["review_status"] == "pending_review")
        assert query["rankings"]["ml"] is None
        assert set(query["rankings"]["existing_heuristic"]) == set(query["rankings"]["corrected_heuristic"])
        assert not set(query["rejected_ids"]) & set(query["rankings"]["existing_heuristic"])
        for row in query["candidates"]:
            assert row["uncertain"] == (row["status"] == "Possible")
