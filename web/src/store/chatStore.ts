import { create } from 'zustand';
import { createJSONStorage, persist } from 'zustand/middleware';

export type ChatRole = 'user' | 'assistant' | 'error';
export interface ChatCitationView {
  knowledge_id: string;
  title: string;
  url: string;
  relevance_score: number;
  label?: string | null;
}

export interface ChatMessage {
  id: string;
  role: ChatRole;
  content: string;
  citations?: ChatCitationView[];
  grounded?: boolean;
  confidence?: number;
  pending?: boolean;
}

interface Session {
  messages: ChatMessage[];
  conversationId: string;
  contextKnowledgeId: string | null;
  contextTitle: string | null;
  sessionDate: string;
}

interface ChatState extends Session {
  isOpen: boolean;
  open(): void;
  close(): void;
  openWithContext(id: string, title: string): void;
  clearContext(): void;
  newChat(): void;
  ensureSession(): void;
  addMessage(message: ChatMessage): void;
  updateMessage(id: string, patch: Partial<ChatMessage>): void;
  reset(): void;
}

export function localDay() {
  const date = new Date();
  const pad = (n: number) => String(n).padStart(2, '0');
  return [date.getFullYear(), pad(date.getMonth() + 1), pad(date.getDate())].join('-');
}

const emptyContext = { contextKnowledgeId: null, contextTitle: null };
const fresh = (): Session => ({
  ...emptyContext, messages: [], conversationId: crypto.randomUUID(), sessionDate: localDay(),
});

function recoverPending(messages: ChatMessage[]): ChatMessage[] {
  return messages.map(message => message.pending
    ? { id: message.id, role: 'error', content: 'Response interrupted', pending: false }
    : message);
}

export const useChatStore = create<ChatState>()(persist((set, get) => ({
  ...fresh(),
  isOpen: false,
  open: () => set({ isOpen: true }),
  close: () => set({ isOpen: false }),
  openWithContext: (id, title) => set({ isOpen: true, contextKnowledgeId: id, contextTitle: title }),
  clearContext: () => set(emptyContext),
  newChat: () => set({ messages: [], conversationId: crypto.randomUUID() }),
  reset: () => set({ ...fresh(), isOpen: false }),
  ensureSession: () => {
    const { sessionDate, messages, reset } = get();
    if (sessionDate !== localDay()) reset();
    else if (messages.some(message => message.pending)) set({ messages: recoverPending(messages) });
  },
  addMessage: message => set(state => ({ messages: [...state.messages, message] })),
  updateMessage: (id, patch) => set(state => ({
    messages: state.messages.map(message => message.id === id ? { ...message, ...patch } : message),
  })),
}), {
  name: 'ai-radar-chat',
  storage: createJSONStorage<Session>(() => ({
    getItem(key) { try { return sessionStorage.getItem(key); } catch { return null; } },
    setItem(key, value) {
      try { sessionStorage.setItem(key, value); }
      catch {
        // Quota exceeded: keep the live conversation in memory, not a stale partial copy.
        try { sessionStorage.removeItem(key); } catch { /* Storage is disabled. */ }
      }
    },
    removeItem(key) { try { sessionStorage.removeItem(key); } catch { /* Session only. */ } },
  })),
  partialize: ({ messages, conversationId, contextKnowledgeId, contextTitle, sessionDate }) =>
    ({ messages, conversationId, contextKnowledgeId, contextTitle, sessionDate }),
}));
