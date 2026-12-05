"""Login, logout, current identity and own-password change."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Response

from nexora_control_plane.authz import ROLE_PERMISSIONS
from nexora_control_plane.container import Container
from nexora_control_plane.identity import Principal
from nexora_control_plane.schemas import (
    LoginRequest,
    LoginResponse,
    MeOut,
    PasswordChange,
    UserOut,
)
from nexora_control_plane.security import authenticate, get_container
from nexora_core.errors import UnauthorizedError, ValidationFailedError

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


@router.post(
    "/login", response_model=LoginResponse, summary="Exchange credentials for a session token"
)
def login(body: LoginRequest, container: Container = Depends(get_container)) -> LoginResponse:  # noqa: B008
    settings = container.settings
    user = container.identity.authenticate_password(
        body.username,
        body.password,
        max_failures=settings.login_max_failures,
        lockout_minutes=settings.login_lockout_minutes,
    )
    if user is None:  # one answer for unknown user, wrong password, inactive and locked accounts
        raise UnauthorizedError("invalid credentials")
    token, row = container.identity.create_session(user, ttl_minutes=settings.session_ttl_minutes)
    assert row.expires_at is not None  # sessions always expire
    return LoginResponse(token=token, expires_at=row.expires_at, user=UserOut.model_validate(user))


@router.post("/logout", status_code=204, summary="Revoke the current session token")
def logout(
    principal: Principal = Depends(authenticate),  # noqa: B008
    container: Container = Depends(get_container),  # noqa: B008
) -> Response:
    if principal.kind != "session":
        raise ValidationFailedError("service tokens are revoked with DELETE /api/v1/tokens/{id}")
    container.identity.revoke_session(principal.token_id, actor=principal.subject)
    return Response(status_code=204)


@router.get("/me", response_model=MeOut, summary="Who am I and what may I do")
def me(principal: Principal = Depends(authenticate)) -> MeOut:  # noqa: B008
    return MeOut(
        subject=principal.subject,
        kind=principal.kind,
        role=principal.role,
        username=principal.username,
        permissions=sorted(p.value for p in ROLE_PERMISSIONS[principal.role]),
    )


@router.post("/password", status_code=204, summary="Change my password (ends my other sessions)")
def change_password(
    body: PasswordChange,
    principal: Principal = Depends(authenticate),  # noqa: B008
    container: Container = Depends(get_container),  # noqa: B008
) -> Response:
    container.identity.change_own_password(principal, body.current_password, body.new_password)
    return Response(status_code=204)
