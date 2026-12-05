import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useSession } from './context';
import type {
  AssetInput,
  AssetPatch,
  ConnectionCreate,
  ConnectionPatch,
  JobInput,
  JobOut,
  JobStatus,
  Page,
  TokenInput,
  UserCreate,
  UserPatch,
} from './types';
import { POLL_MS } from './poll';
import { ACTIVE_JOB_STATUSES } from './types';

export function hasActiveJob(jobs: readonly JobOut[] | undefined): boolean {
  return (jobs ?? []).some((job) => ACTIVE_JOB_STATUSES.includes(job.status));
}

// ------------------------------------------------------------------ queries

export function usePlatform() {
  const { api } = useSession();
  return useQuery({ queryKey: ['platform'], queryFn: api.platform });
}
export function useModules() {
  const { api } = useSession();
  return useQuery({ queryKey: ['modules'], queryFn: api.modules });
}
export function useAdapters() {
  const { api } = useSession();
  return useQuery({ queryKey: ['adapters'], queryFn: api.adapters });
}
export function useConnections(params: { limit?: number; offset?: number } = {}) {
  const { api } = useSession();
  return useQuery({ queryKey: ['connections', params], queryFn: () => api.connections(params) });
}
/** Every connection (for selectors). */
export function useAllConnections() {
  return useConnections({ limit: 500 });
}
export function useConnectionsHealth(enabled = true) {
  const { api } = useSession();
  return useQuery({ queryKey: ['connections-health'], queryFn: api.connectionsHealth, enabled });
}
export function useAuditEvents(filters: {
  actor?: string;
  action?: string;
  limit: number;
  offset: number;
}) {
  const { api } = useSession();
  return useQuery({ queryKey: ['audit', filters], queryFn: () => api.auditEvents(filters) });
}
export function useAssets(filters: {
  q?: string;
  kind?: string;
  tag?: string;
  limit: number;
  offset: number;
}) {
  const { api } = useSession();
  return useQuery({ queryKey: ['assets', filters], queryFn: () => api.assets(filters) });
}
export function useJobTypes() {
  const { api } = useSession();
  return useQuery({ queryKey: ['job-types'], queryFn: api.jobTypes });
}
/** Lists jobs and keeps refreshing every POLL_MS only while one of them is queued or running. */
export function useJobs(filters: {
  status?: JobStatus;
  type?: string;
  limit: number;
  offset: number;
}) {
  const { api } = useSession();
  return useQuery({
    queryKey: ['jobs', filters],
    queryFn: () => api.jobs(filters),
    refetchInterval: (query) => (hasActiveJob(query.state.data?.items) ? POLL_MS : false),
  });
}
export function useJob(id: string) {
  const { api } = useSession();
  return useQuery({
    queryKey: ['job', id],
    queryFn: () => api.job(id),
    refetchInterval: (query) =>
      hasActiveJob(query.state.data ? [query.state.data] : []) ? POLL_MS : false,
  });
}
/** Total number of jobs in a state (limit=1: only the X-Total-Count header matters). */
export function useJobCount(status: JobStatus) {
  const { api } = useSession();
  return useQuery({
    queryKey: ['job-count', status],
    queryFn: async (): Promise<number> => (await api.jobs({ status, limit: 1 })).total,
  });
}
export function useUsers(params: { limit: number; offset: number }) {
  const { api } = useSession();
  return useQuery({ queryKey: ['users', params], queryFn: () => api.users(params) });
}
export function useTokens(params: { limit: number; offset: number }) {
  const { api } = useSession();
  return useQuery({ queryKey: ['tokens', params], queryFn: () => api.tokens(params) });
}

// ---------------------------------------------------------------- mutations

/** A mutation that refreshes every cached query on success (lists are small, correctness wins). */
function useApiMutation<TVars, TData>(run: (vars: TVars) => Promise<TData>) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: run,
    onSuccess: () => qc.invalidateQueries(),
  });
}

export function useCreateConnection() {
  const { api } = useSession();
  return useApiMutation((body: ConnectionCreate) => api.createConnection(body));
}
export function useUpdateConnection() {
  const { api } = useSession();
  return useApiMutation((v: { name: string; body: ConnectionPatch }) =>
    api.updateConnection(v.name, v.body),
  );
}
export function useDeleteConnection() {
  const { api } = useSession();
  return useApiMutation((name: string) => api.deleteConnection(name));
}
export function useCreateAsset() {
  const { api } = useSession();
  return useApiMutation((body: AssetInput) => api.createAsset(body));
}
export function useUpdateAsset() {
  const { api } = useSession();
  return useApiMutation((v: { name: string; body: AssetPatch }) => api.updateAsset(v.name, v.body));
}
export function useDeleteAsset() {
  const { api } = useSession();
  return useApiMutation((name: string) => api.deleteAsset(name));
}
export function useSubmitJob() {
  const { api } = useSession();
  return useApiMutation((body: JobInput) => api.submitJob(body));
}
export function useCancelJob() {
  const { api } = useSession();
  return useApiMutation((id: string) => api.cancelJob(id));
}
export function useRetryJob() {
  const { api } = useSession();
  return useApiMutation((id: string) => api.retryJob(id));
}
export function useCreateUser() {
  const { api } = useSession();
  return useApiMutation((body: UserCreate) => api.createUser(body));
}
export function useUpdateUser() {
  const { api } = useSession();
  return useApiMutation((v: { username: string; body: UserPatch }) =>
    api.updateUser(v.username, v.body),
  );
}
export function useCreateToken() {
  const { api } = useSession();
  return useApiMutation((body: TokenInput) => api.createToken(body));
}
export function useRevokeToken() {
  const { api } = useSession();
  return useApiMutation((id: string) => api.revokeToken(id));
}
export function useChangePassword() {
  const { api } = useSession();
  return useMutation({
    mutationFn: (v: { current: string; next: string }) => api.changePassword(v.current, v.next),
  });
}

export type { Page };
