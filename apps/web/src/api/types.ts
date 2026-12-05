import type { components } from './schema';

type S = components['schemas'];

export type PlatformInfo = S['PlatformInfo'];
export type ModuleSpec = S['ModuleSpec'];
export type AcceptanceCriterion = S['AcceptanceCriterion'];
export type AdapterInfo = S['AdapterInfo'];
export type ConnectionOut = S['ConnectionOut'];
export type ConnectionCreate = S['ConnectionCreate'];
export type ConnectionHealth = S['ConnectionHealth'];
export type AuditEvent = S['AuditEventOut'];
export type EngineKind = S['EngineKind'];
export type HealthState = S['HealthState'];
export type Maturity = S['Maturity'];
export type CriterionStatus = S['CriterionStatus'];

export type LoginResponse = S['LoginResponse'];
export type MeOut = S['MeOut'];
export type UserOut = S['UserOut'];
export type UserCreate = S['UserCreate'];
export type Role = S['Role'];
export type TokenOut = S['TokenOut'];
export type TokenCreated = S['TokenCreated'];
export type AssetOut = S['AssetOut'];
export type AssetCreate = S['AssetCreate'];
export type AssetKind = AssetCreate['kind'];
export type JobOut = S['JobOut'];
export type JobStatus = JobOut['status'];
export type JobTypeInfo = S['JobTypeInfo'];

/** A page of a list endpoint; `total` comes from the X-Total-Count response header. */
export interface Page<T> {
  items: T[];
  total: number;
}

// Request bodies for partial updates. The generated types mark defaulted booleans as required,
// so the partial shapes are spelled out here (the server treats omitted fields as "unchanged").
export interface ConnectionPatch {
  endpoint?: string;
  secret_ref?: string;
  clear_secret_ref?: boolean;
  options?: Record<string, string>;
}
export interface AssetPatch {
  description?: string;
  owner?: string;
  tags?: string[];
  connection?: string;
  clear_connection?: boolean;
}
export interface UserPatch {
  role?: Role;
  is_active?: boolean;
  display_name?: string;
  new_password?: string;
}
export interface AssetInput {
  name: string;
  kind: AssetKind;
  connection?: string;
  description?: string;
  owner?: string;
  tags?: string[];
}
export interface TokenInput {
  name: string;
  role: Role;
  expires_in_days?: number;
}
export interface JobInput {
  type: string;
  payload?: Record<string, unknown>;
}

export type Permission =
  | 'platform:read'
  | 'connections:read'
  | 'connections:write'
  | 'connections:probe'
  | 'catalog:read'
  | 'catalog:write'
  | 'jobs:read'
  | 'jobs:submit'
  | 'jobs:cancel'
  | 'audit:read'
  | 'users:manage'
  | 'tokens:manage';

/** Runtime lists; the compile-time checks below fail if the API adds a value. */
export const ENGINE_KINDS = [
  'kafka',
  'kafka-connect',
  'flink',
  'spark',
  'iceberg-rest-catalog',
  'object-store-s3',
  'trino',
  'airflow',
  'openlineage',
  'prometheus',
] as const satisfies readonly EngineKind[];
export const ROLES = ['viewer', 'operator', 'auditor', 'admin'] as const satisfies readonly Role[];
export const ASSET_KINDS = [
  'table',
  'topic',
  'file',
  'stream',
  'model',
  'other',
] as const satisfies readonly AssetKind[];
export const JOB_STATUSES = [
  'queued',
  'running',
  'succeeded',
  'failed',
  'cancelled',
] as const satisfies readonly JobStatus[];

type Missing<T, L extends readonly T[]> = Exclude<T, L[number]>;
export const allEnumsListed: [
  Missing<EngineKind, typeof ENGINE_KINDS>,
  Missing<Role, typeof ROLES>,
  Missing<AssetKind, typeof ASSET_KINDS>,
  Missing<JobStatus, typeof JOB_STATUSES>,
] extends [never, never, never, never]
  ? true
  : never = true;

export const ACTIVE_JOB_STATUSES: readonly JobStatus[] = ['queued', 'running'];
export const TERMINAL_JOB_STATUSES: readonly JobStatus[] = ['succeeded', 'failed', 'cancelled'];
