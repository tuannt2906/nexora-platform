import { useState, type SubmitEvent } from 'react';
import { useAuth } from '../api/auth';
import { useChangePassword } from '../api/hooks';
import { errorMessage } from '../components/errors';
import { validatePassword } from './validation';

export function Account() {
  const { me } = useAuth();
  const change = useChangePassword();
  const [current, setCurrent] = useState('');
  const [next, setNext] = useState('');
  const [confirm, setConfirm] = useState('');
  const [problem, setProblem] = useState<string | undefined>();

  function submit(event: SubmitEvent) {
    event.preventDefault();
    const found =
      validatePassword(next) ?? (next !== confirm ? 'The passwords do not match.' : undefined);
    setProblem(found);
    if (found) return;
    change.mutate(
      { current, next },
      {
        onSuccess: () => {
          setCurrent('');
          setNext('');
          setConfirm('');
        },
      },
    );
  }

  return (
    <>
      <h1>My account</h1>
      <dl className="kv card">
        <dt>Signed in as</dt>
        <dd>{me.username ?? me.subject}</dd>
        <dt>Role</dt>
        <dd>{me.role}</dd>
        <dt>Session type</dt>
        <dd>{me.kind === 'session' ? 'user session' : 'service token'}</dd>
        <dt>Permissions</dt>
        <dd>
          <ul className="chips">
            {me.permissions.map((p) => (
              <li key={p}>
                <code>{p}</code>
              </li>
            ))}
          </ul>
        </dd>
      </dl>

      {me.kind === 'session' ? (
        <form onSubmit={submit} className="card form" aria-labelledby="pw-title" noValidate>
          <h2 id="pw-title">Change password</h2>
          <p className="muted small">
            Your other sessions are signed out when the password changes.
          </p>
          <label htmlFor="pw-current">Current password</label>
          <input
            id="pw-current"
            type="password"
            autoComplete="current-password"
            value={current}
            onChange={(e) => {
              setCurrent(e.target.value);
            }}
          />
          <label htmlFor="pw-new">New password</label>
          <input
            id="pw-new"
            type="password"
            autoComplete="new-password"
            value={next}
            onChange={(e) => {
              setNext(e.target.value);
            }}
          />
          <label htmlFor="pw-confirm">Repeat new password</label>
          <input
            id="pw-confirm"
            type="password"
            autoComplete="new-password"
            value={confirm}
            onChange={(e) => {
              setConfirm(e.target.value);
            }}
          />
          {problem ? (
            <p role="alert" className="field-error">
              {problem}
            </p>
          ) : null}
          {change.isError ? (
            <p role="alert" className="alert alert-error">
              {errorMessage(change.error)}
            </p>
          ) : null}
          {change.isSuccess ? (
            <p role="status" className="alert alert-ok">
              Password changed.
            </p>
          ) : null}
          <button type="submit" className="primary" disabled={change.isPending || current === ''}>
            {change.isPending ? 'Saving…' : 'Change password'}
          </button>
        </form>
      ) : (
        <p className="muted">Service tokens have no password; revoke them under API tokens.</p>
      )}
    </>
  );
}
