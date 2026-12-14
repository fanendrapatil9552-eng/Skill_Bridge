"""Application configuration for SkillBridge AI."""

from datetime import timedelta
import os
from pathlib import Path
import secrets

from dotenv import load_dotenv


PROJECT_ROOT = Path(__file__).resolve().parent
load_dotenv(PROJECT_ROOT / ".env")

APP_ENV = os.getenv("APP_ENV", os.getenv("FLASK_ENV", "development")).casefold()
SECRET_KEY = os.getenv("SECRET_KEY")
if not SECRET_KEY:
    if APP_ENV == "production":
        raise RuntimeError("SECRET_KEY must be configured in production.")
    SECRET_KEY = secrets.token_hex(32)


class Config:
    """Default Flask configuration."""

    SECRET_KEY = SECRET_KEY
    UPLOAD_FOLDER = str(PROJECT_ROOT / "uploads")
    MAX_CONTENT_LENGTH = 5 * 1024 * 1024
    PERMANENT_SESSION_LIFETIME = timedelta(hours=12)
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = (
        APP_ENV == "production"
        or os.getenv("SESSION_COOKIE_SECURE", "").casefold() == "true"
    )