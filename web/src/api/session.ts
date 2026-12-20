/** Only the browser holds the session cookie. A new identity cancels every old request. */
let lifetime = new AbortController();
let proof = '';
let expired: (() => void) | undefined;

export function resetRequests(csrf = '') {
  const old = lifetime;
  lifetime = new AbortController();
  proof = csrf;
  old.abort();
}

export function watchUnauthorized(listener?: () => void) {
  expired = listener;
}

export function sessionRequest(signal?: AbortSignal | null) {
  const own = lifetime.signal;
  return {
    signal: signal ? AbortSignal.any([signal, own]) : own,
    headers: proof ? { 'X-CSRF-Token': proof } : {} as Record<string, string>,
    check(status?: number) {
      own.throwIfAborted();
      if (status === 401 && proof) expired?.();
    },
  };
}
