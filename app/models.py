"""Domain models for scheme finder.

Defines strongly-typed dataclasses for user profile representation,
government scheme specifications, and eligibility evaluation results.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

# Tamil Nadu specific community groups
TN_COMMUNITIES: list[str] = [
    "OC",
    "BC",
    "BCM",
    "MBC/DNC",
    "SC",
    "SC(A) Arunthathiyar",
    "ST",
]

# Canonical education levels
EDUCATION_LEVELS: list[str] = [
    "School (up to 10th)",
    "Higher secondary (11th-12th)",
    "ITI/Diploma",
    "Undergraduate",
    "Postgraduate",
    "PhD",
    "Not studying",
]

# Mapping of Tamil Nadu communities to Central reservation categories
TN_COMMUNITY_TO_CENTRAL: dict[str, str] = {
    "OC": "GENERAL",
    "BC": "OBC",
    "BCM": "OBC",
    "MBC/DNC": "OBC",
    "MBC-DNC": "OBC",
    "MBC": "OBC",
    "DNC": "OBC",
    "SC": "SC",
    "SC(A) ARUNTHATHIYAR": "SC",
    "SC(A)": "SC",
    "SCA": "SC",
    "ARUNTHATHIYAR": "SC",
    "ST": "ST",
}


def normalize_tn_community(comm: str | None) -> str | None:
    """Normalize Tamil Nadu community string to canonical representation."""
    if not comm:
        return None
    cleaned = comm.strip()
    upper = cleaned.upper()
    if upper == "OC":
        return "OC"
    if upper == "BC":
        return "BC"
    if upper in ("BCM", "BACKWARD CLASS MUSLIM", "BACKWARD CLASS MUSLIMS"):
        return "BCM"
    if upper in (
        "MBC/DNC",
        "MBC-DNC",
        "MBC",
        "DNC",
        "MOST BACKWARD",
        "DENOTIFIED",
        "MOST BACKWARD CLASS",
        "DENOTIFIED COMMUNITY",
    ):
        return "MBC/DNC"
    if upper in ("SC(A) ARUNTHATHIYAR", "SC(A)", "SCA", "ARUNTHATHIYAR", "SC ARUNTHATHIYAR"):
        return "SC(A) Arunthathiyar"
    if upper == "SC":
        return "SC"
    if upper == "ST":
        return "ST"
    return cleaned


def normalize_education_level(val: str | None) -> str | None:
    """Normalize education level string to canonical representation."""
    if not val:
        return None
    cleaned = val.strip()
    low = cleaned.lower()
    for canonical in EDUCATION_LEVELS:
        if low == canonical.lower():
            return canonical
    if "phd" in low or "ph.d" in low or "doctorate" in low or "doctoral" in low:
        return "PhD"
    if "postgrad" in low or "post-grad" in low or "master" in low or "pg" in low.split():
        return "Postgraduate"
    if (
        "undergrad" in low
        or "under-grad" in low
        or "bachelor" in low
        or "ug" in low.split()
        or "degree" in low
        or "b.tech" in low
        or "btech" in low
        or "b.e" in low
    ):
        return "Undergraduate"
    if "iti" in low.split() or "diploma" in low or "polytechnic" in low:
        return "ITI/Diploma"
    if "higher secondary" in low or "11th" in low or "12th" in low or "intermediate" in low or "+2" in low:
        return "Higher secondary (11th-12th)"
    if "school" in low or "pre-matric" in low or "prematric" in low or "10th" in low or "9th" in low or "matric" in low:
        return "School (up to 10th)"
    if "not studying" in low or "working" in low or "employed" in low:
        return "Not studying"
    return cleaned


def infer_education_level_from_age(age: int | None, student: bool | None = None) -> str | None:
    """Default education level based on age when not provided ('no guess').

    - age <= 15: School (up to 10th)
    - 16 <= age <= 17: Higher secondary (11th-12th)
    - age >= 18 and not student: Not studying
    - age >= 18 and student: None (no guess between ITI, UG, PG, PhD)
    """
    if age is None:
        return None
    if age <= 15:
        return "School (up to 10th)"
    if 16 <= age <= 17:
        return "Higher secondary (11th-12th)"
    if student is False:
        return "Not studying"
    return None


def validate_age_education_level(age: int | None, education_level: str | None) -> tuple[bool, str | None]:
    """Ensure age under 18 cannot be combined with Postgraduate or PhD level."""
    if age is not None and age < 18 and education_level:
        norm = normalize_education_level(education_level)
        if norm in ("Postgraduate", "PhD"):
            return (
                False,
                "Age under 18 cannot be combined with Postgraduate or PhD education level. Please check your age or education level.",
            )
    return True, None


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
        community: Optional Tamil Nadu community (OC, BC, BCM, MBC/DNC, SC, SC(A) Arunthathiyar, ST).
        education_level: Optional current or highest education level.
    """

    age: int | None = None
    income: int | None = None
    student: bool | None = None
    category: str | None = None
    gender: str | None = None
    state: str | None = None
    raw_text: str = ""
    disability: bool | None = None
    bpl: bool | None = None
    minority: bool | None = None
    widow: bool | None = None
    senior_citizen: bool | None = None
    farmer: bool | None = None
    rural: bool | None = None
    rural_urban: str | None = None
    community: str | None = None
    education_level: str | None = None
    education_level_inferred: bool = field(default=False, repr=False)
    academic_percentage: float | None = None
    cgpa: float | None = None
    cgpa_scale: float | None = None
    land_size: float | None = None
    land_unit: str | None = None
    residency_years: float | None = None

    def __post_init__(self) -> None:
        """Normalize attributes on initialization."""
        if self.category is not None:
            self.category = self.category.strip()
        if self.gender is not None:
            self.gender = self.gender.upper().strip()
        if self.state is not None:
            self.state = self.state.strip().title()
        if self.rural_urban == "rural":
            self.rural = True
        elif self.rural_urban == "urban":
            self.rural = False
        if self.student is not None:
            self.student = bool(self.student)

        # Normalize education level if provided, or infer from age
        if self.education_level is not None:
            self.education_level = normalize_education_level(self.education_level)
            self.education_level_inferred = bool(self.education_level_inferred)
        elif self.age is not None:
            inferred = infer_education_level_from_age(self.age, self.student)
            if inferred is not None:
                self.education_level = inferred
                self.education_level_inferred = True

        # Guard against non-finite floats on extended numeric fields
        for num_field in ("academic_percentage", "cgpa", "cgpa_scale", "land_size", "residency_years"):
            val = getattr(self, num_field)
            if val is not None and not math.isfinite(val):
                setattr(self, num_field, None)

        # Normalize landholding unit if provided (never guess unit if omitted)
        if self.land_unit is not None:
            lu = self.land_unit.strip().lower()
            if lu in ("acre", "acres"):
                self.land_unit = "acres"
            elif lu in ("hectare", "hectares", "ha"):
                self.land_unit = "hectares"
            else:
                self.land_unit = lu or None

        # Normalize and map Tamil Nadu community
        if self.community is not None:
            self.community = normalize_tn_community(self.community)
            if self.community:
                central = TN_COMMUNITY_TO_CENTRAL.get(self.community.upper())
                # For Tamil Nadu, always derive category from community.
                # For other states, derive only if category is not provided.
                if central and (not self.category or (self.state and self.state.strip().title() == "Tamil Nadu")):
                    self.category = central


