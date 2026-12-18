import { sessionRequest } from './session';

export class ApiError extends Error {
  constructor(public status: number) {
    super(`Request failed (${status})`);
  }
}

/** Same-origin only. No provider keys, tokens or backend configuration. */
export async function apiFetch<T>(
  url: string,
  options?: RequestInit,
): Promise<T> {
  if (!url.startsWith('/api/v1/')) {
    throw new Error('Unsupported API path');
  }

  const session = sessionRequest(options?.signal);
  const headers = new Headers(options?.headers);
  headers.set('Content-Type', 'application/json');
  headers.delete('Authorization');
  if (['POST', 'PUT'].includes(options?.method?.toUpperCase() ?? '')) {
    Object.entries(session.headers).forEach(([name, value]) => headers.set(name, value));
  }
  const response = await fetch(url, {
    ...options,
    credentials: 'same-origin',
    cache: 'no-store',
    headers, signal: session.signal,
  });

  session.check(url === '/api/v1/auth/login' ? undefined : response.status);
  if (!response.ok) {
    throw new ApiError(response.status);
  }

  if (response.status === 204) return undefined as T;
  const data = await response.json();
  session.check();
  return data as T;
}