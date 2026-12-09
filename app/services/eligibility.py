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


def extract_scheme_education_levels(scheme: Scheme) -> set[str]:
    """Extract required or mentioned education levels from scheme metadata.

    Searches name + description + eligibility_text using word-boundary, case-insensitive keywords:
    - school / pre-matric / 9th / 10th / 11th / 12th
    - ITI / diploma
    - undergraduate / UG / B.Tech / B.E. / degree
    - postgraduate / PG / Master / M.Phil / PhD
    """
    text = f"{scheme.name} {scheme.description or ''} {scheme.eligibility_text or ''}"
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

        if user.education_level is not None:
            if user.education_level in named_levels:
                return RuleEvaluation(
                    rule_name=self.name,
                    status="passed",
                    message=f"Education level matches scheme criteria ({user.education_level})",
                )

            if is_explicitly_restricted_by_name_or_beneficiary(scheme, user.education_level):
                sorted_levels = ", ".join(sorted(named_levels))
                return RuleEvaluation(
                    rule_name=self.name,
                    status="failed",
                    message=f"Scheme is restricted to {sorted_levels}; current level is {user.education_level}",
                )

            sorted_levels = ", ".join(sorted(named_levels))
            return RuleEvaluation(
                rule_name=self.name,
                status="unknown",
                message=f"Mentions levels: {sorted_levels}",
            )

        if is_explicitly_restricted_by_name_or_beneficiary(scheme, None):
            sorted_levels = ", ".join(sorted(named_levels))
            return RuleEvaluation(
                rule_name=self.name,
                status="unknown",
                message=f"Mentions levels: {sorted_levels}",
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
        ]

    @staticmethod
    def _is_concrete_match(rule: EligibilityRule, scheme: Scheme, user: UserProfile) -> bool:
        """Determine if a passed rule counts as concrete evidence."""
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
                unknown_reasons.append(f"Qualification path needs confirmation: {description}")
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
                unknown_reasons.append(res.message)
                missing_answer = missing_answer or res.missing_answer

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
