"""Verifies tests/smoke/smoke.py itself against a tiny fake NEXORA server."""

from __future__ import annotations

import importlib.util
import json
import sys
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import ModuleType

import pytest

PASSWORD = "unit-test-password"
SERVICE_TOKEN = "unit-test-service-token"
SESSION = "nxs_fake_session"


def _load_smoke() -> ModuleType:
    path = Path(__file__).resolve().parents[2] / "tests" / "smoke" / "smoke.py"
    spec = importlib.util.spec_from_file_location("nexora_smoke", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses resolve string annotations through sys.modules
    spec.loader.exec_module(module)
    return module


smoke = _load_smoke()


class FakeState:
    """Behaviour switches for the fake server."""

    def __init__(
        self,
        *,
        ready: bool = True,
        html_readyz: bool = False,
        enforce_auth: bool = True,
        job_outcome: str = "succeeded",  # succeeded | failed | stuck
        logout_revokes: bool = True,
        login_open: bool = False,  # accepts ANY password (a broken deployment)
    ) -> None:
        self.ready = ready
        self.html_readyz = html_readyz
        self.enforce_auth = enforce_auth
        self.job_outcome = job_outcome
        self.logout_revokes = logout_revokes
        self.login_open = login_open
        self.session_alive = True
        self.polls = 0
        self.calls: list[str] = []


def _handler(state: FakeState) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            return

        def _send(self, status: int, body: bytes, content_type: str = "application/json") -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _authorised(self) -> bool:
            header = self.headers.get("Authorization", "")
            if header == f"Bearer {SERVICE_TOKEN}":
                return True
            return header == f"Bearer {SESSION}" and state.session_alive

        def _body(self) -> dict[str, object]:
            length = int(self.headers.get("Content-Length", "0"))
            parsed: dict[str, object] = json.loads(self.rfile.read(length) or b"{}")
            return parsed

        def do_GET(self) -> None:
            state.calls.append(f"GET {self.path}")
            if self.path == "/healthz":
                self._send(200, b"ok", "text/plain")
            elif self.path == "/readyz":
                if state.html_readyz:  # what the web tier's SPA fallback would answer
                    self._send(200, b"<html>app</html>", "text/html")
                else:
                    self._send(200 if state.ready else 503, b'{"status":"ready"}')
            elif self.path == "/metrics":
                self._send(200, b"# HELP up test\n# TYPE up gauge\nup 1\n", "text/plain")
            elif self.path in ("/api/v1/platform", "/api/v1/auth/me"):
                if state.enforce_auth and not self._authorised():
                    self._send(401, b'{"error":{"code":"unauthorized"}}')
                elif self.path.endswith("platform"):
                    self._send(200, json.dumps({"version": "0.0.0"}).encode())
                else:
                    self._send(200, b'{"subject":"user:admin","role":"admin"}')
            elif self.path.startswith("/api/v1/jobs/"):
                if not self._authorised():
                    self._send(401, b"{}")
                    return
                state.polls += 1
                status = {"succeeded": "succeeded", "failed": "failed", "stuck": "running"}[
                    state.job_outcome
                ]
                if state.job_outcome == "succeeded" and state.polls < 2:
                    status = "queued"  # exercise the polling loop
                self._send(200, json.dumps({"status": status, "error": "boom"}).encode())
            else:
                self._send(404, b"{}")

        def do_POST(self) -> None:
            state.calls.append(f"POST {self.path}")
            if self.path == "/api/v1/auth/login":
                body = self._body()
                correct = body.get("username") == "admin" and body.get("password") == PASSWORD
                if state.login_open or correct:
                    self._send(200, json.dumps({"token": SESSION}).encode())
                else:
                    self._send(401, b'{"error":{"code":"unauthorized"}}')
            elif self.path == "/api/v1/jobs":
                if not self._authorised():
                    self._send(401, b"{}")
                else:
                    self._send(201, b'{"id":"job-1","status":"queued"}')
            elif self.path == "/api/v1/auth/logout":
                if state.logout_revokes:
                    state.session_alive = False
                self._send(204, b"")
            else:
                self._send(404, b"{}")

    return Handler


@contextmanager
def _server(**kwargs: bool | str) -> Iterator[tuple[str, FakeState]]:
    state = FakeState(**kwargs)  # type: ignore[arg-type]
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _handler(state))
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{httpd.server_address[1]}", state
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)


