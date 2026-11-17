"""Domain models for scheme finder.

Defines strongly-typed dataclasses for user profile representation,
government scheme specifications, and eligibility evaluation results.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class UserProfile:
    """Extracted citizen profile from freeform user input or structured form.

    Attributes:
        age: Candidate's age in years (None if undetected).
        income: Annual household income in Indian Rupees (None if undetected).
        student: Whether the user is currently a student (None if undetected).
        category: Reservation category e.g., 'GENERAL', 'OBC', 'SC', 'ST', 'EWS', 'Minority' (None if undetected).
        gender: Optional gender identity e.g., 'FEMALE', 'MALE', 'OTHER'.
        state: Optional Indian state or union territory.
        raw_text: Original raw input string for auditability.
    """

    age: int | None = None
    income: int | None = None
    student: bool | None = None
    category: str | None = None
    gender: str | None = None
    state: str | None = None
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
    """Verifiable government welfare or scholarship scheme criteria.

    All unspecified criteria are stored strictly as None (null) rather than
    invented default thresholds, signaling 'no restriction' to the rule engine.

    Attributes:
        id: Unique machine-readable identifier/slug.
        name: Official title of the scheme.
        short_description: Concise overview written in plain language.
        benefits: Specific entitlements, stipends, loans, or subsidies.
        ministry: Sponsoring Government Ministry or Department.
        level: Jurisdiction level ('central' or 'state').
        state: Specific state name if level is 'state', otherwise None.
        type: Classification domain (e.g. 'Scholarship', 'Loan', 'Skill Development').
        min_age: Minimum age threshold in years (None if not specified officially).
        max_age: Upper age ceiling in years (None if not specified officially).
        max_income: Household income ceiling in INR (None if not specified officially).
        categories: Demographic quota eligibility list (e.g. ['SC', 'ST'], or ['ALL']).
        gender: Eligible gender list (e.g. ['FEMALE'], or None/['ALL'] if open).
        student_required: True if enrolled student required, False if non-student, None if unspecified.
        documents: List of required official verification certificates.
        application_steps: Step-by-step guidance for applying.
        official_url: Verified government portal application URL (mandatory).
        source_url: Public documentation reference source URL (mandatory).
        last_verified: ISO date string (YYYY-MM-DD) of the last factual verification (mandatory).
        status: Program operational status ('active' or 'closed').
    """

    id: str = "scheme"
    name: str = ""
    short_description: str = ""
    benefits: str = ""
    ministry: str = ""
    level: str = "central"
    state: str | None = None
    type: str = "General"
    min_age: int | None = None
    max_age: int | None = None
    max_income: int | None = None
    categories: list[str] = field(default_factory=lambda: ["ALL"])
    gender: list[str] | None = None
    student_required: bool | None = None
    documents: list[str] = field(default_factory=list)
    application_steps: list[str] = field(default_factory=list)
    official_url: str = ""
    source_url: str = ""
    last_verified: str = ""
    status: str = "active"

    def __init__(
        self,
        id: str = "scheme",
        name: str = "",
        short_description: str = "",
        benefits: str = "",
        ministry: str = "",
        level: str = "central",
        state: str | list[str] | None = None,
        type: str = "General",
        min_age: int | None = None,
        max_age: int | None = None,
        max_income: int | None = None,
        categories: list[str] | None = None,
        gender: list[str] | None = None,
        student_required: bool | None = None,
        documents: list[str] | None = None,
        application_steps: list[str] | None = None,
        official_url: str = "",
        source_url: str = "",
        last_verified: str = "",
        status: str = "active",
        # Backward-compatibility legacy keywords
        description: str | None = None,
        scheme_type: str | None = None,
        category: list[str] | None = None,
        student: bool | None = None,
        department: str | None = None,
    ) -> None:
        self.id = id
        self.name = name
        self.short_description = short_description or description or ""
        self.benefits = benefits
        self.ministry = ministry or department or "Government of India"

        # Resolve state and jurisdiction level
        resolved_state: str | None = None
        if isinstance(state, list):
            if state and state[0].upper() != "ALL":
                resolved_state = state[0]
        elif state and state.upper() != "ALL":
            resolved_state = state
        self.state = resolved_state

        if resolved_state is not None and level == "central":
            self.level = "state"
        else:
            self.level = (level or "central").lower()

        self.type = type or scheme_type or "General"
        self.min_age = min_age
        self.max_age = max_age
        self.max_income = max_income

        resolved_cats = categories if categories is not None else category
        self.categories = [c.upper() for c in (resolved_cats or ["ALL"])]

        if gender is not None:
            self.gender = [g.upper() for g in gender]
        else:
            self.gender = None

        if student_required is not None:
            self.student_required = student_required
        elif student is not None:
            self.student_required = student
        else:
            self.student_required = None

        self.documents = list(documents or [])
        self.application_steps = list(application_steps or [])
        self.official_url = official_url
        self.source_url = source_url or official_url
        self.last_verified = last_verified
        self.status = (status or "active").lower()

    # Backward-compatibility accessors
    @property
    def scheme_type(self) -> str:
        return self.type

    @property
    def description(self) -> str:
        return self.short_description

    @property
    def category(self) -> list[str]:
        return self.categories

    @property
    def student(self) -> bool:
        return bool(self.student_required is True)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Scheme:
        """Construct a Scheme instance from a validated dictionary.

        Args:
            data: Dictionary representation from JSON storage.

        Returns:
            A validated Scheme dataclass instance.
        """
        raw_cats = data.get("categories") or data.get("category") or ["ALL"]
        raw_gender = data.get("gender")

        return cls(
            id=str(data.get("id", data.get("name", "scheme").lower().replace(" ", "-"))),
            name=str(data.get("name", "")),
            short_description=str(data.get("short_description", data.get("description", ""))),
            benefits=str(data.get("benefits", "")),
            ministry=str(data.get("ministry", data.get("department", "Government of India"))),
            level=str(data.get("level", "central")).lower(),
            state=data.get("state"),
            type=str(data.get("type", data.get("scheme_type", "General"))),
            min_age=int(data["min_age"]) if data.get("min_age") is not None else None,
            max_age=int(data["max_age"]) if data.get("max_age") is not None else None,
            max_income=int(data["max_income"]) if data.get("max_income") is not None else None,
            categories=[c.upper() for c in raw_cats],
            gender=[g.upper() for g in raw_gender] if raw_gender is not None else None,
            student_required=data.get("student_required", data.get("student")),
            documents=list(data.get("documents", [])),
            application_steps=list(data.get("application_steps", [])),
            official_url=str(data.get("official_url", "")),
            source_url=str(data.get("source_url", data.get("official_url", ""))),
            last_verified=str(data.get("last_verified", "")),
            status=str(data.get("status", "active")).lower(),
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
