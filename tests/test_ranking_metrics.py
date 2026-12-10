"""Toy grades test arithmetic only; they are not Checker benchmark labels."""

import json
from math import log2
from pathlib import Path

import pytest

from scripts.ranking_metrics import evaluate_query, ndcg_at_k, precision_at_k, validate_holdouts


def judgment(grade=2, **changes):
    return dict(
        {
            "review_status": "reviewed",
            "label_origin": "independent_human_review",
            "facts_supported": True,
            "eligibility": "eligible",
            "relevance": grade,
            "source_url": "https://example.gov.in/test-fixture",
            "source_date": "2026-12-10",
            "evidence": "Unit test only",
            "reviewer": "test",
            "need_rationale": "test",
        },
        **changes,
    )


def test_metric_arithmetic_and_full_universe_ideal():
    labels = {"a": 2, "b": 1, "c": 0}
    assert precision_at_k(["b", "a"], labels, 2) == 0.5
    assert ndcg_at_k(["a", "b"], labels, 2) == 1
    assert ndcg_at_k(["b", "a"], labels, 2) == pytest.approx((1 + 3 / log2(3)) / (3 + 1 / log2(3)))
    assert ndcg_at_k(["b"], labels, 1) == pytest.approx(1 / 3)
    assert precision_at_k(["a"], labels, 5) == 0.2


def test_empty_and_zero_relevance_are_distinct():
    assert precision_at_k([], {}, 5) is None
    assert ndcg_at_k([], {}, 5) is None
    assert precision_at_k([], {"a": 2}, 5) == 0
    assert ndcg_at_k([], {"a": 2}, 5) == 0
    assert precision_at_k(["a"], {"a": 0}, 5) == 0
    assert ndcg_at_k(["a"], {"a": 0}, 5) is None


@pytest.mark.parametrize(
    "ranking,labels,k",
    [
        (["a", "a"], {"a": 2}, 1),
        (["x"], {"a": 2}, 1),
        (["a"], {"a": True}, 1),
        (["a"], {"a": 3}, 1),
        ([], {}, 0),
        ([], {}, True),
    ],
)
def test_invalid_metric_inputs(ranking, labels, k):
    for metric in (precision_at_k, ndcg_at_k):
        with pytest.raises(ValueError):
            metric(ranking, labels, k)


@pytest.mark.parametrize(
    "changes",
    [
        {"review_status": "pending_review"},
        {"label_origin": "engine"},
        {"label_origin": "synthetic"},
        {"facts_supported": False},
        {"eligibility": "unknown"},
        {"source_url": ""},
        {"relevance": None},
        {"eligibility": "ineligible"},
    ],
)
def test_unreliable_case_excludes_query_without_rank_compaction(changes):
    result = evaluate_query(["a", "b"], ["a", "b"], {"a": judgment(**changes), "b": judgment()}, 2)
    assert result["precision_at_k"] is None
    assert result["ndcg_at_k"] is None
    assert result["exclusions"]


def test_complete_judgments_and_missing_unreturned_judgment():
    records = {"a": judgment(), "b": judgment(0, eligibility="ineligible")}
    assert evaluate_query(["a"], ["a", "b"], records, 1) == {"precision_at_k": 1, "ndcg_at_k": 1, "exclusions": []}
    assert evaluate_query(["a"], ["a", "b"], {"a": judgment()}, 1)["exclusions"]


def test_current_benchmark_cannot_be_used_as_relevance_ground_truth():
    root = Path(__file__).resolve().parents[1]
    benchmark = json.loads((root / "data/benchmarks/eligibility_v1.json").read_text())
    for case in benchmark["cases"]:
        result = evaluate_query([case["scheme_id"]], [case["scheme_id"]], {case["scheme_id"]: case}, 5)
        assert result["precision_at_k"] is result["ndcg_at_k"] is None
        assert result["exclusions"]


def test_holdouts_check_both_entities_not_only_pairs():
    citizens = {"train": ["c1"], "development": ["c2"], "test": ["c3"]}
    schemes = {"train": ["s1"], "development": ["s2"], "test": ["s3"]}
    validate_holdouts(citizens, schemes)
    for overlapping in ("citizen", "scheme"):
        c, s = dict(citizens), dict(schemes)
        target = c if overlapping == "citizen" else s
        target["test"] = target["train"]
        with pytest.raises(ValueError, match=overlapping):
            validate_holdouts(c, s)
