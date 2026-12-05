"""Users, password hashing, session and service tokens.

Security properties (each is covered by tests):

* passwords: scrypt with a per-password random salt; verified in constant time; a login for an
  unknown user costs the same as for a known one (no user enumeration by timing);
* tokens: 256 bits of randomness, only their SHA-256 is stored, shown once at creation;
* brute force: consecutive failures lock the account for a configurable time;
* sessions die on logout, expiry, deactivation of the user and password change;
* the last active administrator cannot be demoted or deactivated.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from nexora_control_plane.authz import Role
from nexora_control_plane.db import (
    AccessTokenRow,
    Page,
    Repository,
    UserRow,
    now_utc,
)
from nexora_core.errors import (
    ConfigurationError,
    ConflictError,
    NotFoundError,
    ValidationFailedError,
)

SCRYPT_N = 2**14
SCRYPT_R = 8
SCRYPT_P = 1
SCRYPT_DKLEN = 32
MIN_PASSWORD_LENGTH = 12
TOUCH_INTERVAL = timedelta(seconds=60)

SESSION_PREFIX = "nxs"
SERVICE_PREFIX = "nxt"


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(
        password.encode(), salt=salt, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P, dklen=SCRYPT_DKLEN
    )
    return "$".join(
        [
            "scrypt",
            str(SCRYPT_N),
            str(SCRYPT_R),
            str(SCRYPT_P),
            base64.b64encode(salt).decode(),
            base64.b64encode(digest).decode(),
        ]
    )


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, n, r, p, salt_b64, digest_b64 = stored.split("$")
        if scheme != "scrypt":
            return False
        expected = base64.b64decode(digest_b64)
        actual = hashlib.scrypt(
            password.encode(),
            salt=base64.b64decode(salt_b64),
            n=int(n),
            r=int(r),
            p=int(p),
            dklen=len(expected),
        )
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(actual, expected)


_DUMMY_HASH = hash_password("nexora-timing-equaliser")


def validate_password_policy(password: str) -> None:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValidationFailedError(f"password must be at least {MIN_PASSWORD_LENGTH} characters")
    if len(password) > 256:
        raise ValidationFailedError("password is too long")


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def generate_token(prefix: str) -> tuple[str, str]:
    """Returns ``(plaintext, sha256)``. The plaintext is never stored."""
    plain = f"{prefix}_{secrets.token_urlsafe(32)}"
    return plain, hash_token(plain)


@dataclass(frozen=True)
class Principal:
    subject: str  # "user:<username>" or "token:<name>": what the audit log records
    role: Role
    kind: str  # "session" | "service"
    token_id: uuid.UUID
    user_id: uuid.UUID | None = None
    username: str | None = None


def _normalise_username(username: str) -> str:
    return username.strip().lower()


class IdentityRepository:
    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self._sessions = sessions

    # ------------------------------------------------------------------ users

    def create_user(
        self,
        *,
        username: str,
        password: str,
        role: Role,
        display_name: str | None,
        actor: str,
    ) -> UserRow:
        validate_password_policy(password)
        row = UserRow(
            username=_normalise_username(username),
            display_name=display_name,
            password_hash=hash_password(password),
            role=role.value,
            password_changed_at=now_utc(),
        )
        try:
            with self._sessions() as session, session.begin():
                session.add(row)
                session.flush()
                Repository.audit_in(
                    session, actor, "user.created", row.username, {"role": role.value}
                )
        except IntegrityError:
            raise ConflictError(f"user '{row.username}' already exists") from None
        return row

    def get_user(self, username: str) -> UserRow:
        with self._sessions() as session:
            row = session.scalars(
                select(UserRow).where(UserRow.username == _normalise_username(username))
            ).first()
        if row is None:
            raise NotFoundError(f"user '{username}' not found")
        return row

    def list_users(self, *, limit: int = 200, offset: int = 0) -> Page[UserRow]:
        with self._sessions() as session:
            total = session.scalar(select(func.count()).select_from(UserRow)) or 0
            rows = session.scalars(
                select(UserRow).order_by(UserRow.username).limit(limit).offset(offset)
            )
            return Page(list(rows), total)

    def _active_admin_count(self, session: Session) -> int:
        return (
            session.scalar(
                select(func.count())
                .select_from(UserRow)
                .where(UserRow.role == Role.ADMIN.value, UserRow.is_active.is_(True))
            )
            or 0
        )

    def update_user(
        self,
        username: str,
        *,
        actor: str,
        role: Role | None = None,
        is_active: bool | None = None,
        display_name: str | None = None,
        new_password: str | None = None,
    ) -> UserRow:
        if new_password is not None:
            validate_password_policy(new_password)
        with self._sessions() as session, session.begin():
            row = session.scalars(
                select(UserRow).where(UserRow.username == _normalise_username(username))
            ).first()
            if row is None:
                raise NotFoundError(f"user '{username}' not found")
            changed: list[str] = []
            losing_admin = (
                row.role == Role.ADMIN.value
                and row.is_active
                and ((role is not None and role != Role.ADMIN) or is_active is False)
            )
            if losing_admin and self._active_admin_count(session) <= 1:
                raise ConflictError(
                    "the last active administrator cannot be demoted or deactivated"
                )
            if role is not None and role.value != row.role:
                row.role = role.value
                changed.append("role")
            if is_active is not None and is_active != row.is_active:
                row.is_active = is_active
                changed.append("is_active")
                if is_active:
                    row.failed_logins = 0
                    row.locked_until = None
            if display_name is not None and display_name != row.display_name:
                row.display_name = display_name
                changed.append("display_name")
            if new_password is not None:
                row.password_hash = hash_password(new_password)
                row.password_changed_at = now_utc()
                row.failed_logins = 0
                row.locked_until = None
                changed.append("password")
            if "password" in changed or is_active is False or "role" in changed:
                # sessions carry no role of their own, but drop them anyway so a changed
                # credential or a deactivation takes effect immediately
                self._revoke_user_sessions(session, row.id, except_token=None)
            if changed:
                Repository.audit_in(
                    session, actor, "user.updated", row.username, {"fields": changed}
                )
            session.flush()
            return row

    def unlock_user(self, username: str, *, actor: str) -> UserRow:
        """Clear a lockout (failed-login counter and lock) without touching the password."""
        with self._sessions() as session, session.begin():
            row = session.scalars(
                select(UserRow).where(UserRow.username == _normalise_username(username))
            ).first()
            if row is None:
                raise NotFoundError(f"user '{username}' not found")
            row.failed_logins = 0
            row.locked_until = None
            Repository.audit_in(session, actor, "user.unlocked", row.username, {})
            session.flush()
            return row

    def change_own_password(
        self, principal: Principal, current_password: str, new_password: str
    ) -> None:
        validate_password_policy(new_password)
        if principal.user_id is None:
            raise ValidationFailedError("service tokens have no password")
        with self._sessions() as session, session.begin():
            row = session.get(UserRow, principal.user_id)
            if row is None or not verify_password(current_password, row.password_hash):
                raise ValidationFailedError("current password is incorrect")
            row.password_hash = hash_password(new_password)
            row.password_changed_at = now_utc()
            # keep the session the user is on, end every other one
            self._revoke_user_sessions(session, row.id, except_token=principal.token_id)
            Repository.audit_in(
                session, principal.subject, "user.password_changed", row.username, {}
            )

    # ------------------------------------------------------------------ login

    def authenticate_password(
        self,
        username: str,
        password: str,
        *,
        max_failures: int,
        lockout_minutes: int,
    ) -> UserRow | None:
        """Verify credentials. Returns the user, or None for ANY failure (callers answer 401)."""
        name = _normalise_username(username)[:64]
        now = now_utc()
        with self._sessions() as session, session.begin():
            row = session.scalars(select(UserRow).where(UserRow.username == name)).first()
            if row is None:
                verify_password(password, _DUMMY_HASH)  # equalise timing with the known-user path
                Repository.audit_in(
                    session, "anonymous", "auth.login_failed", "unknown", {"reason": "unknown user"}
                )
                return None
            if row.locked_until is not None and row.locked_until > now:
                verify_password(password, _DUMMY_HASH)
                Repository.audit_in(
                    session, f"user:{row.username}", "auth.login_blocked", row.username, {}
                )
                return None
            valid = verify_password(password, row.password_hash)
            if valid and row.is_active:
                row.failed_logins = 0
                row.locked_until = None
                row.last_login_at = now
                Repository.audit_in(
                    session, f"user:{row.username}", "auth.login_succeeded", row.username, {}
                )
                return row
            reason = "inactive user" if valid else "bad password"
            if not valid:
                row.failed_logins += 1
                if row.failed_logins >= max_failures:
                    row.locked_until = now + timedelta(minutes=lockout_minutes)
                    row.failed_logins = 0
                    reason = "bad password; account locked"
            Repository.audit_in(
                session,
                f"user:{row.username}",
                "auth.login_failed",
                row.username,
                {"reason": reason},
            )
            return None

    # ----------------------------------------------------------------- tokens

    def create_session(self, user: UserRow, *, ttl_minutes: int) -> tuple[str, AccessTokenRow]:
        plain, digest = generate_token(SESSION_PREFIX)
        row = AccessTokenRow(
            token_hash=digest,
            kind="session",
            user_id=user.id,
            created_by=f"user:{user.username}",
            expires_at=now_utc() + timedelta(minutes=ttl_minutes),
        )
        with self._sessions() as session, session.begin():
            session.add(row)
        return plain, row

    def create_service_token(
        self,
        *,
        name: str,
        role: Role,
        expires_at: datetime | None,
        actor: str,
        plain: str | None = None,
    ) -> tuple[str, AccessTokenRow]:
        if plain is None:
            plain, digest = generate_token(SERVICE_PREFIX)
        else:
            digest = hash_token(plain)
        row = AccessTokenRow(
            token_hash=digest,
            kind="service",
            name=name,
            role=role.value,
            created_by=actor,
            expires_at=expires_at,
        )
        with self._sessions() as session, session.begin():
            session.add(row)
            session.flush()
            Repository.audit_in(
                session, actor, "token.created", name, {"role": role.value, "id": str(row.id)}
            )
        return plain, row

    def list_service_tokens(self, *, limit: int = 200, offset: int = 0) -> Page[AccessTokenRow]:
        stmt = select(AccessTokenRow).where(AccessTokenRow.kind == "service")
        with self._sessions() as session:
            total = session.scalar(select(func.count()).select_from(stmt.subquery())) or 0
            rows = session.scalars(
                stmt.order_by(AccessTokenRow.created_at.desc(), AccessTokenRow.id)
                .limit(limit)
                .offset(offset)
            )
            return Page(list(rows), total)

    def revoke_service_token(self, token_id: uuid.UUID, *, actor: str) -> None:
        with self._sessions() as session, session.begin():
            row = session.get(AccessTokenRow, token_id)
            if row is None or row.kind != "service":
                raise NotFoundError("token not found")
            if row.revoked_at is None:
                row.revoked_at = now_utc()
                Repository.audit_in(
                    session, actor, "token.revoked", row.name or "", {"id": str(row.id)}
                )

    def revoke_session(self, token_id: uuid.UUID, *, actor: str) -> None:
        with self._sessions() as session, session.begin():
            row = session.get(AccessTokenRow, token_id)
            if row is not None and row.revoked_at is None:
                row.revoked_at = now_utc()
                Repository.audit_in(session, actor, "auth.logout", actor, {})

    @staticmethod
    def _revoke_user_sessions(
        session: Session, user_id: uuid.UUID, *, except_token: uuid.UUID | None
    ) -> None:
        stmt = (
            update(AccessTokenRow)
            .where(
                AccessTokenRow.user_id == user_id,
                AccessTokenRow.kind == "session",
                AccessTokenRow.revoked_at.is_(None),
            )
            .values(revoked_at=now_utc())
        )
        if except_token is not None:
            stmt = stmt.where(AccessTokenRow.id != except_token)
        session.execute(stmt)

    def resolve_token(self, plain: str) -> Principal | None:
        """Map a bearer token to a principal, or None if it is unknown/expired/revoked."""
        digest = hash_token(plain)
        now = now_utc()
        with self._sessions() as session, session.begin():
            row = session.scalars(
                select(AccessTokenRow).where(AccessTokenRow.token_hash == digest)
            ).first()
            if row is None or row.revoked_at is not None:
                return None
            if row.expires_at is not None and row.expires_at <= now:
                return None
            if row.kind == "session":
                user = session.get(UserRow, row.user_id) if row.user_id else None
                if user is None or not user.is_active:
                    return None
                principal = Principal(
                    subject=f"user:{user.username}",
                    role=Role(user.role),
                    kind="session",
                    token_id=row.id,
                    user_id=user.id,
                    username=user.username,
                )
            else:
                principal = Principal(
                    subject=f"token:{row.name}",
                    role=Role(row.role or Role.VIEWER.value),
                    kind="service",
                    token_id=row.id,
                )
            if row.last_used_at is None or now - row.last_used_at > TOUCH_INTERVAL:
                row.last_used_at = now
            return principal

    # -------------------------------------------------------------- bootstrap

    def ensure_bootstrap_admin(
        self, *, username: str, password: str | None, token: str | None
    ) -> bool:
        """Create the first administrator. Returns True if something was created.

        Runs at every start and does nothing once an active administrator (user or service
        token) exists, so rotating or revoking credentials through the API is never undone.
        """
        with self._sessions() as session:
            admins = self._active_admin_count(session)
            tokens = (
                session.scalar(
                    select(func.count())
                    .select_from(AccessTokenRow)
                    .where(
                        AccessTokenRow.kind == "service",
                        AccessTokenRow.role == Role.ADMIN.value,
                        AccessTokenRow.revoked_at.is_(None),
                    )
                )
                or 0
            )
        if admins or tokens:
            return False
        if password is None and token is None:
            raise ConfigurationError(
                "no administrator exists yet: set NEXORA_BOOTSTRAP_ADMIN_PASSWORD "
                "(and/or NEXORA_BOOTSTRAP_ADMIN_TOKEN) for the first start"
            )
        created = False
        try:
            if password is not None:
                self.create_user(
                    username=username,
                    password=password,
                    role=Role.ADMIN,
                    display_name="Bootstrap administrator",
                    actor="system",
                )
                created = True
            if token is not None:
                self.create_service_token(
                    name="bootstrap", role=Role.ADMIN, expires_at=None, actor="system", plain=token
                )
                created = True
        except (ConflictError, IntegrityError):
            return False  # another replica won the race
        return created
