# Docker installation and private deployment

For a first local run, use the default Compose file. For an approved HTTPS host,
skip to [private deployment](#private-https-deployment) and the [runbook](Operations/Runbook.md).

Use the local steps for an isolated installation on Linux containers. The web proxy
listens on the host loopback address. This profile does not provide production
TLS, public registration or external delivery. Keep the Netlify sample site
separate. The API and scheduler run together. Do not run another writer against
the same repository.

## Choose the right storage first

| Existing setup | Command or procedure |
|---|---|
| Python on the host with an existing Qdrant directory | `docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d qdrant` preserves `./qdrant_storage` and binds only 127.0.0.1:6333. |
| Empty Docker installation | Follow the bootstrap below with two new named volumes. |
| Existing accounts, articles or vectors | Follow the transfer procedure before starting the web service. Do not bootstrap another owner. |

Use separate Compose project names for test and native installations. Use the
same project name for every command on an installation. Changing the directory
or project name can select empty volumes. Stop the old stack before moving any data.

## First installation in PowerShell

Use Docker Engine 25+ with Compose v2.24+ and Buildx, and run commands from
the repository root on a branch containing the container files. Ports 8000 and
6333 stay private. The runtime uses UID and GID 10001. An empty Docker volume
inherits the initial directories from the image. On a pre-existing volume, have
the operator grant this identity access to its data directory before startup.

```powershell
docker compose version
docker compose config -q
docker compose build app proxy
if (Test-Path .env.container) { throw "Keep the existing environment and key" }
$key = docker compose run --rm --no-deps -T --entrypoint python app -c "import secrets; print(secrets.token_urlsafe(32))"
if ($LASTEXITCODE -ne 0 -or $key.Length -lt 32) { throw "Key generation failed" }
(Get-Content .env.container.example) -replace '^WEB_CSRF_SECRET=.*$', "WEB_CSRF_SECRET=$key" | Set-Content -Encoding ascii .env.container
Remove-Variable key
```

Keep this file private. For a passive preview, set `ACQUISITION_SCHEDULE_ENABLED=false`
in .env.container **before** starting the app. The ASCII example contains no account data. Save as
UTF-8 without BOM if adding non-ASCII source names. Choose exact reviewed pairs
for WEB_PUBLIC_SOURCES, for example
`[{"source_type":"rss","source_name":"Example"}]`. The default empty list hides
all sources from guests and readers. A new database contains no articles.

Use a private interactive terminal for the Admin prompts. Stop on any failure.
The password must be 15–128 characters. Save the owner ID privately.

```powershell
docker compose run --rm --no-deps app accounts init-repository
docker compose run --rm --no-deps app accounts bootstrap-admin
$owner = Read-Host "Owner UUID printed by bootstrap-admin"
docker compose run --rm --no-deps app accounts migrate-feedback --owner-id $owner --dry-run
```

Only proceed if there are no missing or invalid rows and counts match. Even an
empty repository needs activation. Use a previously unused backup path.

```powershell
docker compose run --rm --no-deps app accounts migrate-feedback --owner-id $owner --backup /var/lib/ai-radar/knowledge/before-transfer.db
docker compose up -d --wait
docker compose ps
Invoke-RestMethod http://127.0.0.1:8080/api/v1/health
Invoke-RestMethod http://127.0.0.1:8080/api/v1/ready
```

Open [the feed](http://127.0.0.1:8080/) in a private window using the exact host.
Sign in at /login, refresh /settings and /admin/accounts, sign out and check
access again. To change ports, set `$env:RADAR_PORT = '8181'` before all commands
and recreate app and proxy together. Use the same port in the browser.

## Batch jobs and AI settings

```powershell
docker compose run --rm --no-deps app update --dry-run
docker compose run --rm --no-deps app digest --dry-run
```

The two dry runs should report their plan. MCP is disabled in this profile. Use a [separate read-only process](API.md#mcp-chỉ-đọc) on an approved snapshot.
Batch commands have no HTTP probe. Do not supply passwords on the command line.
The scheduler can fetch sources at the configured time even with no web traffic.
Acquisition at startup, notifications, account email and sending digests are off.

The scheduled job is enabled by default in
the local profile. The production example explicitly disables it. The base
Compose file forces digest and delivery off even when the env file differs.

Set provider options in .env.container before scheduling real work. Ollama on
the laptop is not the container's localhost. Use a reachable private endpoint
and verify access from the container. Docker Desktop can use host.docker.internal
when the host service accepts that connection. Keep the model service private.
Only Ollama and Groq generate text. Manual Add needs Groq. Embeddings use
Ollama or Cohere. Rebuild and verify a separate index before changing embedding
models or vector dimensions. Do not put API keys in the web build.

## Transfer or upgrade without overwriting the source

1. Record current code, volume names, IDs, counts, model, owner and last job.
   Block new writes. Stop API, workers, jobs and any other process using the
   files. Keep the original database with its WAL and SHM files. Use the
   verified SQLite backup in [Accounts](Accounts.md) rather than copying live files.
2. Keep a private, encrypted off-host copy of the backup and the matching
   Qdrant snapshot. Record checksums and keep keys separately. The database
   backup created by migration inside the volume alone is insufficient.
3. With no writers, use the original Qdrant version and the original data
   directory on a separate isolated instance. Create a collection snapshot
   with POST /collections/knowledge_objects/snapshots. Download the binary
   with GET /collections/knowledge_objects/snapshots/{snapshot_name}.
   Verify size and checksum. Do not substitute the JSON creation response.
4. Restore into separate empty volumes. Use a private client on the storage
   network to upload the file to POST /collections/knowledge_objects/snapshots/upload?priority=snapshot.
   Follow the [snapshot guide](https://qdrant.tech/documentation/snapshots/).
   Confirm point count, sample IDs and vector dimensions before switching.
   Do not expose the Qdrant ports or start two instances on one directory.
5. Put the verified SQLite copy in a clean knowledge directory. Preserve the
   matching scheduler and processing state. Rebuild BM25 from trusted SQLite
   data if needed. Never unpickle an unknown index. Follow [account recovery](Accounts.md)
   for a restored database, including invalidate-restored before startup,
   key rotation and reconciliation. An activated database must keep accounts mode.
6. Compare article IDs, feedback owner, source visibility, Admin access and
   last run with the source. Keep the old stack stopped and available until
   these checks pass. For an in-place compatible image upgrade, retain a backup,
   build the new pair and recreate app and proxy on the same volumes.
   Revert the image pair only if the schema remains compatible.

| Mount | Contents |
|---|---|
| app_data at /var/lib/ai-radar | knowledge/knowledge.db and sidecars, search/bm25_index.pkl, metrics, state, backups |
| qdrant_data at /qdrant/storage | Private vector collection |
| /tmp in each web container | Disposable files only |

Use `docker compose stop` to pause or `docker compose down` to remove the
containers while retaining named volumes. Never use volume deletion as a repair.

## Run container validation

From a clean checkout with Python 3.12, a Docker daemon and available disk space,
run the same tests as the native AMD64 and ARM64 jobs. Tests use generated
credentials, a unique project name and disposable volumes. Browser installation
may require OS libraries. Keep the JSON report separate from production logs.

```powershell
python -m pip install -r requirements.txt -r requirements-dev.txt playwright==1.66.1
python -m playwright install chromium
python -m pytest tests/deployment -m "not integration" -q
python -m scripts.validate_container --image ai-radar:ci --json
```

The validator builds both images with the current commit label. With --skip-build
it requires these exact local tags and labels. It checks the user, platform,
imports, frontend, old and new images, volumes, browser, SIGTERM and restart.
Reports contain ok, image, proxy, sha, platform, execution, size_bytes and
per-check status. Exit 0 means verified, 1 means a check failed and 2 means
invalid arguments. For emulation explicitly pass --platform and --execution
emulated. Do not size cloud hardware from emulated timings. Record native idle
RAM with `docker stats --no-stream` and elapsed time until ready separately.

## Troubleshooting

| Symptom | Check |
|---|---|
| Web unavailable | Inspect `docker compose ps`. Resolve the first startup error. Confirm Admin bootstrap, CSRF key, port, UID and Qdrant availability. |
| 403 or session check failed | Use 127.0.0.1 and the configured port. Verify the proxy and API share the same network namespace. Recreate both together. |
| Empty feed after upgrade | Check the Compose project and mounted volume IDs before writing. Verify the approved source list. |
| Unhealthy container | The internal loopback probe only tests the web process. Check API readiness and Qdrant separately. |
| Host Python cannot connect to Qdrant | Check that the dev override was used for the Qdrant-only service. |
| Port conflict | Change RADAR_PORT. Keep API and storage private. |

Do not share raw environment dumps, account links, logs or backup contents in
issue reports. This profile is for local evaluation. Public TLS, mail validation,
off-host backup automation and authenticated production Qdrant belong to the
deployment stage.

## Private HTTPS deployment

Use Linux, Compose 2.24.4 or newer, Python 3.12 with the project requirements,
OpenSSL, jq, GnuPG and util-linux. Use [the production example](../.env.production.example)
and the [validation policy](../scripts/validate_deployment.py). An empty
WEB_PUBLIC_SOURCES is a safe starting point but validation requires at least
one approved pair. The host never builds images. Provision a
clean, read-only checkout per SHA under `/srv/ai-radar/<sha>`, a stable project
name `ai-radar` and a private persistent `/var/lib/ai-radar-deploy` directory.
Use separate machines and approval keys for staging and production. Never expose
the Docker socket. Restrict the deploy principal to an isolated deployment host
and a root-owned forced command. Docker privileges are effectively host control.

### Manual publication and promotion

1. Configure required reviewers and protected branch policies on GitHub environments
   `registry`, `staging`, `production`. Only allow trusted refs. Set environment
   variable DEPLOY_HOST and secrets DEPLOY_KEY and DEPLOY_KNOWN_HOSTS from an
   independently checked host key. No deployment key belongs in a PR or image.
2. Require a successful Container validation from a push or manual dispatch
   for the exact SHA. A pull request run alone cannot satisfy this gate.
   Dispatch Approved deployment on the
   tested branch (`feature/deployment`, `develop` or `main`) with tier staging and its exact SHA. Leave tag and staging_run
   empty. The registry job builds two multi-platform indexes. Save the staged-pair
   artifact and compare each platform digest and revision before approval.
3. Operators install a reviewed copy of deploy/receive.sh outside the checkout,
   using `restrict,command="/usr/local/sbin/radar-receive"` on the SSH key.
   Provision receiver.lock, /etc/ai-radar/tier and a host-specific approvers.gpg.
   Place the exact release.json and its detached OpenPGP signature release.sig
   in .deploy. Keep the signing key offline. Approve only while traffic and all
   external writers are fenced. Create the isolated flag for that maintenance
   window and remove it before reopening. The first installation is interactive.
4. For production dispatch on main, supply the reviewed stable tag (e.g. 1.0.0)
   and successful staging run ID for the identical SHA. Reproduce the promoted
   file with `jq -cS --arg version "$TAG" '.version=$version' release.json`
   **only as a review aid**. Sign the exact bytes generated by Python
   `json.dumps(data, sort_keys=True) + "\n"` after replacing version. Verify
   the approved digests are unchanged. A new main merge commit needs its own
   staging run. No tag, push or PR starts a rollout.

### Validation from the private edge

Map the approved domain to the host loopback in the verifier's private resolver.
Run `python -m scripts.verify_deployment --base-url https://news.example.org --compose --json`
with the actual origin. It verifies immutable runtime image IDs and revision labels,
account activation, a SQLite row count, a readable vector, HTTPS, a hashed asset,
the Host boundary and the two JSON probes. A blank install stays isolated until
approved records and their vectors are imported. Exit 0 passes, 1 stops a
cutover, 2 indicates invalid options. GET retries are limited to three attempts
with two seconds between transient failures. POST is never retried.

Only on synthetic staging, inject RADAR_STAGING_ORIGIN, RADAR_TEST_USER_EMAIL,
RADAR_TEST_USER_PASSWORD, RADAR_TEST_ADMIN_EMAIL and RADAR_TEST_ADMIN_PASSWORD
through a private process environment. Set RADAR_TEST_QUERY to a term present
in the approved corpus and add --synthetic. These tests create sessions and
consume search counters. Add --chat only with explicit permission for one
charged streaming question. --metrics requires an explicit staging origin and disposable Admin credentials.

## Release acceptance

Use the [production checklist](Operations/ProductionChecklist.md),
[verification runbook](Operations/Runbook.md) and
[isolated restore procedure](Operations/BackupRestore.md) before completing
the [release evidence](Operations/ReleaseChecklist.md).
