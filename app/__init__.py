"""Flask Application Factory package.

Initializes the application instance, binds blueprints, configures structured logging,
and activates CSRF protection, Talisman security headers, rate limiting, and centralized error handling.
"""

from __future__ import annotations

import datetime
import logging
import sys
from typing import Any
from urllib.parse import urlparse

from flask import Flask, jsonify, render_template, request
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_talisman import Talisman
from flask_wtf.csrf import CSRFError, CSRFProtect
from markupsafe import Markup

from app.config import DEFAULT_DEV_SECRET, Config
from app.config import config as default_config
from app.services.sanitizer import (
    sanitize_markdown,
    sanitize_plain_text,
    sanitize_url,
)

# Global extensions
csrf = CSRFProtect()
limiter = Limiter(
    key_func=get_remote_address,
    default_limits=[default_config.RATE_LIMIT_DEFAULT],
    storage_uri="memory://",
)
logger = logging.getLogger("scheme_finder")


def classify_apply_url(url: str | None) -> str:
    """Classify an application URL as 'pdf', 'gov', or 'external'.

    Uses urlparse(url).path for PDF detection and urlparse(url).hostname
    for government domain detection (.gov.in, .nic.in, .gov).
    """
    if not url or not isinstance(url, str):
        return "external"
    parsed = urlparse(url.strip())
    path = (parsed.path or "").lower()
    if path.endswith(".pdf"):
        return "pdf"
    hostname = (parsed.hostname or "").lower()
    if hostname in ("gov.in", "nic.in", "gov") or hostname.endswith((".gov.in", ".nic.in", ".gov")):
        return "gov"
    return "external"


def setup_logging(level_name: str) -> None:
    """Configure structured logging to standard output without print statements."""
    numeric_level = getattr(logging, level_name.upper(), logging.INFO)
    logging.basicConfig(
        level=numeric_level,
        format="%(asctime)s [%(levelname)s] [%(name)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        handlers=[logging.StreamHandler(sys.stdout)],
        force=True,
    )


def register_error_handlers(app: Flask) -> None:
    """Register uniform error handlers returning HTML for pages and JSON for APIs."""

    def is_api_request() -> bool:
        return request.path.startswith("/api/") or request.is_json

    @app.errorhandler(400)
    def bad_request(error: Any):
        logger.warning("Bad Request (400) on %s: %s", request.path, error)
        if is_api_request():
            return jsonify({"error": "Bad Request", "message": str(error)}), 400
        return render_template(
            "error.html",
            error_code=400,
            error_title="Bad Request",
            error_message="The request could not be processed due to invalid parameters or length limits.",
        ), 400

    @app.errorhandler(CSRFError)
    def csrf_error(error: CSRFError):
        logger.warning("CSRF validation failed on %s: %s", request.path, error.description)
        if is_api_request():
            return jsonify({"error": "CSRF Error", "message": error.description}), 400
        return render_template(
            "error.html",
            error_code=400,
            error_title="Security Verification Failed",
            error_message="Your form session expired or security verification failed. Please refresh and try again.",
        ), 400

    @app.errorhandler(404)
    def not_found(error: Any):
        if is_api_request():
            return jsonify({"error": "Not Found", "message": "The requested resource was not found."}), 404
        return render_template(
            "error.html",
            error_code=404,
            error_title="Page Not Found",
            error_message="The page or endpoint you are looking for does not exist.",
        ), 404

    @app.errorhandler(413)
    def request_entity_too_large(error: Any):
        logger.warning("Request body exceeded maximum content length on %s: %s", request.path, error)
        if is_api_request():
            return jsonify(
                {"error": "Payload Too Large", "message": "Request body size exceeds maximum limit of 1 MB."}
            ), 413
        return render_template(
            "error.html",
            error_code=413,
            error_title="Payload Too Large",
            error_message="The submitted data is too large. The maximum permitted request body size is 1 MB.",
        ), 413

    @app.errorhandler(429)
    def ratelimit_exceeded(error: Any):
        logger.warning("Rate limit exceeded on %s: %s", request.path, error)
        if is_api_request():
            return jsonify(
                {
                    "error": "Too Many Requests",
                    "message": "Rate limit exceeded (30 requests per minute). Please try again shortly.",
                }
            ), 429
        return render_template(
            "error.html",
            error_code=429,
            error_title="Too Many Requests",
            error_message="You have submitted too many requests in a short time. Please wait a minute and try again.",
        ), 429

    @app.errorhandler(500)
    def internal_server_error(error: Any):
        # Never leak secrets or stack traces to end users
        logger.error("Internal Server Error (500) on %s", request.path, exc_info=True)
        if is_api_request():
            return jsonify({"error": "Internal Server Error", "message": "An unexpected server error occurred."}), 500
        return render_template(
            "error.html",
            error_code=500,
            error_title="Internal Server Error",
            error_message="Our server encountered an internal issue. Our engineering team has been notified.",
        ), 500


