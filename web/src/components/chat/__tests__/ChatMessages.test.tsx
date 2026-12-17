import { expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { MessageBubble } from '../MessageBubble';
import { MessageList } from '../MessageList';
import { ChatInput } from '../ChatInput';

it('renders safe Markdown and links to the story and original source', () => {
  const { container } = render(<MemoryRouter><MessageBubble message={{
    role: 'assistant', id: 'a', grounded: true, confidence: .91,
    content: '**Result** <script>alert(1)</script> ![beacon](https://example.org) [bad](javascript:alert)',
    citations: [{ label: 'K1', title: 'Paper', url: 'https://example.org/', knowledge_id: 'a b', relevance_score: .9 }],
  }} /></MemoryRouter>);
  expect(screen.getByText('Result').tagName).toBe('STRONG');
  expect(container.querySelector('script,img')).toBeNull();
  expect(screen.getAllByRole('link')).toHaveLength(2);
  expect(screen.getByRole('link', { name: '[K1] Paper' })).toHaveAttribute('href', '/knowledge/a%20b');
  expect(screen.getByRole('link', { name: 'Open source: Paper' })).toHaveAttribute('rel', 'noreferrer');
  expect(screen.getByText('91% confidence')).toBeVisible();
  expect(screen.getByText('Grounded')).toBeVisible();
});

it('keeps user text plain, displays pending dots and offers retry', async () => {
  const retry = vi.fn();
  render(<>
    <MessageBubble message={{ role: 'user', id: 'u', content: '**Question**' }} />
    <MessageBubble message={{ role: 'assistant', id: 'a', content: '', pending: true }} />
    <MessageBubble message={{ role: 'error', id: 'e', content: 'Unavailable' }} onRetry={retry} />
  </>);
  expect(screen.getByText('**Question**')).toBeVisible();
  expect(screen.getByRole('status').children).toHaveLength(3);
  await userEvent.click(screen.getByRole('button', { name: 'Retry' }));
  expect(retry).toHaveBeenCalledOnce();
});

it('submits suggestions directly', async () => {
  const send = vi.fn();
  render(<MessageList onSend={send} onRetry={vi.fn()} />);
  await userEvent.click(screen.getByText('Compare RAG approaches'));
  expect(send).toHaveBeenCalledWith('Compare RAG approaches');
});

it('sends with Enter, accepts Shift+Enter and disables controls while streaming', async () => {
  const send = vi.fn();
  const { rerender } = render(<ChatInput disabled={false} onSend={send} />);
  const field = screen.getByRole('textbox');
  expect(field).toHaveAttribute('maxlength', '1000');
  await userEvent.type(field, 'one{Shift>}{Enter}{/Shift}two{Enter}');
  expect(send).toHaveBeenCalledWith('one\ntwo');
  expect(field).toHaveValue('');
  rerender(<ChatInput disabled onSend={send} />);
  expect(field).toBeDisabled();
  expect(screen.getByRole('button')).toBeDisabled();
});
