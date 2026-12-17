import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { localDay, useChatStore } from '../chatStore';

const state = useChatStore.getState;
const message = { id: 'a', role: 'user', content: 'My question' } as const;

beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime(new Date(2026, 11, 17, 23, 59));
  state().reset();
});
afterEach(() => vi.useRealTimers());

it('keeps the tab history and pin across reloads but never the open state', async () => {
  state().addMessage(message);
  state().openWithContext('1', 'First');
  const id = state().conversationId;
  const saved = sessionStorage.getItem('ai-radar-chat')!;
  expect(Object.keys(JSON.parse(saved).state).sort()).toEqual([
    'contextKnowledgeId', 'contextTitle', 'conversationId', 'messages', 'sessionDate',
  ]);
  expect(localStorage.getItem('ai-radar-chat')).toBeNull();
  state().reset();
  sessionStorage.setItem('ai-radar-chat', saved);
  await useChatStore.persist.rehydrate();
  state().ensureSession();
  expect(state()).toMatchObject({ messages: [message], conversationId: id, contextTitle: 'First', isOpen: false });
});

it('discards an interrupted response, then clears all session data at local midnight', () => {
  const old = state().conversationId;
  state().openWithContext('1', 'First');
  state().addMessage({ ...message, role: 'assistant', pending: true });
  state().ensureSession();
  expect(state().messages[0]).toMatchObject({ role: 'error', pending: false, content: 'Response interrupted' });
  vi.advanceTimersByTime(60000);
  state().ensureSession();
  expect(localDay()).toBe('2026-12-18');
  expect(state()).toMatchObject({ sessionDate: localDay(), messages: [], contextKnowledgeId: null, contextTitle: null });
  expect(state().conversationId).not.toBe(old);
});

it('switches stories without losing history and keeps the current story in a new chat', () => {
  const id = state().conversationId;
  state().openWithContext('1', 'First');
  state().addMessage(message);
  state().openWithContext('2', 'Second');
  expect(state().messages).toEqual([message]);
  state().newChat();
  expect(state()).toMatchObject({ messages: [], isOpen: true, contextKnowledgeId: '2', contextTitle: 'Second' });
  expect(state().conversationId).not.toEqual(id);
});
