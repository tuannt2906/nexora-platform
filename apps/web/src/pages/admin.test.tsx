import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { createFakeApi, makeUser } from '../test/fakeApi';
import { renderApp } from '../test/helpers';

describe('Users', () => {
  it('lists users and creates one after validating the form', async () => {
    const api = createFakeApi('admin');
    renderApp(api, '/admin/users');
    expect(await screen.findByRole('rowheader', { name: /admin/ })).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText('Username'), 'Bad Name');
    await userEvent.type(screen.getByLabelText('Initial password'), 'short');
    await userEvent.click(screen.getByRole('button', { name: 'Create user' }));
    expect(await screen.findByText(/Use 3–64 lowercase letters/)).toBeInTheDocument();
    expect(screen.getByText('Use at least 12 characters.')).toBeInTheDocument();
    expect(api.called('POST /api/v1/users')).toHaveLength(0);

    await userEvent.clear(screen.getByLabelText('Username'));
    await userEvent.type(screen.getByLabelText('Username'), 'carol');
    await userEvent.type(screen.getByLabelText('Display name (optional)'), 'Carol C');
    await userEvent.selectOptions(
      screen.getByLabelText('Role', { selector: '#u-role' }),
      'operator',
    );
    await userEvent.clear(screen.getByLabelText('Initial password'));
    await userEvent.type(screen.getByLabelText('Initial password'), 'a-long-enough-password');
    await userEvent.click(screen.getByRole('button', { name: 'Create user' }));
    expect(await screen.findByText('User created.')).toBeInTheDocument();
    expect(api.called('POST /api/v1/users')[0]?.body).toEqual({
      username: 'carol',
      password: 'a-long-enough-password',
      role: 'operator',
      display_name: 'Carol C',
    });
    expect(await screen.findByRole('rowheader', { name: /carol/ })).toBeInTheDocument();
  });

  it('shows duplicate-user conflicts', async () => {
    renderApp(createFakeApi('admin'), '/admin/users');
    await screen.findByRole('rowheader', { name: /admin/ });
    await userEvent.type(screen.getByLabelText('Username'), 'admin');
    await userEvent.type(screen.getByLabelText('Initial password'), 'a-long-enough-password');
    await userEvent.click(screen.getByRole('button', { name: 'Create user' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(
      "user 'admin' already exists (conflict)",
    );
  });

  it('changes role, deactivates and reactivates another user', async () => {
    const api = createFakeApi('admin');
    api.state.users.push(makeUser('carol'));
    renderApp(api, '/admin/users');
    await userEvent.selectOptions(await screen.findByLabelText('Role of carol'), 'auditor');
    await waitFor(() => {
      expect(api.state.users.find((u) => u.username === 'carol')?.role).toBe('auditor');
    });
    await userEvent.click(await screen.findByRole('button', { name: 'Deactivate carol' }));
    expect(await screen.findByText('deactivated')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Activate carol' }));
    await waitFor(() => {
      expect(screen.queryByText('deactivated')).not.toBeInTheDocument();
    });
  });

  it("shows the server's last-administrator message", async () => {
    const api = createFakeApi('admin');
    renderApp(api, '/admin/users');
    await userEvent.click(await screen.findByRole('button', { name: 'Deactivate admin' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'the last active administrator cannot be demoted or deactivated (conflict)',
    );
    await userEvent.selectOptions(screen.getByLabelText('Role of admin'), 'viewer');
    await waitFor(() => {
      expect(api.called('PATCH /api/v1/users/admin')).toHaveLength(2);
    });
    expect(api.state.users[0]?.role).toBe('admin');
  });

  it('resets a password with local validation', async () => {
    const api = createFakeApi('admin');
    api.state.users.push(makeUser('carol'));
    renderApp(api, '/admin/users');
    await userEvent.click(await screen.findByRole('button', { name: 'Reset password of carol' }));
    const form = screen.getByRole('form', { name: 'Reset password of carol' });
    await userEvent.type(within(form).getByLabelText('New password for carol'), 'short');
    await userEvent.click(within(form).getByRole('button', { name: 'Set password' }));
    expect(await within(form).findByText('Use at least 12 characters.')).toBeInTheDocument();
    await userEvent.clear(within(form).getByLabelText('New password for carol'));
    await userEvent.type(
      within(form).getByLabelText('New password for carol'),
      'reset-by-admin-long',
    );
    await userEvent.click(within(form).getByRole('button', { name: 'Set password' }));
    await waitFor(() => {
      expect(
        screen.queryByRole('form', { name: 'Reset password of carol' }),
      ).not.toBeInTheDocument();
    });
    expect(api.called('PATCH /api/v1/users/carol')[0]?.body).toEqual({
      new_password: 'reset-by-admin-long',
    });
  });

  it('can cancel a password reset', async () => {
    const api = createFakeApi('admin');
    api.state.users.push(makeUser('carol'));
    renderApp(api, '/admin/users');
    await userEvent.click(await screen.findByRole('button', { name: 'Reset password of carol' }));
    await userEvent.click(
      within(screen.getByRole('form', { name: 'Reset password of carol' })).getByRole('button', {
        name: 'Cancel',
      }),
    );
    expect(screen.getByRole('button', { name: 'Reset password of carol' })).toBeInTheDocument();
  });
});

describe('API tokens', () => {
  it('shows a new token exactly once and never stores it', async () => {
    const api = createFakeApi('admin');
    renderApp(api, '/admin/tokens');
    await screen.findByRole('heading', { name: 'API tokens' });
    await userEvent.type(screen.getByLabelText('Name'), 'ci-bot');
    await userEvent.selectOptions(
      screen.getByLabelText('Role', { selector: '#t-role' }),
      'operator',
    );
    await userEvent.type(screen.getByLabelText(/Expires in/), '30');
    await userEvent.click(screen.getByRole('button', { name: 'Create token' }));

    const box = await screen.findByRole('alert', { name: /created/ });
    expect(within(box).getByText('Copy it now.')).toBeInTheDocument();
    expect(within(box).getByTestId('new-token-value')).toHaveTextContent('nxt_one_time_secret_1');
    expect(api.called('POST /api/v1/tokens')[0]?.body).toEqual({
      name: 'ci-bot',
      role: 'operator',
      expires_in_days: 30,
    });
    expect(JSON.stringify(Object.entries(sessionStorage))).not.toContain('nxt_one_time_secret');
    expect(localStorage.length).toBe(0);

    // the list shows the token's metadata, never its value
    const row = (await screen.findByRole('rowheader', { name: 'ci-bot' })).closest(
      'tr',
    ) as HTMLElement;
    expect(within(row).getByText('active')).toBeInTheDocument();
    expect(row).not.toHaveTextContent('nxt_one_time_secret');

    await userEvent.click(screen.getByRole('button', { name: /dismiss/ }));
    expect(screen.queryByTestId('new-token-value')).not.toBeInTheDocument();
    expect(screen.queryByText(/nxt_one_time_secret/)).not.toBeInTheDocument();
  });

  it('copies the token to the clipboard and reports failures', async () => {
    const api = createFakeApi('admin');
    renderApp(api, '/admin/tokens');
    await screen.findByRole('heading', { name: 'API tokens' });
    await userEvent.type(screen.getByLabelText('Name'), 'robot');
    await userEvent.click(screen.getByRole('button', { name: 'Create token' }));
    await screen.findByTestId('new-token-value');

    const writeText = vi.fn(() => Promise.resolve());
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true });
    await userEvent.click(screen.getByRole('button', { name: 'Copy token' }));
    expect(await screen.findByText('Copied.')).toBeInTheDocument();
    expect(writeText).toHaveBeenCalledWith('nxt_one_time_secret_1');

    writeText.mockRejectedValueOnce(new Error('denied'));
    await userEvent.click(screen.getByRole('button', { name: 'Copy token' }));
    expect(await screen.findByText(/Copy failed/)).toBeInTheDocument();
  });

  it('validates the name and the expiry', async () => {
    const api = createFakeApi('admin');
    renderApp(api, '/admin/tokens');
    await screen.findByRole('heading', { name: 'API tokens' });
    await userEvent.type(screen.getByLabelText('Name'), 'X');
    await userEvent.type(screen.getByLabelText(/Expires in/), '400');
    await userEvent.click(screen.getByRole('button', { name: 'Create token' }));
    expect(await screen.findByText(/Use 3–64 lowercase letters/)).toBeInTheDocument();
    expect(screen.getByText(/Enter 1–365 days/)).toBeInTheDocument();
    expect(api.called('POST /api/v1/tokens')).toHaveLength(0);
  });

  it('revokes a token after confirmation', async () => {
    const api = createFakeApi('admin');
    api.state.tokens.push({
      id: 't-1',
      name: 'old-bot',
      role: 'viewer',
      created_by: 'user:admin',
      created_at: '2026-12-01T10:00:00Z',
      expires_at: null,
      revoked_at: null,
      last_used_at: null,
    });
    api.state.tokens.push({
      id: 't-2',
      name: 'gone-bot',
      role: 'viewer',
      created_by: 'user:admin',
      created_at: '2026-12-01T10:00:00Z',
      expires_at: '2026-01-01T00:00:00Z',
      revoked_at: null,
      last_used_at: null,
    });
    renderApp(api, '/admin/tokens');
    const expired = (await screen.findByRole('rowheader', { name: 'gone-bot' })).closest(
      'tr',
    ) as HTMLElement;
    expect(within(expired).getByText('expired')).toBeInTheDocument();
    expect(within(expired).queryByRole('button')).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: 'Revoke old-bot' }));
    await userEvent.click(screen.getByRole('button', { name: 'Confirm revoke old-bot' }));
    await waitFor(() => {
      expect(api.called('DELETE /api/v1/tokens/t-1')).toHaveLength(1);
    });
    expect(await screen.findByText('revoked')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Revoke old-bot' })).not.toBeInTheDocument();
  });
});
