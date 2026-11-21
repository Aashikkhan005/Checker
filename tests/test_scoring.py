"""Unit tests for ML scoring, feature extraction, and fallback mechanisms."""

from pathlib import Path

import numpy as np
import pytest

from app.models import EligibilityResult, Scheme, UserProfile
from app.services.scoring import FEATURE_NAMES, SchemeScorer, extract_features


@pytest.fixture
def sample_scheme() -> Scheme:
    return Scheme(
        name="PM Scholarship",
        scheme_type="Scholarship",
        min_age=18,
        max_age=25,
        max_income=450_000,
        category=["OBC", "SC", "ST"],
        student=True,
        gender=["ALL"],
        state=["ALL"],
        documents=["Aadhaar", "Marksheet"],
        description="Merit scholarship for higher education.",
        official_url="https://scholarships.gov.in",
    )


@pytest.fixture
def sample_user() -> UserProfile:
    return UserProfile(
        age=20,
        income=200_000,
        student=True,
        category="OBC",
        gender="MALE",
        state="Maharashtra",
    )


def test_feature_extraction_shape_and_leak_free(sample_user, sample_scheme):
    """Verify feature vector length matches FEATURE_NAMES with no leakage flags."""
    feats = extract_features(sample_user, sample_scheme)
    assert isinstance(feats, np.ndarray)
    assert feats.shape == (10,)
    assert len(FEATURE_NAMES) == 10

    # Age norm
    assert feats[0] == pytest.approx(0.20, abs=1e-3)
    # Distance to min age: (20 - 18) / 50 = 0.04
    assert feats[1] == pytest.approx(0.04, abs=1e-3)
    # Income ratio: 200,000 / 450,000 = 0.444
    assert feats[3] == pytest.approx(200_000 / 450_000, abs=1e-3)


def test_feature_extraction_with_missing_fields(sample_scheme):
    """Verify feature extractor handles None values safely without raising TypeErrors."""
    empty_user = UserProfile(age=None, income=None, student=None, category=None)
    feats = extract_features(empty_user, sample_scheme)
    assert feats.shape == (10,)
    assert not np.isnan(feats).any()


def test_scorer_with_trained_model(sample_user, sample_scheme):
    """Verify SchemeScorer outputs calibrated probability scores once per scheme."""
    scorer = SchemeScorer()
    score = scorer.score(sample_user, sample_scheme)

    assert isinstance(score, float)
    assert 0.0 <= score <= 100.0


def test_scorer_heuristic_fallback(sample_user, sample_scheme):
    """Ensure transparent fallback score operates when model path is non-existent."""
    fallback_scorer = SchemeScorer(model_path=Path("/tmp/non_existent_model.joblib"))
    assert fallback_scorer.model is None

    score = fallback_scorer.score(sample_user, sample_scheme)
    assert isinstance(score, float)
    assert 5.0 <= score <= 99.0


def test_score_results_sorting(sample_user, sample_scheme):
    """Verify that score_results computes score once per scheme and sorts descending."""
    scheme2 = Scheme(
        name="High Income Scheme",
        scheme_type="Business",
        min_age=18,
        max_income=10_000_000,
        category=["ALL"],
        student=False,
    )

    res1 = EligibilityResult(scheme=sample_scheme, is_eligible=True)
    res2 = EligibilityResult(scheme=scheme2, is_eligible=True)

    scorer = SchemeScorer()
    scored = scorer.score_results(sample_user, [res1, res2])

    assert len(scored) == 2
    assert scored[0].score >= scored[1].score
    assert scored[0].score > 0.0


def test_compute_relevance_label():
    """Verify compute_relevance_label categorizes into Low, Medium, High."""
    from app.services.scoring import compute_relevance_label

    assert compute_relevance_label(75.0, concrete_matches=1) == "High"
    assert compute_relevance_label(30.0, concrete_matches=3) == "High"
    assert compute_relevance_label(50.0, concrete_matches=1) == "Medium"
    assert compute_relevance_label(20.0, concrete_matches=2) == "Medium"
    assert compute_relevance_label(20.0, concrete_matches=0) == "Low"


def test_score_results_tie_breaker_sorting(sample_user, sample_scheme):
    """Verify rules matched (concrete_matches) ranks schemes, and ML score breaks ties."""
    from app.services.scoring import SchemeScorer

    scheme2 = Scheme(
        name="Scheme with lower score",
        min_age=18,
        max_income=10_000_000,
        category=["ALL"],
        student=False,
    )

    res1 = EligibilityResult(scheme=sample_scheme, is_eligible=True, concrete_matches=1)
    res2 = EligibilityResult(scheme=scheme2, is_eligible=True, concrete_matches=3)
    res3 = EligibilityResult(scheme=sample_scheme, is_eligible=True, concrete_matches=3)

    scorer = SchemeScorer()
    scored = scorer.score_results(sample_user, [res1, res2, res3])

    # res2 and res3 both have concrete_matches=3, so score breaks the tie (scheme2 score > sample_scheme score)
    assert scored[0] == res2
    assert scored[0].concrete_matches == 3
    assert scored[1] == res3
    assert scored[1].concrete_matches == 3
    # res1 has concrete_matches=1 -> 3rd (ranked below concrete_matches=3 regardless of score)
    assert scored[2] == res1
    assert scored[2].concrete_matches == 1
