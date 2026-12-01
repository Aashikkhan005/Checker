"""HTTP routing and request handling layer.

Coordinates HTTP requests with domain services, providing both server-rendered
HTML views with CSRF security and a public REST JSON API endpoint with Pydantic validation.
"""

from __future__ import annotations

import datetime
import json
import logging
from typing import Any

from flask import Blueprint, abort, jsonify, render_template, request, send_from_directory
from pydantic import ValidationError

from app import csrf, limiter
from app.config import config
from app.models import (
    EDUCATION_LEVELS,
    TN_COMMUNITIES,
    TN_COMMUNITY_TO_CENTRAL,
    EligibilityResult,
    UserProfile,
    normalize_tn_community,
    validate_age_education_level,
)
from app.schemas import (
    IneligibleSchemeItem,
    RecommendationRequest,
    RecommendationResponse,
    SchemeResultItem,
)
from app.services.eligibility import (
    ALL_STATES,
    check_required_fields,
    compute_snapshot_month,
    evaluate_all,
    has_minimum_profile,
    load_schemes,
    validate_community_category,
)
from app.services.parser import parse_user_input
from app.services.sanitizer import sanitize_url
from app.services.scoring import compute_relevance_label, default_scorer

logger = logging.getLogger("scheme_finder.routes")
main_bp = Blueprint("main", __name__)


