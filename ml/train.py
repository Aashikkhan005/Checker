"""Defensible ML pipeline for scheme match confidence and ranking.

Trains a calibrated classifier on a synthetic demographic dataset generated from
official criteria, evaluates train/test performance with standard classification
metrics, and serializes the pipeline using joblib alongside metadata JSON.
"""

from __future__ import annotations

import datetime
import json
import logging
import random
from pathlib import Path

import joblib
import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    accuracy_score,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
)
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from app.config import config
from app.models import UserProfile
from app.services.eligibility import default_rule_engine, load_schemes
from app.services.scoring import FEATURE_NAMES, extract_features

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logger = logging.getLogger(__name__)

# Fixed random seeds for full reproducibility
SEED = 42
random.seed(SEED)
np.random.seed(SEED)


def generate_synthetic_citizens(n_samples: int = 200) -> list[UserProfile]:
    """Generate diverse synthetic citizen profiles across demographic distributions.

    DISCLAIMER: This dataset is entirely synthetic and procedurally generated for
    model ranking demonstration and research. No real personal citizen data is used.

    Args:
        n_samples: Number of distinct citizen profiles to generate.

    Returns:
        List of UserProfile instances with varied age, income, category, and domicile.
    """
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
        age_group = random.choices(["student_age", "working_age", "senior_age"], weights=[0.40, 0.45, 0.15])[0]  # nosec B311
        if age_group == "student_age":
            age = random.randint(15, 25)  # nosec B311
            is_student = random.random() < 0.85  # nosec B311
        elif age_group == "working_age":
            age = random.randint(26, 50)  # nosec B311
            is_student = random.random() < 0.05  # nosec B311
        else:
            age = random.randint(51, 75)  # nosec B311
            is_student = False

        # Income distribution: weighted towards low and middle income brackets
        income_tier = random.choices(["low", "lower_middle", "middle", "high"], weights=[0.40, 0.35, 0.20, 0.05])[0]  # nosec B311
        if income_tier == "low":
            income = random.randint(30_000, 220_000)  # nosec B311
        elif income_tier == "lower_middle":
            income = random.randint(220_000, 450_000)  # nosec B311
        elif income_tier == "middle":
            income = random.randint(450_000, 900_000)  # nosec B311
        else:
            income = random.randint(900_000, 2_000_000)  # nosec B311

        category = random.choices(categories, weights=category_weights)[0]  # nosec B311
        gender = random.choices(genders, weights=gender_weights)[0]  # nosec B311
        state = random.choice(states)  # nosec B311

        profiles.append(
            UserProfile(
                age=age,
                income=income,
                student=is_student,
                category=category,
                gender=gender,
                state=state,
            )
        )

    return profiles


def generate_dataset(n_citizens: int = 160, noise_rate: float = 0.05) -> tuple[np.ndarray, np.ndarray, list[dict]]:
    """Construct paired citizen-scheme interaction dataset with controlled noise.

    Args:
        n_citizens: Number of synthetic citizens (multiplied by scheme catalog size).
        noise_rate: Probability of flipping binary label to simulate real-world noise.

    Returns:
        X (feature matrix), y (binary labels), records (audit list).
    """
    schemes = load_schemes()
    citizens = generate_synthetic_citizens(n_citizens)

    X_list: list[np.ndarray] = []
    y_list: list[int] = []
    audit_records: list[dict] = []

    for citizen in citizens:
        for scheme in schemes:
            feats = extract_features(citizen, scheme)
            X_list.append(feats)

            # Ground truth label evaluated via rule engine
            eval_res = default_rule_engine.evaluate(citizen, scheme)
            label = 1 if eval_res.is_eligible else 0

            # Add controlled label noise (e.g. document rejection, quota exhaustion)
            if random.random() < noise_rate:  # nosec B311
                label = 1 - label

            y_list.append(label)
            audit_records.append(
                {
                    "user_age": citizen.age,
                    "user_income": citizen.income,
                    "user_category": citizen.category,
                    "user_student": citizen.student,
                    "scheme_name": scheme.name,
                    "label": label,
                }
            )

    return np.array(X_list, dtype=np.float64), np.array(y_list, dtype=np.int32), audit_records


