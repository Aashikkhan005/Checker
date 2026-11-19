"""Data-driven rule engine for citizen scheme eligibility evaluation.

Replaces monolithic conditional statements with modular, decoupled rule evaluators.
Each rule verifies a discrete eligibility constraint (Status, Age, Income, Category,
Student Status, Gender, and State Domicile) and returns explicit matching, failure,
or unknown justifications. Correctly treats null/empty criteria as UNKNOWN rather
than assuming unrestricted qualification.
"""

from __future__ import annotations

import json
import logging
import re
from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from pydantic import ValidationError

from app.config import config
from app.models import EligibilityResult, Scheme, UserProfile
from app.schemas import SchemeSchema

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RuleEvaluation:
    """Result of an individual rule evaluation.

    Attributes:
        rule_name: Identifier for the rule evaluated.
        status: Outcome status ('passed', 'failed', 'unknown').
        message: Explanatory justification for pass, failure, or unknown.
    """

    rule_name: str
    status: str  # "passed", "failed", "unknown"
    message: str

    @property
    def passed(self) -> bool:
        """Backward-compatibility accessor: True if rule passed."""
        return self.status == "passed"

    @property
    def failed(self) -> bool:
        """True if applicant violated this constraint."""
        return self.status == "failed"

    @property
    def unknown(self) -> bool:
        """True if constraint or user input is unstated / unknown."""
        return self.status == "unknown"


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
            RuleEvaluation with outcome status and descriptive message.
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
                status="failed",
                message="Scheme is currently closed / inactive for applications",
            )
        return RuleEvaluation(
            rule_name=self.name,
            status="passed",
            message="Scheme is active for public enrollment",
        )


class AgeRule(EligibilityRule):
    """Verifies applicant age constraint, treating null/empty as UNKNOWN."""

    @property
    def name(self) -> str:
        return "Age Constraint"

    def evaluate(self, user: UserProfile, scheme: Scheme) -> RuleEvaluation:
        # If neither min nor max age is officially stated, criteria is UNKNOWN
        if scheme.min_age is None and scheme.max_age is None:
            return RuleEvaluation(
                rule_name=self.name,
                status="unknown",
                message="Age criteria not specified in scheme data (UNKNOWN)",
            )

        req_str = ""
        if scheme.min_age is not None and scheme.max_age is not None:
            req_str = f"{scheme.min_age} to {scheme.max_age} years"
        elif scheme.min_age is not None:
            req_str = f"min {scheme.min_age} years"
        else:
            req_str = f"max {scheme.max_age} years"

        if user.age is None:
            return RuleEvaluation(
                rule_name=self.name,
                status="unknown",
                message=f"Age not provided by applicant (scheme requires {req_str})",
            )

        if scheme.min_age is not None and user.age < scheme.min_age:
            return RuleEvaluation(
                rule_name=self.name,
                status="failed",
                message=f"Age {user.age} is below minimum requirement of {scheme.min_age} years",
            )

        if scheme.max_age is not None and user.age > scheme.max_age:
            return RuleEvaluation(
                rule_name=self.name,
                status="failed",
                message=f"Age {user.age} exceeds maximum limit of {scheme.max_age} years",
            )

        return RuleEvaluation(
            rule_name=self.name,
            status="passed",
            message=f"Age {user.age} satisfies age requirement ({req_str})",
        )


class IncomeRule(EligibilityRule):
    """Verifies applicant household income ceiling, treating null as UNKNOWN."""

    @property
    def name(self) -> str:
        return "Income Ceiling"

    def evaluate(self, user: UserProfile, scheme: Scheme) -> RuleEvaluation:
        # Check MIG (Middle Income Group) lower bound requirement if specified in criteria
        if scheme.eligibility_text and user.income is not None:
            text_upper = scheme.eligibility_text.upper()
            if re.search(r"\b(MIG|MIG-I|MIG-II)\b", text_upper) and user.income < 600_001:
                return RuleEvaluation(
                    rule_name=self.name,
                    status="failed",
                    message=f"Income ₹{user.income:,} is below Middle Income Group (MIG) minimum threshold of ₹6,00,001",
                )

        if scheme.max_income is None:
            return RuleEvaluation(
                rule_name=self.name,
                status="unknown",
                message="Income ceiling not specified in scheme data (UNKNOWN)",
            )

        if user.income is None:
            return RuleEvaluation(
                rule_name=self.name,
                status="unknown",
                message=f"Annual income not provided (scheme ceiling is ₹{scheme.max_income:,})",
            )

        if user.income > scheme.max_income:
            return RuleEvaluation(
                rule_name=self.name,
                status="failed",
                message=f"Income ₹{user.income:,} exceeds maximum threshold of ₹{scheme.max_income:,}",
            )

        return RuleEvaluation(
            rule_name=self.name,
            status="passed",
            message=f"Income ₹{user.income:,} is within ceiling of ₹{scheme.max_income:,}",
        )


