"""HTTP routing and request handling layer.

Coordinates HTTP requests with domain services, keeping business logic
strictly decoupled from the presentation tier.
"""

from __future__ import annotations

from typing import Any

from flask import Blueprint, jsonify, render_template, request

from app.services.eligibility import evaluate_all, load_schemes
from app.services.parser import parse_user_input
from app.services.scoring import default_scorer

main_bp = Blueprint("main", __name__)


@main_bp.route("/health", methods=["GET"])
def health_check() -> Any:
    """Service health and liveness probe.

    Returns:
        JSON status response with HTTP 200.
    """
    return jsonify({"status": "healthy", "service": "scheme_finder"}), 200


@main_bp.route("/", methods=["GET", "POST"])
def index() -> str:
    """Render the search interface and process scheme evaluation requests.

    Returns:
        Rendered HTML template.
    """
    eligible_view: list[dict[str, Any]] = []
    not_eligible_view: list[dict[str, Any]] = []
    user_query: str = ""
    parsed_profile: dict[str, Any] | None = None
    missing_fields: list[str] = []

    if request.method == "POST":
        user_query = request.form.get("details", "").strip()

        if user_query:
            # 1. Parse freeform text into typed UserProfile + undetected fields
            user, missing_fields = parse_user_input(user_query)
            parsed_profile = {
                "age": user.age,
                "income": user.income,
                "student": user.student,
                "category": user.category,
                "gender": user.gender,
                "state": user.state,
            }

            # 2. Load and validate schemes via Pydantic
            schemes = load_schemes()

            # 3. Evaluate deterministic data-driven eligibility rules
            eligible_res, not_eligible_res = evaluate_all(user, schemes)

            # 4. Compute ML / relevance ranking for eligible schemes
            scored_eligible = default_scorer.score_results(user, eligible_res)

            # 5. Format view-models for the presentation template
            eligible_view = [
                {
                    "name": r.scheme.name,
                    "type": r.scheme.scheme_type,
                    "description": r.scheme.description,
                    "official_url": r.scheme.official_url,
                    "documents": ", ".join(r.scheme.documents),
                    "score": r.score,
                    "matched_reasons": r.matched_reasons,
                }
                for r in scored_eligible
            ]

            not_eligible_view = [
                {
                    "name": r.scheme.name,
                    "type": r.scheme.scheme_type,
                    "description": r.scheme.description,
                    "official_url": r.scheme.official_url,
                    "reasons": r.failed_reasons,
                    "failed_reasons": r.failed_reasons,
                    "matched_reasons": r.matched_reasons,
                }
                for r in not_eligible_res
            ]

    return render_template(
        "index.html",
        eligible=eligible_view,
        not_eligible=not_eligible_view,
        user_query=user_query,
        parsed_profile=parsed_profile,
        missing_fields=missing_fields,
    )
