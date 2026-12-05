import { useState, type SubmitEvent } from 'react';
import { Link } from 'react-router-dom';
import { useAuth } from '../api/auth';
import {
  useAllConnections,
  useConnectionsHealth,
  useCreateConnection,
  useDeleteConnection,
  useSubmitJob,
  useUpdateConnection,
} from '../api/hooks';
import {
  ENGINE_KINDS,
  type ConnectionCreate,
  type ConnectionOut,
  type ConnectionPatch,
  type EngineKind,
} from '../api/types';
import { HealthBadge, MaturityBadge } from '../components/Badges';
import { ConfirmButton } from '../components/ConfirmButton';
import { QueryState } from '../components/QueryState';
import { errorMessage } from '../components/errors';
import { validateConnection, type FormErrors } from './validation';

function FieldError({ id, message }: { id: string; message: string | undefined }) {
  return message ? (
    <p id={id} className="field-error">
      {message}
    </p>
  ) : null;
}

function CreateForm() {
  const create = useCreateConnection();
  const [kind, setKind] = useState<EngineKind>('trino');
  const [name, setName] = useState('');
  const [endpoint, setEndpoint] = useState('');
  const [secretRef, setSecretRef] = useState('');
  const [errors, setErrors] = useState<FormErrors>({});

  function submit(event: SubmitEvent) {
    event.preventDefault();
    const found = validateConnection({ name, endpoint, secretRef });
    setErrors(found);
    if (Object.keys(found).length > 0) return;
    const body: ConnectionCreate = { kind, name: name.trim(), endpoint: endpoint.trim() };
    if (secretRef.trim() !== '') body.secret_ref = secretRef.trim();
    create.mutate(body, {
      onSuccess: () => {
        setName('');
        setEndpoint('');
        setSecretRef('');
      },
    });
  }

  return (
    <form onSubmit={submit} className="card form" aria-labelledby="new-conn" noValidate>
      <h2 id="new-conn">Register engine connection</h2>

      <label htmlFor="kind">Engine kind</label>
      <select
        id="kind"
        value={kind}
        onChange={(e) => {
          setKind(e.target.value as EngineKind);
        }}
      >
        {ENGINE_KINDS.map((k) => (
          <option key={k} value={k}>
            {k}
          </option>
        ))}
      </select>

      <label htmlFor="name">Name</label>
      <input
        id="name"
        value={name}
        aria-invalid={errors.name ? true : undefined}
        aria-describedby={errors.name ? 'name-err' : undefined}
        onChange={(e) => {
          setName(e.target.value);
        }}
      />
      <FieldError id="name-err" message={errors.name} />

      <label htmlFor="endpoint">Endpoint</label>
      <input
        id="endpoint"
        value={endpoint}
        placeholder="http://trino.data.svc:8080"
        aria-invalid={errors.endpoint ? true : undefined}
        aria-describedby={errors.endpoint ? 'endpoint-err' : undefined}
        onChange={(e) => {
          setEndpoint(e.target.value);
        }}
      />
      <FieldError id="endpoint-err" message={errors.endpoint} />

      <label htmlFor="secret_ref">Secret reference (optional)</label>
      <input
        id="secret_ref"
        value={secretRef}
        placeholder="k8s://nexora/trino-credentials"
        aria-describedby="secret-help"
        onChange={(e) => {
          setSecretRef(e.target.value);
        }}
      />
      <p id="secret-help" className="muted small">
        This is a <strong>reference</strong> to a secret held in your external secret manager —
        never paste a password or token here.
      </p>

      {create.isError ? (
        <p role="alert" className="alert alert-error">
          {errorMessage(create.error)}
        </p>
      ) : null}
      {create.isSuccess ? (
        <p role="status" className="alert alert-ok">
          Connection registered.
        </p>
      ) : null}
      <button type="submit" className="primary" disabled={create.isPending}>
        {create.isPending ? 'Saving…' : 'Register connection'}
      </button>
    </form>
  );
}

