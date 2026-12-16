"""Application configuration for SkillBridge AI."""

from datetime import timedelta
import os
from pathlib import Path
import secrets

from dotenv import load_dotenv


PROJECT_ROOT = Path(__file__).resolve().parent
load_dotenv(PROJECT_ROOT / ".env")

raw_app_env = os.getenv("APP_ENV")
if raw_app_env is None:
    raw_app_env = os.getenv("FLASK_ENV", "development")
APP_ENV = raw_app_env.strip().casefold()
SUPPORTED_APP_ENVS = {"development", "testing", "production"}
if APP_ENV not in SUPPORTED_APP_ENVS:
    raise RuntimeError(
        "APP_ENV must be one of: development, testing, production."
    )

try:
    TRUSTED_PROXY_COUNT = int(os.getenv("TRUSTED_PROXY_COUNT", "0"))
except ValueError as error:
    raise RuntimeError(
        "TRUSTED_PROXY_COUNT must be a non-negative integer."
    ) from error
if TRUSTED_PROXY_COUNT < 0:
    raise RuntimeError("TRUSTED_PROXY_COUNT must be a non-negative integer.")


def _positive_environment_integer(name, default):
    try:
        value = int(os.getenv(name, str(default)))
    except ValueError as error:
        raise RuntimeError(f"{name} must be a positive integer.") from error
    if value < 1:
        raise RuntimeError(f"{name} must be a positive integer.")
    return value


LOGIN_RATE_LIMIT_ACCOUNT_ATTEMPTS = _positive_environment_integer(
    "LOGIN_RATE_LIMIT_ACCOUNT_ATTEMPTS",
    5,
)
LOGIN_RATE_LIMIT_IP_ATTEMPTS = _positive_environment_integer(
    "LOGIN_RATE_LIMIT_IP_ATTEMPTS",
    60,
)
LOGIN_RATE_LIMIT_WINDOW_SECONDS = _positive_environment_integer(
    "LOGIN_RATE_LIMIT_WINDOW_SECONDS",
    900,
)
LOGIN_RATE_LIMIT_REDIS_URL = os.getenv("LOGIN_RATE_LIMIT_REDIS_URL")


MIN_PRODUCTION_SECRET_LENGTH = 32
WEAK_SECRET_MARKERS = (
    "change-me",
    "changeme",
    "your-secret",
    "replace-me",
    "replace-this",
    "placeholder",
    "example-secret",
    "development-secret",
    "test-secret",
)


def _is_weak_production_secret(secret: str) -> bool:
    """Reject short, placeholder, and low-complexity production secrets."""
    normalized_secret = secret.strip()
    normalized_lower = normalized_secret.casefold()

    return (
        len(normalized_secret) < MIN_PRODUCTION_SECRET_LENGTH
        or any(marker in normalized_lower for marker in WEAK_SECRET_MARKERS)
        or len(set(normalized_secret)) < 12
    )


SECRET_KEY = os.getenv("SECRET_KEY")
if APP_ENV == "production":
    if not SECRET_KEY or _is_weak_production_secret(SECRET_KEY):
        raise RuntimeError(
            "SECRET_KEY must be at least 32 characters and must not be a "
            "placeholder or low-complexity value in production."
        )
elif not SECRET_KEY or not SECRET_KEY.strip():
    SECRET_KEY = secrets.token_hex(32)

OCR_ENABLED = os.getenv("OCR_ENABLED", "true").strip().casefold() in {
    "1",
    "true",
    "yes",
    "on",
}
DEFAULT_OCR_TESSERACT_CMD = r"D:\program file git hub\tesseract.exe"
OCR_TESSERACT_CMD = (
    os.getenv("OCR_TESSERACT_CMD", DEFAULT_OCR_TESSERACT_CMD).strip()
    or DEFAULT_OCR_TESSERACT_CMD
)
OCR_LANGUAGE = os.getenv("OCR_LANGUAGE", "eng").strip() or "eng"
try:
    OCR_DPI = int(os.getenv("OCR_DPI", "200"))
except ValueError:
    OCR_DPI = 200
OCR_DPI = min(300, max(1, OCR_DPI))


class Config:
    """Default Flask configuration."""

    APP_ENV = APP_ENV
    SECRET_KEY = SECRET_KEY
    UPLOAD_FOLDER = str(PROJECT_ROOT / "uploads")
    MAX_CONTENT_LENGTH = 5 * 1024 * 1024
    PERMANENT_SESSION_LIFETIME = timedelta(hours=12)
    TRUSTED_PROXY_COUNT = TRUSTED_PROXY_COUNT
    LOGIN_RATE_LIMIT_ACCOUNT_ATTEMPTS = LOGIN_RATE_LIMIT_ACCOUNT_ATTEMPTS
    LOGIN_RATE_LIMIT_IP_ATTEMPTS = LOGIN_RATE_LIMIT_IP_ATTEMPTS
    LOGIN_RATE_LIMIT_WINDOW_SECONDS = LOGIN_RATE_LIMIT_WINDOW_SECONDS
    LOGIN_RATE_LIMIT_REDIS_URL = LOGIN_RATE_LIMIT_REDIS_URL
    OCR_ENABLED = OCR_ENABLED
    OCR_TESSERACT_CMD = OCR_TESSERACT_CMD
    OCR_LANGUAGE = OCR_LANGUAGE
    OCR_DPI = OCR_DPI
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = (
        APP_ENV == "production"
        or os.getenv("SESSION_COOKIE_SECURE", "").casefold() == "true"
    )