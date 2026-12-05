"""Job lifecycle: durable queue in PostgreSQL with compare-and-set state transitions.

States::

    queued --claim--> running --ok--> succeeded
       |                 |--error--> failed          (or back to queued while attempts remain)
       |                 |--cancel request--> cancelled
       `--cancel--> cancelled          running --worker lost (stale heartbeat)--> queued | failed

Every transition is a single conditional UPDATE (``WHERE status = <expected>``), so several API
replicas can run workers against one database without double execution and without dialect
specific locking (``SKIP LOCKED``).
"""

from __future__ import annotations

import enum
import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, sessionmaker

from nexora_control_plane.db import JobRow, Page, Repository, now_utc
from nexora_core.errors import ConflictError, NotFoundError

ERROR_LIMIT = 1900
CLAIM_ATTEMPTS = 5
_EMPTY = object()  # sentinel: the queue has no queued job


def _rowcount(result: object) -> int:
    return int(getattr(result, "rowcount", 0) or 0)


class JobStatus(enum.StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


TERMINAL = frozenset({JobStatus.SUCCEEDED, JobStatus.FAILED, JobStatus.CANCELLED})


class JobRepository:
    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self._sessions = sessions

    # ------------------------------------------------------------ submission

    def submit(
        self,
        *,
        job_type: str,
        payload: dict[str, Any],
        requested_by: str,
        timeout_seconds: int,
        max_attempts: int = 1,
        retry_of: uuid.UUID | None = None,
    ) -> JobRow:
        row = JobRow(
            type=job_type,
            status=JobStatus.QUEUED.value,
            payload=payload,
            requested_by=requested_by,
            timeout_seconds=timeout_seconds,
            max_attempts=max_attempts,
            retry_of=retry_of,
        )
        with self._sessions() as session, session.begin():
            session.add(row)
            session.flush()
            Repository.audit_in(
                session,
                requested_by,
                "job.submitted",
                str(row.id),
                {"type": job_type, "retry_of": str(retry_of) if retry_of else None},
            )
        return row

    def get(self, job_id: uuid.UUID) -> JobRow:
        with self._sessions() as session:
            row = session.get(JobRow, job_id)
        if row is None:
            raise NotFoundError(f"job '{job_id}' not found")
        return row

    def list(
        self,
        *,
        status: JobStatus | None = None,
        job_type: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> Page[JobRow]:
        stmt = select(JobRow)
        if status:
            stmt = stmt.where(JobRow.status == status.value)
        if job_type:
            stmt = stmt.where(JobRow.type == job_type)
        with self._sessions() as session:
            total = session.scalar(select(func.count()).select_from(stmt.subquery())) or 0
            rows = session.scalars(
                stmt.order_by(JobRow.created_at.desc(), JobRow.id).limit(limit).offset(offset)
            )
            return Page(list(rows), total)

    # ------------------------------------------------------- user transitions

    def cancel(self, job_id: uuid.UUID, *, actor: str) -> JobRow:
        with self._sessions() as session, session.begin():
            row = session.get(JobRow, job_id)
            if row is None:
                raise NotFoundError(f"job '{job_id}' not found")
            status = JobStatus(row.status)
            if status in TERMINAL:
                raise ConflictError(f"job is already {status.value}")
            if status is JobStatus.QUEUED:
                row.status = JobStatus.CANCELLED.value
                row.finished_at = now_utc()
            else:  # running: cooperative, the worker stops at the next checkpoint
                row.cancel_requested = True
            Repository.audit_in(
                session, actor, "job.cancel_requested", str(row.id), {"was": status.value}
            )
            session.flush()
            return row

    def retry(self, job_id: uuid.UUID, *, actor: str) -> JobRow:
        original = self.get(job_id)
        if JobStatus(original.status) not in {JobStatus.FAILED, JobStatus.CANCELLED}:
            raise ConflictError("only failed or cancelled jobs can be retried")
        return self.submit(
            job_type=original.type,
            payload=dict(original.payload),
            requested_by=actor,
            timeout_seconds=original.timeout_seconds,
            max_attempts=original.max_attempts,
            retry_of=original.id,
        )

    # -------------------------------------------------------- worker transitions

    def claim_next(self, worker_id: str) -> JobRow | None:
        """Atomically move the oldest queued job to running. None if the queue is empty.

        Losing the compare-and-set race to another worker is not "empty": look at the queue again.
        """
        for _ in range(CLAIM_ATTEMPTS):
            outcome = self._try_claim(worker_id)
            if outcome is _EMPTY:
                return None
            if isinstance(outcome, uuid.UUID):
                return self.get(outcome)
        return None

    def _try_claim(self, worker_id: str) -> object:
        """One claim attempt: the claimed id, None if another worker won, or _EMPTY."""
        with self._sessions() as session, session.begin():
            candidate = session.scalars(
                select(JobRow.id)
                .where(JobRow.status == JobStatus.QUEUED.value)
                .order_by(JobRow.created_at, JobRow.id)
                .limit(1)
            ).first()
            if candidate is None:
                return _EMPTY
            now = now_utc()
            claimed = session.execute(
                update(JobRow)
                .where(JobRow.id == candidate, JobRow.status == JobStatus.QUEUED.value)
                .values(
                    status=JobStatus.RUNNING.value,
                    worker_id=worker_id,
                    started_at=now,
                    heartbeat_at=now,
                    attempts=JobRow.attempts + 1,
                    cancel_requested=False,
                    finished_at=None,
                )
            )
            return candidate if _rowcount(claimed) == 1 else None

    def heartbeat(self, job_id: uuid.UUID, worker_id: str) -> bool:
        with self._sessions() as session, session.begin():
            result = session.execute(
                update(JobRow)
                .where(
                    JobRow.id == job_id,
                    JobRow.status == JobStatus.RUNNING.value,
                    JobRow.worker_id == worker_id,
                )
                .values(heartbeat_at=now_utc())
            )
            return bool(_rowcount(result))

    def is_cancel_requested(self, job_id: uuid.UUID) -> bool:
        with self._sessions() as session:
            row = session.get(JobRow, job_id)
            return bool(row and row.cancel_requested)

    def _finish(
        self,
        job_id: uuid.UUID,
        worker_id: str,
        *,
        status: JobStatus,
        result: dict[str, Any] | None = None,
        error: str | None = None,
    ) -> bool:
        with self._sessions() as session, session.begin():
            outcome = session.execute(
                update(JobRow)
                .where(
                    JobRow.id == job_id,
                    JobRow.status == JobStatus.RUNNING.value,
                    JobRow.worker_id == worker_id,
                )
                .values(
                    status=status.value,
                    result=result,
                    error=error[:ERROR_LIMIT] if error else None,
                    finished_at=now_utc(),
                )
            )
            return bool(_rowcount(outcome))

    def complete(self, job_id: uuid.UUID, worker_id: str, result: dict[str, Any]) -> bool:
        return self._finish(job_id, worker_id, status=JobStatus.SUCCEEDED, result=result)

    def mark_cancelled(self, job_id: uuid.UUID, worker_id: str) -> bool:
        return self._finish(job_id, worker_id, status=JobStatus.CANCELLED)

    def fail(self, job_id: uuid.UUID, worker_id: str, error: str) -> JobStatus | None:
        """Fail a running job, or requeue it while attempts remain. Returns the new status."""
        with self._sessions() as session, session.begin():
            row = session.get(JobRow, job_id)
            if row is None or row.status != JobStatus.RUNNING.value or row.worker_id != worker_id:
                return None
            if row.attempts < row.max_attempts:
                row.status = JobStatus.QUEUED.value
                row.worker_id = None
                row.error = error[:ERROR_LIMIT]
                return JobStatus.QUEUED
            row.status = JobStatus.FAILED.value
            row.error = error[:ERROR_LIMIT]
            row.finished_at = now_utc()
            return JobStatus.FAILED

    def reap_stale(self, stale_seconds: int) -> int:
        """Handle jobs whose worker died (no heartbeat): requeue or fail. Returns how many."""
        cutoff = now_utc() - timedelta(seconds=stale_seconds)
        handled = 0
        with self._sessions() as session, session.begin():
            rows = session.scalars(
                select(JobRow).where(
                    JobRow.status == JobStatus.RUNNING.value, JobRow.heartbeat_at < cutoff
                )
            ).all()
            for row in rows:
                if row.attempts < row.max_attempts:
                    row.status = JobStatus.QUEUED.value
                    row.worker_id = None
                    row.error = "worker lost; requeued"
                else:
                    row.status = JobStatus.FAILED.value
                    row.error = "worker lost (no heartbeat)"
                    row.finished_at = now_utc()
                Repository.audit_in(
                    session, "system", "job.reaped", str(row.id), {"now": row.status}
                )
                handled += 1
        return handled

    def counts_by_status(self) -> dict[str, int]:
        with self._sessions() as session:
            rows = session.execute(
                select(JobRow.status, func.count()).group_by(JobRow.status)
            ).all()
        return {str(status): int(count) for status, count in rows}
