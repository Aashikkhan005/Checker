"""Services package exposing parser, eligibility rule engine, and scoring interfaces."""

from app.services.eligibility import (
    AgeRule,
    CategoryRule,
    EligibilityRule,
    GenderRule,
    IncomeRule,
    RuleEngine,
    RuleEvaluation,
    StateRule,
    StudentRule,
    default_rule_engine,
    evaluate_all,
    evaluate_scheme,
    load_schemes,
)
from app.services.parser import parse_user_input
from app.services.scoring import SchemeScorer, default_scorer

__all__ = [
    "AgeRule",
    "CategoryRule",
    "EligibilityRule",
    "GenderRule",
    "IncomeRule",
    "RuleEngine",
    "RuleEvaluation",
    "StateRule",
    "StudentRule",
    "default_rule_engine",
    "evaluate_all",
    "evaluate_scheme",
    "load_schemes",
    "parse_user_input",
    "SchemeScorer",
    "default_scorer",
]
