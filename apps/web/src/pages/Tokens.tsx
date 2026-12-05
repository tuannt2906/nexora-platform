import { useState, type SubmitEvent } from 'react';
import { useCreateToken, useRevokeToken, useTokens } from '../api/hooks';
import { ROLES, type Role, type TokenCreated, type TokenInput, type TokenOut } from '../api/types';
import { ConfirmButton } from '../components/ConfirmButton';
import { PAGE_SIZE, Pager } from '../components/Pager';
import { QueryState } from '../components/QueryState';
import { errorMessage } from '../components/errors';
import { USERNAME_PATTERN } from './validation';

/** The plaintext token exists only here, in memory, until the box is dismissed. */
function NewTokenBox({ token, onDismiss }: { token: TokenCreated; onDismiss: () => void }) {
  const [copied, setCopied] = useState<'yes' | 'no' | null>(null);

  async function copy() {
    try {
      await navigator.clipboard.writeText(token.token);
      setCopied('yes');
    } catch {
      setCopied('no');
    }
  }

  return (
    <section className="alert alert-warn" role="alert" aria-labelledby="new-token-title">
      <h2 id="new-token-title">Token “{token.name}” created</h2>
      <p>
        <strong>Copy it now.</strong> It is shown only once and cannot be retrieved later; the
        server keeps only a hash.
      </p>
      <p>
        <code className="secret" data-testid="new-token-value">
          {token.token}
        </code>
      </p>
      <p className="actions">
        <button type="button" onClick={() => void copy()}>
          Copy token
        </button>
        <button type="button" onClick={onDismiss}>
          I have saved it — dismiss
        </button>
        {copied === 'yes' ? <span role="status">Copied.</span> : null}
        {copied === 'no' ? <span role="status">Copy failed: select the text manually.</span> : null}
      </p>
    </section>
  );
}

function CreateForm({ onCreated }: { onCreated: (token: TokenCreated) => void }) {
  const create = useCreateToken();
  const [name, setName] = useState('');
  const [role, setRole] = useState<Role>('viewer');
  const [days, setDays] = useState('');
  const [problems, setProblems] = useState<{ name?: string; days?: string }>({});

  function submit(event: SubmitEvent) {
    event.preventDefault();
    const found: { name?: string; days?: string } = {};
    if (!USERNAME_PATTERN.test(name.trim()))
      found.name = 'Use 3–64 lowercase letters, digits, dots, hyphens or underscores.';
    const parsedDays = days.trim() === '' ? undefined : Number.parseInt(days, 10);
    if (parsedDays !== undefined && !(parsedDays >= 1 && parsedDays <= 365))
      found.days = 'Enter 1–365 days, or leave empty for a token that never expires.';
    setProblems(found);
    if (Object.keys(found).length > 0) return;
    const body: TokenInput = { name: name.trim(), role };
    if (parsedDays !== undefined) body.expires_in_days = parsedDays;
    create.mutate(body, {
      onSuccess: (created) => {
        setName('');
        setDays('');
        onCreated(created);
      },
    });
  }

  return (
    <form onSubmit={submit} className="card form" aria-labelledby="new-token-form" noValidate>
      <h2 id="new-token-form">Create API token</h2>
      <label htmlFor="t-name">Name</label>
      <input
        id="t-name"
        value={name}
        autoComplete="off"
        aria-invalid={problems.name ? true : undefined}
        aria-describedby={problems.name ? 't-name-err' : undefined}
        onChange={(e) => {
          setName(e.target.value);
        }}
      />
      {problems.name ? (
        <p id="t-name-err" className="field-error">
          {problems.name}
        </p>
      ) : null}
      <label htmlFor="t-role">Role</label>
      <select
        id="t-role"
        value={role}
        onChange={(e) => {
          setRole(e.target.value as Role);
        }}
      >
        {ROLES.map((r) => (
          <option key={r} value={r}>
            {r}
          </option>
        ))}
      </select>
      <label htmlFor="t-days">Expires in (days, optional)</label>
      <input
        id="t-days"
        inputMode="numeric"
        value={days}
        aria-invalid={problems.days ? true : undefined}
        aria-describedby={problems.days ? 't-days-err' : undefined}
        onChange={(e) => {
          setDays(e.target.value);
        }}
      />
      {problems.days ? (
        <p id="t-days-err" className="field-error">
          {problems.days}
        </p>
      ) : null}
      {create.isError ? (
        <p role="alert" className="alert alert-error">
          {errorMessage(create.error)}
        </p>
      ) : null}
      <button type="submit" className="primary" disabled={create.isPending}>
        {create.isPending ? 'Creating…' : 'Create token'}
      </button>
    </form>
  );
}

function tokenState(token: TokenOut, now: number): string {
  if (token.revoked_at) return 'revoked';
  if (token.expires_at && Date.parse(token.expires_at) <= now) return 'expired';
  return 'active';
}

function RevokeAction({ token }: { token: TokenOut }) {
  const revoke = useRevokeToken();
  return (
    <>
      <ConfirmButton
        label="Revoke"
        subject={token.name ?? token.id}
        disabled={revoke.isPending}
        onConfirm={() => {
          revoke.mutate(token.id);
        }}
      />
      {revoke.isError ? (
        <span role="alert" className="field-error">
          {errorMessage(revoke.error)}
        </span>
      ) : null}
    </>
  );
}

export function Tokens() {
  const [offset, setOffset] = useState(0);
  const [created, setCreated] = useState<TokenCreated | null>(null);
  const tokens = useTokens({ limit: PAGE_SIZE, offset });
  const [now] = useState(() => Date.now());
  return (
    <>
      <h1>API tokens</h1>
      {created ? (
        <NewTokenBox
          token={created}
          onDismiss={() => {
            setCreated(null);
          }}
        />
      ) : null}
      <CreateForm onCreated={setCreated} />
      <QueryState query={tokens}>
        {({ items, total }) => (
          <>
            <table>
              <thead>
                <tr>
                  <th scope="col">Name</th>
                  <th scope="col">Role</th>
                  <th scope="col">State</th>
                  <th scope="col">Created by</th>
                  <th scope="col">Expires (UTC)</th>
                  <th scope="col">Last used (UTC)</th>
                  <th scope="col">
                    <span className="visually-hidden">Actions</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {items.map((t) => {
                  const state = tokenState(t, now);
                  return (
                    <tr key={t.id}>
                      <th scope="row">{t.name}</th>
                      <td>{t.role}</td>
                      <td>{state}</td>
                      <td>{t.created_by}</td>
                      <td>{t.expires_at ?? 'never'}</td>
                      <td>{t.last_used_at ?? 'never'}</td>
                      <td className="actions">
                        {state === 'active' ? <RevokeAction token={t} /> : null}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
            <Pager total={total} offset={offset} onChange={setOffset} />
          </>
        )}
      </QueryState>
    </>
  );
}
