"""Break-glass CLI: recover access without any working login."""

from __future__ import annotations

import io
import os
from pathlib import Path

import pytest
from sqlalchemy import select

from nexora_control_plane.authz import Role
from nexora_control_plane.cli import main
from nexora_control_plane.db import Base, Repository, UserRow, create_db_engine
from nexora_control_plane.identity import IdentityRepository

PASSWORD = "a-long-enough-password"
NEW_PASSWORD = "recovered-long-password"


@pytest.fixture
def database(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> IdentityRepository:
    url = f"sqlite+pysqlite:///{(tmp_path / 'cli.db').as_posix()}"
    engine = create_db_engine(url)
    Base.metadata.create_all(engine)
    monkeypatch.setenv("NEXORA_DATABASE_URL", url)
    monkeypatch.delenv("NEXORA_CLI_PASSWORD", raising=False)
    identity = IdentityRepository(Repository(engine).sessions)
    identity.create_user(
        username="alice", password=PASSWORD, role=Role.ADMIN, display_name=None, actor="t"
    )
    return identity


def test_requires_a_database_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NEXORA_DATABASE_URL", raising=False)
    assert main(["unlock", "alice"]) == 2


def test_reset_password_via_stdin_reactivates_unlocks_and_revokes_sessions(
    database: IdentityRepository,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    user = database.get_user("alice")
    token, _ = database.create_session(user, ttl_minutes=30)
    for _ in range(3):
        database.authenticate_password("alice", "wrong", max_failures=3, lockout_minutes=10)
    database.create_user(
        username="bob", password=PASSWORD, role=Role.ADMIN, display_name=None, actor="t"
    )
    database.update_user("alice", actor="t", is_active=False)  # even deactivated

    monkeypatch.setattr("sys.stdin", io.StringIO(NEW_PASSWORD + "\n"))
    assert main(["reset-password", "alice", "--password-stdin"]) == 0
    assert "reset" in capsys.readouterr().out

    assert database.resolve_token(token) is None  # old sessions are gone
    ok = database.authenticate_password("alice", NEW_PASSWORD, max_failures=3, lockout_minutes=10)
    assert ok is not None
    assert PASSWORD not in capsys.readouterr().out


def test_password_comes_from_the_environment_never_from_argv(
    database: IdentityRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert main(["reset-password", "alice"]) == 1  # neither stdin nor env: refuse
    monkeypatch.setenv("NEXORA_CLI_PASSWORD", NEW_PASSWORD)
    assert main(["reset-password", "alice"]) == 0
    assert database.authenticate_password("alice", NEW_PASSWORD, max_failures=3, lockout_minutes=10)


def test_weak_passwords_are_rejected(
    database: IdentityRepository,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("NEXORA_CLI_PASSWORD", "short")
    assert main(["reset-password", "alice"]) == 1
    assert "at least 12" in capsys.readouterr().err


def test_unlock_clears_the_lockout_but_keeps_the_password(
    database: IdentityRepository,
) -> None:
    for _ in range(3):
        database.authenticate_password("alice", "wrong", max_failures=3, lockout_minutes=10)
    assert (
        database.authenticate_password("alice", PASSWORD, max_failures=3, lockout_minutes=10)
        is None
    )
    assert main(["unlock", "alice"]) == 0
    assert database.authenticate_password("alice", PASSWORD, max_failures=3, lockout_minutes=10)


def test_create_admin_and_unknown_user_errors(
    database: IdentityRepository,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("NEXORA_CLI_PASSWORD", NEW_PASSWORD)
    assert main(["create-admin", "recovery"]) == 0
    assert database.get_user("recovery").role == "admin"
    assert main(["create-admin", "recovery"]) == 1  # already exists
    assert main(["unlock", "ghost"]) == 1
    assert "not found" in capsys.readouterr().err


def test_every_cli_action_is_audited_as_cli(
    database: IdentityRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("NEXORA_CLI_PASSWORD", NEW_PASSWORD)
    main(["reset-password", "alice"])
    main(["unlock", "alice"])
    repository = Repository(create_db_engine(os.environ["NEXORA_DATABASE_URL"]))
    actions = {
        (e.actor, e.action) for e in repository.list_audit_events(limit=50, actor="cli").items
    }
    assert actions == {("cli", "user.updated"), ("cli", "user.unlocked")}
    with repository.sessions() as session:
        assert session.scalars(select(UserRow)).first() is not None
