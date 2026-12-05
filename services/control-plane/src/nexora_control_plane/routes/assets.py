"""Data asset catalog."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Response

from nexora_control_plane.authz import Permission
from nexora_control_plane.container import Container
from nexora_control_plane.db import CatalogAssetRow
from nexora_control_plane.identity import Principal
from nexora_control_plane.schemas import AssetCreate, AssetKind, AssetOut, AssetUpdate
from nexora_control_plane.security import get_container, require

router = APIRouter(prefix="/api/v1/catalog/assets", tags=["catalog"])


def _out(row: CatalogAssetRow) -> AssetOut:
    return AssetOut(
        id=row.id,
        name=row.name,
        kind=row.kind,
        connection=row.connection_name,
        description=row.description,
        owner=row.owner,
        tags=list(row.tags),
        created_by=row.created_by,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


@router.get("", response_model=list[AssetOut], summary="Search assets")
def list_assets(
    response: Response,
    q: str | None = Query(
        default=None, max_length=100, description="substring of name/description"
    ),
    kind: AssetKind | None = None,
    connection: str | None = Query(default=None, max_length=63),
    tag: str | None = Query(default=None, max_length=32),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    container: Container = Depends(get_container),  # noqa: B008
    _: Principal = Depends(require(Permission.CATALOG_READ)),  # noqa: B008
) -> list[AssetOut]:
    page = container.catalog.list_assets(
        q=q, kind=kind, connection_name=connection, tag=tag, limit=limit, offset=offset
    )
    response.headers["X-Total-Count"] = str(page.total)
    return [_out(r) for r in page.items]


@router.post("", response_model=AssetOut, status_code=201)
def create_asset(
    body: AssetCreate,
    container: Container = Depends(get_container),  # noqa: B008
    principal: Principal = Depends(require(Permission.CATALOG_WRITE)),  # noqa: B008
) -> AssetOut:
    row = container.catalog.create_asset(
        name=body.name,
        kind=body.kind,
        connection_name=body.connection,
        description=body.description,
        owner=body.owner,
        tags=list(body.tags),
        actor=principal.subject,
    )
    return _out(row)


@router.get("/{name}", response_model=AssetOut)
def get_asset(
    name: str,
    container: Container = Depends(get_container),  # noqa: B008
    _: Principal = Depends(require(Permission.CATALOG_READ)),  # noqa: B008
) -> AssetOut:
    return _out(container.catalog.get_asset(name))


@router.patch("/{name}", response_model=AssetOut)
def update_asset(
    name: str,
    body: AssetUpdate,
    container: Container = Depends(get_container),  # noqa: B008
    principal: Principal = Depends(require(Permission.CATALOG_WRITE)),  # noqa: B008
) -> AssetOut:
    row = container.catalog.update_asset(
        name,
        actor=principal.subject,
        description=body.description,
        owner=body.owner,
        tags=list(body.tags) if body.tags is not None else None,
        connection_name=body.connection,
        clear_connection=body.clear_connection,
    )
    return _out(row)


@router.delete("/{name}", status_code=204)
def delete_asset(
    name: str,
    container: Container = Depends(get_container),  # noqa: B008
    principal: Principal = Depends(require(Permission.CATALOG_WRITE)),  # noqa: B008
) -> Response:
    container.catalog.delete_asset(name, actor=principal.subject)
    return Response(status_code=204)
