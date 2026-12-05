"""Job lifecycle API: submit, inspect, cancel, retry."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Response

from nexora_control_plane.authz import Permission
from nexora_control_plane.container import Container
from nexora_control_plane.db import JobRow
from nexora_control_plane.identity import Principal
from nexora_control_plane.job_types import JOB_TYPES
from nexora_control_plane.jobs import JobStatus
from nexora_control_plane.schemas import JobOut, JobStatusName, JobSubmit, JobTypeInfo
from nexora_control_plane.security import get_container, require
from nexora_core.errors import ValidationFailedError

router = APIRouter(prefix="/api/v1/jobs", tags=["jobs"])


@router.get("/types", response_model=list[JobTypeInfo], summary="Job types this server can run")
def job_types(_: Principal = Depends(require(Permission.JOBS_READ))) -> list[JobTypeInfo]:  # noqa: B008
    return [JobTypeInfo(name=t.name, description=t.description) for t in JOB_TYPES.values()]


@router.get("", response_model=list[JobOut])
def list_jobs(
    response: Response,
    status: JobStatusName | None = None,
    type: str | None = Query(default=None, max_length=64),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    container: Container = Depends(get_container),  # noqa: B008
    _: Principal = Depends(require(Permission.JOBS_READ)),  # noqa: B008
) -> list[JobRow]:
    page = container.jobs.list(
        status=JobStatus(status) if status else None, job_type=type, limit=limit, offset=offset
    )
    response.headers["X-Total-Count"] = str(page.total)
    return page.items


@router.post("", response_model=JobOut, status_code=201)
def submit_job(
    body: JobSubmit,
    container: Container = Depends(get_container),  # noqa: B008
    principal: Principal = Depends(require(Permission.JOBS_SUBMIT)),  # noqa: B008
) -> JobRow:
    job_type = JOB_TYPES.get(body.type)
    if job_type is None:
        raise ValidationFailedError(
            f"unknown job type '{body.type}'",
            details={"known": sorted(JOB_TYPES)},
        )
    job_type.validate(body.payload, container)
    return container.jobs.submit(
        job_type=body.type,
        payload=body.payload,
        requested_by=principal.subject,
        timeout_seconds=body.timeout_seconds or container.settings.job_default_timeout_seconds,
        max_attempts=body.max_attempts,
    )


@router.get("/{job_id}", response_model=JobOut)
def get_job(
    job_id: uuid.UUID,
    container: Container = Depends(get_container),  # noqa: B008
    _: Principal = Depends(require(Permission.JOBS_READ)),  # noqa: B008
) -> JobRow:
    return container.jobs.get(job_id)


@router.post("/{job_id}/cancel", response_model=JobOut)
def cancel_job(
    job_id: uuid.UUID,
    container: Container = Depends(get_container),  # noqa: B008
    principal: Principal = Depends(require(Permission.JOBS_CANCEL)),  # noqa: B008
) -> JobRow:
    return container.jobs.cancel(job_id, actor=principal.subject)


@router.post("/{job_id}/retry", response_model=JobOut, status_code=201)
def retry_job(
    job_id: uuid.UUID,
    container: Container = Depends(get_container),  # noqa: B008
    principal: Principal = Depends(require(Permission.JOBS_SUBMIT)),  # noqa: B008
) -> JobRow:
    return container.jobs.retry(job_id, actor=principal.subject)
