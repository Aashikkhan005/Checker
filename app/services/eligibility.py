"""Data-driven rule engine for citizen scheme eligibility evaluation.

Replaces monolithic conditional statements with modular, decoupled rule evaluators.
Each rule verifies a discrete eligibility constraint (Status, Age, Income, Category,
Student Status, Gender, and State Domicile) and returns explicit matching or
failure justifications. Correctly treats null (None) values as 'no restriction'
without inventing default thresholds.
"""

from __future__ import annotations

import json
from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from pydantic import ValidationError

from app.config import config
from app.models import EligibilityResult, Scheme, UserProfile
from app.schemas import SchemeSchema


@dataclass(frozen=True)
class RuleEvaluation:
    """Result of an individual rule evaluation.

    Attributes:
        rule_name: Identifier for the rule evaluated.
        passed: Boolean indicating whether the constraint was met.
        message: Explanatory justification for pass or failure.
    """

    rule_name: str
    passed: bool
    message: str


class EligibilityRule(ABC):
    """Abstract base class for a discrete eligibility rule."""

    @property
    @abstractmethod
    def name(self) -> str:
        """Name of the rule."""
        pass

    @abstractmethod
    def evaluate(self, user: UserProfile, scheme: Scheme) -> RuleEvaluation:
        """Evaluate the rule against applicant profile and scheme criteria.

        Args:
            user: Citizen profile.
            scheme: Scheme definition.

        Returns:
            RuleEvaluation with boolean passed and descriptive message.
        """
        pass


class StatusRule(EligibilityRule):
    """Verifies that the scheme is currently active."""

    @property
    def name(self) -> str:
        return "Program Status"

    def evaluate(self, user: UserProfile, scheme: Scheme) -> RuleEvaluation:
        if scheme.status == "closed":
            return RuleEvaluation(
                rule_name=self.name,
                passed=False,
                message="Scheme is currently closed / inactive for applications",
            )
        return RuleEvaluation(
            rule_name=self.name,
            passed=True,
            message="Scheme is active for public enrollment",
        )


class AgeRule(EligibilityRule):
    """Verifies that applicant age falls within [min_age, max_age], treating null as unrestricted."""

    @property
    def name(self) -> str:
        return "Age Constraint"

    def evaluate(self, user: UserProfile, scheme: Scheme) -> RuleEvaluation:
        # If neither min nor max age is officially stated, there is no restriction
        if scheme.min_age is None and scheme.max_age is None:
            return RuleEvaluation(
                rule_name=self.name,
                passed=True,
                message="No age restriction officially specified",
            )

        if user.age is None:
            req_str = ""
            if scheme.min_age is not None and scheme.max_age is not None:
                req_str = f"{scheme.min_age} to {scheme.max_age} years"
            elif scheme.min_age is not None:
                req_str = f"min {scheme.min_age} years"
            else:
                req_str = f"max {scheme.max_age} years"
            return RuleEvaluation(
                rule_name=self.name,
                passed=False,
                message=f"Age not provided (scheme requires {req_str})",
            )

        if scheme.min_age is not None and user.age < scheme.min_age:
            return RuleEvaluation(
                rule_name=self.name,
                passed=False,
                message=f"Age {user.age} is below minimum requirement of {scheme.min_age} years",
            )

        if scheme.max_age is not None and user.age > scheme.max_age:
            return RuleEvaluation(
                rule_name=self.name,
                passed=False,
                message=f"Age {user.age} exceeds maximum limit of {scheme.max_age} years",
            )

        return RuleEvaluation(
            rule_name=self.name,
            passed=True,
            message=f"Age {user.age} satisfies age requirement",
        )


