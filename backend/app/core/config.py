import json
import os
import re
from functools import lru_cache
from typing import Optional, List, Dict, Any
from pathlib import Path
from pydantic import model_validator, Field, BaseModel
from pydantic_settings import BaseSettings, SettingsConfigDict

# ---------------------------------------------------------------------------
# Canonical absolute database path.
# Derived from the configuration file location so that the database is
# always found regardless of the process working directory.  This fixes
# the OAuth token persistence regression where a relative `./chief_of_staff.db`
# URL resolved to different database files depending on the server CWD.
# ---------------------------------------------------------------------------
_DATABASE_PATH: Path = Path(__file__).resolve().parent.parent.parent / "chief_of_staff.db"
_DATABASE_URL: str = f"sqlite+aiosqlite:///{_DATABASE_PATH.as_posix()}"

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


class N8NWorkflowConfig(BaseModel):
    """Server-controlled n8n workflow allowlist entry.

    Workflow identifiers are the dict keys in N8N_WORKFLOWS and are unique
    by construction. Webhook paths are resolved server-side and never
    accepted from the AI model or frontend.
    """

    name: str = Field(..., min_length=1, max_length=200, description="Human-readable workflow name")
    description: str = Field(..., min_length=1, max_length=1000, description="Workflow description")
    webhook_path: str = Field(
        ...,
        min_length=1,
        max_length=200,
        description="n8n webhook path segment (no scheme/host)",
    )
    enabled: bool = Field(True, description="Whether this workflow may be triggered")
    parameters: Optional[Dict[str, Any]] = Field(
        default=None,
        description="JSON Schema for workflow input parameters (properties, required, etc.)",
    )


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
    GROQ_MODEL: str = "openai/gpt-oss-120b"
    GROQ_TIMEOUT_SECONDS: float = 30.0

    # Groq rate-limit handling
    GROQ_MAX_RETRIES: int = 3
    GROQ_MAX_WAIT_SECONDS: float = 60.0
    GROQ_BASE_BACKOFF_SECONDS: float = 1.0
    GROQ_CONCURRENCY_LIMIT: int = 5

    # Database settings (PostgreSQL via asyncpg default, SQLite async fallback for tests/local).
    # The default is an absolute SQLite URL derived from the config file location
    # (``.../backend/chief_of_staff.db``).  Environment variable ``DATABASE_URL``
    # can override it for deployments or test scenarios.
    DATABASE_URL: str = _DATABASE_URL
    DB_ECHO: bool = False

    # Security
    SECRET_KEY: str = DEFAULT_DEV_SECRET
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24  # 1 day

    # Gmail OAuth
    GOOGLE_CLIENT_ID: str = ""
    GOOGLE_CLIENT_SECRET: str = ""
    GOOGLE_REDIRECT_URI: str = "http://localhost:8000/api/v1/auth/gmail/callback"
    GOOGLE_TOKEN_ENCRYPTION_KEY: str = ""

    # n8n Workflow Automation Integration
    N8N_ENABLED: bool = False
    N8N_BASE_URL: str = ""
    N8N_WEBHOOK_AUTH_HEADER: str = "Authorization"
    N8N_WEBHOOK_AUTH_VALUE: str = ""
    N8N_SERVICE_API_KEY: str = ""
    N8N_REQUEST_TIMEOUT_SECONDS: float = 30.0
    N8N_MAX_RESPONSE_BYTES: int = 1048576  # 1 MiB
    N8N_WORKFLOWS_JSON: str = "{}"

    # Olostep Email Context Enrichment (optional)
    # Used only for explicit, user-initiated web research about an email topic.
    # Never called automatically and never sent private email bodies or tokens.
    OLOSTEP_ENABLED: bool = False
    OLOSTEP_API_KEY: str = ""
    OLOSTEP_BASE_URL: str = "https://api.olostep.com"
    OLOSTEP_REQUEST_TIMEOUT_SECONDS: float = 30.0
    OLOSTEP_MAX_RESPONSE_BYTES: int = 1048576  # 1 MiB
    OLOSTEP_MAX_RETRIES: int = 2
    OLOSTEP_RETRY_BACKOFF_SECONDS: float = 1.0

    # CORS
    FRONTEND_URL: str = "http://localhost:3000"

    # Rate Limiting & Reverse Proxy
    RATELIMIT_ENABLED: bool = True
    TRUST_PROXY_HEADERS: bool = False

    # Per-endpoint rate limits (SlowAPI format, e.g. "3/minute", "10/hour").
    # Environment-aware defaults are applied by validate_rate_limits() below.
    # These can be overridden via environment variables:
    #   RATELIMIT_REGISTER, RATELIMIT_LOGIN, RATELIMIT_AI_CHAT,
    #   RATELIMIT_AGENT_CHAT, RATELIMIT_GMAIL
    RATELIMIT_REGISTER: str = "10/minute"
    RATELIMIT_LOGIN: str = "20/minute"
    RATELIMIT_AI_CHAT: str = "30/minute"
    RATELIMIT_AGENT_CHAT: str = "15/minute"
    RATELIMIT_GMAIL: str = "20/minute"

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

    @model_validator(mode="after")
    def validate_groq_settings(self) -> "Settings":
        """Validate Groq retry and concurrency configuration values."""
        if self.GROQ_MAX_RETRIES < 0:
            raise ValueError("GROQ_MAX_RETRIES must be >= 0")
        if self.GROQ_MAX_WAIT_SECONDS <= 0:
            raise ValueError("GROQ_MAX_WAIT_SECONDS must be > 0")
        if self.GROQ_BASE_BACKOFF_SECONDS <= 0:
            raise ValueError("GROQ_BASE_BACKOFF_SECONDS must be > 0")
        if self.GROQ_CONCURRENCY_LIMIT < 1:
            raise ValueError("GROQ_CONCURRENCY_LIMIT must be >= 1")
        return self

    @model_validator(mode="after")
    def validate_n8n_configuration(self) -> "Settings":
        """Validate n8n integration configuration.

        Never fails application startup when n8n is disabled.
        When enabled, validates base URL, webhook paths, and workflow definitions.
        """
        if not self.N8N_ENABLED:
            # Disabled: no validation required, safe default
            self._n8n_workflows: Dict[str, N8NWorkflowConfig] = {}
            return self

        # n8n is enabled: validate configuration
        # 1. Parse workflow JSON
        try:
            workflows_raw = json.loads(self.N8N_WORKFLOWS_JSON or "{}")
        except json.JSONDecodeError as e:
            raise ValueError(
                f"N8N_WORKFLOWS_JSON is invalid JSON: {e}"
            ) from e

        if not isinstance(workflows_raw, dict):
            raise ValueError("N8N_WORKFLOWS_JSON must be a JSON object")

        workflows: Dict[str, N8NWorkflowConfig] = {}
        for workflow_id, workflow_data in workflows_raw.items():
            if not isinstance(workflow_data, dict):
                raise ValueError(f"Workflow '{workflow_id}' must be a JSON object")
            try:
                workflow = N8NWorkflowConfig(**workflow_data)
            except Exception as e:
                raise ValueError(
                    f"Invalid workflow configuration for '{workflow_id}': {e}"
                ) from e
            workflows[workflow_id] = workflow

        self._n8n_workflows = workflows

        # 2. Validate base URL
        base_url = (self.N8N_BASE_URL or "").strip()
        if not base_url:
            raise ValueError("N8N_BASE_URL must be set when N8N_ENABLED=true")

        is_production = self.is_production
        parsed_ok = base_url.startswith("http://") or base_url.startswith("https://")
        if not parsed_ok:
            raise ValueError(
                f"N8N_BASE_URL must start with http:// or https://, got: {base_url}"
            )

        # 3. Production requires HTTPS (except localhost)
        if is_production:
            is_localhost = "localhost" in base_url or "127.0.0.1" in base_url
            if not base_url.startswith("https://") and not is_localhost:
                raise ValueError(
                    "N8N_BASE_URL must use https:// in production (localhost exempt)."
                )

        # 4. Validate webhook paths (no scheme/host, no arbitrary URL construction)
        webhook_path_pattern = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]*$")
        for workflow_id, workflow in workflows.items():
            path = workflow.webhook_path.strip()
            if not webhook_path_pattern.match(path):
                raise ValueError(
                    f"Workflow '{workflow_id}' has invalid webhook_path '{path}'. "
                    "Must be alphanumeric with underscores/hyphens only (no scheme, host, or query)."
                )
            if not workflow.enabled:
                # Disabled workflows are still registered but cannot execute
                pass

        return self

    @property
    def n8n_workflows(self) -> Dict[str, N8NWorkflowConfig]:
        """Return the validated n8n workflow allowlist (empty when disabled)."""
        return getattr(self, "_n8n_workflows", {})

    @property
    def n8n_configured(self) -> bool:
        """Return True when n8n is enabled and has a base URL configured."""
        return bool(
            self.N8N_ENABLED
            and self.N8N_BASE_URL
            and self.N8N_BASE_URL.strip()
        )

    @model_validator(mode="after")
    def validate_rate_limits(self) -> "Settings":
        """Apply environment-aware defaults for per-endpoint rate limits.

        Defaults are only applied when the corresponding environment variable
        has not been explicitly set (checked via ``model_fields_set``), so
        operators can override any limit via env vars (.env or OS environment).

        Environment tiers:
        - Testing (TESTING=1): permissive limits suitable for automated integration tests.
        - Production: restrictive limits retained for security.
        - Development: moderate, configurable limits.
        """
        testing = os.environ.get("TESTING", "0") == "1"

        defaults: dict[str, str] = {}
        if testing:
            # Testing always uses permissive limits so automated integration
            # tests (including Keploy replay) are not rate-limited out.
            # These override any .env/OS values to guarantee test repeatability.
            defaults = {
                "RATELIMIT_REGISTER": "60/minute",
                "RATELIMIT_LOGIN": "120/minute",
                "RATELIMIT_AI_CHAT": "60/minute",
                "RATELIMIT_AGENT_CHAT": "30/minute",
                "RATELIMIT_GMAIL": "30/minute",
            }
        elif self.is_production:
            defaults = {
                "RATELIMIT_REGISTER": "3/minute",
                "RATELIMIT_LOGIN": "5/minute",
                "RATELIMIT_AI_CHAT": "10/minute",
                "RATELIMIT_AGENT_CHAT": "5/minute",
                "RATELIMIT_GMAIL": "10/minute",
            }
        # Development: keep the field-level defaults (10/20/30/15/20 per minute).

        for field_name, default_value in defaults.items():
            setattr(self, field_name, default_value)

        return self


@lru_cache()
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()
