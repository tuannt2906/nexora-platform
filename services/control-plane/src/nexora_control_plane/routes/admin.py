"""User and service-token administration (administrators only)."""

from __future__ import annotations

import uuid
from datetime import timedelta

from fastapi import APIRouter, Depends, Query, Response

from nexora_control_plane.authz import Permission
from nexora_control_plane.container import Container
from nexora_control_plane.db import AccessTokenRow, UserRow, now_utc
from nexora_control_plane.identity import Principal
from nexora_control_plane.schemas import (
    TokenCreate,
    TokenCreated,
    TokenOut,
    UserCreate,
    UserOut,
    UserUpdate,
)
from nexora_control_plane.security import get_container, require

router = APIRouter(prefix="/api/v1", tags=["administration"])


@router.get("/users", response_model=list[UserOut])
def list_users(
    response: Response,
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    container: Container = Depends(get_container),  # noqa: B008
    _: Principal = Depends(require(Permission.USERS_MANAGE)),  # noqa: B008
) -> list[UserRow]:
    page = container.identity.list_users(limit=limit, offset=offset)
    response.headers["X-Total-Count"] = str(page.total)
    return page.items


@router.post("/users", response_model=UserOut, status_code=201)
def create_user(
    body: UserCreate,
    container: Container = Depends(get_container),  # noqa: B008
    principal: Principal = Depends(require(Permission.USERS_MANAGE)),  # noqa: B008
) -> UserRow:
    return container.identity.create_user(
        username=body.username,
        password=body.password,
        role=body.role,
        display_name=body.display_name,
        actor=principal.subject,
    )


@router.get("/users/{username}", response_model=UserOut)
def get_user(
    username: str,
    container: Container = Depends(get_container),  # noqa: B008
    _: Principal = Depends(require(Permission.USERS_MANAGE)),  # noqa: B008
) -> UserRow:
    return container.identity.get_user(username)


@router.patch("/users/{username}", response_model=UserOut)
def update_user(
    username: str,
    body: UserUpdate,
    container: Container = Depends(get_container),  # noqa: B008
    principal: Principal = Depends(require(Permission.USERS_MANAGE)),  # noqa: B008
) -> UserRow:
    return container.identity.update_user(
        username,
        actor=principal.subject,
        role=body.role,
        is_active=body.is_active,
        display_name=body.display_name,
        new_password=body.new_password,
    )


@router.get("/tokens", response_model=list[TokenOut])
def list_tokens(
    response: Response,
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    container: Container = Depends(get_container),  # noqa: B008
    _: Principal = Depends(require(Permission.TOKENS_MANAGE)),  # noqa: B008
) -> list[AccessTokenRow]:
    page = container.identity.list_service_tokens(limit=limit, offset=offset)
    response.headers["X-Total-Count"] = str(page.total)
    return page.items


@router.post("/tokens", response_model=TokenCreated, status_code=201)
def create_token(
    body: TokenCreate,
    container: Container = Depends(get_container),  # noqa: B008
    principal: Principal = Depends(require(Permission.TOKENS_MANAGE)),  # noqa: B008
) -> TokenCreated:
    expires = now_utc() + timedelta(days=body.expires_in_days) if body.expires_in_days else None
    plain, row = container.identity.create_service_token(
        name=body.name, role=body.role, expires_at=expires, actor=principal.subject
    )
    return TokenCreated(**TokenOut.model_validate(row).model_dump(), token=plain)


@router.delete("/tokens/{token_id}", status_code=204)
def revoke_token(
    token_id: uuid.UUID,
    container: Container = Depends(get_container),  # noqa: B008
    principal: Principal = Depends(require(Permission.TOKENS_MANAGE)),  # noqa: B008
) -> Response:
    container.identity.revoke_service_token(token_id, actor=principal.subject)
    return Response(status_code=204)
