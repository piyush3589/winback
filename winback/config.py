"""Configuration via environment variables (prefix WINBACK_).

Defaults are chosen so the whole system runs fully offline: mock LLM, SQLite
storage, and eager Celery (no Redis needed).
"""
from __future__ import annotations

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
SEED_DIR = DATA_DIR / "seed"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="WINBACK_",
        env_file=ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # LLM: mock (default, offline) | groq | openai
    llm_provider: str = "mock"
    groq_api_key: str = ""
    openai_api_key: str = ""
    llm_model: str = "openai/gpt-oss-120b"
    llm_base_url: str = ""

    # Storage / infra. If Postgres is unreachable we fall back to a local
    # SQLite file; if Redis is unreachable Celery runs eagerly in-process.
    database_url: str = "postgresql+psycopg2://winback:winback@localhost:5432/winback"
    sqlite_path: str = str(DATA_DIR / "winback.db")
    redis_url: str = "redis://localhost:6379/0"
    celery_broker_url: str = ""
    celery_result_backend: str = ""

    # Campaign behaviour
    default_channel: str = "whatsapp"  # whatsapp | email
    lapsed_days: int = 90
    high_value_threshold: float = 5000.0
    default_offer: str = "15% off your next order"
    max_send_retries: int = 3
    rate_limit_per_minute: int = 60

    # WhatsApp inbound webhook (blank secret skips HMAC; blank verify token
    # disables the GET hub.challenge handshake).
    whatsapp_secret: str = ""
    whatsapp_verify_token: str = ""

    # API hardening (blank api_key disables auth for offline dev)
    api_key: str = ""
    cors_origins: str = "*"

    log_level: str = "INFO"


settings = Settings()
DATA_DIR.mkdir(parents=True, exist_ok=True)
