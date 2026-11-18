"""Application configuration and filesystem path management.

Centralizes all settings, environment variable overrides, security credentials,
and absolute paths using pathlib.Path to prevent working-directory dependency issues.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

# Root directory of the repository (parent of the app/ package)
BASE_DIR: Path = Path(__file__).resolve().parent.parent

DEFAULT_DEV_SECRET: str = "dev-insecure-secret-key-change-in-prod-32charsmin"


@dataclass(frozen=True)
class Config:
    """Application configuration container."""

    BASE_DIR: Path = BASE_DIR
    DATA_PATH: Path = BASE_DIR / "data" / "schemes.json"
    MODEL_PATH: Path = BASE_DIR / "ml" / "model.joblib"
    METADATA_PATH: Path = BASE_DIR / "ml" / "model_metadata.json"
    TEMPLATES_DIR: Path = BASE_DIR / "templates"
    STATIC_DIR: Path = BASE_DIR / "static"

    # Environment detection (APP_ENV: development, production, testing)
    APP_ENV: str = os.getenv("APP_ENV", "development").lower()

    # Environment-controlled runtime flags
    DEBUG: bool = os.getenv("FLASK_DEBUG", "0").lower() in ("1", "true", "yes")
    SECRET_KEY: str = os.getenv("SECRET_KEY", DEFAULT_DEV_SECRET)
    HOST: str = os.getenv("FLASK_RUN_HOST", "127.0.0.1")
    PORT: int = int(os.getenv("FLASK_RUN_PORT", "5000"))
    LOG_LEVEL: str = os.getenv("LOG_LEVEL", "INFO").upper()

    # Reverse proxy support (Render / Hugging Face Spaces / Nginx)
    TRUSTED_PROXY_COUNT: int = int(os.getenv("TRUSTED_PROXY_COUNT", "0"))
    FORCE_HTTPS: bool = os.getenv("FORCE_HTTPS", "0").lower() in ("1", "true", "yes")

    # Rate limiting thresholds
    RATE_LIMIT_DEFAULT: str = os.getenv("RATE_LIMIT_DEFAULT", "1000 per day;200 per hour")
    RATE_LIMIT_FORM: str = os.getenv("RATE_LIMIT_FORM", "30 per minute")
    RATE_LIMIT_API: str = os.getenv("RATE_LIMIT_API", "30 per minute")

    # Security & Input Validation Limits
    MAX_QUERY_LENGTH: int = int(os.getenv("MAX_QUERY_LENGTH", "1000"))
    MAX_CONTENT_LENGTH: int = 1024 * 1024  # 1 MB max request body size
    WTF_CSRF_ENABLED: bool = True
    WTF_CSRF_TIME_LIMIT: int = 3600  # 1 hour validity

    @property
    def is_production(self) -> bool:
        """True if running in production environment."""
        return self.APP_ENV == "production"

    @property
    def is_testing(self) -> bool:
        """True if running in test suite environment."""
        return self.APP_ENV == "testing"

    @property
    def IS_PRODUCTION(self) -> bool:
        """Backward-compatible accessor for production check."""
        return self.is_production

    @property
    def IS_TESTING(self) -> bool:
        """Backward-compatible accessor for test check."""
        return self.is_testing


# Default singleton instance
config = Config()
