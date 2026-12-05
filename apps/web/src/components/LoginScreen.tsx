import { useState, type SubmitEvent } from 'react';
import { ApiError } from '../api/client';
import { useSession } from '../api/context';
import { errorMessage } from './errors';

export function LoginScreen() {
  const { loginWithPassword, loginWithToken } = useSession();
  const [useToken, setUseToken] = useState(false);
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [token, setToken] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(event: SubmitEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      if (useToken) await loginWithToken(token.trim());
      else await loginWithPassword(username.trim(), password);
    } catch (err) {
      setError(
        err instanceof ApiError && err.status === 401
          ? useToken
            ? 'The token was rejected by the Control Plane.'
            : 'Invalid username or password.'
          : errorMessage(err),
      );
    } finally {
      setBusy(false);
    }
  }

  const ready = useToken ? token.trim() !== '' : username.trim() !== '' && password !== '';

  return (
    <main className="token-screen">
      <form onSubmit={(e) => void submit(e)} className="card" aria-labelledby="login-title">
        <h1 id="login-title">NEXORA Control Plane</h1>
        {useToken ? (
          <>
            <p className="muted">
              Paste an API (service) token. It is kept in this browser tab only (session storage).
            </p>
            <label htmlFor="token">API token</label>
            <input
              id="token"
              name="token"
              type="password"
              autoComplete="off"
              required
              value={token}
              onChange={(e) => {
                setToken(e.target.value);
              }}
            />
          </>
        ) : (
          <>
            <p className="muted">
              Sign in with your account. The session token is kept in this browser tab only.
            </p>
            <label htmlFor="username">Username</label>
            <input
              id="username"
              name="username"
              autoComplete="username"
              required
              value={username}
              onChange={(e) => {
                setUsername(e.target.value);
              }}
            />
            <label htmlFor="password">Password</label>
            <input
              id="password"
              name="password"
              type="password"
              autoComplete="current-password"
              required
              value={password}
              onChange={(e) => {
                setPassword(e.target.value);
              }}
            />
          </>
        )}
        {error ? (
          <p role="alert" className="alert alert-error">
            {error}
          </p>
        ) : null}
        <button type="submit" className="primary" disabled={busy || !ready}>
          {busy ? 'Signing in…' : 'Sign in'}
        </button>
        <button
          type="button"
          className="link"
          onClick={() => {
            setUseToken(!useToken);
            setError(null);
          }}
        >
          {useToken ? 'Use username and password instead' : 'Use an API token instead'}
        </button>
      </form>
    </main>
  );
}