class CategoryRule(EligibilityRule):
    """Verifies demographic / reservation quota alignment, treating null/empty as UNKNOWN."""

    @property
    def name(self) -> str:
        return "Category Quota"

    def evaluate(self, user: UserProfile, scheme: Scheme) -> RuleEvaluation:
        scheme_cats = scheme.categories
        if not scheme_cats and scheme.category and isinstance(scheme.category, list):
            scheme_cats = scheme.category

        normalized_scheme_cats = [c.strip().upper() for c in (scheme_cats or []) if c.strip()]

        if not normalized_scheme_cats:
            return RuleEvaluation(
                rule_name=self.name,
                status="unknown",
                message="Category quota not specified in scheme data (UNKNOWN)",
            )

        if "ALL" in normalized_scheme_cats:
            return RuleEvaluation(
                rule_name=self.name,
                status="passed",
                message="Open to all demographic categories",
            )

        if user.category is None:
            eligible_str = ", ".join(scheme_cats)
            return RuleEvaluation(
                rule_name=self.name,
                status="unknown",
                message=f"Category not specified (scheme requires: {eligible_str})",
            )

        if user.category.strip().upper() not in normalized_scheme_cats:
            eligible_str = ", ".join(scheme_cats)
            return RuleEvaluation(
                rule_name=self.name,
                status="failed",
                message=f"Category '{user.category}' is not eligible (Eligible: {eligible_str})",
            )

        return RuleEvaluation(
            rule_name=self.name,
            status="passed",
            message=f"Category '{user.category}' qualifies for scheme reservation",
        )


class StudentRule(EligibilityRule):
    """Verifies student status without penalizing students for non-student schemes."""

    @property
    def name(self) -> str:
        return "Student Status"

    def evaluate(self, user: UserProfile, scheme: Scheme) -> RuleEvaluation:
        # null means not specified in structured criteria
        if scheme.student_required is None:
            if scheme.education_related and user.student is True:
                return RuleEvaluation(
                    rule_name=self.name,
                    status="passed",
                    message="Education-related scheme matches enrolled student status",
                )
            return RuleEvaluation(
                rule_name=self.name,
                status="unknown",
                message="Student status requirement not specified in scheme data (UNKNOWN)",
            )

        if scheme.student_required is False:
            return RuleEvaluation(
                rule_name=self.name,
                status="passed",
                message="Open to general citizens (enrolled student status not required)",
            )

        # student_required is True
        if user.student is None:
            return RuleEvaluation(
                rule_name=self.name,
                status="unknown",
                message="Student status not specified (scheme requires enrolled student)",
            )

        if not user.student:
            return RuleEvaluation(
                rule_name=self.name,
                status="failed",
                message="Scheme strictly requires current student status",
            )

        return RuleEvaluation(
            rule_name=self.name,
            status="passed",
            message="Enrolled student status verified",
        )


class GenderRule(EligibilityRule):
    """Verifies gender eligibility quota, treating 'all' as unrestricted."""

    @property
    def name(self) -> str:
        return "Gender Quota"

    def evaluate(self, user: UserProfile, scheme: Scheme) -> RuleEvaluation:
        gender_val = scheme.gender
        if isinstance(gender_val, list):
            g_str = gender_val[0].lower() if gender_val else "all"
        elif gender_val:
            g_str = gender_val.strip().lower()
        else:
            g_str = "all"

        if g_str in ("all", ""):
            return RuleEvaluation(
                rule_name=self.name,
                status="passed",
                message="Open to all genders",
            )

        if user.gender is None:
            return RuleEvaluation(
                rule_name=self.name,
                status="unknown",
                message=f"Gender not specified by applicant (scheme requires: {g_str})",
            )

        if user.gender.strip().lower() != g_str:
            return RuleEvaluation(
                rule_name=self.name,
                status="failed",
                message=f"Gender '{user.gender}' does not match scheme quota ({g_str})",
            )

        return RuleEvaluation(
            rule_name=self.name,
            status="passed",
            message=f"Gender '{user.gender}' satisfies scheme criteria",
        )


