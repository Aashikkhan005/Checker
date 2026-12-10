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


def test_category_targeted_empty_and_unrestricted_quotas():
    """Empty categories or unrestricted ['All'] must yield 0.5 without iterating category string."""
    idx = FEATURE_NAMES.index("category_targeted")
    user = UserProfile(age=25, income=100_000, category="SC")

    # Empty categories list with a topic string in scheme.category (production shape)
    empty_quota_scheme = Scheme(name="Open Scheme", categories=[], category="Social welfare & Empowerment")
    assert extract_features(user, empty_quota_scheme)[idx] == 0.5

    # Explicit unrestricted quota list
    unrestricted_scheme = Scheme(name="All Scheme", categories=["All"], category="Education")
    assert extract_features(user, unrestricted_scheme)[idx] == 0.5


def test_category_targeted_explicitly_targeted_and_unknown_user():
    """Explicitly targeted quotas must return 1.0 on match and 0.0 on mismatch or Unknown."""
    idx = FEATURE_NAMES.index("category_targeted")
    targeted_scheme = Scheme(name="SC/ST Scheme", categories=["SC", "ST"], category="Welfare")

    assert extract_features(UserProfile(category="SC"), targeted_scheme)[idx] == 1.0
    assert extract_features(UserProfile(category="General"), targeted_scheme)[idx] == 0.0
    assert extract_features(UserProfile(category="Unknown"), targeted_scheme)[idx] == 0.0
    assert extract_features(UserProfile(category=None), targeted_scheme)[idx] == 0.0

    # Unknown user on unrestricted scheme stays neutral (0.5)
    open_scheme = Scheme(name="Open Scheme", categories=[], category="General")
    assert extract_features(UserProfile(category="Unknown"), open_scheme)[idx] == 0.5


def test_feature_version_compatibility_protection(tmp_path: Path, sample_user, sample_scheme):
    """Verify compatible metadata loads model, while incompatible or missing metadata uses heuristic fallback."""
    import json

    import joblib
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import StandardScaler

    from app.services.scoring import FEATURE_VERSION

    rng = np.random.default_rng(42)
    x_train = rng.normal(size=(20, len(FEATURE_NAMES)))
    y_train = np.array([0, 1] * 10)
    pipeline = Pipeline([("scaler", StandardScaler()), ("clf", LogisticRegression())])
    pipeline.fit(x_train, y_train)

    model_copy = tmp_path / "model.joblib"
    joblib.dump(pipeline, model_copy)

    # 1. Compatible metadata loads the model
    compat_meta = tmp_path / "compat_meta.json"
    compat_meta.write_text(
        json.dumps({"version": "2.0.0", "feature_version": FEATURE_VERSION, "features": FEATURE_NAMES})
    )
    compat_scorer = SchemeScorer(model_path=model_copy, metadata_path=compat_meta)
    assert compat_scorer.model is not None
    assert 0.0 <= compat_scorer.score(sample_user, sample_scheme) <= 100.0

    # 2. Incompatible feature_version rejects model and uses heuristic fallback
    incompat_meta = tmp_path / "incompat_meta.json"
    incompat_meta.write_text(json.dumps({"version": "1.0.0", "feature_version": "1.0", "features": FEATURE_NAMES}))
    incompat_scorer = SchemeScorer(model_path=model_copy, metadata_path=incompat_meta)
    assert incompat_scorer.model is None
    assert incompat_scorer.score(sample_user, sample_scheme) == incompat_scorer.compute_heuristic_score(
        sample_user, sample_scheme
    )

    # 3. Missing metadata file rejects model and uses heuristic fallback
    missing_meta = tmp_path / "does_not_exist.json"
    missing_scorer = SchemeScorer(model_path=model_copy, metadata_path=missing_meta)
    assert missing_scorer.model is None
    assert missing_scorer.score(sample_user, sample_scheme) == missing_scorer.compute_heuristic_score(
        sample_user, sample_scheme
    )
