import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import {
  PASSWORD,
  SERVICE_TOKEN,
  SESSION_TOKEN,
  apiError,
  createFakeApi,
  urlOf,
  platform,
} from './test/fakeApi';
import { TOKEN_KEY, renderApp } from './test/helpers';

async function signIn(username = 'alice', password = PASSWORD) {
  await userEvent.type(screen.getByLabelText('Username'), username);
  await userEvent.type(screen.getByLabelText('Password'), password);
  await userEvent.click(screen.getByRole('button', { name: 'Sign in' }));
}

describe('login', () => {
  it('shows the login form when signed out and no navigation', () => {
    renderApp(createFakeApi(), '/', { signedIn: false });
    expect(screen.getByLabelText('Username')).toBeInTheDocument();
    expect(screen.getByLabelText('Password')).toHaveAttribute('type', 'password');
    expect(screen.queryByRole('navigation')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Sign in' })).toBeDisabled();
  });

  it('signs in with credentials, stores the SESSION token in sessionStorage only', async () => {
    const api = createFakeApi('operator');
    renderApp(api, '/', { signedIn: false });
    await signIn();
    expect(await screen.findByRole('heading', { name: 'Overview' })).toBeInTheDocument();
    expect(await screen.findByText(platform.version)).toBeInTheDocument();
    expect(sessionStorage.getItem(TOKEN_KEY)).toBe(SESSION_TOKEN);
    expect(localStorage.length).toBe(0);
    // the password is never put into storage or sent anywhere but the login call
    expect(JSON.stringify(Object.entries(sessionStorage))).not.toContain(PASSWORD);
    expect(api.called('POST /api/v1/auth/login')).toHaveLength(1);
    expect(screen.getByLabelText('My account')).toHaveTextContent('operator');
  });

  it('rejects wrong credentials without storing anything', async () => {
    renderApp(createFakeApi(), '/', { signedIn: false });
    await signIn('alice', 'wrong-password-123');
    expect(await screen.findByRole('alert')).toHaveTextContent('Invalid username or password.');
    expect(sessionStorage.getItem(TOKEN_KEY)).toBeNull();
    expect(screen.getByLabelText('Password')).toBeInTheDocument();
  });

  it('shows non-auth failures of the login call', async () => {
    const api = createFakeApi();
    const failing = (() =>
      Promise.resolve(apiError(500, 'internal_error', 'boom'))) as typeof fetch;
    renderApp({ ...api, fetch: failing }, '/', { signedIn: false });
    await signIn();
    expect(await screen.findByRole('alert')).toHaveTextContent('boom');
  });

  it('can switch to an API token, validating it through /auth/me', async () => {
    const api = createFakeApi('auditor');
    renderApp(api, '/', { signedIn: false });
    await userEvent.click(screen.getByRole('button', { name: 'Use an API token instead' }));
    await userEvent.type(screen.getByLabelText('API token'), SERVICE_TOKEN);
    await userEvent.click(screen.getByRole('button', { name: 'Sign in' }));
    expect(await screen.findByRole('heading', { name: 'Overview' })).toBeInTheDocument();
    expect(sessionStorage.getItem(TOKEN_KEY)).toBe(SERVICE_TOKEN);
    expect(api.called('GET /api/v1/auth/me').length).toBeGreaterThan(0);
  });

  it('rejects a wrong API token', async () => {
    renderApp(createFakeApi(), '/', { signedIn: false });
    await userEvent.click(screen.getByRole('button', { name: 'Use an API token instead' }));
    await userEvent.type(screen.getByLabelText('API token'), 'nxt_wrong');
    await userEvent.click(screen.getByRole('button', { name: 'Sign in' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('token was rejected');
    expect(sessionStorage.getItem(TOKEN_KEY)).toBeNull();
    await userEvent.click(
      screen.getByRole('button', { name: 'Use username and password instead' }),
    );
    expect(screen.getByLabelText('Username')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });
});

describe('session lifecycle', () => {
  it('goes back to the login screen when the API answers 401', async () => {
    const api = createFakeApi();
    renderApp(api);
    expect(await screen.findByRole('heading', { name: 'Overview' })).toBeInTheDocument();
    api.state.sessionValid = false; // the session expired on the server; Catalog is not cached
    await userEvent.click(screen.getByRole('link', { name: 'Catalog' }));
    expect(await screen.findByLabelText('Username')).toBeInTheDocument();
    expect(sessionStorage.getItem(TOKEN_KEY)).toBeNull();
  });

  it('signs out through the API and forgets the token', async () => {
    const api = createFakeApi();
    renderApp(api);
    await screen.findByRole('heading', { name: 'Overview' });
    await userEvent.click(screen.getByRole('button', { name: 'Sign out' }));
    expect(await screen.findByLabelText('Username')).toBeInTheDocument();
    expect(sessionStorage.getItem(TOKEN_KEY)).toBeNull();
    expect(api.called('POST /api/v1/auth/logout')).toHaveLength(1);
  });

  it('still signs out locally when the token is a service token (logout answers 422)', async () => {
    const api = createFakeApi();
    sessionStorage.setItem(TOKEN_KEY, SERVICE_TOKEN);
    renderApp(api, '/', { signedIn: false });
    await screen.findByRole('heading', { name: 'Overview' });
    await userEvent.click(screen.getByRole('button', { name: 'Sign out' }));
    expect(await screen.findByLabelText('Username')).toBeInTheDocument();
    expect(sessionStorage.getItem(TOKEN_KEY)).toBeNull();
  });

  it('shows a retry when the profile cannot be loaded', async () => {
    const api = createFakeApi();
    let fail = true;
    const flaky = ((input: RequestInfo | URL, init?: RequestInit) =>
      fail && urlOf(input).endsWith('/auth/me')
        ? Promise.resolve(apiError(500, 'internal_error', 'db down'))
        : api.fetch(input, init)) as typeof fetch;
    renderApp({ ...api, fetch: flaky });
    expect(await screen.findByRole('alert')).toHaveTextContent('Cannot load your profile');
    fail = false;
    await userEvent.click(screen.getByRole('button', { name: 'Retry' }));
    await waitFor(() => {
      expect(screen.getByRole('heading', { name: 'Overview' })).toBeInTheDocument();
    });
  });

  it('redirects unknown routes to the overview', async () => {
    renderApp(createFakeApi(), '/definitely/not/a/page');
    expect(await screen.findByRole('heading', { name: 'Overview' })).toBeInTheDocument();
  });
});
