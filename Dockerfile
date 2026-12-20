# syntax=docker/dockerfile:1
FROM --platform=$BUILDPLATFORM node:22-bookworm-slim AS web
WORKDIR /web
COPY web/package*.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

FROM python:3.12-slim AS deps
WORKDIR /build
COPY requirements.txt .
RUN python -m venv /opt/venv && /opt/venv/bin/pip install --no-cache-dir -r requirements.txt

FROM nginx:alpine AS proxy
COPY --from=web /web/dist/ /srv/web/
COPY docker/proxy.prod.conf /etc/nginx/https.template
COPY docker/proxy.conf /etc/nginx/nginx.conf
USER 10001:10001
ENTRYPOINT ["nginx", "-g", "daemon off;"]

FROM python:3.12-slim AS runtime
ENV PATH="/opt/venv/bin:$PATH" PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    SQLITE_PATH=/var/lib/ai-radar/knowledge/knowledge.db \
    BM25_INDEX_PATH=/var/lib/ai-radar/search/bm25_index.pkl \
    RUN_METRICS_PATH=/var/lib/ai-radar/metrics/run_metrics.jsonl \
    PROCESSING_STATE_PATH=/var/lib/ai-radar/state/processing.json \
    SCHEDULER_STATE_PATH=/var/lib/ai-radar/state/scheduler.json \
    HISTORY_PATH=/var/lib/ai-radar/state/history.json \
    SOURCE_STATUS_PATH=/var/lib/ai-radar/state/source_status.json \
    BACKUP_PATH=/var/lib/ai-radar/backups
WORKDIR /app
RUN groupadd -g 10001 app && useradd -u 10001 -g app -M -d /app app \
 && install -d -o app -g app -m 0700 /var/lib/ai-radar /var/lib/ai-radar/knowledge /var/lib/ai-radar/state
COPY --from=deps /opt/venv /opt/venv
COPY app/ ./app/
COPY prompts/ ./prompts/
COPY scripts/ ./scripts/
COPY --from=web /web/dist/ ./web/dist/
COPY --chmod=0755 docker/entrypoint.sh /entrypoint.sh
COPY docker/probe.py /opt/radar/probe.py
USER 10001:10001
EXPOSE 8000
ENTRYPOINT ["/entrypoint.sh"]
CMD ["web"]
