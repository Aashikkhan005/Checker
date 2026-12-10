"""Offline v2.0 rule-surrogate experiment. Never activates a production model."""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import random
import re
from collections import Counter
from dataclasses import asdict
from importlib.metadata import version
from pathlib import Path
from typing import Any

import joblib
import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, confusion_matrix, f1_score, precision_score, recall_score, roc_auc_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from app.config import config
from app.models import UserProfile
from app.services.eligibility import default_rule_engine, load_schemes
from app.services.scoring import FEATURE_NAMES, FEATURE_VERSION, SchemeScorer, extract_features
from scripts.compare_ml_scoring import compare
from scripts.ranking_metrics import validate_holdouts

ROOT = Path(__file__).resolve().parents[1]
SEED = 42


def generate_synthetic_citizens(n_samples: int = 200, seed: int = 42) -> list[UserProfile]:
    """Generate diverse synthetic citizen profiles across demographic distributions.

    DISCLAIMER: This dataset is entirely synthetic and procedurally generated for
    model ranking demonstration and research. No real personal citizen data is used.

    Args:
        n_samples: Number of distinct citizen profiles to generate.

    Returns:
        List of UserProfile instances with varied age, income, category, and domicile.
    """
    rng = random.Random(seed)  # nosec B311
    categories = ["GENERAL", "OBC", "SC", "ST", "EWS", "Minority"]
    category_weights = [0.35, 0.30, 0.15, 0.08, 0.07, 0.05]

    genders = ["FEMALE", "MALE"]
    gender_weights = [0.49, 0.51]

    states = [
        "Maharashtra",
        "Uttar Pradesh",
        "Bihar",
        "Tamil Nadu",
        "Delhi",
        "Karnataka",
        "Gujarat",
        "Kerala",
        "Punjab",
        "West Bengal",
        "Rajasthan",
        "Madhya Pradesh",
        "Assam",
        "Odisha",
    ]

    profiles: list[UserProfile] = []

    for _ in range(n_samples):
        # Age distribution: mix of young students, working adults, and seniors
        age_group = rng.choices(["student_age", "working_age", "senior_age"], weights=[0.40, 0.45, 0.15])[0]  # nosec B311
        if age_group == "student_age":
            age = rng.randint(15, 25)  # nosec B311
            is_student = rng.random() < 0.85  # nosec B311
        elif age_group == "working_age":
            age = rng.randint(26, 50)  # nosec B311
            is_student = rng.random() < 0.05  # nosec B311
        else:
            age = rng.randint(51, 75)  # nosec B311
            is_student = False

        # Income distribution: weighted towards low and middle income brackets
        income_tier = rng.choices(["low", "lower_middle", "middle", "high"], weights=[0.40, 0.35, 0.20, 0.05])[0]  # nosec B311
        if income_tier == "low":
            income = rng.randint(30_000, 220_000)  # nosec B311
        elif income_tier == "lower_middle":
            income = rng.randint(220_000, 450_000)  # nosec B311
        elif income_tier == "middle":
            income = rng.randint(450_000, 900_000)  # nosec B311
        else:
            income = rng.randint(900_000, 2_000_000)  # nosec B311

        category = rng.choices(categories, weights=category_weights)[0]  # nosec B311
        gender = rng.choices(genders, weights=gender_weights)[0]  # nosec B311
        state = rng.choice(states)  # nosec B311

        profiles.append(
            UserProfile(
                age=age,
                income=income,
                student=is_student,
                category=category,
                gender=gender,
                state=state,
                bpl=rng.choice([True, False, None]),
                disability=rng.choice([True, False, None]),
                widow=rng.choice([False, None]) if age < 18 else rng.choice([True, False, None]),
                farmer=rng.choice([False, None]) if age < 18 else rng.choice([True, False, None]),
            )
        )

    return profiles


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def split_groups(ids, seed):
    ids = sorted(set(ids))
    if len(ids) < 5:
        raise ValueError("At least five independent groups required")
    random.Random(seed).shuffle(ids)  # nosec B311
    first, second = int(len(ids) * 0.6), int(len(ids) * 0.8)
    return {"train": ids[:first], "development": ids[first:second], "test": ids[second:]}


