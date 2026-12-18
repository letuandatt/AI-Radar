import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { MemoryRouter } from 'react-router-dom';
import { afterAll, afterEach, beforeAll, expect, it, vi } from 'vitest';
import { App } from '../../App';
import { adminHandlers, resetAdminPreview } from '../../mocks/admin';

const server = setupServer(...adminHandlers);
const clients: QueryClient[] = [];

beforeAll(() => {
  server.listen({ onUnhandledFrame: 'error' });
  vi.spyOn(window, 'scrollTo').mockImplementation(() => {});
});
afterEach(() => {
  clients.splice(0).forEach(client => client.clear());
  server.resetHandlers();
  resetAdminPreview();
});
afterAll(() => {
  server.close();
  vi.restoreAllMocks();
});

function open(path = '/admin') {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  clients.push(client);
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}><App /></MemoryRouter>
    </QueryClientProvider>,
  );
  return userEvent.setup();
}

it('opens the separate admin navigation from Your space and switches period and metric', async () => {
  const user = open('/settings');
  await user.click(screen.getByRole('link', { name: /Open dashboard/ }));
  expect(await screen.findByText('$7.15')).toBeVisible();
  expect(screen.getByRole('navigation', { name: 'Admin dashboard' })).toBeVisible();
  expect(screen.queryByRole('button', { name: /Open AI-Radar Chat/ })).toBeNull();
  expect(await screen.findByRole('slider')).toHaveAttribute('max', '6');
  await user.click(screen.getByRole('button', { name: '24 hours' }));
  await waitFor(() => expect(screen.getByRole('slider')).toHaveAttribute('max', '23'));
  await user.click(screen.getByRole('button', { name: /^Cost/ }));
  expect(screen.getByRole('slider', { name: /Cost/ })).toBeVisible();
  await user.click(screen.getByRole('button', { name: '30 days' }));
  await waitFor(() => expect(screen.getByRole('slider')).toHaveAttribute('max', '29'));
});

it('keeps history readable when the runtime is offline', async () => {
  server.use(http.get('*/api/v1/llm/status', () => new HttpResponse(null, { status: 503 })));
  open();
  expect(await screen.findByText('Live AI status unavailable.')).toBeVisible();
  expect(await screen.findByText('Request breakdown')).toBeVisible();
  expect(screen.queryByText('Remaining today')).toBeNull();
});

it('filters deliveries, opens a redacted detail, clears filters and loads older records', async () => {
  const user = open('/admin/notifications');
  await screen.findByText(/LATEST DELIVERIES/);
  await user.selectOptions(screen.getByLabelText('Filter by channel'), 'zalo');
  await user.selectOptions(screen.getByLabelText('Filter by status'), 'unknown');
  const buttons = await screen.findAllByRole('button', { name: /Zalo OA.*Unknown/ });
  await user.click(buttons[0]);
  expect(await screen.findByText('Hidden for privacy')).toBeVisible();
  expect(screen.getByText(/Check the provider/)).toBeVisible();
  await user.selectOptions(screen.getByLabelText('Filter by status'), 'sending');
  expect(await screen.findByText('No matching deliveries')).toBeVisible();
  await user.click(screen.getByText('Clear filters'));
  await user.click(await screen.findByText('Show more'));
  await waitFor(() => expect(document.querySelectorAll('.adm-delivery')).toHaveLength(36));
  expect(screen.queryByText('Show more')).toBeNull();
});

it('requires confirmation and can pause and resume a channel', async () => {
  const user = open('/admin/integrations');
  await user.click(await screen.findByRole('button', { name: 'Pause Email' }));
  await user.click(screen.getByText('Cancel'));
  await user.click(screen.getByRole('button', { name: 'Pause Email' }));
  await user.click(screen.getByText('Confirm'));
  expect(await screen.findByText('Email paused.')).toBeVisible();
  await user.click(screen.getByRole('button', { name: 'Resume Email' }));
  await user.click(screen.getByText('Confirm'));
  expect(await screen.findByText('Email resumed.')).toBeVisible();
});

it('does not claim success if saving is rejected', async () => {
  server.use(http.put('*/api/v1/admin/integrations/:name', () =>
    HttpResponse.json({ detail: 'private' }, { status: 403 })));
  const user = open('/admin/integrations');
  await user.click(await screen.findByRole('button', { name: 'Pause Zalo OA' }));
  await user.click(screen.getByText('Confirm'));
  expect(await screen.findByText(/Couldn’t confirm/)).toBeVisible();
  expect(screen.queryByText('private')).toBeNull();
  expect(screen.queryByText('Zalo OA paused.')).toBeNull();
});

it('offers no mutation without authenticated write access', async () => {
  server.use(http.get('*/api/v1/admin/integrations', () => HttpResponse.json({
    enabled_channels: ['log'], paused_channels: [], can_edit: false, history_available: true,
  })));
  open('/admin/integrations');
  expect(await screen.findByText(/Read only/)).toBeVisible();
  expect(screen.queryByRole('button', { name: /Pause|Resume/ })).toBeNull();
  expect(screen.getAllByText('Off on server')).toHaveLength(2);
});
