"""Data-driven rule engine for citizen scheme eligibility evaluation.

Replaces monolithic conditional statements with modular, decoupled rule evaluators.
Each rule verifies a discrete eligibility constraint (Status, Age, Income, Category,
Student Status, Gender, and State Domicile) and returns explicit matching, failure,
or unknown justifications. Correctly treats null/empty criteria as UNKNOWN rather
than assuming unrestricted qualification.
"""

from __future__ import annotations

import datetime
import json
import logging
import re
from abc import ABC, abstractmethod
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from app.config import config
from app.models import (
    TN_COMMUNITY_TO_CENTRAL,
    EligibilityResult,
    Scheme,
    UserProfile,
    normalize_tn_community,
)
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
    missing_answer: bool = False
    actionable: bool = False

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


def extract_mentioned_tn_communities(text: str | None) -> list[str]:
    """Extract Tamil Nadu communities mentioned in scheme text using word boundaries."""
    if not text:
        return []

    mentioned: set[str] = set()

    # 1. BCM
    if re.search(r"\b(?:BCM|Backward\s+Class\s+Muslims?)\b", text, re.IGNORECASE):
        mentioned.add("BCM")

    # 2. MBC
    if re.search(r"\b(?:MBC|Most\s+Backward(?:\s+Classes?)?)\b", text, re.IGNORECASE):
        mentioned.add("MBC")

    # 3. DNC
    if re.search(r"\b(?:DNC|Denotified\s+(?:Communities|Tribes?|Class(?:es)?))\b", text, re.IGNORECASE):
        mentioned.add("DNC")

    # 4. SC(A)
    if re.search(r"\b(?:SC\s*\(?A\)?|Arunthathiyars?)\b", text, re.IGNORECASE):
        mentioned.add("SC(A)")

    # 5. BC: check after masking MBC and BCM phrases to avoid false positives
    masked_for_bc = re.sub(
        r"\b(?:MBC|Most\s+Backward(?:\s+Classes?)?|BCM|Backward\s+Class\s+Muslims?)\b",
        "___",
        text,
        flags=re.IGNORECASE,
    )
    if re.search(r"\b(?:BC|Backward\s+Classes?|Backward\s+Class)\b", masked_for_bc, re.IGNORECASE):
        mentioned.add("BC")

    return sorted(mentioned)


def user_matches_tn_communities(user_community: str | None, mentioned: list[str]) -> bool:
    """Check if applicant's TN community matches any of the mentioned communities."""
    if not user_community or not mentioned:
        return False

    norm = normalize_tn_community(user_community)
    if norm == "BC":
        return "BC" in mentioned
    if norm == "BCM":
        # BCM counts as BC for text matching
        return "BCM" in mentioned or "BC" in mentioned
    if norm == "MBC/DNC":
        return "MBC" in mentioned or "DNC" in mentioned
    if norm == "SC(A) Arunthathiyar":
        return "SC(A)" in mentioned
    if norm == "SC":
        return "SC" in mentioned
    if norm == "ST":
        return "ST" in mentioned
    if norm == "OC":
        return "OC" in mentioned or "General" in mentioned

    return False


