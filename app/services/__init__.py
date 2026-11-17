"""Services package exposing parser, eligibility, and scoring interfaces."""

from app.services.eligibility import evaluate_all, evaluate_scheme, load_schemes
from app.services.parser import parse_user_input
from app.services.scoring import SchemeScorer, default_scorer

__all__ = [
    "evaluate_all",
    "evaluate_scheme",
    "load_schemes",
    "parse_user_input",
    "SchemeScorer",
    "default_scorer",
]