class IncomeRule(EligibilityRule):
    """Verifies that household income does not exceed max_income, treating null as unrestricted."""

    @property
    def name(self) -> str:
        return "Income Ceiling"

    def evaluate(self, user: UserProfile, scheme: Scheme) -> RuleEvaluation:
        # If max_income is null, no income ceiling exists officially
        if scheme.max_income is None:
            return RuleEvaluation(
                rule_name=self.name,
                passed=True,
                message="No income ceiling officially specified (open to all income brackets)",
            )

        if user.income is None:
            return RuleEvaluation(
                rule_name=self.name,
                passed=False,
                message=f"Annual income not provided (scheme ceiling is ₹{scheme.max_income:,})",
            )

        if user.income > scheme.max_income:
            return RuleEvaluation(
                rule_name=self.name,
                passed=False,
                message=f"Income ₹{user.income:,} exceeds maximum threshold of ₹{scheme.max_income:,}",
            )

        return RuleEvaluation(
            rule_name=self.name,
            passed=True,
            message=f"Income ₹{user.income:,} is within ceiling of ₹{scheme.max_income:,}",
        )


class CategoryRule(EligibilityRule):
    """Verifies demographic / reservation quota alignment, treating null/ALL as unrestricted."""

    @property
    def name(self) -> str:
        return "Category Quota"

    def evaluate(self, user: UserProfile, scheme: Scheme) -> RuleEvaluation:
        normalized_scheme_cats = [c.upper() for c in (scheme.categories or ["ALL"])]

        if not normalized_scheme_cats or "ALL" in normalized_scheme_cats:
            return RuleEvaluation(
                rule_name=self.name,
                passed=True,
                message="Open to all demographic categories",
            )

        if user.category is None:
            eligible_str = ", ".join(scheme.categories)
            return RuleEvaluation(
                rule_name=self.name,
                passed=False,
                message=f"Category not specified (scheme requires: {eligible_str})",
            )

        if user.category.upper() not in normalized_scheme_cats:
            eligible_str = ", ".join(scheme.categories)
            return RuleEvaluation(
                rule_name=self.name,
                passed=False,
                message=f"Category '{user.category}' is not eligible (Eligible: {eligible_str})",
            )

        return RuleEvaluation(
            rule_name=self.name,
            passed=True,
            message=f"Category '{user.category}' qualifies for scheme reservation",
        )


class StudentRule(EligibilityRule):
    """Verifies student status without penalizing students for non-student schemes.

    Treats student_required=None as 'not specified' / unrestricted.
    """

    @property
    def name(self) -> str:
        return "Student Status"

    def evaluate(self, user: UserProfile, scheme: Scheme) -> RuleEvaluation:
        # null means not specified -> no restriction
        if scheme.student_required is None:
            return RuleEvaluation(
                rule_name=self.name,
                passed=True,
                message="No student status restriction officially specified",
            )

        # false means student status is not required -> open to students and non-students alike
        if scheme.student_required is False:
            return RuleEvaluation(
                rule_name=self.name,
                passed=True,
                message="Open to general citizens (enrolled student status not required)",
            )

        # true strictly requires enrolled student status
        if user.student is None:
            return RuleEvaluation(
                rule_name=self.name,
                passed=False,
                message="Student status not specified (scheme requires enrolled student)",
            )

        if not user.student:
            return RuleEvaluation(
                rule_name=self.name,
                passed=False,
                message="Scheme strictly requires current student status",
            )

        return RuleEvaluation(
            rule_name=self.name,
            passed=True,
            message="Enrolled student status verified",
        )


class GenderRule(EligibilityRule):
    """Verifies gender eligibility quota, treating null/ALL as unrestricted."""

    @property
    def name(self) -> str:
        return "Gender Quota"

    def evaluate(self, user: UserProfile, scheme: Scheme) -> RuleEvaluation:
        if scheme.gender is None or not scheme.gender:
            return RuleEvaluation(
                rule_name=self.name,
                passed=True,
                message="No gender restriction officially specified (open to all genders)",
            )

        normalized_scheme_genders = [g.upper() for g in scheme.gender]
        if "ALL" in normalized_scheme_genders:
            return RuleEvaluation(
                rule_name=self.name,
                passed=True,
                message="Open to all genders",
            )

        if user.gender is None:
            required_genders = ", ".join(scheme.gender)
            return RuleEvaluation(
                rule_name=self.name,
                passed=False,
                message=f"Gender not specified (scheme is reserved for {required_genders})",
            )

        if user.gender.upper() not in normalized_scheme_genders:
            required_genders = ", ".join(scheme.gender)
            return RuleEvaluation(
                rule_name=self.name,
                passed=False,
                message=f"Gender '{user.gender}' does not match scheme quota ({required_genders})",
            )

        return RuleEvaluation(
            rule_name=self.name,
            passed=True,
            message=f"Gender '{user.gender}' satisfies scheme criteria",
        )


