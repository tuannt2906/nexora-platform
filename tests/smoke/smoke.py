#!/usr/bin/env python3
"""Deployment smoke test for a running NEXORA stack. Standard library only.

Login mode (recommended; the password is read from an environment variable, never argv):

    NEXORA_BOOTSTRAP_ADMIN_PASSWORD=... python tests/smoke/smoke.py \
        --base-url http://127.0.0.1:8080 --username admin \
        --password-env NEXORA_BOOTSTRAP_ADMIN_PASSWORD [--wait-seconds 60] [--metrics-url URL]

Token mode (an admin or operator service token instead of credentials):

    NEXORA_TOKEN=... python tests/smoke/smoke.py --base-url URL --token-env NEXORA_TOKEN

It proves that a deployment is *wired* correctly: liveness, readiness through the web tier (real
API JSON, database reachable), authentication enforced and working, the authenticated API, and a
JOB ROUND TRIP (submit a job, the embedded worker runs it through the database queue, it
succeeds). In login mode it also checks that a wrong password is refused and that logout really
revokes the session. /metrics is deliberately NOT exposed through the web tier: pass --metrics-url
(direct URL of the API) to check it too. It does NOT prove production readiness: see
docs/operations/runbook-smoke.md for what else must be checked.

Exit codes: 0 all checks passed, 1 at least one check failed, 2 usage/configuration error.
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any

REQUEST_TIMEOUT_SECONDS = 5.0
JOB_POLL_INTERVAL_SECONDS = 0.5
DEFAULT_JOB_WAIT_SECONDS = 30.0


@dataclass(frozen=True)
class Response:
    status: int
    body: bytes

    def json(self) -> Any:
        return json.loads(self.body)


def http_request(
    method: str,
    url: str,
    *,
    token: str | None = None,
    body: dict[str, Any] | None = None,
) -> Response:
    """Send a request. Non-2xx statuses are returned, not raised; transport errors propagate."""
    if not url.startswith(("http://", "https://")):
        raise ValueError(f"unsupported URL scheme: {url}")
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(url, data=data, method=method)  # noqa: S310 - scheme checked
    if data is not None:
        request.add_header("Content-Type", "application/json")
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as resp:  # noqa: S310
            return Response(resp.status, resp.read())
    except urllib.error.HTTPError as exc:
        return Response(exc.code, exc.read())


def http_get(url: str, token: str | None = None) -> Response:
    return http_request("GET", url, token=token)


def wait_until_ready(base_url: str, seconds: float) -> None:
    """Poll /readyz until it answers 200 or the budget is exhausted (no sleep when 0)."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            if http_get(base_url + "/readyz").status == 200:
                return
        except OSError:
            pass
        time.sleep(2)


