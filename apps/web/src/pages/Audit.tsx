import { useState, type SubmitEvent } from 'react';
import { useAuditEvents } from '../api/hooks';
import { Pager } from '../components/Pager';
import { QueryState } from '../components/QueryState';

const AUDIT_PAGE_SIZE = 50;

export function Audit() {
  const [draft, setDraft] = useState({ actor: '', action: '' });
  const [applied, setApplied] = useState({ actor: '', action: '' });
  const [offset, setOffset] = useState(0);

  const filters: { actor?: string; action?: string; limit: number; offset: number } = {
    limit: AUDIT_PAGE_SIZE,
    offset,
  };
  if (applied.actor !== '') filters.actor = applied.actor;
  if (applied.action !== '') filters.action = applied.action;
  const events = useAuditEvents(filters);

  function apply(event: SubmitEvent) {
    event.preventDefault();
    setApplied({ actor: draft.actor.trim(), action: draft.action.trim() });
    setOffset(0);
  }

  return (
    <>
      <h1>Audit log</h1>
      <form onSubmit={apply} className="filters" role="search" aria-label="Filter audit events">
        <label htmlFor="af-actor">Actor</label>
        <input
          id="af-actor"
          value={draft.actor}
          placeholder="user:alice or token:ci-bot"
          onChange={(e) => {
            setDraft({ ...draft, actor: e.target.value });
          }}
        />
        <label htmlFor="af-action">Action</label>
        <input
          id="af-action"
          value={draft.action}
          placeholder="connection.created"
          onChange={(e) => {
            setDraft({ ...draft, action: e.target.value });
          }}
        />
        <button type="submit">Apply filters</button>
      </form>
      <QueryState query={events}>
        {({ items, total }) =>
          items.length === 0 ? (
            <p className="muted">No audit events match.</p>
          ) : (
            <>
              <table>
                <thead>
                  <tr>
                    <th scope="col">When (UTC)</th>
                    <th scope="col">Actor</th>
                    <th scope="col">Action</th>
                    <th scope="col">Target</th>
                    <th scope="col">Detail</th>
                    <th scope="col">Request</th>
                  </tr>
                </thead>
                <tbody>
                  {items.map((e, index) => (
                    <tr key={`${e.occurred_at}-${e.action}-${e.target}-${index.toString()}`}>
                      <td>
                        <time dateTime={e.occurred_at}>{e.occurred_at}</time>
                      </td>
                      <td>{e.actor}</td>
                      <td>
                        <code>{e.action}</code>
                      </td>
                      <td>{e.target}</td>
                      <td>
                        <code>{JSON.stringify(e.detail)}</code>
                      </td>
                      <td>
                        <code className="small">{e.request_id?.slice(0, 8) ?? '—'}</code>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <Pager total={total} offset={offset} limit={AUDIT_PAGE_SIZE} onChange={setOffset} />
            </>
          )
        }
      </QueryState>
    </>
  );
}
