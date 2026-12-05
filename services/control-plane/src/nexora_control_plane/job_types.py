"""Built-in job types. Engine-driving types (Spark, Flink, ...) plug in here in later milestones.

A job type has a submit-time validator (bad payloads are rejected with 422 instead of failing
later in the queue) and an async runner that returns a JSON-serialisable result.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from nexora_control_plane.probing import probe_connection
from nexora_core.errors import NotFoundError, ValidationFailedError

if TYPE_CHECKING:
    from nexora_control_plane.container import Container

SWEEP_CONCURRENCY = 5


class JobCancelledError(Exception):
    """Raised by a runner that noticed a cancel request at a checkpoint."""


@dataclass(frozen=True)
class JobContext:
    job_id: uuid.UUID
    payload: dict[str, Any]
    container: Container
    is_cancel_requested: Callable[[], Awaitable[bool]]

    async def checkpoint(self) -> None:
        if await self.is_cancel_requested():
            raise JobCancelledError


@dataclass(frozen=True)
class JobType:
    name: str
    description: str
    validate: Callable[[dict[str, Any], Container], None]
    run: Callable[[JobContext], Awaitable[dict[str, Any]]]


# ------------------------------------------------------------ connection.health_check


def _validate_health_check(payload: dict[str, Any], container: Container) -> None:
    if set(payload) != {"connection"} or not isinstance(payload["connection"], str):
        raise ValidationFailedError('payload must be {"connection": "<name>"}')
    try:
        container.repository.get_connection(payload["connection"])
    except NotFoundError:
        raise ValidationFailedError(
            f"connection '{payload['connection']}' does not exist", details={"field": "connection"}
        ) from None


async def _run_health_check(ctx: JobContext) -> dict[str, Any]:
    row = await asyncio.to_thread(
        ctx.container.repository.get_connection, ctx.payload["connection"]
    )
    await ctx.checkpoint()
    health = await probe_connection(ctx.container.registry, row)
    return {
        "connection": row.name,
        "kind": health.kind.value,
        "state": health.health.state.value,
        "detail": health.health.detail,
        "latency_ms": health.health.latency_ms,
    }


# ---------------------------------------------------------- connections.health_sweep


def _validate_sweep(payload: dict[str, Any], _container: Container) -> None:
    if payload:
        raise ValidationFailedError("this job type takes no payload")


async def _run_sweep(ctx: JobContext) -> dict[str, Any]:
    page = await asyncio.to_thread(ctx.container.repository.list_connections, limit=1000)
    semaphore = asyncio.Semaphore(SWEEP_CONCURRENCY)

    async def one(row: Any) -> dict[str, Any]:
        async with semaphore:
            await ctx.checkpoint()
            health = await probe_connection(ctx.container.registry, row)
            return {
                "connection": row.name,
                "state": health.health.state.value,
                "detail": health.health.detail,
            }

    results = await asyncio.gather(*(one(row) for row in page.items))
    healthy = sum(1 for r in results if r["state"] == "healthy")
    return {"checked": len(results), "healthy": healthy, "results": results}


JOB_TYPES: dict[str, JobType] = {
    t.name: t
    for t in (
        JobType(
            "connection.health_check",
            "Probe one registered connection and record the result",
            _validate_health_check,
            _run_health_check,
        ),
        JobType(
            "connections.health_sweep",
            "Probe every registered connection",
            _validate_sweep,
            _run_sweep,
        ),
    )
}
