"""Control Plane configuration. Environment variables only (prefix ``NEXORA_``)."""

from __future__ import annotations

from typing import Annotated

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import NoDecode

from nexora_core.settings import BaseServiceSettings

MIN_PASSWORD_LENGTH = 12
MIN_TOKEN_LENGTH = 24


class Settings(BaseServiceSettings):
    # Secrets: no defaults on purpose. A missing secret must stop the process at startup
    # instead of silently running with a guessable value.
    database_url: SecretStr

    # First-start administrator. Used ONLY when the database has no active administrator yet
    # (see identity.ensure_bootstrap_admin); afterwards the values are inert and the credentials
    # are managed through the API (rotate the password, create/revoke tokens).
    bootstrap_admin_username: str = Field(default="admin", pattern=r"^[a-z][a-z0-9._-]{2,63}$")
    bootstrap_admin_password: SecretStr | None = None
    bootstrap_admin_token: SecretStr | None = None

    cors_origins: Annotated[list[str], NoDecode] = Field(default_factory=list)
    git_sha: str = "unknown"

    # Authentication
    session_ttl_minutes: int = Field(default=480, ge=5, le=60 * 24 * 7)
    login_max_failures: int = Field(default=5, ge=3, le=50)
    login_lockout_minutes: int = Field(default=15, ge=1, le=24 * 60)

    # Job worker (runs inside the API process; safe with several replicas)
    worker_enabled: bool = True
    worker_poll_seconds: float = Field(default=2.0, ge=0.1, le=60)
    job_stale_seconds: int = Field(default=120, ge=10, le=3600)
    job_default_timeout_seconds: int = Field(default=60, ge=1, le=3600)

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        if isinstance(value, str):
            return [part.strip() for part in value.split(",") if part.strip()]
        return value

    @field_validator("bootstrap_admin_token", "bootstrap_admin_password", mode="before")
    @classmethod
    def _empty_means_unset(cls, value: object) -> object:
        # Compose/Kubernetes pass empty strings for optional secrets.
        return None if isinstance(value, str) and not value.strip() else value

    @field_validator("bootstrap_admin_token")
    @classmethod
    def _token_strength(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None and len(value.get_secret_value()) < MIN_TOKEN_LENGTH:
            raise ValueError(
                f"NEXORA_BOOTSTRAP_ADMIN_TOKEN must be at least {MIN_TOKEN_LENGTH} characters"
            )
        return value

    @field_validator("bootstrap_admin_password")
    @classmethod
    def _password_strength(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None and len(value.get_secret_value()) < MIN_PASSWORD_LENGTH:
            raise ValueError(
                f"NEXORA_BOOTSTRAP_ADMIN_PASSWORD must be at least {MIN_PASSWORD_LENGTH} characters"
            )
        return value

    @property
    def docs_enabled(self) -> bool:
        return self.environment != "production"
