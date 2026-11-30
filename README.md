# Quittung

[![CI](https://github.com/vdchen/Quittung/actions/workflows/tests.yml/badge.svg)](https://github.com/vdchen/Quittung/actions/workflows/tests.yml)
![Python 3.11](https://img.shields.io/badge/python-3.11-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.128-009688?logo=fastapi&logoColor=white)
![PostgreSQL 16](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)
![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)

**Quittung** is an asynchronous, AI-native receipt ingestion and expense analytics backend built with FastAPI, Celery, PostgreSQL, and Google Gemini 2.5 Flash. It eliminates manual expense logging by accepting receipt photos and PDFs via a Telegram webhook or secured REST API, extracting and categorising structured line items (including German *Pfand* deposits) in background workers, and enforcing database-level deduplication. Users receive instant structured summaries in Telegram and can export multi-sheet Excel reports with monthly and category-level analytics on demand.

---

## System Architecture

```mermaid
graph TD
    subgraph Clients
        TGUser["Telegram User"]
        APIClient["REST Client"]
    end

    subgraph Edge["FastAPI Service (Uvicorn ASGI)"]
        Webhook["POST /api/v1/telegram/webhook<br/>(X-Telegram-Bot-Api-Secret-Token + Aiogram)"]
        RestAPI["REST Endpoints (/receipts, /exports)<br/>(X-API-Key + FastAPI-Limiter 20 req/min)"]
        Health["GET /health<br/>(Postgres + Redis probe)"]
    end

    subgraph Infra["Shared Infrastructure"]
        Redis[("Redis 7<br/>Broker · Result Backend (1h TTL) · Rate Limits")]
        Volume[("Shared Volume<br/>uploads_data/")]
        PG[("PostgreSQL 16<br/>receipts + line_items<br/>(uq_receipt_duplicate)")]
    end

    subgraph Async["Background Processing"]
        Worker["Celery Worker (concurrency=4)<br/>process_receipt_task · generate_export_task"]
        Beat["Celery Beat<br/>Hourly cleanup_uploads_task (24h TTL)"]
    end

    subgraph External["External Services"]
        Gemini["Google Gemini 2.5 Flash<br/>(Structured JSON Output)"]
        TGApi["Telegram Bot API"]
    end

    TGUser -->|"Photo / PDF / Commands"| TGApi
    TGApi -->|"Signed Webhook POST"| Webhook
    APIClient -->|"Multipart Upload / Export / Poll"| RestAPI

    Webhook -->|"Download via httpx + aiofiles"| Volume
    RestAPI -->|"64 KB Chunked Stream (10 MB cap)"| Volume
    RestAPI <-->|"Sliding-Window Rate Limit / Task Poll"| Redis

    Webhook -->|"Enqueue Task (file_path)"| Redis
    RestAPI -->|"Enqueue Task (file_path) → 202"| Redis

    Redis -->|"Consume Tasks"| Worker
    Beat -->|"Schedule Hourly Purge"| Redis
    Worker -->|"Read Upload / Write .xlsx / Purge Old Files"| Volume
    Worker -->|"Multimodal Extraction (Thread Pool)"| Gemini
    Worker -->|"Async Persist / Eager Read (asyncpg + NullPool)"| PG
    Worker -->|"HTML Summary / .xlsx Document"| TGApi
    Health -.->|"SELECT 1 / PING"| PG
    Health -.->|"PING"| Redis
```

### Receipt Processing Lifecycle

```mermaid
sequenceDiagram
    autonumber
    actor User as Client / Telegram User
    participant API as FastAPI API
    participant Disk as Shared Volume (uploads/)
    participant Redis as Redis Broker/Backend
    participant Worker as Celery Worker
    participant Gemini as Gemini 2.5 Flash
    participant DB as PostgreSQL

    User->>API: POST /api/v1/receipts/upload (or Telegram Webhook)
    API->>API: Validate X-API-Key / Webhook Secret & Rate Limit
    API->>Disk: Stream file to disk (64 KB chunks, max 10 MB)
    API->>Redis: Enqueue process_receipt_task(file_path, mime_type, chat_id)
    API-->>User: 202 Accepted { task_id } (or instant Telegram ack)

    Redis->>Worker: Deliver task
    Worker->>Disk: Read receipt bytes
    Worker->>Gemini: generate_content(response_schema=ReceiptExtractionSchema, temp=0)
    Gemini-->>Worker: Structured JSON payload
    Worker->>Worker: Validate via Pydantic v2 (retry w/ backoff on transient/schema errors)
    Worker->>DB: INSERT receipt + line_items (guarded by uq_receipt_duplicate)
    alt Duplicate Detected (check or UniqueConstraint violation)
        Worker-->>User: Telegram duplicate warning / { status: "duplicate" }
    else Saved Successfully
        Worker-->>User: Telegram HTML receipt breakdown / { status: "success", id }
    end
```

---

## Tech Stack & Key Architectural Decisions

| Layer | Technology | Role |
| :--- | :--- | :--- |
| **Web / API** | FastAPI · Uvicorn · Pydantic v2 | Async REST API, OpenAPI docs, strict schema validation |
| **Multimodal AI** | Google Gemini 2.5 Flash (`google-genai`) | Native image & PDF parsing with constrained JSON schema output |
| **Messaging** | Aiogram 3.x · `httpx` | Webhook dispatcher (`/start`, `/help`, `/export`, media) & async Bot API notifications |
| **Task Queue** | Celery 5 · Celery Beat · Redis 7 | Distributed background execution, retry backoff, scheduled disk cleanup |
| **Database** | PostgreSQL 16 · `asyncpg` · SQLAlchemy 2.0 (async) · Alembic | Relational persistence (`Receipt` 1→N `LineItem`) and schema migrations |
| **Analytics / Export** | Pandas · OpenPyXL | Multi-sheet Excel workbooks (`All Items`, `Global Analytics`, per-month breakdowns) |
| **Security & Ops** | `fastapi-limiter` · `structlog` · Docker Compose | Redis rate limiting, JSON structured logging, containerised deployment |

### Why These Architectural Choices?

- **FastAPI + Streaming Uploads & Magic-Byte Verification (`aiofiles`)**: FastAPI provides async ASGI concurrency and automatic OpenAPI contracts. On `/api/v1/receipts/upload` and Telegram media downloads, files are streamed to disk in 64 KB chunks with magic-byte signature verification and an immediate size cap (`MAX_UPLOAD_SIZE_MB`)—preventing MIME spoofing, OOM spikes under concurrent uploads, and passing large binary blobs through Redis.
- **Celery + Redis over In-Process Background Tasks**: Multimodal LLM extraction (2–6s latency) and Pandas Excel generation are decoupled from HTTP and Telegram webhook timeouts. Celery delivers automatic retries with exponential backoff and jitter (`max_retries=5`) for transient AI/network errors while failing fast on permanent client errors (e.g. password-protected PDFs). Task results expire after 1 hour (`result_expires = 3600`) to prevent unbounded Redis memory growth, and Celery Beat triggers an hourly `cleanup_uploads_task` to purge files older than 24 hours.
- **PostgreSQL + `asyncpg` + SQLAlchemy 2.0 Async (`NullPool` in Workers)**: `asyncpg` uses PostgreSQL's native binary wire protocol without blocking the event loop. Because Celery workers are synchronous and execute async code via isolated `asyncio.run()` calls per task, each task uses an isolated `AsyncEngine` with `NullPool` to prevent `asyncpg` event-loop cross-attachment errors.
- **Database-Enforced Idempotency (`uq_receipt_duplicate`)**: Application-level `SELECT`-before-`INSERT` checks suffer from check-then-act race conditions when concurrent workers process duplicate webhook deliveries. A composite `UniqueConstraint("telegram_id", "merchant_name", "total_amount", "date")` paired with explicit `IntegrityError` handling guarantees at-most-once persistence even under concurrent inserts (verified by `tests/test_race_conditions.py`).
- **Gemini 2.5 Flash + Pydantic v2 as an Untrusted-AI Boundary**: Multimodal LLM parsing removes brittle OCR template maintenance across diverse German/EU receipts while categorising domain-specific items (*Pfand* → `Deposit`). Because LLMs are non-deterministic, `response_schema=ReceiptExtractionSchema` with `temperature=0` is paired with explicit `ReceiptExtractionSchema.model_validate()`, and blocking SDK / Pandas I/O calls are offloaded to `loop.run_in_executor()`.
- **Hardened Security, Containers & Observability**: Both `X-API-Key` (REST) and `X-Telegram-Bot-Api-Secret-Token` (webhook) use constant-time `secrets.compare_digest` verification, paired with Redis-backed rate limiting (20 req/min). Multi-stage Docker builds ship a lean non-root production image (`appuser`) with a native `HEALTHCHECK`, structured JSON logging via `structlog`, and `/health` returning HTTP `503` if PostgreSQL or Redis is degraded.

---

## Quick Start

### Prerequisites

- **Docker** & **Docker Compose** (v2+)
- **Python 3.11+** (only required for bare-metal local development or running `scripts/set_webhook.py` on the host)
- A [Google AI Studio API Key](https://aistudio.google.com/)
- A [Telegram Bot Token](https://core.telegram.org/bots#botfather) + a public HTTPS tunnel (e.g. [ngrok](https://ngrok.com/)) if using the Telegram webhook

### Option 1: Docker Compose (Recommended)

1. **Clone the repository and configure environment variables:**

   ```bash
   git clone https://github.com/vdchen/Quittung.git
   cd Quittung
   cp .env.example .env
   ```

   Generate strong secrets and update `.env`:

   ```bash
   openssl rand -hex 32  # Use for API_KEY and TELEGRAM_WEBHOOK_SECRET
   ```

   Minimum required variables in `.env`:

   ```env
   POSTGRES_USER=postgres
   POSTGRES_PASSWORD=<strong-db-password>
   POSTGRES_DB=quittung_db
   DATABASE_URL=postgresql+asyncpg://postgres:<strong-db-password>@db:5432/quittung_db
   REDIS_URL=redis://redis:6379/0
   API_KEY=<generated-api-key>
   GOOGLE_API_KEY=<your-google-ai-studio-key>
   TELEGRAM_BOT_TOKEN=<your-botfather-token>
   TELEGRAM_WEBHOOK_SECRET=<generated-webhook-secret>
   ```

2. **Build and launch the full stack:**

   ```bash
   docker compose up --build
   ```

   Compose builds the non-root `production` image once, boots `db` (PostgreSQL 16) and `redis` (Redis 7) with health checks, runs `alembic upgrade head` via the one-shot `migrations` container, and starts `api` (port `8000`, Uvicorn 2 workers), `worker` (Celery, concurrency 4), and `beat` (Celery Beat).

   Verify the service is healthy:

   ```bash
   curl http://localhost:8000/health
   # {"status":"ok","checks":{"redis":"ok","database":"ok"}}
   ```

   Interactive Swagger UI is available at `http://localhost:8000/docs` (automatically disabled when `ENVIRONMENT=production`).

3. **Register the Telegram Webhook (optional, for Bot usage):**

   With an HTTPS tunnel pointing at port `8000`:

   ```bash
   python scripts/set_webhook.py
   # Enter your public HTTPS URL (e.g. https://abc.ngrok.io): https://<your-tunnel>.ngrok-free.app
   ```

### Option 2: Local Development (Without Docker for App Processes)

Ensure PostgreSQL 16 and Redis 7 are running locally, update `DATABASE_URL` (`localhost:5432`) and `REDIS_URL` (`localhost:6379`) in `.env`, then:

```bash
python3.11 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt

# Apply database migrations
alembic upgrade head

# Terminal 1 — FastAPI server
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000

# Terminal 2 — Celery worker
celery -A app.core.celery_app worker --loglevel=info

# Terminal 3 — Celery Beat (hourly upload cleanup)
celery -A app.core.celery_app beat --loglevel=info --schedule=/tmp/celerybeat-schedule
```

---

## API Endpoints & Example Payloads

All `/api/v1/receipts/*` and `/api/v1/exports/*` routes require the `X-API-Key` header. Write endpoints are rate-limited to **20 requests/minute** via Redis.

| Method | Endpoint | Auth | Rate Limit | Description |
| :--- | :--- | :--- | :--- | :--- |
| `POST` | `/api/v1/receipts/upload` | `X-API-Key` | 20 / min | Upload a receipt (`pdf`, `jpeg`, `png`, `webp`, `heic/heif`; max 10 MB, magic-byte verified) |
| `GET` | `/api/v1/receipts/upload/status/{task_id}` | `X-API-Key` | — | Poll Celery task status and extraction result |
| `POST` | `/api/v1/exports/` | `X-API-Key` | 20 / min | Queue multi-sheet Excel report generation (optional `chat_id` query param) |
| `GET` | `/api/v1/exports/status/{task_id}` | `X-API-Key` | — | Poll export status or stream the completed `.xlsx` file |
| `POST` | `/api/v1/telegram/webhook` | `X-Telegram-Bot-Api-Secret-Token` | — | Receive signed Telegram updates (photos, PDFs, `/start`, `/help`, `/export`) |
| `GET` | `/health` | Public | — | Liveness/readiness probe (`200 OK` if Postgres & Redis reachable, else `503`) |
| `GET` | `/` | Public | — | Root service status |

### 1. Upload a Receipt

```bash
curl -X POST "http://localhost:8000/api/v1/receipts/upload" \
  -H "X-API-Key: ${API_KEY}" \
  -F "file=@tests/sample_receipt.pdf;type=application/pdf" \
  -F "chat_id=123456789"
```

**Response (`202 Accepted`):**

```json
{
  "task_id": "c7a9d3f4-8b2e-4f10-a91c-3f5c0c98e1b2",
  "status": "Processing started in background"
}
```

### 2. Poll Processing Status

```bash
curl -H "X-API-Key: ${API_KEY}" \
  "http://localhost:8000/api/v1/receipts/upload/status/c7a9d3f4-8b2e-4f10-a91c-3f5c0c98e1b2"
```

**Response (`200 OK`):**

```json
{
  "task_id": "c7a9d3f4-8b2e-4f10-a91c-3f5c0c98e1b2",
  "status": "SUCCESS",
  "result": {
    "status": "success",
    "id": 42
  }
}
```

*(If a receipt with the same `(telegram_id, merchant_name, total_amount, date)` already exists, `result` returns `{"status": "duplicate"}`.)*

### 3. Structured AI Extraction Schema (`ReceiptExtractionSchema`)

Internal Pydantic v2 contract enforced on every Gemini 2.5 Flash response:

```json
{
  "merchant_name": "REWE Markt GmbH",
  "total_amount": 14.85,
  "currency": "EUR",
  "date": "2026-05-04T00:00:00",
  "items": [
    { "name": "BIO VOLLMILCH 3,8%", "price": 1.65, "category": "Dairy" },
    { "name": "GRANA PADANO", "price": 4.95, "category": "Dairy" },
    { "name": "PFAND 0,25 EURO", "price": 0.25, "category": "Deposit" }
  ]
}
```

### 4. Generate & Download Excel Export

```bash
# 1. Trigger async export
curl -X POST "http://localhost:8000/api/v1/exports/?chat_id=123456789" \
  -H "X-API-Key: ${API_KEY}"
```

**Response (`202 Accepted`):**

```json
{
  "task_id": "9e41b0c2-11a7-4e28-92f4-7c210e9a4d01",
  "message": "Export started",
  "poll_url": "/api/v1/exports/status/9e41b0c2-11a7-4e28-92f4-7c210e9a4d01"
}
```

```bash
# 2. Download the finished workbook (contains: "All Items", "Global Analytics", and per-month sheets)
curl -H "X-API-Key: ${API_KEY}" \
  -o your_expenses.xlsx \
  "http://localhost:8000/api/v1/exports/status/9e41b0c2-11a7-4e28-92f4-7c210e9a4d01"
```

### 5. Telegram Bot Commands

| Trigger | Behaviour |
| :--- | :--- |
| `/start` | Welcome message and quick command overview |
| `/help` | Supported file formats and command reference |
| `/export` | Queues Excel report generation and sends `your_expenses.xlsx` directly in chat |
| Photo or PDF upload | Streams media asynchronously with MIME & size checks, enqueues Gemini extraction, and replies with an itemised HTML summary |

---

## Testing & Quality Assurance

Tests run against an isolated PostgreSQL test database (`quittung_test_db`) using the dedicated `test` Docker target (`requirements-dev.txt`). CI (`.github/workflows/tests.yml`) enforces `ruff` linting and a minimum **80% coverage gate** while skipping live Gemini integration tests (`-m "not integration"`).

```bash
# Run unit & mocked-SDK tests inside Docker with coverage gate (matches CI)
BUILD_TARGET=test ENV_FILE=.env.test docker compose run --rm api \
  pytest -m "not integration" --cov=app --cov-report=term-missing --cov-fail-under=80

# Run live Gemini integration test (requires valid GOOGLE_API_KEY in .env.test)
BUILD_TARGET=test ENV_FILE=.env.test docker compose run --rm api pytest -m integration

# Lint & secret scanning locally
ruff check app/ tests/
pre-commit run --all-files
```

| Test Module | Coverage Scope |
| :--- | :--- |
| `tests/test_api.py` | REST upload, magic-byte MIME verification, 413 size limit, API key auth, `/health` 200/503, export download |
| `tests/test_telegram.py` | Constant-time webhook secret check (403/500/200), session cleanup, MIME/size guards, `/start`, `/export`, media handlers |
| `tests/test_worker.py` | End-to-end worker flow, duplicate handling, retry exhaustion, Telegram network errors |
| `tests/test_integration_ai.py` | Gemini SDK-level mocking for valid and malformed JSON responses |
| `tests/test_negative.py` | Encrypted PDFs (no retry), corrupted images, DB outages, missing files, invalid MIME |
| `tests/test_race_conditions.py` | Concurrent dual-session insert test proving `uq_receipt_duplicate` prevents duplicates |
| `tests/test_services.py` | Receipt persistence, duplicate edge cases, HTML escaping, and Excel report generation |
| `tests/test_cleanup.py` | Periodic stale upload deletion (`cleanup_uploads_task`) |
| `tests/test_pipeline.py` | Live end-to-end extraction against Google Gemini (`@pytest.mark.integration`) |

---

## Project Structure

```text
Quittung/
├── app/
│   ├── api/
│   │   ├── deps.py                  # Constant-time X-API-Key dependency
│   │   └── endpoints/v1/
│   │       ├── api.py               # v1 router aggregator
│   │       ├── receipts.py          # Streaming upload, magic-byte check & status polling
│   │       ├── exports.py           # Async Excel export trigger & file download
│   │       └── telegram.py          # Signed Telegram webhook & Aiogram handlers
│   ├── core/
│   │   ├── config.py                # Pydantic BaseSettings (.env / .env.test)
│   │   ├── celery_app.py            # Celery broker/backend & Beat schedule
│   │   └── logging.py               # Centralised structlog (console dev / JSON prod)
│   ├── db/
│   │   ├── base.py                  # SQLAlchemy DeclarativeBase
│   │   └── utils.py                 # Auto-create database utility (asyncpg)
│   ├── models/receipt.py            # Receipt & LineItem ORM models + UniqueConstraint
│   ├── schemas/receipt.py           # Pydantic v2 AI extraction schemas
│   ├── services/
│   │   ├── ai_service.py            # Gemini 2.5 Flash client (executor-wrapped)
│   │   ├── receipt_service.py       # Persistence & race-safe duplicate detection
│   │   ├── export_service.py        # Multi-sheet Pandas/OpenPyXL report builder
│   │   └── notifications.py         # Decoupled HTML-escaped notification formatters
│   ├── tasks/worker.py              # Celery tasks (process, export, cleanup)
│   └── main.py                      # FastAPI factory, lifespan, CORS, 200/503 /health
├── migrations/                      # Alembic async migrations
├── scripts/set_webhook.py           # One-shot Telegram webhook registration script
├── tests/                           # Pytest async unit, negative, race & integration tests
├── .github/workflows/tests.yml      # CI: Ruff lint + Dockerised pytest (≥80% coverage)
├── .pre-commit-config.yaml          # Gitleaks secret scanning + Ruff + standard hooks
├── .dockerignore                    # Excludes secrets, git metadata & caches from builds
├── .gitattributes                   # Enforces LF line endings across platforms
├── Dockerfile                       # Multi-stage non-root build (production & test targets)
├── docker-compose.yml
├── entrypoint.sh
├── requirements.txt                 # Production runtime dependencies only
├── requirements-dev.txt             # Dev/test dependencies (pytest, ruff, mypy, pre-commit)
└── .env.example
```

---

## Environment Variables

| Variable | Required | Default | Description |
| :--- | :---: | :--- | :--- |
| `DATABASE_URL` | Yes | — | PostgreSQL `asyncpg` connection string |
| `REDIS_URL` | Yes | — | Redis URL for Celery broker, result backend, and rate limiter |
| `API_KEY` | Yes | — | Secret token required in `X-API-Key` header for REST endpoints |
| `GOOGLE_API_KEY` | Yes | — | Google AI Studio key for Gemini 2.5 Flash |
| `TELEGRAM_BOT_TOKEN` | Yes | — | Bot token from `@BotFather` |
| `TELEGRAM_WEBHOOK_SECRET` | Yes | — | Secret token validated via `X-Telegram-Bot-Api-Secret-Token` |
| `ENVIRONMENT` | No | `development` | `development` · `testing` · `production` (controls Swagger docs & JSON logs) |
| `DEBUG` | No | `False` | Enables SQLAlchemy query echoing and `DEBUG` log level |
| `API_PORT` | No | `8000` | Host port mapped to the API service in `docker-compose.yml` |
| `CORS_ORIGINS` | No | `["http://localhost:8000"]` | JSON list or comma-separated allowed origins |
| `UPLOAD_DIR` | No | `uploads` | Directory for staged uploads and generated `.xlsx` reports |
| `MAX_UPLOAD_SIZE_MB` | No | `10` | Hard cap on REST & Telegram upload size (`413` if exceeded) |
| `UPLOAD_CLEANUP_HOURS` | No | `24` | Retention window before Celery Beat purges files in `UPLOAD_DIR` |

---

## License

Distributed under the MIT License. See [`LICENSE`](LICENSE) for details.