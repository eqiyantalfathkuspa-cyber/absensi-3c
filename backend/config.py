import os
from pathlib import Path

from dotenv import load_dotenv


PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")


class Config:
    SECRET_KEY = os.getenv("SECRET_KEY")
    DEBUG = False
    MAX_CONTENT_LENGTH = 100 * 1024
    MAX_ACCURACY_M = float(os.getenv("MAX_ACCURACY_M", "100"))
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.getenv("SESSION_COOKIE_SECURE", "false").lower() == "true"
    TRUST_PROXY = os.getenv("TRUST_PROXY", "false").lower() == "true"
    PERMANENT_SESSION_LIFETIME = 60 * 60 * 8
    DEFAULT_SQLITE_DB = (PROJECT_ROOT / "backend" / "instance" / "absensi.db").as_posix()
    SQLALCHEMY_DATABASE_URI = os.getenv(
        "DATABASE_URL",
        f"sqlite:///{DEFAULT_SQLITE_DB}",
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    ALLOWED_ORIGINS = [
        origin.strip()
        for origin in os.getenv("ALLOWED_ORIGINS", "").split(",")
        if origin.strip()
    ]
    STORE_RAW_COORDS = os.getenv("STORE_RAW_COORDS", "false").lower() == "true"
    PUBLIC_BASE_URL = os.getenv("PUBLIC_BASE_URL", "").rstrip("/")
    QR_ROTATE_SECONDS = int(os.getenv("QR_ROTATE_SECONDS", "60"))
    TICKET_MINUTES = int(os.getenv("TICKET_MINUTES", "10"))
    MAX_PER_DEVICE_PER_SESSION = int(os.getenv("MAX_PER_DEVICE_PER_SESSION", "1"))

