"""Scheme relevance and match confidence scoring service.

Combines rule-based demographic feature extraction with a calibrated statistical
model (loaded once at startup via joblib) to produce a ranking score (0.0% - 100.0%)
per scheme. The rule engine remains the sole source of truth for hard eligibility.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Sequence
from pathlib import Path
from typing import Any, cast

import joblib
import numpy as np

from app.config import config
from app.models import EligibilityResult, Scheme, UserProfile

logger = logging.getLogger(__name__)

# Canonical feature names and feature encoding version used in training and inference
FEATURE_VERSION = "2.0"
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
    default_age = float(scheme.min_age) if scheme.min_age is not None else 25.0
    user_age = float(user.age) if user.age is not None else default_age

    default_income = float(scheme.max_income) if scheme.max_income is not None else 250_000.0
    user_income = float(user.income) if user.income is not None else default_income
    user_student = float(1.0 if user.student else 0.0)

    # 1. Normalized age
    age_norm = user_age / 100.0

    # 2. Normalized distance from minimum age
    age_to_min_diff = (user_age - float(scheme.min_age)) / 50.0 if scheme.min_age is not None else 0.0

    # 3. Normalized distance from maximum age
    age_to_max_diff = (float(scheme.max_age) - user_age) / 50.0 if scheme.max_age is not None else 1.0

    # 4 & 5. Income consumption ratio and headroom
    if scheme.max_income is not None:
        income_ratio = min(3.0, user_income / float(max(scheme.max_income, 1)))
        headroom = max(0.0, float(scheme.max_income) - user_income)
        income_headroom_norm = min(5.0, headroom / 500_000.0)
    else:
        income_ratio = 0.0
        income_headroom_norm = 1.0

    # 6. Category quota alignment
    raw_cats = getattr(scheme, "categories", None)
    if isinstance(raw_cats, list) and raw_cats:
        quota_cats = raw_cats
    elif isinstance(scheme.category, list) and scheme.category:
        quota_cats = scheme.category
    else:
        quota_cats = ["ALL"]

    normalized_scheme_cats = [str(c).strip().upper() for c in quota_cats if str(c).strip()]
    if not normalized_scheme_cats:
        normalized_scheme_cats = ["ALL"]

    user_category = user.category.strip().upper() if user.category else "UNKNOWN"
    if "ALL" in normalized_scheme_cats:
        category_targeted = 0.5
    elif user_category in normalized_scheme_cats:
        category_targeted = 1.0
    else:
        category_targeted = 0.0

    # 7 & 8. Student requirements
    is_stud_req = scheme.student_required is True if hasattr(scheme, "student_required") else scheme.student
    student_required = 1.0 if is_stud_req else 0.0

    # 9. Gender quota alignment
    if scheme.gender:
        if isinstance(scheme.gender, list):
            normalized_scheme_genders = [g.strip().upper() for g in scheme.gender]
        else:
            normalized_scheme_genders = [scheme.gender.strip().upper()]
        user_gender = user.gender.upper() if user.gender else None
        if "ALL" in normalized_scheme_genders or (user_gender and user_gender in normalized_scheme_genders):
            gender_match = 1.0
        else:
            gender_match = 0.0
    else:
        gender_match = 1.0

    # 10. State domicile alignment
    scheme_states = [s.strip().upper() for s in getattr(scheme, "states", [])]
    if (
        scheme.level == "central"
        or not scheme_states
        or "ALL" in scheme_states
        or (scheme.state and scheme.state.upper() == "ALL")
    ):
        state_match = 1.0
    else:
        user_state = user.state.upper() if user.state else None
        state_match = (
            1.0
            if (user_state and (user_state in scheme_states or (scheme.state and user_state == scheme.state.upper())))
            else 0.0
        )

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
        model_path: Path | None = None,
        metadata_path: Path | None = None,
    ) -> None:
        """Initialize scorer and load serialized pipeline and metadata from disk."""
        self.model_path = model_path or config.MODEL_PATH
        self.metadata_path = metadata_path or config.METADATA_PATH
        self.metadata = self._load_metadata()
        if self._is_metadata_compatible(self.metadata):
            self.model = self._load_model()
        else:
            if self.model_path.exists():
                logger.warning(
                    "Model metadata incompatible or missing feature_version (expected %s, got %s). Using heuristic fallback.",
                    FEATURE_VERSION,
                    self.metadata.get("feature_version"),
                )
            self.model = None
            self.metadata.setdefault("status", "heuristic_fallback")

    def _is_metadata_compatible(self, metadata: dict[str, Any]) -> bool:
        """Check whether saved model metadata matches the current feature version and names."""
        if metadata.get("status") == "heuristic_fallback":
            return False
        return metadata.get("feature_version") == FEATURE_VERSION and metadata.get("features") == FEATURE_NAMES

    def _load_model(self) -> object | None:
        """Safely load joblib trained model once at startup."""
        if not self.model_path.exists():
            logger.info("ML model file not found at %s. Using heuristic fallback.", self.model_path)
            return None

        try:
            model = joblib.load(self.model_path)
            logger.info("Successfully loaded ML model from %s", self.model_path)
            return cast(object, model)
        except Exception as e:
            logger.warning("Failed to load model from %s (%s). Falling back to heuristic.", self.model_path, e)
            return None

    def _load_metadata(self) -> dict[str, Any]:
        """Load metadata JSON if present."""
        if self.metadata_path.exists():
            try:
                with self.metadata_path.open("r", encoding="utf-8") as f:
                    return cast(dict[str, Any], json.load(f))
            except Exception as e:
                logger.warning("Could not read model metadata: %s", e)
        return {"version": "0.0.0", "status": "heuristic_fallback"}

    def compute_heuristic_score(self, user: UserProfile, scheme: Scheme) -> float:
        """Compute transparent fallback ranking score (0-100%)."""
        default_income = float(scheme.max_income) if scheme.max_income is not None else 250_000.0
        user_income = float(user.income) if user.income is not None else default_income
        user_category = user.category.upper() if user.category else "GENERAL"

        # 1. Need-based income component (up to 45 pts)
        if scheme.max_income is not None:
            headroom_ratio = max(0.0, 1.0 - (user_income / float(max(scheme.max_income, 1))))
            income_score = headroom_ratio * 45.0
        else:
            income_score = 40.0

        # 2. Category prioritization (up to 30 pts)
        raw_cats = scheme.categories if hasattr(scheme, "categories") and scheme.categories else []
        if isinstance(raw_cats, str):
            normalized_scheme_cats = [c.strip().upper() for c in raw_cats.split(",") if c.strip()]
        else:
            normalized_scheme_cats = [c.upper() for c in (raw_cats or ["ALL"])]
        if user_category in normalized_scheme_cats and "ALL" not in normalized_scheme_cats:
            category_score = 30.0
        elif "ALL" in normalized_scheme_cats:
            category_score = 20.0
        else:
            category_score = 5.0

        # 3. Student / Domain alignment (up to 25 pts)
        is_stud_req = scheme.student_required is True if hasattr(scheme, "student_required") else scheme.student
        student_score = (25.0 if user.student else 0.0) if is_stud_req else 20.0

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

    def score_results(self, user: UserProfile, results: Sequence[EligibilityResult]) -> list[EligibilityResult]:
        """Compute match score once for each scheme and sort descending.

        Sorting uses rules matched (concrete matches) primarily, with ML score
        as a ranking tie-breaker.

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

        return sorted(scored_results, key=lambda r: (r.concrete_matches, r.score), reverse=True)


def compute_relevance_label(score: float, concrete_matches: int = 0) -> str:
    """Compute Low / Medium / High relevance label as a ranking aid.

    A ranking aid, not a probability.

    Args:
        score: Statistical/heuristic ranking score (0.0 to 100.0).
        concrete_matches: Number of concrete rules matched.

    Returns:
        'High', 'Medium', or 'Low'.
    """
    if score >= 70.0 or concrete_matches >= 3:
        return "High"
    elif score >= 40.0 or concrete_matches >= 2:
        return "Medium"
    else:
        return "Low"


# Default singleton scorer instance (loaded once at module import / app startup)
default_scorer = SchemeScorer()
