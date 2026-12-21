# AI-Radar

AI-Radar turns AI news, research feeds and repository updates into a searchable
collection. Read a story, ask a question with citations, or browse a saved
daily digest. One installation can serve guests, readers and administrators.

![Python](https://img.shields.io/badge/Python-3.12-blue)
![License](https://img.shields.io/badge/License-MIT-green)
![Architecture](https://img.shields.io/badge/Architecture-Modular%20Monolith-lightgrey)

**1.0.0 candidate** · HTTP API v1 · Single-host deployment.
The [release checklist](docs/Operations/ReleaseChecklist.md) covers outstanding
operational checks. A version string alone does not indicate a live rollout.

[Get started](#getting-started) · [Documentation](docs/README.md) · [API](docs/API.md) · [Accounts](docs/Accounts.md) · [Deploy](docs/Deployment.md)

## Product tour

![AI-Radar news feed in dark mode](assets/images/web-feed-dark.png)

> Screenshots show the current interface with illustrative fixture articles,
> not live news or ingestion results. The artwork is decorative.

<details>
<summary>Light theme and mobile preview</summary>

![AI-Radar news feed in light mode](assets/images/web-feed-light.png)

<img src="assets/images/web-feed-mobile.png" alt="AI-Radar mobile reading experience in light mode" width="320" />

</details>

| Page | What to try in accounts mode |
| --- | --- |
| Feed and Explore | Open `/`, filter `/knowledge` by source, then follow an article to its original URL. Guests can search by keyword. |
| Ask AI | Sign in to ask about your collection or pin a story as K1. Open a citation to check the source. |
| Daily digest | Read reviewed editions at `/digest`. Viewing the archive never generates or sends a digest. |
| Your space | At `/settings` manage your profile, password and digest preference. Registration and email consent are separate choices. |
| Admin | At `/admin` inspect model usage, deliveries and integrations. Manage access at `/admin/accounts`. Administrators can add a public article URL when Groq is configured. |

The home page opens as a reader. In accounts mode the operator chooses which
sources guests and users can read. **An empty public list hides every source**
from these readers, even if an Admin sees articles. Registration starts closed.

## How it works

```mermaid
flowchart TD
  Sources["RSS · GitHub · Hugging Face"] --> Update["Acquire and process"]
  Update --> DB[(SQLite)]
  DB --> Search["BM25 and Qdrant"]
  DB --> Digest["Saved daily editions"]
  Search --> QA["Rank and validate citations"]
  DB --> Web["FastAPI and React reader"]
  QA --> Web
  Digest --> Web
  Digest --> Delivery["Optional notifications"]
```

| Layer | Implementation |
| --- | --- |
| Collection | Scheduled acquisition, batch CLI and manual URL intake |
| Storage | SQLite for records and accounts, local BM25 for keywords, Qdrant for vectors |
| Generation | Ollama by default or Groq, with one optional fallback. Manual Add uses Groq only |
| Embeddings | Ollama (768 dimensions) or Cohere (1,024). Keep the collection and query model aligned |
| Web | Python 3.12, FastAPI, Uvicorn, React, TypeScript, Vite and an OpenAPI-generated client |
| Interfaces | Browser API, separate read-only MCP server, optional Brevo and Zalo OA integrations |
| Deployment | Docker Compose with private storage and a same-origin proxy, manual promotion between environments |

## Getting started

| Goal | Start here |
| --- | --- |
| Preview with fictional data | Option A with Node.js 22.12+ and npm |
| Run Python and Vite locally | Option B with Python 3.12, Node.js, Qdrant and configured models |
| Run the full local stack with accounts | [Docker setup and validation](docs/Deployment.md) on loopback port 8080 |
| Prepare private HTTPS staging | [Operator runbook](docs/Operations/Runbook.md) with approved images and isolated volumes |

Use the same revision for the frontend and backend. For this candidate, start
with the integrated branch. Existing installations should preserve private
configuration files and storage before changing revisions.

```powershell
git clone --branch develop https://github.com/letuandatt/AI-Radar.git
cd AI-Radar
```

Run the following PowerShell examples from the repository root.

### Option A — UI preview

```powershell
cd web
npm ci
npm run dev:mock
```

Open [http://127.0.0.1:5173](http://127.0.0.1:5173).

This mode uses Mock Service Worker in the browser. Open **Explore**, select
**Ask AI** on the sample RAG article, then choose **Summarize this story**.
The preview returns a scripted answer with a clickable citation. Digest history
starts empty.

**New Chat** clears the conversation and keeps the pinned article. Select
**Clear context** to search the whole collection again. Chat history stays in
the current browser tab and resets when the local date changes. See the
[chat API documentation](docs/API.md) for the JSON and SSE formats.

For the separate mock account flow, load `/login` directly in a fresh tab.
Use fictional input. The mock worker selects the preview at page load.
Stop Vite with `Ctrl+C` before switching modes. Never use the demo to verify
permissions or real mail delivery.

### Option B — Local application with real data

#### Prepare Python

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

On macOS/Linux, use `python3.12 -m venv .venv` and
`source .venv/bin/activate`. Use `cp -n .env.example .env` and
`cp -n .env.web.example .env.web` to preserve existing files.

#### Configure the backend

Create missing files in a new checkout. Keep any existing settings.

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
if (-not (Test-Path .env.web)) { Copy-Item .env.web.example .env.web }
```

In `.env`, set or update these values. Replace the existing blank `QDRANT_URL`
line instead of adding a duplicate:

```dotenv
QDRANT_URL=http://127.0.0.1:6333
EMBEDDING_PROVIDER=ollama
OLLAMA_BASE_URL=http://localhost:11434
LLM_PRIMARY_PROVIDER=ollama
LLM_FALLBACK_PROVIDERS=[]
OLLAMA_MODEL=qwen3:4b
ACQUISITION_SCHEDULE_ENABLED=false
ACQUISITION_RUN_ON_STARTUP=false
DIGEST_ENABLED=false
```

Keep `COHERE_API_KEY=` and `QDRANT_API_KEY=` in `.env` even if both are
empty for local Ollama and unauthenticated development Qdrant. Settings
requires both entries and `QDRANT_URL` even for the update CLI dry run.

The web reader can start without a Groq key when the provider chain uses
only Ollama. To enable Manual Add, configure `GROQ_API_KEY` and a supported
`GROQ_MODEL` on the backend and restart. This operation sends article data to
Groq for extraction, analysis and importance scoring. Without it, Manual Add
returns HTTP 503. Batch processing uses its own configured chain.

Cohere and Zalo credentials can remain empty when those integrations are disabled.

#### Start Qdrant and Ollama

Start Docker Desktop (or your Docker engine), then:

```powershell
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d qdrant
docker compose ps
Invoke-RestMethod http://127.0.0.1:6333
```

The dev override runs **Qdrant v1.19.1** on loopback port `6333` and stores data in
`./qdrant_storage`. Python and the frontend run on your host, not in Docker.

If you already have a Qdrant instance, keep using its existing storage and point
`QDRANT_URL` at it. Do not start a second instance on the same port or silently
replace an existing volume with an empty directory.

Install and start Ollama, then download the models used by the current defaults:

```powershell
ollama pull nomic-embed-text-v2-moe
ollama pull qwen3:4b
ollama list
```

If Ollama is not already running, run `ollama serve` in a separate terminal.
These models serve different purposes: `nomic-embed-text-v2-moe` generates
embeddings; `qwen3:4b` handles LLM processing. Keep the embedding provider
consistent with an existing collection's vectors.

#### Choose the web access mode

The native example selects `WEB_AUTH_MODE=legacy`, a local single-operator
mode with optional HTTP Basic and no account pages. For cookie sessions,
follow [Accounts setup and rollback](docs/Accounts.md) before switching.
Do not bootstrap an already activated database.
In accounts mode the public feed opens first. Sign in at `/login` to use
personal features. Registration starts closed.

#### Start the backend

In the activated Python terminal, from the repository root:

```powershell
python -m app.main
```

This initializes the repository, scheduler and web API. The example
above keeps automatic acquisition off. To schedule updates, configure sources,
then set `ACQUISITION_SCHEDULE_ENABLED=true` and restart. The daily check
uses the process clock (06:00 by default) and persisted scheduler state.
Opening a page reads stored content without starting ingestion.

#### Start the frontend

In a second terminal, from the repository root:

```powershell
cd web
npm ci
npm run dev
```

Open [http://127.0.0.1:5173](http://127.0.0.1:5173).
Vite forwards `/api/` requests to `http://127.0.0.1:8000`.
Use `npm run dev` for the live local API.

Check through Vite to preserve the configured browser origin.

```powershell
Invoke-RestMethod http://127.0.0.1:5173/api/v1/health
Invoke-RestMethod http://127.0.0.1:5173/api/v1/ready
```

Expect `status: ok` for liveness. Readiness reports `ready` or `degraded`
with HTTP 200 and `unavailable` with 503. Check the response body and
[component health](docs/Operations/Monitoring.md) before accepting traffic.

For optional Basic Auth in local legacy mode, set both `WEB_USERNAME` and `WEB_PASSWORD`
(at least 16 characters) in `.env.web`, restart the backend, and open
[the proxied health endpoint](http://127.0.0.1:5173/api/v1/health) to sign in.
The command-line health checks above assume authentication is disabled.
Remote access requires a separate [HTTPS deployment](docs/Deployment.md#private-https-deployment).

#### Populate a new repository

A fresh checkout has no collected articles or saved digests. An empty feed is
expected until acquisition and processing have stored knowledge.

Configure sources in `.env` using `RSS_SOURCES`, `GITHUB_REPOSITORIES`, or
`HF_SOURCES`. Their JSON shapes are documented in
[`Settings`](app/config/settings.py). GitHub discovery additionally requires
`GITHUB_DISCOVERY_ENABLED=true`. Use a valid `GITHUB_TOKEN` when needed.

For a first run choose a trusted source you are allowed to process. For example,
the following .env entry registers a feed. In accounts mode, independently
approve the matching type and name in .env.web before publishing it.

```dotenv
RSS_SOURCES=[{"name":"techcrunch","url":"https://techcrunch.com/feed/"}]
```

To run a small batch manually, stop the backend first to avoid overlapping
repository writers, then run from the repository root:

```powershell
python scripts/update_knowledge.py --dry-run --max-articles 5 --limit 5
python scripts/update_knowledge.py --max-articles 5 --limit 5
```

The second command fetches configured sources, processes articles, writes
knowledge, and runs analysis. It can invoke your configured LLM providers.
`--max-articles` limits inputs selected after fetching. `--limit` caps new
content analyses. Group and pattern calls can still use the full time window.
Restart `python -m app.main` afterward and refresh the frontend.
Batch writes queue search updates in SQLite. Each cycle with pending work
refreshes BM25 and upserts changed vectors. On index failure the CLI returns
1 (partial) and the next update retries unfinished work, even with no new input.
Analysis-only runs skip this step. For older data, see
[offline index repair](docs/Architecture/03_Runtime/data_flow.md#xử-lý-lệch-chỉ-mục).
The digest archive remains empty until a separate digest workflow saves an edition.

### Daily digest delivery on a separately configured host

Both supplied Compose profiles keep digest delivery off. The following applies
to an approved native configuration.

The built-in acquisition job does not send digests. Schedule the separate
[publication CLI](docs/Architecture/03_Runtime/daily_digest_pipeline.md) on
the host that owns the persistent SQLite file. Protect
the database and backups as subscriber data. The manual GitHub Actions workflow only
requests a dry run. The web API and job must use the same database.

- Set `DIGEST_ENABLED=true` and choose channels in `.env`. The default
  `["log"]` records a delivery without logging content. Use `[]` to disable all.
- Before adding `email`, follow the [mail prerequisites](docs/Accounts.md#mail-and-proxy-staging),
  configure `.env.email` and enable `WEB_EMAIL_CALLBACKS_ENABLED` only on an
  approved HTTPS host. Confirm that GET `/api/email/unsubscribe` with a dummy 32-character
  token displays the confirmation form. Verify Brevo callback authentication.
  Disable query-string logging on the proxy. Startup only checks local settings.
- `python scripts/send_digest.py --dry-run` checks arguments without opening
  storage. Without flags it targets the previous completed UTC day when enabled.
  `--date YYYY-MM-DD` selects a completed day. Prepare refined intelligence,
  analysis and importance scores first. The job reuses saved editions.
- Inspect `GET /api/v1/notifications` and `GET /api/v1/notifications/{delivery_id}`.
  Acceptance only confirms the provider took the request. Re-running the job
  retries eligible failures once due. Reconcile ambiguous or interrupted
  submissions with the provider. A rebuild never authorizes another edition.
  Unmatched legacy mail history blocks publication until reconciled.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| We couldn’t check your session | Check `/api/v1/auth/session` through Vite. Expect 204 in legacy or 200 with a CSRF token in accounts. Verify the API process and exact scheme, host and port. |
| No login or registration | Native legacy mode has no account form. Use accounts mode for sign-in. Registration also requires approved account mail. |
| Admin sees articles but guests do not | Verify the source type/name pairs in `WEB_PUBLIC_SOURCES`. Manual sources are private in accounts mode. |
| Qdrant connection refused / `WinError 10061` | Start Qdrant, check `docker compose ps`, and confirm `QDRANT_URL` and port `6333` |
| Ollama unavailable or model missing | Start Ollama, run `ollama list`, and verify both required models |
| Validation error after copying `.env.web` | Use the example's actual bool, port, and JSON-list values; do not leave them blank |
| API not listening on port `8000` | Set `WEB_ENABLED=true`, run from the repository root, and inspect backend startup logs |
| UI shows no articles | Confirm you used `npm run dev`, configured sources, and completed a successful ingestion run |
| Relative import error | Use `python -m app.main` from the root, not `python -m main.py` |

Stop the frontend and backend with `Ctrl+C`. To stop the Compose-managed Qdrant
without removing its storage, run `docker compose stop qdrant`.

---

## Contributing and verification

With the Python environment active, install the development requirements and run the checks from the repository root.

```powershell
python -m pip install -r requirements.txt -r requirements-dev.txt
ruff format --check .
ruff check .
python -m mypy app
python -m scripts.export_openapi
python -m pytest -q -m "not integration"
npm --prefix web ci
npm --prefix web run check
git diff --exit-code -- web/openapi.json web/src/api
```

See [test strategy](docs/SDD/12_Testing_Strategy.md) for integration prerequisites
and [release evidence](docs/Operations/ReleaseChecklist.md) for the pull request
from `develop` into `main`. Deployments require a separate approval.

## License

[MIT](LICENSE).
