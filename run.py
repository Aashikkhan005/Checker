"""Application execution entry point.

Runs the local WSGI development server using environment-controlled settings.
"""

from __future__ import annotations

from app import create_app
from app.config import config

app = create_app(config)

if __name__ == "__main__":
    app.run(
        host=config.HOST,
        port=config.PORT,
        debug=config.DEBUG,
    )