def scheme_families(schemes):
    """Conservative automatic grouping: shared name or identical eligibility text.

    Semantic relatedness still requires human audit before independent-quality claims.
    """
    parent = {s.id: s.id for s in schemes}

    def root(key):
        while parent[key] != key:
            key = parent[key]
        return key

    seen: dict[tuple[str, str], str] = {}
    for scheme in sorted(schemes, key=lambda s: s.id):
        name = re.sub(r"\([^)]*\)|\d+", "", scheme.name.lower())
        for kind, text in (("name", name), ("criteria", scheme.eligibility_text or "")):
            normalized = " ".join(re.findall(r"\w+", text.lower()))
            if not normalized:
                continue
            key = (kind, normalized)
            if key in seen:
                parent[root(scheme.id)] = root(seen[key])
            else:
                seen[key] = scheme.id
    return {s.id: root(s.id) for s in schemes}


def make_dataset(citizens, schemes, seed=SEED, family_map=None):
    citizen_ids = [digest(asdict(c)) for c in citizens]
    families = family_map if family_map is not None else scheme_families(schemes)
    citizen_split = split_groups(citizen_ids, seed)
    scheme_split = split_groups([families[s.id] for s in schemes], seed + 1)
    validate_holdouts(citizen_split, scheme_split)
    c_part = {key: part for part, ids in citizen_split.items() for key in ids}
    s_part = {key: part for part, ids in scheme_split.items() for key in ids}
    data: dict[str, dict[str, Any]] = {
        key: {"x": [], "y": [], "possible": 0, "pairs": []}
        for key in ("train", "development", "new_citizens", "new_schemes", "both_unseen")
    }
    cell_names = {
        ("train", "train"): "train",
        ("development", "development"): "development",
        ("test", "train"): "new_citizens",
        ("train", "test"): "new_schemes",
        ("test", "test"): "both_unseen",
    }
    for citizen, cid in zip(citizens, citizen_ids, strict=True):
        for scheme in schemes:
            name = cell_names.get((c_part[cid], s_part[families[scheme.id]]))
            if name is None:
                continue
            part = data[name]
            result = default_rule_engine.evaluate(citizen, scheme)
            if result.status == "Possible":
                part["possible"] += 1
                continue
            part["x"].append(extract_features(citizen, scheme).tolist())
            part["y"].append(int(result.status == "Likely eligible"))
            part["pairs"].append([cid, scheme.id])
    manifest = {
        "citizens": citizen_split,
        "schemes": scheme_split,
        "scheme_families": {s.id: families[s.id] for s in schemes},
    }
    return data, manifest


def fit_candidate(part, seed=SEED):
    if set(part["y"]) != {0, 1}:
        raise ValueError("Training requires both clear rule-derived classes")
    pipeline = Pipeline(
        [
            ("scaler", StandardScaler()),
            ("classifier", LogisticRegression(C=1.0, class_weight="balanced", max_iter=1000, random_state=seed)),
        ]
    )
    pipeline.fit(np.asarray(part["x"]), np.asarray(part["y"]))
    return pipeline


def classification_metrics(model, part):
    y = np.asarray(part["y"])
    summary = {"rows": len(y), "class_counts": dict(Counter(part["y"])), "possible_excluded": part["possible"]}
    if not len(y):
        return dict(summary, metrics=None)
    prediction = model.predict(np.asarray(part["x"]))
    probability = model.predict_proba(np.asarray(part["x"]))[:, 1]
    return dict(
        summary,
        metrics={
            "accuracy": float(accuracy_score(y, prediction)),
            "majority_class_accuracy": float(max(np.mean(y == 0), np.mean(y == 1))),
            "precision": float(precision_score(y, prediction, zero_division=0)) if np.any(prediction == 1) else None,
            "recall": float(recall_score(y, prediction, zero_division=0)) if np.any(y == 1) else None,
            "f1": float(f1_score(y, prediction, zero_division=0)) if np.any(y == 1) else None,
            "roc_auc": float(roc_auc_score(y, probability)) if len(set(y)) == 2 else None,
            "confusion_matrix_labels_0_1": confusion_matrix(y, prediction, labels=[0, 1]).tolist(),
        },
    )


