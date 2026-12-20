import { http, HttpResponse } from 'msw';
import type { SessionView } from '../api/generated';

// Opt into the isolated identity preview at /login. Never store submitted credentials.
export function authPreview() {
  let viewer: SessionView['viewer'] = null;
  let subscribed = false;
  const profile = () => ({ display_name: viewer?.display_name, role: 'user', id: 'preview', email: 'reader@example.org', email_verified: true });
  const preference = () => ({ email_digest: subscribed, effective_status: subscribed ? 'active' : 'off', can_change: true });
  const view = (): SessionView => ({
    viewer, registration_enabled: true, recovery_enabled: true,
    csrf_token: viewer ? 'preview-member' : 'preview-guest',
  });
  const empty = () => new HttpResponse(null, { status: 204 });
  const end = () => { viewer = null; return empty(); };
  return [
    http.get('*/api/v1/knowledge/facets', () => HttpResponse.json([{ source_type: 'rss', source_name: 'arXiv' }])),
    http.get('*/api/v1/me/profile', () => HttpResponse.json(profile())),
    http.put('*/api/v1/me/profile', async ({ request }) => {
      if (viewer) viewer.display_name = (await request.json() as { display_name: string }).display_name;
      return HttpResponse.json(profile());
    }),
    http.put('*/api/v1/me/password', end),
    http.get('*/api/v1/me/notifications', () => HttpResponse.json(preference())),
    http.put('*/api/v1/me/notifications', async ({ request }) => {
      subscribed = (await request.json() as { email_digest: boolean }).email_digest;
      return HttpResponse.json(preference());
    }),
    http.get('*/api/v1/me/quota', () => HttpResponse.json({ used: 0, limit: 20, reset_at: '2026-12-19T00:00:00Z' })),
    http.get('*/api/v1/auth/session', () => HttpResponse.json(view())),
    http.post('*/api/v1/auth/login', async ({ request }) => {
      const { email } = await request.json() as { email: string };
      if (email === 'disabled@example.org') return new HttpResponse(null, { status: 401 });
      viewer = { id: 'preview', display_name: 'Sample reader', role: 'user', permissions: ['profile.self', 'search.semantic', 'feedback.self', 'chat.ask'] };
      return HttpResponse.json(view());
    }),
    http.post('*/api/v1/auth/forgot-password', () => HttpResponse.json({}, { status: 202 })),
    http.post('*/api/v1/auth/reset-password', async ({ request }) => {
      const { token } = await request.json() as { token: string };
      return new HttpResponse(null, { status: token === 'preview' ? 204 : 400 });
    }),
    http.post('*/api/v1/auth/register', () => HttpResponse.json({}, { status: 202 })),
    http.post('*/api/v1/auth/verify-email', async ({ request }) => {
      const { token } = await request.json() as { token: string };
      return HttpResponse.json({}, { status: token === 'preview' ? 201 : 400 });
    }),
    http.post('*/api/v1/auth/logout', end),
    http.post('*/api/v1/auth/logout-all', end),
  ];
}
