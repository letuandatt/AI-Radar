import { adminHandlers } from './admin';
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

const demo = {
  id: 'demo-rag', title: 'Retrieval-augmented generation',
  source_name: 'arXiv', source_type: 'rss', content_hash: 'demo-rag',
  topics: ['RAG', 'Language models'], published_at: '2020-05-22T00:00:00Z',
  relevance_score: 0.92,
};
const source = 'https://arxiv.org/abs/2005.11401';
const page: BrowsePage = {
  items: [demo], total: 1,
  page_info: { total: 1, has_next: false, has_prev: false },
};

export const handlers = [
  ...adminHandlers,
  getGetHealthMockHandler({ status: 'ok' }),
  getGetReadinessMockHandler({ status: 'ready' }),

  getGetStatisticsMockHandler({
    total_items: 1,
    by_source: { rss: 1 },
    by_date_range: {},
    last_updated: null,
  }),

  getListKnowledgeMockHandler(page),
  getFilterKnowledgeMockHandler(page),
  http.get('*/api/v1/knowledge/demo-rag', () => HttpResponse.json({
    ...demo, source_url: source, fetched_at: demo.published_at,
    content_text: 'Retrieval finds relevant passages. Generation uses them to answer with sources.',
    metadata: { topics: demo.topics, entities: [], relevance_score: demo.relevance_score },
  })),
  http.get('*/api/v1/knowledge/demo-rag/related', () => HttpResponse.json({ results: [] })),
  http.get('*/api/v1/knowledge/demo-rag/feedback', () => HttpResponse.json({
    knowledge_id: demo.id, rating: null,
  })),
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
      citations: [{ label: 'K1', knowledge_id: body.context_knowledge_id ?? demo.id,
        title: demo.title, url: source, relevance_score: demo.relevance_score }],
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