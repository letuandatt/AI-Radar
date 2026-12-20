import { useEffect, useRef, useState } from 'react';
import { chatQuery, type ChatResponse } from '../api/generated';
import { postChatStream } from '../api/chatStream';
import { ApiError } from '../api/http';
import { useChatStore } from '../store/chatStore';
import { useSettingsStore } from '../store/settingsStore';

const state = useChatStore.getState;
const refusal = "I couldn't find enough in the knowledge base to answer that yet.";

function errorText(code: string) {
  if (code === '429') return 'Daily Ask AI limit reached. Questions reset at 00:00 UTC.';
  if (code === '403') return 'Your account cannot use Ask AI right now.';
  if (code === '401' || code === 'access_revoked') return 'Your session ended. Please sign in again.';
  if (code === 'not_found') return 'That story is no longer available.';
  if (code === 'invalid_request') return 'Please check your question and try again.';
  return 'I couldn’t get an answer right now. Please try again.';
}

export function useChat() {
  const active = useRef<AbortController | null>(null);
  const [isStreaming, setStreaming] = useState(false);
  const messages = useChatStore(s => s.messages);
  const last = messages.at(-1);
  const error = last?.role === 'error' ? last.content : null;
  const lastQuery = messages.slice().reverse().find(m => m.role === 'user')?.content ?? '';

  useEffect(() => () => {
    active.current?.abort();
    active.current = null;
  }, []);

  function newChat() {
    active.current?.abort();
    active.current = null;
    setStreaming(false);
    state().newChat();
  }

  async function send(input: string, retry = false) {
    const query = input.trim();
    if (!query || active.current) return;
    const { conversationId, contextKnowledgeId, addMessage, updateMessage } = state();
    const controller = new AbortController();
    active.current = controller;
    setStreaming(true);
    if (!retry) addMessage({ id: crypto.randomUUID(), role: 'user', content: query });
    const id = crypto.randomUUID();
    addMessage({ id, role: 'assistant', content: '', pending: true });
    const body = { query, conversation_id: conversationId, context_knowledge_id: contextKnowledgeId };
    const current = () => active.current === controller && state().messages.at(-1)?.id === id;
    function fail(code: string) {
      if (!current()) return;
      if (code === 'not_found' && state().contextKnowledgeId === contextKnowledgeId) state().clearContext();
      updateMessage(id, { role: 'error', content: errorText(code), pending: false });
    }
    function finish(response: ChatResponse) {
      if (!current()) return;
      useChatStore.setState({ conversationId: response.conversation_id });
      updateMessage(id, {
        content: response.answer || (!response.grounded ? refusal : ''),
        pending: false, citations: response.citations ?? [],
        grounded: response.grounded, confidence: response.confidence,
      });
    }

    try {
      if (useSettingsStore.getState().chatStreaming) {
        let content = '';
        await postChatStream(body, frame => {
          if (!current()) return;
          switch (frame.event) {
            case 'meta': useChatStore.setState({ conversationId: frame.data.conversation_id }); break;
            case 'token':
              content += frame.data.text;
              updateMessage(id, { content });
              break;
            case 'done': finish(frame.data); break;
            case 'error': fail(frame.data.code); break;
          }
        }, controller.signal);
      } else {
        finish(await chatQuery(body, { signal: controller.signal }));
      }
    } catch (failure) {
      const status = failure instanceof ApiError ? failure.status : 0;
      fail([401, 403, 429].includes(status) ? String(status) : status === 404 ? 'not_found' : [400, 422].includes(status) ? 'invalid_request' : 'unavailable');
    } finally {
      if (active.current === controller) {
        active.current = null;
        setStreaming(false);
      }
    }
  }

  function retry() {
    if (!lastQuery || active.current || !error) return;
    useChatStore.setState({ messages: messages.slice(0, -1) });
    return send(lastQuery, true);
  }

  return { send, retry, newChat, isStreaming, lastQuery, error };
}
