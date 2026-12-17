import { MessageCircle, Sparkle } from 'lucide-react';

export function ChatWidgetTrigger({ onClick }: { onClick: () => void }) {
  return (
    <button type="button" className="chat-trigger" aria-label="Open AI-Radar Chat"
      aria-haspopup="dialog" onClick={onClick}>
      <MessageCircle size={25} aria-hidden />
      <Sparkle size={14} fill="currentColor" aria-hidden />
    </button>
  );
}
