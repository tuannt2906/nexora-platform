"""Engine connection registry, live health probing and the audit log."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, Query, Response
from fastapi.concurrency import run_in_threadpool

from nexora_control_plane.authz import Permission
from nexora_control_plane.container import Container
from nexora_control_plane.db import AuditEventRow, ConnectionRow
from nexora_control_plane.identity import Principal
from nexora_control_plane.probing import probe_connection
from nexora_control_plane.schemas import (
    AuditEventOut,
    ConnectionCreate,
    ConnectionHealth,
    ConnectionOut,
    ConnectionUpdate,
)
from nexora_control_plane.security import get_container, require

router = APIRouter(prefix="/api/v1", tags=["connections"])


@router.get("/connections", response_model=list[ConnectionOut])
def list_connections(
    response: Response,
    limit: int = Query(default=200, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    container: Container = Depends(get_container),  # noqa: B008
    _: Principal = Depends(require(Permission.CONNECTIONS_READ)),  # noqa: B008
) -> list[ConnectionRow]:
    page = container.repository.list_connections(limit=limit, offset=offset)
    response.headers["X-Total-Count"] = str(page.total)
    return page.items


@router.post("/connections", response_model=ConnectionOut, status_code=201)
def create_connection(
    body: ConnectionCreate,
    container: Container = Depends(get_container),  # noqa: B008
    principal: Principal = Depends(require(Permission.CONNECTIONS_WRITE)),  # noqa: B008
) -> ConnectionRow:
    container.registry.descriptor(body.kind)  # 404 if no adapter handles this engine kind
    return container.repository.create_connection(body.to_spec(), actor=principal.subject)


@router.get("/connections/{name}", response_model=ConnectionOut)
def get_connection(
    name: str,
    container: Container = Depends(get_container),  # noqa: B008
    _: Principal = Depends(require(Permission.CONNECTIONS_READ)),  # noqa: B008
) -> ConnectionRow:
    return container.repository.get_connection(name)


@router.patch("/connections/{name}", response_model=ConnectionOut)
def update_connection(
    name: str,
    body: ConnectionUpdate,
    container: Container = Depends(get_container),  # noqa: B008
    principal: Principal = Depends(require(Permission.CONNECTIONS_WRITE)),  # noqa: B008
) -> ConnectionRow:
    return container.repository.update_connection(
        name,
        actor=principal.subject,
        endpoint=body.endpoint,
        secret_ref=body.secret_ref,
        clear_secret_ref=body.clear_secret_ref,
        options=body.options,
    )


@router.delete("/connections/{name}", status_code=204)
def delete_connection(
    name: str,
    container: Container = Depends(get_container),  # noqa: B008
    principal: Principal = Depends(require(Permission.CONNECTIONS_WRITE)),  # noqa: B008
) -> Response:
    container.repository.delete_connection(name, actor=principal.subject)
    return Response(status_code=204)


@router.get("/connections/{name}/health", response_model=ConnectionHealth)
async def connection_health(
    name: str,
    container: Container = Depends(get_container),  # noqa: B008
    _: Principal = Depends(require(Permission.CONNECTIONS_PROBE)),  # noqa: B008
) -> ConnectionHealth:
    row = await run_in_threadpool(container.repository.get_connection, name)
    return await probe_connection(container.registry, row)


@router.get("/health/connections", response_model=list[ConnectionHealth])
async def all_connection_health(
    container: Container = Depends(get_container),  # noqa: B008
    _: Principal = Depends(require(Permission.CONNECTIONS_PROBE)),  # noqa: B008
) -> list[ConnectionHealth]:
    page = await run_in_threadpool(container.repository.list_connections, limit=500)
    return list(
        await asyncio.gather(*(probe_connection(container.registry, r) for r in page.items))
    )


@router.get("/audit-events", response_model=list[AuditEventOut])
def audit_events(
    response: Response,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    actor: str | None = Query(default=None, max_length=128),
    action: str | None = Query(default=None, max_length=64),
    container: Container = Depends(get_container),  # noqa: B008
    _: Principal = Depends(require(Permission.AUDIT_READ)),  # noqa: B008
) -> list[AuditEventRow]:
    page = container.repository.list_audit_events(
        limit=limit, offset=offset, actor=actor, action=action
    )
    response.headers["X-Total-Count"] = str(page.total)
    return page.items
