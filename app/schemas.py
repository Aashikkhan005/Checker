"""Pydantic validation schemas for scheme data integrity.

Enforces strict type constraints, reasonable boundary conditions, and required
metadata across all government scheme definitions at application startup.
"""

from __future__ import annotations

from typing import Optional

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

