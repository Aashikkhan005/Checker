"""Flask Application Factory package.

Initializes the application instance, binds blueprints, configures structured logging,
and activates CSRF protection and centralized error handling.
"""

from __future__ import annotations

import logging
import sys
from typing import Any

from flask import Flask, jsonify, render_template, request
from flask_wtf.csrf import CSRFError, CSRFProtect

from app.config import Config
from app.config import config as default_config

# Global CSRF protector instance
csrf = CSRFProtect()
logger = logging.getLogger("scheme_finder")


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

    @app.errorhandler(500)
    def internal_server_error(error: Any):
        logger.error("Internal Server Error (500) on %s: %s", request.path, error, exc_info=True)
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
    app.config["APP_CONFIG"] = app_config

    # Initialize CSRF Protection
    csrf.init_app(app)

    # Register blueprints (imported here to avoid circular dependencies)
    from app.routes import main_bp

    app.register_blueprint(main_bp)

    # Register error handlers
    register_error_handlers(app)

    logger.info("Application successfully initialized (debug=%s, log_level=%s)", app_config.DEBUG, app_config.LOG_LEVEL)
    return app
