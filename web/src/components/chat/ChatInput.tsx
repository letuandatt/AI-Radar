import { useEffect, useRef, useState } from 'react';
import { ArrowUp } from 'lucide-react';

export function ChatInput({ onSend, disabled }: {
  onSend: (query: string) => void;
  disabled: boolean;
}) {
  const [text, setText] = useState('');
  const field = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {
    if (!disabled && document.activeElement === document.body) field.current?.focus({ preventScroll: true });
  }, [disabled]);
  const submit = () => {
    if (!text.trim() || disabled) return;
    onSend(text.trim());
    setText('');
  };
  return (
    <form className="chat-compose" onSubmit={e => { e.preventDefault(); submit(); }}>
      <textarea
        ref={field} value={text} rows={1} maxLength={1000} aria-label="Your question"
        disabled={disabled} placeholder="Ask a question…"
        onChange={e => setText(e.target.value)}
        onKeyDown={e => {
          if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
            e.preventDefault();
            submit();
          }
        }}
      />
      <button type="submit" aria-label="Send" disabled={disabled || !text.trim()}>
        <ArrowUp size={19} />
      </button>
    </form>
  );
}
