"""Pydantic validation schemas for scheme data integrity and API contracts.

Enforces strict type constraints, reasonable boundary conditions, and required
metadata across government scheme definitions and external REST API payloads.
"""

from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


class SchemeSchema(BaseModel):
    """Pydantic validation model for government scheme definitions."""

    model_config = ConfigDict(extra="ignore")

    name: str = Field(..., min_length=2, description="Official title of the scheme")
    type: str = Field(..., min_length=2, description="Classification domain")
    min_age: int = Field(default=0, ge=0, le=120, description="Minimum age requirement")
    max_age: Optional[int] = Field(default=None, ge=0, le=120, description="Upper age limit")
    max_income: int = Field(default=10_000_000, ge=0, description="Income ceiling in INR")
    category: list[str] = Field(default_factory=lambda: ["ALL"], description="Eligible categories")
    student: bool = Field(default=False, description="Strict requirement for student status")
    gender: list[str] = Field(default_factory=lambda: ["ALL"], description="Eligible genders")
    state: list[str] = Field(default_factory=lambda: ["ALL"], description="Eligible states/UTs")
    documents: list[str] = Field(default_factory=list, description="Required verification documents")
    description: str = Field(..., min_length=10, description="Summary of scheme objectives")
    official_url: str = Field(..., min_length=10, description="Official government portal URL")

    @field_validator("max_age")
    @classmethod
    def validate_age_boundaries(cls, max_age: Optional[int], info) -> Optional[int]:
        """Verify max_age is greater than or equal to min_age when both are present."""
        min_age = info.data.get("min_age", 0)
        if max_age is not None and max_age < min_age:
            raise ValueError(f"max_age ({max_age}) cannot be less than min_age ({min_age})")
        return max_age


class RecommendationRequest(BaseModel):
    """Input payload contract for the POST /api/recommend endpoint.

    Supports either a freeform query string OR structured demographic fields.
    """

    model_config = ConfigDict(extra="forbid")

    # Freeform natural language query
    query: Optional[str] = Field(
        default=None,
        max_length=1000,
        description="Freeform citizen query in natural language (max 1000 characters)",
    )

    # Structured fields
    age: Optional[int] = Field(default=None, ge=0, le=120, description="Candidate age in years")
    income: Optional[int] = Field(default=None, ge=0, le=100_000_000, description="Household annual income in INR")
    category: Optional[str] = Field(default=None, max_length=50, description="Reservation category (General, OBC, SC, ST, EWS, Minority)")
    student: Optional[bool] = Field(default=None, description="Whether currently an enrolled student")
    gender: Optional[str] = Field(default=None, max_length=20, description="Candidate gender (FEMALE, MALE, OTHER)")
    state: Optional[str] = Field(default=None, max_length=50, description="State or Union Territory of residence")


class SchemeResultItem(BaseModel):
    """Schema for individual scheme recommendations returned by the API."""

    name: str
    type: str
    score: float
    description: str
    official_url: str
    required_documents: list[str]
    matched_criteria: list[str] = Field(default_factory=list)


class IneligibleSchemeItem(BaseModel):
    """Schema for disqualified schemes returned in API response."""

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
