"""Pydantic validation schemas for scheme data integrity and API contracts.

Enforces strict type constraints, reasonable boundary conditions, and schema integrity
across government scheme definitions and external REST API payloads.
"""

from __future__ import annotations

import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class SchemeSchema(BaseModel):
    """Pydantic validation model for real government scheme definitions."""

    model_config = ConfigDict(extra="ignore")

    # Required fields
    id: str = Field(..., min_length=1, description="Unique slug identifier (e.g. 'pm-scholarship')")
    name: str = Field(..., min_length=1, description="Official title of the scheme")
    official_url: str = Field(..., min_length=1, description="Official portal URL")

    # Optional str or None fields
    description: str | None = Field(default=None, description="Overview / description text")
    ministry: str | None = Field(default=None, description="Responsible ministry")
    department: str | None = Field(default=None, description="Responsible department")
    level_or_state: str | None = Field(default=None, description="Central or state jurisdiction name")
    category: str | None = Field(default=None, description="Domain classification / category")
    beneficiary_type: str | None = Field(default=None, description="Target beneficiary (e.g. Individual)")
    benefits: str | None = Field(default=None, description="Entitlements, stipend, or subsidy")
    eligibility_text: str | None = Field(default=None, description="Raw statutory eligibility text")
    # Free-text required documents
    documents: str | None = Field(default=None, description="Free-text required documents")

    @field_validator("documents", mode="before")
    @classmethod
    def normalize_documents(cls, v: Any) -> str | None:
        """Normalize documents to a string if provided as a list."""
        if v is None:
            return None
        if isinstance(v, list):
            return "\n".join(str(item) for item in v)
        return str(v)

    application_process: str | None = Field(default=None, description="Application instructions")
    apply_url: str | None = Field(default=None, description="Direct online application URL")
    scraped_at: str | None = Field(default=None, description="Scrape timestamp")
    imported_at: str | None = Field(default=None, description="Import date string")
    source: str | None = Field(default=None, description="Data provenance / source")

    # Optional int or None
    min_age: int | None = Field(default=None, ge=0, le=120, description="Minimum age requirement or null")
    max_age: int | None = Field(default=None, ge=0, le=120, description="Upper age limit or null")
    max_income: int | None = Field(default=None, ge=0, description="Income ceiling in INR or null")

    # Demographics / targets
    gender: str = Field(default="all", description="Target gender ('all', 'male', 'female')")
    categories: list[str] = Field(default_factory=list, description="Target caste / reservation categories")
    states: list[str] = Field(default_factory=lambda: ["All"], description="Target states / UTs")
    residence: str = Field(default="both", description="Target residence ('both', 'rural', 'urban')")

    # Boolean flags
    disability_required: bool = Field(default=False, description="Whether disability certification is required")
    bpl_required: bool = Field(default=False, description="Whether BPL status is required")
    has_parsed_rule: bool = Field(default=False, description="Whether at least one structured rule was parsed")
    for_individuals: bool = Field(default=True, description="Whether open to individuals / families")
    education_related: bool = Field(default=False, description="Whether education / scholarship related")
    verified: bool = Field(default=False, description="Whether verified by domain administrator")
    needs_review: bool = Field(default=False, description="Whether record requires manual audit")

    # Optional extension fields
    last_verified: str | None = Field(default=None, description="Date of verification in YYYY-MM-DD")
    status: str = Field(default="active", description="Program operational status ('active' / 'closed')")
    student_required: bool | None = Field(default=None, description="Student requirement flag")

    @field_validator("official_url")
    @classmethod
    def validate_official_url(cls, v: str) -> str:
        """Verify official_url is present, non-empty, and a valid web address."""
        cleaned = (v or "").strip()
        if not cleaned:
            raise ValueError("official_url is mandatory and cannot be empty")
        if not (cleaned.startswith("http://") or cleaned.startswith("https://")):
            raise ValueError("official_url must start with http:// or https://")
        return cleaned

    @field_validator("gender", mode="before")
    @classmethod
    def validate_gender(cls, v: Any) -> str:
        """Ensure gender is normalized to 'all', 'male', or 'female'."""
        cleaned = (str(v) if v is not None else "all").strip().lower()
        if cleaned not in ("all", "male", "female"):
            raise ValueError(f"gender must be one of 'all', 'male', 'female' (got '{v}')")
        return cleaned

    @field_validator("residence")
    @classmethod
    def validate_residence(cls, v: str) -> str:
        """Ensure residence is normalized to 'both', 'rural', or 'urban'."""
        cleaned = (v or "both").strip().lower()
        if cleaned not in ("both", "rural", "urban"):
            raise ValueError(f"residence must be one of 'both', 'rural', 'urban' (got '{v}')")
        return cleaned

    @field_validator("last_verified")
    @classmethod
    def validate_last_verified_date(cls, v: str | None) -> str | None:
        """Validate optional last_verified date conforms to ISO YYYY-MM-DD when provided."""
        if v is None:
            return None
        cleaned = str(v).strip()
        if not cleaned:
            return None
        try:
            datetime.date.fromisoformat(cleaned)
        except ValueError as err:
            raise ValueError(f"last_verified must be a valid date in YYYY-MM-DD format (got '{v}')") from err
        return cleaned

    @field_validator("max_age")
    @classmethod
    def validate_age_boundaries(cls, max_age: int | None, info: Any) -> int | None:
        """Verify max_age is greater than or equal to min_age when both are present."""
        min_age = info.data.get("min_age")
        if max_age is not None and min_age is not None and max_age < min_age:
            raise ValueError(f"max_age ({max_age}) cannot be less than min_age ({min_age})")
        return max_age

    @model_validator(mode="after")
    def validate_verified_has_date(self) -> SchemeSchema:
        """Enforce rule: verified=True requires last_verified to be set."""
        if self.verified and not self.last_verified:
            raise ValueError("verified=True requires last_verified to be set")
        return self


