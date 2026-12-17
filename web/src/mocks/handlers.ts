import { http, HttpResponse } from 'msw';

import {
  getGetHealthMockHandler,
  getGetReadinessMockHandler,
  getGetStatisticsMockHandler,
  getListKnowledgeMockHandler,
  getFilterKnowledgeMockHandler,
  getGetDigestHistoryMockHandler,
  getGetSourceHealthMockHandler,
} from '../api/generated.msw';

import type { BrowsePage, ChatQueryRequest, ChatResponse } from '../api/generated';
import { schemas } from './schemas';

const empty: BrowsePage = {
  items: [],
  total: 0,
  page_info: {
    total: 0,
    has_next: false,
    has_prev: false,
  },
};

export const handlers = [
  getGetHealthMockHandler({ status: 'ok' }),
  getGetReadinessMockHandler({ status: 'ready' }),

  getGetStatisticsMockHandler({
    total_items: 0,
    by_source: {},
    by_date_range: {},
    last_updated: null,
  }),

  getListKnowledgeMockHandler(empty),
  getFilterKnowledgeMockHandler(empty),
  getGetDigestHistoryMockHandler([]),
  getGetSourceHealthMockHandler([]),

  http.get('*/api/v1/schema/:kind', ({ params }) => {
    const schema = schemas[String(params.kind) as keyof typeof schemas];

    return schema
      ? HttpResponse.json(schema)
      : HttpResponse.json({ detail: 'Not found' }, { status: 404 });
  }),

  http.post('*/api/v1/retrieval/search', () => HttpResponse.json({
    query: '',
    results: [],
    total_matches: 0,
    method: 'hybrid',
    retrieval_time_ms: 0,
  })),

  http.post('*/api/v1/chat/query', async ({ request }) => {
    const body = await request.json() as ChatQueryRequest;
    const parts = ['**Retrieval** finds relevant passages. ', 'Generation uses them to answer with sources [K1].'];
    const data: ChatResponse = {
      conversation_id: body.conversation_id ?? crypto.randomUUID(),
      answer: parts.join(''), grounded: true, confidence: 0.91,
      citations: [{ label: 'K1', knowledge_id: body.context_knowledge_id ?? 'demo-rag',
        title: 'Retrieval-augmented generation', url: 'https://arxiv.org/abs/2005.11401', relevance_score: 0.92 }],
    };
    if (!request.headers.get('accept')?.includes('text/event-stream')) return HttpResponse.json(data);
    const frame = (event: string, payload: unknown) =>
      'event: ' + event + '\ndata: ' + JSON.stringify(payload) + '\n\n';
    return HttpResponse.text(
      frame('meta', { conversation_id: data.conversation_id, phase: 'retrieving' }) +
      parts.map(text => frame('token', { text })).join('') + frame('done', data),
      { headers: { 'Content-Type': 'text/event-stream' } },
    );
  }),

  http.all('*/api/v1/*', () =>
    HttpResponse.json(
      { detail: 'No mock fixture for this resource' },
      { status: 404 },
    ),
  ),
];