"""
Configuration management using Pydantic Settings.
Loads environment variables and provides type-safe configuration.
"""

import os
from functools import lru_cache

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """
    Application settings loaded from environment variables.
    """

    # Environment
    ENV: str = "development"

    # Proxy trust settings (for rate limiting behind load balancers)
    TRUST_PROXY_HEADERS: bool = True

    # Rate limiter behavior when Redis is unavailable
    # False = fail open (allow requests), True = fail closed (deny requests)
    RATE_LIMITER_FAIL_CLOSED: bool = False

    # Database
    DATABASE_URL: str = "postgresql+asyncpg://postgres:postgres@postgres:5432/appideas"
    POSTGRES_USER: str = "postgres"
    POSTGRES_PASSWORD: str = "postgres"
    POSTGRES_DB: str = "appideas"

    # Redis (standard or Upstash)
    REDIS_URL: str = "redis://redis:6379/0"
    UPSTASH_REDIS_URL: str = ""  # Upstash REST-compatible Redis URL (rediss://...)

    # API Configuration
    API_HOST: str = "0.0.0.0"
    API_PORT: int = 8000
    API_WORKERS: int = 4
    # Note: Starlette's CORSMiddleware matches allow_origins entries literally
    # (no glob support), so a "https://*.vercel.app" entry here would never
    # actually match a real preview origin. Removed rather than kept as a
    # no-op; add allow_origin_regex in main.py, scoped to this project's
    # preview URL pattern, if preview-deploy CORS is ever needed.
    CORS_ORIGINS: str | list[str] = [
        "http://localhost:3000",
        "http://localhost:3001",
        "http://localhost:5173",
        "https://app-idea-miner.elizabethannstein.com",
        "https://app-idea-miner.vercel.app",
    ]
    LOG_LEVEL: str = "INFO"
    API_KEY: str = "dev-api-key"

    @model_validator(mode="after")
    def parse_cors_origins(self):
        """Parse CORS_ORIGINS from comma-separated string to list."""
        if isinstance(self.CORS_ORIGINS, str):
            self.CORS_ORIGINS = [
                origin.strip() for origin in self.CORS_ORIGINS.split(",")
            ]
        return self

    @property
    def is_deployed(self) -> bool:
        """True when running where default secrets must be refused.

        ENV alone is not enough: a hosted deploy that forgets ENV=production
        would otherwise boot with the public default keys. The platform's own
        marker variables catch that case.
        """
        return (
            self.ENV == "production"
            or os.getenv("VERCEL_ENV") == "production"
            or os.getenv("RAILWAY_ENVIRONMENT") == "production"
        )

    @model_validator(mode="after")
    def validate_production_secrets(self):
        """Ensure default secrets are not used in production."""
        if self.is_deployed:
            if len(self.API_KEY) < 16:
                raise ValueError("API_KEY must be at least 16 characters in production")
            if self.API_KEY == "dev-api-key":
                raise ValueError(
                    "API_KEY must be changed from default in production. "
                    "Set a secure API_KEY environment variable."
                )
            if self.SECRET_KEY == "development-secret-key-change-in-production":
                raise ValueError(
                    "SECRET_KEY must be changed from default in production. "
                    "Set a secure SECRET_KEY environment variable."
                )
            # CORSMiddleware is wired with allow_credentials=True (main.py), so a
            # wildcard origin here would let any site read cookie-authenticated
            # responses cross-origin. Browsers already refuse
            # "*" + credentialed CORS, but refuse to even start rather than rely
            # on that browser-side backstop.
            cors_origins = (
                self.CORS_ORIGINS
                if isinstance(self.CORS_ORIGINS, list)
                else [self.CORS_ORIGINS]
            )
            if "*" in cors_origins:
                raise ValueError(
                    "CORS_ORIGINS must not contain '*' in production when "
                    "allow_credentials is enabled. Set an explicit origin list."
                )
        return self

    # Worker Configuration
    CELERY_BROKER_URL: str = "redis://redis:6379/0"
    CELERY_RESULT_BACKEND: str = "redis://redis:6379/1"
    CELERY_WORKERS: int = 2

    # Data Sources
    RSS_FEEDS: str = "https://hnrss.org/newest"
    FETCH_INTERVAL_HOURS: int = 6

    # Clustering Configuration
    MIN_CLUSTER_SIZE: int = 3
    MAX_FEATURES: int = 500
    RECLUSTER_THRESHOLD: int = 100

    # Security (for future use)
    SECRET_KEY: str = "development-secret-key-change-in-production"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30

    # Transactional email (Resend). With no key, nothing is sent and each
    # attempt logs an error.
    RESEND_API_KEY: str = ""
    EMAIL_FROM: str = "App-Idea Miner <app-idea-miner@elizabethannstein.com>"
    # Links in emails are built from this, never from the request's Host header.
    APP_BASE_URL: str = "https://app-idea-miner.elizabethannstein.com"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    """
    Get cached settings instance.
    LRU cache ensures settings are loaded once and reused.
    """
    return Settings()
