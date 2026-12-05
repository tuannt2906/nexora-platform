import { useState, type SubmitEvent } from 'react';
import { useCreateUser, useUpdateUser, useUsers } from '../api/hooks';
import { ROLES, type Role, type UserCreate, type UserOut } from '../api/types';
import { PAGE_SIZE, Pager } from '../components/Pager';
import { QueryState } from '../components/QueryState';
import { errorMessage } from '../components/errors';
import { USERNAME_PATTERN, validatePassword } from './validation';

function CreateForm() {
  const create = useCreateUser();
  const [username, setUsername] = useState('');
  const [displayName, setDisplayName] = useState('');
  const [role, setRole] = useState<Role>('viewer');
  const [password, setPassword] = useState('');
  const [problems, setProblems] = useState<{ username?: string; password?: string }>({});

  function submit(event: SubmitEvent) {
    event.preventDefault();
    const found: { username?: string; password?: string } = {};
    if (!USERNAME_PATTERN.test(username.trim()))
      found.username =
        'Use 3–64 lowercase letters, digits, dots, hyphens or underscores, starting with a letter.';
    const passwordProblem = validatePassword(password);
    if (passwordProblem) found.password = passwordProblem;
    setProblems(found);
    if (Object.keys(found).length > 0) return;
    const body: UserCreate = { username: username.trim(), password, role };
    if (displayName.trim() !== '') body.display_name = displayName.trim();
    create.mutate(body, {
      onSuccess: () => {
        setUsername('');
        setDisplayName('');
        setPassword('');
      },
    });
  }

  return (
    <form onSubmit={submit} className="card form" aria-labelledby="new-user" noValidate>
      <h2 id="new-user">Create user</h2>
      <label htmlFor="u-name">Username</label>
      <input
        id="u-name"
        value={username}
        autoComplete="off"
        aria-invalid={problems.username ? true : undefined}
        aria-describedby={problems.username ? 'u-name-err' : undefined}
        onChange={(e) => {
          setUsername(e.target.value);
        }}
      />
      {problems.username ? (
        <p id="u-name-err" className="field-error">
          {problems.username}
        </p>
      ) : null}
      <label htmlFor="u-display">Display name (optional)</label>
      <input
        id="u-display"
        value={displayName}
        onChange={(e) => {
          setDisplayName(e.target.value);
        }}
      />
      <label htmlFor="u-role">Role</label>
      <select
        id="u-role"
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
      <label htmlFor="u-password">Initial password</label>
      <input
        id="u-password"
        type="password"
        autoComplete="new-password"
        value={password}
        aria-invalid={problems.password ? true : undefined}
        aria-describedby={problems.password ? 'u-password-err' : undefined}
        onChange={(e) => {
          setPassword(e.target.value);
        }}
      />
      {problems.password ? (
        <p id="u-password-err" className="field-error">
          {problems.password}
        </p>
      ) : null}
      {create.isError ? (
        <p role="alert" className="alert alert-error">
          {errorMessage(create.error)}
        </p>
      ) : null}
      {create.isSuccess ? (
        <p role="status" className="alert alert-ok">
          User created.
        </p>
      ) : null}
      <button type="submit" className="primary" disabled={create.isPending}>
        {create.isPending ? 'Creating…' : 'Create user'}
      </button>
    </form>
  );
}

function UserRow({ user }: { user: UserOut }) {
  const update = useUpdateUser();
  const [resetting, setResetting] = useState(false);
  const [newPassword, setNewPassword] = useState('');
  const [problem, setProblem] = useState<string | undefined>();

  function reset(event: SubmitEvent) {
    event.preventDefault();
    const found = validatePassword(newPassword);
    setProblem(found);
    if (found) return;
    update.mutate(
      { username: user.username, body: { new_password: newPassword } },
      {
        onSuccess: () => {
          setResetting(false);
          setNewPassword('');
        },
      },
    );
  }

  return (
    <tr>
      <th scope="row">
        {user.username}
        {user.display_name ? <p className="muted small">{user.display_name}</p> : null}
      </th>
      <td>
        <label className="visually-hidden" htmlFor={`role-${user.username}`}>
          Role of {user.username}
        </label>
        <select
          id={`role-${user.username}`}
          value={user.role}
          disabled={update.isPending}
          onChange={(e) => {
            update.mutate({ username: user.username, body: { role: e.target.value as Role } });
          }}
        >
          {ROLES.map((r) => (
            <option key={r} value={r}>
              {r}
            </option>
          ))}
        </select>
      </td>
      <td>{user.is_active ? 'active' : <strong>deactivated</strong>}</td>
      <td>
        {user.last_login_at ? (
          <time dateTime={user.last_login_at}>{user.last_login_at}</time>
        ) : (
          'never'
        )}
      </td>
      <td className="actions">
        <button
          type="button"
          disabled={update.isPending}
          aria-label={`${user.is_active ? 'Deactivate' : 'Activate'} ${user.username}`}
          onClick={() => {
            update.mutate({ username: user.username, body: { is_active: !user.is_active } });
          }}
        >
          {user.is_active ? 'Deactivate' : 'Activate'}
        </button>
        {resetting ? (
          <form
            onSubmit={reset}
            className="inline-edit"
            aria-label={`Reset password of ${user.username}`}
          >
            <label className="visually-hidden" htmlFor={`pw-${user.username}`}>
              New password for {user.username}
            </label>
            <input
              id={`pw-${user.username}`}
              type="password"
              autoComplete="new-password"
              value={newPassword}
              onChange={(e) => {
                setNewPassword(e.target.value);
              }}
            />
            <button type="submit" className="primary">
              Set password
            </button>
            <button
              type="button"
              onClick={() => {
                setResetting(false);
              }}
            >
              Cancel
            </button>
            {problem ? <span className="field-error">{problem}</span> : null}
          </form>
        ) : (
          <button
            type="button"
            aria-label={`Reset password of ${user.username}`}
            onClick={() => {
              setResetting(true);
            }}
          >
            Reset password
          </button>
        )}
        {update.isError ? (
          <span role="alert" className="field-error">
            {errorMessage(update.error)}
          </span>
        ) : null}
      </td>
    </tr>
  );
}

export function Users() {
  const [offset, setOffset] = useState(0);
  const users = useUsers({ limit: PAGE_SIZE, offset });
  return (
    <>
      <h1>Users</h1>
      <CreateForm />
      <QueryState query={users}>
        {({ items, total }) => (
          <>
            <table>
              <thead>
                <tr>
                  <th scope="col">Username</th>
                  <th scope="col">Role</th>
                  <th scope="col">State</th>
                  <th scope="col">Last login (UTC)</th>
                  <th scope="col">
                    <span className="visually-hidden">Actions</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {items.map((u) => (
                  <UserRow key={u.username} user={u} />
                ))}
              </tbody>
            </table>
            <Pager total={total} offset={offset} onChange={setOffset} />
          </>
        )}
      </QueryState>
    </>
  );
}
