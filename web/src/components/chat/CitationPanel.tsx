import { Link } from 'react-router-dom';
import { ArrowUpRight, BadgeCheck } from 'lucide-react';
import { safeUrl, storyUrl } from '../shared/Reading';
import { useChatStore, type ChatMessage } from '../../store/chatStore';

export function CitationPanel({ citations, grounded, confidence }: Pick<ChatMessage, 'citations' | 'grounded' | 'confidence'>) {
  if (grounded === undefined) return null;
  return (
    <div className="chat-sources">
      <div className="chat-trust">
        <span>{grounded && <BadgeCheck size={14} />}{grounded ? 'Grounded' : 'Not grounded'}</span>
        {confidence != null && <span>{Math.round(confidence * 100)}% confidence</span>}
      </div>
      {citations?.map(source => {
        const url = safeUrl(source.url);
        return (
          <div className="chat-source" key={source.knowledge_id}>
            <Link to={storyUrl(source.knowledge_id)} onClick={() => useChatStore.getState().close()}>
              {source.label && <b>[{source.label}]</b>} {source.title}
            </Link>
            {url && <a href={url} target="_blank" rel="noreferrer" aria-label={'Open source: ' + source.title}>
              <ArrowUpRight size={17} />
            </a>}
          </div>
        );
      })}
    </div>
  );
}
