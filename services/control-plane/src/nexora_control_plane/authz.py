"""Roles, permissions and the RBAC policy decision point.

Authorisation goes through the governance module's :class:`PolicyDecisionPoint` port: the
control plane supplies the implementation (``RbacPolicyDecisionPoint``), the routes only ask
``decide(subject, action, resource)``. The default answer is DENY.
"""

from __future__ import annotations

import enum
from collections.abc import Mapping

from nexora_modules.governance.models import Decision, PolicyRequest


class Role(enum.StrEnum):
    VIEWER = "viewer"  # read-only access to the platform
    OPERATOR = "operator"  # day-to-day operation: connections, catalog, jobs
    AUDITOR = "auditor"  # viewer + audit log
    ADMIN = "admin"  # everything, incl. users and tokens


class Permission(enum.StrEnum):
    PLATFORM_READ = "platform:read"
    CONNECTIONS_READ = "connections:read"
    CONNECTIONS_WRITE = "connections:write"
    CONNECTIONS_PROBE = "connections:probe"
    CATALOG_READ = "catalog:read"
    CATALOG_WRITE = "catalog:write"
    JOBS_READ = "jobs:read"
    JOBS_SUBMIT = "jobs:submit"
    JOBS_CANCEL = "jobs:cancel"
    AUDIT_READ = "audit:read"
    USERS_MANAGE = "users:manage"
    TOKENS_MANAGE = "tokens:manage"


_READ = frozenset(
    {
        Permission.PLATFORM_READ,
        Permission.CONNECTIONS_READ,
        Permission.CATALOG_READ,
        Permission.JOBS_READ,
    }
)
_OPERATE = _READ | {
    Permission.CONNECTIONS_WRITE,
    Permission.CONNECTIONS_PROBE,
    Permission.CATALOG_WRITE,
    Permission.JOBS_SUBMIT,
    Permission.JOBS_CANCEL,
}

ROLE_PERMISSIONS: Mapping[Role, frozenset[Permission]] = {
    Role.VIEWER: _READ,
    Role.OPERATOR: _OPERATE,
    Role.AUDITOR: _READ | {Permission.AUDIT_READ},
    Role.ADMIN: frozenset(Permission),
}


class RbacPolicyDecisionPoint:
    """Evaluates role-based permissions for subjects whose role is already authenticated."""

    def __init__(self, roles: Mapping[str, Role]) -> None:
        self._roles = dict(roles)

    async def decide(self, request: PolicyRequest) -> Decision:
        role = self._roles.get(request.subject)
        if role is None:
            return Decision(allowed=False, reason="unknown subject (default deny)")
        try:
            permission = Permission(request.action)
        except ValueError:
            return Decision(allowed=False, reason=f"unknown permission '{request.action}'")
        if permission in ROLE_PERMISSIONS[role]:
            return Decision(allowed=True, reason=f"role '{role.value}' grants '{permission.value}'")
        return Decision(allowed=False, reason=f"role '{role.value}' lacks '{permission.value}'")
