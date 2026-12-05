import { describe, expect, it, vi } from 'vitest';
import { json } from '../test/fakeApi';
import { ApiError, createApiClient, queryString } from './client';

function client(fetchImpl: typeof fetch, token: string | null = 'tok') {
  const onUnauthorized = vi.fn();
  return {
    api: createApiClient({ getToken: () => token, onUnauthorized, fetchImpl }),
    onUnauthorized,
  };
}

describe('queryString', () => {
  it('skips empty and undefined values and encodes the rest', () => {
    expect(queryString({ q: 'a b', limit: 5, kind: '', tag: undefined })).toBe('?q=a+b&limit=5');
    expect(queryString({})).toBe('');
  });
});

describe('api client', () => {
  it('sends the bearer token and JSON bodies', async () => {
    const fetchImpl = vi.fn(() => Promise.resolve(json({ ok: 1 }))) as unknown as typeof fetch;
    const { api } = client(fetchImpl);
    await api.createConnection({ kind: 'trino', name: 'a', endpoint: 'http://x:1' });
    const [path, init] = (fetchImpl as unknown as ReturnType<typeof vi.fn>).mock.calls[0] as [
      string,
      RequestInit,
    ];
    expect(path).toBe('/api/v1/connections');
    expect((init.headers as Record<string, string>)['Authorization']).toBe('Bearer tok');
    expect((init.headers as Record<string, string>)['Content-Type']).toBe('application/json');
    expect(init.body).toBe('{"kind":"trino","name":"a","endpoint":"http://x:1"}');
  });

  it('omits Authorization without a token and for login', async () => {
    const fetchImpl = vi.fn(() => Promise.resolve(json({ token: 't' }))) as unknown as typeof fetch;
    const { api } = client(fetchImpl, 'tok');
    await api.login('alice', 'pw');
    const init = (fetchImpl as unknown as ReturnType<typeof vi.fn>).mock
      .calls[0]?.[1] as RequestInit;
    expect((init.headers as Record<string, string>)['Authorization']).toBeUndefined();
  });

  it('returns the total from X-Total-Count', async () => {
    const fetchImpl = (() =>
      Promise.resolve(
        json([{ name: 'a' }], 200, { 'X-Total-Count': '41' }),
      )) as unknown as typeof fetch;
    const page = await client(fetchImpl).api.assets({ limit: 1, q: 'a' });
    expect(page).toEqual({ items: [{ name: 'a' }], total: 41 });
  });

  it('falls back to the item count when the header is missing or garbage', async () => {
    for (const headers of [{}, { 'X-Total-Count': 'many' }]) {
      const fetchImpl = (() =>
        Promise.resolve(json([1, 2, 3], 200, headers))) as unknown as typeof fetch;
      expect((await client(fetchImpl).api.users()).total).toBe(3);
    }
  });

  it('maps the error envelope to ApiError and signals 401', async () => {
    const body = { error: { code: 'forbidden', message: 'nope', details: { permission: 'x' } } };
    const fetchImpl = (() => Promise.resolve(json(body, 403))) as unknown as typeof fetch;
    const { api, onUnauthorized } = client(fetchImpl);
    await expect(api.platform()).rejects.toMatchObject({
      status: 403,
      code: 'forbidden',
      message: 'nope',
      details: { permission: 'x' },
    });
    expect(onUnauthorized).not.toHaveBeenCalled();

    const unauthorized = (() =>
      Promise.resolve(
        json({ error: { code: 'unauthorized', message: 'no' } }, 401),
      )) as unknown as typeof fetch;
    const second = client(unauthorized);
    await expect(second.api.platform()).rejects.toBeInstanceOf(ApiError);
    expect(second.onUnauthorized).toHaveBeenCalledOnce();
  });

  it('does not treat a rejected login as an expired session', async () => {
    const fetchImpl = (() =>
      Promise.resolve(
        json({ error: { code: 'unauthorized', message: 'invalid credentials' } }, 401),
      )) as unknown as typeof fetch;
    const { api, onUnauthorized } = client(fetchImpl);
    await expect(api.login('a', 'b')).rejects.toMatchObject({ status: 401 });
    expect(onUnauthorized).not.toHaveBeenCalled();
  });

  it('copes with non-JSON error bodies and network failures', async () => {
    const html = (() =>
      Promise.resolve(new Response('<html>', { status: 502 }))) as unknown as typeof fetch;
    await expect(client(html).api.platform()).rejects.toMatchObject({
      status: 502,
      code: 'http_error',
    });
    const down = (() => Promise.reject(new TypeError('failed'))) as unknown as typeof fetch;
    await expect(client(down).api.platform()).rejects.toMatchObject({
      code: 'network_error',
      status: 0,
    });
  });

  it('returns undefined for 204 answers and encodes path segments', async () => {
    const fetchImpl = vi.fn(() =>
      Promise.resolve(new Response(null, { status: 204 })),
    ) as unknown as typeof fetch;
    const { api } = client(fetchImpl);
    await expect(api.deleteAsset('a/b c')).resolves.toBeUndefined();
    expect((fetchImpl as unknown as ReturnType<typeof vi.fn>).mock.calls[0]?.[0]).toBe(
      '/api/v1/catalog/assets/a%2Fb%20c',
    );
  });

  it('covers every endpoint with the right method and path', async () => {
    const seen: string[] = [];
    const fetchImpl = ((input: string, init?: RequestInit) => {
      seen.push(`${init?.method ?? 'GET'} ${input}`);
      return Promise.resolve(json([]));
    }) as unknown as typeof fetch;
    const { api } = client(fetchImpl);
    await Promise.all([
      api.me(),
      api.modules(),
      api.adapters(),
      api.connections({ limit: 5, offset: 10 }),
      api.connectionsHealth(),
      api.updateConnection('c', { endpoint: 'http://x:1' }),
      api.auditEvents({ actor: 'user:a', action: 'x', limit: 50, offset: 0 }),
      api.updateAsset('a', { owner: 'o' }),
      api.jobTypes(),
      api.jobs({ status: 'queued', type: 't', limit: 1 }),
      api.job('j1'),
      api.submitJob({ type: 't' }),
      api.cancelJob('j1'),
      api.retryJob('j1'),
      api.createUser({ username: 'u', password: 'p', role: 'viewer' }),
      api.updateUser('u', { role: 'admin' }),
      api.tokens(),
      api.createToken({ name: 'n', role: 'viewer' }),
      api.revokeToken('t1'),
      api.changePassword('a', 'b'),
      api.logout(),
    ]);
    expect(seen.sort()).toEqual(
      [
        'GET /api/v1/auth/me',
        'GET /api/v1/modules',
        'GET /api/v1/adapters',
        'GET /api/v1/connections?limit=5&offset=10',
        'GET /api/v1/health/connections',
        'PATCH /api/v1/connections/c',
        'GET /api/v1/audit-events?actor=user%3Aa&action=x&limit=50&offset=0',
        'PATCH /api/v1/catalog/assets/a',
        'GET /api/v1/jobs/types',
        'GET /api/v1/jobs?status=queued&type=t&limit=1',
        'GET /api/v1/jobs/j1',
        'POST /api/v1/jobs',
        'POST /api/v1/jobs/j1/cancel',
        'POST /api/v1/jobs/j1/retry',
        'POST /api/v1/users',
        'PATCH /api/v1/users/u',
        'GET /api/v1/tokens',
        'POST /api/v1/tokens',
        'DELETE /api/v1/tokens/t1',
        'POST /api/v1/auth/password',
        'POST /api/v1/auth/logout',
      ].sort(),
    );
  });
});
