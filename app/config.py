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


@dataclass(frozen=True)
class Config:
    """Application configuration container."""

    BASE_DIR: Path = BASE_DIR
    DATA_PATH: Path = BASE_DIR / "data" / "schemes.json"
    MODEL_PATH: Path = BASE_DIR / "ml" / "model.joblib"
    METADATA_PATH: Path = BASE_DIR / "ml" / "model_metadata.json"
    TEMPLATES_DIR: Path = BASE_DIR / "templates"
    STATIC_DIR: Path = BASE_DIR / "static"

    # Environment-controlled runtime flags
    DEBUG: bool = os.getenv("FLASK_DEBUG", "0").lower() in ("1", "true", "yes")
    SECRET_KEY: str = os.getenv("SECRET_KEY", "dev-insecure-secret-key-change-in-prod-32charsmin")
    HOST: str = os.getenv("FLASK_RUN_HOST", "127.0.0.1")
    PORT: int = int(os.getenv("FLASK_RUN_PORT", "5000"))
    LOG_LEVEL: str = os.getenv("LOG_LEVEL", "INFO").upper()

    # Security & Input Validation Limits
    MAX_QUERY_LENGTH: int = int(os.getenv("MAX_QUERY_LENGTH", "1000"))
    MAX_CONTENT_LENGTH: int = 1024 * 1024  # 1 MB max request body size
    WTF_CSRF_ENABLED: bool = True
    WTF_CSRF_TIME_LIMIT: int = 3600  # 1 hour validity


# Default singleton instance
config = Config()
