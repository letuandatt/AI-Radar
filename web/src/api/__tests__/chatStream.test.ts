import { afterEach, expect, it, vi } from 'vitest';
import { parseFrame, postChatStream, type ChatStreamEvent } from '../chatStream';

afterEach(() => { vi.unstubAllGlobals(); });

it('decodes split UTF-8, handles CRLF and multiple events, and flushes the last frame', async () => {
  const done = { answer: 'Đúng', conversation_id: 'session', grounded: true, confidence: .9,
    citations: [{ knowledge_id: 'a', title: 'Paper', label: 'K1', url: 'https://example.com', relevance_score: .9 }] };
  const encoded = new TextEncoder().encode(
    ': ping\r\n\r\nevent: token\r\ndata: {"text":"Đúng"}\r\n\r\nevent: token\ndata: {"text":"!"}\n\nevent: done\ndata: ' +
    JSON.stringify(done),
  );
  const split = encoded.indexOf(0xc4) + 1;
  const stream = new ReadableStream({ start(c) {
    c.enqueue(encoded.slice(0, split));
    c.enqueue(encoded.slice(split));
    c.close();
  } });
  const fetchMock = vi.fn().mockResolvedValue(new Response(stream));
  vi.stubGlobal('fetch', fetchMock);
  const events: ChatStreamEvent[] = [];
  await postChatStream({ query: 'why' }, e => events.push(e));
  expect(fetchMock).toHaveBeenCalledWith('/api/v1/chat/query', expect.objectContaining({
    method: 'POST', credentials: 'same-origin', cache: 'no-store',
    headers: expect.objectContaining({ Accept: 'text/event-stream' }),
  }));
  expect(events).toEqual([{ event: 'token', data: { text: 'Đúng' } },
    { event: 'token', data: { text: '!' } }, { event: 'done', data: done }]);
});

it('ignores malformed and unknown events and reports interrupted streams', async () => {
  for (const frame of [':ping', 'event: token\ndata: {', 'event: unknown\ndata: {}', 'event: done\ndata: {}']) {
    expect(parseFrame(frame)).toBeUndefined();
  }
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('event: token\ndata: {"text":"partial"}')));
  await expect(postChatStream({ query: 'test' }, vi.fn())).rejects.toThrow('interrupted');
});
