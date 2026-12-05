"""Persistence: SQLAlchemy models + repository. Portable across PostgreSQL and SQLite."""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Generic, TypeVar

import structlog
from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Engine,
    ForeignKey,
    Integer,
    String,
    Uuid,
    create_engine,
    event,
    func,
    select,
)
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.types import TypeDecorator

from nexora_core.engines import ConnectionSpec, EngineKind
from nexora_core.errors import ConflictError, NotFoundError


class UtcDateTime(TypeDecorator[datetime]):
    """Timezone-aware UTC datetimes on every backend (SQLite drops tzinfo)."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Any) -> datetime | None:
        if value is not None and value.tzinfo is None:
            raise ValueError("naive datetime rejected; use timezone-aware UTC")
        return value.astimezone(UTC) if value is not None else None

    def process_result_value(self, value: datetime | None, dialect: Any) -> datetime | None:
        if value is not None and value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value


T = TypeVar("T")


@dataclass(frozen=True)
class Page(Generic[T]):
    items: list[T]
    total: int


def now_utc() -> datetime:
    return datetime.now(UTC)


def _now() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    pass


class ConnectionRow(Base):
    __tablename__ = "engine_connections"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(63), unique=True, nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    endpoint: Mapped[str] = mapped_column(String(2048), nullable=False)
    secret_ref: Mapped[str | None] = mapped_column(String(512), nullable=True)
    options: Mapped[dict[str, str]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False, default=_now)
    updated_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(128), nullable=True)

    def to_spec(self) -> ConnectionSpec:
        return ConnectionSpec(
            kind=EngineKind(self.kind),
            name=self.name,
            endpoint=self.endpoint,
            secret_ref=self.secret_ref,
            options=dict(self.options),
        )


class AuditEventRow(Base):
    __tablename__ = "audit_events"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    occurred_at: Mapped[datetime] = mapped_column(
        UtcDateTime, nullable=False, default=_now, index=True
    )
    actor: Mapped[str] = mapped_column(String(128), nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    target: Mapped[str] = mapped_column(String(128), nullable=False)
    detail: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    request_id: Mapped[str | None] = mapped_column(String(64), nullable=True)


class UserRow(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    username: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    display_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    failed_logins: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False, default=_now)
    last_login_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    password_changed_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)


class AccessTokenRow(Base):
    """Session and service tokens. Only the SHA-256 of a token is stored, never the token."""

    __tablename__ = "access_tokens"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)  # session | service
    name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True
    )
    role: Mapped[str | None] = mapped_column(String(16), nullable=True)  # service tokens only
    created_by: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False, default=_now)
    expires_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    last_used_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)


class CatalogAssetRow(Base):
    __tablename__ = "catalog_assets"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    connection_name: Mapped[str | None] = mapped_column(String(63), nullable=True, index=True)
    description: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    owner: Mapped[str | None] = mapped_column(String(128), nullable=True)
    tags: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    created_by: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False, default=_now)
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False, default=_now)


class JobRow(Base):
    __tablename__ = "jobs"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    error: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    requested_by: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        UtcDateTime, nullable=False, default=_now, index=True
    )
    started_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    timeout_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=60)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    worker_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    heartbeat_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    retry_of: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)


def create_db_engine(url: str) -> Engine:
    """Create an engine.

    PostgreSQL gets a real pool. SQLite (development and tests only) is configured so several
    threads can use it safely: file databases use WAL, a busy timeout and ``BEGIN IMMEDIATE`` so
    writers queue instead of failing; ``:memory:`` shares ONE connection and must only be used from
    a single thread.
    """
    parsed = make_url(url)
    if parsed.get_backend_name() != "sqlite":
        return create_engine(url, pool_pre_ping=True, pool_size=5, max_overflow=5)
    if parsed.database in (None, "", ":memory:"):
        return create_engine(url, connect_args={"check_same_thread": False}, poolclass=StaticPool)
    engine = create_engine(url, connect_args={"check_same_thread": False, "timeout": 30})

    @event.listens_for(engine, "connect")
    def _configure(dbapi_connection: Any, _record: Any) -> None:
        dbapi_connection.isolation_level = None  # we emit BEGIN ourselves (below)
        dbapi_connection.execute("PRAGMA journal_mode=WAL")
        dbapi_connection.execute("PRAGMA busy_timeout=30000")

    @event.listens_for(engine, "begin")
    def _begin(connection: Any) -> None:
        connection.exec_driver_sql("BEGIN IMMEDIATE")

    return engine


class Repository:
    """Connections and audit log. Each method is one transaction.

    Other aggregates (identity, catalog, jobs) have their own repository modules and share the
    session factory exposed as :attr:`sessions`.
    """

    def __init__(self, engine: Engine) -> None:
        self._engine = engine
        self.sessions = sessionmaker(engine, expire_on_commit=False)

    def ping(self) -> None:
        with self.sessions() as session:
            session.execute(select(1))

    # ------------------------------------------------------------------ audit

    @staticmethod
    def audit_in(
        session: Session, actor: str, action: str, target: str, detail: Mapping[str, Any]
    ) -> None:
        """Add an audit row to an existing transaction (same commit as the change it records)."""
        request_id = structlog.contextvars.get_contextvars().get("request_id")
        session.add(
            AuditEventRow(
                actor=actor,
                action=action,
                target=target,
                detail=dict(detail),
                request_id=str(request_id) if request_id else None,
            )
        )

    def audit(self, actor: str, action: str, target: str, detail: Mapping[str, Any]) -> None:
        """Record an event that has no other state change (login, denial, ...)."""
        with self.sessions() as session, session.begin():
            self.audit_in(session, actor, action, target, detail)

    def list_audit_events(
        self,
        *,
        limit: int = 100,
        offset: int = 0,
        actor: str | None = None,
        action: str | None = None,
    ) -> Page[AuditEventRow]:
        stmt = select(AuditEventRow)
        if actor:
            stmt = stmt.where(AuditEventRow.actor == actor)
        if action:
            stmt = stmt.where(AuditEventRow.action == action)
        with self.sessions() as session:
            total = session.scalar(select(func.count()).select_from(stmt.subquery())) or 0
            rows = session.scalars(
                stmt.order_by(AuditEventRow.occurred_at.desc(), AuditEventRow.id)
                .limit(limit)
                .offset(offset)
            )
            return Page(list(rows), total)

    # ------------------------------------------------------------ connections

    def create_connection(self, spec: ConnectionSpec, *, actor: str) -> ConnectionRow:
        row = ConnectionRow(
            name=spec.name,
            kind=spec.kind.value,
            endpoint=spec.endpoint,
            secret_ref=spec.secret_ref,
            options=dict(spec.options),
            created_by=actor,
        )
        try:
            with self.sessions() as session, session.begin():
                session.add(row)
                session.flush()
                self.audit_in(
                    session,
                    actor,
                    "connection.created",
                    spec.name,
                    {"kind": spec.kind.value, "endpoint": spec.endpoint},
                )
        except IntegrityError:
            raise ConflictError(f"connection '{spec.name}' already exists") from None
        return row

    def update_connection(
        self,
        name: str,
        *,
        actor: str,
        endpoint: str | None = None,
        secret_ref: str | None = None,
        clear_secret_ref: bool = False,
        options: Mapping[str, str] | None = None,
    ) -> ConnectionRow:
        with self.sessions() as session, session.begin():
            row = session.scalars(select(ConnectionRow).where(ConnectionRow.name == name)).first()
            if row is None:
                raise NotFoundError(f"connection '{name}' not found")
            changed: list[str] = []
            if endpoint is not None and endpoint != row.endpoint:
                row.endpoint = endpoint
                changed.append("endpoint")
            if clear_secret_ref and row.secret_ref is not None:
                row.secret_ref = None
                changed.append("secret_ref")
            elif secret_ref is not None and secret_ref != row.secret_ref:
                row.secret_ref = secret_ref
                changed.append("secret_ref")
            if options is not None and dict(options) != dict(row.options):
                row.options = dict(options)
                changed.append("options")
            if changed:
                row.updated_at = now_utc()
                # field NAMES only: never log endpoints/secret references of the previous value
                self.audit_in(session, actor, "connection.updated", name, {"fields": changed})
            session.flush()
            return row

    def list_connections(self, *, limit: int = 200, offset: int = 0) -> Page[ConnectionRow]:
        with self.sessions() as session:
            total = session.scalar(select(func.count()).select_from(ConnectionRow)) or 0
            rows = session.scalars(
                select(ConnectionRow).order_by(ConnectionRow.name).limit(limit).offset(offset)
            )
            return Page(list(rows), total)

    def get_connection(self, name: str) -> ConnectionRow:
        with self.sessions() as session:
            row = session.scalars(select(ConnectionRow).where(ConnectionRow.name == name)).first()
        if row is None:
            raise NotFoundError(f"connection '{name}' not found")
        return row

    def delete_connection(self, name: str, *, actor: str) -> None:
        with self.sessions() as session, session.begin():
            row = session.scalars(select(ConnectionRow).where(ConnectionRow.name == name)).first()
            if row is None:
                raise NotFoundError(f"connection '{name}' not found")
            referenced = session.scalar(
                select(func.count())
                .select_from(CatalogAssetRow)
                .where(CatalogAssetRow.connection_name == name)
            )
            if referenced:
                raise ConflictError(
                    f"connection '{name}' is referenced by {referenced} catalog asset(s)",
                    details={"assets": referenced},
                )
            session.delete(row)
            self.audit_in(session, actor, "connection.deleted", name, {"kind": row.kind})
