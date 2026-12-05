import { vi } from 'vitest';
import type {
  AdapterInfo,
  AssetOut,
  AuditEvent,
  ConnectionHealth,
  ConnectionOut,
  JobOut,
  MeOut,
  ModuleSpec,
  Permission,
  PlatformInfo,
  Role,
  TokenOut,
  UserOut,
} from '../api/types';

/** Mirror of services/control-plane/.../authz.py ROLE_PERMISSIONS (the server stays authoritative). */
const READ: Permission[] = ['platform:read', 'connections:read', 'catalog:read', 'jobs:read'];
const OPERATE: Permission[] = [
  ...READ,
  'connections:write',
  'connections:probe',
  'catalog:write',
  'jobs:submit',
  'jobs:cancel',
];
export const ROLE_PERMISSIONS: Record<Role, Permission[]> = {
  viewer: READ,
  operator: OPERATE,
  auditor: [...READ, 'audit:read'],
  admin: [...OPERATE, 'audit:read', 'users:manage', 'tokens:manage'],
};

export const PASSWORD = 'correct-horse-battery';
export const SESSION_TOKEN = 'nxs_session_token_0123456789';
export const SERVICE_TOKEN = 'nxt_service_token_0123456789';

export const platform: PlatformInfo = {
  name: 'nexora-control-plane',
  version: '0.2.0',
  environment: 'test',
  git_sha: 'abc1234',
};

export const modules: ModuleSpec[] = [
  {
    id: 'ingestion',
    title: 'Batch ingestion',
    maturity: 'contract',
    summary: 'Reads batches from sources.',
    responsibilities: ['Describe source schemas'],
    public_interfaces: ['nexora_modules.ingestion.ports.IngestionSource'],
    engines: ['kafka'],
    config: [],
    depends_on: [],
    acceptance: [
      { id: 'ING-1', criterion: 'Fake satisfies the port', status: 'met' },
      { id: 'ING-2', criterion: 'Verified against a live engine', status: 'planned' },
      { id: 'ING-3', criterion: 'Retries are idempotent', status: 'unmet' },
    ],
  },
  {
    id: 'quality',
    title: 'Data quality',
    maturity: 'functional',
    summary: 'Evaluates rules.',
    responsibilities: ['Evaluate rules'],
    public_interfaces: ['nexora_modules.quality.ports.QualityEvaluator'],
    engines: [],
    config: [],
    depends_on: [],
    acceptance: [{ id: 'DQ-1', criterion: 'Rules work', status: 'met' }],
  },
];

export const adapters: AdapterInfo[] = [
  {
    kind: 'trino',
    display_name: 'Trino',
    maturity: 'probe',
    capabilities: ['health'],
    contract_doc: 'contracts/adapters/trino.md',
  },
];

export const JOB_TYPES = [
  { name: 'connection.health_check', description: 'Probe one registered connection' },
  { name: 'connections.health_sweep', description: 'Probe every registered connection' },
];

const T0 = '2026-12-01T10:00:00Z';

export function makeConnection(name: string, extra: Partial<ConnectionOut> = {}): ConnectionOut {
  return {
    name,
    kind: 'trino',
    endpoint: 'http://trino:8080',
    secret_ref: null,
    options: {},
    created_at: T0,
    ...extra,
  };
}

export function makeAsset(name: string, extra: Partial<AssetOut> = {}): AssetOut {
  return {
    id: `asset-${name}`,
    name,
    kind: 'table',
    connection: null,
    description: null,
    owner: null,
    tags: [],
    created_by: 'user:admin',
    created_at: T0,
    updated_at: T0,
    ...extra,
  };
}

let jobSeq = 0;
export function makeJob(extra: Partial<JobOut> = {}): JobOut {
  jobSeq += 1;
  const n = jobSeq.toString().padStart(8, '0');
  return {
    id: `${n}-0000-4000-8000-000000000000`,
    type: 'connections.health_sweep',
    status: 'queued',
    payload: {},
    result: null,
    error: null,
    requested_by: 'user:admin',
    created_at: T0,
    started_at: null,
    finished_at: null,
    attempts: 0,
    max_attempts: 1,
    timeout_seconds: 60,
    cancel_requested: false,
    retry_of: null,
    ...extra,
  };
}

export function makeUser(username: string, extra: Partial<UserOut> = {}): UserOut {
  return {
    username,
    display_name: null,
    role: 'viewer',
    is_active: true,
    created_at: T0,
    last_login_at: null,
    ...extra,
  };
}

export interface Call {
  method: string;
  path: string;
  query: URLSearchParams;
  body: unknown;
}

