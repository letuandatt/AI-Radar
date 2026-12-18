import { sessionRequest } from './session';
import type { ChatQueryRequest, ChatResponse } from './generated';
import { ApiError } from './http';

export type ChatStreamEvent =
  | { event: 'meta'; data: { conversation_id: string; phase: string } }
  | { event: 'token'; data: { text: string } }
  | { event: 'done'; data: ChatResponse }
  | { event: 'error'; data: { code: string; message?: string } };

export function parseFrame(frame: string): ChatStreamEvent | undefined {
  let event = '';
  const payload: string[] = [];
  for (const line of frame.split(/\r?\n/)) {
    if (line.startsWith('event:')) event = line.slice(6).trim();
    if (line.startsWith('data:')) payload.push(line.slice(5).trimStart());
  }
  if (!event || !payload.length) return;
  try {
    const data = JSON.parse(payload.join('\n'));
    if (!data || typeof data !== 'object') return;
    if (event === 'meta' && typeof data.conversation_id === 'string') return { event, data };
    if (event === 'token' && typeof data.text === 'string') return { event, data };
    if (event === 'error' && typeof data.code === 'string') return { event, data };
    if (event === 'done' && typeof data.answer === 'string'
      && typeof data.conversation_id === 'string' && typeof data.grounded === 'boolean'
      && typeof data.confidence === 'number' && (!('citations' in data) || Array.isArray(data.citations))) {
      return { event, data };
    }
  } catch {
    // Ignore malformed frames without logging questions, answers or evidence.
  }
}

export async function postChatStream(
  body: ChatQueryRequest,
  onEvent: (event: ChatStreamEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  const session = sessionRequest(signal);
  const response = await fetch('/api/v1/chat/query', {
    method: 'POST', credentials: 'same-origin', cache: 'no-store', signal: session.signal,
    headers: { ...session.headers, 'Content-Type': 'application/json', Accept: 'text/event-stream' },
    body: JSON.stringify(body),
  });
  session.check(response.status);
  if (!response.ok) throw new ApiError(response.status);
  if (!response.body) throw new Error('Streaming unsupported');
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  try {
    while (true) {
      const { done, value } = await reader.read();
      buffer += decoder.decode(value, { stream: !done });
      const frames = buffer.split(/\r?\n\r?\n/);
      buffer = done ? '' : frames.pop()!;
      for (const frame of frames) {
        const message = parseFrame(frame);
        if (!message) continue;
        session.check();
        onEvent(message);
        if (message.event === 'done' || message.event === 'error') return;
      }
      if (done) throw new Error('Response interrupted');
    }
  } finally {
    void reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}
