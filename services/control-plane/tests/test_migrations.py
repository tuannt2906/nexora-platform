from __future__ import annotations

from pathlib import Path

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import inspect

from nexora_control_plane.db import Base, create_db_engine
from nexora_control_plane.migrate import main, upgrade


def test_upgrade_creates_schema_and_is_idempotent(tmp_path: Path) -> None:
    url = f"sqlite+pysqlite:///{(tmp_path / 'm.db').as_posix()}"
    upgrade(url)
    upgrade(url)  # second run at head is a no-op
    engine = create_db_engine(url)
    try:
        tables = set(inspect(engine).get_table_names())
        assert {"engine_connections", "audit_events", "alembic_version"} <= tables
    finally:
        engine.dispose()


def test_migrations_match_orm_models(tmp_path: Path) -> None:
    """Fails when someone changes db.py without writing a migration."""
    url = f"sqlite+pysqlite:///{(tmp_path / 'd.db').as_posix()}"
    upgrade(url)
    engine = create_db_engine(url)
    try:
        with engine.connect() as connection:
            diff = compare_metadata(MigrationContext.configure(connection), Base.metadata)
    finally:
        engine.dispose()
    assert diff == []


def test_cli_requires_database_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NEXORA_DATABASE_URL", raising=False)
    assert main([]) == 2


def test_cli_applies_migrations(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv(
        "NEXORA_DATABASE_URL", f"sqlite+pysqlite:///{(tmp_path / 'c.db').as_posix()}"
    )
    assert main([]) == 0


def _rows(url: str, sql: str) -> list[tuple[object, ...]]:
    from sqlalchemy import text

    engine = create_db_engine(url)
    try:
        with engine.connect() as connection:
            return [tuple(row) for row in connection.execute(text(sql))]
    finally:
        engine.dispose()


def test_upgrade_from_the_previous_release_keeps_existing_data(tmp_path: Path) -> None:
    """The real upgrade path: a database populated at 0001 must survive 0002 untouched."""
    from sqlalchemy import text

    url = f"sqlite+pysqlite:///{(tmp_path / 'u.db').as_posix()}"
    upgrade(url, "0001")
    engine = create_db_engine(url)
    try:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO engine_connections (id, name, kind, endpoint, options, created_at)"
                    " VALUES ('0b0c0d0e0f101112131415161718191a', 'old-trino', 'trino',"
                    " 'http://trino:8080', '{}', '2026-01-01 00:00:00')"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO audit_events (id, occurred_at, actor, action, target, detail)"
                    " VALUES ('1b0c0d0e0f101112131415161718191a', '2026-01-01 00:00:00',"
                    " 'api-token', 'connection.created', 'old-trino', '{}')"
                )
            )
    finally:
        engine.dispose()

    upgrade(url)  # head

    assert _rows(url, "SELECT name, updated_at, created_by FROM engine_connections") == [
        ("old-trino", None, None)
    ]
    assert _rows(url, "SELECT actor, request_id FROM audit_events") == [("api-token", None)]
    assert _rows(url, "SELECT count(*) FROM users") == [(0,)]
    tables = {row[0] for row in _rows(url, "SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"users", "access_tokens", "catalog_assets", "jobs"} <= tables


def test_schema_can_be_downgraded_as_a_last_resort(tmp_path: Path) -> None:
    from nexora_control_plane.migrate import downgrade

    url = f"sqlite+pysqlite:///{(tmp_path / 'd2.db').as_posix()}"
    upgrade(url)
    downgrade(url, "0001")
    tables = {row[0] for row in _rows(url, "SELECT name FROM sqlite_master WHERE type='table'")}
    assert "jobs" not in tables
    assert {"engine_connections", "audit_events"} <= tables
    columns = {row[1] for row in _rows(url, "PRAGMA table_info(engine_connections)")}
    assert "created_by" not in columns
    upgrade(url)  # and forward again


def test_cli_downgrade_usage(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv(
        "NEXORA_DATABASE_URL", f"sqlite+pysqlite:///{(tmp_path / 'c2.db').as_posix()}"
    )
    assert main([]) == 0
    assert main(["downgrade"]) == 2
    assert main(["downgrade", "0001"]) == 0
