import { useState, type SubmitEvent } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { useAuth } from '../api/auth';
import {
  useAllConnections,
  useCancelJob,
  useJobs,
  useJobTypes,
  useRetryJob,
  useSubmitJob,
} from '../api/hooks';
import { POLL_MS } from '../api/poll';
import { JOB_STATUSES, type JobInput, type JobOut, type JobStatus } from '../api/types';
import { StatusBadge } from '../components/Badges';
import { PAGE_SIZE, Pager } from '../components/Pager';
import { QueryState } from '../components/QueryState';
import { errorMessage } from '../components/errors';

export function canCancel(job: JobOut): boolean {
  return (job.status === 'queued' || job.status === 'running') && !job.cancel_requested;
}
export function canRetry(job: JobOut): boolean {
  return job.status === 'failed' || job.status === 'cancelled';
}

export function JobActions({ job }: { job: JobOut }) {
  const { can } = useAuth();
  const cancel = useCancelJob();
  const retry = useRetryJob();
  return (
    <>
      {can('jobs:cancel') && canCancel(job) ? (
        <button
          type="button"
          disabled={cancel.isPending}
          aria-label={`Cancel job ${job.id.slice(0, 8)}`}
          onClick={() => {
            cancel.mutate(job.id);
          }}
        >
          Cancel
        </button>
      ) : null}
      {job.cancel_requested && !canRetry(job) && job.status === 'running' ? (
        <span className="muted small">cancelling…</span>
      ) : null}
      {can('jobs:submit') && canRetry(job) ? (
        <button
          type="button"
          disabled={retry.isPending}
          aria-label={`Retry job ${job.id.slice(0, 8)}`}
          onClick={() => {
            retry.mutate(job.id);
          }}
        >
          Retry
        </button>
      ) : null}
      {cancel.isError ? (
        <span role="alert" className="field-error">
          {errorMessage(cancel.error)}
        </span>
      ) : null}
      {retry.isError ? (
        <span role="alert" className="field-error">
          {errorMessage(retry.error)}
        </span>
      ) : null}
      {retry.isSuccess ? (
        <Link to={`/jobs/${retry.data.id}`} className="small">
          new job {retry.data.id.slice(0, 8)}
        </Link>
      ) : null}
    </>
  );
}

function SubmitForm() {
  const types = useJobTypes();
  const connections = useAllConnections();
  const submit = useSubmitJob();
  const [type, setType] = useState('');
  const [connection, setConnection] = useState('');

  const available = types.data ?? [];
  const selected = type === '' ? (available[0]?.name ?? '') : type;
  const needsConnection = selected === 'connection.health_check';
  const names = connections.data?.items ?? [];
  const chosenConnection = connection === '' ? (names[0]?.name ?? '') : connection;

  function onSubmit(event: SubmitEvent) {
    event.preventDefault();
    const body: JobInput = { type: selected };
    if (needsConnection) body.payload = { connection: chosenConnection };
    submit.mutate(body);
  }

  return (
    <form onSubmit={onSubmit} className="card form" aria-labelledby="new-job">
      <h2 id="new-job">Submit a job</h2>
      <label htmlFor="job-type">Job type</label>
      <select
        id="job-type"
        value={selected}
        onChange={(e) => {
          setType(e.target.value);
        }}
      >
        {available.map((t) => (
          <option key={t.name} value={t.name}>
            {t.name}
          </option>
        ))}
      </select>
      {available.find((t) => t.name === selected) ? (
        <p className="muted small">{available.find((t) => t.name === selected)?.description}</p>
      ) : null}
      {needsConnection ? (
        <>
          <label htmlFor="job-connection">Connection</label>
          <select
            id="job-connection"
            value={chosenConnection}
            onChange={(e) => {
              setConnection(e.target.value);
            }}
          >
            {names.map((c) => (
              <option key={c.name} value={c.name}>
                {c.name}
              </option>
            ))}
          </select>
        </>
      ) : null}
      {submit.isError ? (
        <p role="alert" className="alert alert-error">
          {errorMessage(submit.error)}
        </p>
      ) : null}
      {submit.isSuccess ? (
        <p role="status" className="alert alert-ok">
          Job queued: <Link to={`/jobs/${submit.data.id}`}>{submit.data.id.slice(0, 8)}</Link>
        </p>
      ) : null}
      <button
        type="submit"
        className="primary"
        disabled={
          submit.isPending || selected === '' || (needsConnection && chosenConnection === '')
        }
      >
        {submit.isPending ? 'Submitting…' : 'Submit job'}
      </button>
    </form>
  );
}