@dataclass
class Scheme:
    """Real, verifiable government scheme definition based on statutory data.

    Matches the production MyScheme schema exactly, supporting both parsed rule
    constraints and free-text administrative fields.
    """

    id: str = "scheme"
    name: str = ""
    official_url: str = ""

    description: str | None = None
    ministry: str | None = None
    department: str | None = None
    level_or_state: str | None = None
    category: str | None = None
    beneficiary_type: str | None = None
    benefits: str | None = None
    eligibility_text: str | None = None
    documents: str | None = None  # Free-text documentation string
    application_process: str | None = None
    apply_url: str | None = None
    scraped_at: str | None = None
    imported_at: str | None = None
    source: str | None = None

    min_age: int | None = None
    max_age: int | None = None
    max_income: int | None = None

    gender: str = "all"  # "all", "male", "female"
    categories: list[str] = field(default_factory=list)
    states: list[str] = field(default_factory=lambda: ["All"])
    residence: str = "both"  # "both", "rural", "urban"

    disability_required: bool = False
    bpl_required: bool = False
    has_parsed_rule: bool = False
    for_individuals: bool = True
    education_related: bool = False
    verified: bool = False
    needs_review: bool = False

    last_verified: str | None = None
    status: str = "active"
    student_required: bool | None = None

    def __init__(
        self,
        id: str = "scheme",
        name: str = "",
        official_url: str = "",
        description: str | None = None,
        ministry: str | None = None,
        department: str | None = None,
        level_or_state: str | None = None,
        category: str | None = None,
        beneficiary_type: str | None = None,
        benefits: str | None = None,
        eligibility_text: str | None = None,
        documents: str | list[str] | None = None,
        application_process: str | None = None,
        apply_url: str | None = None,
        scraped_at: str | None = None,
        imported_at: str | None = None,
        source: str | None = None,
        min_age: int | None = None,
        max_age: int | None = None,
        max_income: int | None = None,
        gender: str | list[str] | None = "all",
        categories: list[str] | None = None,
        states: list[str] | None = None,
        residence: str = "both",
        disability_required: bool = False,
        bpl_required: bool = False,
        has_parsed_rule: bool = False,
        for_individuals: bool = True,
        education_related: bool = False,
        verified: bool = False,
        needs_review: bool = False,
        last_verified: str | None = None,
        status: str = "active",
        student_required: bool | None = None,
        # Legacy keyword parameters for backward compatibility
        short_description: str | None = None,
        scheme_type: str | None = None,
        level: str | None = None,
        state: str | list[str] | None = None,
        student: bool | None = None,
        application_steps: list[str] | None = None,
        source_url: str | None = None,
    ) -> None:
        self.id = id
        self.name = name
        self.official_url = official_url
        self.description = description or short_description or ""
        self.ministry = ministry
        self.department = department
        self.level_or_state = level_or_state or level
        self.category = category or scheme_type or "General"
        self.beneficiary_type = beneficiary_type
        self.benefits = benefits or ""
        self.eligibility_text = eligibility_text

        # Documents is free-text string in real data
        if isinstance(documents, list):
            self.documents = "\n".join(documents)
        else:
            self.documents = documents

        if application_process:
            self.application_process = application_process
        elif application_steps:
            self.application_process = "\n".join(application_steps)
        else:
            self.application_process = None

        self.apply_url = apply_url or source_url
        self.scraped_at = scraped_at
        self.imported_at = imported_at
        self.source = source
        self.min_age = min_age
        self.max_age = max_age
        self.max_income = max_income

        # Normalize gender to string
        if isinstance(gender, list):
            self.gender = gender[0].lower() if gender else "all"
        elif gender:
            self.gender = gender.strip().lower()
        else:
            self.gender = "all"

        self.categories = list(categories or [])

        # Normalize states
        if states is not None:
            self.states = list(states)
        elif isinstance(state, list):
            self.states = list(state)
        elif state:
            self.states = [state]
        else:
            self.states = ["All"]

        self.residence = residence.strip().lower()
        self.disability_required = disability_required
        self.bpl_required = bpl_required
        self.has_parsed_rule = has_parsed_rule
        self.for_individuals = for_individuals
        self.education_related = education_related
        self.verified = verified
        self.needs_review = needs_review
        self.last_verified = last_verified
        self.status = (status or "active").strip().lower()

        if student_required is not None:
            self.student_required = student_required
        elif student is not None:
            self.student_required = student
        else:
            self.student_required = None

    # Backward-compatibility accessors
    @property
    def short_description(self) -> str:
        return self.description or ""

    @property
    def type(self) -> str:
        return self.category or "General"

    @property
    def scheme_type(self) -> str:
        return self.type

    @property
    def level(self) -> str:
        if self.level_or_state and self.level_or_state.lower() != "central":
            return "state"
        if any(s.lower() != "all" for s in self.states):
            return "state"
        return "central"

    @property
    def state(self) -> str | None:
        if self.states and self.states[0].lower() != "all":
            return self.states[0]
        return self.level_or_state if self.level == "state" else None

    @property
    def student(self) -> bool:
        return bool(self.student_required is True)

    @property
    def documents_list(self) -> list[str]:
        """Safely split free-text documents into distinct items."""
        if not self.documents:
            return []
        return [line.strip() for line in self.documents.splitlines() if line.strip()]

    @property
    def application_steps(self) -> list[str]:
        """Safely split application process text into distinct procedural steps."""
        if not self.application_process:
            return []
        return [line.strip() for line in self.application_process.splitlines() if line.strip()]

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Scheme:
        """Construct a Scheme instance from a validated dictionary."""
        return cls(
            id=str(data.get("id", "scheme")),
            name=str(data.get("name", "")),
            official_url=str(data.get("official_url", "")),
            description=data.get("description"),
            ministry=data.get("ministry"),
            department=data.get("department"),
            level_or_state=data.get("level_or_state"),
            category=data.get("category"),
            beneficiary_type=data.get("beneficiary_type"),
            benefits=data.get("benefits"),
            eligibility_text=data.get("eligibility_text"),
            documents=data.get("documents"),
            application_process=data.get("application_process"),
            apply_url=data.get("apply_url"),
            scraped_at=data.get("scraped_at"),
            imported_at=data.get("imported_at"),
            source=data.get("source"),
            min_age=data.get("min_age"),
            max_age=data.get("max_age"),
            max_income=data.get("max_income"),
            gender=data.get("gender", "all"),
            categories=list(data.get("categories", [])),
            states=list(data.get("states", ["All"])),
            residence=str(data.get("residence", "both")),
            disability_required=bool(data.get("disability_required", False)),
            bpl_required=bool(data.get("bpl_required", False)),
            has_parsed_rule=bool(data.get("has_parsed_rule", False)),
            for_individuals=bool(data.get("for_individuals", True)),
            education_related=bool(data.get("education_related", False)),
            verified=bool(data.get("verified", False)),
            needs_review=bool(data.get("needs_review", False)),
            last_verified=data.get("last_verified"),
            status=str(data.get("status", "active")),
            student_required=data.get("student_required"),
        )


