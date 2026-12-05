/** Client-side mirror of the API validation (the server remains authoritative). */
export const NAME_PATTERN = /^[a-z0-9]([-a-z0-9]*[a-z0-9])?$/;
const HOSTPORT = /^[A-Za-z0-9.-]+(:\d{1,5})?(,[A-Za-z0-9.-]+(:\d{1,5})?)*$/;

export interface ConnectionFormValues {
  name: string;
  endpoint: string;
  secretRef: string;
}

export type FormErrors = Partial<Record<keyof ConnectionFormValues, string>>;

export function validateConnection(values: ConnectionFormValues): FormErrors {
  const errors: FormErrors = {};
  const name = values.name.trim();
  if (name === '') errors.name = 'Name is required.';
  else if (name.length > 63) errors.name = 'Name must be at most 63 characters.';
  else if (!NAME_PATTERN.test(name))
    errors.name =
      'Use lowercase letters, digits and hyphens; start and end with a letter or digit.';

  const endpoint = values.endpoint.trim();
  if (endpoint === '') errors.endpoint = 'Endpoint is required.';
  else if (endpoint.includes('://')) {
    if (!/^https?:\/\//i.test(endpoint))
      errors.endpoint = 'Only http:// and https:// URLs are allowed.';
  } else if (!HOSTPORT.test(endpoint)) {
    errors.endpoint = 'Use host[:port] or an http(s) URL.';
  }

  if (values.secretRef.length > 512) errors.secretRef = 'Reference is too long.';
  return errors;
}

export const ASSET_NAME_PATTERN = /^[a-z0-9][a-z0-9._-]{0,127}$/;
export const TAG_PATTERN = /^[a-z0-9][a-z0-9._:-]{0,31}$/;
export const USERNAME_PATTERN = /^[a-z][a-z0-9._-]{2,63}$/;
export const MIN_PASSWORD_LENGTH = 12;

/** Splits "gold, pii raw" into lowercase unique tags; reports the ones the API would reject. */
export function parseTags(text: string): { tags: string[]; invalid: string[] } {
  const parts = text
    .split(/[\s,]+/)
    .map((t) => t.trim().toLowerCase())
    .filter((t) => t !== '');
  const unique = [...new Set(parts)];
  return {
    tags: unique.filter((t) => TAG_PATTERN.test(t)),
    invalid: unique.filter((t) => !TAG_PATTERN.test(t)),
  };
}

export function validateAssetName(name: string): string | undefined {
  const value = name.trim();
  if (value === '') return 'Name is required.';
  if (!ASSET_NAME_PATTERN.test(value))
    return 'Use lowercase letters, digits, dots, hyphens and underscores (max 128), starting with a letter or digit.';
  return undefined;
}

export function validatePassword(password: string): string | undefined {
  return password.length < MIN_PASSWORD_LENGTH
    ? `Use at least ${MIN_PASSWORD_LENGTH.toString()} characters.`
    : undefined;
}
