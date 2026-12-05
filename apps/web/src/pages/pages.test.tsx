import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import { PASSWORD, apiError, createFakeApi, makeJob, urlOf } from '../test/fakeApi';
import { renderApp } from '../test/helpers';
import { parseTags, validateAssetName, validateConnection, validatePassword } from './validation';

describe('Overview', () => {
  it('shows platform, health and job counts', async () => {
    const api = createFakeApi('operator');
    api.state.jobs.push(
      makeJob({ status: 'succeeded' }),
      makeJob({ status: 'succeeded' }),
      makeJob(),
    );
    renderApp(api, '/');
    expect(await screen.findByText('0.2.0')).toBeInTheDocument();
    const jobs = (await screen.findByRole('heading', { name: 'Jobs' })).closest('section');
    expect(jobs).not.toBeNull();
    const scope = within(jobs as HTMLElement);
    await waitFor(() => {
      expect(scope.getByRole('link', { name: 'succeeded' }).parentElement).toHaveTextContent('2');
    });
    expect(scope.getByRole('link', { name: 'queued' }).parentElement).toHaveTextContent('1');
    // job counts only need the header, so they ask for a single row
    expect(api.called('GET /api/v1/jobs').every((c) => c.query.get('limit') === '1')).toBe(true);
    expect(await screen.findByText('healthy', { selector: 'li' })).toBeInTheDocument();
  });

  it('tells viewers that live health is for operators', async () => {
    renderApp(createFakeApi('viewer'), '/');
    expect(
      await screen.findByText(/available to operators and administrators/),
    ).toBeInTheDocument();
  });
});

describe('Modules and Adapters', () => {
  it('lists modules with maturity and criteria progress', async () => {
    renderApp(createFakeApi(), '/modules');
    const item = (await screen.findByText('Batch ingestion')).closest('li');
    expect(item).not.toBeNull();
    const scope = within(item as HTMLElement);
    expect(scope.getByText('contract')).toBeInTheDocument();
    expect(scope.getByText('1/3 criteria met')).toBeInTheDocument();
    expect(scope.getByRole('img', { name: '1 met, 1 unmet, 1 planned' })).toBeInTheDocument();
    expect(screen.getByText('functional')).toBeInTheDocument();
  });

  it('labels probe adapters as not functional', async () => {
    renderApp(createFakeApi(), '/adapters');
    expect(await screen.findByRole('note')).toHaveTextContent(/NOT verified against a live engine/);
    expect(await screen.findByText('Trino')).toBeInTheDocument();
  });
});

