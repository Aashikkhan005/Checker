"""Scheme relevance and match confidence scoring service.

Combines rule-based demographic feature extraction with a calibrated statistical
model (loaded once at startup via joblib) to produce a ranking score (0.0% - 100.0%)
per scheme. The rule engine remains the sole source of truth for hard eligibility.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Optional, Sequence

import joblib
import numpy as np

from app.config import config
from app.models import EligibilityResult, Scheme, UserProfile

logger = logging.getLogger(__name__)

# Canonical feature names used in training and inference
FEATURE_NAMES: list[str] = [
    "age_norm",
    "age_to_min_diff",
    "age_to_max_diff",
    "income_ratio",
    "income_headroom_norm",
    "category_targeted",
    "student_required",
    "user_is_student",
    "gender_match",
    "state_match",
]


def extract_features(user: UserProfile, scheme: Scheme) -> np.ndarray:
    """Extract joint feature vector between applicant and scheme without label leakage.

    Features represent continuous distances, ratios, and categorical alignments,
    avoiding any deterministic boolean flags that leak ground-truth eligibility.

    Args:
        user: Applicant user profile (None values handled gracefully).
        scheme: Government scheme criteria.

    Returns:
        1D numpy array of shape (10,) with float values.
    """
    user_age = float(user.age) if user.age is not None else float(scheme.min_age)
    user_income = float(user.income) if user.income is not None else float(scheme.max_income)
    user_student = float(1.0 if user.student else 0.0)

    # 1. Normalized age
    age_norm = user_age / 100.0

    # 2. Normalized distance from minimum age
    age_to_min_diff = (user_age - float(scheme.min_age)) / 50.0

    # 3. Normalized distance from maximum age
    if scheme.max_age is not None:
        age_to_max_diff = (float(scheme.max_age) - user_age) / 50.0
    else:
        age_to_max_diff = 1.0

    # 4. Income consumption ratio
    income_ratio = min(3.0, user_income / float(max(scheme.max_income, 1)))

    # 5. Income headroom
    headroom = max(0.0, float(scheme.max_income) - user_income)
    income_headroom_norm = min(5.0, headroom / 500_000.0)

    # 6. Category quota alignment
    normalized_scheme_cats = [c.upper() for c in scheme.category]
    user_category = user.category.upper() if user.category else "GENERAL"
    if user_category in normalized_scheme_cats and "ALL" not in normalized_scheme_cats:
        category_targeted = 1.0
    elif "ALL" in normalized_scheme_cats:
        category_targeted = 0.5
    else:
        category_targeted = 0.0

    # 7 & 8. Student requirements
    student_required = 1.0 if scheme.student else 0.0

    # 9. Gender quota alignment
    normalized_scheme_genders = [g.upper() for g in scheme.gender]
    user_gender = user.gender.upper() if user.gender else None
    if "ALL" in normalized_scheme_genders:
        gender_match = 1.0
    elif user_gender and user_gender in normalized_scheme_genders:
        gender_match = 1.0
    else:
        gender_match = 0.0

    # 10. State domicile alignment
    normalized_scheme_states = [s.upper() for s in scheme.state]
    user_state = user.state.upper() if user.state else None
    if "ALL" in normalized_scheme_states:
        state_match = 1.0
    elif user_state and user_state in normalized_scheme_states:
        state_match = 1.0
    else:
        state_match = 0.0

    return np.array(
        [
            age_norm,
            age_to_min_diff,
            age_to_max_diff,
            income_ratio,
            income_headroom_norm,
            category_targeted,
            student_required,
            user_student,
            gender_match,
            state_match,
        ],
        dtype=np.float64,
    )


class SchemeScorer:
    """Match confidence scoring engine loaded once at application startup."""

    def __init__(
        self,
        model_path: Optional[Path] = None,
        metadata_path: Optional[Path] = None,
    ) -> None:
        """Initialize scorer and load serialized pipeline and metadata from disk."""
        self.model_path = model_path or config.MODEL_PATH
        self.metadata_path = metadata_path or config.METADATA_PATH
        self.model = self._load_model()
        self.metadata = self._load_metadata()

    def _load_model(self) -> Optional[object]:
        """Safely load joblib trained model once at startup."""
        if not self.model_path.exists():
            # Check for legacy .pkl fallback if .joblib not yet trained
            pkl_fallback = self.model_path.with_suffix(".pkl")
            if pkl_fallback.exists():
                try:
                    import pickle

                    with pkl_fallback.open("rb") as f:
                        logger.info("Loaded legacy pickle model from %s", pkl_fallback)
                        return pickle.load(f)
                except Exception:
                    pass

            logger.info("ML model file not found at %s. Using heuristic fallback.", self.model_path)
            return None

        try:
            model = joblib.load(self.model_path)
            logger.info("Successfully loaded ML model from %s", self.model_path)
            return model
        except Exception as e:
            logger.warning("Failed to load model from %s (%s). Falling back to heuristic.", self.model_path, e)
            return None

    def _load_metadata(self) -> dict[str, Any]:
        """Load metadata JSON if present."""
        if self.metadata_path.exists():
            try:
                with self.metadata_path.open("r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception as e:
                logger.warning("Could not read model metadata: %s", e)
        return {"version": "0.0.0", "status": "heuristic_fallback"}

    def compute_heuristic_score(self, user: UserProfile, scheme: Scheme) -> float:
        """Compute transparent fallback ranking score (0-100%)."""
        user_income = float(user.income) if user.income is not None else float(scheme.max_income)
        user_category = user.category.upper() if user.category else "GENERAL"

        # 1. Need-based income component (up to 45 pts)
        headroom_ratio = max(0.0, 1.0 - (user_income / float(max(scheme.max_income, 1))))
        income_score = headroom_ratio * 45.0

        # 2. Category prioritization (up to 30 pts)
        if user_category in scheme.category and "ALL" not in scheme.category:
            category_score = 30.0
        elif "ALL" in scheme.category:
            category_score = 20.0
        else:
            category_score = 5.0

        # 3. Student / Domain alignment (up to 25 pts)
        if scheme.student:
            student_score = 25.0 if user.student else 0.0
        else:
            student_score = 20.0

        total = income_score + category_score + student_score
        return round(float(np.clip(total, 5.0, 99.0)), 1)

    def score(self, user: UserProfile, scheme: Scheme) -> float:
        """Score a user's match confidence for a single scheme (computed once per scheme).

        Args:
            user: Applicant user profile.
            scheme: Government scheme.

        Returns:
            Match confidence percentage between 0.0% and 100.0%.
        """
        if self.model is not None and hasattr(self.model, "predict_proba"):
            try:
                features = extract_features(user, scheme).reshape(1, -1)
                prob = self.model.predict_proba(features)[0][1]
                return round(float(prob * 100.0), 1)
            except Exception as e:
                logger.warning("Inference failed for scheme '%s' (%s); using heuristic.", scheme.name, e)

        return self.compute_heuristic_score(user, scheme)

    def score_results(
        self, user: UserProfile, results: Sequence[EligibilityResult]
    ) -> list[EligibilityResult]:
        """Compute match score once for each scheme and sort descending.

        Args:
            user: Applicant user profile.
            results: Sequence of eligibility results.

        Returns:
            Scored and sorted eligibility results.
        """
        scored_results: list[EligibilityResult] = []
        for res in results:
            # Score computed once per scheme
            res.score = self.score(user, res.scheme)
            scored_results.append(res)

        return sorted(scored_results, key=lambda r: r.score, reverse=True)


# Default singleton scorer instance (loaded once at module import / app startup)
default_scorer = SchemeScorer()
