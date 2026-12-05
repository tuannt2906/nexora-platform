"""Public API schemas (the HTTP contract). Changing these changes contracts/openapi/*.json."""

from __future__ import annotations

import ipaddress
import re
import uuid
from datetime import datetime
from typing import Annotated, Any, Literal
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, field_validator

from nexora_control_plane.authz import Role
from nexora_core.engines import ConnectionSpec, EngineKind, HealthReport

_BLOCKED_HOSTS = {"metadata.google.internal", "metadata"}
_NAME_RE = r"^[a-z0-9]([-a-z0-9]*[a-z0-9])?$"
# Absolute path only: no authority/userinfo tricks (`@`), query, fragment or whitespace.
PROBE_PATH_RE = re.compile(r"^/(?!/)[A-Za-z0-9._~%:/-]*$")


def validate_endpoint(endpoint: str) -> str:
    """Reject endpoints the control plane must never probe (SSRF hardening).

    Only plain ``host:port`` and ``http(s)://`` endpoints are accepted; link-local/metadata
    addresses are blocked. Private addresses and cluster-internal DNS names ARE allowed,
    because engines legitimately live there; access is already gated by the API token.
    """
    value = endpoint.strip()
    if "://" in value:
        scheme = value.split("://", 1)[0].lower()
        if scheme not in {"http", "https"}:
            raise ValueError("endpoint scheme must be http or https")
        parsed = urlparse(value)
        if parsed.username or parsed.password:
            raise ValueError("credentials in the endpoint are not allowed; use secret_ref")
        host = parsed.hostname
    else:
        if not re.match(r"^[A-Za-z0-9.-]+(:\d{1,5})?(,[A-Za-z0-9.-]+(:\d{1,5})?)*$", value):
            raise ValueError("endpoint must be host[:port] or an http(s) URL")
        host = value.split(",")[0].split(":")[0]
    if not host:
        raise ValueError("endpoint has no host")
    if host.lower() in _BLOCKED_HOSTS:
        raise ValueError("endpoint host is not allowed")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return value
    if ip.is_link_local or ip.is_unspecified or ip.is_multicast:
        raise ValueError("endpoint address is not allowed")
    return value


def validate_options(value: dict[str, str]) -> dict[str, str]:
    probe_path = value.get("probe_path")
    if probe_path is not None and not PROBE_PATH_RE.match(probe_path):
        raise ValueError("options.probe_path must be an absolute path such as /health")
    return value


class PlatformInfo(BaseModel):
    name: str
    version: str
    environment: str
    git_sha: str


class AdapterInfo(BaseModel):
    kind: EngineKind
    display_name: str
    maturity: str
    capabilities: list[str]
    contract_doc: str


class ConnectionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: EngineKind
    name: str = Field(min_length=1, max_length=63, pattern=_NAME_RE)
    endpoint: str = Field(min_length=1, max_length=2048)
    secret_ref: str | None = Field(
        default=None,
        max_length=512,
        description="Opaque reference to a secret in the external secret manager. Never a secret.",
    )
    options: dict[str, str] = Field(default_factory=dict, max_length=32)

    @field_validator("endpoint")
    @classmethod
    def _endpoint(cls, value: str) -> str:
        return validate_endpoint(value)

    @field_validator("options")
    @classmethod
    def _options(cls, value: dict[str, str]) -> dict[str, str]:
        return validate_options(value)

    def to_spec(self) -> ConnectionSpec:
        return ConnectionSpec(
            kind=self.kind,
            name=self.name,
            endpoint=self.endpoint,
            secret_ref=self.secret_ref,
            options=self.options,
        )


class ConnectionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    name: str
    kind: EngineKind
    endpoint: str
    secret_ref: str | None
    options: dict[str, str]
    created_at: datetime
    updated_at: datetime | None = None
    created_by: str | None = None


class ConnectionHealth(BaseModel):
    name: str
    kind: EngineKind
    maturity: str
    health: HealthReport


class AuditEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    occurred_at: datetime
    actor: str
    action: str
    target: str
    detail: dict[str, Any]
    request_id: str | None = None


class ErrorBody(BaseModel):
    code: str
    message: str
    details: dict[str, Any] = Field(default_factory=dict)


