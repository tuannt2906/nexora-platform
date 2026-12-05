import { Link, useParams } from 'react-router-dom';
import { useJob } from '../api/hooks';
import { StatusBadge } from '../components/Badges';
import { QueryState } from '../components/QueryState';
import { JobActions } from './Jobs';

export function JobDetail() {
  const { id = '' } = useParams();
  const job = useJob(id);
  return (
    <>
      <p>
        <Link to="/jobs">← All jobs</Link>
      </p>
      <QueryState query={job}>
        {(j) => (
          <>
            <h1>
              Job <code>{j.id.slice(0, 8)}</code> <StatusBadge status={j.status} />
            </h1>
            <dl className="kv card">
              <dt>Id</dt>
              <dd>
                <code>{j.id}</code>
              </dd>
              <dt>Type</dt>
              <dd>
                <code>{j.type}</code>
              </dd>
              <dt>Requested by</dt>
              <dd>{j.requested_by}</dd>
              <dt>Created</dt>
              <dd>{j.created_at}</dd>
              <dt>Started</dt>
              <dd>{j.started_at ?? '—'}</dd>
              <dt>Finished</dt>
              <dd>{j.finished_at ?? '—'}</dd>
              <dt>Attempts</dt>
              <dd>
                {j.attempts} of {j.max_attempts} (timeout {j.timeout_seconds}s)
              </dd>
              {j.retry_of ? (
                <>
                  <dt>Retry of</dt>
                  <dd>
                    <Link to={`/jobs/${j.retry_of}`}>{j.retry_of.slice(0, 8)}</Link>
                  </dd>
                </>
              ) : null}
            </dl>
            <p className="actions">
              <JobActions job={j} />
            </p>
            {j.error ? (
              <div role="alert" className="alert alert-error">
                <strong>Error.</strong> {j.error}
              </div>
            ) : null}
            <h2>Payload</h2>
            <pre className="json">{JSON.stringify(j.payload, null, 2)}</pre>
            <h2>Result</h2>
            {j.result ? (
              <pre className="json">{JSON.stringify(j.result, null, 2)}</pre>
            ) : (
              <p className="muted">No result yet.</p>
            )}
          </>
        )}
      </QueryState>
    </>
  );
}