@dataclass
class Smoke:
    """One smoke run. Each ``check_*`` returns None when OK, else a human-readable reason."""

    base_url: str
    username: str | None = None
    password: str | None = None
    token: str | None = None
    metrics_url: str | None = None
    job_wait_seconds: float = DEFAULT_JOB_WAIT_SECONDS
    session_token: str | None = field(default=None, init=False)

    @property
    def login_mode(self) -> bool:
        return self.password is not None

    @property
    def bearer(self) -> str | None:
        return self.session_token or self.token

    # ----------------------------------------------------------------- checks

    def check_liveness(self) -> str | None:
        response = http_get(self.base_url + "/healthz")
        return None if response.status == 200 else f"GET /healthz -> HTTP {response.status}"

    def check_readiness(self) -> str | None:
        response = http_get(self.base_url + "/readyz")
        if response.status != 200:
            return f"GET /readyz -> HTTP {response.status}, expected 200"
        try:
            body = response.json()
        except ValueError:
            # e.g. the SPA fallback page answering instead of the API: NOT a readiness proof
            return "GET /readyz did not return the API JSON (is the route proxied to the API?)"
        if not isinstance(body, dict) or body.get("status") != "ready":
            return f"GET /readyz reported {body!r}, expected status 'ready'"
        return None

    def check_wrong_password_refused(self) -> str | None:
        response = http_request(
            "POST",
            self.base_url + "/api/v1/auth/login",
            body={"username": self.username, "password": "wrong-" + secrets.token_hex(8)},
        )
        if response.status != 401:
            return f"login with a wrong password -> HTTP {response.status}, expected 401"
        return None

    def check_unauthenticated_refused(self) -> str | None:
        response = http_get(self.base_url + "/api/v1/platform")
        if response.status != 401:
            return (
                f"GET /api/v1/platform without credentials -> HTTP {response.status}, expected 401"
            )
        return None

    def check_login(self) -> str | None:
        response = http_request(
            "POST",
            self.base_url + "/api/v1/auth/login",
            body={"username": self.username, "password": self.password},
        )
        if response.status != 200:
            return f"login as '{self.username}' -> HTTP {response.status}, expected 200"
        try:
            token = response.json()["token"]
        except (ValueError, KeyError, TypeError):
            return "login response has no token"
        self.session_token = str(token)
        return None

    def _need_credentials(self) -> str | None:
        return None if self.bearer else "no session: login failed or no credentials given"

    def check_me(self) -> str | None:
        if (problem := self._need_credentials()) is not None:
            return problem
        response = http_get(self.base_url + "/api/v1/auth/me", self.bearer)
        if response.status != 200:
            return f"GET /api/v1/auth/me -> HTTP {response.status}, expected 200"
        try:
            body = response.json()
        except ValueError:
            return "GET /api/v1/auth/me did not return JSON"
        if not isinstance(body, dict) or not body.get("subject") or not body.get("role"):
            return "GET /api/v1/auth/me JSON has no subject/role"
        return None

    def check_platform(self) -> str | None:
        if (problem := self._need_credentials()) is not None:
            return problem
        response = http_get(self.base_url + "/api/v1/platform", self.bearer)
        if response.status != 200:
            return f"GET /api/v1/platform (authenticated) -> HTTP {response.status}, expected 200"
        try:
            body = response.json()
        except ValueError:
            return "GET /api/v1/platform did not return JSON"
        if not isinstance(body, dict) or "version" not in body:
            return "GET /api/v1/platform JSON has no 'version' field"
        return None

    def check_job_round_trip(self) -> str | None:
        if (problem := self._need_credentials()) is not None:
            return problem
        submitted = http_request(
            "POST",
            self.base_url + "/api/v1/jobs",
            token=self.bearer,
            body={"type": "connections.health_sweep"},
        )
        if submitted.status != 201:
            return f"POST /api/v1/jobs -> HTTP {submitted.status}, expected 201"
        try:
            job_id = submitted.json()["id"]
        except (ValueError, KeyError, TypeError):
            return "POST /api/v1/jobs returned no job id"
        deadline = time.monotonic() + self.job_wait_seconds
        status = "queued"
        while time.monotonic() < deadline:
            polled = http_get(f"{self.base_url}/api/v1/jobs/{job_id}", self.bearer)
            if polled.status != 200:
                return f"GET /api/v1/jobs/{job_id} -> HTTP {polled.status}"
            job = polled.json()
            status = job.get("status", "?")
            if status == "succeeded":
                return None
            if status in {"failed", "cancelled"}:
                return f"job {job_id} ended as {status}: {job.get('error')}"
            time.sleep(JOB_POLL_INTERVAL_SECONDS)
        return (
            f"job {job_id} still '{status}' after {self.job_wait_seconds:g}s "
            "(is the worker running? NEXORA_WORKER_ENABLED)"
        )

    def check_metrics(self) -> str | None:
        assert self.metrics_url is not None
        response = http_get(self.metrics_url)
        if response.status != 200:
            return f"GET {self.metrics_url} -> HTTP {response.status}, expected 200"
        if b"# HELP" not in response.body:
            return f"GET {self.metrics_url} did not return Prometheus exposition text"
        return None

    def check_logout_revokes_session(self) -> str | None:
        if (problem := self._need_credentials()) is not None:
            return problem
        logout = http_request("POST", self.base_url + "/api/v1/auth/logout", token=self.bearer)
        if logout.status != 204:
            return f"POST /api/v1/auth/logout -> HTTP {logout.status}, expected 204"
        after = http_get(self.base_url + "/api/v1/auth/me", self.bearer)
        if after.status != 401:
            return f"session still valid after logout (HTTP {after.status}, expected 401)"
        return None

    # -------------------------------------------------------------------- run

    def run(self) -> list[tuple[str, str | None]]:
        steps: list[tuple[str, Any]] = [
            ("liveness  /healthz", self.check_liveness),
            ("readiness /readyz (API reachable, database ok)", self.check_readiness),
        ]
        if self.login_mode:
            steps.append(("wrong password refused (401)", self.check_wrong_password_refused))
        steps.append(
            (
                "auth enforced: /api/v1/platform without credentials -> 401",
                self.check_unauthenticated_refused,
            )
        )
        if self.login_mode:
            steps.append((f"login as '{self.username}'", self.check_login))
        steps += [
            ("identity /api/v1/auth/me", self.check_me),
            ("authenticated /api/v1/platform", self.check_platform),
            ("job round trip (submit -> worker -> succeeded)", self.check_job_round_trip),
        ]
        if self.metrics_url:
            steps.append(("metrics   (direct, --metrics-url)", self.check_metrics))
        if self.login_mode:
            steps.append(("logout revokes the session", self.check_logout_revokes_session))
        results: list[tuple[str, str | None]] = []
        for name, check in steps:
            try:
                problem = check()
            except (OSError, ValueError) as exc:
                problem = f"{type(exc).__name__}: {exc}"
            results.append((name, problem))
        return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--base-url", required=True, help="e.g. https://nexora.example.com")
    parser.add_argument("--username", default=None, help="login mode: user name")
    parser.add_argument(
        "--password-env", default=None, help="login mode: env var holding the password"
    )
    parser.add_argument(
        "--token-env", default=None, help="token mode: env var holding an admin/operator token"
    )
    parser.add_argument("--wait-seconds", type=float, default=0.0, help="wait for /readyz first")
    parser.add_argument(
        "--job-wait-seconds",
        type=float,
        default=DEFAULT_JOB_WAIT_SECONDS,
        help="how long the job round trip may take",
    )
    parser.add_argument(
        "--metrics-url",
        default=None,
        help="full URL of /metrics reached directly (not exposed through the web tier)",
    )
    args = parser.parse_args(argv)

    if bool(args.password_env) == bool(args.token_env):
        sys.stderr.write(
            "error: give exactly one of --password-env (+ --username) or --token-env\n"
        )
        return 2
    password = token = None
    if args.password_env:
        if not args.username:
            sys.stderr.write("error: --password-env needs --username\n")
            return 2
        password = os.environ.get(args.password_env, "")
        if not password:
            sys.stderr.write(f"error: environment variable {args.password_env} is empty or unset\n")
            return 2
    else:
        token = os.environ.get(args.token_env, "")
        if not token:
            sys.stderr.write(f"error: environment variable {args.token_env} is empty or unset\n")
            return 2
    base_url = args.base_url.rstrip("/")
    if not base_url.startswith(("http://", "https://")):
        sys.stderr.write("error: --base-url must start with http:// or https://\n")
        return 2

    if args.wait_seconds > 0:
        wait_until_ready(base_url, args.wait_seconds)

    smoke = Smoke(
        base_url=base_url,
        username=args.username,
        password=password,
        token=token,
        metrics_url=args.metrics_url,
        job_wait_seconds=args.job_wait_seconds,
    )
    results = smoke.run()
    if not args.metrics_url:
        sys.stdout.write("SKIP  metrics (not exposed via the web tier; pass --metrics-url)\n")
    failures = 0
    for name, problem in results:
        if problem is None:
            sys.stdout.write(f"PASS  {name}\n")
        else:
            failures += 1
            sys.stdout.write(f"FAIL  {name}\n        {problem}\n")
    sys.stdout.write(f"\n{len(results) - failures}/{len(results)} smoke checks passed\n")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
