# Quittung

[![CI](https://github.com/vdchen/Quittung/actions/workflows/tests.yml/badge.svg)](https://github.com/vdchen/Quittung/actions/workflows/tests.yml)
![Version](https://img.shields.io/badge/version-2.0.0-0f172a)
![Python 3.11+](https://img.shields.io/badge/python-3.11+-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.128-009688?logo=fastapi&logoColor=white)
![React 19](https://img.shields.io/badge/React-19-61DAFB?logo=react&logoColor=black)
![PostgreSQL 16](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)
![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)

**Quittung** (`v2.0.0`) is a multi-user, Germany-first receipt ingestion, expense analytics, and tax-estimation platform built with **FastAPI**, **Celery**, **PostgreSQL 16**, **Google Gemini 2.5 Flash**, and a **React + TypeScript Personal Cabinet**.

Capture receipts via the **Telegram Bot** or **Web Personal Cabinet**, extract full German *Beleg* metadata (7% / 19% / 0% *MwSt* breakdown, payment method, *USt-IdNr.*, *Bon-Nr.*) with a **2-level category taxonomy** (`Groceries` → `Bakery`, `Dairy`, `Deposit`, etc., alongside `Restaurants`, `Office Supplies`, `Work Equipment`, `Software`, `Travel`, `Telecom`, `Education`, `Medical`, and `Handwerker`), edit line-item deductibility inline, estimate annual tax refunds under **§ 32a EStG**, and export multi-sheet Excel reports including a dedicated **`Tax Summary`** sheet.

---

## System Architecture (v2.0.0)

```mermaid
graph TD
    subgraph Clients
        WebUser["Web User (Browser)"]
        TGUser["Telegram User"]
        APIClient["Automation / REST Client"]
    end

    subgraph Frontend["Frontend Container (Nginx + React SPA)"]
        SPA["React 19 + TS + Vite + Tailwind + Recharts<br/>Dashboard · Receipts · Tax Calculator · Settings"]
    end

    subgraph Edge["FastAPI Service (Uvicorn ASGI)"]
        AuthAPI["/api/v1/auth/*<br/>(Register · Login · Refresh · Telegram /link)"]
        ReceiptsAPI["/api/v1/receipts/*<br/>(Upload · CRUD · Inline Item/Tax Edit)"]
        AnalyticsAPI["/api/v1/analytics/* & /api/v1/tax/*<br/>(KPIs · Drill-Down · MwSt & §32a EStG Engine)"]
        ExportsAPI["/api/v1/exports/*<br/>(Upgraded Multi-Sheet + Tax Summary .xlsx)"]
        Webhook["/api/v1/telegram/webhook<br/>(Aiogram: /start · /help · /export · /link · Media)"]
        Health["GET /health<br/>(Version + Postgres + Redis probe)"]
    end

    subgraph Infra["Shared Infrastructure"]
        PG[("PostgreSQL 16<br/>users · receipts · line_items · telegram_link_codes<br/>Numeric(12,2) monetary precision")]
        Redis[("Redis 7<br/>Broker · Results (1h TTL) · Rate Limits · JWT Revocation")]
        Volume[("Shared Volume<br/>uploads_data/ (24h TTL)")]
    end

    subgraph Async["Background Workers"]
        Worker["Celery Worker (concurrency=4)<br/>process_receipt_task · generate_export_task"]
        Beat["Celery Beat<br/>Hourly cleanup_uploads_task (+ DB file_path=NULL)"]
    end

    subgraph External["External Services"]
        Gemini["Google Gemini 2.5 Flash<br/>(Full German Beleg JSON Schema)"]
        TGApi["Telegram Bot API"]
    end

    WebUser -->|"HTTP/S"| SPA
    SPA -->|"/api/v1/* (JWT + httpOnly Refresh Cookie)"| AuthAPI
    SPA --> ReceiptsAPI
    SPA --> AnalyticsAPI
    SPA --> ExportsAPI
    APIClient -->|"X-API-Key"| ReceiptsAPI
    TGUser --> TGApi --> Webhook

    Webhook --> Volume
    ReceiptsAPI --> Volume
    AuthAPI --> PG
    ReceiptsAPI --> PG
    AnalyticsAPI --> PG
    Webhook --> Redis
    ReceiptsAPI --> Redis
    ExportsAPI --> Redis
    Redis --> Worker
    Beat --> Redis
    Worker --> Gemini
    Worker --> PG
    Worker --> TGApi
    Health -.-> PG
    Health -.-> Redis
```

---

## Key Features

### 1. Web Personal Cabinet (`frontend/`)
- **Dashboard (`/`)**: Total spent (EUR), Paid VAT (*MwSt*), Deductible Expenses, Estimated Tax Refund KPI cards; stacked monthly spending chart; Refundable vs. Personal donut; expandable 2-level category breakdown (`Groceries` → subcategories).
- **Receipts (`/receipts`)**: Drag-and-drop receipt upload (PDF, JPG, PNG, WebP, HEIC) with live Celery task polling; search & filter by category/deductibility; slide-over Receipt Detail Drawer with inline category, subcategory, deduction-type, and tax-deductible editing + **Belegvorhaltepflicht** retention reminder on high-value deductible expenses.
- **Tax Calculator (`/tax`)**: Interactive **Employee** vs. **Freelancer** simulator, Paid *MwSt* (`7%`/`19%`/`0%`) table, €1,230 *Werbungskosten-Pauschbetrag* progress bar, 70% *Bewirtung* handling, 20% non-cash *Handwerker* credit (with cash-ineligible warnings), €800 net GWG depreciation hints, and one-click `.xlsx` download.
- **Settings (`/settings`)**: Default German tax profile (Employee/Freelancer, gross income, custom marginal rate) and **Telegram Account Linking** (10-minute one-time `/link <CODE>` merging historical bot receipts into the web account).

### 2. Full German *Beleg* AI Extraction & `Numeric(12, 2)` Precision
- Migrated all monetary columns from `Float` to exact **`Numeric(12, 2)`** (`Decimal`) via Alembic.
- Legacy supermarket categories automatically map to `category="Groceries"` + `subcategory=<original>` (e.g., `Dairy`, `Bakery`, `Deposit`).
- Extracts `merchant_address`, `merchant_vat_id`, `receipt_number`, `document_type`, `payment_method`, `total_net`, `total_tax`, `tip_amount`, `vat_breakdown` (`7%`, `19%`, `0%`), and per-item `vat_rate`, `is_tax_deductible`, and `deduction_type`.
- Keeps cloud storage lean: `cleanup_uploads_task` deletes uploaded files older than 24 hours **and** sets `Receipt.file_path = NULL` in PostgreSQL so no broken paths remain.

### 3. German Tax Engine (`app/services/tax_service.py`)
- Exact `Decimal` implementation of the progressive **§ 32a EStG** tariff (Grundtarif).
- **Employee mode**: Applies **€1,230.00 *Werbungskosten-Pauschbetrag*** (showing remaining € to exceed threshold), 70% *Bewirtung* cap, and 20% non-cash *Handwerker* (§ 35a EStG) direct credit.
- **Freelancer mode**: Full net *Betriebsausgaben* deduction + recoverable ***Vorsteuer*** (paid MwSt on deductible business expenses).
- **GWG Hints**: Flags work equipment > €800 net (§ 6 Abs. 2 EStG).
- **Multi-Currency Safety**: Non-EUR receipts are listed separately and excluded from EUR tax totals.

> *Disclaimer: Tax estimates are for educational/planning purposes only and do not constitute binding tax advice (Steuerberatung).*

---

## Versioning & Git Branching Strategy

Quittung follows **[Semantic Versioning](https://semver.org/)** (`app/__version__.py` → exposed in OpenAPI, `GET /`, and `GET /health`) and **[Keep a Changelog](CHANGELOG.md)**.

- **`main`**: Production release branch (tagged e.g. `v1.0.0`, `v2.0.0`).
- **`staging`**: Pre-production QA & integration branch promoted from `dev`.
- **`dev`**: Active development integration branch for feature PRs.

---

## Quick Start (Docker Compose)

1. **Configure `.env`:**
   ```bash
   cp .env.example .env
   openssl rand -hex 32  # Generate values for API_KEY, JWT_SECRET_KEY, TELEGRAM_WEBHOOK_SECRET
   ```

2. **Launch the full stack (PostgreSQL, Redis, Migrations, FastAPI, Celery Worker/Beat, React SPA):**
   ```bash
   docker compose up --build
   ```

   - **Web Personal Cabinet**: `http://localhost:3000`
   - **FastAPI Backend**: `http://localhost:8000` (Swagger UI at `/docs` in non-production)
   - **Health Check**: `curl http://localhost:8000/health`

3. **Register Telegram Webhook (optional):**
   ```bash
   python scripts/set_webhook.py
   ```

---

## API Endpoints Overview

| Area | Method | Endpoint | Auth | Description |
| :--- | :--- | :--- | :--- | :--- |
| **Auth** | `POST` | `/api/v1/auth/register` | Public | Create account (returns JWT + `httpOnly` refresh cookie) |
| **Auth** | `POST` | `/api/v1/auth/login` | Public | Authenticate user |
| **Auth** | `POST` | `/api/v1/auth/refresh` | Cookie | Rotate refresh token & issue new access JWT |
| **Auth** | `POST` | `/api/v1/auth/logout` | Cookie | Revoke active refresh token JTI in Redis |
| **Auth** | `GET` / `PATCH` | `/api/v1/auth/me` | JWT | Read / update profile & German tax defaults |
| **Auth** | `POST` / `DELETE` | `/api/v1/auth/telegram-link-code` · `/telegram-link` | JWT | Generate 10-min `/link <CODE>` / unlink Telegram |
| **Receipts** | `GET` / `POST` | `/api/v1/receipts` | JWT | Paginated list (search/filter) & manual create |
| **Receipts** | `POST` | `/api/v1/receipts/upload` | JWT or `X-API-Key` | Streaming upload (magic-byte check, 10 MB cap) |
| **Receipts** | `GET` / `PATCH` / `DELETE` | `/api/v1/receipts/{id}` | JWT | View, edit metadata, or delete receipt |
| **Items** | `POST` / `PATCH` / `DELETE` | `/api/v1/receipts/{id}/items[/{item_id}]` | JWT | Inline category/VAT/deductibility edit with total recalc |
| **Analytics** | `GET` | `/api/v1/analytics/summary?year=2026` | JWT | KPIs, monthly trend, refundable split, subcategory drill-down |
| **Tax** | `GET` | `/api/v1/tax/summary?year=2026` | JWT | Tax report using saved profile |
| **Tax** | `POST` | `/api/v1/tax/simulate` | JWT | Interactive Employee vs. Freelancer what-if simulation |
| **Exports** | `POST` / `GET` | `/api/v1/exports/` · `/status/{task_id}` | JWT or `X-API-Key` | Async `.xlsx` generation with `Tax Summary` sheet |
| **Telegram** | `POST` | `/api/v1/telegram/webhook` | Secret Header | `/start`, `/help`, `/export`, `/link <CODE>`, media |
| **System** | `GET` | `/` · `/health` | Public | Version & Postgres/Redis readiness probe (`200`/`503`) |

---

## Testing & Quality Assurance (TDD, ≥90% Coverage Gate)

Backend CI enforces `ruff` linting and a strict **≥ 90% coverage gate** (with async greenlet concurrency tracking via `pytest.ini`):

```bash
# Backend lint & test suite (≥90% coverage gate)
ruff check app/ tests/
ENVIRONMENT=testing pytest -m "not integration" --cov=app --cov-report=term-missing --cov-fail-under=90

# Frontend typecheck, Vitest coverage, and production build
cd frontend
npm run typecheck
npm run test:coverage
npm run build
```

---

## Deployment Checklist (Required From Your Side)

1. **Secrets in `.env`**: Set a strong `JWT_SECRET_KEY` (`openssl rand -hex 32`), confirm `API_KEY`, `GOOGLE_API_KEY`, `TELEGRAM_BOT_TOKEN`, and `TELEGRAM_WEBHOOK_SECRET`, and restrict `CORS_ORIGINS` to your production domain.
2. **Database Backup**: Before upgrading an existing `v1.0.0` production database, run `pg_dump` (migration converts `Float` → `Numeric(12, 2)` and backfills grocery subcategories).
3. **GitHub Branch Protection**: Push `dev` and `staging` branches and require CI checks (`Lint Backend`, `Backend Tests & Coverage (>=90%)`, `Frontend Typecheck, Tests & Build`) on `staging` and `main`.
4. **Telegram `@BotFather`**: Optionally run `/setcommands` to add `link - Link your Telegram account to the Quittung web cabinet`.
5. **Release & TLS**: Place port `3000` (Nginx SPA + `/api` proxy) behind Caddy/Nginx/Traefik with HTTPS, run `docker compose up -d --build`, and tag `v2.0.0`.

---

## License

Distributed under the MIT License. See [`LICENSE`](LICENSE) for details.