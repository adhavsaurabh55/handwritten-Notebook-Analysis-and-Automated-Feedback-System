"""Runtime settings, all overridable with environment variables (see README)."""
import os
import secrets

from src.paths import STORAGE_DIR

STORAGE_DIR.mkdir(parents=True, exist_ok=True)

DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{(STORAGE_DIR / 'app.db').as_posix()}")
CORS_ORIGINS = [
    origin.strip()
    for origin in os.getenv(
        "CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173,http://localhost:4173,http://127.0.0.1:4173"
    ).split(",")
    if origin.strip()
]
TOKEN_EXPIRE_MINUTES = int(os.getenv("TOKEN_EXPIRE_MINUTES", str(60 * 24 * 7)))
TEACHER_INVITE_CODE = os.getenv("TEACHER_INVITE_CODE", "teacher-demo-2026")
SEED_DEMO_USERS = os.getenv("SEED_DEMO_USERS", "1") == "1"
AUTO_INDEX = os.getenv("AUTO_INDEX", "1") == "1"
PRELOAD_MODELS = os.getenv("PRELOAD_MODELS", "0") == "1"
SUBMISSION_DIR = STORAGE_DIR / "submissions"
SYLLABUS_UPLOAD_DIR = STORAGE_DIR / "syllabus" / "uploads"

DEMO_USERS = [
    {"name": "Demo Teacher", "email": "teacher@demo.com", "password": "Teacher@123", "role": "teacher"},
    {"name": "Demo Student", "email": "student@demo.com", "password": "Student@123", "role": "student"},
]


def get_secret_key() -> str:
    """JWT signing key: JWT_SECRET_KEY env var, else a random key generated once and kept in storage/."""
    configured = os.getenv("JWT_SECRET_KEY")
    if configured:
        return configured
    key_file = STORAGE_DIR / ".jwt_secret"
    if key_file.is_file():
        return key_file.read_text().strip()
    key = secrets.token_urlsafe(48)
    key_file.write_text(key)
    try:
        key_file.chmod(0o600)
    except OSError:
        pass
    return key
