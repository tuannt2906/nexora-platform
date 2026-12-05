"""Response models of the Control Plane API as seen by SDK users.

``extra="ignore"``: the server may add fields in a minor version without breaking clients.
Removing/renaming a field is a breaking change caught by the OpenAPI contract tests.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict


class _Model(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)


class PlatformInfo(_Model):
    name: str
    version: str
    environment: str
    git_sha: str


class Adapter(_Model):
    kind: str
    display_name: str
    maturity: str
    capabilities: list[str]
    contract_doc: str


class AcceptanceCriterion(_Model):
    id: str
    criterion: str
    status: str
    evidence: str | None = None


class Module(_Model):
    id: str
    title: str
    maturity: str
    summary: str
    responsibilities: list[str]
    public_interfaces: list[str]
    depends_on: list[str]
    engines: list[str]
    acceptance: list[AcceptanceCriterion]


class Connection(_Model):
    name: str
    kind: str
    endpoint: str
    secret_ref: str | None
    options: dict[str, str]
    created_at: datetime
    updated_at: datetime | None = None
    created_by: str | None = None


class Health(_Model):
    state: str
    detail: str
    latency_ms: float | None
    checked_at: datetime


class ConnectionHealth(_Model):
    name: str
    kind: str
    maturity: str
    health: Health


class AuditEvent(_Model):
    occurred_at: datetime
    actor: str
    action: str
    target: str
    detail: dict[str, Any]
    request_id: str | None = None


class User(_Model):
    username: str
    display_name: str | None
    role: str
    is_active: bool
    created_at: datetime
    last_login_at: datetime | None


class Session(_Model):
    token: str
    expires_at: datetime
    user: User


class Me(_Model):
    subject: str
    kind: str
    role: str
    username: str | None
    permissions: list[str]


class Token(_Model):
    id: str
    name: str | None
    role: str | None
    created_by: str
    created_at: datetime
    expires_at: datetime | None
    revoked_at: datetime | None
    last_used_at: datetime | None


class CreatedToken(Token):
    token: str


class Asset(_Model):
    id: str
    name: str
    kind: str
    connection: str | None
    description: str | None
    owner: str | None
    tags: list[str]
    created_by: str
    created_at: datetime
    updated_at: datetime


class JobType(_Model):
    name: str
    description: str


class Job(_Model):
    id: str
    type: str
    status: str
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
    retry_of: str | None

    @property
    def is_finished(self) -> bool:
        return self.status in {"succeeded", "failed", "cancelled"}