class StateRule(EligibilityRule):
    """Verifies regional state/UT domicile requirement."""

    @property
    def name(self) -> str:
        return "State Domicile"

    def evaluate(self, user: UserProfile, scheme: Scheme) -> RuleEvaluation:
        states = list(scheme.states) if scheme.states else []
        if not states and scheme.level_or_state:
            states = [scheme.level_or_state]
        if not states:
            states = ["All"]

        normalized_states = [s.strip().upper() for s in states]

        if "ALL" in normalized_states or (scheme.level_or_state and scheme.level_or_state.lower() == "central"):
            return RuleEvaluation(
                rule_name=self.name,
                status="passed",
                message="Applicable across all Indian States & UTs (Central Program)",
            )

        if user.state is None:
            return RuleEvaluation(
                rule_name=self.name,
                status="unknown",
                message=f"State not specified (scheme is restricted to residents of {', '.join(states)})",
            )

        user_st = user.state.strip().upper()
        if not any(user_st == s for s in normalized_states):
            return RuleEvaluation(
                rule_name=self.name,
                status="failed",
                message=f"State '{user.state}' is outside scheme coverage area ({', '.join(states)})",
            )

        return RuleEvaluation(
            rule_name=self.name,
            status="passed",
            message=f"Resident of '{user.state}' satisfies domicile criteria",
        )