def get_bc_only_income_limit(eligibility_text: str | None, default_max: int | None = None) -> tuple[bool, int | None]:
    """Detect if eligibility text specifies an income ceiling that applies ONLY to Backward Classes (BC).

    Returns:
        tuple[bool, int | None]: (is_bc_only, bc_income_ceiling)
    """
    if not eligibility_text:
        return False, None

    has_bc_income = bool(
        re.search(
            r"(?:Backward\s+Classes?|\(BC\)|BC\s+students).*?income|income.*?(?:Backward\s+Classes?|\(BC\)|BC\s+students)",
            eligibility_text,
            re.IGNORECASE,
        )
    )
    if not has_bc_income:
        return False, None

    limit = default_max

    m_lakh = re.search(
        r"(?:Backward\s+Classes?[^;\n]*?income[^;\n]*?(?:₹|rs\.?\s*)(\d+(?:\.\d+)?)\s*lakh|income[^;\n]*?(?:₹|rs\.?\s*)(\d+(?:\.\d+)?)\s*lakh[^;\n]*?(?:for\s+Backward\s+Classes?|\(BC\)))",
        eligibility_text,
        re.IGNORECASE,
    )
    if m_lakh:
        val = m_lakh.group(1) or m_lakh.group(2)
        if val:
            limit = int(float(val) * 100_000)
    else:
        m_num = re.search(
            r"(?:Backward\s+Classes?[^;\n]*?income[^;\n]*?(?:₹|rs\.?\s*)([0-9,]+)|income[^;\n]*?(?:₹|rs\.?\s*)([0-9,]+)[^;\n]*?(?:for\s+Backward\s+Classes?|\(BC\)))",
            eligibility_text,
            re.IGNORECASE,
        )
        if m_num:
            val = m_num.group(1) or m_num.group(2)
            if val:
                limit = int(val.replace(",", ""))

    return True, limit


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

        # Check if income ceiling is restricted to Backward Classes (BC) only
        is_bc_only, bc_limit = get_bc_only_income_limit(scheme.eligibility_text, scheme.max_income)
        if is_bc_only:
            user_comm = normalize_tn_community(user.community)
            if user_comm == "MBC/DNC":
                return RuleEvaluation(
                    rule_name=self.name,
                    status="unknown",
                    message="Income limit applies to BC students only",
                    actionable=True,
                )
            if user_comm in ("BC", "BCM"):
                effective_limit = bc_limit if bc_limit is not None else scheme.max_income
                if effective_limit is not None:
                    if user.income is None:
                        return RuleEvaluation(
                            rule_name=self.name,
                            status="unknown",
                            message=f"Annual income not provided (scheme ceiling for BC is ₹{effective_limit:,})",
                        )
                    if user.income > effective_limit:
                        return RuleEvaluation(
                            rule_name=self.name,
                            status="failed",
                            message=f"Income ₹{user.income:,} exceeds maximum threshold of ₹{effective_limit:,} for BC students",
                        )
                    return RuleEvaluation(
                        rule_name=self.name,
                        status="passed",
                        message=f"Income ₹{user.income:,} is within ceiling of ₹{effective_limit:,} for BC students",
                    )
            # If applicant is another community or community not stated
            return RuleEvaluation(
                rule_name=self.name,
                status="unknown",
                message="Income limit applies to BC students only",
                actionable=True,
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
            # If scheme text mentions TN communities and name/beneficiary_type is not restricted,
            # don't fail here; let TamilNaduCommunityRule govern the evaluation.
            scheme_full_text = f"{scheme.name} {scheme.description or ''} {scheme.eligibility_text or ''} {scheme.beneficiary_type or ''}"
            tn_mentioned = extract_mentioned_tn_communities(scheme_full_text)
            name_bene_text = f"{scheme.name} {scheme.beneficiary_type or ''}"
            name_tn_restricted = extract_mentioned_tn_communities(name_bene_text)

            if tn_mentioned and not name_tn_restricted:
                return RuleEvaluation(
                    rule_name=self.name,
                    status="unknown",
                    message=f"Mentions communities: {', '.join(tn_mentioned)}",
                    actionable=True,
                )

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
                missing_answer=True,
            )

        if not user.student:
            return RuleEvaluation(
                rule_name=self.name,
                status="failed",
                message="Scheme strictly requires current student status (applicant answered No)",
            )

        return RuleEvaluation(
            rule_name=self.name,
            status="passed",
            message="Enrolled student status confirmed",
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


ALL_STATES: list[str] = [
    "Andaman and Nicobar Islands",
    "Andhra Pradesh",
    "Arunachal Pradesh",
    "Assam",
    "Bihar",
    "Chandigarh",
    "Chhattisgarh",
    "Dadra & Nagar Haveli and Daman & Diu",
    "Delhi",
    "Goa",
    "Gujarat",
    "Haryana",
    "Himachal Pradesh",
    "Jammu and Kashmir",
    "Jharkhand",
    "Karnataka",
    "Kerala",
    "Ladakh",
    "Lakshadweep",
    "Madhya Pradesh",
    "Maharashtra",
    "Manipur",
    "Meghalaya",
    "Mizoram",
    "Nagaland",
    "Odisha",
    "Puducherry",
    "Punjab",
    "Rajasthan",
    "Sikkim",
    "Tamil Nadu",
    "Telangana",
    "Tripura",
    "Uttar Pradesh",
    "Uttarakhand",
    "West Bengal",
]


class DisabilityRule(EligibilityRule):
    """Verifies disability criteria. If scheme requires it and user answered No, fails."""

    @property
    def name(self) -> str:
        return "Disability Requirement"

    def evaluate(self, user: UserProfile, scheme: Scheme) -> RuleEvaluation:
        text = f"{scheme.name} {scheme.description} {scheme.eligibility_text or ''} {scheme.beneficiary_type or ''}".lower()
        is_req = scheme.disability_required or bool(
            re.search(r"\b(disability|differently abled|divyang|handicapped|pwd)\b", text)
        )
        if not is_req:
            return RuleEvaluation(self.name, "unknown", "No disability requirement specified")

        if user.disability is None:
            return RuleEvaluation(self.name, "unknown", "Disability status not specified", missing_answer=True)
        if user.disability:
            return RuleEvaluation(self.name, "passed", "Benchmark disability requirement satisfied")

        return RuleEvaluation(
            self.name, "failed", "Scheme strictly requires disability certification (applicant answered No)"
        )


class BplRule(EligibilityRule):
    """Verifies Below Poverty Line (BPL) criteria. If scheme requires it and user answered No, fails."""

    @property
    def name(self) -> str:
        return "BPL Requirement"

    def evaluate(self, user: UserProfile, scheme: Scheme) -> RuleEvaluation:
        text = f"{scheme.name} {scheme.description} {scheme.eligibility_text or ''} {scheme.beneficiary_type or ''}".lower()
        is_req = scheme.bpl_required or bool(re.search(r"\b(below poverty line|bpl|antodaya|destitute)\b", text))
        if not is_req:
            return RuleEvaluation(self.name, "unknown", "No BPL requirement specified")

        if user.bpl is None:
            return RuleEvaluation(
                self.name, "unknown", "Below Poverty Line (BPL) status not specified", missing_answer=True
            )
        if user.bpl:
            return RuleEvaluation(self.name, "passed", "Below Poverty Line (BPL) status confirmed")

        return RuleEvaluation(
            self.name, "failed", "Scheme strictly requires Below Poverty Line (BPL) status (applicant answered No)"
        )


class MinorityRule(EligibilityRule):
    """Verifies minority community requirement. If scheme requires it and user answered No, fails."""

    @property
    def name(self) -> str:
        return "Minority Quota"

    def evaluate(self, user: UserProfile, scheme: Scheme) -> RuleEvaluation:
        text = f"{scheme.name} {scheme.description} {scheme.eligibility_text or ''} {scheme.beneficiary_type or ''}".lower()
        cats = [c.strip().upper() for c in (scheme.categories or [])]
        clean_text = re.sub(
            r"\b(?:backward\s+class\s+muslims?|bcm|minorities\s+welfare(?:\s+department)?)\b",
            " ",
            text,
            flags=re.IGNORECASE,
        )
        is_minority_req = ("MINORITY" in cats) or bool(
            re.search(r"\b(minority|minorities|muslim|christian|sikh|buddhist|jain|parsi|nmdfc)\b", clean_text)
        )
        if not is_minority_req:
            return RuleEvaluation(self.name, "unknown", "No minority community requirement specified")

        user_is_minority = user.minority or (user.category and user.category.strip().upper() == "MINORITY")
        if user_is_minority:
            return RuleEvaluation(self.name, "passed", "Notified minority community membership confirmed")

        if user.minority is None:
            return RuleEvaluation(self.name, "unknown", "Minority status not specified", missing_answer=True)

        return RuleEvaluation(
            self.name, "failed", "Scheme requires notified minority community membership (applicant answered No)"
        )


class WidowRule(EligibilityRule):
    """Verifies widow / destitute woman requirement. If scheme requires it and user answered No, fails."""

    @property
    def name(self) -> str:
        return "Widow Status"

    def evaluate(self, user: UserProfile, scheme: Scheme) -> RuleEvaluation:
        text = f"{scheme.name} {scheme.description} {scheme.eligibility_text or ''} {scheme.beneficiary_type or ''}".lower()
        is_widow_req = bool(re.search(r"\b(widow|widows|destitute women|deserted wife|divorcee)\b", text))
        if not is_widow_req:
            return RuleEvaluation(self.name, "unknown", "No widow status requirement specified")

        if user.widow is None:
            return RuleEvaluation(self.name, "unknown", "Widow status not specified", missing_answer=True)
        if user.widow:
            return RuleEvaluation(self.name, "passed", "Widow / destitute category confirmed")

        return RuleEvaluation(self.name, "failed", "Scheme requires widow or destitute status (applicant answered No)")


class SeniorCitizenRule(EligibilityRule):
    """Verifies senior citizen requirement. If scheme requires it and user answered No, fails."""

    @property
    def name(self) -> str:
        return "Senior Citizen Status"

    def evaluate(self, user: UserProfile, scheme: Scheme) -> RuleEvaluation:
        text = f"{scheme.name} {scheme.description} {scheme.eligibility_text or ''} {scheme.beneficiary_type or ''}".lower()
        is_senior_req = (scheme.min_age is not None and scheme.min_age >= 60) or bool(
            re.search(r"\b(senior citizen|senior citizens|old age pension|elderly)\b", text)
        )
        if not is_senior_req:
            return RuleEvaluation(self.name, "unknown", "No senior citizen requirement specified")

        is_senior = user.senior_citizen or (user.age is not None and user.age >= 60)
        if is_senior:
            return RuleEvaluation(self.name, "passed", "Senior citizen eligibility confirmed")

        if user.senior_citizen is None:
            if user.age is None:
                return RuleEvaluation(self.name, "unknown", "Senior citizen status not specified", missing_answer=True)
            return RuleEvaluation(self.name, "failed", f"Age {user.age} is below the senior citizen threshold of 60")

        return RuleEvaluation(
            self.name, "failed", "Scheme requires senior citizen status (aged 60+) (applicant answered No)"
        )


class FarmerRule(EligibilityRule):
    """Verifies farmer / agricultural worker requirement. If scheme requires it and user answered No, fails."""

    @property
    def name(self) -> str:
        return "Farmer Status"

    def evaluate(self, user: UserProfile, scheme: Scheme) -> RuleEvaluation:
        text = f"{scheme.name} {scheme.description} {scheme.eligibility_text or ''} {scheme.beneficiary_type or ''}".lower()
        is_farmer_req = bool(re.search(r"\b(farmer|farmers|kisan|cultivator|cultivators|agricultural worker)\b", text))
        if not is_farmer_req:
            return RuleEvaluation(self.name, "unknown", "No farmer status requirement specified")

        if user.farmer is None:
            return RuleEvaluation(self.name, "unknown", "Farmer status not specified", missing_answer=True)
        if user.farmer:
            return RuleEvaluation(self.name, "passed", "Farmer / agricultural worker status confirmed")

        return RuleEvaluation(
            self.name, "failed", "Scheme requires farmer or agricultural worker status (applicant answered No)"
        )


class ResidenceRule(EligibilityRule):
    """Verifies rural vs urban residence requirement. If scheme requires rural and user answered No, fails."""

    @property
    def name(self) -> str:
        return "Residence Area"

    def evaluate(self, user: UserProfile, scheme: Scheme) -> RuleEvaluation:
        if scheme.residence in ("rural", "urban") and user.rural is None:
            return RuleEvaluation(self.name, "unknown", "Rural or urban residence not specified", missing_answer=True)
        if scheme.residence == "rural":
            if user.rural:
                return RuleEvaluation(self.name, "passed", "Rural residence requirement satisfied")
            return RuleEvaluation(
                self.name, "failed", "Scheme strictly requires rural residence (applicant answered No / Urban)"
            )

        if scheme.residence == "urban":
            if not user.rural:
                return RuleEvaluation(self.name, "passed", "Urban residence requirement satisfied")
            return RuleEvaluation(self.name, "failed", "Scheme strictly requires urban residence (applicant is Rural)")

        return RuleEvaluation(self.name, "unknown", "No specific urban/rural residence requirement")


class TamilNaduCommunityRule(EligibilityRule):
    """Verifies Tamil Nadu specific community reservation constraints."""

    @property
    def name(self) -> str:
        return "Tamil Nadu Community"

    def evaluate(self, user: UserProfile, scheme: Scheme) -> RuleEvaluation:
        is_tn_user = bool((user.state and user.state.strip().title() == "Tamil Nadu") or user.community)
        if not is_tn_user:
            return RuleEvaluation(
                rule_name=self.name,
                status="passed",
                message="Not applicable outside Tamil Nadu",
            )

        # Check scheme text (name, description, eligibility_text, beneficiary_type)
        scheme_full_text = (
            f"{scheme.name} {scheme.description or ''} {scheme.eligibility_text or ''} {scheme.beneficiary_type or ''}"
        )
        mentioned = extract_mentioned_tn_communities(scheme_full_text)

        if not mentioned:
            return RuleEvaluation(
                rule_name=self.name,
                status="unknown",
                message="No specific Tamil Nadu community criteria specified",
            )

        if not user.community:
            return RuleEvaluation(self.name, "unknown", "Tamil Nadu community not specified", missing_answer=True)

        if user_matches_tn_communities(user.community, mentioned):
            return RuleEvaluation(
                rule_name=self.name,
                status="passed",
                message=f"Community '{user.community}' matches scheme criteria (mentions: {', '.join(mentioned)})",
            )

        # User's community does not match the mentioned communities.
        # Use "Not eligible" ONLY when name or beneficiary_type is explicitly restricted to those communities.
        name_bene_text = f"{scheme.name} {scheme.beneficiary_type or ''}"
        restricted_mentioned = extract_mentioned_tn_communities(name_bene_text)
        if restricted_mentioned:
            return RuleEvaluation(
                rule_name=self.name,
                status="failed",
                message=f"Scheme restricted to {', '.join(restricted_mentioned)} (applicant is '{user.community}')",
            )

        return RuleEvaluation(
            rule_name=self.name,
            status="unknown",
            message=f"Mentions communities: {', '.join(mentioned)}",
            actionable=True,
        )


def validate_community_category(
    community: str | None, category: str | None, state: str | None = None
) -> tuple[bool, str | None]:
    """Validate that community and category are not contradictory.

    Returns:
        tuple[bool, str | None]: (is_valid, error_message)
    """
    if not community or not category:
        return True, None

    norm_comm = normalize_tn_community(community)
    cat_upper = category.strip().upper()

    if not norm_comm or not cat_upper:
        return True, None

    derived = TN_COMMUNITY_TO_CENTRAL.get(norm_comm.upper())
    if not derived:
        return True, None

    # EWS cannot be combined with reserved communities (BC, BCM, MBC/DNC, SC, SC(A), ST)
    if cat_upper == "EWS" and norm_comm in ("BC", "BCM", "MBC/DNC", "SC", "SC(A) Arunthathiyar", "ST"):
        return (
            False,
            f"Contradictory selection: EWS category cannot be combined with reserved community '{norm_comm}'.",
        )

    # Direct category mismatch (except OC which can be General or EWS)
    if norm_comm == "OC":
        if cat_upper not in ("GENERAL", "EWS"):
            return (
                False,
                f"Contradictory selection: OC community belongs to General category, but '{category}' was selected.",
            )
    elif cat_upper != derived:
        return (
            False,
            f"Contradictory selection: Community '{norm_comm}' maps to central category '{derived}', but '{category}' was selected.",
        )

    return True, None


def check_required_fields(user: UserProfile) -> tuple[bool, list[str]]:
    """Verify applicant profile has all required fields filled: age, income, category, gender, state.

    If state is Tamil Nadu, Community (Tamil Nadu) is required and Category is derived.

    Returns:
        tuple[bool, list[str]]: (is_complete, missing_fields)
    """
    missing: list[str] = []

    if user.age is None or user.age <= 0:
        missing.append("age")

    if user.income is None or user.income < 0:
        missing.append("annual income")

    is_tn = bool(user.state and user.state.strip().title() == "Tamil Nadu")

    valid_cats = ("GENERAL", "OBC", "SC", "ST", "EWS")
    if (not user.category or user.category.strip().upper() not in valid_cats) and not is_tn:
        missing.append("category")

    valid_genders = ("FEMALE", "MALE", "OTHER")
    if not user.gender or user.gender.strip().upper() not in valid_genders:
        missing.append("gender")

    if not user.state or not user.state.strip() or user.state.strip().upper() in ("", "ALL", "ANY"):
        missing.append("state")

    if is_tn and (not user.community or not user.community.strip()):
        missing.append("Community (Tamil Nadu)")

    return len(missing) == 0, missing


def has_minimum_profile(user: UserProfile) -> tuple[bool, list[str]]:
    """Check if profile has at least 2 of {age, income, category, state} known."""
    known_count = 0
    missing: list[str] = []

    if user.age is not None and user.age > 0:
        known_count += 1
    else:
        missing.append("age")

    if user.income is not None and user.income >= 0:
        known_count += 1
    else:
        missing.append("annual income")

    if user.category and user.category.strip() and user.category.strip().upper() != "ALL":
        known_count += 1
    else:
        missing.append("category")

    if user.state and user.state.strip() and user.state.strip().upper() not in ("ALL", "ANY"):
        known_count += 1
    else:
        missing.append("state")

    return known_count >= 2, missing


POST_MATRIC_LEVELS: set[str] = {
    "Higher secondary (11th-12th)",
    "ITI/Diploma",
    "Undergraduate",
    "Postgraduate",
    "PhD",
}


def _extract_levels_from_text(text: str) -> set[str]:
    """Extract education levels from an arbitrary text snippet using word-boundary keywords."""
    levels: set[str] = set()

    # 1. PhD / Doctoral
    if re.search(r"\b(ph\.?\s*d|phd|doctorate|doctoral)\b", text, re.IGNORECASE):
        levels.add("PhD")

    # 2. Postgraduate / Master / M.Phil
    if re.search(
        r"\b(postgraduate(?:s)?|post[\s-]graduate(?:s)?|\bpg\b|master(?:\'s)?|m\.?\s*tech|mtech|m\.?\s*sc|msc|m\.?\s*phil|mphil)\b",
        text,
        re.IGNORECASE,
    ):
        levels.add("Postgraduate")

    # 3. Undergraduate / Degree / B.Tech / B.E.
    if re.search(
        r"\b(undergraduate(?:s)?|under[\s-]graduate(?:s)?|\bug\b|b\.?\s*tech|btech|b\.e\.|b\.e\b|bachelor(?:\'s)?|(?<!post[\s-])degree(?!\s+of\s+disability)|(?<!post[\s-])graduation)\b",
        text,
        re.IGNORECASE,
    ):
        levels.add("Undergraduate")

    # 4. ITI / Diploma / Polytechnic
    if re.search(r"\b(iti|diploma|polytechnic)\b", text, re.IGNORECASE):
        levels.add("ITI/Diploma")

    # 5. Higher Secondary / 11th / 12th / Intermediate / +2
    if re.search(
        r"\b(higher[\s-]?secondary|senior[\s-]?secondary|intermediate|\b11th\b|\b12th\b|class\s*(?:xi|xii|11|12)\b|standard\s*(?:xi|xii|11|12)\b|\+2)\b",
        text,
        re.IGNORECASE,
    ):
        levels.add("Higher secondary (11th-12th)")

    # 6. School / Pre-Matric / 9th / 10th
    if re.search(
        r"\b(pre[\s-]?matric|primary\s+school|middle\s+school|elementary\s+school|\b9th\b|\b10th\b|class\s*(?:ix|x|[1-9]|10)\b|standard\s*(?:ix|x|[1-9]|10)\b)\b",
        text,
        re.IGNORECASE,
    ):
        levels.add("School (up to 10th)")

    # 7. Post-Matric covers all post-10th levels
    if re.search(r"\bpost[\s-]?matric\b", text, re.IGNORECASE):
        levels.update(POST_MATRIC_LEVELS)
        levels.discard("School (up to 10th)")
    elif re.search(r"\bschool(s|ing)?\b", text, re.IGNORECASE):
        levels.add("School (up to 10th)")
        levels.add("Higher secondary (11th-12th)")

    return levels


def extract_scheme_education_levels(scheme: Scheme) -> set[str]:
    """Extract required or mentioned education levels from scheme metadata.

    Searches name + description + eligibility_text using word-boundary, case-insensitive keywords:
    - school / pre-matric / 9th / 10th / 11th / 12th
    - ITI / diploma
    - undergraduate / UG / B.Tech / B.E. / degree
    - postgraduate / PG / Master / M.Phil / PhD
    """
    text = f"{scheme.name} {scheme.description or ''} {scheme.eligibility_text or ''}"
    return _extract_levels_from_text(text)


_MANDATORY_EDU_RE = re.compile(
    r"\b(?:must|should|shall|required\s+to|minimum\s+(?:educational\s+)?qualification|"
    r"educational\s+qualification|passed\s+(?:the\s+)?|degree\s+passed|diploma\s+holder)\b",
    re.IGNORECASE,
)
_NEGATED_EDU_RE = re.compile(
    r"\b(?:no\s+(?:minimum\s+)?(?:educational\s+)?qualification|irrespective\s+of\s+(?:educational\s+)?qualification|"
    r"irrespective\s+of\s+education|regardless\s+of\s+education|not\s+mandatory|no\s+formal\s+education)\b",
    re.IGNORECASE,
)
_OTHER_PERSON_EDU_RE = re.compile(
    r"\b(?:bride|bridegroom|spouse|wife|husband|parents?|guardians?|children|child|ward|dependent)\b",
    re.IGNORECASE,
)
_EXTRA_EDU_QUALIFIER_RE = re.compile(
    r"(?:\b(?:first[\s-]?class|second[\s-]?class|distinction|honours?|honors?)\b|"
    r"\b(?:minimum|at\s+least)\s+\d+(?:\.\d+)?\s*(?:%|percent\b)(?=\s|[.,;:!?)]|$))",
    re.IGNORECASE,
)
_EDU_ABBR_DOT_RE = re.compile(
    r"\b((?:[BM]\.(?:Tech|Sc|Com|Phil|Ed|E|A)|Ph\.D))\.(?=\s)",
    re.IGNORECASE,
)


def extract_mandatory_education_requirement(scheme: Scheme) -> tuple[set[str], bool, bool]:
    """Extract explicit mandatory educational prerequisites from eligibility_text.

    Distinguishes mandatory qualification clauses from incidental educational mentions,
    detects when the requirement applies to another person (e.g. bride/spouse/ward),
    and detects additional academic-class/merit qualifiers (e.g. first-class, distinction)
    that UserProfile.education_level alone cannot establish.

    Returns:
        tuple[set[str], bool, bool]: (mandatory_levels, refers_to_other_person, has_extra_qualifier)
    """
    elig_text = scheme.eligibility_text or ""
    if not elig_text.strip():
        return set(), False, False

    mandatory_levels: set[str] = set()
    refers_to_other_person = False
    has_extra_qualifier = False

    protected = _EDU_ABBR_DOT_RE.sub(r"\1<EDU_DOT>", elig_text)
    for raw_line in re.split(r"\n+|;+|(?<=[a-z]{2}[.!?])\s+", protected):
        clause = raw_line.replace("<EDU_DOT>", ".").strip()
        if not clause or _NEGATED_EDU_RE.search(clause):
            continue
        if not _MANDATORY_EDU_RE.search(clause):
            continue
        clause_levels = _extract_levels_from_text(clause)
        if not clause_levels:
            continue
        mandatory_levels.update(clause_levels)
        if _OTHER_PERSON_EDU_RE.search(clause):
            refers_to_other_person = True
        if _EXTRA_EDU_QUALIFIER_RE.search(clause):
            has_extra_qualifier = True

    return mandatory_levels, refers_to_other_person, has_extra_qualifier


def is_explicitly_restricted_by_name_or_beneficiary(scheme: Scheme, user_level: str | None) -> bool:
    """Check if scheme NAME or beneficiary_type explicitly restricts candidate level.

    Examples from prompt: 'Post-Matric', 'PhD'.
    When restricted, candidate not in the allowed levels gets 'Not eligible'.
    """
    header_text = f"{scheme.name} {scheme.beneficiary_type or ''}"

    if re.search(r"\bpost[\s-]?matric\b", header_text, re.IGNORECASE):
        return user_level in ("School (up to 10th)", "Not studying")

    if re.search(r"\bpre[\s-]?matric\b", header_text, re.IGNORECASE):
        return user_level != "School (up to 10th)"

    if re.search(r"\b(ph\.?\s*d|phd|doctorate|doctoral)\b", header_text, re.IGNORECASE):
        return user_level != "PhD"

    if re.search(
        r"\b(postgraduate|post[\s-]graduate|\bpg\b|master(?:\'s)?|m\.?\s*tech|mtech|m\.?\s*sc|msc|m\.?\s*phil|mphil)\b",
        header_text,
        re.IGNORECASE,
    ):
        return user_level not in ("Postgraduate", "PhD")

    if re.search(
        r"\b(undergraduate|under[\s-]graduate|\bug\b|b\.?\s*tech|btech|b\.e\.|b\.e\b|bachelor(?:\'s)?)\b",
        header_text,
        re.IGNORECASE,
    ):
        return user_level != "Undergraduate"

    if re.search(r"\b(iti|diploma|polytechnic)\b", header_text, re.IGNORECASE):
        return user_level != "ITI/Diploma"

    if re.search(
        r"\b(higher[\s-]?secondary|senior[\s-]?secondary|intermediate|\b11th\b|\b12th\b)\b",
        header_text,
        re.IGNORECASE,
    ):
        return user_level != "Higher secondary (11th-12th)"

    if re.search(r"\bschool(s|ing)?\b", header_text, re.IGNORECASE):
        return user_level not in ("School (up to 10th)", "Higher secondary (11th-12th)")

    return False


class EducationLevelRule(EligibilityRule):
    """Verifies candidate education level against scheme educational criteria."""

    @property
    def name(self) -> str:
        return "Education Level"

    def evaluate(self, user: UserProfile, scheme: Scheme) -> RuleEvaluation:
        named_levels = extract_scheme_education_levels(scheme)
        if not named_levels:
            return RuleEvaluation(
                rule_name=self.name,
                status="passed",
                message="No specific education level restriction",
            )

        mandatory_levels, refers_to_other_person, has_extra_qualifier = extract_mandatory_education_requirement(scheme)

        # If a mandatory educational prerequisite applies to another person (e.g. bride/spouse/ward),
        # UserProfile cannot establish that person's qualification.
        if refers_to_other_person:
            sorted_levels = ", ".join(sorted(mandatory_levels or named_levels))
            return RuleEvaluation(
                rule_name=self.name,
                status="unknown",
                message=f"Mentions levels: {sorted_levels} (applies to another person/beneficiary; confirm qualification)",
                missing_answer=True,
            )

        if user.education_level is not None:
            # Inferred age-based education must not satisfy an explicit mandatory qualification requirement.
            if getattr(user, "education_level_inferred", False) and mandatory_levels:
                sorted_levels = ", ".join(sorted(mandatory_levels))
                return RuleEvaluation(
                    rule_name=self.name,
                    status="unknown",
                    message=f"Mentions levels: {sorted_levels} (education level inferred from age; confirm qualification)",
                    missing_answer=True,
                )

            target_levels = mandatory_levels if mandatory_levels else named_levels
            if user.education_level in target_levels:
                if has_extra_qualifier:
                    sorted_levels = ", ".join(sorted(target_levels))
                    return RuleEvaluation(
                        rule_name=self.name,
                        status="unknown",
                        message=f"Mentions levels: {sorted_levels} (requires additional academic/class qualification; confirm criteria)",
                        missing_answer=True,
                    )
                return RuleEvaluation(
                    rule_name=self.name,
                    status="passed",
                    message=f"Education level matches scheme criteria ({user.education_level})",
                )

            if is_explicitly_restricted_by_name_or_beneficiary(scheme, user.education_level):
                sorted_levels = ", ".join(sorted(target_levels))
                return RuleEvaluation(
                    rule_name=self.name,
                    status="failed",
                    message=f"Scheme is restricted to {sorted_levels}; current level is {user.education_level}",
                )

            sorted_levels = ", ".join(sorted(target_levels))
            return RuleEvaluation(
                rule_name=self.name,
                status="unknown",
                message=f"Mentions levels: {sorted_levels}",
                missing_answer=bool(mandatory_levels),
                actionable=bool(mandatory_levels),
            )

        if mandatory_levels or is_explicitly_restricted_by_name_or_beneficiary(scheme, None):
            sorted_levels = ", ".join(sorted(mandatory_levels or named_levels))
            return RuleEvaluation(
                rule_name=self.name,
                status="unknown",
                message=f"Mentions levels: {sorted_levels}",
                missing_answer=True,
            )

        return RuleEvaluation(
            rule_name=self.name,
            status="unknown",
            message="Education level not specified",
        )


def is_scheme_for_user_state(scheme: Scheme, user_state: str | None) -> bool:
    """Verify if a scheme applies to user's state or nationwide."""
    if not user_state or not user_state.strip() or user_state.strip().upper() in ("", "ALL", "ANY"):
        return True

    states = [s.strip().upper() for s in (scheme.states or [])]
    is_central = bool(scheme.level_or_state and scheme.level_or_state.lower() == "central") or (
        scheme.level == "central"
    )
    if "ALL" in states or not states or is_central or (scheme.state and scheme.state.upper() == "ALL"):
        return True

    user_st = user_state.strip().upper()
    if user_st in states:
        return True
    return bool(scheme.state and scheme.state.strip().upper() == user_st)


def parse_qualification_paths(text: str | None) -> list[list[list[str]]]:
    """Parse explicit 'must be X or Y' sentences, retaining AND within each path.

    Unsupported atoms remain unresolved. Parenthesized expressions are left for
    source review rather than flattened.
    """
    groups = []
    for match in re.finditer(r"\bmust be\s+([^.!\n]+)", text or "", re.IGNORECASE):
        clause = match.group(1).strip().lower()
        if not re.search(r"\bor\b", clause):
            continue
        if "(" in clause or ")" in clause:
            groups.append([[clause]])
            continue
        groups.append(
            [
                [re.sub(r"^(?:a|an)\s+", "", atom.strip()) for atom in re.split(r"\s+and\s+", path)]
                for path in re.split(r"\s+or\s+", clause)
            ]
        )
    return groups


QUALIFICATION_FIELDS = {
    "widow": "widow",
    "farmer": "farmer",
    "student": "student",
    "disabled": "disability",
    "person with a disability": "disability",
    "bpl": "bpl",
    "below poverty line": "bpl",
    "minority": "minority",
}


def evaluate_qualification_paths(paths: list[list[str]], user: UserProfile) -> tuple[str, set[str]]:
    """Use three-valued AND within a path and OR across complete paths."""
    unresolved = False
    for path in paths:
        values = [getattr(user, QUALIFICATION_FIELDS.get(atom, ""), None) for atom in path]
        if all(value is True for value in values):
            return "passed", {QUALIFICATION_FIELDS[atom] for atom in path}
        if not any(value is False for value in values):
            unresolved = True
    return ("unknown" if unresolved else "failed"), set()


HECTARE_TO_ACRES = 2.47105

_ACADEMIC_OPTIONAL_RE = re.compile(r"\b(preferably|desirable|optional)\b", re.IGNORECASE)
_ACADEMIC_CONTEXT_RE = re.compile(
    r"\b(marks|aggregate|score|cgpa|ogpa|gpa|percentage|exam|examination|qualifying|class\s*(?:10|12|x|xii)|10th|12th|10\+2|graduate|postgraduate|diploma)\b",
    re.IGNORECASE,
)
_NON_ACADEMIC_PCT_RE = re.compile(
    r"\b(disability|disabled|benchmark|handicap|subsidy|interest|discount|quota|reservation|relaxation|concession|grant|reimbursement)\b",
    re.IGNORECASE,
)
_ACADEMIC_PCT_RE = re.compile(
    r"(?:(more\s+than|above|greater\s+than|below|less\s+than|under|not\s+more\s+than|maximum(?:\s+of)?)\s+)?"
    r"(\d{1,3}(?:\.\d+)?)\s*%\s*(?:of\s+)?(?:(marks|aggregate|score|percentage))?\b"
    r"|(?:at\s+least|minimum(?:\s+of)?|min\.?|not\s+less\s+than)\s+(\d{1,3}(?:\.\d+)?)\s*%\s*(?:of\s+)?(?:(marks|aggregate|score|percentage))?\b",
    re.IGNORECASE,
)
_CGPA_SCALED_RE = re.compile(
    r"(?:(more\s+than|above|greater\s+than|below|less\s+than)\s+)?(\d+(?:\.\d+)?)\s*/\s*(\d+(?:\.\d+)?)\s*(?:cgpa|ogpa|gpa)\b"
    r"|\b(?:cgpa|ogpa|gpa)\s*(?:of\s+)?(more\s+than|above|greater\s+than|below|less\s+than|at\s+least|minimum(?:\s+of)?|>=)?\s*(\d+(?:\.\d+)?)\s*(?:/|out\s+of|on\s+a\s+scale\s+of)\s*(\d+(?:\.\d+)?)\b",
    re.IGNORECASE,
)
_CGPA_UNSCALED_RE = re.compile(r"\b(?:cgpa|ogpa|gpa)\b", re.IGNORECASE)
_ACADEMIC_NEGATION_RE = re.compile(r"\b(not(?!\s+less\s+than)|never|except|without|unless)\b", re.IGNORECASE)
_ACADEMIC_STAGES_RE = re.compile(
    r"\b(10th|class\s*10|matric|12th|10\+2|class\s*12|diploma|graduate|graduation|bachelor|postgraduate|post[\s-]graduate|pg|master)\b",
    re.IGNORECASE,
)
_CATEGORY_RELAX_RE = re.compile(r"\b(sc|st|obc|ews|pwd|reserved|general)\b", re.IGNORECASE)

_LAND_SKIP_RE = re.compile(
    r"\b(for\s+which\s+subsidy|maximum\s+grant|subsidy\s+is\s+eligible|assistance\s+up\s+to|benefit\s+up\s+to|reimbursement|preferably|optional)\b",
    re.IGNORECASE,
)
_LAND_UNSUPPORTED_UNIT_RE = re.compile(
    r"\b\d+(?:\.\d+)?\s*(bighas?|kathas?|kanals?|gunthas?|marlas?|cents?|sq\.?\s*ft|sq\.?\s*m)\b",
    re.IGNORECASE,
)
_LAND_RANGE_RE = re.compile(
    r"\b(?:ranging\s+from|between)\s+(\d+(?:\.\d+)?)\s*(acres?|hectares?|ha)?\s*(?:to|and)\s*(\d+(?:\.\d+)?)\s*(acres?|hectares?|ha)\b"
    r"|\bminimum(?:\s+of)?\s+(\d+(?:\.\d+)?)\s*(acres?|hectares?|ha)\s+and\s+(?:a\s+)?maximum(?:\s+of)?\s+(\d+(?:\.\d+)?)\s*(acres?|hectares?|ha)\b",
    re.IGNORECASE,
)
_LAND_UPPER_RE = re.compile(
    r"\b(not\s+own\s+more\s+than|not\s+more\s+than|up\s+to|upto|maximum(?:\s+of)?|max\.?|less\s+than|below)\s+(\d+(?:\.\d+)?)\s*(acres?|hectares?|ha)\b",
    re.IGNORECASE,
)
_LAND_LOWER_RE = re.compile(
    r"\b(minimum(?:\s+of)?|min\.?|at\s+least|more\s+than|above)\s+(\d+(?:\.\d+)?)\s*(acres?|hectares?|ha)\b",
    re.IGNORECASE,
)

_RESIDENCY_DURATION_RE = re.compile(
    r"\b(?:resident|residing|living|domicile)\b[^.!\n]{0,60}?\b"
    r"(for\s+more\s+than|for\s+at\s+least|for\s+a\s+minimum\s+of|for\s+the\s+(?:past|last)|more\s+than|exceeding|above|at\s+least|minimum(?:\s+of)?|for|past|last)\s+"
    r"(\d{1,2})\s+years?\b",
    re.IGNORECASE,
)
_FAMILY_RESIDENCY_RE = re.compile(
    r"\b(parents?|father|mother|guardian|spouse|family|ancestors?|forefathers?)\b",
    re.IGNORECASE,
)


def _to_acres(value: float, unit: str) -> float:
    u = unit.lower()
    if u.startswith("acre"):
        return value
    return value * HECTARE_TO_ACRES


def extract_academic_criteria(scheme: Scheme) -> dict[str, Any] | None:
    """Conservatively extract mandatory academic percentage or scaled CGPA criteria."""
    elig = scheme.eligibility_text or ""
    if not elig.strip():
        return None

    pct_thresholds: list[tuple[float, bool]] = []
    cgpa_thresholds: list[tuple[float, float, bool]] = []
    mentions_unscaled_cgpa = False
    ambiguous = False
    explicit_or = False
    explicit_and = False
    mandatory_line_count = 0
    stages_found: set[str] = set()

    for line in elig.splitlines():
        clean = line.strip()
        if not clean:
            continue

        line_pcts: list[tuple[float, bool]] = []
        line_cgpas: list[tuple[float, float, bool]] = []

        for m in _ACADEMIC_PCT_RE.finditer(clean):
            val_str = m.group(2) or m.group(4)
            unit_word = m.group(3) or m.group(5)
            if not val_str:
                continue
            val = float(val_str)
            if not (0.0 < val <= 100.0):
                continue
            ctx = clean[max(0, m.start() - 35) : min(len(clean), m.end() + 35)]
            near_ctx = clean[max(0, m.start() - 12) : min(len(clean), m.end() + 18)]
            # Skip only if optional/preference applies to this specific clause
            clause = re.split(r"[;()]", clean[: m.start()])[-1] + re.split(r"[;()]", clean[m.start() :])[0]
            if _ACADEMIC_OPTIONAL_RE.search(clause):
                continue
            if _NON_ACADEMIC_PCT_RE.search(near_ctx) and not unit_word:
                continue
            if not unit_word and not _ACADEMIC_CONTEXT_RE.search(ctx):
                continue
            mod = (m.group(1) or "").lower()
            if mod in ("below", "less than", "under", "not more than") or mod.startswith("maximum"):
                ambiguous = True
                continue
            if _ACADEMIC_NEGATION_RE.search(ctx):
                ambiguous = True
                continue
            line_pcts.append((val, mod in ("more than", "above", "greater than")))

        for m in _CGPA_SCALED_RE.finditer(clean):
            val_str = m.group(2) or m.group(5)
            scale_str = m.group(3) or m.group(6)
            if not val_str or not scale_str:
                continue
            val, scale = float(val_str), float(scale_str)
            if 0.0 < scale <= 10.0 and 0.0 < val <= scale:
                clause = re.split(r"[;()]", clean[: m.start()])[-1] + re.split(r"[;()]", clean[m.start() :])[0]
                if _ACADEMIC_OPTIONAL_RE.search(clause):
                    continue
                mod = (m.group(1) or m.group(4) or "").lower()
                if mod in ("below", "less than"):
                    ambiguous = True
                    continue
                line_cgpas.append((val, scale, mod in ("more than", "above", "greater than")))

        if not line_cgpas and _CGPA_UNSCALED_RE.search(clean) and not _ACADEMIC_OPTIONAL_RE.search(clean):
            mentions_unscaled_cgpa = True

        if line_pcts or line_cgpas:
            if re.search(r"\b(?:or|equivalent|alternatively)\b", clean, re.IGNORECASE):
                if re.search(r"\band\b", clean, re.IGNORECASE):
                    ambiguous = True
                elif (
                    line_pcts
                    and line_cgpas
                    or re.match(r"^(?:[-•*]|\d+\.)?\s*(?:or|alternatively)\b", clean, re.IGNORECASE)
                ):
                    explicit_or = True
            if re.search(r"\b(?:and|both|as\s+well\s+as)\b", clean, re.IGNORECASE) and (line_pcts and line_cgpas):
                explicit_and = True
            if re.search(r"\b(?:must|minimum|at\s+least|required|requires)\b", clean, re.IGNORECASE):
                mandatory_line_count += 1

        if (
            (line_pcts or line_cgpas)
            and _CATEGORY_RELAX_RE.search(clean)
            and (len(line_pcts) > 1 or re.search(r"\brelaxation\b", clean, re.IGNORECASE))
        ):
            ambiguous = True

        for st_m in _ACADEMIC_STAGES_RE.finditer(clean):
            if line_pcts or line_cgpas:
                stages_found.add(st_m.group(1).lower())

        pct_thresholds.extend(line_pcts)
        cgpa_thresholds.extend(line_cgpas)

    if not pct_thresholds and not cgpa_thresholds and not mentions_unscaled_cgpa and not ambiguous:
        return None

    unique_pcts = {(v, ex) for v, ex in pct_thresholds}
    unique_cgpas = {(v, sc, ex) for v, sc, ex in cgpa_thresholds}

    if len(unique_pcts) > 1 or len(unique_cgpas) > 1 or len(stages_found) > 1:
        ambiguous = True
    if mentions_unscaled_cgpa and not unique_cgpas and not explicit_or:
        ambiguous = True

    combine_op = "and"
    if unique_pcts and unique_cgpas:
        if explicit_or and not explicit_and:
            combine_op = "or"
        elif (
            explicit_and
            and not explicit_or
            or mandatory_line_count >= 2
            and not re.search(r"\b(?:or|equivalent)\b", elig, re.IGNORECASE)
        ):
            combine_op = "and"
        else:
            ambiguous = True

    return {
        "pct": pct_thresholds[0][0] if len(unique_pcts) == 1 and not ambiguous else None,
        "pct_exclusive": pct_thresholds[0][1] if len(unique_pcts) == 1 and not ambiguous else False,
        "cgpa": cgpa_thresholds[0][0] if len(unique_cgpas) == 1 and not ambiguous else None,
        "cgpa_scale": cgpa_thresholds[0][1] if len(unique_cgpas) == 1 and not ambiguous else None,
        "cgpa_exclusive": cgpa_thresholds[0][2] if len(unique_cgpas) == 1 and not ambiguous else False,
        "combine_op": combine_op,
        "ambiguous": ambiguous,
    }


def extract_landholding_criteria(scheme: Scheme) -> dict[str, Any] | None:
    """Conservatively extract mandatory landholding bounds (normalized to acres)."""
    elig = scheme.eligibility_text or ""
    if not elig.strip():
        return None

    lower_bounds: list[tuple[float, bool]] = []
    upper_bounds: list[tuple[float, bool]] = []
    ambiguous = False
    found = False

    for line in elig.splitlines():
        clean = line.strip()
        if not clean:
            continue

        # Check clauses independently so an optional/benefit note doesn't suppress a mandatory clause
        for clause_raw in re.split(r"[;()]", clean):
            clause = clause_raw.strip()
            if not clause or _LAND_SKIP_RE.search(clause):
                continue

            if _LAND_UNSUPPORTED_UNIT_RE.search(clause):
                found = True
                ambiguous = True
                continue

            norm = re.sub(r"\b1/2\s*(acres?|hectares?|ha)\b", r"0.5 \1", clause, flags=re.IGNORECASE)

            m_range = _LAND_RANGE_RE.search(norm)
            if m_range:
                found = True
                if m_range.group(1):
                    lo_v = float(m_range.group(1))
                    hi_v = float(m_range.group(3))
                    hi_u = m_range.group(4)
                    lo_u = m_range.group(2) or hi_u
                else:
                    lo_v = float(m_range.group(5))
                    lo_u = m_range.group(6)
                    hi_v = float(m_range.group(7))
                    hi_u = m_range.group(8)
                lower_bounds.append((_to_acres(lo_v, lo_u), False))
                upper_bounds.append((_to_acres(hi_v, hi_u), False))
                if _CATEGORY_RELAX_RE.search(clause) or re.search(r"\bor\b", clause, re.IGNORECASE):
                    ambiguous = True
                continue

            clause_matched = False
            for m_upper in _LAND_UPPER_RE.finditer(norm):
                found = True
                clause_matched = True
                kw = m_upper.group(1).lower()
                upper_bounds.append(
                    (_to_acres(float(m_upper.group(2)), m_upper.group(3)), kw in ("less than", "below"))
                )

            # Mask out upper-bound expressions before matching lower bounds (e.g. "not more than 2 acres")
            norm_for_lower = _LAND_UPPER_RE.sub(" ", norm)
            for m_lower in _LAND_LOWER_RE.finditer(norm_for_lower):
                found = True
                clause_matched = True
                kw = m_lower.group(1).lower()
                lower_bounds.append(
                    (_to_acres(float(m_lower.group(2)), m_lower.group(3)), kw in ("more than", "above"))
                )

            if clause_matched and (_CATEGORY_RELAX_RE.search(clause) or re.search(r"\bor\b", clause, re.IGNORECASE)):
                ambiguous = True

    if not found:
        return None

    unique_lowers = {(round(v, 5), ex) for v, ex in lower_bounds}
    unique_uppers = {(round(v, 5), ex) for v, ex in upper_bounds}
    if len(unique_lowers) > 1 or len(unique_uppers) > 1:
        ambiguous = True

    min_acres = lower_bounds[0][0] if len(unique_lowers) == 1 else None
    min_exclusive = lower_bounds[0][1] if len(unique_lowers) == 1 else False
    max_acres = upper_bounds[0][0] if len(unique_uppers) == 1 else None
    max_exclusive = upper_bounds[0][1] if len(unique_uppers) == 1 else False

    if min_acres is not None and max_acres is not None and min_acres > max_acres:
        ambiguous = True

    return {
        "min_acres": None if ambiguous else min_acres,
        "min_exclusive": False if ambiguous else min_exclusive,
        "max_acres": None if ambiguous else max_acres,
        "max_exclusive": False if ambiguous else max_exclusive,
        "ambiguous": ambiguous,
    }


def extract_residency_duration_criteria(scheme: Scheme) -> dict[str, Any] | None:
    """Conservatively extract mandatory applicant residency duration in years."""
    elig = scheme.eligibility_text or ""
    if not elig.strip():
        return None

    matches: list[tuple[int, bool, bool]] = []
    ambiguous = False

    for line in elig.splitlines():
        clean = line.strip()
        if not clean:
            continue
        for m in _RESIDENCY_DURATION_RE.finditer(clean):
            years = int(m.group(2))
            kw = m.group(1).lower()
            exclusive = any(tok in kw for tok in ("more than", "exceeding", "above"))
            if _FAMILY_RESIDENCY_RE.search(clean):
                ambiguous = True
            has_alt = bool(
                re.search(r"\b(native|born|employed)\b", clean, re.IGNORECASE)
                and re.search(r"\bor\b", clean, re.IGNORECASE)
            )
            matches.append((years, exclusive, has_alt))

    if not matches:
        return None

    unique_reqs = {(y, ex) for y, ex, _ in matches}
    if len(unique_reqs) > 1:
        ambiguous = True

    years, exclusive, has_alt = matches[0]
    return {
        "min_years": years,
        "exclusive": exclusive,
        "has_native_alternative": has_alt,
        "ambiguous": ambiguous,
    }


class AcademicCriteriaRule(EligibilityRule):
    """Evaluates academic percentage and scaled CGPA requirements conservatively."""

    @property
    def name(self) -> str:
        return "Academic Criteria"

    def evaluate(self, user: UserProfile, scheme: Scheme) -> RuleEvaluation:
        spec = extract_academic_criteria(scheme)
        if spec is None:
            return RuleEvaluation(self.name, "passed", "No explicit academic score requirement")

        if spec["ambiguous"]:
            return RuleEvaluation(
                self.name,
                "unknown",
                "Academic score requirement is multi-stage, category-relaxed, negated, or unscaled; confirm manually",
                missing_answer=True,
            )

        pct_req = spec["pct"]
        cgpa_req = spec["cgpa"]
        cgpa_scale = spec["cgpa_scale"]

        pct_status: str | None = None
        if pct_req is not None:
            if user.academic_percentage is None:
                pct_status = "unknown"
            else:
                ok = (
                    user.academic_percentage > pct_req if spec["pct_exclusive"] else user.academic_percentage >= pct_req
                )
                pct_status = "passed" if ok else "failed"

        cgpa_status: str | None = None
        if cgpa_req is not None and cgpa_scale is not None:
            if user.cgpa is None or user.cgpa_scale is None or abs(user.cgpa_scale - cgpa_scale) > 1e-6:
                cgpa_status = "unknown"
            else:
                ok = user.cgpa > cgpa_req if spec["cgpa_exclusive"] else user.cgpa >= cgpa_req
                cgpa_status = "passed" if ok else "failed"

        statuses = [s for s in (pct_status, cgpa_status) if s is not None]
        if not statuses:
            return RuleEvaluation(
                self.name,
                "unknown",
                "Academic score requirement could not be evaluated; confirm manually",
                missing_answer=True,
            )

        if spec["combine_op"] == "or":
            if "passed" in statuses:
                return RuleEvaluation(self.name, "passed", "Meets qualifying academic score requirement")
            if "unknown" in statuses:
                return RuleEvaluation(
                    self.name,
                    "unknown",
                    "Scheme specifies academic score criteria; applicant marks/CGPA (with scale) needed",
                    missing_answer=True,
                )
            return RuleEvaluation(self.name, "failed", "Academic score is below the scheme's minimum requirement")

        if "failed" in statuses:
            return RuleEvaluation(self.name, "failed", "Academic score is below the scheme's minimum requirement")
        if "unknown" in statuses:
            return RuleEvaluation(
                self.name,
                "unknown",
                "Scheme specifies academic score criteria; applicant marks/CGPA (with scale) needed",
                missing_answer=True,
            )
        return RuleEvaluation(self.name, "passed", "Meets qualifying academic score requirement")


class LandholdingRule(EligibilityRule):
    """Evaluates landholding bounds using explicit acres/hectares conversion."""

    @property
    def name(self) -> str:
        return "Landholding"

    def evaluate(self, user: UserProfile, scheme: Scheme) -> RuleEvaluation:
        spec = extract_landholding_criteria(scheme)
        if spec is None:
            return RuleEvaluation(self.name, "passed", "No explicit landholding requirement")

        if spec["ambiguous"]:
            return RuleEvaluation(
                self.name,
                "unknown",
                "Landholding criteria contain conflicting bounds; confirm on official portal",
                missing_answer=True,
            )

        if user.land_size is None or user.land_unit not in ("acres", "hectares"):
            return RuleEvaluation(
                self.name,
                "unknown",
                "Scheme specifies landholding criteria; applicant land size and unit (acres/hectares) needed",
                missing_answer=True,
            )

        user_acres = _to_acres(user.land_size, user.land_unit)
        min_a = spec["min_acres"]
        max_a = spec["max_acres"]

        if min_a is not None:
            ok_min = user_acres > min_a if spec["min_exclusive"] else user_acres >= min_a - 1e-6
            if not ok_min:
                return RuleEvaluation(
                    self.name,
                    "failed",
                    f"Landholding ({user.land_size} {user.land_unit}) is below minimum {min_a:.2f} acres",
                )
        if max_a is not None:
            ok_max = user_acres < max_a if spec["max_exclusive"] else user_acres <= max_a + 1e-6
            if not ok_max:
                return RuleEvaluation(
                    self.name,
                    "failed",
                    f"Landholding ({user.land_size} {user.land_unit}) exceeds maximum {max_a:.2f} acres",
                )

        return RuleEvaluation(
            self.name,
            "passed",
            f"Landholding ({user.land_size} {user.land_unit}) meets scheme bounds",
        )


class ResidencyDurationRule(EligibilityRule):
    """Evaluates mandatory state/UT residency duration requirements."""

    @property
    def name(self) -> str:
        return "Residency Duration"

    def evaluate(self, user: UserProfile, scheme: Scheme) -> RuleEvaluation:
        spec = extract_residency_duration_criteria(scheme)
        if spec is None:
            return RuleEvaluation(self.name, "passed", "No explicit residency duration requirement")

        if spec["ambiguous"]:
            return RuleEvaluation(
                self.name,
                "unknown",
                "Residency duration involves family-member or multiple distinct residency rules; confirm manually",
                missing_answer=True,
            )

        min_years = spec["min_years"]
        if user.residency_years is None:
            return RuleEvaluation(
                self.name,
                "unknown",
                f"Scheme specifies {min_years}-year residency criteria; applicant residency duration needed",
                missing_answer=True,
            )

        ok = user.residency_years > min_years if spec["exclusive"] else user.residency_years >= min_years
        if ok:
            return RuleEvaluation(
                self.name,
                "passed",
                f"Residency duration ({user.residency_years:g} years) meets {min_years}-year requirement",
            )

        if spec["has_native_alternative"]:
            return RuleEvaluation(
                self.name,
                "unknown",
                f"Residency under {min_years} years, but native status may satisfy alternative condition",
                missing_answer=True,
            )

        return RuleEvaluation(
            self.name,
            "failed",
            f"Residency duration ({user.residency_years:g} years) is below required {min_years} years",
        )


# Curated map of scheme IDs with verified mandatory preconditions not represented in UserProfile.
# Each entry maps a catalog scheme ID to a specific confirmation reason appended to unknown_reasons
# so the scheme is classified Possible rather than Likely eligible without disqualifying.
UNMODELED_SCHEME_PREREQUISITES: dict[str, str] = {
    "dmrnicmasii": "Requires confirmation of inter-caste marriage / newly married couple status (not collected in this form)",
    "gnc": "Requires confirmation of artisan occupation status (not collected in this form)",
}


class UnmodeledPreconditionRule(EligibilityRule):
    """Flags verified mandatory preconditions (e.g., marriage/occupation) unrepresented in UserProfile."""

    @property
    def name(self) -> str:
        return "Unmodeled Preconditions"

    def evaluate(self, user: UserProfile, scheme: Scheme) -> RuleEvaluation:
        reason = UNMODELED_SCHEME_PREREQUISITES.get(scheme.id)
        if reason:
            return RuleEvaluation(
                rule_name=self.name,
                status="unknown",
                message=reason,
                missing_answer=True,
            )
        return RuleEvaluation(
            rule_name=self.name,
            status="passed",
            message="No unmodeled mandatory preconditions flagged",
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
            DisabilityRule(),
            BplRule(),
            MinorityRule(),
            WidowRule(),
            SeniorCitizenRule(),
            FarmerRule(),
            ResidenceRule(),
            TamilNaduCommunityRule(),
            EducationLevelRule(),
            AcademicCriteriaRule(),
            LandholdingRule(),
            ResidencyDurationRule(),
            UnmodeledPreconditionRule(),
        ]

    @staticmethod
    def _is_concrete_match(rule: EligibilityRule, scheme: Scheme, user: UserProfile) -> bool:
        """Determine if a passed rule counts as concrete evidence."""
        if isinstance(rule, (StatusRule, UnmodeledPreconditionRule)):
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
            is_central = bool(scheme.level_or_state and scheme.level_or_state.lower() == "central") or (
                scheme.level == "central"
            )
            return bool(states and "ALL" not in states and not is_central)

        if isinstance(rule, GenderRule):
            g = (scheme.gender or "all").strip().lower()
            return g not in ("all", "")

        if isinstance(rule, StudentRule):
            return scheme.student_required is True

        if isinstance(rule, TamilNaduCommunityRule):
            return bool(
                user.community
                and extract_mentioned_tn_communities(
                    f"{scheme.name} {scheme.description or ''} {scheme.eligibility_text or ''}"
                )
            )

        if isinstance(rule, EducationLevelRule):
            return bool(extract_scheme_education_levels(scheme))

        if isinstance(rule, AcademicCriteriaRule):
            return extract_academic_criteria(scheme) is not None

        if isinstance(rule, LandholdingRule):
            return extract_landholding_criteria(scheme) is not None

        if isinstance(rule, ResidencyDurationRule):
            return extract_residency_duration_criteria(scheme) is not None

        return isinstance(
            rule,
            (
                DisabilityRule,
                BplRule,
                MinorityRule,
                WidowRule,
                SeniorCitizenRule,
                FarmerRule,
                ResidenceRule,
            ),
        )

    @staticmethod
    def _evidence_key(rule: EligibilityRule, user: UserProfile) -> str:
        """Group overlapping checks by the applicant fact supporting the match."""
        if isinstance(rule, (AgeRule, SeniorCitizenRule)):
            return "age"
        if isinstance(rule, (CategoryRule, TamilNaduCommunityRule)):
            return "category"
        if isinstance(rule, MinorityRule) and user.category and user.category.upper() == "MINORITY":
            return "category"
        # These school levels can be populated automatically from age.
        if isinstance(rule, EducationLevelRule) and user.age is not None:
            if user.age <= 15 and user.education_level == "School (up to 10th)":
                return "age"
            if 16 <= user.age <= 17 and user.education_level == "Higher secondary (11th-12th)":
                return "age"
        fields = {
            StudentRule: "student",
            DisabilityRule: "disability",
            BplRule: "bpl",
            WidowRule: "widow",
            FarmerRule: "farmer",
            MinorityRule: "minority",
            AcademicCriteriaRule: "academic",
            LandholdingRule: "landholding",
            ResidencyDurationRule: "residency_duration",
        }
        return fields.get(type(rule), rule.name)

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
        is_central = bool(scheme.level_or_state and scheme.level_or_state.lower() == "central") or (
            scheme.level == "central"
        )
        if states and "ALL" not in states and not is_central and (not user.state or not user.state.strip()):
            return True

        # Gender quota restriction
        g = (scheme.gender or "all").strip().lower()
        return bool(g not in ("all", "") and (not user.gender or not user.gender.strip()))

    def evaluate(self, user: UserProfile, scheme: Scheme) -> EligibilityResult:
        """Evaluate all registered rules for a given user and scheme.

        Categorizes citizenship fit into:
        - 'Likely eligible': Meets at least 2 concrete constraints, every known rule passes,
          and no restricted criteria were left blank.
        - 'Possible': No disqualification, but concrete evidence is insufficient or criteria are unstated.
        - 'Not eligible': Disqualified by one or more hard constraints.
        """
        matched_reasons: list[str] = []
        failed_reasons: list[str] = []
        unknown_reasons: list[str] = []
        actionable_unknown_reasons: list[str] = []
        informational_unknown_reasons: list[str] = []
        evidence: set[str] = set()
        missing_answer = False

        groups = parse_qualification_paths(scheme.eligibility_text)
        alternative_fields = set()
        for paths in groups:
            for path in paths:
                for atom in path:
                    field = QUALIFICATION_FIELDS.get(atom)
                    if field:
                        alternative_fields.add(field)
                    # Relationship-qualified widow paths require further information.
                    if "widow" in atom:
                        alternative_fields.add("widow")
            status, facts = evaluate_qualification_paths(paths, user)
            description = " or ".join(" and ".join(path) for path in paths)
            if status == "passed":
                matched_reasons.append(f"Qualification path satisfied: {description}")
                evidence.update(facts)
            elif status == "failed":
                failed_reasons.append(f"No qualification path satisfied: {description}")
            else:
                reason_text = f"Qualification path needs confirmation: {description}"
                if reason_text not in unknown_reasons:
                    unknown_reasons.append(reason_text)
                if reason_text not in actionable_unknown_reasons:
                    actionable_unknown_reasons.append(reason_text)
                missing_answer = True

        field_rules = {
            WidowRule: "widow",
            FarmerRule: "farmer",
            StudentRule: "student",
            DisabilityRule: "disability",
            BplRule: "bpl",
            MinorityRule: "minority",
        }
        mandatory = {
            "student": scheme.student_required is True,
            "disability": scheme.disability_required,
            "bpl": scheme.bpl_required,
            "minority": "MINORITY" in [c.upper() for c in scheme.categories],
        }
        for rule in self.rules:
            field = field_rules.get(type(rule))
            remaining_text = re.sub(
                r"\bmust be\s+[^.!\n]+",
                lambda match: "" if re.search(r"\bor\b", match[0], re.IGNORECASE) else match[0],
                scheme.eligibility_text or "",
                flags=re.IGNORECASE,
            )
            separately_required = field and any(
                QUALIFICATION_FIELDS[atom] == field
                and re.search(
                    rf"\b(?:must|requires?|required)\b[^.!\n]*\b{re.escape(atom)}\b", remaining_text, re.IGNORECASE
                )
                for atom in QUALIFICATION_FIELDS
            )
            if field in alternative_fields and not mandatory.get(field, False) and not separately_required:
                continue
            res = rule.evaluate(user, scheme)
            if (
                isinstance(rule, (AgeRule, SeniorCitizenRule))
                and res.failed
                and user.age is not None
                and scheme.min_age is not None
                and user.age < scheme.min_age
                and re.search(
                    r"\bretirees?\b.*?\b(?:age bracket|above)\b", scheme.eligibility_text or "", re.IGNORECASE
                )
            ):
                res = RuleEvaluation(
                    rule.name,
                    "unknown",
                    "Retirement alternative requires confirmation of age and retirement conditions",
                    missing_answer=True,
                )
            if res.status == "passed":
                # Only concrete matches are recorded under matched_reasons
                if self._is_concrete_match(rule, scheme, user):
                    matched_reasons.append(res.message)
                    evidence.add(self._evidence_key(rule, user))
            elif res.status == "failed":
                failed_reasons.append(res.message)
            else:
                if res.message not in unknown_reasons:
                    unknown_reasons.append(res.message)
                if res.missing_answer or res.actionable:
                    if res.message not in actionable_unknown_reasons:
                        actionable_unknown_reasons.append(res.message)
                elif res.message not in informational_unknown_reasons:
                    informational_unknown_reasons.append(res.message)
                missing_answer = missing_answer or res.missing_answer

        # Remove any overlap so a reason never appears in both actionable and informational lists
        informational_unknown_reasons = [
            u for u in informational_unknown_reasons if u not in actionable_unknown_reasons
        ]

        # Check if the user left a field blank that the scheme restricts
        blank_restriction = self._has_blank_restriction(user, scheme)

        force_possible = (
            any("Mentions communities:" in u for u in unknown_reasons)
            or any("Income limit applies to BC students only" in u for u in unknown_reasons)
            or any("Mentions levels:" in u for u in unknown_reasons)
        )

        if failed_reasons:
            status = "Not eligible"
            is_eligible = False
        elif (
            len(evidence) >= 2
            and not missing_answer
            and not blank_restriction
            and not force_possible
            and scheme.for_individuals is not False
            and not scheme.needs_review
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
            actionable_unknown_reasons=actionable_unknown_reasons,
            informational_unknown_reasons=informational_unknown_reasons,
            score=0.0,
            concrete_matches=len(evidence),
        )


# Singleton default rule engine instance
default_rule_engine = RuleEngine()
_cached_snapshot_month: str | None = None


def compute_snapshot_month(schemes: Sequence[Scheme]) -> str | None:
    """Compute 'Month YYYY' from the most common non-null scraped_at timestamp."""
    month_counts: Counter[tuple[int, int]] = Counter()
    for scheme in schemes:
        raw = scheme.scraped_at
        if not raw or not isinstance(raw, str):
            continue
        raw_str = raw.strip()
        if not raw_str:
            continue
        try:
            dt = datetime.datetime.fromisoformat(raw_str)
            month_counts[(dt.year, dt.month)] += 1
        except ValueError:
            m = re.match(r"^(\d{4})-(\d{2})", raw_str)
            if m:
                year, month = int(m.group(1)), int(m.group(2))
                if 1 <= month <= 12:
                    month_counts[(year, month)] += 1
    if not month_counts:
        return None
    top_year, top_month = month_counts.most_common(1)[0][0]
    return datetime.date(top_year, top_month, 1).strftime("%B %Y")


def get_snapshot_month() -> str | None:
    """Return the cached catalog snapshot month, loading the default catalog if needed."""
    if _cached_snapshot_month is None:
        try:
            load_schemes()
        except Exception:
            return None
    return _cached_snapshot_month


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

    global _cached_snapshot_month
    snapshot = compute_snapshot_month(validated_schemes)
    if data_path is None:
        _cached_snapshot_month = snapshot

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
        if not is_scheme_for_user_state(scheme, user.state):
            continue
        result = evaluate_scheme(user, scheme)
        if result.status == "Likely eligible":
            likely_eligible.append(result)
        elif result.status == "Possible":
            possible.append(result)
        else:
            not_eligible.append(result)

    return likely_eligible, possible, not_eligible
