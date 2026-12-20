import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { MemoryRouter } from 'react-router-dom';
import { afterAll, afterEach, beforeAll, expect, it, vi } from 'vitest';
import { App } from '../../App';
import { authPreview } from '../../mocks/auth';
import { handlers } from '../../mocks/handlers';
import { SessionGate } from '../auth/SessionGate';

const server = setupServer(...handlers);
const paths: string[] = [];
beforeAll(() => {
  HTMLDialogElement.prototype.showModal = function () { this.open = true; };
  vi.spyOn(window, 'scrollTo').mockImplementation(() => {});
  server.events.on('request:start', ({ request }) => paths.push(new URL(request.url).pathname));
  server.listen({ onUnhandledFrame: 'error' });
});
afterEach(() => {
  server.resetHandlers();
  paths.length = 0;
});
afterAll(() => { Reflect.deleteProperty(HTMLDialogElement.prototype, "showModal"); server.close(); vi.restoreAllMocks(); });

function open(path: string, member: boolean | 'admin' = false) {
  server.use(...authPreview());
  if (member) server.use(http.get('*/api/v1/auth/session', () => HttpResponse.json({
    viewer: { id: 'alice', role: member === 'admin' ? 'admin' : 'user', display_name: 'Alice',
      permissions: member === 'admin' ? ['monitoring.read', 'accounts.manage', 'audit.read'] : ['feedback.self', 'chat.ask'] },
    csrf_token: 'alice', registration_enabled: false,
  })));
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={client}><MemoryRouter initialEntries={[path]}>
    <SessionGate><App /></SessionGate>
  </MemoryRouter></QueryClientProvider>);
  return userEvent.setup();
}

it('returns a guest to the same story after login without sending a question', async () => {
  const user = open('/knowledge/demo-rag');
  await user.click(await screen.findByRole('link', { name: 'Ask AI about this' }));
  expect(paths.some(p => p.endsWith('/feedback'))).toBe(false);
  await user.type(await screen.findByLabelText('Email address'), 'reader@example.org');
  await user.type(screen.getByLabelText('Password'), 'a long example password');
  await user.click(screen.getByRole('button', { name: 'Sign in' }));
  await screen.findByRole('button', { name: 'Useful' });
  expect(paths).not.toContain('/api/v1/chat/query');
});

it.each([true, false])('uses public facets without fetching operations for member=%s', async member => {
  open('/knowledge', member);
  await screen.findByText('Retrieval-augmented generation');
  expect(paths).toContain('/api/v1/knowledge/facets');
  expect(paths).not.toContain('/api/v1/source-health');
  expect(screen.queryByText(/Add a story/)).toBeNull();
});

it('does not mount the admin bundle for a member following a deep link', async () => {
  open('/admin/integrations', true);
  await screen.findByText('Alice');
  expect(paths.some(p => /\/(admin|llm|notifications)\b/.test(p))).toBe(false);
  expect(screen.queryByText(/Open dashboard/)).toBeNull();
});

it('keeps the feed available without polling internal statistics', async () => {
  open('/');
  await screen.findByText('Retrieval-augmented generation');
  expect(paths).not.toContain('/api/v1/statistics');
  expect(paths).not.toContain('/api/v1/source-health');
  expect(screen.queryByRole('button', { name: 'Open chat' })).toBeNull();
});

it.each([409, 429, 403])('keeps account controls recoverable after HTTP %s', async code => {
  server.use(
    http.get('*/api/v1/admin/accounts', () => HttpResponse.json({
      items: [{ id: 'bob', display_name: 'Bob', role: 'user', status: 'active',
        created_at: '2026-01-01T00:00:00Z', masked_email: 'b***@e***' }], next_cursor: null,
    })),
    http.put('*/api/v1/admin/accounts/bob/role', () => new HttpResponse(null, { status: code })),
  );
  const user = open('/admin/accounts', 'admin');
  await user.click(await screen.findByText('Bob'));
  await user.click(screen.getByRole('button', { name: 'Make admin' }));
  await user.click(screen.getByRole('button', { name: 'Confirm' }));
  await screen.findByText(code === 403 ? /Confirm your password/ :
    code === 409 ? /active administrator is required/ : /Too many attempts/);
  await user.click(screen.getByRole('button', { name: 'Cancel' }));
  expect(screen.queryByText(/Make admin · Bob/)).toBeNull();
});