export interface FakeState {
  role: Role;
  /** Flip to false to make every authenticated call answer 401 (expired session). */
  sessionValid: boolean;
  password: string;
  users: UserOut[];
  tokens: TokenOut[];
  connections: ConnectionOut[];
  assets: AssetOut[];
  jobs: JobOut[];
  audit: AuditEvent[];
  health: Record<string, ConnectionHealth['health']['state']>;
}

export interface FakeApi {
  fetch: typeof fetch;
  state: FakeState;
  calls: Call[];
  /** Calls matching "METHOD /path" (query ignored). */
  called: (key: string) => Call[];
}

/** URL text of whatever fetch was called with. */
export function urlOf(input: RequestInfo | URL): string {
  if (typeof input === 'string') return input;
  return input instanceof URL ? input.href : input.url;
}

export function json(body: unknown, status = 200, headers: Record<string, string> = {}): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json', ...headers },
  });
}

export function apiError(
  status: number,
  code: string,
  message: string,
  details: Record<string, unknown> = {},
): Response {
  return json({ error: { code, message, details } }, status);
}

function paged(items: unknown[], query: URLSearchParams): Response {
  const limit = Number.parseInt(query.get('limit') ?? '100', 10);
  const offset = Number.parseInt(query.get('offset') ?? '0', 10);
  return json(items.slice(offset, offset + limit), 200, {
    'X-Total-Count': items.length.toString(),
  });
}

function requiredPermission(method: string, path: string): Permission | null {
  if (path.startsWith('/api/v1/auth/')) return null;
  const write = method !== 'GET';
  if (path === '/api/v1/platform' || path === '/api/v1/modules' || path === '/api/v1/adapters')
    return 'platform:read';
  if (path.endsWith('/health') || path === '/api/v1/health/connections') return 'connections:probe';
  if (path.startsWith('/api/v1/connections'))
    return write ? 'connections:write' : 'connections:read';
  if (path.startsWith('/api/v1/catalog/assets')) return write ? 'catalog:write' : 'catalog:read';
  if (path.endsWith('/cancel')) return 'jobs:cancel';
  if (path.startsWith('/api/v1/jobs')) return write ? 'jobs:submit' : 'jobs:read';
  if (path === '/api/v1/audit-events') return 'audit:read';
  if (path.startsWith('/api/v1/users')) return 'users:manage';
  if (path.startsWith('/api/v1/tokens')) return 'tokens:manage';
  return null;
}

