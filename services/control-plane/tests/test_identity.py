"""Identity repository: passwords, tokens, lockout, last-admin protection, bootstrap."""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from sqlalchemy import select

from nexora_control_plane import identity
from nexora_control_plane.authz import Role
from nexora_control_plane.container import Container
from nexora_control_plane.db import AccessTokenRow, UserRow, now_utc
from nexora_core.errors import (
    ConfigurationError,
    ConflictError,
    NotFoundError,
    ValidationFailedError,
)

PASSWORD = "a-long-enough-password"
LOGIN = {"max_failures": 3, "lockout_minutes": 10}


def _user(container: Container, name: str = "alice", role: Role = Role.OPERATOR) -> UserRow:
    return container.identity.create_user(
        username=name, password=PASSWORD, role=role, display_name=None, actor="test"
    )


def test_password_hashes_are_salted_and_verifiable() -> None:
    first = identity.hash_password(PASSWORD)
    second = identity.hash_password(PASSWORD)
    assert first != second  # random salt
    assert first.startswith("scrypt$")
    assert identity.verify_password(PASSWORD, first)
    assert not identity.verify_password(PASSWORD + "x", first)
    assert PASSWORD not in first


@pytest.mark.parametrize("stored", ["", "plain", "md5$1$2$3$4$5", "scrypt$x$y$z$!!$!!"])
def test_malformed_stored_hashes_never_verify(stored: str) -> None:
    assert identity.verify_password(PASSWORD, stored) is False


def test_password_policy_is_enforced(container: Container) -> None:
    with pytest.raises(ValidationFailedError):
        container.identity.create_user(
            username="bob", password="short", role=Role.VIEWER, display_name=None, actor="t"
        )
    with pytest.raises(ValidationFailedError):
        identity.validate_password_policy("x" * 300)


def test_usernames_are_unique_case_insensitively(container: Container) -> None:
    _user(container, "Alice")
    assert container.identity.get_user("ALICE").username == "alice"
    with pytest.raises(ConflictError):
        _user(container, "alice")
    with pytest.raises(NotFoundError):
        container.identity.get_user("nobody")


def test_account_locks_after_repeated_failures_and_recovers(container: Container) -> None:
    _user(container)
    for _ in range(3):
        assert container.identity.authenticate_password("alice", "wrong", **LOGIN) is None
    # locked: even the correct password is refused
    assert container.identity.authenticate_password("alice", PASSWORD, **LOGIN) is None
    # lock expires
    with container.repository.sessions() as session, session.begin():
        row = session.scalars(select(UserRow).where(UserRow.username == "alice")).one()
        row.locked_until = now_utc() - timedelta(seconds=1)
    user = container.identity.authenticate_password("alice", PASSWORD, **LOGIN)
    assert user is not None
    assert user.failed_logins == 0
    assert user.last_login_at is not None


def test_successful_login_resets_the_failure_counter(container: Container) -> None:
    _user(container)
    container.identity.authenticate_password("alice", "wrong", **LOGIN)
    container.identity.authenticate_password("alice", "wrong", **LOGIN)
    assert container.identity.authenticate_password("alice", PASSWORD, **LOGIN) is not None
    for _ in range(2):  # would have locked at 3 had the counter not been reset
        container.identity.authenticate_password("alice", "wrong", **LOGIN)
    assert container.identity.authenticate_password("alice", PASSWORD, **LOGIN) is not None


def test_unknown_and_known_users_cost_the_same_number_of_hash_checks(
    container: Container, monkeypatch: pytest.MonkeyPatch
) -> None:
    _user(container)
    calls: list[str] = []
    real = identity.verify_password

    def counting(password: str, stored: str) -> bool:
        calls.append(stored[:6])
        return real(password, stored)

    monkeypatch.setattr(identity, "verify_password", counting)
    container.identity.authenticate_password("ghost", "whatever-long-password", **LOGIN)
    unknown_calls = len(calls)
    calls.clear()
    container.identity.authenticate_password("alice", "whatever-long-password", **LOGIN)
    assert unknown_calls == len(calls) == 1


def test_inactive_users_cannot_log_in(container: Container) -> None:
    _user(container)
    _user(container, "root", Role.ADMIN)  # keep an active admin around
    container.identity.update_user("alice", actor="t", is_active=False)
    assert container.identity.authenticate_password("alice", PASSWORD, **LOGIN) is None


def test_session_tokens_resolve_expire_and_revoke(container: Container) -> None:
    user = _user(container)
    plain, row = container.identity.create_session(user, ttl_minutes=30)
    principal = container.identity.resolve_token(plain)
    assert principal is not None
    assert (principal.subject, principal.role, principal.kind) == (
        "user:alice",
        Role.OPERATOR,
        "session",
    )
    assert container.identity.resolve_token(plain + "x") is None
    assert container.identity.resolve_token("nxs_unknown") is None

    container.identity.revoke_session(row.id, actor="user:alice")
    assert container.identity.resolve_token(plain) is None

    expired, _ = container.identity.create_session(user, ttl_minutes=-1)
    assert container.identity.resolve_token(expired) is None


