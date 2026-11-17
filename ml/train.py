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
from app.services.eligibility import load_schemes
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
        UserProfile(age=19, income=180_000, student=True, category="OBC"),
        UserProfile(age=21, income=220_000, student=True, category="SC"),
        UserProfile(age=18, income=150_000, student=True, category="ST"),
        UserProfile(age=20, income=400_000, student=True, category="GENERAL"),
        # Working professionals / entrepreneurs
        UserProfile(age=28, income=600_000, student=False, category="GENERAL"),
        UserProfile(age=32, income=350_000, student=False, category="OBC"),
        UserProfile(age=40, income=200_000, student=False, category="SC"),
        # Ineligible edge-cases
        UserProfile(age=14, income=100_000, student=True, category="GENERAL"),  # Underage
        UserProfile(age=55, income=1_500_000, student=False, category="GENERAL"),  # High income
        UserProfile(age=24, income=900_000, student=True, category="GENERAL"),  # Above scholarship limit
        UserProfile(age=22, income=250_000, student=False, category="ST"),  # Non-student applying for scholarship
    ]

    features_list: list[np.ndarray] = []
    labels: list[int] = []

    for user in sample_profiles:
        for scheme in schemes:
            feats = extract_features(user, scheme)
            features_list.append(feats)

            # Ground truth label: 1 if all criteria satisfied, else 0
            is_valid_age = user.age >= scheme.min_age and (scheme.max_age is None or user.age <= scheme.max_age)
            is_valid_income = user.income <= scheme.max_income
            is_valid_category = "ALL" in scheme.category or user.category in scheme.category
            is_valid_student = user.student == scheme.student

            label = 1 if (is_valid_age and is_valid_income and is_valid_category and is_valid_student) else 0
            labels.append(label)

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

    logger.info("Training feature-scaled Logistic Regression on %d samples...", len(y))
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
