/** Development preview only. Keep data and switch changes local to this browser tab. */
import { http, HttpResponse } from 'msw';
import type { IntegrationState, NotificationDeliveryView } from '../api/generated';

const settings: IntegrationState = {
  daily_budget_usd: 10, daily_request_limit: 1500, daily_token_limit: 500000,
  can_edit: true, enabled_channels: ['log', 'email', 'zalo'], paused_channels: [],
  email_callbacks: true, email_configured: true, history_available: true,
  manual_add: true, mcp_enabled: false, external_api: false, zalo_configured: true, zalo_webhook: true,
};
let paused = new Set<NotificationDeliveryView['channel']>();

function activity(request: Request) {
  const days = Number(new URL(request.url).searchParams.get('days') ?? 7);
  const size = days === 1 ? 24 : days;
  return Array.from({ length: size }, (_, i) => {
    const attempts = [120, 235, 163, 292, 205, 182, 318][i % 7];
    const total = days === 1 ? Math.round(attempts / 24) : attempts;
    return {
      start: new Date(Date.now() - (size - i) * days * 86400000 / size).toISOString(),
      attempts: total, tokens: total * (116 + (i * 23) % 89), cost_usd: total * 0.009,
      errors: i % 4 === 1 ? 2 : 0,
    };
  });
}

function deliveries(): NotificationDeliveryView[] {
  return Array.from({ length: 36 }, (_, i) => {
    const channel = settings.enabled_channels[(i + 1) % 3];
    const created = new Date(Date.now() - (i + 1) * 900000).toISOString();
    return {
      channel, kind: i % 5 === 4 ? 'system' : 'digest',
      status: i % 8 === 1 ? 'unknown' : i % 8 === 3 ? 'failed' : 'accepted',
      attempts: i % 8 === 3 ? 2 : 1, created_at: created, updated_at: created,
      error_code: i % 8 === 1 ? 'unconfirmed' : i % 8 === 3 ? 'temporary' : null,
      digest_date: i % 5 === 4 ? null : created.slice(0, 10),
      delivery_id: 'demo-' + i, notification_id: 'redacted', recipient: '***',
    };
  });
}

export function resetAdminPreview() { paused = new Set(); }

export const adminHandlers = [
  http.get('*/api/v1/admin/activity', ({ request }) => HttpResponse.json(activity(request))),
  http.get('*/api/v1/llm/usage', ({ request }) => {
    const points = activity(request);
    const sum = (key: 'attempts' | 'tokens' | 'cost_usd' | 'errors') =>
      points.reduce((total, p) => total + p[key], 0);
    const attempts = sum('attempts');
    const input = Math.round(sum('tokens') * .8);
    const local = Math.round(attempts * .7);
    return HttpResponse.json({
      period_days: Number(new URL(request.url).searchParams.get('days')), attempts,
      tokens_in: input, tokens_out: sum('tokens') - input, cost_usd: sum('cost_usd'),
      requests: attempts - sum('errors'), errors: sum('errors'), estimated_attempts: 0,
      by_provider: { ollama: local, groq: attempts - local },
    });
  }),
  http.get('*/api/v1/llm/status', () => HttpResponse.json({
    primary_provider: 'ollama', fallback_providers: ['groq'],
    models: { ollama: 'qwen3:4b', groq: 'qwen/qwen3.8-27b' },
    max_concurrent: 3, rate_limit_rpm: 20, max_prompt_tokens: 8192,
    budget: { current_cost: 2.85, tokens_today: 53912, requests_today: 312 },
  })),
  http.get('*/api/v1/notifications', ({ request }) => {
    const params = new URL(request.url).searchParams;
    const rows = deliveries().filter(row =>
      (['channel', 'status', 'kind'] as const).every(key => !params.has(key) || params.get(key) === row[key])
      && (!params.has('date') || row.created_at.startsWith(params.get('date')!)));
    return HttpResponse.json(rows.slice(0, Number(params.get('limit') ?? 50)));
  }),
  http.get('*/api/v1/notifications/:id', ({ params }) => {
    const match = deliveries().find(row => row.delivery_id === params.id);
    return match ? HttpResponse.json(match) : new HttpResponse(null, { status: 404 });
  }),
  http.get('*/api/v1/admin/integrations', () => HttpResponse.json({ ...settings, paused_channels: [...paused] })),
  http.put('*/api/v1/admin/integrations/:channel', async ({ params, request }) => {
    const channel = settings.enabled_channels.find(name => name === params.channel);
    if (!channel) return new HttpResponse(null, { status: 409 });
    if ((await request.json() as { paused: boolean }).paused) paused.add(channel);
    else paused.delete(channel);
    return HttpResponse.json({ ...settings, paused_channels: [...paused] });
  }),
];
