"""Scheme relevance and eligibility scoring service.

Combines rule-based feature extraction with machine learning inference to compute
a normalized fit score (0.0 - 100.0%) for each scheme relative to the user.
Handles optional or missing profile fields safely.
"""

from __future__ import annotations

import logging
import pickle
from pathlib import Path
from typing import Optional, Sequence

import numpy as np

from app.config import config
from app.models import EligibilityResult, Scheme, UserProfile

logger = logging.getLogger(__name__)


def extract_features(user: UserProfile, scheme: Scheme) -> np.ndarray:
    """Extract joint feature vector between applicant and scheme.

    Handles None values in UserProfile safely.

    Features:
        0: Normalized age above minimum
        1: Income consumption ratio (user_income / scheme_max_income)
        2: Quota specificity (1 if user's category specifically listed in scheme, else 0.5)
        3: Student alignment (1 if user.student == scheme.student, else 0)
        4: Normalized income headroom in lakhs

    Args:
        user: Applicant user profile.
        scheme: Government scheme criteria.

    Returns:
        1D numpy array of shape (5,) with float values.
    """
    user_age = user.age if user.age is not None else scheme.min_age
    user_income = user.income if user.income is not None else scheme.max_income
    user_category = user.category if user.category is not None else "GENERAL"
    user_student = user.student if user.student is not None else False

    age_delta = max(0.0, float(user_age - scheme.min_age))
    income_ratio = float(user_income) / float(max(scheme.max_income, 1))
    is_targeted_category = 1.0 if user_category in scheme.category and "ALL" not in scheme.category else 0.5
    student_match = 1.0 if user_student == scheme.student else 0.0
    income_headroom = max(0.0, float(scheme.max_income - user_income)) / 100_000.0

    return np.array([age_delta, income_ratio, is_targeted_category, student_match, income_headroom], dtype=np.float64)


class SchemeScorer:
    """Scoring engine with trained model loading and heuristic fallback."""

    def __init__(self, model_path: Optional[Path] = None) -> None:
        """Initialize scorer with model path.

        Args:
            model_path: Optional path to serialized pickle model.
        """
        self.model_path = model_path or config.MODEL_PATH
        self.model = self._load_model()

    def _load_model(self) -> Optional[object]:
        """Safely load trained scikit-learn model from disk."""
        if not self.model_path.exists():
            logger.info("ML model file not found at %s. Using heuristic scoring.", self.model_path)
            return None
        try:
            with self.model_path.open("rb") as f:
                model = pickle.load(f)
            logger.info("Successfully loaded ML model from %s", self.model_path)
            return model
        except Exception as e:
            logger.warning("Failed to load ML model from %s (%s). Using fallback.", self.model_path, e)
            return None

    def compute_heuristic_score(self, user: UserProfile, scheme: Scheme) -> float:
        """Calculate transparent heuristic relevance score (0-100%).

        Weights:
            - Need-based income headroom: up to 50 pts
            - Category alignment / reservation focus: up to 30 pts
            - Student alignment: up to 20 pts
        """
        user_income = user.income if user.income is not None else scheme.max_income
        user_category = user.category if user.category is not None else "GENERAL"
        user_student = user.student if user.student is not None else False

        # Income factor
        headroom_ratio = max(0.0, 1.0 - (float(user_income) / float(max(scheme.max_income, 1))))
        income_score = headroom_ratio * 50.0

        # Category factor
        if user_category in scheme.category and "ALL" not in scheme.category:
            category_score = 30.0
        elif "ALL" in scheme.category:
            category_score = 20.0
        else:
            category_score = 5.0

        # Student status factor
        student_score = 20.0 if user_student == scheme.student else 5.0

        total = income_score + category_score + student_score
        return round(float(np.clip(total, 5.0, 99.0)), 1)

    def score(self, user: UserProfile, scheme: Scheme) -> float:
        """Score a user's relevance/priority for a specific scheme.

        Args:
            user: Applicant user profile.
            scheme: Government scheme.

        Returns:
            Confidence/relevance score between 0.0 and 100.0.
        """
        if self.model is not None and hasattr(self.model, "predict_proba"):
            try:
                features = extract_features(user, scheme).reshape(1, -1)
                prob = self.model.predict_proba(features)[0][1]
                return round(float(prob * 100.0), 1)
            except Exception as e:
                logger.warning("Model inference failed (%s); reverting to heuristic.", e)

        return self.compute_heuristic_score(user, scheme)

    def score_results(
        self, user: UserProfile, results: Sequence[EligibilityResult]
    ) -> list[EligibilityResult]:
        """Attach calculated scores to a sequence of eligibility results.

        Args:
            user: Applicant user profile.
            results: Sequence of eligibility results to score.

        Returns:
            List of results with updated scores, sorted by score descending.
        """
        scored_results: list[EligibilityResult] = []
        for res in results:
            res.score = self.score(user, res.scheme)
            scored_results.append(res)

        return sorted(scored_results, key=lambda r: r.score, reverse=True)


# Module-level default scorer instance
default_scorer = SchemeScorer()
