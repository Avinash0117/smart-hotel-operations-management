"""Application configuration loaded from environment variables."""

from __future__ import annotations

import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent.parent
load_dotenv(BASE_DIR / ".env")


class Settings:
    """Central runtime configuration."""

    HOTEL_API_BASE_URL: str = os.getenv(
        "HOTEL_API_BASE_URL", "https://ai-interview.azzurrohotels.com/api/hotel/v1"
    ).rstrip("/")
    HOTEL_API_KEY: str = os.getenv("HOTEL_API_KEY", "")
    API_RATE_LIMIT_PER_SEC: float = float(os.getenv("API_RATE_LIMIT_PER_SEC", "4.0"))
    POLL_INTERVAL_SECONDS: float = float(os.getenv("POLL_INTERVAL_SECONDS", "1.5"))
    AUTO_PILOT_ENABLED: bool = os.getenv("AUTO_PILOT_ENABLED", "true").lower() == "true"

    SQLITE_DB_PATH: Path = BASE_DIR / os.getenv("SQLITE_DB_PATH", "backend/hotel_ops.db")
    UPLOAD_DIR: Path = BASE_DIR / os.getenv("UPLOAD_DIR", "backend/uploads")
    LOG_LEVEL: str = os.getenv("LOG_LEVEL", "INFO")
    CORS_ORIGINS: list[str] = [
        o.strip()
        for o in os.getenv(
            "CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173"
        ).split(",")
        if o.strip()
    ]


settings = Settings()
settings.SQLITE_DB_PATH.parent.mkdir(parents=True, exist_ok=True)
settings.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
