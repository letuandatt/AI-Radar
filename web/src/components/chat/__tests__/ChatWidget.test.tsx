import { afterEach, expect, it } from 'vitest';
import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { ChatWidget } from '../ChatWidget';
import { useChatStore } from '../../../store/chatStore';

const state = useChatStore.getState;
const mount = () => render(<MemoryRouter><ChatWidget /></MemoryRouter>);
const button = (name: string) => screen.getByRole('button', { name });

afterEach(() => act(() => state().reset()));

it('opens and closes with the mouse or Escape', async () => {
  mount();
  const user = userEvent.setup();
  await user.click(button('Open AI-Radar Chat'));
  expect(screen.getByRole('dialog', { name: 'AI-Radar Chat' })).toBeVisible();
  await user.keyboard('{Escape}');
  expect(screen.queryByRole('dialog')).toBeNull();
  expect(button('Open AI-Radar Chat')).toHaveFocus();
  await user.click(button('Open AI-Radar Chat'));
  await user.click(button('Close chat'));
  expect(screen.queryByRole('dialog')).toBeNull();
});

it('renders the pin, clears just history with New Chat and can unpin separately', async () => {
  mount();
  act(() => {
    state().openWithContext('story', 'A saved story');
    state().addMessage({ id: '1', content: 'Earlier question', role: 'user' });
  });
  expect(screen.getByText('Earlier question')).toBeVisible();
  await userEvent.click(button('New Chat'));
  expect(screen.queryByText('Earlier question')).toBeNull();
  expect(screen.getByText('A saved story')).toBeVisible();
  await userEvent.click(button('Clear context'));
  expect(state().contextKnowledgeId).toBeNull();
  expect(screen.queryByText('A saved story')).toBeNull();
});