def run_experiment(output, n_citizens=120, n_schemes=240, seed=SEED):
    if n_citizens < 5 or n_schemes < 5:
        raise ValueError("At least five citizens and schemes required")
    output = Path(output).resolve()
    if output.exists():
        raise FileExistsError("Use a fresh candidate directory; artifacts are never overwritten")
    if output == Path(config.MODEL_PATH).parent.resolve():
        raise ValueError("Production model directory is forbidden")
    schemes = sorted(load_schemes(), key=lambda s: s.id)
    # Keep the public diagnostic schemes out of training, including their automatic families.
    benchmark = json.loads((ROOT / "data/benchmarks/eligibility_v1.json").read_text())
    benchmark_ids = {c["scheme_id"] for c in benchmark["cases"]}
    families = scheme_families(schemes)
    excluded_families = {families[key] for key in benchmark_ids}
    pool = [s for s in schemes if families[s.id] not in excluded_families]
    chosen = random.Random(seed).sample(pool, min(n_schemes, len(pool)))  # nosec B311
    citizens = generate_synthetic_citizens(n_citizens, seed)
    data, manifest = make_dataset(citizens, chosen, seed, families)
    model = fit_candidate(data["train"], seed)
    metrics = {name: classification_metrics(model, part) for name, part in data.items()}
    output.mkdir(parents=True)
    model_path = output / "model.joblib"
    joblib.dump(model, model_path)
    inputs = [
        ROOT / "data/schemes.json",
        ROOT / "app/services/eligibility.py",
        ROOT / "app/services/scoring.py",
        ROOT / "app/models.py",
        Path(__file__),
        ROOT / "scripts/compare_ml_scoring.py",
        ROOT / "scripts/ranking_metrics.py",
        ROOT / "data/benchmarks/eligibility_v1.json",
    ]
    metadata = {
        "version": "2.0.0-candidate.1",
        "feature_version": FEATURE_VERSION,
        "features": FEATURE_NAMES,
        "status": "candidate_not_activated",
        "feature_limitations": [
            "v2.0 frozen: missing student aliases No",
            "missing numeric inputs use scheme/default fills without indicators",
            "empty quotas alias ALL; no citizenship, retirement or BPL features",
        ],
        "grouping_limitations": "Automatic normalized name/exact criteria families; semantic audit outstanding",
        "seed": seed,
        "class_order": model.classes_.tolist(),
        "label_definition": "Rule surrogate: Likely eligible=1, Not eligible=0; Possible excluded; no flips",
        "parameters": {
            "citizens": n_citizens,
            "schemes": len(chosen),
            "C": 1.0,
            "class_weight": "balanced",
            "max_iter": 1000,
        },
        "input_sha256": {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in inputs},
        "dataset_sha256": digest(data),
        "model_sha256": hashlib.sha256(model_path.read_bytes()).hexdigest(),
        "environment": {
            "python": platform.python_version(),
            **{name: version(name) for name in ("numpy", "scikit-learn", "joblib", "pydantic")},
        },
        "constant_training_features": [FEATURE_NAMES[i] for i, value in enumerate(model["scaler"].var_) if value == 0],
        "synthetic_metrics": metrics,
        "independent_ranking_metrics": None,
        "decision": "NO-GO: independent ranking improvement unproven",
    }
    metadata_path = output / "metadata.json"
    metadata_path.write_text(json.dumps(metadata, indent=2, sort_keys=True) + "\n")
    (output / "splits.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    (output / "citizens.json").write_text(json.dumps([asdict(c) for c in citizens], indent=2) + "\n")
    candidate_scorer = SchemeScorer(model_path, metadata_path)
    comparison = compare(benchmark, [s for s in schemes if s.id in benchmark_ids], candidate_scorer)
    (output / "comparison.json").write_text(json.dumps(comparison, indent=2, sort_keys=True) + "\n")
    print(
        json.dumps(
            {
                "output": str(output),
                "synthetic_metrics": metrics,
                "ml_status": comparison["ml_status"],
                "decision": metadata["decision"],
            },
            indent=2,
        )
    )
    return metadata


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--citizens", type=int, default=120)
    parser.add_argument("--schemes", type=int, default=240)
    parser.add_argument("--seed", type=int, default=SEED)
    args = parser.parse_args()
    run_experiment(args.output, args.citizens, args.schemes, args.seed)


if __name__ == "__main__":
    main()