def train_and_evaluate(
    model_path: Path | None = None,
    metadata_path: Path | None = None,
) -> dict:
    """Execute complete train-test pipeline and save artifacts to disk.

    Args:
        model_path: Destination for joblib serialized pipeline.
        metadata_path: Destination for metrics metadata JSON.

    Returns:
        Dictionary containing comprehensive evaluation metrics.
    """
    target_model_path = model_path or config.MODEL_PATH
    target_metadata_path = metadata_path or config.METADATA_PATH

    target_model_path.parent.mkdir(parents=True, exist_ok=True)
    target_metadata_path.parent.mkdir(parents=True, exist_ok=True)

    logger.info("Generating synthetic citizen-scheme dataset...")
    X, y, _ = generate_dataset(n_citizens=160, noise_rate=0.05)
    total_samples = len(y)
    positives = int(np.sum(y))
    logger.info("Generated %d samples (%d positive, %d negative)", total_samples, positives, total_samples - positives)

    # 80/20 Stratified train-test split
    X_train, X_test, y_train, y_test = train_test_split(X, y, test_size=0.20, random_state=SEED, stratify=y)

    logger.info("Training feature-scaled Logistic Regression on %d training rows...", len(y_train))
    pipeline = Pipeline(
        [
            ("scaler", StandardScaler()),
            (
                "classifier",
                LogisticRegression(
                    C=1.0,
                    max_iter=1000,
                    class_weight="balanced",
                    random_state=SEED,
                ),
            ),
        ]
    )

    pipeline.fit(X_train, y_train)

    # Evaluation on held-out test split
    y_pred = pipeline.predict(X_test)
    y_proba = pipeline.predict_proba(X_test)[:, 1]

    acc = float(accuracy_score(y_test, y_pred))
    prec = float(precision_score(y_test, y_pred, zero_division=0))
    rec = float(recall_score(y_test, y_pred, zero_division=0))
    f1 = float(f1_score(y_test, y_pred, zero_division=0))
    auc = float(roc_auc_score(y_test, y_proba))
    cm = confusion_matrix(y_test, y_pred)

    tn, fp, fn, tp = [int(v) for v in cm.ravel()]

    metrics = {
        "model_name": "SchemeMatchConfidenceRanker",
        "version": "1.0.0",
        "training_date": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "algorithm": "LogisticRegression (with StandardScaler)",
        "dataset": {
            "type": "synthetic_procedural",
            "noise_rate": 0.05,
            "total_samples": total_samples,
            "train_samples": len(y_train),
            "test_samples": len(y_test),
        },
        "features": FEATURE_NAMES,
        "metrics": {
            "accuracy": round(acc, 4),
            "precision": round(prec, 4),
            "recall": round(rec, 4),
            "f1_score": round(f1, 4),
            "roc_auc": round(auc, 4),
            "confusion_matrix": {
                "true_negatives": tn,
                "false_positives": fp,
                "false_negatives": fn,
                "true_positives": tp,
            },
        },
    }

    # Print clean evaluation report
    print("\n" + "=" * 60)
    print("             MODEL EVALUATION REPORT")
    print("=" * 60)
    print(f"Total Samples:     {total_samples} (Train: {len(y_train)}, Test: {len(y_test)})")
    print(f"Features (No Leak): {len(FEATURE_NAMES)} continuous & categorical ratios")
    print(f"Accuracy:          {acc * 100:.2f}%")
    print(f"Precision:         {prec * 100:.2f}%")
    print(f"Recall:            {rec * 100:.2f}%")
    print(f"F1 Score:          {f1 * 100:.2f}%")
    print(f"ROC-AUC:           {auc:.4f}")
    print("\nConfusion Matrix (Held-out Test Split):")
    print(f"  TN (Correct Disqualified): {tn:4d}  |  FP (False Match):    {fp:4d}")
    print(f"  FN (Missed Match):         {fn:4d}  |  TP (Correct Match):  {tp:4d}")
    print("=" * 60 + "\n")

    # Serialize trained pipeline with joblib
    joblib.dump(pipeline, target_model_path)
    logger.info("Saved trained pipeline with joblib to: %s", target_model_path)

    # Save metadata JSON
    with target_metadata_path.open("w", encoding="utf-8") as f:
        json.dump(metrics, f, indent=2)
    logger.info("Saved model evaluation metadata to: %s", target_metadata_path)

    return metrics


if __name__ == "__main__":
    train_and_evaluate()
