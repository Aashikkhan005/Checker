"""Rule engine for assessing citizen eligibility against government schemes.

Executes deterministic checks across demographic and socio-economic dimensions
including age bounds, income ceilings, reservation categories, and student status.
Gracefully handles missing or unparsed profile attributes.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Optional, Sequence

from app.config import config
from app.models import EligibilityResult, Scheme, UserProfile


def load_schemes(data_path: Optional[Path] = None) -> list[Scheme]:
    """Load and deserialize government scheme definitions from JSON storage.

    Args:
        data_path: Optional custom path to JSON file; defaults to config.DATA_PATH.

    Returns:
        List of deserialized and validated Scheme objects.

    Raises:
        FileNotFoundError: If the specified data file does not exist.
        json.JSONDecodeError: If the file is malformed JSON.
    """
    path = data_path or config.DATA_PATH
    if not path.exists():
        raise FileNotFoundError(f"Schemes data file not found at: {path}")

    with path.open("r", encoding="utf-8") as f:
        raw_schemes = json.load(f)

    return [Scheme.from_dict(item) for item in raw_schemes]


def evaluate_scheme(user: UserProfile, scheme: Scheme) -> EligibilityResult:
    """Evaluate a single scheme against a user profile.

    Args:
        user: The citizen's extracted profile.
        scheme: The government scheme criteria.

    Returns:
        EligibilityResult with boolean outcome and itemized justification reasons.
    """
    reasons: list[str] = []

    # 1. Age verification
    if user.age is None:
        reasons.append(f"Age not provided (requires min {scheme.min_age} years)")
    else:
        if user.age < scheme.min_age:
            reasons.append(
                f"Age {user.age} is below minimum requirement ({scheme.min_age} years)"
            )
        if scheme.max_age is not None and user.age > scheme.max_age:
            reasons.append(
                f"Age {user.age} exceeds maximum age limit ({scheme.max_age} years)"
            )

    # 2. Income verification
    if user.income is None:
        reasons.append(f"Annual income not provided (ceiling ₹{scheme.max_income:,})")
    elif user.income > scheme.max_income:
        reasons.append(
            f"Annual income ₹{user.income:,} exceeds maximum threshold of ₹{scheme.max_income:,}"
        )

    # 3. Demographic category verification
    normalized_categories = [c.upper() for c in scheme.category]
    if "ALL" not in normalized_categories:
        if user.category is None:
            eligible_cats = ", ".join(scheme.category)
            reasons.append(f"Category not specified (Eligible: {eligible_cats})")
        elif user.category.upper() not in normalized_categories:
            eligible_cats = ", ".join(scheme.category)
            reasons.append(
                f"Category '{user.category}' is not eligible (Eligible: {eligible_cats})"
            )

    # 4. Student status verification
    if scheme.student:
        if user.student is None:
            reasons.append("Student status not specified (scheme requires enrolled student)")
        elif not user.student:
            reasons.append("Scheme strictly requires current student status")
    else:
        if user.student is True:
            reasons.append("Scheme is reserved for non-students / working professionals")

    is_eligible = len(reasons) == 0
    return EligibilityResult(scheme=scheme, is_eligible=is_eligible, reasons=reasons)


def evaluate_all(
    user: UserProfile, schemes: Sequence[Scheme]
) -> tuple[list[EligibilityResult], list[EligibilityResult]]:
    """Evaluate user eligibility across all available schemes.

    Args:
        user: Citizen profile under evaluation.
        schemes: Collection of government schemes.

    Returns:
        A tuple of (eligible_results, not_eligible_results).
    """
    eligible: list[EligibilityResult] = []
    not_eligible: list[EligibilityResult] = []

    for scheme in schemes:
        result = evaluate_scheme(user, scheme)
        if result.is_eligible:
            eligible.append(result)
        else:
            not_eligible.append(result)

    return eligible, not_eligible
