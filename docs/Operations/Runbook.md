# Private deployment rehearsal and recovery

Start with [the deployment guide](../Deployment.md). Keep the demo separate.
The rehearsal uses a single isolated Linux host per environment, synthetic data only.
Do not open public registration, mail, digest, MCP or external ingress.

## Prepare

- Provision private storage and enough free space for images, a Qdrant snapshot,
  temporary SQLite and snapshot files, plaintext tar and encrypted copy. The
  preflight floor of 2 GiB is not a sizing estimate. Check both volume filesystems.
- Copy .env.production.example to .env.production (0600, deployment owner).
  Use a new host and the same exact HTTPS origin and allowed host in all fields.
  Set WEB_PUBLIC_SOURCES only after source review, e.g.
  `[{"source_type":"rss","source_name":"Public"}]` on the fixture. Generate
  two independent 32-byte random values, encoded as hex, in the secret manager.
  The Compose --env-file drives interpolation. Only app receives the env_file.
  Do not use shell exports to override values. Never log rendered config.
- Keep .deploy private. Provision web.crt, web.key, qdrant.crt, qdrant.key and
  qdrant-ca.crt, plus web-ca.crt for a private issuer. Use SANs matching the
  domain and qdrant respectively. Restrict keys to the matching process owner
  or group (proxy UID/GID 10001). Make CA files readable by app. Check renewal.
  For public chains provide intermediates and verify the chain before deployment.
- The proxy terminates TLS on loopback port 443. Only a trusted local
  tunnel may connect, preserving SNI and Host. The proxy discards supplied IP
  headers. Rate limiting sees the last network peer. Do not trust visitor IPs
  until a tunnel-specific authenticated real-IP configuration is reviewed.
  A separately hosted frontend must use the same public origin through a
  reverse proxy. No cross-site session mode. Never forward 8000 or storage ports.
- Provide an existing reachable Ollama endpoint if selected. The sample hostname
  needs private DNS and routing. Groq needs a key for generation or Manual Add.
  Cohere needs a key for embeddings. Never change embedding model or dimension
  in place. Rebuild separately and compare before switching. MCP stays off
  because service DNS does not pass the loopback-only MCP policy.
- Prepare a restricted network mount at /var/lib/ai-radar-deploy/offhost and
  store the verified encryption key fingerprint in recipient beside it. Import
  only the public key on the host. Retain the private key independently.
  Prepare a tested native 0.8.0 fallback, record its backup ID and configuration
  in native-fallback. Verify that no data directory is shared with the demo.

## Isolated cutover

