import { afterEach, expect, it, vi } from 'vitest';
import { apiFetch } from '../http';
import { postChatStream } from '../chatStream';
import { resetRequests, watchUnauthorized } from '../session';

afterEach(() => {
  vi.unstubAllGlobals();
  resetRequests();
  watchUnauthorized();
});

it('sends the in-memory proof for JSON and SSE and accepts an empty response', async () => {
  resetRequests('tab-only');
  const send = vi.fn()
    .mockResolvedValueOnce(new Response(null, { status: 204 }))
    .mockResolvedValueOnce(new Response('event: error\ndata: {"code":"test"}\n\n'));
  vi.stubGlobal('fetch', send);
  await expect(apiFetch('/api/v1/auth/logout', { method: 'POST', body: '{}' })).resolves.toBeUndefined();
  await postChatStream({ query: 'question' }, vi.fn());
  for (const [, init] of send.mock.calls) {
    expect(new Headers(init.headers).get('x-csrf-token')).toBe('tab-only');
    expect(init.credentials).toBe('same-origin');
  }
  expect(JSON.stringify([sessionStorage, localStorage])).not.toContain('tab-only');
});

it('rejects delayed JSON from an old identity even when fetch ignores abort', async () => {
  let resolve!: (value: Response) => void;
  vi.stubGlobal('fetch', () => new Promise<Response>(done => { resolve = done; }));
  const pending = apiFetch('/api/v1/notifications');
  resetRequests('different');
  resolve(Response.json(['old']));
  await expect(pending).rejects.toMatchObject({ name: 'AbortError' });
});

it('drops stale events after sign out and aborts the old transport', async () => {
  const emit = vi.fn();
  let stream!: ReadableStreamDefaultController<Uint8Array>;
  const response = new Response(new ReadableStream({ start(c) { stream = c; } }));
  const send = vi.fn().mockResolvedValue(response);
  vi.stubGlobal('fetch', send);
  const pending = postChatStream({ query: 'test' }, emit);
  await Promise.resolve();
  resetRequests();
  expect(send.mock.calls[0][1].signal.aborted).toBe(true);
  stream.enqueue(new TextEncoder().encode('event: token\ndata: {"text":"old"}\n\n'));
  await expect(pending).rejects.toMatchObject({ name: 'AbortError' });
  expect(emit).not.toHaveBeenCalled();
});

it('invalidates a rejected session without replaying the request', async () => {
  const notify = vi.fn();
  watchUnauthorized(notify);
  resetRequests('old');
  const send = vi.fn().mockResolvedValue(new Response(null, { status: 401 }));
  vi.stubGlobal('fetch', send);
  await expect(apiFetch('/api/v1/knowledge', { method: 'POST' })).rejects.toMatchObject({ status: 401 });
  expect(notify).toHaveBeenCalledOnce();
  expect(send).toHaveBeenCalledOnce();
});
