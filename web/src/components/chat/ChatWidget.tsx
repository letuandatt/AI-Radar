import { useEffect, useRef } from 'react';
import { Radio, SquarePen, X } from 'lucide-react';

import { localDay, useChatStore } from '../../store/chatStore';
import { ChatWidgetTrigger } from './ChatWidgetTrigger';
import { ChatErrorBoundary } from './ChatErrorBoundary';
import './chat.css';

export function ChatWidget() {
  const { isOpen, open, close, contextKnowledgeId, contextTitle, clearContext,
    newChat, conversationId, ensureSession } = useChatStore();
  const panel = useRef<HTMLElement>(null);
  const previousFocus = useRef<HTMLElement | null>(null);

  useEffect(() => {
    ensureSession();
    let timer: number;
    const checkDay = () => {
      if (useChatStore.getState().sessionDate !== localDay()) ensureSession();
      const now = new Date();
      const midnight = new Date(now).setHours(24, 0, 0, 0);
      window.clearTimeout(timer);
      timer = window.setTimeout(checkDay, midnight - now.getTime());
    };
    checkDay();
    window.addEventListener('focus', checkDay);
    return () => {
      window.clearTimeout(timer);
      window.removeEventListener('focus', checkDay);
    };
  }, [ensureSession]);

  useEffect(() => {
    if (!isOpen) {
      if (previousFocus.current) {
        const target = previousFocus.current !== document.body && previousFocus.current.isConnected ? previousFocus.current
          : document.querySelector<HTMLButtonElement>('.chat-trigger');
        target?.focus({ preventScroll: true });
        previousFocus.current = null;
      }
      return;
    }
    previousFocus.current = document.activeElement as HTMLElement;
    const escape = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !event.isComposing) close();
    };
    document.addEventListener('keydown', escape);
    return () => document.removeEventListener('keydown', escape);
  }, [isOpen, close]);

  useEffect(() => {
    if (isOpen) (panel.current?.querySelector('textarea') ?? panel.current)?.focus({ preventScroll: true });
  }, [isOpen, contextKnowledgeId]);

  if (!isOpen) return <ChatWidgetTrigger onClick={open} />;
  return (
    <section ref={panel} tabIndex={-1} className="chat-panel" role="dialog" aria-label="AI-Radar Chat">
      <header className="chat-head">
        <Radio size={21} aria-hidden />
        <strong>AI-Radar Chat</strong>
        <button type="button" onClick={newChat}><SquarePen size={15} /> New Chat</button>
        <button type="button" onClick={close} aria-label="Close chat"><X size={19} /></button>
      </header>
      {contextKnowledgeId && (
        <div className="chat-context">
          <span title={contextTitle ?? undefined}>Đang hỏi về: <strong>{contextTitle}</strong></span>
          <button type="button" onClick={clearContext} aria-label="Clear context"><X size={16} /></button>
        </div>
      )}
      <ChatErrorBoundary key={conversationId}>
        <div className="chat-messages" role="log" aria-label="Conversation">
          {useChatStore.getState().messages.map(message => <p key={message.id}>{message.content}</p>)}
        </div>
      </ChatErrorBoundary>
    </section>
  );
}