1. Run `deploy/deploy.sh --dry-run` and `python -m scripts.validate_deployment --production --json`.
   Stop ingress, external workers, scheduled writers, cron and one-shot commands.
   Export RADAR_ISOLATED=yes only after confirming that isolation. For existing
   native data freeze and back up **before** moving it to Docker, following
   the [volume transfer guide](../Deployment.md#transfer-or-upgrade-without-overwriting-the-source). Keep that verified pre-migration copy off the host.
2. For a first installation or migration use `deploy/deploy.sh --prepare`.
   For a routine upgrade with activated accounts use `deploy/deploy.sh --upgrade`.
   Never use the dev override. Run all offline operations from the approved
   checkout under the deployment lock. Set the two image references from
   .deploy/release.json, never from a mutable tag.

```bash
export RADAR_IMAGE=$(python -c 'from scripts.validate_deployment import compose_env; print(compose_env()["RADAR_IMAGE"])')
export RADAR_PROXY_IMAGE=$(python -c 'from scripts.validate_deployment import compose_env; print(compose_env()["RADAR_PROXY_IMAGE"])')
accounts() {
  docker compose -p ai-radar --env-file .env.production -f docker-compose.yml \
    -f docker-compose.prod.yml run --rm --no-deps app accounts "$@"
}
```

3. Follow the matching row. Use the private terminal, never CI logs.

| Initial state | Operation |
|---|---|
| Empty | Run `accounts init-repository`, then `accounts bootstrap-admin`. |
| Legacy | Run `accounts backup --output /var/lib/ai-radar/pre.db`. Verify the off-host copy. Bootstrap only when no owner exists. Resolve partial state manually. |
| Activated 0.8.0 | Verify the existing owner, active admin, accounts, sources, articles, per-account feedback and suppression state. Skip bootstrap and completed migration. |

4. For new or legacy accounts retain the owner UUID privately. Run
   `accounts migrate-feedback --owner-id "$OWNER" --dry-run`. Compare all counts
   and require zero missing and invalid rows, even for an empty database. Then
   `accounts migrate-feedback --owner-id "$OWNER" --backup /var/lib/ai-radar/cutover.db`.
   Verify activation, zero old feedback and all imported ratings under the owner.
   Use a new destination for every backup. Load approved articles and matching
   vectors before traffic checks. Do not seed a live installation with test data.
5. Run `deploy/deploy.sh --activate` after preparation. The offline backup,
   internal liveness (90 seconds), HTTPS and data checks must pass before
   separate traffic approval. Never grant approval on a failed or pending run.

## Abort and recovery

Leave ingress fenced on failure. Record UTC time, current and pending SHA,
image pair, schema, operator and reason privately. Do not delete volumes or
restart writers. For manual backups stop app and proxy, leave Qdrant running
and run `deploy/backup.sh` which takes the same lock as deploy. Record the printed digest
in an independent protected log. Verify the copy on a separate recovery host.

```bash
set -o pipefail
sha256sum -c "$CHECKSUM_FILE"
gpg --decrypt "$ARCHIVE" | python -m scripts.restore --dry-run -
```

Compare the encrypted checksum against the independent record as well.
Keep seven daily and four weekly recovery points and an independent known-good
copy. Monitor local Qdrant snapshot storage. Prune only verified redundant
snapshots under maintenance. BM25 is derived from SQLite and rebuilt without
a stale index. The pipe above verifies the archive only. For recovery use a trusted manifest,
a fresh target and the [isolated restore procedure](BackupRestore.md).

With matching schema and unchanged embedding configuration, use
`deploy/rollback.sh --dry-run` then `deploy/rollback.sh` from a trusted checkout. Keep the approved checkout, Compose files, release manifest and private environment unchanged for rollback.
Verify the old SHA, both images, HTTPS and private sample again. Record elapsed
downtime. If schema differs, backups fail or no approved predecessor exists,
remain isolated and escalate for approved recovery. Native 0.8.0 may only
open its own compatible frozen data.

## Operating gates

Keep one application replica and one scheduler owner. Both CI preview jobs are
manual dry-runs. Keep acquisition disabled for fixtures. To arm the persistent
scheduler, explicitly enable ACQUISITION_SCHEDULE_ENABLED after reviewing
sources, budgets, lock ownership and state storage. Use the JSON formats in
[.env.production.example](../../.env.production.example) for RSS, GitHub and
Hugging Face. Replace empty values in place. Use reviewed public HTTPS feeds,
check redirects and enforce network egress restrictions separately. Preflight
checks URL syntax and literal addresses without resolving DNS. Keep any
`GITHUB_TOKEN` or `HF_TOKEN` in the private file with read-only access.

Scheduling requires at least one input or explicit `GITHUB_DISCOVERY_ENABLED=true`
or `HF_DISCOVERY_ENABLED=true`. GitHub accepts `GITHUB_DISCOVERY_TOPICS` (JSON list),
`GITHUB_DISCOVERY_MIN_STARS` (nonnegative) and `GITHUB_DISCOVERY_TRENDING_SINCE`
(daily, weekly or monthly). HF accepts positive `HF_DISCOVERY_PAPERS_LIMIT`,
`HF_DISCOVERY_TRENDING_LIMIT` and optional `HF_DISCOVERY_PAPERS_DATE` (YYYY-MM-DD).
Approve publication separately with `WEB_PUBLIC_SOURCES`. Observe a scheduled job
with no web traffic and verify no duplicate after restart.

The [deployment validator](../../scripts/validate_deployment.py) rejects registration,
mail, callbacks, digest, Zalo and MCP in this profile. Any future rollout of
these capabilities needs a separately reviewed policy. Test delivery to an isolated
inbox, password reset, callback credentials, suppression, unsubscribe, disabled
tracking, public URL, consent, edition approval and duplicate prevention. A local mock
does not prove delivery. Stop sending on any callback or suppression anomaly.

Record SHA, platform, Compose version, image digests, schema, counts,
encrypted backup digest, liveness, HTTPS, role results, timings, incidents,
excluded checks and approver. Do not record credentials, tokens or cookies.
On isolated staging run the Admin metrics check and readiness test while stopping Qdrant
and after recovery (503 then 200). Verify log redaction before using real data.

## Candidate verification

Run from the protected checkout using the plan in the [production checklist](ProductionChecklist.md).
The default command reads the public bundle, health, readiness and one approved article.
Add --after-deploy only immediately after switching images. Only liveness
and readiness GETs can retry twice. Retain first and final status codes.
Slow health (1 s), readiness (10 s), retrieval (2 s) and chat (30 s) raise warnings.

```bash
python -m scripts.verify_production --manifest .deploy/release.json --base-url "$HTTPS_ORIGIN" --json
```

On the isolated staging origin only, set RADAR_STAGING_ORIGIN and supply
RADAR_TEST_USER_EMAIL, RADAR_TEST_USER_PASSWORD, RADAR_TEST_USER_B_EMAIL,
RADAR_TEST_USER_B_PASSWORD, RADAR_TEST_ADMIN_EMAIL and RADAR_TEST_ADMIN_PASSWORD via the private environment. Prepare a useful rating for
User A, no rating for B and an unpublished digest date. Set synthetic true,
private_digest (ISO date) and a bounded query matching the public sample in
verification.json. Use --synthetic for the role checks. Keep embedding on the
approved test service. Only with an explicit cost allowance set allow_one_chat
true and add --chat for one quota-consuming JSON question. No retry on chat.
Use --mcp only on a separate configured local read-only staging snapshot
with a scoped source allowlist and local embeddings. Do not set production
MCP_ENABLED. Never log response bodies or attach cookies to incident reports.

Run again after rollback. Compare known IDs and counts. Check account lock,
role revocation and one-time links with the isolated account fixture. Verify
one scheduled batch with no visitors and a restart before enabling acquisition.
Keep real mail disabled until a dedicated mailbox proves TLS, callback,
tracking disabled, consent and suppression. Record exclusions explicitly.

For lost data follow [isolated recovery](BackupRestore.md). See the
[incident matrix](IncidentMatrix.md) for service-specific checks and the
[release checklist](ReleaseChecklist.md) before any traffic change.
