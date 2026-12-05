"""Job worker: claims queued jobs, runs them with a heartbeat and a timeout, records the outcome."""

from __future__ import annotations

import asyncio
import contextlib
import uuid
from collections.abc import Callable
from typing import TYPE_CHECKING

from nexora_control_plane.job_types import JOB_TYPES, JobCancelledError, JobContext
from nexora_control_plane.jobs import JobRepository, JobStatus
from nexora_core.logging import get_logger

if TYPE_CHECKING:
    from nexora_control_plane.container import Container
    from nexora_control_plane.db import JobRow

log = get_logger("nexora.worker")


class JobWorker:
    def __init__(
        self,
        container: Container,
        *,
        worker_id: str | None = None,
        on_finish: Callable[[str, str], None] | None = None,
    ) -> None:
        self._container = container
        self.worker_id = worker_id or f"worker-{uuid.uuid4().hex[:12]}"
        self._on_finish = on_finish or (lambda _type, _status: None)

    @property
    def _jobs(self) -> JobRepository:
        return self._container.jobs

    async def run_once(self) -> bool:
        """Reap stale jobs, then run at most one queued job. True if a job was executed."""
        settings = self._container.settings
        await asyncio.to_thread(self._jobs.reap_stale, settings.job_stale_seconds)
        job = await asyncio.to_thread(self._jobs.claim_next, self.worker_id)
        if job is None:
            return False
        await self._execute(job)
        return True

    async def run_forever(self, stop: asyncio.Event) -> None:
        poll = self._container.settings.worker_poll_seconds
        log.info("worker_started", worker_id=self.worker_id)
        while not stop.is_set():
            try:
                processed = await self.run_once()
            except Exception:
                log.error("worker_iteration_failed", exc_info=True)
                processed = False
            if not processed:
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(stop.wait(), timeout=poll)
        log.info("worker_stopped", worker_id=self.worker_id)

    async def _heartbeats(self, job_id: uuid.UUID) -> None:
        interval = max(1.0, self._container.settings.job_stale_seconds / 3)
        while True:
            await asyncio.sleep(interval)
            await asyncio.to_thread(self._jobs.heartbeat, job_id, self.worker_id)

    async def _execute(self, job: JobRow) -> None:
        job_id = job.id
        log.info("job_started", job_id=str(job_id), type=job.type, attempt=job.attempts)
        job_type = JOB_TYPES.get(job.type)
        if job_type is None:
            await self._record_failure(job, f"unknown job type '{job.type}'")
            return

        async def cancel_requested() -> bool:
            return await asyncio.to_thread(self._jobs.is_cancel_requested, job_id)

        ctx = JobContext(job_id, dict(job.payload), self._container, cancel_requested)
        beat = asyncio.create_task(self._heartbeats(job_id))
        try:
            result = await asyncio.wait_for(job_type.run(ctx), timeout=job.timeout_seconds)
        except JobCancelledError:
            await asyncio.to_thread(self._jobs.mark_cancelled, job_id, self.worker_id)
            self._on_finish(job.type, JobStatus.CANCELLED.value)
        except TimeoutError:
            await self._record_failure(job, f"timed out after {job.timeout_seconds}s")
        except Exception as exc:
            log.error("job_crashed", job_id=str(job_id), type=job.type, exc_info=True)
            await self._record_failure(job, f"{type(exc).__name__}: {exc}")
        else:
            if await asyncio.to_thread(self._jobs.complete, job_id, self.worker_id, result):
                self._on_finish(job.type, JobStatus.SUCCEEDED.value)
        finally:
            beat.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await beat
        log.info("job_finished", job_id=str(job_id), type=job.type)

    async def _record_failure(self, job: JobRow, error: str) -> None:
        outcome = await asyncio.to_thread(self._jobs.fail, job.id, self.worker_id, error)
        if outcome is JobStatus.FAILED:
            self._on_finish(job.type, JobStatus.FAILED.value)