def has_minimum_profile(user: UserProfile) -> tuple[bool, list[str]]:
    """Verify applicant profile has at least 2 of {age, income, category, state} known.

    Returns:
        tuple[bool, list[str]]: (passed, missing_fields)
    """
    known: list[str] = []
    missing: list[str] = []

    # age: known if non-null and > 0
    if user.age is not None and user.age > 0:
        known.append("age")
    else:
        missing.append("age")

    # income: known if non-null and >= 0
    if user.income is not None and user.income >= 0:
        known.append("income")
    else:
        missing.append("annual income")

    # category: known if specified and not 'ANY' / 'ALL' / empty
    if user.category and user.category.strip() and user.category.strip().upper() not in ("ANY", "ALL"):
        known.append("category")
    else:
        missing.append("category")

    # state: known if specified and not 'ALL' / 'ANY' / empty
    if user.state and user.state.strip() and user.state.strip().upper() not in ("ANY", "ALL"):
        known.append("state")
    else:
        missing.append("state")

    return len(known) >= 2, missing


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

    @staticmethod
    def _is_concrete_match(rule: EligibilityRule, scheme: Scheme, user: UserProfile) -> bool:
        """Determine if a passed rule counts as concrete evidence.

        Trivial checks that do NOT count:
        - StatusRule ('Active')
        - GenderRule when gender is 'all'
        - StateRule when states is ['All'] or scheme is Central
        - CategoryRule when category is 'ALL'
        - StudentRule when student is not required (open to general citizens)

        Concrete checks that DO count:
        - AgeRule with stated range
        - IncomeRule with stated ceiling
        - CategoryRule with specific category quota
        - StateRule with specific state domicile
        - GenderRule with specific gender quota
        - StudentRule when student_required is True
        """
        if isinstance(rule, StatusRule):
            return False

        if isinstance(rule, AgeRule):
            return scheme.min_age is not None or scheme.max_age is not None

        if isinstance(rule, IncomeRule):
            return scheme.max_income is not None

        if isinstance(rule, CategoryRule):
            cats = [c.strip().upper() for c in (scheme.categories or [])]
            return bool(cats and "ALL" not in cats)

        if isinstance(rule, StateRule):
            states = [s.strip().upper() for s in (scheme.states or [])]
            is_central = bool(scheme.level_or_state and scheme.level_or_state.lower() == "central")
            return bool(states and "ALL" not in states and not is_central)

        if isinstance(rule, GenderRule):
            g = (scheme.gender or "all").strip().lower()
            return g not in ("all", "")

        if isinstance(rule, StudentRule):
            return scheme.student_required is True

        return False

    @staticmethod
    def _has_blank_restriction(user: UserProfile, scheme: Scheme) -> bool:
        """Check if the applicant left blank a field that the scheme restricts."""
        # Age restriction
        if (scheme.min_age is not None or scheme.max_age is not None) and user.age is None:
            return True

        # Income ceiling restriction
        if scheme.max_income is not None and user.income is None:
            return True

        # Category quota restriction
        cats = [c.strip().upper() for c in (scheme.categories or [])]
        if cats and "ALL" not in cats and (not user.category or not user.category.strip()):
            return True

        # State domicile restriction
        states = [s.strip().upper() for s in (scheme.states or [])]
        is_central = bool(scheme.level_or_state and scheme.level_or_state.lower() == "central")
        if states and "ALL" not in states and not is_central and (not user.state or not user.state.strip()):
            return True

        # Gender quota restriction
        g = (scheme.gender or "all").strip().lower()
        if g not in ("all", "") and (not user.gender or not user.gender.strip()):
            return True

        # Student status restriction
        if scheme.student_required is True and user.student is None:
            return True

        # Disability restriction
        if scheme.disability_required and not getattr(user, "disability", False):
            return True

        # BPL restriction
        if scheme.bpl_required and not getattr(user, "bpl", False):
            return True

        # Residence restriction
        return bool(scheme.residence in ("rural", "urban") and not getattr(user, "rural_urban", None))

    @staticmethod
    def _has_unconfirmed_target_group(user: UserProfile, scheme: Scheme) -> bool:
        """Check if scheme text restricts to specific target demographics unconfirmed by applicant."""
        text = f"{scheme.name} {scheme.description} {scheme.eligibility_text or ''} {scheme.beneficiary_type or ''}".lower()

        # Check for minority target
        minority_keywords = ["minority", "muslim", "christian", "sikh", "buddhist", "jain", "parsi"]
        if any(re.search(r"\b" + re.escape(kw) + r"\b", text) for kw in minority_keywords):
            user_cat = (user.category or "").strip().upper()
            if user_cat != "MINORITY":
                return True

        # Check for disability target in text
        disability_keywords = [
            "disability",
            "differently abled",
            "divyang",
            "visually impaired",
            "hearing impaired",
            "handicapped",
        ]
        if any(re.search(r"\b" + re.escape(kw) + r"\b", text) for kw in disability_keywords) and not getattr(
            user, "disability", False
        ):
            return True

        # Check for senior citizen target in text
        return bool(("senior citizen" in text or "old age pension" in text) and (user.age is None or user.age < 60))

    def evaluate(self, user: UserProfile, scheme: Scheme) -> EligibilityResult:
        """Evaluate all registered rules for a given user and scheme.

        Categorizes citizenship fit into:
        - 'Likely eligible': Meets at least 2 concrete constraints, every known rule passes,
          and no restricted criteria were left blank.
        - 'Possible': No disqualification, but concrete evidence is insufficient or criteria are unstated.
        - 'Not eligible': Disqualified by one or more hard constraints.

        Args:
            user: Citizen profile.
            scheme: Government scheme criteria.

        Returns:
            EligibilityResult containing matched, failed, and unknown reasons.
        """
        matched_reasons: list[str] = []
        failed_reasons: list[str] = []
        unknown_reasons: list[str] = []
        concrete_matches: int = 0

        for rule in self.rules:
            res = rule.evaluate(user, scheme)
            if res.status == "passed":
                matched_reasons.append(res.message)
                if self._is_concrete_match(rule, scheme, user):
                    concrete_matches += 1
            elif res.status == "failed":
                failed_reasons.append(res.message)
            else:
                unknown_reasons.append(res.message)

        # Check residence, disability, BPL constraints
        if scheme.residence in ("rural", "urban"):
            user_res = getattr(user, "rural_urban", None)
            if user_res and user_res == scheme.residence:
                concrete_matches += 1
            elif user_res and user_res != scheme.residence:
                failed_reasons.append(f"Residence requirement ({scheme.residence}) not met")

        if scheme.disability_required and getattr(user, "disability", False):
            concrete_matches += 1

        if scheme.bpl_required and getattr(user, "bpl", False):
            concrete_matches += 1

        # Check if the user left a field blank that the scheme restricts
        blank_restriction = self._has_blank_restriction(user, scheme)

        # Target group guard
        target_group_flag = self._has_unconfirmed_target_group(user, scheme)

        if failed_reasons:
            status = "Not eligible"
            is_eligible = False
        elif (
            concrete_matches >= 2
            and not blank_restriction
            and scheme.for_individuals is not False
            and not scheme.needs_review
            and not target_group_flag
        ):
            status = "Likely eligible"
            is_eligible = True
        else:
            status = "Possible"
            is_eligible = True

        return EligibilityResult(
            scheme=scheme,
            status=status,
            is_eligible=is_eligible,
            matched_reasons=matched_reasons,
            failed_reasons=failed_reasons,
            unknown_reasons=unknown_reasons,
            score=0.0,
            concrete_matches=concrete_matches,
        )