export function createFakeApi(role: Role = 'admin'): FakeApi {
  const state: FakeState = {
    role,
    sessionValid: true,
    password: PASSWORD,
    users: [makeUser('admin', { role: 'admin', display_name: 'Administrator' })],
    tokens: [],
    connections: [makeConnection('trino-main')],
    assets: [],
    jobs: [],
    audit: [
      {
        occurred_at: '2026-12-01T10:00:00Z',
        actor: 'token:bootstrap',
        action: 'connection.created',
        target: 'trino-main',
        detail: { kind: 'trino' },
        request_id: 'req-12345678',
      },
    ],
    health: { 'trino-main': 'healthy' },
  };
  const calls: Call[] = [];
  let tokenSeq = 0;

  function me(kind: 'session' | 'service'): MeOut {
    return {
      subject: kind === 'session' ? `user:${role}` : 'token:ci-bot',
      kind,
      role,
      username: kind === 'session' ? role : null,
      permissions: ROLE_PERMISSIONS[role],
    };
  }

  function handle(
    method: string,
    path: string,
    query: URLSearchParams,
    body: unknown,
    auth: string | null,
  ): Response {
    if (path === '/api/v1/auth/login') {
      const credentials = body as { username: string; password: string };
      return credentials.password === state.password
        ? json({
            token: SESSION_TOKEN,
            expires_at: '2026-12-02T10:00:00Z',
            user: makeUser(credentials.username, { role }),
          })
        : apiError(401, 'unauthorized', 'invalid credentials');
    }
    const kind =
      auth === `Bearer ${SESSION_TOKEN}`
        ? 'session'
        : auth === `Bearer ${SERVICE_TOKEN}`
          ? 'service'
          : null;
    if (kind === null || !state.sessionValid)
      return apiError(401, 'unauthorized', 'missing or invalid bearer token');

    const needed = requiredPermission(method, path);
    if (needed !== null && !ROLE_PERMISSIONS[role].includes(needed))
      return apiError(403, 'forbidden', `permission '${needed}' is required`);

    const key = `${method} ${path}`;
    switch (key) {
      case 'GET /api/v1/auth/me':
        return json(me(kind));
      case 'POST /api/v1/auth/logout':
        return kind === 'session'
          ? new Response(null, { status: 204 })
          : apiError(
              422,
              'validation_failed',
              'service tokens are revoked with DELETE /api/v1/tokens/{id}',
            );
      case 'POST /api/v1/auth/password': {
        const b = body as { current_password: string };
        return b.current_password === state.password
          ? new Response(null, { status: 204 })
          : apiError(422, 'validation_failed', 'current password is incorrect');
      }
      case 'GET /api/v1/platform':
        return json(platform);
      case 'GET /api/v1/modules':
        return json(modules);
      case 'GET /api/v1/adapters':
        return json(adapters);
      case 'GET /api/v1/health/connections':
        return json(
          state.connections.map((c) => ({
            name: c.name,
            kind: c.kind,
            maturity: 'probe',
            health: { state: state.health[c.name] ?? 'unknown', detail: 'ok', checked_at: T0 },
          })),
        );
      case 'GET /api/v1/connections':
        return paged(state.connections, query);
      case 'POST /api/v1/connections': {
        const b = body as {
          name: string;
          kind: ConnectionOut['kind'];
          endpoint: string;
          secret_ref?: string;
        };
        if (state.connections.some((c) => c.name === b.name))
          return apiError(409, 'conflict', `connection '${b.name}' already exists`);
        const created = makeConnection(b.name, {
          kind: b.kind,
          endpoint: b.endpoint,
          secret_ref: b.secret_ref ?? null,
        });
        state.connections.push(created);
        return json(created, 201);
      }
      case 'GET /api/v1/audit-events': {
        const actor = query.get('actor');
        const action = query.get('action');
        return paged(
          state.audit.filter(
            (e) => (!actor || e.actor === actor) && (!action || e.action === action),
          ),
          query,
        );
      }
      case 'GET /api/v1/catalog/assets': {
        const q = query.get('q')?.toLowerCase();
        const kindFilter = query.get('kind');
        const tag = query.get('tag');
        return paged(
          state.assets.filter(
            (a) =>
              (!q || a.name.includes(q) || (a.description ?? '').toLowerCase().includes(q)) &&
              (!kindFilter || a.kind === kindFilter) &&
              (!tag || a.tags.includes(tag)),
          ),
          query,
        );
      }
      case 'POST /api/v1/catalog/assets': {
        const b = body as Partial<AssetOut> & { name: string; kind: string };
        if (state.assets.some((a) => a.name === b.name))
          return apiError(409, 'conflict', `asset '${b.name}' already exists`);
        const created = makeAsset(b.name, {
          kind: b.kind,
          connection: b.connection ?? null,
          owner: b.owner ?? null,
          description: b.description ?? null,
          tags: b.tags ?? [],
        });
        state.assets.push(created);
        return json(created, 201);
      }
      case 'GET /api/v1/jobs/types':
        return json(JOB_TYPES);
      case 'GET /api/v1/jobs': {
        const status = query.get('status');
        const type = query.get('type');
        return paged(
          [...state.jobs]
            .reverse()
            .filter((j) => (!status || j.status === status) && (!type || j.type === type)),
          query,
        );
      }
      case 'POST /api/v1/jobs': {
        const b = body as { type: string; payload?: Record<string, unknown> };
        if (!JOB_TYPES.some((t) => t.name === b.type))
          return apiError(422, 'validation_failed', `unknown job type '${b.type}'`);
        const job = makeJob({
          type: b.type,
          payload: b.payload ?? {},
          requested_by: me(kind).subject,
        });
        state.jobs.push(job);
        return json(job, 201);
      }
      case 'GET /api/v1/users':
        return paged(state.users, query);
      case 'POST /api/v1/users': {
        const b = body as { username: string; role: Role; display_name?: string };
        if (state.users.some((u) => u.username === b.username))
          return apiError(409, 'conflict', `user '${b.username}' already exists`);
        const created = makeUser(b.username, {
          role: b.role,
          display_name: b.display_name ?? null,
        });
        state.users.push(created);
        return json(created, 201);
      }
      case 'GET /api/v1/tokens':
        return paged(state.tokens, query);
      case 'POST /api/v1/tokens': {
        const b = body as { name: string; role: Role; expires_in_days?: number };
        tokenSeq += 1;
        const row: TokenOut = {
          id: `token-${tokenSeq.toString()}`,
          name: b.name,
          role: b.role,
          created_by: me(kind).subject,
          created_at: T0,
          expires_at: b.expires_in_days ? '2027-01-01T00:00:00Z' : null,
          revoked_at: null,
          last_used_at: null,
        };
        state.tokens.push(row);
        return json({ ...row, token: `nxt_one_time_secret_${tokenSeq.toString()}` }, 201);
      }
      default:
        break;
    }

    let match = /^\/api\/v1\/connections\/([^/]+)$/.exec(path);
    if (match?.[1]) {
      const name = decodeURIComponent(match[1]);
      const index = state.connections.findIndex((c) => c.name === name);
      if (index < 0) return apiError(404, 'not_found', `connection '${name}' not found`);
      const current = state.connections[index] as ConnectionOut;
      if (method === 'DELETE') {
        state.connections.splice(index, 1);
        return new Response(null, { status: 204 });
      }
      if (method === 'PATCH') {
        const b = body as { endpoint?: string; secret_ref?: string; clear_secret_ref?: boolean };
        const updated: ConnectionOut = {
          ...current,
          endpoint: b.endpoint ?? current.endpoint,
          secret_ref: b.clear_secret_ref ? null : (b.secret_ref ?? current.secret_ref),
          updated_at: T0,
        };
        state.connections[index] = updated;
        return json(updated);
      }
    }
    match = /^\/api\/v1\/catalog\/assets\/([^/]+)$/.exec(path);
    if (match?.[1]) {
      const name = decodeURIComponent(match[1]);
      const index = state.assets.findIndex((a) => a.name === name);
      if (index < 0) return apiError(404, 'not_found', `asset '${name}' not found`);
      const current = state.assets[index] as AssetOut;
      if (method === 'DELETE') {
        state.assets.splice(index, 1);
        return new Response(null, { status: 204 });
      }
      if (method === 'PATCH') {
        const b = body as Partial<AssetOut> & { clear_connection?: boolean };
        const updated: AssetOut = {
          ...current,
          owner: b.owner ?? current.owner,
          description: b.description ?? current.description,
          tags: b.tags ?? current.tags,
          connection: b.clear_connection ? null : (b.connection ?? current.connection),
        };
        state.assets[index] = updated;
        return json(updated);
      }
    }
    match = /^\/api\/v1\/jobs\/([^/]+)(?:\/(cancel|retry))?$/.exec(path);
    if (match?.[1]) {
      const id = decodeURIComponent(match[1]);
      const job = state.jobs.find((j) => j.id === id);
      if (!job) return apiError(404, 'not_found', `job '${id}' not found`);
      if (method === 'GET') return json(job);
      if (match[2] === 'cancel') {
        if (job.status === 'queued') job.status = 'cancelled';
        else if (job.status === 'running') job.cancel_requested = true;
        else return apiError(409, 'conflict', `job is already ${job.status}`);
        return json(job);
      }
      if (match[2] === 'retry') {
        if (job.status !== 'failed' && job.status !== 'cancelled')
          return apiError(409, 'conflict', 'only failed or cancelled jobs can be retried');
        const retried = makeJob({ type: job.type, payload: job.payload, retry_of: job.id });
        state.jobs.push(retried);
        return json(retried, 201);
      }
    }
    match = /^\/api\/v1\/users\/([^/]+)$/.exec(path);
    if (match?.[1] && method === 'PATCH') {
      const username = decodeURIComponent(match[1]);
      const index = state.users.findIndex((u) => u.username === username);
      if (index < 0) return apiError(404, 'not_found', `user '${username}' not found`);
      const current = state.users[index] as UserOut;
      const b = body as { role?: Role; is_active?: boolean };
      const activeAdmins = state.users.filter((u) => u.role === 'admin' && u.is_active).length;
      const losingAdmin =
        current.role === 'admin' &&
        current.is_active &&
        ((b.role && b.role !== 'admin') || b.is_active === false);
      if (losingAdmin && activeAdmins <= 1)
        return apiError(
          409,
          'conflict',
          'the last active administrator cannot be demoted or deactivated',
        );
      const updated: UserOut = {
        ...current,
        role: b.role ?? current.role,
        is_active: b.is_active ?? current.is_active,
      };
      state.users[index] = updated;
      return json(updated);
    }
    match = /^\/api\/v1\/tokens\/([^/]+)$/.exec(path);
    if (match?.[1] && method === 'DELETE') {
      const id = decodeURIComponent(match[1]);
      const row = state.tokens.find((t) => t.id === id);
      if (!row) return apiError(404, 'not_found', 'token not found');
      row.revoked_at = T0;
      return new Response(null, { status: 204 });
    }
    return apiError(404, 'not_found', `no fake for ${key}`);
  }

  const fetchImpl = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(urlOf(input), 'http://localhost');
    const method = init?.method ?? 'GET';
    const headers = new Headers(init?.headers);
    const body: unknown = typeof init?.body === 'string' ? JSON.parse(init.body) : undefined;
    calls.push({ method, path: url.pathname, query: url.searchParams, body });
    return Promise.resolve(
      handle(method, url.pathname, url.searchParams, body, headers.get('Authorization')),
    );
  }) satisfies typeof fetch;

  return {
    fetch: fetchImpl,
    state,
    calls,
    called: (key) => calls.filter((c) => `${c.method} ${c.path}` === key),
  };
}
