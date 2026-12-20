import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { MemoryRouter } from 'react-router-dom';
import { afterAll, afterEach, beforeAll, beforeEach, expect, it, vi } from 'vitest';
import { authPreview } from '../../mocks/auth';
import { SessionGate, takeVerificationToken } from '../auth/SessionGate';

const server = setupServer();
const path = '*/api/v1/auth/session';
beforeAll(() => {
  server.listen({ onUnhandledFrame: 'error' });
  vi.spyOn(window, 'scrollTo').mockImplementation(() => {});
});
beforeEach(() => server.use(...authPreview()));
afterEach(() => {
  server.resetHandlers();
  history.replaceState(null, '', '/');
});
afterAll(() => { server.close(); vi.restoreAllMocks(); });

function open(url: string, verification = '') {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const user = userEvent.setup();
  render(<QueryClientProvider client={client}>
    <MemoryRouter initialEntries={[url]}>
      <SessionGate verification={verification}><p>Legacy content</p></SessionGate>
    </MemoryRouter>
  </QueryClientProvider>);
  return { user, client };
}

it('protects a deep link, accepts a pasted password and clears private cache on logout', async () => {
  const { user, client } = open('/login?next=https://example.org');
  expect(screen.queryByText('Legacy content')).toBeNull();
  await user.type(await screen.findByLabelText('Email address'), 'reader@example.org');
  await user.tab();
  await user.paste('test password for this reader');
  await user.keyboard('{Enter}');
  await screen.findByText('Sample reader');
  expect(location.hostname).not.toBe('example.org');
  client.setQueryData(['private'], 'old');
  sessionStorage.setItem('ai-radar-chat', 'old conversation');
  await user.click(screen.getByText('Sign out everywhere'));
  await screen.findByRole('link', { name: 'Sign in' });
  expect(client.getQueryData(['private'])).toBeUndefined();
  expect(sessionStorage.getItem('ai-radar-chat')).toBeNull();
});

it('denies deep admin links and allows retry after a bad login', async () => {
  const { user } = open('/admin/notifications');
  await user.type(await screen.findByLabelText('Email address'), 'disabled@example.org');
  await user.type(screen.getByLabelText('Password'), 'long enough password');
  await user.click(screen.getByText('Sign in'));
  expect(await screen.findByRole('alert')).toHaveTextContent('Check your email');
  expect(screen.queryByText('Legacy content')).toBeNull();
});

it('keeps the legacy reader available only on explicit 204', async () => {
  server.use(http.get(path, () => new HttpResponse(null, { status: 204 })));
  open('/');
  expect(await screen.findByText('Legacy content')).toBeVisible();
});

it('never falls back to legacy on a service error and hides disabled signup', async () => {
  server.use(http.get(path, () => new HttpResponse(null, { status: 503 })));
  const { user } = open('/register');
  await screen.findByRole('alert');
  expect(screen.queryByText('Legacy content')).toBeNull();
  server.use(http.get(path, () => HttpResponse.json({
    viewer: null, csrf_token: 'guest', registration_enabled: false,
  })));
  await user.click(screen.getByText('Try again'));
  expect(await screen.findByText('Registration is closed.')).toBeVisible();
  expect(screen.queryByLabelText('Email address')).toBeNull();
});

it('submits a registration and supports resending the link', async () => {
  const { user } = open('/register');
  await user.type(await screen.findByLabelText('Email address'), 'reader@example.org');
  await user.click(screen.getByText('Send verification link'));
  expect(await screen.findByText(/Check your inbox/)).toBeVisible();
  await user.click(screen.getByText('Resend link'));
  await waitFor(() => expect(screen.getByText('Resend link')).toBeEnabled());
});

it('removes the fragment and rejects expired verification', async () => {
  history.replaceState(null, '', '/verify-email#token=expired');
  const token = takeVerificationToken();
  expect(location.hash).toBe('');
  const { user } = open('/verify-email', token);
  await user.type(await screen.findByLabelText('Display name'), 'New reader');
  await user.type(screen.getByLabelText('New password'), 'long enough password');
  await user.click(screen.getByText('Create account'));
  expect(await screen.findByRole('alert')).toHaveTextContent('invalid or expired');
});

it('refreshes identity on a cross-tab signal with no secrets', async () => {
  const { client } = open('/settings');
  await screen.findByRole('link', { name: 'Sign in' });
  client.setQueryData(['private'], 42);
  server.use(http.get(path, () => HttpResponse.json({
    viewer: { id: 'b', role: 'user', display_name: 'Second reader', permissions: [] },
    csrf_token: 'next', registration_enabled: false,
  })));
  act(() => { window.dispatchEvent(new StorageEvent('storage', { key: 'ai-radar-session-change' })); });
  expect(await screen.findByText('Second reader')).toBeVisible();
  expect(client.getQueryData(['private'])).toBeUndefined();
});

it('fails closed on a malformed successful session response', async () => {
  server.use(http.get(path, () => HttpResponse.json(null)));
  open('/admin');
  expect(await screen.findByRole('alert')).toHaveTextContent('check your session');
  expect(screen.queryByText('Legacy content')).toBeNull();
});

it('lets a reader edit their profile and explicitly opt in to the digest', async () => {
  const { user } = open('/login');
  await user.type(await screen.findByLabelText('Email address'), 'reader@example.org');
  await user.type(screen.getByLabelText('Password'), 'a long example password');
  await user.click(screen.getByRole('button', { name: 'Sign in' }));
  const field = await screen.findByLabelText('Display name');
  await user.clear(field);
  await user.type(field, 'Avery');
  await user.click(screen.getByText('Save profile'));
  expect(await screen.findByText('Avery')).toBeVisible();
  await user.click(screen.getByText('Receive daily digest'));
  await user.click(await screen.findByText('Pause my digest'));
  expect(await screen.findByText('Not subscribed')).toBeVisible();
});