# Singleton default rule engine instance
default_rule_engine = RuleEngine()


def load_schemes(data_path: Path | None = None) -> list[Scheme]:
    """Load and validate government scheme definitions using Pydantic at startup.

    Gracefully skips individually malformed schemes with a logged warning and count
    instead of crashing the application.

    Args:
        data_path: Optional custom path to JSON file; defaults to config.DATA_PATH.

    Returns:
        List of validated Scheme domain dataclasses.

    Raises:
        FileNotFoundError: If the specified data file does not exist.
        ValueError: If JSON syntax decoding fails.
    """
    path = data_path or config.DATA_PATH
    if not path.exists():
        raise FileNotFoundError(f"Schemes data file not found at: {path}")

    with path.open("r", encoding="utf-8") as f:
        try:
            raw_schemes = json.load(f)
        except json.JSONDecodeError as e:
            raise ValueError(f"Malformed JSON in {path}: {e}") from e

    if not isinstance(raw_schemes, list):
        raise ValueError(f"Expected a list of scheme objects in {path}, got {type(raw_schemes).__name__}")

    validated_schemes: list[Scheme] = []
    skipped_count = 0

    for idx, raw_item in enumerate(raw_schemes):
        if not isinstance(raw_item, dict):
            skipped_count += 1
            logger.warning("Skipping non-dict scheme item at index %d", idx)
            continue
        try:
            validated_item = SchemeSchema.model_validate(raw_item)
            validated_schemes.append(Scheme.from_dict(validated_item.model_dump()))
        except (ValidationError, Exception) as e:
            skipped_count += 1
            scheme_title = raw_item.get("name", f"Index #{idx}")
            logger.warning("Skipping malformed scheme '%s' (index %d): %s", scheme_title, idx, e)

    if skipped_count > 0:
        logger.warning(
            "Loaded %d valid schemes; skipped %d malformed scheme(s) from %s.",
            len(validated_schemes),
            skipped_count,
            path,
        )
    else:
        logger.info("Successfully loaded %d schemes from %s", len(validated_schemes), path)

    return validated_schemes


def evaluate_scheme(user: UserProfile, scheme: Scheme) -> EligibilityResult:
    """Evaluate a single scheme against a user profile using the default rule engine."""
    return default_rule_engine.evaluate(user, scheme)


def evaluate_all(
    user: UserProfile, schemes: Sequence[Scheme]
) -> tuple[list[EligibilityResult], list[EligibilityResult], list[EligibilityResult]]:
    """Evaluate user eligibility across all available schemes.

    Args:
        user: Citizen profile under evaluation.
        schemes: Collection of government schemes.

    Returns:
        A tuple of (likely_eligible, possible, not_eligible).
    """
    likely_eligible: list[EligibilityResult] = []
    possible: list[EligibilityResult] = []
    not_eligible: list[EligibilityResult] = []

    for scheme in schemes:
        result = evaluate_scheme(user, scheme)
        if result.status == "Likely eligible":
            likely_eligible.append(result)
        elif result.status == "Possible":
            possible.append(result)
        else:
            not_eligible.append(result)

    return likely_eligible, possible, not_eligible
