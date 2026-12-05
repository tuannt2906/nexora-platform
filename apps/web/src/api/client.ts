import type {
  AdapterInfo,
  AssetInput,
  AssetOut,
  AssetPatch,
  AuditEvent,
  ConnectionCreate,
  ConnectionHealth,
  ConnectionOut,
  ConnectionPatch,
  JobInput,
  JobOut,
  JobStatus,
  JobTypeInfo,
  LoginResponse,
  MeOut,
  ModuleSpec,
  Page,
  PlatformInfo,
  TokenCreated,
  TokenInput,
  TokenOut,
  UserCreate,
  UserOut,
  UserPatch,
} from './types';

/** Error raised for every non-2xx answer; mirrors the API envelope {error:{code,message,details}}. */
export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details: Record<string, unknown>;

  constructor(
    status: number,
    code: string,
    message: string,
    details: Record<string, unknown> = {},
  ) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

export interface ApiClientOptions {
  getToken: () => string | null;
  onUnauthorized?: () => void;
  fetchImpl?: typeof fetch;
}

export interface ListParams {
  limit?: number;
  offset?: number;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

async function toApiError(response: Response): Promise<ApiError> {
  let body: unknown;
  try {
    body = await response.json();
  } catch {
    body = undefined;
  }
  if (isRecord(body) && isRecord(body['error'])) {
    const err = body['error'];
    const details = isRecord(err['details']) ? err['details'] : {};
    return new ApiError(
      response.status,
      typeof err['code'] === 'string' ? err['code'] : 'error',
      typeof err['message'] === 'string' ? err['message'] : response.statusText,
      details,
    );
  }
  return new ApiError(response.status, 'http_error', `HTTP ${response.status.toString()}`);
}

type Query = object;

/** Builds `?a=1&b=2`, skipping undefined and empty values. */
export function queryString(params: Query): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params) as [string, unknown][]) {
    if (typeof value === 'string' && value !== '') search.set(key, value);
    else if (typeof value === 'number') search.set(key, value.toString());
  }
  const text = search.toString();
  return text === '' ? '' : `?${text}`;
}

const enc = encodeURIComponent;

export function createApiClient({ getToken, onUnauthorized, fetchImpl }: ApiClientOptions) {
  async function send(
    method: string,
    path: string,
    body?: unknown,
    options: { authenticated?: boolean } = {},
  ): Promise<Response> {
    const authenticated = options.authenticated ?? true;
    const headers: Record<string, string> = { Accept: 'application/json' };
    const token = authenticated ? getToken() : null;
    if (token) headers['Authorization'] = `Bearer ${token}`;
    const init: RequestInit = { method, headers };
    if (body !== undefined) {
      headers['Content-Type'] = 'application/json';
      init.body = JSON.stringify(body);
    }
    let response: Response;
    try {
      response = await (fetchImpl ?? fetch)(path, init);
    } catch {
      throw new ApiError(0, 'network_error', 'Cannot reach the Control Plane API');
    }
    if (!response.ok) {
      const error = await toApiError(response);
      // A rejected LOGIN is a normal answer, not an expired session.
      if (response.status === 401 && authenticated) onUnauthorized?.();
      throw error;
    }
    return response;
  }

  async function request<T>(
    method: string,
    path: string,
    body?: unknown,
    options?: { authenticated?: boolean },
  ): Promise<T> {
    const response = await send(method, path, body, options);
    if (response.status === 204) return undefined as T;
    return (await response.json()) as T;
  }

  async function page<T>(path: string, params: Query = {}): Promise<Page<T>> {
    const response = await send('GET', `${path}${queryString(params)}`);
    const items = (await response.json()) as T[];
    const header = response.headers.get('X-Total-Count');
    const total = header === null ? items.length : Number.parseInt(header, 10);
    return { items, total: Number.isNaN(total) ? items.length : total };
  }

  return {
    // authentication
    login: (username: string, password: string) =>
      request<LoginResponse>(
        'POST',
        '/api/v1/auth/login',
        { username, password },
        {
          authenticated: false,
        },
      ),
    logout: () => request<undefined>('POST', '/api/v1/auth/logout'),
    me: () => request<MeOut>('GET', '/api/v1/auth/me'),
    changePassword: (current_password: string, new_password: string) =>
      request<undefined>('POST', '/api/v1/auth/password', { current_password, new_password }),

    // platform
    platform: () => request<PlatformInfo>('GET', '/api/v1/platform'),
    modules: () => request<ModuleSpec[]>('GET', '/api/v1/modules'),
    adapters: () => request<AdapterInfo[]>('GET', '/api/v1/adapters'),

    // connections
    connections: (params: ListParams = {}) => page<ConnectionOut>('/api/v1/connections', params),
    createConnection: (body: ConnectionCreate) =>
      request<ConnectionOut>('POST', '/api/v1/connections', body),
    updateConnection: (name: string, body: ConnectionPatch) =>
      request<ConnectionOut>('PATCH', `/api/v1/connections/${enc(name)}`, body),
    deleteConnection: (name: string) =>
      request<undefined>('DELETE', `/api/v1/connections/${enc(name)}`),
    connectionsHealth: () => request<ConnectionHealth[]>('GET', '/api/v1/health/connections'),

    // audit
    auditEvents: (params: ListParams & { actor?: string; action?: string } = {}) =>
      page<AuditEvent>('/api/v1/audit-events', params),

    // catalog
    assets: (
      params: ListParams & { q?: string; kind?: string; connection?: string; tag?: string } = {},
    ) => page<AssetOut>('/api/v1/catalog/assets', params),
    createAsset: (body: AssetInput) => request<AssetOut>('POST', '/api/v1/catalog/assets', body),
    updateAsset: (name: string, body: AssetPatch) =>
      request<AssetOut>('PATCH', `/api/v1/catalog/assets/${enc(name)}`, body),
    deleteAsset: (name: string) =>
      request<undefined>('DELETE', `/api/v1/catalog/assets/${enc(name)}`),

    // jobs
    jobTypes: () => request<JobTypeInfo[]>('GET', '/api/v1/jobs/types'),
    jobs: (params: ListParams & { status?: JobStatus; type?: string } = {}) =>
      page<JobOut>('/api/v1/jobs', params),
    job: (id: string) => request<JobOut>('GET', `/api/v1/jobs/${enc(id)}`),
    submitJob: (body: JobInput) => request<JobOut>('POST', '/api/v1/jobs', body),
    cancelJob: (id: string) => request<JobOut>('POST', `/api/v1/jobs/${enc(id)}/cancel`),
    retryJob: (id: string) => request<JobOut>('POST', `/api/v1/jobs/${enc(id)}/retry`),

    // administration
    users: (params: ListParams = {}) => page<UserOut>('/api/v1/users', params),
    createUser: (body: UserCreate) => request<UserOut>('POST', '/api/v1/users', body),
    updateUser: (username: string, body: UserPatch) =>
      request<UserOut>('PATCH', `/api/v1/users/${enc(username)}`, body),
    tokens: (params: ListParams = {}) => page<TokenOut>('/api/v1/tokens', params),
    createToken: (body: TokenInput) => request<TokenCreated>('POST', '/api/v1/tokens', body),
    revokeToken: (id: string) => request<undefined>('DELETE', `/api/v1/tokens/${enc(id)}`),
  };
}

export type ApiClient = ReturnType<typeof createApiClient>;
