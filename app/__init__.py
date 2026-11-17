"""Flask Application Factory package.

Initializes the application instance, binds blueprints, and applies
centralized configuration.
"""

from __future__ import annotations

from typing import Optional

from flask import Flask

from app.config import Config, config as default_config
from app.routes import main_bp


def create_app(cfg: Optional[Config] = None) -> Flask:
    """Create and configure a Flask application instance.

    Args:
        cfg: Optional Config instance; defaults to singleton app.config.config.

    Returns:
        Configured Flask application instance ready to serve requests.
    """
    app_config = cfg or default_config

    app = Flask(
        __name__,
        template_folder=str(app_config.TEMPLATES_DIR),
        static_folder=str(app_config.STATIC_DIR),
    )

    # Apply configuration
    app.config["DEBUG"] = app_config.DEBUG
    app.config["SECRET_KEY"] = app_config.SECRET_KEY
    app.config["APP_CONFIG"] = app_config

    # Register blueprints
    app.register_blueprint(main_bp)

    return app