class StateRule(EligibilityRule):
    """Verifies regional state/UT domicile requirement, treating central/null as unrestricted."""

    @property
    def name(self) -> str:
        return "State Domicile"

    def evaluate(self, user: UserProfile, scheme: Scheme) -> RuleEvaluation:
        # Central schemes or schemes with state=null apply nationally
        if scheme.level == "central" or scheme.state is None or scheme.state.upper() == "ALL":
            return RuleEvaluation(
                rule_name=self.name,
                passed=True,
                message="Applicable across all Indian States & UTs (Central Program)",
            )

        if user.state is None:
            return RuleEvaluation(
                rule_name=self.name,
                passed=False,
                message=f"State not specified (scheme is restricted to residents of {scheme.state})",
            )

        if user.state.upper() != scheme.state.upper():
            return RuleEvaluation(
                rule_name=self.name,
                passed=False,
                message=f"State '{user.state}' is outside scheme coverage area ({scheme.state})",
            )

        return RuleEvaluation(
            rule_name=self.name,
            passed=True,
            message=f"Resident of '{user.state}' satisfies domicile criteria",
        )


class RuleEngine:
    """Configurable pipeline that evaluates multiple eligibility rules."""

    def __init__(self, rules: list[EligibilityRule] | None = None) -> None:
        """Initialize engine with an ordered list of rules."""
        self.rules: list[EligibilityRule] = rules or [
            StatusRule(),
            AgeRule(),
            IncomeRule(),
            CategoryRule(),
            StudentRule(),
            GenderRule(),
            StateRule(),
        ]

    def evaluate(self, user: UserProfile, scheme: Scheme) -> EligibilityResult:
        """Evaluate all registered rules for a given user and scheme.

        Args:
            user: Citizen profile.
            scheme: Government scheme criteria.

        Returns:
            EligibilityResult containing matched reasons and failed reasons.
        """
        matched_reasons: list[str] = []
        failed_reasons: list[str] = []

        for rule in self.rules:
            res = rule.evaluate(user, scheme)
            if res.passed:
                matched_reasons.append(res.message)
            else:
                failed_reasons.append(res.message)

        is_eligible = len(failed_reasons) == 0
        return EligibilityResult(
            scheme=scheme,
            is_eligible=is_eligible,
            matched_reasons=matched_reasons,
            failed_reasons=failed_reasons,
        )


# Singleton default rule engine instance
default_rule_engine = RuleEngine()


def load_schemes(data_path: Path | None = None) -> list[Scheme]:
    """Load and validate government scheme definitions using Pydantic at startup.

    Args:
        data_path: Optional custom path to JSON file; defaults to config.DATA_PATH.

    Returns:
        List of validated Scheme domain dataclasses.

    Raises:
        FileNotFoundError: If the specified data file does not exist.
        ValueError: If JSON syntax or Pydantic schema validation fails.
    """
    path = data_path or config.DATA_PATH
    if not path.exists():
        raise FileNotFoundError(f"Schemes data file not found at: {path}")

    with path.open("r", encoding="utf-8") as f:
        try:
            raw_schemes = json.load(f)
        except json.JSONDecodeError as e:
            raise ValueError(f"Malformed JSON in {path}: {e}") from e

    validated_schemes: list[Scheme] = []
    for idx, raw_item in enumerate(raw_schemes):
        try:
            # Validate schema integrity using Pydantic
            validated_item = SchemeSchema.model_validate(raw_item)
            validated_schemes.append(Scheme.from_dict(validated_item.model_dump()))
        except ValidationError as e:
            scheme_title = raw_item.get("name", f"Index #{idx}")
            raise ValueError(f"Schema validation error in scheme '{scheme_title}': {e}") from e

    return validated_schemes


def evaluate_scheme(user: UserProfile, scheme: Scheme) -> EligibilityResult:
    """Evaluate a single scheme against a user profile using the default rule engine."""
    return default_rule_engine.evaluate(user, scheme)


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
