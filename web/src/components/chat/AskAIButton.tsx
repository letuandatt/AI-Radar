import { Link } from 'react-router-dom';
import { useAccess } from '../../identity';
import { Sparkles } from 'lucide-react';
import { useChatStore } from '../../store/chatStore';

export function AskAIButton({ story, detail = false }: {
  story?: { id: string; title: string };
  detail?: boolean;
}) {
  const { can } = useAccess();
  if (!can('chat.ask')) {
    const next = story ? '/knowledge/' + encodeURIComponent(story.id) : '/';
    return <Link className="ask-ai" to={'/login?next=' + encodeURIComponent(next)}>
      <Sparkles size={15} aria-hidden />{detail ? 'Ask AI about this' : 'Ask AI'}
    </Link>;
  }
  const ask = () => {
    const chat = useChatStore.getState();
    if (story) chat.openWithContext(story.id, story.title);
    else {
      chat.clearContext();
      chat.open();
    }
  };

  return (
    <button type="button" className="ask-ai" onClick={ask}>
      <Sparkles size={15} aria-hidden />
      {detail ? 'Ask AI about this' : 'Ask AI'}
    </button>
  );
}
