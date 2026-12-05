"""Data asset catalog: what exists on which registered connection, who owns it, how it is tagged."""

from __future__ import annotations

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from nexora_control_plane.db import CatalogAssetRow, ConnectionRow, Page, Repository, now_utc
from nexora_core.errors import ConflictError, NotFoundError, ValidationFailedError


def _like_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


class CatalogRepository:
    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self._sessions = sessions

    @staticmethod
    def _require_connection(session: Session, connection_name: str | None) -> None:
        if connection_name is None:
            return
        exists = session.scalar(
            select(func.count())
            .select_from(ConnectionRow)
            .where(ConnectionRow.name == connection_name)
        )
        if not exists:
            raise ValidationFailedError(
                f"connection '{connection_name}' does not exist",
                details={"field": "connection"},
            )

    def create_asset(
        self,
        *,
        name: str,
        kind: str,
        connection_name: str | None,
        description: str | None,
        owner: str | None,
        tags: list[str],
        actor: str,
    ) -> CatalogAssetRow:
        row = CatalogAssetRow(
            name=name,
            kind=kind,
            connection_name=connection_name,
            description=description,
            owner=owner,
            tags=sorted(set(tags)),
            created_by=actor,
        )
        try:
            with self._sessions() as session, session.begin():
                self._require_connection(session, connection_name)
                session.add(row)
                session.flush()
                Repository.audit_in(session, actor, "asset.created", name, {"kind": kind})
        except IntegrityError:
            raise ConflictError(f"asset '{name}' already exists") from None
        return row

    def get_asset(self, name: str) -> CatalogAssetRow:
        with self._sessions() as session:
            row = session.scalars(
                select(CatalogAssetRow).where(CatalogAssetRow.name == name)
            ).first()
        if row is None:
            raise NotFoundError(f"asset '{name}' not found")
        return row

    def list_assets(
        self,
        *,
        q: str | None = None,
        kind: str | None = None,
        connection_name: str | None = None,
        tag: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> Page[CatalogAssetRow]:
        stmt = select(CatalogAssetRow)
        if kind:
            stmt = stmt.where(CatalogAssetRow.kind == kind)
        if connection_name:
            stmt = stmt.where(CatalogAssetRow.connection_name == connection_name)
        if q:
            pattern = f"%{_like_escape(q.lower())}%"
            stmt = stmt.where(
                or_(
                    func.lower(CatalogAssetRow.name).like(pattern, escape="\\"),
                    func.lower(func.coalesce(CatalogAssetRow.description, "")).like(
                        pattern, escape="\\"
                    ),
                )
            )
        stmt = stmt.order_by(CatalogAssetRow.name)
        with self._sessions() as session:
            if tag:
                # JSON array membership is not portable across PostgreSQL/SQLite: filter in Python
                matching = [r for r in session.scalars(stmt) if tag in r.tags]
                return Page(matching[offset : offset + limit], len(matching))
            total = session.scalar(select(func.count()).select_from(stmt.subquery())) or 0
            return Page(list(session.scalars(stmt.limit(limit).offset(offset))), total)

    def update_asset(
        self,
        name: str,
        *,
        actor: str,
        description: str | None = None,
        owner: str | None = None,
        tags: list[str] | None = None,
        connection_name: str | None = None,
        clear_connection: bool = False,
    ) -> CatalogAssetRow:
        with self._sessions() as session, session.begin():
            row = session.scalars(
                select(CatalogAssetRow).where(CatalogAssetRow.name == name)
            ).first()
            if row is None:
                raise NotFoundError(f"asset '{name}' not found")
            changed: list[str] = []
            if description is not None and description != row.description:
                row.description = description
                changed.append("description")
            if owner is not None and owner != row.owner:
                row.owner = owner
                changed.append("owner")
            if tags is not None and sorted(set(tags)) != row.tags:
                row.tags = sorted(set(tags))
                changed.append("tags")
            if clear_connection and row.connection_name is not None:
                row.connection_name = None
                changed.append("connection")
            elif connection_name is not None and connection_name != row.connection_name:
                self._require_connection(session, connection_name)
                row.connection_name = connection_name
                changed.append("connection")
            if changed:
                row.updated_at = now_utc()
                Repository.audit_in(session, actor, "asset.updated", name, {"fields": changed})
            session.flush()
            return row

    def delete_asset(self, name: str, *, actor: str) -> None:
        with self._sessions() as session, session.begin():
            row = session.scalars(
                select(CatalogAssetRow).where(CatalogAssetRow.name == name)
            ).first()
            if row is None:
                raise NotFoundError(f"asset '{name}' not found")
            session.delete(row)
            Repository.audit_in(session, actor, "asset.deleted", name, {"kind": row.kind})
