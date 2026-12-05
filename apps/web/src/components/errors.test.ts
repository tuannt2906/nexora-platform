import { describe, expect, it } from 'vitest';
import { ApiError } from '../api/client';
import { errorMessage } from './errors';

describe('errorMessage', () => {
  it('shows network problems as they are', () => {
    expect(
      errorMessage(new ApiError(0, 'network_error', 'Cannot reach the Control Plane API')),
    ).toBe('Cannot reach the Control Plane API');
  });

  it('explains missing permissions', () => {
    const error = new ApiError(403, 'forbidden', "permission 'users:manage' is required");
    expect(errorMessage(error)).toBe("Not allowed: permission 'users:manage' is required.");
  });

  it('lists the offending fields of a validation error', () => {
    const error = new ApiError(422, 'validation_failed', 'request validation failed', {
      errors: [
        {
          loc: ['body', 'name'],
          msg: 'String should match pattern',
          type: 'string_pattern_mismatch',
        },
        { loc: ['body'], msg: 'Field required', type: 'missing' },
        'garbage',
        { loc: 'x', msg: 5 },
      ],
    });
    expect(errorMessage(error)).toBe(
      'request validation failed: name: String should match pattern; Field required',
    );
    expect(errorMessage(new ApiError(422, 'validation_failed', 'bad payload'))).toBe('bad payload');
  });

  it('appends the code for other API errors and handles foreign values', () => {
    expect(errorMessage(new ApiError(409, 'conflict', 'already exists'))).toBe(
      'already exists (conflict)',
    );
    expect(errorMessage(new Error('boom'))).toBe('boom');
    expect(errorMessage('weird')).toBe('Unexpected error');
  });
});
