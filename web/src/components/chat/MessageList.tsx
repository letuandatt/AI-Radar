import { useEffect, useRef } from 'react';
import { ArrowUpRight, Orbit } from 'lucide-react';
import { useChatStore } from '../../store/chatStore';
import { MessageBubble } from './MessageBubble';

const suggestions = ["What's new today?", 'Summarize the latest AI models', 'Compare RAG approaches'];

export function MessageList({ onSend, onRetry }: { onSend: (text: string) => void; onRetry: () => void }) {
  const { messages, contextKnowledgeId } = useChatStore();
  const list = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const node = list.current;
    if (node) node.scrollTop = node.scrollHeight;
  }, [messages]);
  return (
    <div ref={list} className="chat-messages" role="log" aria-label="Conversation">
      {!messages.length ? (
        <div className="chat-welcome">
          <span className="chat-orbit"><Orbit size={29} strokeWidth={1.5} /></span>
          <h2>{contextKnowledgeId ? 'Ask about this story' : 'What are you curious about?'}</h2>
          <p>Get answers with sources from your collection.</p>
          {(contextKnowledgeId ? ['Summarize this story', 'Why does this matter?', 'Find related research'] : suggestions)
            .map(text => <button type="button" key={text} onClick={() => onSend(text)}>
              {text}<ArrowUpRight size={15} aria-hidden />
            </button>)}
        </div>
      ) : messages.map((message, index) => (
        <MessageBubble key={message.id} message={message} onRetry={index === messages.length - 1 ? onRetry : undefined} />
      ))}
    </div>
  );
}