def create_app(cfg: Config | None = None) -> Flask:
    """Create and configure a Flask application instance.

    Args:
        cfg: Optional Config instance; defaults to singleton app.config.config.

    Returns:
        Configured Flask application instance ready to serve requests.
    """
    app_config = cfg or default_config

    # Production startup security guard
    if app_config.is_production and (not app_config.SECRET_KEY or app_config.SECRET_KEY == DEFAULT_DEV_SECRET):
        raise RuntimeError(
            "FATAL: Application running in production (APP_ENV=production) without a secure SECRET_KEY. "
            "Please provide a strong SECRET_KEY environment variable."
        )

    # Initialize structured logging
    setup_logging(app_config.LOG_LEVEL)

    app = Flask(
        __name__,
        template_folder=str(app_config.TEMPLATES_DIR),
        static_folder=str(app_config.STATIC_DIR),
    )

    # Apply configuration
    app.config["DEBUG"] = app_config.DEBUG
    app.config["SECRET_KEY"] = app_config.SECRET_KEY
    app.config["MAX_CONTENT_LENGTH"] = app_config.MAX_CONTENT_LENGTH
    app.config["WTF_CSRF_ENABLED"] = app_config.WTF_CSRF_ENABLED
    app.config["WTF_CSRF_TIME_LIMIT"] = app_config.WTF_CSRF_TIME_LIMIT
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SECURE"] = app_config.IS_PRODUCTION
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    app.config["PERMANENT_SESSION_LIFETIME"] = datetime.timedelta(hours=2)
    app.config["APP_CONFIG"] = app_config

    # Apply ProxyFix when running behind reverse proxies (Render / Hugging Face Spaces / Nginx)
    if app_config.TRUSTED_PROXY_COUNT > 0:
        from werkzeug.middleware.proxy_fix import ProxyFix

        app.wsgi_app = ProxyFix(  # type: ignore[method-assign]
            app.wsgi_app,
            x_for=app_config.TRUSTED_PROXY_COUNT,
            x_proto=app_config.TRUSTED_PROXY_COUNT,
            x_host=app_config.TRUSTED_PROXY_COUNT,
            x_prefix=app_config.TRUSTED_PROXY_COUNT,
        )

    # Content Security Policy (Strict local 'self' policy with script nonces; zero external CDNs)
    csp: dict[str, Any] = {
        "default-src": "'self'",
        "style-src": ["'self'"],
        "script-src": ["'self'"],
        "img-src": ["'self'", "data:"],
        "font-src": ["'self'"],
        "connect-src": "'self'",
        "frame-ancestors": "'none'",
        "object-src": "'none'",
        "base-uri": "'self'",
        "form-action": "'self'",
    }

    # Explicit Permissions-Policy omitting unrecognised features (e.g. browsing-topics)
    permissions_policy: dict[str, str] = {
        "geolocation": "()",
        "camera": "()",
        "microphone": "()",
    }
    @app.after_request
    def preserve_profile_privacy(response):
        from flask import request

        if (
            response.headers.get("Cache-Control") == "no-store"
            and (
                request.method == "POST"
                or request.endpoint == "main.api_recommend"
                or bool(request.query_string)
            )
        ):
            response.headers["Referrer-Policy"] = "no-referrer"

        return response
    

    Talisman(
        app,
        content_security_policy=csp,
        content_security_policy_nonce_in=["script-src"],
        permissions_policy=permissions_policy,
        force_https=app_config.FORCE_HTTPS,
        frame_options="DENY",
        referrer_policy="strict-origin-when-cross-origin",
        x_content_type_options=True,
        session_cookie_secure=app_config.is_production,
        session_cookie_http_only=True,
        session_cookie_samesite="Lax",
    )

    # Initialize CSRF Protection
    csrf.init_app(app)

    # Initialize Rate Limiter
    limiter.init_app(app)

    # Custom Jinja filters for content sanitization and safe link rendering
    @app.template_filter("safe_markdown")
    def safe_markdown_filter(text: str | None) -> Markup:
        # Safe: sanitize_markdown() allow-lists tags and strips everything else.
        return Markup(sanitize_markdown(text or ""))  # nosec B704

    @app.template_filter("safe_text")
    def safe_text_filter(text: str | None) -> str:
        return sanitize_plain_text(text or "")

    @app.template_filter("safe_url")
    def safe_url_filter(url: str | None) -> str | None:
        return sanitize_url(url)

    @app.template_filter("apply_url_type")
    def apply_url_type_filter(url: str | None) -> str:
        return classify_apply_url(url)

    @app.context_processor
    def inject_snapshot_month() -> dict[str, str | None]:
        from app.services.eligibility import get_snapshot_month

        return {"snapshot_month": get_snapshot_month()}

    # Register blueprints (imported here to avoid circular dependencies)
    from app.routes import main_bp

    app.register_blueprint(main_bp)

    # Register error handlers
    register_error_handlers(app)

    logger.info("Application successfully initialized (env=%s, debug=%s)", app_config.APP_ENV, app_config.DEBUG)
    return app
