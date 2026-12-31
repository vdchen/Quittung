# Changelog

All notable changes to **Quittung** are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [2.0.1] - 2026-12-29

### Security & Operations
- **Fail-Closed Production Secret Validation**: Reject application startup when `ENVIRONMENT=production` if `JWT_SECRET_KEY` is shorter than 32 characters or uses a placeholder, or if `API_KEY` / `TELEGRAM_WEBHOOK_SECRET` uses placeholder values.
- **Auth Endpoint Rate Limiting**: Added Redis sliding-window rate limits on `/api/v1/auth/register` (`10/min`), `/api/v1/auth/login` (`10/min`), and `/api/v1/auth/refresh` (`20/min`) to mitigate credential brute-force attacks.
- **Frontend Container & Nginx Hardening**: Added `server_tokens off;`, security response headers (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`), native container `HEALTHCHECK`, and isolated `.dockerignore` build contexts.

## [2.0.0] - 2026-12-27

### Added
- **Software Versioning & Release Discipline**: Added `app/__version__.py` (`2.0.0`), exposed version in `/`, `/health`, and OpenAPI metadata, established `main` / `staging` / `dev` branching workflow, and raised CI backend coverage threshold to **≥ 90%**.
- **Full German *Beleg* AI Extraction & 2-Level Categories**: Expanded `ReceiptExtractionSchema`, ORM models, and Gemini 2.5 Flash prompts to extract `vat_breakdown` (`7%`, `19%`, `0%` net/tax/gross), `total_net`, `total_tax`, `tip_amount`, `payment_method`, `receipt_number`, `merchant_vat_id`, `merchant_address`, `document_type`, 2-level categories (`Groceries` + subcategories, `Restaurants`, `Office Supplies`, `Work Equipment`, `Software`, `Travel`, `Telecom`, `Education`, `Medical`, `Handwerker`, `Other`), and per-item `vat_rate`, `is_tax_deductible`, and `deduction_type`.
- **Multi-User JWT Auth & Seamless Telegram `/link`**: Added `User` and `TelegramLinkCode` tables, Email/Password self-registration, JWT access tokens with `httpOnly` refresh cookies + Redis revocation, and `/link <CODE>` Telegram bot command merging historical `telegram_id` receipts into web accounts while maintaining `X-API-Key` backward compatibility.
- **Receipts CRUD & Inline Editing API**: Added paginated/filtered receipt listing, detail view, receipt metadata updates, inline line-item category/VAT/deductibility editing with automatic total recalculation, and deletion with strict multi-tenant isolation.
- **German Tax Engine (§ 32a EStG + *MwSt*) & Analytics API**: Implemented exact `Decimal`-based Paid *MwSt* aggregation (`7%`/`19%`/`0%`), § 32a EStG progressive tax estimator for Employees (€1,230 *Werbungskosten-Pauschbetrag*, 70% *Bewirtung*, €800 net GWG hint, 20% non-cash *Handwerker* § 35a credit) and Freelancers (*Betriebsausgaben* + *Vorsteuer* recovery), plus Dashboard Analytics endpoints.
- **Upgraded Multi-Sheet Excel Export**: Added 2-level categories, VAT rates, deductibility columns, and a dedicated `Tax Summary` worksheet accessible from both the Web Personal Cabinet and Telegram `/export`.
- **React Web Personal Cabinet**: Added 4-page SPA (`frontend/` — React + TypeScript + Vite + Tailwind + Recharts) covering Dashboard, Receipts (drag-and-drop upload, filters, inline editor, *Belegvorhaltepflicht* reminder), Tax Calculator, and Settings, served via Nginx container in `docker-compose.yml`.

### Changed
- **Monetary Precision**: Migrated `Receipt.total_amount` and `LineItem.price` from IEEE-754 `Float` to exact `Numeric(12, 2)` (`Decimal`) via Alembic migration, backfilling legacy supermarket categories under `category='Groceries'`.
- **24-Hour Upload Cleanup Hygiene**: Updated `cleanup_uploads_task` to clear `Receipt.file_path = NULL` in PostgreSQL when temporary uploaded files expire after 24 hours.

## [1.0.0] - 2026-05-05

### Added
- Asynchronous receipt ingestion via Telegram Bot webhook (Aiogram 3) and `X-API-Key` REST API with magic-byte validation and 64 KB chunked streaming.
- Background multimodal receipt parsing with Celery, Redis, and Google Gemini 2.5 Flash.
- PostgreSQL 16 async persistence (`SQLAlchemy 2.0` + `asyncpg`) with race-safe `uq_receipt_duplicate` idempotency constraint.
- Multi-sheet Pandas/OpenPyXL expense report generation and hourly 24h upload cleanup via Celery Beat.
