"""Domain models for scheme finder.

Defines strongly-typed dataclasses for user profile representation,
government scheme specifications, and eligibility evaluation results.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional


@dataclass
class UserProfile:
    """Extracted citizen profile from freeform user input.

    Attributes:
        age: Candidate's age in years (None if undetected).
        income: Annual household income in Indian Rupees (None if undetected).
        student: Whether the user is currently a student (None if undetected).
        category: Reservation category e.g., 'GENERAL', 'OBC', 'SC', 'ST', 'EWS', 'Minority' (None if undetected).
        gender: Optional gender identity e.g., 'FEMALE', 'MALE', 'OTHER'.
        state: Optional Indian state or union territory.
        raw_text: Original raw input string for auditability.
    """

    age: Optional[int] = None
    income: Optional[int] = None
    student: Optional[bool] = None
    category: Optional[str] = None
    gender: Optional[str] = None
    state: Optional[str] = None
    raw_text: str = ""

    def __post_init__(self) -> None:
        """Normalize attributes on initialization."""
        if self.category is not None:
            self.category = self.category.strip()
        if self.gender is not None:
            self.gender = self.gender.upper().strip()
        if self.state is not None:
            self.state = self.state.strip().title()


@dataclass
class Scheme:
    """Government welfare or scholarship scheme criteria.

    Attributes:
        name: Official title of the scheme.
        scheme_type: Domain classification (e.g., 'Student Scholarship', 'Farmer Welfare').
        min_age: Minimum eligibility age in years.
        max_age: Optional maximum eligibility age cutoff.
        max_income: Upper ceiling for annual household income in INR.
        category: List of eligible demographic categories (or ['ALL']).
        student: Whether current enrolled student status is strictly required.
        gender: List of eligible genders (or ['ALL']).
        state: List of eligible states/UTs (or ['ALL']).
        documents: List of required documents for verification.
        description: Brief overview of benefits and qualifications.
        official_url: Verified link to the official government portal.
    """

    name: str
    scheme_type: str
    min_age: int = 0
    max_age: Optional[int] = None
    max_income: int = 10_000_000
    category: list[str] = field(default_factory=lambda: ["ALL"])
    student: bool = False
    gender: list[str] = field(default_factory=lambda: ["ALL"])
    state: list[str] = field(default_factory=lambda: ["ALL"])
    documents: list[str] = field(default_factory=list)
    description: str = ""
    official_url: str = ""

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Scheme:
        """Construct a Scheme instance from a validated dictionary.

        Args:
            data: Dictionary representation from JSON storage.

        Returns:
            A validated Scheme dataclass instance.
        """
        return cls(
            name=str(data.get("name", "")),
            scheme_type=str(data.get("type", data.get("scheme_type", "General"))),
            min_age=int(data.get("min_age", 0)),
            max_age=int(data["max_age"]) if data.get("max_age") is not None else None,
            max_income=int(data.get("max_income", 10_000_000)),
            category=[c.upper() for c in data.get("category", ["ALL"])],
            student=bool(data.get("student", False)),
            gender=[g.upper() for g in data.get("gender", ["ALL"])],
            state=[s.title() for s in data.get("state", ["ALL"])],
            documents=list(data.get("documents", [])),
            description=str(data.get("description", "")),
            official_url=str(data.get("official_url", "")),
        )


@dataclass
class EligibilityResult:
    """Outcome of an eligibility evaluation for a specific scheme.

    Attributes:
        scheme: The Scheme under evaluation.
        is_eligible: True if all hard qualification criteria are met.
        matched_reasons: Itemized explanations for each rule successfully satisfied.
        failed_reasons: Itemized explanations for rules that disqualified the applicant.
        score: Relevance or ML confidence score between 0.0 and 100.0.
    """

    scheme: Scheme
    is_eligible: bool
    matched_reasons: list[str] = field(default_factory=list)
    failed_reasons: list[str] = field(default_factory=list)
    score: float = 0.0

    @property
    def reasons(self) -> list[str]:
        """Backward-compatibility view for failure reasons (or matched reasons if eligible)."""
        return self.failed_reasons if not self.is_eligible else self.matched_reasons
