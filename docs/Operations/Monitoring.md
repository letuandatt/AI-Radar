# Monitoring the private deployment

## Process counters

Use an Admin session for GET /api/v1/metrics. Production requires METRICS_ENABLED=true.
Each process starts with an empty registry. A missing series is unknown. CLI batch
JSONL and delivery ledgers remain independent evidence. Restart, rotation, retries
of a report or truncated files cannot replay an event into the HTTP registry.
Compare snapshots from the same process only. A decrease signals a possible reset.

See [SCHEMA](../../app/core/metrics.py) for metric names and dimensions. Each series uses sorted
key=value pairs. Unknown values collapse to other. Unknown names and wrong
metric types are rejected. The series limit is the smaller of the product
of the declared domains including other and 4096 per metric. A new series
above the limit is dropped. Existing series continue to accumulate.

| Group | Accepted dimensions |
|---|---|
| HTTP | Known verbs, declared route templates and selected status codes |
| Retrieval | keyword, vector, hybrid and outcome |
| LLM | chat, structured_chat and outcome, token direction in or out |
| Jobs | knowledge_update, digest, analysis, acquisition_pipeline and outcome |
| Notification | log, email or zalo and the delivery result |
| Accounts | Auth action, outcome, denial reason, known operation, mail purpose |
| Storage | Aggregate item count and audit retention backlog |

Example excerpt with no identifying values

```json
{"scope":"process","counters":{"retrieval_requests_total":{"method=keyword,status=success":12}}}
```

Histogram buckets in seconds are cumulative through 0.01, 0.05, 0.1, 0.25,
0.5, 1, 2.5, 5 and 10. Values above 10 also increment overflow. Use bucket
intervals when estimating percentiles. Raw latency samples are never retained.

## Triage

- Check the loopback liveness from inside app. The HTTPS /api/v1/health
  boundary checks the host and origin without reading cookies or a database.
  A healthy process can still be unable to serve content.
- /api/v1/ready returns ready or degraded with 200 and unavailable with 503.
  No sample or a sample older than 15 seconds is unavailable. A single background
  worker waits four seconds between rounds. Probe requests never start another
  round. Do not use readiness as a restart trigger.
- In an Admin session, inspect /api/v1/admin/readiness for freshness and
  component codes. For a critical failure, keep ingress closed and inspect
  volume permissions, SQLite schema and owner activation or Qdrant credentials,
  TLS and collection dimensions. When sessions cannot be verified use the
  protected host console. Never bypass account checks.
- A missing keyword index degrades the site and blocks account-mode keyword
  searches. Isolate writes before rebuilding BM25 from SQLite. Keep traffic
  gated until sample search passes. A scheduler start alone is insufficient.
  Inspect scheduler.json for the last success after the grace period. A legacy
  state with no success evidence remains unconfirmed until a successful run.
- LLM and optional channel checks cover local configuration and bindings.
  They do not certify provider availability, delivery or a successful inference.
  Disabled services remain disabled. Keep registration, account mail, digest,
  MCP, Zalo and third-party delivery off in the rehearsal.
- On private staging only, supply the disposable Admin environment described
  in [Deployment](../Deployment.md) and run the HTTPS verifier with --compose --metrics --json.
  The native CI rehearsal uses an isolated project and checks immutable local
  image IDs and revision labels. Only a promoted deployment proves GHCR digests.
  The verifier rejects degraded readiness as a release gate.

## Trace and privacy

LOG_FORMAT=json is mandatory for deployed services. LOG_FORMAT=text keeps
the same allowlist in development. LOG_LEVEL accepts DEBUG, INFO, WARNING,
ERROR and CRITICAL. Search the restricted operations logs for the server's
X-Request-ID or a batch run_id. Keep event codes, timestamps and aggregate
numbers only. Never paste raw SDK traces or incoming headers into a ticket.
HTTP IDs are independent of security_events.request_id. Audit records are
read through audit.read. Each audit insert removes at most 100 entries older
than 90 days. Monitor audit_retention_backlog and check [retention](BackupRestore.md#retention).
Batch JSONL stores selected aggregates only. Explicit analysis reports and
backups remain private data. Treat log access separately from Admin access.

## Observation window

Use the same SHA, platform, volume set and model throughout each window.
Report native hardware and emulation separately. Record UTC start, end and
any restarts. Store only filtered measurements on a protected host.

1. For 24 hours sample docker stats every minute for app, proxy and Qdrant.
   Record CPU percent, memory working set and network receive/transmit totals.
   Read cgroup cpu.stat throttled time and count where available. Compare
   deltas only within a container lifetime. Record missing samples explicitly.
2. Measure allocated KiB of app_data and qdrant_data at start and finish.
   Compute daily growth from the complete 24-hour difference. Keep backup
   retention, index rebuilds and any imports separate.
3. Use Admin snapshots to calculate counter deltas for requests, denial,
   rate limiting, tokens and errors. Compare against the local LLM and
   delivery ledgers without exporting payloads. Record latency bucket deltas
   and overflow. Split on restarts. Label estimates and missing evidence.
4. Mark windows for idle, acquisition, indexing, chat and backup. Compare
   equivalent workloads by platform. Capture recovery times during a separate
   controlled incident. Never infer daily spend from the short CI fixture.

The CI fixture uses a two-item database, a four-second repeated 600-document
BM25 rebuild and search in a separate process, then one quota-controlled
streamed chat using a delayed synthetic Ollama service. The three stats
samples are spot readings. The delay and provider token values are fixtures.
They are unsuitable for sizing a production LLM, estimating daily data growth
or predicting cloud costs.

### Candidate evidence

On the approved host, run one sample first. Omit --hours for a single read.
Keep output in a private directory outside the checkout. This command reads
the existing app, proxy and Qdrant containers, verifies revision and pinned
images on every sample, and probes public health and readiness. It makes no
account, model or delivery requests. Allow 24 hours plus the last sample.

```bash
umask 077
python -m scripts.observe_release --manifest .deploy/release.json --base-url "$HTTPS_ORIGIN" --hours 24 > "$PRIVATE_REPORT_DIR/window.jsonl"
```

Review minutes 0 through 1440 and UTC bounds. A nonzero exit or missing
samples require investigation. Restart the window when the candidate changes.
Keep incident drills separate. Correlate actual scheduled jobs, profile
changes, 5xx, rate limiting, token counters and backup timings with protected
Admin snapshots. Tag restart boundaries and never extrapolate daily growth
from CI. Record sample counts with latency percentiles and any missing data.

| Deployment choice | Measure before selecting |
|---|---|
| One VM with private volumes | Native idle and peak RAM, CPU, image sizes, disk growth, backup egress and HTTPS restart time |
| Separate static frontend and backend | Same-origin proxy, session and CSRF, SSR-free deep links, tunnel traffic and latency |
| Independent backup storage | Seven daily and four weekly points, transfer cost, verified restoration time and data at risk |

Evaluate against the zero monthly spend goal only after recording real
consumption and dated provider prices. CI fixtures cannot justify a machine
size or monthly cost. The Netlify sample remains separate.
