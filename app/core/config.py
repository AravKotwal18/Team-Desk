"""Environment-based application configuration using Pydantic Settings."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables or a local .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app_name: str = "TeamDesk API"
    app_env: Literal["development", "testing", "production"] = "development"
    app_debug: bool = False
    api_v1_prefix: str = "/api/v1"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"

    database_url: str = "sqlite:///./teamdesk.db"

    # No hardcoded production secret. JWT_SECRET_KEY must be supplied via environment
    # or .env when authentication endpoints are used.
    jwt_secret_key: SecretStr | None = None
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = Field(default=60, ge=1, le=10080)

    max_request_body_bytes: int = Field(default=1_048_576, ge=1024)

    @field_validator("api_v1_prefix")
    @classmethod
    def normalize_prefix(cls, value: str) -> str:
        prefix = value.strip()
        if not prefix.startswith("/"):
            prefix = f"/{prefix}"
        return prefix.rstrip("/") or "/api/v1"

    def require_jwt_secret(self) -> str:
        """Return the configured JWT secret or raise ValueError if missing/too short."""
        if self.jwt_secret_key is None:
            raise ValueError(
                "JWT_SECRET_KEY is not configured. Set it in your environment or .env file."
            )
        secret = self.jwt_secret_key.get_secret_value().strip()
        if len(secret) < 32 or secret.startswith("REPLACE_WITH_"):
            raise ValueError(
                "JWT_SECRET_KEY must be a non-placeholder secret at least 32 characters long."
            )
        return secret


@lru_cache
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()
