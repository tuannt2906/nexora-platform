import { screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { ROLES, type Role } from './api/types';
import { createFakeApi } from './test/fakeApi';
import { renderApp } from './test/helpers';

const NAV: Record<Role, string[]> = {
  viewer: ['Overview', 'Modules', 'Adapters', 'Connections', 'Catalog', 'Jobs'],
  operator: ['Overview', 'Modules', 'Adapters', 'Connections', 'Catalog', 'Jobs'],
  auditor: ['Overview', 'Modules', 'Adapters', 'Connections', 'Catalog', 'Jobs', 'Audit log'],
  admin: [
    'Overview',
    'Modules',
    'Adapters',
    'Connections',
    'Catalog',
    'Jobs',
    'Audit log',
    'Users',
    'API tokens',
  ],
};

const GUARDED: { path: string; permission: string; allowed: Role[] }[] = [
  { path: '/audit', permission: 'audit:read', allowed: ['auditor', 'admin'] },
  { path: '/admin/users', permission: 'users:manage', allowed: ['admin'] },
  { path: '/admin/tokens', permission: 'tokens:manage', allowed: ['admin'] },
];

describe.each(ROLES)('role %s', (role) => {
  it('sees exactly the navigation its permissions allow', async () => {
    renderApp(createFakeApi(role));
    await screen.findByRole('heading', { name: 'Overview' });
    const nav = within(screen.getByRole('navigation', { name: 'Primary' }));
    const labels = nav.getAllByRole('link').map((a) => a.textContent);
    expect(labels).toEqual(NAV[role]);
    expect(screen.getByText(role, { selector: '.badge-role' })).toBeInTheDocument();
  });

  it.each(GUARDED)('direct access to $path', async ({ path, permission, allowed }) => {
    const api = createFakeApi(role);
    renderApp(api, path);
    if (allowed.includes(role)) {
      expect(screen.queryByText('Not allowed')).not.toBeInTheDocument();
      await screen.findByRole('heading', { level: 1 });
      expect(screen.queryByText('Not allowed')).not.toBeInTheDocument();
    } else {
      expect(await screen.findByText('Not allowed')).toBeInTheDocument();
      expect(screen.getByRole('alert')).toHaveTextContent(permission);
      expect(screen.getByRole('alert')).toHaveTextContent(role);
      // the page itself never fired its data requests
      expect(
        api.calls.some(
          (c) =>
            c.path === '/api/v1/users' ||
            c.path === '/api/v1/tokens' ||
            c.path === '/api/v1/audit-events',
        ),
      ).toBe(false);
    }
  });
});

describe('connections page by role', () => {
  it('viewer is read-only: no create form, no actions, no health probe call', async () => {
    const api = createFakeApi('viewer');
    renderApp(api, '/connections');
    expect(await screen.findByText('trino-main')).toBeInTheDocument();
    expect(screen.queryByText('Register engine connection')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Edit|Delete|Check job/ })).not.toBeInTheDocument();
    expect(screen.getByText('requires operator')).toBeInTheDocument();
    expect(api.called('GET /api/v1/health/connections')).toHaveLength(0);
  });

  it('operator can write and probe', async () => {
    renderApp(createFakeApi('operator'), '/connections');
    expect(await screen.findByText('Register engine connection')).toBeInTheDocument();
    expect(await screen.findByText('healthy')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Edit trino-main' })).toBeInTheDocument();
  });
});
