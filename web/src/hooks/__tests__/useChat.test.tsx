import { act, renderHook, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { useChat } from '../useChat';
import { useChatStore } from '../../store/chatStore';
import { useSettingsStore } from '../../store/settingsStore';

const state = useChatStore.getState;
const answer = { conversation_id: 'session', grounded: true, confidence: .9, answer: 'Final answer' };
const done = 'event: done\ndata: ' + JSON.stringify(answer);

afterEach(() => {
  vi.unstubAllGlobals();
  act(() => {
    state().reset();
    useSettingsStore.getState().setChatStreaming(true);
  });
});

it('appends tokens to one placeholder, skips concurrent sends and replaces it on done', async () => {
  const stream = new TransformStream();
  const writer = stream.writable.getWriter();
  const encode = (value: string) => writer.write(new TextEncoder().encode(value));
  const fetchMock = vi.fn().mockResolvedValue(new Response(stream.readable));
  vi.stubGlobal('fetch', fetchMock);
  const { result } = renderHook(useChat);
  let request: Promise<void>;
  act(() => {
    void result.current.send(' ');
    request = result.current.send('  Ask  ');
    void result.current.send('again');
  });
  expect(result.current.isStreaming).toBe(true);
  expect(fetchMock).toHaveBeenCalledTimes(1);
  await act(async () => {
    await encode('event: meta\ndata: {"conversation_id":"session","phase":"retrieving"}\n\n');
    await encode('event: token\ndata: {"text":"Part"}\n\nevent: token\ndata: {"text":" 2"}\n\n');
  });
  await waitFor(() => expect(state().messages[1]).toMatchObject({ content: 'Part 2', pending: true }));
  expect(state().conversationId).toBe('session');
  await act(async () => { await encode(done + '\n\n'); await request; });
  expect(result.current.isStreaming).toBe(false);
  expect(state().messages[1]).toMatchObject({ content: answer.answer, pending: false, grounded: true });
});

it('uses the JSON client when disabled and shows an ungrounded response as a normal answer', async () => {
  useSettingsStore.getState().setChatStreaming(false);
  const fetchMock = vi.fn().mockResolvedValue(Response.json({ ...answer, grounded: false, answer: '' }));
  vi.stubGlobal('fetch', fetchMock);
  const { result } = renderHook(useChat);
  await act(() => result.current.send('why'));
  expect(fetchMock.mock.calls[0][1].headers.Accept).toBeUndefined();
  expect(state().messages[1].content).toContain("couldn't find enough");
  expect(result.current.error).toBeNull();
});

it('retries after a safe error without duplicating the question', async () => {
  const fetchMock = vi.fn()
    .mockResolvedValueOnce(new Response('event: error\ndata: {"code":"unavailable","message":"secret"}'))
    .mockResolvedValueOnce(new Response(done));
  vi.stubGlobal('fetch', fetchMock);
  const { result } = renderHook(useChat);
  await act(() => result.current.send('question'));
  expect(result.current.error).toContain('try again');
  expect(result.current.error).not.toContain('secret');
  await act(async () => { await result.current.retry(); });
  expect(state().messages.map(m => m.content)).toEqual(['question', answer.answer]);
  expect(fetchMock).toHaveBeenCalledTimes(2);
});

it.each(['reset', 'unmount'])('aborts pending requests on %s and ignores late events', async mode => {
  let resolve!: (response: Response) => void;
  const fetchMock = vi.fn(() => new Promise<Response>(r => { resolve = r; }));
  vi.stubGlobal('fetch', fetchMock);
  const { result, unmount } = renderHook(useChat);
  let request: Promise<void>;
  act(() => { request = result.current.send('question'); });
  const signal = vi.mocked(fetch).mock.calls[0][1]?.signal;
  if (mode === 'reset') act(() => result.current.newChat());
  else unmount();
  expect(signal?.aborted).toBe(true);
  await act(async () => { resolve(new Response(done)); await request; });
  expect(state().conversationId).not.toBe('session');
  if (mode === 'reset') expect(state().messages).toEqual([]);
});