function EditForm({ connection, onDone }: { connection: ConnectionOut; onDone: () => void }) {
  const update = useUpdateConnection();
  const [endpoint, setEndpoint] = useState(connection.endpoint);
  const [secretRef, setSecretRef] = useState(connection.secret_ref ?? '');
  const [errors, setErrors] = useState<FormErrors>({});
  const name = connection.name;

  function submit(event: SubmitEvent) {
    event.preventDefault();
    const found = validateConnection({ name, endpoint, secretRef });
    setErrors(found);
    if (Object.keys(found).length > 0) return;
    const body: ConnectionPatch = {};
    if (endpoint.trim() !== connection.endpoint) body.endpoint = endpoint.trim();
    if (secretRef.trim() === '') {
      if (connection.secret_ref !== null) body.clear_secret_ref = true;
    } else if (secretRef.trim() !== connection.secret_ref) {
      body.secret_ref = secretRef.trim();
    }
    if (Object.keys(body).length === 0) {
      onDone();
      return;
    }
    update.mutate({ name, body }, { onSuccess: onDone });
  }

  return (
    <form onSubmit={submit} className="form inline-edit" aria-label={`Edit ${name}`} noValidate>
      <label htmlFor={`edit-endpoint-${name}`}>Endpoint</label>
      <input
        id={`edit-endpoint-${name}`}
        value={endpoint}
        aria-invalid={errors.endpoint ? true : undefined}
        aria-describedby={errors.endpoint ? `edit-endpoint-err-${name}` : undefined}
        onChange={(e) => {
          setEndpoint(e.target.value);
        }}
      />
      <FieldError id={`edit-endpoint-err-${name}`} message={errors.endpoint} />
      <label htmlFor={`edit-secret-${name}`}>Secret reference (empty clears it)</label>
      <input
        id={`edit-secret-${name}`}
        value={secretRef}
        onChange={(e) => {
          setSecretRef(e.target.value);
        }}
      />
      {update.isError ? (
        <p role="alert" className="alert alert-error">
          {errorMessage(update.error)}
        </p>
      ) : null}
      <span className="actions">
        <button type="submit" className="primary" disabled={update.isPending}>
          {update.isPending ? 'Saving…' : 'Save'}
        </button>
        <button type="button" onClick={onDone}>
          Cancel
        </button>
      </span>
    </form>
  );
}

function CheckJobButton({ name }: { name: string }) {
  const submit = useSubmitJob();
  return (
    <>
      <button
        type="button"
        disabled={submit.isPending}
        aria-label={`Run health check job for ${name}`}
        onClick={() => {
          submit.mutate({ type: 'connection.health_check', payload: { connection: name } });
        }}
      >
        Check job
      </button>
      {submit.isSuccess ? (
        <Link to={`/jobs/${submit.data.id}`} className="small">
          job {submit.data.id.slice(0, 8)}
        </Link>
      ) : null}
      {submit.isError ? (
        <span role="alert" className="field-error">
          {errorMessage(submit.error)}
        </span>
      ) : null}
    </>
  );
}

function DeleteAction({ name }: { name: string }) {
  const del = useDeleteConnection();
  return (
    <>
      <ConfirmButton
        label="Delete"
        subject={name}
        disabled={del.isPending}
        onConfirm={() => {
          del.mutate(name);
        }}
      />
      {del.isError ? (
        <span role="alert" className="field-error">
          {errorMessage(del.error)}
        </span>
      ) : null}
    </>
  );
}

export function Connections() {
  const { can } = useAuth();
  const canWrite = can('connections:write');
  const canProbe = can('connections:probe');
  const connections = useAllConnections();
  const health = useConnectionsHealth(canProbe);
  const healthByName = new Map((health.data ?? []).map((h) => [h.name, h]));
  const [editing, setEditing] = useState<string | null>(null);

  return (
    <>
      <h1>Engine connections</h1>
      {canWrite ? <CreateForm /> : null}
      <h2>Registered connections</h2>
      <QueryState query={connections}>
        {({ items }) =>
          items.length === 0 ? (
            <p className="muted">No connections registered yet.</p>
          ) : (
            <table>
              <thead>
                <tr>
                  <th scope="col">Name</th>
                  <th scope="col">Kind</th>
                  <th scope="col">Endpoint</th>
                  <th scope="col">Health</th>
                  <th scope="col">Adapter maturity</th>
                  <th scope="col">
                    <span className="visually-hidden">Actions</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {items.map((c) => {
                  const h = healthByName.get(c.name);
                  return (
                    <tr key={c.name}>
                      <th scope="row">{c.name}</th>
                      <td>
                        <code>{c.kind}</code>
                      </td>
                      <td>
                        {editing === c.name ? (
                          <EditForm
                            connection={c}
                            onDone={() => {
                              setEditing(null);
                            }}
                          />
                        ) : (
                          <code>{c.endpoint}</code>
                        )}
                      </td>
                      <td>
                        {h ? (
                          <>
                            <HealthBadge state={h.health.state} />{' '}
                            <span className="muted small">{h.health.detail}</span>
                          </>
                        ) : !canProbe ? (
                          <span className="muted">requires operator</span>
                        ) : health.isError ? (
                          <span className="muted">unavailable</span>
                        ) : (
                          <span className="muted">checking…</span>
                        )}
                      </td>
                      <td>{h ? <MaturityBadge maturity={h.maturity} /> : '—'}</td>
                      <td className="actions">
                        {canWrite && editing !== c.name ? (
                          <button
                            type="button"
                            aria-label={`Edit ${c.name}`}
                            onClick={() => {
                              setEditing(c.name);
                            }}
                          >
                            Edit
                          </button>
                        ) : null}
                        {can('jobs:submit') ? <CheckJobButton name={c.name} /> : null}
                        {canWrite ? <DeleteAction name={c.name} /> : null}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )
        }
      </QueryState>
    </>
  );
}