def test_deactivating_a_user_kills_their_sessions(container: Container) -> None:
    user = _user(container)
    _user(container, "root", Role.ADMIN)
    plain, _ = container.identity.create_session(user, ttl_minutes=30)
    container.identity.update_user("alice", actor="t", is_active=False)
    assert container.identity.resolve_token(plain) is None


def test_service_tokens_are_stored_only_as_hashes(container: Container) -> None:
    plain, row = container.identity.create_service_token(
        name="ci-bot", role=Role.OPERATOR, expires_at=None, actor="test"
    )
    assert plain.startswith("nxt_")
    assert row.token_hash == identity.hash_token(plain)
    assert row.token_hash != plain
    with container.repository.sessions() as session:
        stored = session.scalars(select(AccessTokenRow)).one()
        assert plain not in repr(
            [getattr(stored, column.name) for column in AccessTokenRow.__table__.columns]
        )
    principal = container.identity.resolve_token(plain)
    assert principal is not None
    assert (principal.subject, principal.role) == ("token:ci-bot", Role.OPERATOR)


def test_service_token_expiry_and_revocation(container: Container) -> None:
    plain, _ = container.identity.create_service_token(
        name="short-lived",
        role=Role.VIEWER,
        expires_at=now_utc() - timedelta(seconds=1),
        actor="t",
    )
    assert container.identity.resolve_token(plain) is None
    live, live_row = container.identity.create_service_token(
        name="live", role=Role.VIEWER, expires_at=None, actor="t"
    )
    assert container.identity.resolve_token(live) is not None
    container.identity.revoke_service_token(live_row.id, actor="t")
    assert container.identity.resolve_token(live) is None
    container.identity.revoke_service_token(live_row.id, actor="t")  # idempotent
    with pytest.raises(NotFoundError):
        container.identity.revoke_service_token(uuid.UUID(int=0), actor="t")


def test_last_used_is_throttled(container: Container) -> None:
    plain, row = container.identity.create_service_token(
        name="touch", role=Role.VIEWER, expires_at=None, actor="t"
    )
    container.identity.resolve_token(plain)
    with container.repository.sessions() as session:
        first = session.get(AccessTokenRow, row.id)
        assert first is not None
        first_seen = first.last_used_at
    assert first_seen is not None
    container.identity.resolve_token(plain)  # within the interval: no new write
    with container.repository.sessions() as session:
        second = session.get(AccessTokenRow, row.id)
        assert second is not None
        assert second.last_used_at == first_seen


def test_last_active_admin_cannot_be_removed(container: Container) -> None:
    _user(container, "root", Role.ADMIN)
    with pytest.raises(ConflictError):
        container.identity.update_user("root", actor="t", role=Role.VIEWER)
    with pytest.raises(ConflictError):
        container.identity.update_user("root", actor="t", is_active=False)
    _user(container, "second", Role.ADMIN)
    container.identity.update_user("root", actor="t", role=Role.VIEWER)  # now allowed


def test_changing_own_password_ends_other_sessions(container: Container) -> None:
    user = _user(container)
    keep, keep_row = container.identity.create_session(user, ttl_minutes=30)
    other, _ = container.identity.create_session(user, ttl_minutes=30)
    principal = container.identity.resolve_token(keep)
    assert principal is not None
    with pytest.raises(ValidationFailedError):
        container.identity.change_own_password(principal, "wrong-current", "another-long-password")
    container.identity.change_own_password(principal, PASSWORD, "another-long-password")
    assert container.identity.resolve_token(keep) is not None
    assert container.identity.resolve_token(other) is None
    assert (
        container.identity.authenticate_password("alice", "another-long-password", **LOGIN)
        is not None
    )
    assert keep_row.id == principal.token_id


def test_bootstrap_creates_admin_once_and_is_never_reapplied(container: Container) -> None:
    created = container.identity.ensure_bootstrap_admin(
        username="admin", password=PASSWORD, token="b" * 32
    )
    assert created is True
    assert (
        container.identity.ensure_bootstrap_admin(
            username="admin", password=PASSWORD, token="b" * 32
        )
        is False
    )
    assert container.identity.authenticate_password("admin", PASSWORD, **LOGIN) is not None
    assert container.identity.resolve_token("b" * 32) is not None

    # revoking the bootstrap token must not be undone by the next start
    with container.repository.sessions() as session:
        bootstrap = session.scalars(select(AccessTokenRow)).one()
    container.identity.revoke_service_token(bootstrap.id, actor="t")
    assert (
        container.identity.ensure_bootstrap_admin(
            username="admin", password=PASSWORD, token="b" * 32
        )
        is False
    )
    assert container.identity.resolve_token("b" * 32) is None


def test_bootstrap_without_any_credentials_is_a_configuration_error(
    container: Container,
) -> None:
    with pytest.raises(ConfigurationError, match="no administrator exists"):
        container.identity.ensure_bootstrap_admin(username="admin", password=None, token=None)
