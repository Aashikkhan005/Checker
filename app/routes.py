"""HTTP routing and request handling layer.

Coordinates HTTP requests with domain services, supporting both natural language
freeform queries and structured field-based citizen profiles.
"""

from __future__ import annotations

from typing import Any

from flask import Blueprint, jsonify, render_template, request

from app.models import UserProfile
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
    has_searched: bool = False
    active_tab: str = "nlp"

    # Pre-populate structured fields for form persistence
    form_data: dict[str, Any] = {
        "age": "",
        "income": "",
        "category": "GENERAL",
        "student": "true",
        "gender": "ALL",
        "state": "ALL",
    }

    if request.method == "POST":
        has_searched = True
        active_tab = request.form.get("form_type", "nlp")

        if active_tab == "structured":
            # Extract structured form fields
            age_raw = request.form.get("age", "").strip()
            income_raw = request.form.get("income", "").strip()
            cat_raw = request.form.get("category", "").strip().upper()
            student_raw = request.form.get("student", "").strip().lower()
            gender_raw = request.form.get("gender", "ALL").strip().upper()
            state_raw = request.form.get("state", "ALL").strip().title()

            form_data = {
                "age": age_raw,
                "income": income_raw,
                "category": cat_raw or "GENERAL",
                "student": student_raw,
                "gender": gender_raw,
                "state": state_raw,
            }

            age = int(age_raw) if age_raw.isdigit() else None
            income = int(income_raw.replace(",", "")) if income_raw.replace(",", "").isdigit() else None
            student = True if student_raw in ("true", "yes", "1") else (False if student_raw in ("false", "no", "0") else None)
            category = cat_raw if cat_raw and cat_raw != "ANY" else None
            gender = gender_raw if gender_raw and gender_raw != "ALL" else None
            state = state_raw if state_raw and state_raw != "All" else None

            user = UserProfile(
                age=age,
                income=income,
                student=student,
                category=category or "GENERAL",
                gender=gender,
                state=state,
                raw_text=f"Structured: Age={age}, Income={income}, Category={category}, Student={student}",
            )

            if age is None:
                missing_fields.append("age")
            if income is None:
                missing_fields.append("annual income")
            if student is None:
                missing_fields.append("student status")
            if category is None:
                missing_fields.append("category")

        else:
            # Process free-text NLP input
            user_query = request.form.get("details", "").strip()
            user, missing_fields = parse_user_input(user_query)

        # Profile view model for UI badges
        parsed_profile = {
            "age": user.age,
            "income": user.income,
            "student": user.student,
            "category": user.category,
            "gender": user.gender,
            "state": user.state,
        }

        # Load and evaluate schemes
        schemes = load_schemes()
        eligible_res, not_eligible_res = evaluate_all(user, schemes)
        scored_eligible = default_scorer.score_results(user, eligible_res)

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
                "documents": ", ".join(r.scheme.documents),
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
        has_searched=has_searched,
        active_tab=active_tab,
        form_data=form_data,
    )