describe('Connections', () => {
  it('registers a connection after client-side validation', async () => {
    const api = createFakeApi('operator');
    renderApp(api, '/connections');
    await screen.findByText('trino-main');
    await userEvent.click(screen.getByRole('button', { name: 'Register connection' }));
    expect(await screen.findByText('Name is required.')).toBeInTheDocument();
    expect(api.called('POST /api/v1/connections')).toHaveLength(0);

    await userEvent.type(screen.getByLabelText('Name'), 'trino-two');
    await userEvent.type(screen.getByLabelText('Endpoint'), 'http://trino2:8080');
    await userEvent.type(screen.getByLabelText('Secret reference (optional)'), 'k8s://ns/t');
    await userEvent.click(screen.getByRole('button', { name: 'Register connection' }));
    expect(await screen.findByText('Connection registered.')).toBeInTheDocument();
    expect(api.called('POST /api/v1/connections')[0]?.body).toEqual({
      kind: 'trino',
      name: 'trino-two',
      endpoint: 'http://trino2:8080',
      secret_ref: 'k8s://ns/t',
    });
    expect(await screen.findByText('trino-two')).toBeInTheDocument();
  });

  it('shows server-side conflicts', async () => {
    renderApp(createFakeApi('operator'), '/connections');
    await screen.findByText('trino-main');
    await userEvent.type(screen.getByLabelText('Name'), 'trino-main');
    await userEvent.type(screen.getByLabelText('Endpoint'), 'http://x:1');
    await userEvent.click(screen.getByRole('button', { name: 'Register connection' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(
      "connection 'trino-main' already exists (conflict)",
    );
  });

  it('edits only what changed through PATCH and can clear the secret reference', async () => {
    const api = createFakeApi('operator');
    api.state.connections[0] = { ...api.state.connections[0]!, secret_ref: 'k8s://ns/old' };
    renderApp(api, '/connections');
    await userEvent.click(await screen.findByRole('button', { name: 'Edit trino-main' }));
    const form = screen.getByRole('form', { name: 'Edit trino-main' });
    const endpoint = within(form).getByLabelText('Endpoint');
    await userEvent.clear(endpoint);
    await userEvent.type(endpoint, 'https://trino.internal:8443');
    await userEvent.click(within(form).getByRole('button', { name: 'Save' }));
    await waitFor(() => {
      expect(screen.queryByRole('form', { name: 'Edit trino-main' })).not.toBeInTheDocument();
    });
    expect(api.called('PATCH /api/v1/connections/trino-main')[0]?.body).toEqual({
      endpoint: 'https://trino.internal:8443',
    });
    expect(await screen.findByText('https://trino.internal:8443')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: 'Edit trino-main' }));
    const second = screen.getByRole('form', { name: 'Edit trino-main' });
    await userEvent.clear(within(second).getByLabelText('Secret reference (empty clears it)'));
    await userEvent.click(within(second).getByRole('button', { name: 'Save' }));
    await waitFor(() => {
      expect(api.called('PATCH /api/v1/connections/trino-main')).toHaveLength(2);
    });
    expect(api.called('PATCH /api/v1/connections/trino-main')[1]?.body).toEqual({
      clear_secret_ref: true,
    });
  });

  it('validates edits locally and skips the call when nothing changed', async () => {
    const api = createFakeApi('operator');
    renderApp(api, '/connections');
    await userEvent.click(await screen.findByRole('button', { name: 'Edit trino-main' }));
    let form = screen.getByRole('form', { name: 'Edit trino-main' });
    await userEvent.clear(within(form).getByLabelText('Endpoint'));
    await userEvent.type(within(form).getByLabelText('Endpoint'), 'ftp://nope');
    await userEvent.click(within(form).getByRole('button', { name: 'Save' }));
    expect(
      await within(form).findByText('Only http:// and https:// URLs are allowed.'),
    ).toBeInTheDocument();
    await userEvent.click(within(form).getByRole('button', { name: 'Cancel' }));

    await userEvent.click(screen.getByRole('button', { name: 'Edit trino-main' }));
    form = screen.getByRole('form', { name: 'Edit trino-main' });
    await userEvent.click(within(form).getByRole('button', { name: 'Save' }));
    await waitFor(() => {
      expect(screen.queryByRole('form', { name: 'Edit trino-main' })).not.toBeInTheDocument();
    });
    expect(api.called('PATCH /api/v1/connections/trino-main')).toHaveLength(0);
  });

  it('deletes after confirmation only', async () => {
    const api = createFakeApi('operator');
    renderApp(api, '/connections');
    await userEvent.click(await screen.findByRole('button', { name: 'Delete trino-main' }));
    await userEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    expect(api.called('DELETE /api/v1/connections/trino-main')).toHaveLength(0);
    await userEvent.click(screen.getByRole('button', { name: 'Delete trino-main' }));
    await userEvent.click(screen.getByRole('button', { name: 'Confirm delete trino-main' }));
    expect(await screen.findByText(/No connections registered yet/)).toBeInTheDocument();
  });

  it('runs a health check job and links to it', async () => {
    const api = createFakeApi('operator');
    renderApp(api, '/connections');
    await userEvent.click(
      await screen.findByRole('button', { name: 'Run health check job for trino-main' }),
    );
    const link = await screen.findByRole('link', { name: /^job / });
    expect(api.called('POST /api/v1/jobs')[0]?.body).toEqual({
      type: 'connection.health_check',
      payload: { connection: 'trino-main' },
    });
    expect(link).toHaveAttribute('href', expect.stringMatching(/^\/jobs\//));
  });

  it('marks health as unavailable when the health call fails', async () => {
    const api = createFakeApi('operator');
    const failing = ((input: RequestInfo | URL, init?: RequestInit) =>
      urlOf(input).includes('/health/')
        ? Promise.resolve(apiError(500, 'internal_error', 'x'))
        : api.fetch(input, init)) as typeof fetch;
    renderApp({ ...api, fetch: failing }, '/connections');
    expect(await screen.findByText('unavailable')).toBeInTheDocument();
  });
});

describe('Catalog', () => {
  function seed(api: ReturnType<typeof createFakeApi>, count: number) {
    for (let i = 0; i < count; i += 1) {
      api.state.assets.push({
        id: `a${i.toString()}`,
        name: `sales.table${i.toString().padStart(2, '0')}`,
        kind: i % 2 === 0 ? 'table' : 'topic',
        connection: null,
        description: i === 3 ? 'The orders fact table' : null,
        owner: null,
        tags: i % 3 === 0 ? ['gold'] : ['raw'],
        created_by: 'user:admin',
        created_at: '2026-12-01T10:00:00Z',
        updated_at: '2026-12-01T10:00:00Z',
      });
    }
  }

  it('paginates, filters by kind/tag and searches', async () => {
    const api = createFakeApi('operator');
    seed(api, 45);
    renderApp(api, '/catalog');
    expect(await screen.findByText('sales.table00')).toBeInTheDocument();
    expect(screen.getByText('1–20 of 45')).toBeInTheDocument();
    expect(api.called('GET /api/v1/catalog/assets')[0]?.query.get('limit')).toBe('20');

    await userEvent.click(screen.getByRole('button', { name: 'Next' }));
    expect(await screen.findByText('21–40 of 45')).toBeInTheDocument();
    expect(screen.getByText('sales.table20')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Previous' }));
    expect(await screen.findByText('1–20 of 45')).toBeInTheDocument();

    await userEvent.selectOptions(screen.getByLabelText('Kind', { selector: '#f-kind' }), 'topic');
    await userEvent.click(screen.getByRole('button', { name: 'Search' }));
    await waitFor(() => {
      expect(screen.queryByText('sales.table00')).not.toBeInTheDocument();
    });
    expect(screen.getByText('sales.table01')).toBeInTheDocument();

    await userEvent.selectOptions(screen.getByLabelText('Kind', { selector: '#f-kind' }), '');
    await userEvent.type(screen.getByLabelText('Search'), 'ORDERS');
    await userEvent.click(screen.getByRole('button', { name: 'Search' }));
    expect(await screen.findByText('The orders fact table')).toBeInTheDocument();
    expect(screen.getAllByRole('row')).toHaveLength(2); // header + one match
    const last = api.called('GET /api/v1/catalog/assets').at(-1);
    expect(last?.query.get('q')).toBe('ORDERS');
    expect(last?.query.get('offset')).toBe('0');

    await userEvent.clear(screen.getByLabelText('Search'));
    await userEvent.type(screen.getByLabelText('Tag'), 'GOLD');
    await userEvent.click(screen.getByRole('button', { name: 'Search' }));
    await waitFor(() => {
      expect(api.called('GET /api/v1/catalog/assets').at(-1)?.query.get('tag')).toBe('gold');
    });
  });

  it('shows an empty state', async () => {
    renderApp(createFakeApi('operator'), '/catalog');
    expect(await screen.findByText('No assets match.')).toBeInTheDocument();
  });

  it('creates an asset with a connection and tags, rejecting bad input first', async () => {
    const api = createFakeApi('operator');
    renderApp(api, '/catalog');
    await screen.findByText('No assets match.');
    await userEvent.type(screen.getByLabelText('Name'), 'Bad Name');
    await userEvent.type(screen.getByLabelText(/^Tags/), 'ok Not_Valid!');
    await userEvent.click(screen.getByRole('button', { name: 'Register asset' }));
    expect(await screen.findByText(/Use lowercase letters, digits, dots/)).toBeInTheDocument();
    expect(screen.getByText('Invalid tag(s): not_valid!.')).toBeInTheDocument();
    expect(api.called('POST /api/v1/catalog/assets')).toHaveLength(0);

    await userEvent.clear(screen.getByLabelText('Name'));
    await userEvent.type(screen.getByLabelText('Name'), 'sales.orders');
    await userEvent.clear(screen.getByLabelText(/^Tags/));
    await userEvent.type(screen.getByLabelText(/^Tags/), 'Gold, pii gold');
    await userEvent.selectOptions(
      screen.getByLabelText('Connection', { selector: '#asset-connection' }),
      'trino-main',
    );
    await userEvent.type(
      screen.getByLabelText('Owner', { selector: '#asset-owner' }),
      'sales-team',
    );
    await userEvent.click(screen.getByRole('button', { name: 'Register asset' }));
    expect(await screen.findByText('Asset registered.')).toBeInTheDocument();
    expect(api.called('POST /api/v1/catalog/assets')[0]?.body).toEqual({
      name: 'sales.orders',
      kind: 'table',
      tags: ['gold', 'pii'],
      connection: 'trino-main',
      owner: 'sales-team',
    });
    expect(await screen.findByRole('rowheader', { name: /sales\.orders/ })).toBeInTheDocument();
  });

  it('edits and deletes an asset', async () => {
    const api = createFakeApi('operator');
    seed(api, 1);
    renderApp(api, '/catalog');
    await userEvent.click(await screen.findByRole('button', { name: 'Edit asset sales.table00' }));
    const form = screen.getByRole('form', { name: 'Edit asset sales.table00' });
    await userEvent.type(within(form).getByLabelText('Owner'), 'data-team');
    await userEvent.clear(within(form).getByLabelText('Tags'));
    await userEvent.type(within(form).getByLabelText('Tags'), 'Bad!');
    await userEvent.click(within(form).getByRole('button', { name: 'Save' }));
    expect(await within(form).findByText('Invalid tag(s): bad!.')).toBeInTheDocument();
    await userEvent.clear(within(form).getByLabelText('Tags'));
    await userEvent.type(within(form).getByLabelText('Tags'), 'silver');
    await userEvent.click(within(form).getByRole('button', { name: 'Save' }));
    expect(await screen.findByText('data-team')).toBeInTheDocument();
    expect(api.called('PATCH /api/v1/catalog/assets/sales.table00')[0]?.body).toMatchObject({
      owner: 'data-team',
      tags: ['silver'],
    });

    await userEvent.click(screen.getByRole('button', { name: 'Delete sales.table00' }));
    await userEvent.click(screen.getByRole('button', { name: 'Confirm delete sales.table00' }));
    expect(await screen.findByText('No assets match.')).toBeInTheDocument();
  });

  it('clears the connection of an asset', async () => {
    const api = createFakeApi('operator');
    seed(api, 1);
    api.state.assets[0] = { ...api.state.assets[0]!, connection: 'trino-main' };
    renderApp(api, '/catalog');
    await userEvent.click(await screen.findByRole('button', { name: 'Edit asset sales.table00' }));
    const form = screen.getByRole('form', { name: 'Edit asset sales.table00' });
    await userEvent.selectOptions(within(form).getByLabelText('Connection'), '');
    await userEvent.click(within(form).getByRole('button', { name: 'Save' }));
    await waitFor(() => {
      expect(api.called('PATCH /api/v1/catalog/assets/sales.table00')).toHaveLength(1);
    });
    expect(api.called('PATCH /api/v1/catalog/assets/sales.table00')[0]?.body).toMatchObject({
      clear_connection: true,
    });
  });

  it('is read-only for viewers', async () => {
    const api = createFakeApi('viewer');
    seed(api, 2);
    renderApp(api, '/catalog');
    expect(await screen.findByText('sales.table00')).toBeInTheDocument();
    expect(screen.getByText(/Read-only/)).toBeInTheDocument();
    expect(
      screen.queryByRole('button', { name: /Edit asset|Delete|Register asset/ }),
    ).not.toBeInTheDocument();
  });
});

describe('Audit', () => {
  it('filters by actor and action and shows the request id', async () => {
    const api = createFakeApi('auditor');
    api.state.audit.push({
      occurred_at: '2026-12-01T11:00:00Z',
      actor: 'user:alice',
      action: 'job.submitted',
      target: 'j1',
      detail: {},
      request_id: null,
    });
    renderApp(api, '/audit');
    expect(await screen.findByText('connection.created')).toBeInTheDocument();
    expect(screen.getByText('req-1234')).toBeInTheDocument();
    expect(screen.getByText('job.submitted')).toBeInTheDocument();

    await userEvent.type(screen.getByLabelText('Actor'), 'user:alice');
    await userEvent.click(screen.getByRole('button', { name: 'Apply filters' }));
    await waitFor(() => {
      expect(screen.queryByText('connection.created')).not.toBeInTheDocument();
    });
    expect(api.called('GET /api/v1/audit-events').at(-1)?.query.get('actor')).toBe('user:alice');

    await userEvent.type(screen.getByLabelText('Action'), 'nothing.here');
    await userEvent.click(screen.getByRole('button', { name: 'Apply filters' }));
    expect(await screen.findByText('No audit events match.')).toBeInTheDocument();
  });

  it('paginates with 50 rows per page', async () => {
    const api = createFakeApi('auditor');
    for (let i = 0; i < 60; i += 1)
      api.state.audit.push({
        occurred_at: '2026-12-01T10:00:00Z',
        actor: 'x',
        action: `a.${i.toString()}`,
        target: 't',
        detail: {},
        request_id: null,
      });
    renderApp(api, '/audit');
    expect(await screen.findByText('1–50 of 61')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Next' }));
    expect(await screen.findByText('51–61 of 61')).toBeInTheDocument();
  });
});

describe('Account', () => {
  async function fill(current: string, next: string, again: string) {
    await userEvent.type(screen.getByLabelText('Current password'), current);
    await userEvent.type(screen.getByLabelText('New password'), next);
    await userEvent.type(screen.getByLabelText('Repeat new password'), again);
    await userEvent.click(screen.getByRole('button', { name: 'Change password' }));
  }

  it('shows identity and permissions', async () => {
    renderApp(createFakeApi('operator'), '/account');
    expect(await screen.findByRole('heading', { name: 'My account' })).toBeInTheDocument();
    expect(screen.getByText('connections:write')).toBeInTheDocument();
    expect(screen.queryByText('users:manage')).not.toBeInTheDocument();
  });

  it('validates locally, then changes the password', async () => {
    const api = createFakeApi('operator');
    renderApp(api, '/account');
    await screen.findByLabelText('Current password');
    await fill(PASSWORD, 'short', 'short');
    expect(await screen.findByText('Use at least 12 characters.')).toBeInTheDocument();
    await userEvent.clear(screen.getByLabelText('New password'));
    await userEvent.clear(screen.getByLabelText('Repeat new password'));
    await userEvent.type(screen.getByLabelText('New password'), 'a-brand-new-password');
    await userEvent.type(screen.getByLabelText('Repeat new password'), 'a-different-password');
    await userEvent.click(screen.getByRole('button', { name: 'Change password' }));
    expect(await screen.findByText('The passwords do not match.')).toBeInTheDocument();
    expect(api.called('POST /api/v1/auth/password')).toHaveLength(0);

    await userEvent.clear(screen.getByLabelText('Repeat new password'));
    await userEvent.type(screen.getByLabelText('Repeat new password'), 'a-brand-new-password');
    await userEvent.click(screen.getByRole('button', { name: 'Change password' }));
    expect(await screen.findByText('Password changed.')).toBeInTheDocument();
    expect(api.called('POST /api/v1/auth/password')[0]?.body).toEqual({
      current_password: PASSWORD,
      new_password: 'a-brand-new-password',
    });
    expect(screen.getByLabelText('Current password')).toHaveValue('');
  });

  it('shows the server message for a wrong current password', async () => {
    renderApp(createFakeApi('operator'), '/account');
    await screen.findByLabelText('Current password');
    await fill('not-the-password', 'a-brand-new-password', 'a-brand-new-password');
    expect(await screen.findByRole('alert')).toHaveTextContent('current password is incorrect');
  });
});

describe('validation helpers', () => {
  it('validates connection names, endpoints and secret references', () => {
    expect(validateConnection({ name: '', endpoint: '', secretRef: '' })).toEqual({
      name: 'Name is required.',
      endpoint: 'Endpoint is required.',
    });
    expect(validateConnection({ name: 'Bad', endpoint: 'kafka:9092', secretRef: '' })).toEqual({
      name: 'Use lowercase letters, digits and hyphens; start and end with a letter or digit.',
    });
    expect(
      validateConnection({
        name: 'a'.repeat(64),
        endpoint: 'bad endpoint',
        secretRef: 'x'.repeat(513),
      }),
    ).toEqual({
      name: 'Name must be at most 63 characters.',
      endpoint: 'Use host[:port] or an http(s) URL.',
      secretRef: 'Reference is too long.',
    });
    expect(validateConnection({ name: 'ok', endpoint: 'https://h:1', secretRef: '' })).toEqual({});
  });

  it('parses tags and validates asset names and passwords', () => {
    expect(parseTags('Gold, pii  gold x!')).toEqual({ tags: ['gold', 'pii'], invalid: ['x!'] });
    expect(parseTags('')).toEqual({ tags: [], invalid: [] });
    expect(validateAssetName('')).toBe('Name is required.');
    expect(validateAssetName('Nope')).toMatch(/Use lowercase/);
    expect(validateAssetName('sales.orders-2')).toBeUndefined();
    expect(validatePassword('x'.repeat(11))).toBe('Use at least 12 characters.');
    expect(validatePassword('x'.repeat(12))).toBeUndefined();
  });
});
