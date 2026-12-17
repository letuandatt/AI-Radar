import Markdown from 'react-markdown';
import { RotateCcw } from 'lucide-react';
import type { ChatMessage } from '../../store/chatStore';
import { safeUrl } from '../shared/Reading';
import { CitationPanel } from './CitationPanel';

export function MessageBubble({ message, onRetry }: { message: ChatMessage; onRetry?: () => void }) {
  if (message.role === 'user') return <div className="chat-user">{message.content}</div>;
  if (message.role === 'error') return (
    <div className="chat-error" role="alert">
      {message.content}
      {onRetry && <button type="button" onClick={onRetry}><RotateCcw size={13} /> Retry</button>}
    </div>
  );
  return (
    <div className="chat-assistant">
      {message.content && (
        <Markdown skipHtml components={{
          img: () => null,
          a: ({ href, children }) => {
            const url = safeUrl(href);
            return url ? <a href={url} target="_blank" rel="noreferrer">{children}</a> : <>{children}</>;
          },
        }}>{message.content}</Markdown>
      )}
      {message.pending ? (
        <span className="chat-typing" role="status" aria-label="Preparing answer"><i /><i /><i /></span>
      ) : <CitationPanel {...message} />}
    </div>
  );
}
