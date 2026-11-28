import os
from functools import lru_cache
from typing import Optional, List
from pathlib import Path
from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_DEV_SECRET = "development-secret-key-change-in-production-2026"

DISALLOWED_SECRETS = {
    DEFAULT_DEV_SECRET,
    "secret",
    "secretkey",
    "change-me",
    "password",
    "admin",
    "12345678",
}


class Settings(BaseSettings):
    """Application configuration loaded from environment variables and .env file."""

    # Project metadata
    PROJECT_NAME: str = "AI Chief of Staff"
    VERSION: str = "0.2.0"
    ENVIRONMENT: str = "development"

    # Server settings
    HOST: str = "0.0.0.0"
    PORT: int = 8000
    LOG_LEVEL: str = "info"

    # Groq LLM settings
    GROQ_API_KEY: str = ""
    GROQ_MODEL: str = "llama-3.1-70b-versatile"
    GROQ_TIMEOUT_SECONDS: float = 30.0

    # Database settings (PostgreSQL via asyncpg default, SQLite async fallback for tests/local)
    DATABASE_URL: str = "sqlite+aiosqlite:///./chief_of_staff.db"
    DB_ECHO: bool = False

    # Security
    SECRET_KEY: str = DEFAULT_DEV_SECRET
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24  # 1 day

    # CORS
    FRONTEND_URL: str = "http://localhost:3000"

    # Rate Limiting & Reverse Proxy
    RATELIMIT_ENABLED: bool = True
    TRUST_PROXY_HEADERS: bool = False

    model_config = SettingsConfigDict(
        env_file=(
            Path(__file__).parent.parent.parent / ".env",
            Path(__file__).parent.parent.parent / ".venv" / ".env",
            ".env",
        ),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def is_production(self) -> bool:
        """Check if application is running in production environment."""
        return self.ENVIRONMENT.lower() in ("production", "prod")

    @property
    def cors_origins(self) -> List[str]:
        """Parse comma-separated FRONTEND_URL into list of allowed origins.

        Guarantees:
        - Never silently returns wildcard ['*'] when allow_credentials=True.
        - Defaults to safe localhost origins in development when unset.
        - In production, requires explicitly configured origins.
        """
        if not self.FRONTEND_URL or not self.FRONTEND_URL.strip():
            if self.is_production:
                return []
            return ["http://localhost:3000", "http://127.0.0.1:3000"]

        origins = [origin.strip() for origin in self.FRONTEND_URL.split(",") if origin.strip()]
        return origins

    @model_validator(mode="after")
    def validate_production_security(self) -> "Settings":
        """Strict fail-safe configuration validation for production deployments."""
        if self.is_production:
            # 1. SECRET_KEY validation
            if not self.SECRET_KEY or self.SECRET_KEY.strip() in DISALLOWED_SECRETS:
                raise ValueError(
                    "CRITICAL CONFIGURATION ERROR: Default, missing, or well-known development SECRET_KEY "
                    "cannot be used in production. Set a secure, random SECRET_KEY (e.g. `openssl rand -hex 32`)."
                )
            if len(self.SECRET_KEY.strip()) < 32:
                raise ValueError(
                    f"CRITICAL CONFIGURATION ERROR: SECRET_KEY must be at least 32 characters in production "
                    f"(currently {len(self.SECRET_KEY.strip())} characters)."
                )

            # 2. CORS validation
            if not self.FRONTEND_URL or not self.FRONTEND_URL.strip():
                raise ValueError(
                    "CRITICAL CONFIGURATION ERROR: FRONTEND_URL must be explicitly configured in production. "
                    "Cannot be empty."
                )

            origins = self.cors_origins
            if not origins:
                raise ValueError(
                    "CRITICAL CONFIGURATION ERROR: At least one valid origin must be specified in FRONTEND_URL in production."
                )

            for origin in origins:
                if origin == "*":
                    raise ValueError(
                        "CRITICAL CONFIGURATION ERROR: Wildcard '*' CORS origin is strictly forbidden in production "
                        "when credentials are enabled."
                    )
                if not (origin.startswith("http://") or origin.startswith("https://")):
                    raise ValueError(
                        f"CRITICAL CONFIGURATION ERROR: Invalid CORS origin '{origin}'. Origin must start with http:// or https://."
                    )
                if origin.endswith("/"):
                    raise ValueError(
                        f"CRITICAL CONFIGURATION ERROR: CORS origin '{origin}' must not have a trailing slash."
                    )

        return self


@lru_cache()
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()