class RecommendationRequest(BaseModel):
    """Input payload contract for the POST /api/recommend endpoint."""

    model_config = ConfigDict(extra="forbid")

    query: str | None = Field(
        default=None,
        max_length=1000,
        description="Freeform citizen query in natural language (max 1000 characters)",
    )
    age: int | None = Field(default=None, ge=0, le=120, description="Candidate age in years")
    income: int | None = Field(default=None, ge=0, le=100_000_000, description="Household annual income in INR")
    category: str | None = Field(
        default=None,
        max_length=50,
        description="Reservation category (General, OBC, SC, ST, EWS, Minority)",
    )
    community: str | None = Field(
        default=None,
        max_length=50,
        description="Tamil Nadu specific community (OC, BC, BCM, MBC/DNC, SC, SC(A) Arunthathiyar, ST)",
    )
    student: bool | None = Field(default=None, description="Whether currently an enrolled student")
    gender: str | None = Field(default=None, max_length=20, description="Candidate gender (FEMALE, MALE, OTHER)")
    state: str | None = Field(default=None, max_length=50, description="State or Union Territory of residence")
    disability: bool | None = Field(default=None, description="Whether candidate has a benchmark disability")
    bpl: bool | None = Field(default=None, description="Whether candidate belongs to a BPL family")
    minority: bool | None = Field(default=None, description="Whether candidate belongs to a notified minority community")
    widow: bool | None = Field(default=None, description="Whether candidate is a widow or destitute woman")
    senior_citizen: bool | None = Field(default=None, description="Whether candidate is a senior citizen")
    farmer: bool | None = Field(default=None, description="Whether candidate is a farmer or agricultural worker")
    rural: bool | None = Field(default=None, description="Whether candidate resides in a rural area (False = urban)")
    education_level: str | None = Field(
        default=None,
        max_length=50,
        description="Current or highest education level (e.g. School (up to 10th), Higher secondary (11th-12th), ITI/Diploma, Undergraduate, Postgraduate, PhD, Not studying)",
    )
    include_ineligible: bool = Field(
        default=False,
        description="Whether to include disqualified schemes list in response",
    )

    @model_validator(mode="after")
    def validate_age_education(self) -> RecommendationRequest:
        """Reject age under 18 with Postgraduate or PhD education level."""
        if self.age is not None and self.age < 18 and self.education_level:
            from app.models import normalize_education_level

            norm = normalize_education_level(self.education_level)
            if norm in ("Postgraduate", "PhD"):
                raise ValueError("Age under 18 cannot be combined with Postgraduate or PhD education level.")
        return self


class SchemeResultItem(BaseModel):
    """Schema for individual scheme recommendations returned by the API."""

    id: str
    name: str
    type: str = "General"
    rules_matched: int = 0
    relevance: str = "Medium"  # "Low", "Medium", "High"
    status: str = "Possible"  # "Likely eligible", "Possible", "Not eligible"
    description: str | None = None
    benefits: str | None = None
    ministry: str | None = None
    department: str | None = None
    level_or_state: str | None = None
    official_url: str = ""
    apply_url: str | None = None
    source: str | None = None
    last_verified: str | None = None
    documents: str | None = None
    required_documents: list[str] = Field(default_factory=list)
    application_process: str | None = None
    matched_criteria: list[str] = Field(default_factory=list)
    unknown_criteria: list[str] = Field(default_factory=list)


class IneligibleSchemeItem(BaseModel):
    """Schema for disqualified schemes returned in API response."""

    id: str
    name: str
    type: str = "General"
    official_url: str = ""
    disqualification_reasons: list[str] = Field(default_factory=list)
    matched_criteria: list[str] = Field(default_factory=list)


class RecommendationResponse(BaseModel):
    """Structured response payload returned by POST /api/recommend."""

    status: str
    citizen_profile: dict[str, Any]
    missing_fields: list[str]
    total_eligible: int
    total_ineligible: int
    likely_eligible_count: int = 0
    possible_count: int = 0
    not_eligible_count: int = 0
    likely_eligible_schemes: list[SchemeResultItem] = Field(default_factory=list)
    possible_schemes: list[SchemeResultItem] = Field(default_factory=list)
    likely_eligible: list[SchemeResultItem] = Field(default_factory=list)
    possible: list[SchemeResultItem] = Field(default_factory=list)
    eligible_schemes: list[SchemeResultItem] = Field(default_factory=list)
    ineligible_schemes: list[IneligibleSchemeItem] = Field(default_factory=list)