function isJobStatus(value: string | null): value is JobStatus {
  return value !== null && (JOB_STATUSES as readonly string[]).includes(value);
}

export function Jobs() {
  const { can } = useAuth();
  const [params, setParams] = useSearchParams();
  const rawStatus = params.get('status');
  const status = isJobStatus(rawStatus) ? rawStatus : undefined;
  const type = params.get('type') ?? '';
  const [offset, setOffset] = useState(0);
  const types = useJobTypes();

  const filters: { status?: JobStatus; type?: string; limit: number; offset: number } = {
    limit: PAGE_SIZE,
    offset,
  };
  if (status) filters.status = status;
  if (type !== '') filters.type = type;
  const jobs = useJobs(filters);

  function setFilter(key: 'status' | 'type', value: string) {
    const next = new URLSearchParams(params);
    if (value === '') next.delete(key);
    else next.set(key, value);
    setParams(next);
    setOffset(0);
  }

  return (
    <>
      <h1>Jobs</h1>
      {can('jobs:submit') ? <SubmitForm /> : null}

      <div className="filters" role="group" aria-label="Filter jobs">
        <label htmlFor="jf-status">Status</label>
        <select
          id="jf-status"
          value={status ?? ''}
          onChange={(e) => {
            setFilter('status', e.target.value);
          }}
        >
          <option value="">All</option>
          {JOB_STATUSES.map((s) => (
            <option key={s} value={s}>
              {s}
            </option>
          ))}
        </select>
        <label htmlFor="jf-type">Type</label>
        <select
          id="jf-type"
          value={type}
          onChange={(e) => {
            setFilter('type', e.target.value);
          }}
        >
          <option value="">All</option>
          {(types.data ?? []).map((t) => (
            <option key={t.name} value={t.name}>
              {t.name}
            </option>
          ))}
        </select>
      </div>

      <QueryState query={jobs}>
        {({ items, total }) =>
          items.length === 0 ? (
            <p className="muted">No jobs match.</p>
          ) : (
            <>
              <table>
                <thead>
                  <tr>
                    <th scope="col">Job</th>
                    <th scope="col">Type</th>
                    <th scope="col">Status</th>
                    <th scope="col">Requested by</th>
                    <th scope="col">Created (UTC)</th>
                    <th scope="col">Attempts</th>
                    <th scope="col">
                      <span className="visually-hidden">Actions</span>
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {items.map((j) => (
                    <tr key={j.id}>
                      <th scope="row">
                        <Link to={`/jobs/${j.id}`}>{j.id.slice(0, 8)}</Link>
                      </th>
                      <td>
                        <code>{j.type}</code>
                      </td>
                      <td>
                        <StatusBadge status={j.status} />
                      </td>
                      <td>{j.requested_by}</td>
                      <td>
                        <time dateTime={j.created_at}>{j.created_at}</time>
                      </td>
                      <td>
                        {j.attempts}/{j.max_attempts}
                      </td>
                      <td className="actions">
                        <JobActions job={j} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <Pager total={total} offset={offset} onChange={setOffset} />
              {items.some((j) => j.status === 'queued' || j.status === 'running') ? (
                <p className="muted small" role="status">
                  Refreshing every {POLL_MS / 1000} seconds while jobs are queued or running.
                </p>
              ) : null}
            </>
          )
        }
      </QueryState>
    </>
  );
}
