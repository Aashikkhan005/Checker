"""Model training pipeline for scheme eligibility scoring.

Constructs training datasets of user-scheme interactions, trains a calibrated
logistic regression model, and serializes the model artifact to disk.
"""

from __future__ import annotations

import logging
import pickle
from pathlib import Path
from typing import Optional

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from app.config import config
from app.models import Scheme, UserProfile
from app.services.eligibility import default_rule_engine, load_schemes
from app.services.scoring import extract_features

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logger = logging.getLogger(__name__)


def generate_training_data() -> tuple[np.ndarray, np.ndarray]:
    """Synthesize representative training pairs between users and schemes.

    Generates positive and negative interactions covering diverse demographics
    to train the relevance scoring classifier.

    Returns:
        X (features array of shape (N, 5)), y (target labels of shape (N,)).
    """
    schemes = load_schemes()

    sample_profiles = [
        # Highly eligible students
        UserProfile(age=19, income=180_000, student=True, category="OBC", gender="MALE", state="Maharashtra"),
        UserProfile(age=21, income=220_000, student=True, category="SC", gender="FEMALE", state="Uttar Pradesh"),
        UserProfile(age=18, income=150_000, student=True, category="ST", gender="FEMALE", state="Assam"),
        UserProfile(age=20, income=400_000, student=True, category="GENERAL", gender="MALE", state="Delhi"),
        # Working professionals / entrepreneurs
        UserProfile(age=28, income=600_000, student=False, category="GENERAL", gender="MALE", state="Karnataka"),
        UserProfile(age=32, income=350_000, student=False, category="OBC", gender="FEMALE", state="Gujarat"),
        UserProfile(age=40, income=200_000, student=False, category="SC", gender="MALE", state="Bihar"),
        # Ineligible edge-cases
        UserProfile(age=12, income=100_000, student=True, category="GENERAL", gender="FEMALE", state="Punjab"),
        UserProfile(age=55, income=1_500_000, student=False, category="GENERAL", gender="MALE", state="Delhi"),
        UserProfile(age=24, income=900_000, student=True, category="GENERAL", gender="MALE", state="Kerala"),
    ]

    features_list: list[np.ndarray] = []
    labels: list[int] = []

    for user in sample_profiles:
        for scheme in schemes:
            feats = extract_features(user, scheme)
            features_list.append(feats)

            eval_res = default_rule_engine.evaluate(user, scheme)
            labels.append(1 if eval_res.is_eligible else 0)

    return np.array(features_list), np.array(labels)


def train_and_save(output_path: Optional[Path] = None) -> None:
    """Train the logistic regression scoring pipeline and serialize it to disk.

    Args:
        output_path: Optional destination path; defaults to config.MODEL_PATH.
    """
    target_path = output_path or config.MODEL_PATH
    target_path.parent.mkdir(parents=True, exist_ok=True)

    logger.info("Generating training dataset from scheme specifications...")
    X, y = generate_training_data()

    logger.info("Training feature-scaled Logistic Regression on %d samples (positive=%d)...", len(y), int(sum(y)))
    pipeline = Pipeline([
        ("scaler", StandardScaler()),
        ("classifier", LogisticRegression(random_state=42, class_weight="balanced")),
    ])
    pipeline.fit(X, y)

    score = pipeline.score(X, y)
    logger.info("Training accuracy: %.2f%%", score * 100.0)

    with target_path.open("wb") as f:
        pickle.dump(pipeline, f)

    logger.info("Model pipeline successfully saved to: %s", target_path)


if __name__ == "__main__":
    train_and_save()