@pytest.fixture(autouse=True)
def _fast_polling(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(smoke, "JOB_POLL_INTERVAL_SECONDS", 0.01)
    monkeypatch.setenv("SMOKE_PASSWORD", PASSWORD)
    monkeypatch.setenv("SMOKE_TOKEN", SERVICE_TOKEN)


def _login_args(url: str, *extra: str) -> list[str]:
    return ["--base-url", url, "--username", "admin", "--password-env", "SMOKE_PASSWORD", *extra]


def test_login_mode_all_checks_pass(capsys: pytest.CaptureFixture[str]) -> None:
    with _server() as (url, state):
        code = smoke.main(_login_args(url))
    out = capsys.readouterr().out
    assert code == 0
    assert "9/9 smoke checks passed" in out
    assert "SKIP  metrics" in out
    assert "POST /api/v1/auth/logout" in state.calls
    assert state.polls >= 2  # the job was polled until it succeeded


def test_token_mode_skips_login_only_checks(capsys: pytest.CaptureFixture[str]) -> None:
    with _server() as (url, state):
        code = smoke.main(["--base-url", url, "--token-env", "SMOKE_TOKEN"])
    out = capsys.readouterr().out
    assert code == 0
    assert "6/6 smoke checks passed" in out
    assert "POST /api/v1/auth/login" not in state.calls
    assert "POST /api/v1/auth/logout" not in state.calls


def test_metrics_checked_when_url_given(capsys: pytest.CaptureFixture[str]) -> None:
    with _server() as (url, _):
        assert smoke.main([*_login_args(url), "--metrics-url", url + "/metrics"]) == 0
        assert "10/10 smoke checks passed" in capsys.readouterr().out
        assert smoke.main([*_login_args(url), "--metrics-url", url + "/nope"]) == 1
    assert "FAIL  metrics" in capsys.readouterr().out


def test_fails_when_not_ready(capsys: pytest.CaptureFixture[str]) -> None:
    with _server(ready=False) as (url, _):
        code = smoke.main(_login_args(url))
    assert code == 1
    assert "FAIL  readiness" in capsys.readouterr().out


def test_html_instead_of_api_readiness_is_not_a_pass(capsys: pytest.CaptureFixture[str]) -> None:
    with _server(html_readyz=True) as (url, _):
        code = smoke.main(_login_args(url))
    assert code == 1
    assert "did not return the API JSON" in capsys.readouterr().out


def test_fails_when_auth_is_not_enforced(capsys: pytest.CaptureFixture[str]) -> None:
    with _server(enforce_auth=False) as (url, _):
        code = smoke.main(_login_args(url))
    assert code == 1
    assert "FAIL  auth enforced" in capsys.readouterr().out


def test_fails_when_any_password_is_accepted(capsys: pytest.CaptureFixture[str]) -> None:
    with _server(login_open=True) as (url, _):
        code = smoke.main(_login_args(url))
    assert code == 1
    assert "FAIL  wrong password refused" in capsys.readouterr().out


def test_wrong_password_fails_login_and_dependent_checks(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("SMOKE_PASSWORD", "not-the-password")
    with _server() as (url, state):
        code = smoke.main(_login_args(url))
    out = capsys.readouterr().out
    assert code == 1
    assert "FAIL  login as 'admin'" in out
    assert "no session" in out  # dependent checks say why they failed
    assert "POST /api/v1/jobs" not in state.calls


def test_failed_job_is_reported_with_its_error(capsys: pytest.CaptureFixture[str]) -> None:
    with _server(job_outcome="failed") as (url, _):
        code = smoke.main(_login_args(url))
    assert code == 1
    assert "ended as failed: boom" in capsys.readouterr().out


def test_job_that_never_finishes_times_out(capsys: pytest.CaptureFixture[str]) -> None:
    with _server(job_outcome="stuck") as (url, _):
        code = smoke.main([*_login_args(url), "--job-wait-seconds", "0.3"])
    out = capsys.readouterr().out
    assert code == 1
    assert "still 'running'" in out
    assert "NEXORA_WORKER_ENABLED" in out


def test_logout_that_does_not_revoke_is_a_failure(capsys: pytest.CaptureFixture[str]) -> None:
    with _server(logout_revokes=False) as (url, _):
        code = smoke.main(_login_args(url))
    assert code == 1
    assert "session still valid after logout" in capsys.readouterr().out


def test_unreachable_server_is_reported_not_raised(capsys: pytest.CaptureFixture[str]) -> None:
    code = smoke.main(_login_args("http://127.0.0.1:1"))
    assert code == 1
    assert "FAIL" in capsys.readouterr().out


@pytest.mark.parametrize(
    "argv",
    [
        ["--base-url", "http://x"],  # no credentials at all
        ["--base-url", "http://x", "--password-env", "SMOKE_PASSWORD"],  # no username
        [
            "--base-url",
            "http://x",
            "--token-env",
            "SMOKE_TOKEN",
            "--password-env",
            "SMOKE_PASSWORD",
        ],
        ["--base-url", "ftp://example.com", "--token-env", "SMOKE_TOKEN"],
    ],
)
def test_usage_errors(argv: list[str]) -> None:
    assert smoke.main(argv) == 2


def test_empty_secret_is_a_usage_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SMOKE_PASSWORD", "")
    assert smoke.main(_login_args("http://127.0.0.1:1")) == 2
    monkeypatch.setenv("SMOKE_TOKEN", "")
    assert smoke.main(["--base-url", "http://127.0.0.1:1", "--token-env", "SMOKE_TOKEN"]) == 2


def test_wait_until_ready_returns_when_ready() -> None:
    with _server() as (url, _):
        smoke.wait_until_ready(url, 5)  # must return promptly, not exhaust the budget