@dataclass
class EligibilityResult:
    """Outcome of an eligibility evaluation for a specific scheme.

    Categorizes citizenship fit into three discrete outcomes:
    - 'Likely eligible': Meets all known hard constraints on a scheme with structured rules.
    - 'Possible': No disqualifying rule failed, but certain rules are UNKNOWN or need review.
    - 'Not eligible': Disqualified by one or more hard constraints.

    Attributes:
        scheme: The Scheme under evaluation.
        status: Outcome tier ('Likely eligible', 'Possible', 'Not eligible').
        is_eligible: True if not disqualified (Likely eligible or Possible).
        matched_reasons: Itemized explanations for satisfied constraints.
        failed_reasons: Itemized explanations for violated constraints.
        unknown_reasons: Itemized explanations for unknown / unstated constraints.
        score: Relevance or ML confidence score between 0.0 and 100.0.
    """

    scheme: Scheme
    status: str = "Possible"
    is_eligible: bool = True
    matched_reasons: list[str] = field(default_factory=list)
    failed_reasons: list[str] = field(default_factory=list)
    unknown_reasons: list[str] = field(default_factory=list)
    actionable_unknown_reasons: list[str] = field(default_factory=list)
    informational_unknown_reasons: list[str] = field(default_factory=list)
    score: float = 0.0
    concrete_matches: int = 0

    @property
    def reasons(self) -> list[str]:
        """Backward-compatibility view for failure reasons (or matched reasons if eligible)."""
        return self.failed_reasons if not self.is_eligible else self.matched_reasons
