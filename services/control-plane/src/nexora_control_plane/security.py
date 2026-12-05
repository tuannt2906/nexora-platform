"""Request authentication (bearer tokens) and authorisation (RBAC through the policy port)."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

import structlog
from fastapi import Depends, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from nexora_control_plane.authz import Permission, RbacPolicyDecisionPoint
from nexora_control_plane.container import Container
from nexora_control_plane.identity import Principal
from nexora_core.errors import ForbiddenError, UnauthorizedError
from nexora_modules.governance.models import PolicyRequest

_bearer = HTTPBearer(auto_error=False)


def get_container(request: Request) -> Container:
    container: Container = request.app.state.container
    return container


def authenticate(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),  # noqa: B008
    container: Container = Depends(get_container),  # noqa: B008
) -> Principal:
    """Resolve the bearer token to a principal (401 otherwise). Runs in the thread pool."""
    if credentials is None:
        raise UnauthorizedError("missing or invalid bearer token")
    principal = container.identity.resolve_token(credentials.credentials)
    if principal is None:
        raise UnauthorizedError("missing or invalid bearer token")
    request.state.principal = principal
    structlog.contextvars.bind_contextvars(actor=principal.subject)
    return principal


def require(permission: Permission) -> Callable[..., Awaitable[Principal]]:
    """Dependency factory: the caller must be authenticated AND hold ``permission``."""

    async def dependency(
        request: Request,
        principal: Principal = Depends(authenticate),  # noqa: B008
        container: Container = Depends(get_container),  # noqa: B008
    ) -> Principal:
        pdp = RbacPolicyDecisionPoint({principal.subject: principal.role})
        decision = await pdp.decide(
            PolicyRequest(
                subject=principal.subject, action=permission.value, resource=request.url.path
            )
        )
        if not decision.allowed:
            await run_in_threadpool(
                container.repository.audit,
                principal.subject,
                "access.denied",
                request.url.path,
                {"permission": permission.value, "method": request.method},
            )
            raise ForbiddenError(
                f"permission '{permission.value}' is required",
                details={"permission": permission.value},
            )
        return principal

    return dependency
