import { ApiError } from '../api/client';

interface FieldProblem {
  loc: string[];
  msg: string;
}

function fieldProblems(details: Record<string, unknown>): string[] {
  const errors = details['errors'];
  if (!Array.isArray(errors)) return [];
  const out: string[] = [];
  for (const item of errors as unknown[]) {
    if (typeof item !== 'object' || item === null) continue;
    const problem = item as Partial<FieldProblem>;
    if (typeof problem.msg !== 'string') continue;
    const loc = Array.isArray(problem.loc) ? problem.loc.filter((p) => p !== 'body').join('.') : '';
    out.push(loc === '' ? problem.msg : `${loc}: ${problem.msg}`);
  }
  return out;
}

/** Turns any thrown value into text for the user: never a stack trace, never raw JSON. */
export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.code === 'network_error') return error.message;
    if (error.code === 'forbidden') return `Not allowed: ${error.message}.`;
    if (error.code === 'validation_failed') {
      const problems = fieldProblems(error.details);
      return problems.length > 0 ? `${error.message}: ${problems.join('; ')}` : error.message;
    }
    return `${error.message} (${error.code})`;
  }
  return error instanceof Error ? error.message : 'Unexpected error';
}
