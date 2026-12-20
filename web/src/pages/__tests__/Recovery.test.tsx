import { expect, it } from 'vitest';
import { takeVerificationToken } from '../auth/SessionGate';

it('reads a reset fragment once and never accepts tokens in a query', () => {
  history.replaceState(null, '', '/reset-password?token=query#token=secret');
  expect(takeVerificationToken()).toBe('secret');
  expect(location.hash + location.search).toBe('');
  expect(takeVerificationToken()).toBe('');
  history.replaceState(null, '', '/reset-password?token=query');
  expect(takeVerificationToken()).toBe('');
  history.replaceState(null, '', '/');
});