class ErrorEnvelope(BaseModel):
    error: ErrorBody


class ConnectionUpdate(BaseModel):
    """Partial update; omitted fields are left unchanged. Engine kind and name are immutable."""

    model_config = ConfigDict(extra="forbid")

    endpoint: str | None = Field(default=None, min_length=1, max_length=2048)
    secret_ref: str | None = Field(default=None, max_length=512)
    clear_secret_ref: bool = False
    options: dict[str, str] | None = Field(default=None, max_length=32)

    @field_validator("endpoint")
    @classmethod
    def _endpoint(cls, value: str | None) -> str | None:
        return validate_endpoint(value) if value is not None else None

    @field_validator("options")
    @classmethod
    def _options(cls, value: dict[str, str] | None) -> dict[str, str] | None:
        return validate_options(value) if value is not None else None


# ---------------------------------------------------------------- identity

USERNAME_RE = r"^[a-z][a-z0-9._-]{2,63}$"


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    username: str
    display_name: str | None
    role: Role
    is_active: bool
    created_at: datetime
    last_login_at: datetime | None


class LoginResponse(BaseModel):
    token: str
    expires_at: datetime
    user: UserOut


class MeOut(BaseModel):
    subject: str
    kind: str
    role: Role
    username: str | None
    permissions: list[str]


class UserCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: str = Field(pattern=USERNAME_RE)
    password: str = Field(min_length=1, max_length=256)
    role: Role
    display_name: str | None = Field(default=None, max_length=128)


class UserUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Role | None = None
    is_active: bool | None = None
    display_name: str | None = Field(default=None, max_length=128)
    new_password: str | None = Field(default=None, min_length=1, max_length=256)


class PasswordChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=1, max_length=256)


class TokenCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(pattern=USERNAME_RE)
    role: Role
    expires_in_days: int | None = Field(default=None, ge=1, le=365)


class TokenOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str | None
    role: str | None
    created_by: str
    created_at: datetime
    expires_at: datetime | None
    revoked_at: datetime | None
    last_used_at: datetime | None


class TokenCreated(TokenOut):
    token: str = Field(description="Shown ONCE. Only its SHA-256 is stored.")


# ----------------------------------------------------------------- catalog

AssetKind = Literal["table", "topic", "file", "stream", "model", "other"]
ASSET_NAME_RE = r"^[a-z0-9][a-z0-9._-]{0,127}$"
TAG_RE = r"^[a-z0-9][a-z0-9._:-]{0,31}$"
Tag = Annotated[str, Field(pattern=TAG_RE)]


class AssetCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(pattern=ASSET_NAME_RE)
    kind: AssetKind
    connection: str | None = Field(default=None, max_length=63)
    description: str | None = Field(default=None, max_length=2000)
    owner: str | None = Field(default=None, max_length=128)
    tags: list[Tag] = Field(default_factory=list, max_length=20)


class AssetUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    connection: str | None = Field(default=None, max_length=63)
    clear_connection: bool = False
    description: str | None = Field(default=None, max_length=2000)
    owner: str | None = Field(default=None, max_length=128)
    tags: list[Tag] | None = Field(default=None, max_length=20)


class AssetOut(BaseModel):
    id: uuid.UUID
    name: str
    kind: str
    connection: str | None
    description: str | None
    owner: str | None
    tags: list[str]
    created_by: str
    created_at: datetime
    updated_at: datetime


# -------------------------------------------------------------------- jobs

JobStatusName = Literal["queued", "running", "succeeded", "failed", "cancelled"]


class JobSubmit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: str = Field(min_length=1, max_length=64)
    payload: dict[str, Any] = Field(default_factory=dict)
    timeout_seconds: int | None = Field(default=None, ge=1, le=3600)
    max_attempts: int = Field(default=1, ge=1, le=5)


class JobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    type: str
    status: JobStatusName
    payload: dict[str, Any]
    result: dict[str, Any] | None
    error: str | None
    requested_by: str
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    attempts: int
    max_attempts: int
    timeout_seconds: int
    cancel_requested: bool
    retry_of: uuid.UUID | None


class JobTypeInfo(BaseModel):
    name: str
    description: str