def paginate_items(items: list[Any], page: int, per_page: int = 20) -> tuple[list[Any], dict[str, Any]]:
    """Paginate a sequence of items with bounds clamping.

    Args:
        items: List of items to slice.
        page: Requested 1-based page number.
        per_page: Number of items per page (default 20).

    Returns:
        Tuple of (current_page_items, pagination_metadata_dict).
    """
    total = len(items)
    total_pages = max(1, (total + per_page - 1) // per_page)
    clamped_page = max(1, min(page, total_pages)) if total > 0 else 1
    start = (clamped_page - 1) * per_page
    end = min(start + per_page, total)
    sliced = items[start:end]
    pagination_meta = {
        "page": clamped_page,
        "total_pages": total_pages,
        "total_items": total,
        "start_item": start + 1 if total > 0 else 0,
        "end_item": end,
        "has_prev": clamped_page > 1,
        "has_next": clamped_page < total_pages,
        "prev_page": clamped_page - 1,
        "next_page": clamped_page + 1,
    }
    return sliced, pagination_meta


def empty_pagination() -> dict[str, Any]:
    """Return default empty pagination structure."""
    return {
        "page": 1,
        "total_pages": 1,
        "total_items": 0,
        "start_item": 0,
        "end_item": 0,
        "has_prev": False,
        "has_next": False,
        "prev_page": 1,
        "next_page": 1,
    }


# ---------------------------------------------------------------------------
# Health Probe
# ---------------------------------------------------------------------------


@main_bp.route("/health", methods=["GET"])
def health_check() -> Any:
    """Service health and liveness probe.

    Returns:
        JSON status response with HTTP 200 containing model and catalog diagnostics.
    """
    try:
        schemes = load_schemes()
        schemes_count = len(schemes)
        snapshot_month = compute_snapshot_month(schemes)
    except Exception:
        schemes_count = 0
        snapshot_month = None

    return jsonify(
        {
            "status": "healthy",
            "service": "scheme_finder",
            "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "model_loaded": default_scorer.model is not None,
            "model_version": default_scorer.metadata.get("version", "1.0.0"),
            "schemes_catalog_count": schemes_count,
            "snapshot_month": snapshot_month,
        }
    ), 200


# ---------------------------------------------------------------------------
# Server-Side HTML Rendering (Web Interface)
# ---------------------------------------------------------------------------


@main_bp.route("/", methods=["GET", "POST"])
@limiter.limit(config.RATE_LIMIT_FORM, methods=["POST"])
def index() -> str:
    """Render the search interface and process scheme evaluation requests.

    The primary input is the structured full form. All 5 core demographic fields
    (age, income, category, gender, and state) are strictly required. Search is blocked
    with a clear message until all 5 are filled. Free-text description pre-fills the form.
    """
    eligible_view: list[dict[str, Any]] = []
    likely_view: list[dict[str, Any]] = []
    possible_view: list[dict[str, Any]] = []
    user_query: str = ""
    parsed_profile: dict[str, Any] | None = None
    missing_fields: list[str] = []
    has_searched: bool = False
    active_tab: str = "structured"

    # Pre-populate structured fields with defaults (all 8 Yes/No default to "no")
    form_data: dict[str, Any] = {
        "age": "",
        "income": "",
        "category": "",
        "community": "",
        "gender": "",
        "state": "",
        "student": "no",
        "education_level": "",
        "disability": "no",
        "bpl": "no",
        "minority": "no",
        "widow": "no",
        "senior_citizen": "no",
        "farmer": "no",
        "rural": "no",
    }

    likely_pagination = empty_pagination()
    possible_pagination = empty_pagination()
    query_params: dict[str, Any] = {}

    def parse_page_param(name: str) -> int:
        val = request.args.get(name, "1")
        try:
            return max(1, int(val))
        except (ValueError, TypeError):
            return 1

    page_likely = parse_page_param("page_likely")
    page_possible = parse_page_param("page_possible")

    is_search_request = request.method == "POST" or any(
        k in request.args
        for k in (
            "age",
            "income",
            "category",
            "community",
            "gender",
            "state",
            "student",
            "education_level",
            "details",
            "page_likely",
            "page_possible",
            "page_ineligible",
        )
    )

    if is_search_request:
        has_searched = True
        data_src = request.form if request.method == "POST" else request.args
        form_type = data_src.get("form_type", "structured")

        if form_type in ("nlp", "prefill"):
            active_tab = "nlp"
            user_query = data_src.get("details", "").strip()
            if len(user_query) > config.MAX_QUERY_LENGTH:
                logger.warning("Query length %d exceeds max %d", len(user_query), config.MAX_QUERY_LENGTH)
                abort(400, description=f"Query length exceeds maximum limit of {config.MAX_QUERY_LENGTH} characters.")

            user, _ = parse_user_input(user_query)
            if user.community and user.category:
                is_valid, err_msg = validate_community_category(user.community, user.category, user.state)
                if not is_valid:
                    return render_template(
                        "index.html",
                        likely_eligible=[],
                        possible=[],
                        eligible=[],
                        not_eligible=[],
                        likely_pagination=empty_pagination(),
                        possible_pagination=empty_pagination(),
                        not_eligible_pagination=empty_pagination(),
                        query_params={},
                        user_query=user_query,
                        parsed_profile=None,
                        missing_fields=[],
                        has_searched=has_searched,
                        active_tab="nlp",
                        form_data=form_data,
                        gate_message=err_msg,
                        all_states=ALL_STATES,
                        tn_communities=TN_COMMUNITIES,
                        education_levels=EDUCATION_LEVELS,
                    )
            is_valid_edu, edu_err_msg = validate_age_education_level(user.age, user.education_level)
            if not is_valid_edu:
                return render_template(
                    "index.html",
                    likely_eligible=[],
                    possible=[],
                    eligible=[],
                    not_eligible=[],
                    likely_pagination=empty_pagination(),
                    possible_pagination=empty_pagination(),
                    not_eligible_pagination=empty_pagination(),
                    query_params={},
                    user_query=user_query,
                    parsed_profile=None,
                    missing_fields=[],
                    has_searched=has_searched,
                    active_tab="nlp",
                    form_data=form_data,
                    gate_message=edu_err_msg,
                    all_states=ALL_STATES,
                    tn_communities=TN_COMMUNITIES,
                    education_levels=EDUCATION_LEVELS,
                )
            if user.age is not None:
                form_data["age"] = str(user.age)
            if user.income is not None:
                form_data["income"] = str(user.income)
            if user.category:
                form_data["category"] = user.category
            if user.community:
                form_data["community"] = user.community
            if user.gender:
                form_data["gender"] = user.gender
            if user.state:
                form_data["state"] = user.state
            if user.student is True:
                form_data["student"] = "yes"
            elif user.student is False:
                form_data["student"] = "no"
            if user.education_level:
                form_data["education_level"] = user.education_level

            # Check if all required fields are present
            is_complete, missing = check_required_fields(user)
            if not is_complete:
                gate_message = (
                    "Form pre-filled from your description. Search is blocked until all required fields "
                    f"are filled. Please complete: {', '.join(missing)}."
                )
                return render_template(
                    "index.html",
                    likely_eligible=[],
                    possible=[],
                    eligible=[],
                    not_eligible=[],
                    likely_pagination=empty_pagination(),
                    possible_pagination=empty_pagination(),
                    not_eligible_pagination=empty_pagination(),
                    query_params={},
                    user_query=user_query,
                    parsed_profile=None,
                    missing_fields=missing,
                    has_searched=has_searched,
                    active_tab="structured",
                    form_data=form_data,
                    gate_message=gate_message,
                    all_states=ALL_STATES,
                    tn_communities=TN_COMMUNITIES,
                    education_levels=EDUCATION_LEVELS,
                )

        else:
            active_tab = "structured"
            age_raw = data_src.get("age", "").strip()
            income_raw = data_src.get("income", "").strip()
            cat_raw = data_src.get("category", "").strip().upper()
            community_raw = data_src.get("community", "").strip()
            gender_raw = data_src.get("gender", "").strip().upper()
            state_raw = data_src.get("state", "").strip().title()

            student_raw = data_src.get("student", "no").strip().lower()
            education_level_raw = data_src.get("education_level", "").strip()
            disability_raw = data_src.get("disability", "no").strip().lower()
            bpl_raw = data_src.get("bpl", "no").strip().lower()
            minority_raw = data_src.get("minority", "no").strip().lower()
            widow_raw = data_src.get("widow", "no").strip().lower()
            senior_citizen_raw = data_src.get("senior_citizen", "no").strip().lower()
            farmer_raw = data_src.get("farmer", "no").strip().lower()
            rural_raw = data_src.get("rural", "no").strip().lower()

            if len(cat_raw) > 50 or len(state_raw) > 100 or len(community_raw) > 50 or len(education_level_raw) > 50:
                logger.warning("Structured input exceeded maximum length bounds")
                abort(400, description="Input string length exceeds permitted limits.")

            form_data = {
                "age": age_raw,
                "income": income_raw,
                "category": cat_raw,
                "community": community_raw,
                "gender": gender_raw,
                "state": state_raw,
                "student": "yes" if student_raw in ("yes", "true", "1") else "no",
                "education_level": education_level_raw,
                "disability": "yes" if disability_raw in ("yes", "true", "1") else "no",
                "bpl": "yes" if bpl_raw in ("yes", "true", "1") else "no",
                "minority": "yes" if minority_raw in ("yes", "true", "1") else "no",
                "widow": "yes" if widow_raw in ("yes", "true", "1") else "no",
                "senior_citizen": "yes" if senior_citizen_raw in ("yes", "true", "1") else "no",
                "farmer": "yes" if farmer_raw in ("yes", "true", "1") else "no",
                "rural": "yes" if rural_raw in ("yes", "true", "1", "rural") else "no",
            }

            age = int(age_raw) if (age_raw.isdigit() and 0 <= int(age_raw) <= 120) else None
            clean_income = income_raw.replace(",", "")
            income = int(clean_income) if (clean_income.isdigit() and 0 <= int(clean_income) <= 100_000_000) else None
            community = community_raw if community_raw else None
            state = state_raw if state_raw and state_raw not in ("All", "") else None
            is_tn = bool(state and state.strip().title() == "Tamil Nadu")

            # Validate contradictory selection between community and category
            if community and cat_raw:
                is_valid, err_msg = validate_community_category(community, cat_raw, state)
                if not is_valid:
                    return render_template(
                        "index.html",
                        likely_eligible=[],
                        possible=[],
                        eligible=[],
                        not_eligible=[],
                        likely_pagination=empty_pagination(),
                        possible_pagination=empty_pagination(),
                        not_eligible_pagination=empty_pagination(),
                        query_params={},
                        user_query=user_query,
                        parsed_profile=None,
                        missing_fields=[],
                        has_searched=has_searched,
                        active_tab="structured",
                        form_data=form_data,
                        gate_message=err_msg,
                        all_states=ALL_STATES,
                        tn_communities=TN_COMMUNITIES,
                        education_levels=EDUCATION_LEVELS,
                    )

            # Sanity rule: age under 18 with Postgraduate or PhD level
            is_valid_edu, edu_err_msg = validate_age_education_level(age, education_level_raw)
            if not is_valid_edu:
                return render_template(
                    "index.html",
                    likely_eligible=[],
                    possible=[],
                    eligible=[],
                    not_eligible=[],
                    likely_pagination=empty_pagination(),
                    possible_pagination=empty_pagination(),
                    not_eligible_pagination=empty_pagination(),
                    query_params={},
                    user_query=user_query,
                    parsed_profile=None,
                    missing_fields=[],
                    has_searched=has_searched,
                    active_tab="structured",
                    form_data=form_data,
                    gate_message=edu_err_msg,
                    all_states=ALL_STATES,
                    tn_communities=TN_COMMUNITIES,
                    education_levels=EDUCATION_LEVELS,
                )

            if is_tn:
                # When state is Tamil Nadu, derive central category from Community
                if community:
                    norm_c = normalize_tn_community(community)
                    derived = TN_COMMUNITY_TO_CENTRAL.get(norm_c.upper()) if norm_c else None
                    category = derived
                    form_data["category"] = derived or ""
                else:
                    category = None
            else:
                category = cat_raw if cat_raw and cat_raw not in ("ANY", "ALL", "") else None
            gender = gender_raw if gender_raw and gender_raw not in ("ALL", "") else None

            student = student_raw in ("yes", "true", "1")
            disability = disability_raw in ("yes", "true", "1")
            bpl = bpl_raw in ("yes", "true", "1")
            minority = minority_raw in ("yes", "true", "1")
            widow = widow_raw in ("yes", "true", "1")
            senior_citizen = senior_citizen_raw in ("yes", "true", "1")
            farmer = farmer_raw in ("yes", "true", "1")
            rural = rural_raw in ("yes", "true", "1", "rural")

            user = UserProfile(
                age=age,
                income=income,
                category=category,
                community=community,
                gender=gender,
                state=state,
                student=student,
                education_level=education_level_raw if education_level_raw else None,
                disability=disability,
                bpl=bpl,
                minority=minority,
                widow=widow,
                senior_citizen=senior_citizen,
                farmer=farmer,
                rural=rural,
                raw_text=f"Structured: Age={age}, Income={income}, Category={category}, Community={community}, State={state}",
            )

        # Gate: all required fields must be filled
        is_complete, missing_fields = check_required_fields(user)
        if not is_complete:
            gate_message = (
                f"Search blocked: Please fill in all required fields before searching: {', '.join(missing_fields)}."
            )
            return render_template(
                "index.html",
                likely_eligible=[],
                possible=[],
                eligible=[],
                not_eligible=[],
                likely_pagination=empty_pagination(),
                possible_pagination=empty_pagination(),
                not_eligible_pagination=empty_pagination(),
                query_params={},
                user_query=user_query,
                parsed_profile=None,
                missing_fields=missing_fields,
                has_searched=has_searched,
                active_tab="structured",
                form_data=form_data,
                gate_message=gate_message,
                all_states=ALL_STATES,
                tn_communities=TN_COMMUNITIES,
                education_levels=EDUCATION_LEVELS,
            )

        # Profile view model for confirmation pills
        parsed_profile = {
            "age": user.age,
            "income": user.income,
            "category": user.category,
            "community": user.community,
            "gender": user.gender,
            "state": user.state,
            "student": user.student,
            "education_level": user.education_level,
            "disability": user.disability,
            "bpl": user.bpl,
            "minority": user.minority,
            "widow": user.widow,
            "senior_citizen": user.senior_citizen,
            "farmer": user.farmer,
            "rural": user.rural,
        }

        # Build query parameters dictionary to preserve in pagination links
        query_params = {
            "form_type": form_type,
            "age": form_data["age"],
            "income": form_data["income"],
            "category": form_data["category"],
            "community": form_data["community"],
            "gender": form_data["gender"],
            "state": form_data["state"],
            "student": form_data["student"],
            "education_level": form_data["education_level"],
            "disability": form_data["disability"],
            "bpl": form_data["bpl"],
            "minority": form_data["minority"],
            "widow": form_data["widow"],
            "senior_citizen": form_data["senior_citizen"],
            "farmer": form_data["farmer"],
            "rural": form_data["rural"],
        }
        if user_query:
            query_params["details"] = user_query

        # Load and evaluate schemes (filters to user's state only + nationwide)
        schemes = load_schemes()
        likely_res, possible_res, not_eligible_res = evaluate_all(user, schemes)
        scored_likely = default_scorer.score_results(user, likely_res)
        scored_possible = default_scorer.score_results(user, possible_res)

        logger.info(
            "Evaluation complete: %d likely eligible, %d possible, %d disqualified",
            len(scored_likely),
            len(scored_possible),
            len(not_eligible_res),
        )

        def to_view_item(r: EligibilityResult) -> dict[str, Any]:
            safe_official = sanitize_url(r.scheme.official_url)
            safe_apply = sanitize_url(r.scheme.apply_url)
            relevance = compute_relevance_label(r.score, r.concrete_matches)
            return {
                "id": r.scheme.id,
                "name": r.scheme.name,
                "type": r.scheme.type,
                "status": r.status,
                "description": r.scheme.description,
                "benefits": r.scheme.benefits,
                "ministry": r.scheme.ministry,
                "department": r.scheme.department,
                "level_or_state": r.scheme.level_or_state,
                "level": r.scheme.level,
                "state": r.scheme.state,
                "official_url": safe_official,
                "apply_url": safe_apply,
                "source_url": safe_apply or safe_official,
                "audit_date": r.scheme.last_verified,
                "last_verified": r.scheme.last_verified,
                "documents": r.scheme.documents,
                "documents_list": r.scheme.documents_list,
                "application_process": r.scheme.application_process,
                "application_steps": r.scheme.application_steps,
                "rules_matched": r.concrete_matches,
                "relevance": relevance,
                "score": r.score,
                "concrete_matches": r.concrete_matches,
                "matched_reasons": r.matched_reasons,
                "failed_reasons": r.failed_reasons,
                "unknown_reasons": r.unknown_reasons,
                "reasons": r.failed_reasons if not r.is_eligible else r.matched_reasons,
            }

        # Strictly isolate each outcome group to its own schemes
        likely_view = [to_view_item(r) for r in scored_likely if r.status == "Likely eligible"]
        possible_view = [to_view_item(r) for r in scored_possible if r.status == "Possible"]

        # Paginate each group to 20 results per page
        likely_items, likely_pagination = paginate_items(likely_view, page_likely, per_page=20)
        possible_items, possible_pagination = paginate_items(possible_view, page_possible, per_page=20)

        total_ineligible = len(not_eligible_res)
        eligible_view = likely_items + possible_items

    return render_template(
        "index.html",
        likely_eligible=likely_items if is_search_request else [],
        possible=possible_items if is_search_request else [],
        eligible=eligible_view if is_search_request else [],
        not_eligible=[],
        total_ineligible=total_ineligible if is_search_request else 0,
        likely_pagination=likely_pagination,
        possible_pagination=possible_pagination,
        query_params=query_params,
        user_query=user_query,
        parsed_profile=parsed_profile,
        missing_fields=missing_fields,
        has_searched=has_searched,
        active_tab=active_tab,
        form_data=form_data,
        gate_message=None,
        all_states=ALL_STATES,
        tn_communities=TN_COMMUNITIES,
        education_levels=EDUCATION_LEVELS,
    )


@main_bp.route("/favicon.ico", methods=["GET"])
def favicon() -> Any:
    """Serve static favicon.ico directly.

    Returns:
        Favicon binary file with image/vnd.microsoft.icon mimetype.
    """
    return send_from_directory(
        config.STATIC_DIR,
        "favicon.ico",
        mimetype="image/vnd.microsoft.icon",
    )


# ---------------------------------------------------------------------------
# JSON REST API (POST /api/recommend)
# ---------------------------------------------------------------------------


@main_bp.route("/api/recommend", methods=["POST"])
@csrf.exempt
@limiter.limit(config.RATE_LIMIT_API, methods=["POST"])
def api_recommend() -> Any:
    """Recommend government schemes for a citizen profile via JSON API.

    Exempted from CSRF verification for programmatic client access.
    Validates JSON request payload using Pydantic RecommendationRequest.

    Request JSON Example:
        {
            "query": "I am 22 years old student, income 2.5 lakh, OBC category"
        }
        OR
        {
            "age": 22,
            "income": 250000,
            "category": "OBC",
            "student": true,
            "gender": "FEMALE",
            "state": "Maharashtra"
        }

    Returns:
        JSON response conforming to RecommendationResponse schema (HTTP 200),
        or HTTP 400 on validation failure.
    """
    if not request.is_json:
        return jsonify({"error": "Bad Request", "message": "Content-Type must be application/json"}), 400

    raw_json = request.get_json(silent=True)
    if raw_json is None:
        return jsonify({"error": "Bad Request", "message": "Invalid JSON body provided."}), 400

    try:
        req = RecommendationRequest.model_validate(raw_json)
    except ValidationError as e:
        logger.warning("API validation error: %s", e)
        return jsonify(
            {
                "error": "Validation Error",
                "message": "Invalid request parameters.",
                "details": json.loads(e.json()),
            }
        ), 400

    # Determine whether request is NLP-driven or structured
    missing_fields: list[str] = []
    if req.query:
        user, missing_fields = parse_user_input(req.query)
        is_valid_edu, edu_err_msg = validate_age_education_level(user.age, user.education_level)
        if not is_valid_edu:
            return jsonify({"error": "Invalid Education Level", "message": edu_err_msg}), 400
        if user.community and user.category:
            is_valid, err_msg = validate_community_category(user.community, user.category, user.state)
            if not is_valid:
                return jsonify({"error": "Contradictory Selection", "message": err_msg}), 400
    else:
        is_valid_edu, edu_err_msg = validate_age_education_level(req.age, req.education_level)
        if not is_valid_edu:
            return jsonify({"error": "Invalid Education Level", "message": edu_err_msg}), 400

        # Validate contradictory community and category combination
        if req.community and req.category:
            is_valid, err_msg = validate_community_category(req.community, req.category, req.state)
            if not is_valid:
                return jsonify({"error": "Contradictory Selection", "message": err_msg}), 400

        is_tn = bool(req.state and req.state.strip().title() == "Tamil Nadu")
        cat = req.category
        if is_tn and req.community:
            norm_c = normalize_tn_community(req.community)
            if norm_c and norm_c.upper() in TN_COMMUNITY_TO_CENTRAL:
                cat = TN_COMMUNITY_TO_CENTRAL[norm_c.upper()]

        user = UserProfile(
            age=req.age,
            income=req.income,
            student=req.student,
            education_level=req.education_level,
            category=cat,
            community=req.community,
            gender=req.gender,
            state=req.state,
            disability=req.disability,
            bpl=req.bpl,
            minority=req.minority,
            widow=req.widow,
            senior_citizen=req.senior_citizen,
            farmer=req.farmer,
            rural=req.rural,
            raw_text="API structured request",
        )
        if req.age is None:
            missing_fields.append("age")
        if req.income is None:
            missing_fields.append("annual income")
        if req.student is None:
            missing_fields.append("student status")
        if req.category is None:
            missing_fields.append("category")

    # Gate: if fewer than 2 of {age, income, category, state} are known, return 422
    gate_passed, gate_missing = has_minimum_profile(user)
    if not gate_passed:
        all_missing = sorted(set(missing_fields + gate_missing))
        return jsonify(
            {
                "error": "Insufficient Profile",
                "message": (
                    "Please provide at least 2 of {age, income, category, state}. "
                    "Without sufficient demographic information, eligibility cannot be reliably evaluated."
                ),
                "missing_fields": all_missing,
            }
        ), 422

    # Evaluate schemes
    schemes = load_schemes()
    likely_res, possible_res, not_eligible_res = evaluate_all(user, schemes)
    scored_likely = default_scorer.score_results(user, likely_res)
    scored_possible = default_scorer.score_results(user, possible_res)

    def to_api_result(r: EligibilityResult) -> SchemeResultItem:
        relevance = compute_relevance_label(r.score, r.concrete_matches)
        return SchemeResultItem(
            id=r.scheme.id,
            name=r.scheme.name,
            type=r.scheme.type,
            rules_matched=r.concrete_matches,
            relevance=relevance,
            status=r.status,
            description=r.scheme.description,
            benefits=r.scheme.benefits,
            ministry=r.scheme.ministry,
            department=r.scheme.department,
            level_or_state=r.scheme.level_or_state,
            official_url=sanitize_url(r.scheme.official_url) or "",
            apply_url=sanitize_url(r.scheme.apply_url),
            source=r.scheme.source,
            last_verified=r.scheme.last_verified,
            documents=r.scheme.documents,
            required_documents=r.scheme.documents_list,
            application_process=r.scheme.application_process,
            matched_criteria=r.matched_reasons,
            unknown_criteria=r.unknown_reasons,
        )

    likely_items = [to_api_result(r) for r in scored_likely]
    possible_items = [to_api_result(r) for r in scored_possible]
    eligible_items = likely_items + possible_items

    not_eligible_count = len(not_eligible_res)

    if req.include_ineligible:
        ineligible_items = [
            IneligibleSchemeItem(
                id=r.scheme.id,
                name=r.scheme.name,
                type=r.scheme.type,
                official_url=sanitize_url(r.scheme.official_url) or "",
                disqualification_reasons=r.failed_reasons,
                matched_criteria=r.matched_reasons,
            )
            for r in not_eligible_res
        ]
    else:
        ineligible_items = []

    response_data = RecommendationResponse(
        status="success",
        citizen_profile={
            "age": user.age,
            "income": user.income,
            "student": user.student,
            "education_level": user.education_level,
            "category": user.category,
            "community": user.community,
            "gender": user.gender,
            "state": user.state,
        },
        missing_fields=missing_fields,
        total_eligible=len(eligible_items),
        total_ineligible=not_eligible_count,
        likely_eligible_count=len(likely_items),
        possible_count=len(possible_items),
        not_eligible_count=not_eligible_count,
        likely_eligible_schemes=likely_items,
        possible_schemes=possible_items,
        likely_eligible=likely_items,
        possible=possible_items,
        eligible_schemes=eligible_items,
        ineligible_schemes=ineligible_items,
    )

    return jsonify(response_data.model_dump()), 200
