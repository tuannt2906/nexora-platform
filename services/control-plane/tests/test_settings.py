from __future__ import annotations

import pytest
from pydantic import ValidationError

from nexora_control_plane.settings import Settings


def _clear(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "NEXORA_DATABASE_URL",
        "NEXORA_BOOTSTRAP_ADMIN_PASSWORD",
        "NEXORA_BOOTSTRAP_ADMIN_TOKEN",
        "NEXORA_BOOTSTRAP_ADMIN_USERNAME",
    ):
        monkeypatch.delenv(name, raising=False)


def test_database_url_is_the_only_required_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear(monkeypatch)
    with pytest.raises(ValidationError) as err:
        Settings()  # type: ignore[call-arg]
    assert {e["loc"][0] for e in err.value.errors()} == {"database_url"}


def test_weak_bootstrap_credentials_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear(monkeypatch)
    monkeypatch.setenv("NEXORA_DATABASE_URL", "sqlite+pysqlite:///:memory:")
    monkeypatch.setenv("NEXORA_BOOTSTRAP_ADMIN_TOKEN", "short")
    with pytest.raises(ValidationError):
        Settings()  # type: ignore[call-arg]
    monkeypatch.delenv("NEXORA_BOOTSTRAP_ADMIN_TOKEN")
    monkeypatch.setenv("NEXORA_BOOTSTRAP_ADMIN_PASSWORD", "tooshort")
    with pytest.raises(ValidationError):
        Settings()  # type: ignore[call-arg]


def test_empty_optional_secrets_mean_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear(monkeypatch)
    monkeypatch.setenv("NEXORA_DATABASE_URL", "sqlite+pysqlite:///:memory:")
    monkeypatch.setenv("NEXORA_BOOTSTRAP_ADMIN_TOKEN", "")
    monkeypatch.setenv("NEXORA_BOOTSTRAP_ADMIN_PASSWORD", "  ")
    settings = Settings()  # type: ignore[call-arg]
    assert settings.bootstrap_admin_token is None
    assert settings.bootstrap_admin_password is None


def test_env_parsing_and_secret_masking(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear(monkeypatch)
    monkeypatch.setenv("NEXORA_DATABASE_URL", "postgresql+psycopg://u:pw@db/nexora")
    monkeypatch.setenv("NEXORA_BOOTSTRAP_ADMIN_PASSWORD", "a-sufficiently-long-pass")
    monkeypatch.setenv("NEXORA_BOOTSTRAP_ADMIN_TOKEN", "a" * 24)
    monkeypatch.setenv("NEXORA_CORS_ORIGINS", "https://a.example, https://b.example,")
    monkeypatch.setenv("NEXORA_ENVIRONMENT", "production")
    monkeypatch.setenv("NEXORA_WORKER_ENABLED", "false")
    settings = Settings()  # type: ignore[call-arg]
    assert settings.cors_origins == ["https://a.example", "https://b.example"]
    assert settings.docs_enabled is False
    assert settings.worker_enabled is False
    dumped = repr(settings) + settings.model_dump_json()
    assert "pw" not in dumped
    assert "a-sufficiently-long-pass" not in dumped
    assert "a" * 24 not in dumped


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("NEXORA_SESSION_TTL_MINUTES", "1"),
        ("NEXORA_LOGIN_MAX_FAILURES", "1"),
        ("NEXORA_WORKER_POLL_SECONDS", "0"),
        ("NEXORA_BOOTSTRAP_ADMIN_USERNAME", "Admin User"),
    ],
)
def test_out_of_range_settings_are_rejected(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    _clear(monkeypatch)
    monkeypatch.setenv("NEXORA_DATABASE_URL", "sqlite+pysqlite:///:memory:")
    monkeypatch.setenv(name, value)
    with pytest.raises(ValidationError):
        Settings()  # type: ignore[call-arg]
