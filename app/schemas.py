"""Pydantic validation schemas for scheme data integrity and API contracts.

Enforces strict type constraints, reasonable boundary conditions, and mandatory
verification metadata across government scheme definitions and external REST API payloads.
"""

from __future__ import annotations

import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


class SchemeSchema(BaseModel):
    """Pydantic validation model for verifiable government scheme definitions."""

    model_config = ConfigDict(extra="ignore")

    id: str = Field(..., min_length=2, description="Unique slug identifier (e.g. 'pm-scholarship')")
    name: str = Field(..., min_length=2, description="Official statutory title of the scheme")
    short_description: str = Field(..., min_length=10, description="Overview written in own words")
    benefits: str = Field(..., min_length=5, description="Specific entitlements, stipend, loan amount, or subsidy")
    ministry: str = Field(..., min_length=2, description="Responsible government department or ministry")
    level: str = Field(..., pattern="^(central|state)$", description="Jurisdiction level: 'central' or 'state'")
    state: str | None = Field(default=None, description="State/UT name if level is 'state', else null")
    type: str = Field(default="General", min_length=2, description="Classification domain")
    min_age: int | None = Field(default=None, ge=0, le=120, description="Minimum age requirement or null if none")
    max_age: int | None = Field(default=None, ge=0, le=120, description="Upper age limit or null if none")
    max_income: int | None = Field(default=None, ge=0, description="Household income ceiling in INR or null if none")
    categories: list[str] = Field(default_factory=lambda: ["ALL"], description="Quota categories or ['ALL']")
    gender: list[str] | None = Field(default=None, description="Eligible genders or null for no restriction")
    student_required: bool | None = Field(default=None, description="true/false/null meaning 'not specified'")
    documents: list[str] = Field(default_factory=list, description="Required verification documents")
    application_steps: list[str] = Field(default_factory=list, description="Step-by-step guidance to apply")
    official_url: str = Field(..., min_length=8, description="Mandatory official government application portal URL")
    source_url: str = Field(..., min_length=8, description="Mandatory public documentation or gazette reference URL")
    last_verified: str = Field(..., description="Mandatory date of last verification in YYYY-MM-DD format")
    status: str = Field(default="active", pattern="^(active|closed)$", description="Program operational status")

    @field_validator("official_url")
    @classmethod
    def validate_official_url(cls, v: str) -> str:
        """Verify official_url is present, non-empty, and a valid web address."""
        cleaned = (v or "").strip()
        if not cleaned or not (cleaned.startswith("http://") or cleaned.startswith("https://")):
            raise ValueError("official_url is mandatory and must start with http:// or https://")
        return cleaned

    @field_validator("source_url")
    @classmethod
    def validate_source_url(cls, v: str) -> str:
        """Verify source_url is present, non-empty, and a valid web address."""
        cleaned = (v or "").strip()
        if not cleaned or not (cleaned.startswith("http://") or cleaned.startswith("https://")):
            raise ValueError("source_url is mandatory and must start with http:// or https://")
        return cleaned

    @field_validator("last_verified")
    @classmethod
    def validate_last_verified_date(cls, v: str) -> str:
        """Verify last_verified is provided and conforms to ISO YYYY-MM-DD."""
        cleaned = (v or "").strip()
        if not cleaned:
            raise ValueError("last_verified is mandatory and cannot be empty")
        try:
            datetime.date.fromisoformat(cleaned)
        except ValueError as err:
            raise ValueError(f"last_verified must be a valid date in YYYY-MM-DD format (got '{v}')") from err
        return cleaned

    @field_validator("max_age")
    @classmethod
    def validate_age_boundaries(cls, max_age: int | None, info) -> int | None:
        """Verify max_age is greater than or equal to min_age when both are present."""
        min_age = info.data.get("min_age")
        if max_age is not None and min_age is not None and max_age < min_age:
            raise ValueError(f"max_age ({max_age}) cannot be less than min_age ({min_age})")
        return max_age

    @field_validator("state")
    @classmethod
    def validate_state_jurisdiction(cls, state: str | None, info) -> str | None:
        """Ensure state-level schemes specify a valid state name."""
        level = info.data.get("level")
        if level == "state" and not state:
            raise ValueError("State name is required when scheme level is 'state'")
        return state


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
    student: bool | None = Field(default=None, description="Whether currently an enrolled student")
    gender: str | None = Field(default=None, max_length=20, description="Candidate gender (FEMALE, MALE, OTHER)")
    state: str | None = Field(default=None, max_length=50, description="State or Union Territory of residence")


class SchemeResultItem(BaseModel):
    """Schema for individual scheme recommendations returned by the API."""

    id: str
    name: str
    type: str
    score: float
    description: str
    benefits: str
    ministry: str
    level: str
    state: str | None = None
    official_url: str
    source_url: str
    last_verified: str
    required_documents: list[str]
    application_steps: list[str] = Field(default_factory=list)
    matched_criteria: list[str] = Field(default_factory=list)


class IneligibleSchemeItem(BaseModel):
    """Schema for disqualified schemes returned in API response."""

    id: str
    name: str
    type: str
    official_url: str
    disqualification_reasons: list[str]
    matched_criteria: list[str] = Field(default_factory=list)


class RecommendationResponse(BaseModel):
    """Structured response payload returned by POST /api/recommend."""

    status: str
    citizen_profile: dict[str, Any]
    missing_fields: list[str]
    total_eligible: int
    total_ineligible: int
    eligible_schemes: list[SchemeResultItem]
    ineligible_schemes: list[IneligibleSchemeItem]
