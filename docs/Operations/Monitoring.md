# Monitoring the private deployment

## Process counters

Use an Admin session for GET /api/v1/metrics. Production requires METRICS_ENABLED=true.
Each process starts with an empty registry. A missing series is unknown. CLI batch
JSONL and delivery ledgers remain independent evidence. Restart, rotation, retries
of a report or truncated files cannot replay an event into the HTTP registry.
Compare snapshots from the same process only. A decrease signals a possible reset.

The source of truth is SCHEMA in app/core/metrics.py. Each series uses sorted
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
