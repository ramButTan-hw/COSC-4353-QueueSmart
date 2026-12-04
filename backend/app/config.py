"""Settings, read from environment variables with development defaults.

Values are read at import time. Other modules should access them as `config.NAME`
(not `from app.config import NAME`) so tests can override them.
"""
import os
from pathlib import Path

# Signing key for JWTs. Set JWT_SECRET in the environment for anything beyond local testing.
JWT_SECRET = os.environ.get("JWT_SECRET", "dev-only-secret-change-me-before-real-use-0123456789")
JWT_ALGORITHM = "HS256"
TOKEN_TTL_SECONDS = int(os.environ.get("JWT_EXPIRES_MINUTES", "60")) * 60

# Where the database lives: a SQLite file in backend/ by default (nothing to install). Set DATABASE_URL to use
# a different SQLite file, for example sqlite:///other.db.
BACKEND_DIR = Path(__file__).resolve().parents[1]
DATABASE_URL = os.environ.get("DATABASE_URL", f"sqlite:///{BACKEND_DIR / 'queuesmart.db'}")

# Front-end origins allowed to call the API from the browser (CORS).
CORS_ORIGINS = [
    o.strip()
    for o in os.environ.get(
        "CORS_ORIGINS",
        "http://localhost:8000,http://127.0.0.1:8000,http://localhost:8080,http://127.0.0.1:8080",
    ).split(",")
    if o.strip()
]

# Time zone reports use when the request does not name one (the Reports page sends the browser's own zone).
# An IANA name such as America/Chicago; the tzdata package supplies the zone rules on every platform.
REPORT_TIMEZONE = os.environ.get("REPORT_TIMEZONE", "America/Chicago")

ROLE_STUDENT = "student"
ROLE_STAFF = "staff"
ROLES = (ROLE_STUDENT, ROLE_STAFF)

PRIORITIES = ("low", "medium", "high")
