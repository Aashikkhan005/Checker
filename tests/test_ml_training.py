"""Candidate training checks; small fixtures are not independent relevance labels."""

import json
from dataclasses import asdict

import joblib
import numpy as np
import pytest

from app.models import Scheme, UserProfile
from app.services.scoring import FEATURE_NAMES, FEATURE_VERSION, SchemeScorer, extract_features
from ml.train import (
    classification_metrics,
    fit_candidate,
    generate_synthetic_citizens,
    make_dataset,
    run_experiment,
    scheme_families,
    split_groups,
)
from scripts.compare_ml_scoring import strict_ml_scores


def training_part():
    rng = np.random.default_rng(42)
    return {"x": rng.normal(size=(20, 10)).tolist(), "y": [0, 1] * 10, "possible": 0}


def test_generator_and_fits_repeat_without_global_rng_state():
    first = [asdict(c) for c in generate_synthetic_citizens(20)]
    generate_synthetic_citizens(7, seed=19)
    assert first == [asdict(c) for c in generate_synthetic_citizens(20)]
    assert first != [asdict(c) for c in generate_synthetic_citizens(20, seed=19)]
    part = training_part()
    one, two = fit_candidate(part), fit_candidate(part)
    np.testing.assert_array_equal(one.predict_proba(part["x"]), two.predict_proba(part["x"]))
    np.testing.assert_allclose(one["scaler"].mean_, np.mean(part["x"], axis=0))
    assert int(one["scaler"].n_samples_seen_) == len(part["y"])


def test_grouped_splits_unknown_exclusion_and_no_pair_overlap():
    citizens = [UserProfile(age=age, bpl=bpl) for age in range(50, 70) for bpl in (True, False, None)]
    schemes = [Scheme(id=f"s{i}", name=f"Scheme {chr(65 + i)}", min_age=60, bpl_required=True) for i in range(10)]
    data, manifest = make_dataset(citizens, schemes)
    assert (data, manifest) == make_dataset(citizens, schemes)
    assert sum(part["possible"] for part in data.values()) > 0
    assert all(label in (0, 1) for part in data.values() for label in part["y"])
    assert set(data["train"]["y"]) == {0, 1}
    train_c = set(manifest["citizens"]["train"])
    train_s = set(manifest["schemes"]["train"])
    used: set[tuple[str, str]] = set()
    for name, part in data.items():
        pairs = {tuple(pair) for pair in part["pairs"]}
        assert not pairs & used
        used |= pairs
        if name == "both_unseen":
            assert all(cid not in train_c and manifest["scheme_families"][sid] not in train_s for cid, sid in pairs)


def test_family_grouping_is_transitive_and_order_independent():
    schemes = [
        Scheme(id="a", name="Benefit (2025)", eligibility_text="Rule A"),
        Scheme(id="b", name="Benefit (2026)", eligibility_text="Rule B"),
        Scheme(id="c", name="Different", eligibility_text="Rule B"),
    ]
    families = scheme_families(schemes)
    assert len(set(families.values())) == 1
    assert families == scheme_families(list(reversed(schemes)))
    with pytest.raises(ValueError):
        split_groups(["a", "a"], 42)


def test_candidate_feature_contract_and_safe_fallback(tmp_path):
    model_path, metadata_path = tmp_path / "model.joblib", tmp_path / "metadata.json"
    joblib.dump(fit_candidate(training_part()), model_path)
    metadata = {"feature_version": FEATURE_VERSION, "features": FEATURE_NAMES}
    metadata_path.write_text(json.dumps(metadata))
    user, scheme = UserProfile(age=65), Scheme(min_age=60, category="Welfare")
    features = extract_features(user, scheme)
    assert features.shape == (10,) and np.isfinite(features).all()
    # v2.0 domain labels must not masquerade as reservation quota characters.
    np.testing.assert_array_equal(features, extract_features(user, Scheme(min_age=60, category="Education")))
    candidate = SchemeScorer(model_path, metadata_path)
    assert strict_ml_scores(candidate, [(user, scheme)])[1] == "available"
    metadata["features"] = list(reversed(FEATURE_NAMES))
    metadata_path.write_text(json.dumps(metadata))
    incompatible = SchemeScorer(model_path, metadata_path)
    assert incompatible.model is None
    assert incompatible.score(user, scheme) == incompatible.compute_heuristic_score(user, scheme)
    metadata_path.write_text(json.dumps({"feature_version": FEATURE_VERSION, "features": FEATURE_NAMES}))
    model_path.write_bytes(b"invalid candidate")
    corrupt = SchemeScorer(model_path, metadata_path)
    assert corrupt.model is None
    assert corrupt.score(user, scheme) == corrupt.compute_heuristic_score(user, scheme)
    missing = SchemeScorer(tmp_path / "missing.joblib", metadata_path)
    assert missing.model is None


def test_no_overwrite_and_undefined_auc(tmp_path):
    with pytest.raises(FileExistsError):
        run_experiment(tmp_path)
    with pytest.raises(ValueError):
        fit_candidate({"x": [[0] * 10], "y": [0]})
    model = fit_candidate(training_part())
    empty = classification_metrics(model, {"x": [], "y": [], "possible": 3})
    assert empty["metrics"] is None and empty["possible_excluded"] == 3
    metrics = classification_metrics(model, {"x": [[0] * 10], "y": [0], "possible": 0})
    assert metrics["metrics"]["roc_auc"] is None
    assert metrics["metrics"]["recall"] is None
    assert metrics["metrics"]["f1"] is None
