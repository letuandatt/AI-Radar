<div align="center">

# AI-Radar

### Knowledge Intelligence System for AI Research

<div align="center">Automatically collect, process, organize, and retrieve AI knowledge through Daily Intelligence</div>
<div align="center">and Semantic Question Answering.</div>

<div style="margin-top: 20px;">

![Status](https://img.shields.io/badge/Status-1.0.0%20Candidate-orange)
![Python](https://img.shields.io/badge/Python-3.12-blue)
![License](https://img.shields.io/badge/License-MIT-green)
![Architecture](https://img.shields.io/badge/Architecture-Modular%20Monolith-lightgrey)

</div>
</div>

---

# 🚀 Overview

AI-Radar is a **Knowledge Intelligence System** for following AI research, news, and open-source projects. It collects updates from the sources you choose and organizes them into a searchable collection.

- 📬 **Daily AI Intelligence Digest** — catch up on a day’s highlights in a saved edition.
- 🔍 **Semantic Question Answering (RAG)** — ask about a topic and open the sources behind the answer.
- 📚 **Long-term Knowledge Base** — revisit articles and project updates across sources.

The project follows a **Documentation-First** approach. The [release checklist](docs/Operations/ReleaseChecklist.md) tracks the remaining operational checks for the 1.0.0 candidate.

---

# ❓ Why AI-Radar?

A single model release can appear in several places on the same day.

- A research team publishes a paper through an RSS feed.
- Developers discuss implementation details in a GitHub issue.
- The model and its datasets appear on Hugging Face.

AI-Radar brings those updates together. You can start with a story, ask what changed, and check each claim against the original sources.

---

# ✨ Key Features

- 🤖 Scheduled collection from RSS, GitHub, and Hugging Face
- 🧠 Article filtering, metadata extraction, and cross-source analysis
- 📬 Daily digests with optional email and Zalo OA delivery
- 🔎 Keyword, vector, and hybrid search with cited answers
- 👥 Guest access, reader accounts, and an admin dashboard
- 📦 Single-host deployment with backup and recovery tools

---

# 📸 Project Preview

A reading-first web experience for AI news, research, and open-source projects.

![AI-Radar news feed in dark mode](assets/images/web-feed-dark.png)

> Screenshots use sample articles to illustrate the interface. The artwork is decorative.

<details>
<summary>Light theme and mobile preview</summary>

![AI-Radar news feed in light mode](assets/images/web-feed-light.png)

<img src="assets/images/web-feed-mobile.png" alt="AI-Radar mobile reading experience in light mode" width="320" />

</details>

The web interface currently includes:

- **The feed** opens at `/`. Browse featured stories and filter by source category.
- **Explore** lets you search by keyword at `/knowledge`, filter by source, and open the original article.
- **Daily digest** shows reviewed editions at `/digest`. Opening the archive never generates or sends a digest.
- **Ask AI** lets signed-in readers ask about the collection or pin an article as K1 with **Ask AI about this**. Open any citation to check its source.
- **Your space** at `/settings` includes theme, chat response mode, profile, password, and digest preferences.
- **Admin dashboard** at `/admin` shows model usage, deliveries, and integrations. Administrators can manage accounts at `/admin/accounts` and add public article URLs when Groq is configured.

In accounts mode, guests can browse before signing in. **An empty public source list hides every source** from guests and readers, even if an administrator sees articles. Registration starts closed. Signing up and consenting to email are separate choices.

Run the interface locally using [Getting Started](#-getting-started).

---

# 🏗 High-Level Workflow

```mermaid
flowchart LR

A["RSS · GitHub · Hugging Face"] --> B[Knowledge Update Pipeline] --> C[(SQLite)]

C --> D[Daily Intelligence]
C --> E[BM25 and Qdrant]

D --> F[Web Reader]
D --> G[Optional Email and Zalo OA]

E --> H[Question Answering]
H --> F
```

For the complete architecture, see the [**Architecture Documentation**](docs/Architecture/README.md).

---

# 📚 Documentation

The project documentation is organized into dedicated document sets.

| Document | Description |
| --- | --- |
| 📘 [**Software Design Document (SDD)**](docs/SDD/README.md) | Requirements, system design, and data model |
| 🏛 [**Architecture**](docs/Architecture/README.md) | Components, runtime, and operations |
| 📝 [**Decision Log**](docs/DecisionLog/README.md) | Design rationale and architectural decisions |
| 🔌 [**API Specification**](docs/API.md) | HTTP API v1, permissions, and webhooks |
| 👥 [**Accounts**](docs/Accounts.md) | Access modes, account setup, and recovery |
| 🐳 [**Deployment**](docs/Deployment.md) | Docker Compose setup, validation, and upgrades |

> All detailed technical documentation is located in the [**docs/**](docs/README.md) directory.

---

# 🛠 Tech Stack

| Category | Technology |
| --- | --- |
| Language | Python 3.12 and TypeScript |
| Backend | FastAPI and Uvicorn |
| Frontend | React, Vite, and an OpenAPI-generated client |
| AI Framework | LangChain |
| LLM Provider | Ollama by default or Groq, with one optional fallback. Manual Add uses Groq only |
| Embedding | Ollama (768 dimensions) or Cohere (1,024). Use the same model for indexing and queries |
| Storage | SQLite for articles and accounts, BM25 for keywords, and Qdrant for vectors |
| Scheduler | In-process acquisition scheduler and separate batch commands |
| Integrations | Read-only MCP server, Brevo email, and Zalo Official Account |
| Deployment | Docker Compose on one host with private storage, a same-origin proxy, and manual promotion |

---

<a name="getting-started"></a>

# ⚡ Getting Started

These instructions target the **AI-Radar 1.0.0 candidate** and use **Windows PowerShell**. Run the commands from the repository root unless a step changes directories.

## 1. Clone the project

Use the same revision for the frontend and backend. The candidate is on `develop`.

```powershell
git clone --branch develop https://github.com/letuandatt/AI-Radar.git
cd AI-Radar
```

Already have the repository? Preserve your private configuration files and storage before switching revisions.

## 2. Choose a local mode

| Mode | Requirements | What you get |
| --- | --- | --- |
| UI preview | Node.js 22.12+ and npm | Option A with fictional data and scripted responses |
| Local application | Node.js, Python 3.12, Qdrant, and configured models | Option B with the Python runtime, scheduler, and Vite |
| Docker Compose | [Docker setup and validation](docs/Deployment.md) | Local stack with accounts on loopback port 8080 |
| Private HTTPS staging | [Operator runbook](docs/Operations/Runbook.md) | Approved images and isolated volumes on a separate host |

### Option A: UI preview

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

<a name="option-b--local-application-with-real-data"></a>

### Option B: Local application with real data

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

### Daily digest delivery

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

# 🧪 Contributing and Verification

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

---

# 📄 License

This project is licensed under the **MIT License**.

See the [`LICENSE`](LICENSE) file for details.

---

<div align="center">

**AI-Radar**

_Turning scattered AI information into structured knowledge._

</div>
