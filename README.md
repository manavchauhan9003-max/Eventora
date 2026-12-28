# Eventora

Eventora is a full-stack event booking and management platform for customers, event organizers, and platform administrators. It provides event discovery, approval-gated event publishing, concurrency-safe ticket reservations, Razorpay payment and refund processing, HMAC-signed QR ticket issuance and gate check-in, role-scoped analytics, optional Google OpenID Connect authentication, and an email notification outbox delivered through SMTP or the Brevo HTTPS API.

**Version:** 1.0.0

## Table of Contents

- [Project Overview](#project-overview)
- [Key Features](#key-features)
- [User Roles and Permissions](#user-roles-and-permissions)
- [Technology Stack](#technology-stack)
- [System Architecture](#system-architecture)
- [Project Folder Structure](#project-folder-structure)
- [Core Application Workflows](#core-application-workflows)
- [Authentication and Security](#authentication-and-security)
- [Database Design Overview](#database-design-overview)
- [API Documentation](#api-documentation)
- [Local Development Setup](#local-development-setup)
- [Environment Variables Configuration](#environment-variables-configuration)
- [Database Migrations](#database-migrations)
- [Running the Backend](#running-the-backend)
- [Running the Frontend](#running-the-frontend)
- [Running Tests](#running-tests)
- [Production Deployment Architecture](#production-deployment-architecture)
- [Deployment Configuration](#deployment-configuration)
- [Current Project Status — Version 1.0.0](#current-project-status--version-100)
- [Future Improvements](#future-improvements)
- [Author](#author)

---

## Project Overview

Eventora separates event operations across three distinct user roles:

- **Customers** discover published upcoming events, reserve tickets with inventory holds, complete free confirmations or Razorpay Checkout payments, cancel eligible bookings with automated refund queuing, and preview or download PDF tickets with embedded QR codes.
- **Organizers** draft and manage events, upload or link banner images, submit events for administrator approval, manage ticket types and inventory counters, reschedule or cancel events, monitor bookings and revenue analytics, and check in attendees at the venue gate.
- **Administrators** moderate event submissions (approve or reject with a required reason), manage categories and user role assignments, inspect platform-wide analytics, monitor ticket and refund queues, check in attendees for any event, and inspect live system health.

PostgreSQL is the system of record for inventory, bookings, payments, refunds, tickets, scan logs, and outbound notifications. Redis is an optional helper used for shared sliding-window rate limiting, booking idempotency keys, Celery task brokering, and worker heartbeats.

---

## Key Features

### Public and Customer
- Public event catalog with keyword search (`q`), category filtering, case-insensitive city filtering, timezone-aware date range filtering (`date_from`, `date_to`), sorting (`start_datetime`, `created_at`), and pagination.
- Event detail view with active ticket types, pricing (in INR, stored as integer paise), sale windows, and live availability.
- Concurrency-safe ticket reservations with configurable hold windows (`BOOKING_HOLD_MINUTES`), per-booking item/quantity limits, and optional `Idempotency-Key` header support (`Idempotent-Replay: true`).
- Free booking confirmation endpoint (`POST /api/v1/bookings/{booking_id}/confirm-free`) for zero-total bookings.
- Razorpay Checkout payment order creation (lazy-loaded SDK on the frontend) and server-side signature plus provider capture verification.
- Customer booking cancellation before event start, releasing reserved inventory or queuing a full refund for captured payments.
- Individual ticket QR PNG rendering, single-ticket A4 PDF download, and combined booking PDF download with inline browser preview.

### Organizer
- Draft-to-publish event lifecycle management: create, edit (draft/rejected only), delete (draft/rejected only), submit for approval, reschedule published events (notifying ticket holders), and cancel events (triggering booking cancellations and refund queuing).
- Event banner management via external HTTPS URL or local image upload (JPEG, PNG, or WebP up to 5 MB; validated, EXIF-oriented, resized to max 1920 px, metadata stripped, and stored as WebP).
- Ticket type creation and updates (`price_paise`, inventory totals, sale windows, active toggle), with price changes affecting future bookings only.
- Read-only issued ticket listing, check-in statistics, and append-only scan logs for owned events.
- Analytics dashboard covering overview metrics, revenue reports, booking reports, event performance, ticket sales, and check-in rates.

### Check-In Staff (Organizers and Administrators)
- Shared gate check-in scanner supporting live camera scanning (`html5-qrcode`) and manual QR token entry.
- Optional event pinning to detect `event_mismatch` scans immediately.
- Read-only validation mode (`POST /api/v1/tickets/validate`) and atomic single-use check-in mode (`POST /api/v1/tickets/check-in`).
- Color-coded scan outcomes (`checked_in`, `valid`, `already_checked_in`, `cancelled`, `expired`, `event_mismatch`, `unauthorized`, `invalid`) with append-only audit logging.

### Administrator
- Pending event approval queue and full event moderation listing (`approve` / `reject` with mandatory rejection reason).
- Category creation and renaming with case-insensitive uniqueness.
- User directory with search, role filtering, and role updates (`customer`, `organizer`, `admin`).
- Platform-wide analytics for overview, users, events, revenue, and bookings.
- Refund queue monitoring (filterable by `status`, e.g., `failed`).
- System-wide ticket totals and scan outcome statistics.
- Live operational status panel reporting database reachability, Redis status, Celery worker heartbeat freshness, and email outbox counts (`pending`, `overdue`, `failed`, oldest pending age).

### Background Jobs and Notifications (Optional Runtime)
- Transactional email outbox (`notification_outbox`): rows are inserted inside the same PostgreSQL transaction as business events and dispatched asynchronously via SMTP or the Brevo API (Jinja2 HTML and plain-text templates).
- Supported email types: `welcome`, `booking_confirmed`, `payment_failed`, `booking_cancelled`, `refund_update`, `event_reminder`, `event_rescheduled`, `event_submitted`, `event_approved`, `event_rejected`, `event_cancelled`, `organizer_new_booking`, and `admin_alert`.
- Celery Beat periodic tasks for worker heartbeat, email outbox dispatch, booking hold expiration, event reminders, pending refund processing, completing ended events, and purging expired OAuth flows, refresh sessions, and old outbox rows.

---

## User Roles and Permissions

Role checks are enforced server-side against the user's current database role in `app/dependencies/auth.py` and router-level dependencies. The React frontend mirrors these guards in `frontend/src/app/router.tsx`.

| Capability | Anonymous | Customer | Organizer | Administrator |
|---|---|---|---|---|
| Browse published upcoming events & categories | Yes | Yes | Yes | Yes |
| Register / login (email+password or Google OIDC) | Yes | Yes | Yes | Yes |
| View own profile & link Google account | No | Yes | Yes | Yes |
| Create bookings, confirm free, pay, cancel own bookings | No | Yes | No | No |
| View & download own tickets / QR codes / PDFs | No | Yes | No | No |
| Create, edit, delete, submit, reschedule own events | No | No | Yes | Reschedule/cancel any |
| Manage ticket types & view tickets/scans for own events | No | No | Yes | No |
| View organizer analytics (own events) | No | No | Yes | No |
| Validate / check in QR tickets | No | No | Own events | Any event |
| Approve / reject events & view all events | No | No | No | Yes |
| Create / rename categories | No | No | No | Yes |
| List users & update user roles | No | No | No | Yes |
| View platform analytics, refunds, ticket stats, system status | No | No | No | Yes |

Self-registration (both password and Google OIDC) always assigns the `customer` role. Organizers and administrators are promoted by an existing admin or bootstrapped via `scripts/create_admin.py`.

---

## Technology Stack

Versions reflect the project's `requirements.txt` and `frontend/package.json`.

### Frontend
| Technology | Version | Purpose |
|---|---|---|
| React | `^19.0.0` | UI library |
| TypeScript | `~5.7.3` | Static typing |
| Vite | `^6.2.0` | Dev server, proxy, and production build |
| Tailwind CSS (`@tailwindcss/vite`) | `^4.0.9` | Utility-first styling |
| React Router DOM | `^7.2.0` | Client-side routing and route guards |
| TanStack React Query | `^5.66.0` | Server-state caching and mutations |
| Axios | `^1.8.0` | HTTP client with single-flight token refresh |
| React Hook Form + Zod | `^7.54.2` / `^3.24.2` | Form state and schema validation |
| Recharts | `^2.15.1` | Organizer and admin analytics charts |
| `html5-qrcode` | `^2.3.8` | Camera-based QR scanning for gate check-in |
| Lucide React | `^0.475.0` | Icon library |
| Sonner | `^2.0.1` | Toast notifications |

### Backend
| Technology | Version | Purpose |
|---|---|---|
| Python | 3.12+ | Runtime language |
| FastAPI | `0.165.1` | REST API framework |
| Uvicorn | `0.55.0` | ASGI server |
| Pydantic / pydantic-settings | `2.14.4` / `2.16.4` | Request/response validation and settings |
| SQLAlchemy | `2.1.9` | Synchronous ORM and query builder |
| `psycopg` (`psycopg-binary`) | `3.3.9` | PostgreSQL v3 database driver |
| Celery | `5.7.0` | Periodic/async task worker and Beat scheduler |
| `redis` | `8.2.0` | Redis client (rate limits, idempotency, Celery broker) |
| `razorpay` | `2.0.1` | Payment orders, payment lookup, and refunds |
| `qrcode` | `8.3.1` | QR PNG image generation |
| ReportLab | `5.1.3` | A4 PDF ticket generation |
| Pillow | `13.0.0` | Banner image validation, resize, and WebP encoding |
| Jinja2 | `3.1.6` | HTML and plain-text email templating |
| HTTPX | `0.29.0` | Google OIDC HTTP client and API test client |
| `python-multipart` | `0.0.34` | OAuth2 password form and file upload parsing |
| `email-validator` | `2.4.0` | Email format validation |

### Database
- **PostgreSQL** with explicit `CHECK` constraints, partial unique indexes, composite indexes, and row-level locking (`SELECT ... FOR UPDATE` / `KEY SHARE`).
- **Alembic** (`1.20.1`) for schema migrations.

### Authentication and Cryptography
- `PyJWT` (`2.15.1`): HS256 JWT access tokens and RS256 Google ID token verification via JWKS.
- `pwdlib` (`0.4.2`) + `argon2-cffi` (`25.1.0`): Argon2id password hashing.
- `cryptography` (`51.0.1`): RSA/cryptographic support for JWT verification.
- Python standard library `hmac` / `hashlib` / `secrets`: HMAC-SHA256 QR tokens, SHA-256 token/state/refresh hashing, and constant-time comparisons.

### Infrastructure and Deployment
- **Frontend hosting:** Vercel (`frontend/vercel.json` SPA rewrite configuration)
- **Backend hosting:** Render (FastAPI ASGI service)
- **Managed PostgreSQL:** Supabase
- **Managed Redis:** Upstash (with TLS support via `REDIS_SSL=true`)
- **External services (optional):** Razorpay (payments and webhooks), Google OpenID Connect (authentication), Brevo or any SMTP server (transactional emails)

### Testing
- **Backend:** `pytest` (`9.2.0`), HTTPX `TestClient`, `zxing-cpp` (`3.2.2`) for decoding generated QR codes, `pypdf` (`7.4.2`) for verifying generated ticket PDFs.
- **Frontend:** Node.js built-in test runner (`node:test` and `node:assert/strict`) for utility and CSP/redirect test suites under `frontend/tests/`.

---

## System Architecture

Eventora follows a layered backend architecture (`routers` → `services` → `repositories` → `models`) paired with a single-page React frontend.

```mermaid
flowchart LR
    User["Browser / Mobile Device"] --> Frontend["React SPA (Vercel)"]
    Frontend -->|"HTTPS JSON / PDF / PNG (Bearer JWT)"| API["FastAPI Backend (Render)"]
    Frontend -.->|"Checkout SDK (lazy-loaded)"| Razorpay["Razorpay API & Checkout"]
    User -.->|"OAuth2 Redirect (Top-level)"| Google["Google OIDC"]
    Google -.->|"Authorization Code Callback"| API

    API -->|"SQLAlchemy + psycopg"| DB[("PostgreSQL (Supabase)")]
    API -->|"TLS Optional (Rate limits, Idempotency, Heartbeat)"| Redis[("Redis (Upstash)")]
    API -.->|"Orders, Fetch, Refunds"| Razorpay
    Razorpay -.->|"Signed Webhooks"| API
    API -->|"Local Disk (WebP)"| Banners["uploads/event_banners/"]

    Beat["Celery Beat (Optional)"] -.->|"Schedule"| Redis
    Worker["Celery Worker (Optional)"] -.->|"Consume Jobs"| Redis
    Worker -.-> DB
    Worker -.->|"SMTP or Brevo API (Optional)"| SMTP["Email Provider"]
    API -.->|"Email loop (EMAIL_DISPATCH_IN_API)"| SMTP
    Worker -.-> Razorpay
```

Notes:
- PostgreSQL remains the source of truth for booking inventory, payments, refunds, tickets, scan logs, and notifications even when Redis is disabled or temporarily unavailable.
- When Redis is unreachable, rate limiting opens a 30-second circuit breaker and falls back to bounded in-memory sliding-window counters per process; booking idempotency gracefully degrades without failing bookings.
- `frontend/` communicates with `/api/v1` via Vite's dev proxy in local development and via `VITE_API_BASE_URL` in production builds.

---

## Project Folder Structure

```text
Eventora/
├── app/
│   ├── main.py                  # FastAPI app initialization, middleware, router mounting
│   ├── core/                    # Config, security, CORS, headers, rate limiting, Redis, logging
│   ├── database/                # Declarative Base, engine, connection pool, DbSession dependency
│   ├── dependencies/            # Auth/RBAC, analytics filter, and rate-limit dependencies
│   ├── models/                  # SQLAlchemy ORM models (15 tables)
│   ├── repositories/            # Database query and locking layer
│   ├── routers/                 # FastAPI route handlers (system + /api/v1/* modules)
│   ├── schemas/                 # Pydantic request/response schemas
│   ├── services/                # Business rules, status machines, payments, QR/PDF, OIDC, email
│   ├── tasks/                   # Celery app, beat schedule, and periodic task definitions
│   ├── templates/email/         # Jinja2 HTML and plain-text email layouts
│   └── utils/                   # Banner storage, email normalization, HTTP headers, refs, slugs
├── frontend/
│   ├── index.html
│   ├── package.json
│   ├── tsconfig.json
│   ├── vercel.json              # SPA catch-all rewrite for Vercel
│   ├── vite.config.ts           # Proxy rules and build-time CSP meta plugin
│   ├── public/                  # Favicon and Eventora brand SVG assets
│   ├── src/
│   │   ├── api/                 # Axios client and domain API modules
│   │   ├── app/                 # Router configuration and ProtectedRoute
│   │   ├── components/          # Layout shells, shared modals/cards, UI primitives
│   │   ├── features/auth/       # AuthContext and session lifecycle
│   │   ├── lib/                 # CSP builder, Razorpay loader, redirect validator, formatters
│   │   ├── pages/               # Public, customer, organizer, check-in, and admin pages
│   │   └── types/               # TypeScript API types
│   └── tests/                   # Node test suites (CSP/Razorpay loader and redirect validation)
├── migrations/
│   ├── env.py                   # Alembic environment wired to Settings.database_url
│   └── versions/                # 14 versioned schema migrations
├── scripts/                     # Admin bootstrap, inventory checks, refund/expiry helpers, test tools
├── tests/                       # 67 pytest modules covering API, concurrency, security, and tasks
├── uploads/event_banners/       # Local storage for uploaded WebP event banners
├── alembic.ini
├── pytest.ini
├── requirements.txt
└── .env.example
```

---

## Core Application Workflows

### 1. Event Lifecycle

Transitions are enforced by `app/services/event_status.py` (any unlisted transition is rejected):

```mermaid
stateDiagram-v2
    [*] --> draft
    draft --> pending_approval : Organizer submits
    rejected --> pending_approval : Organizer edits & resubmits
    pending_approval --> published : Admin approves
    pending_approval --> rejected : Admin rejects (reason required)
    draft --> cancelled : Owner or Admin
    pending_approval --> cancelled : Owner or Admin
    rejected --> cancelled : Owner or Admin
    published --> cancelled : Owner or Admin (queues refunds)
    published --> completed : System (Celery cleanup task)
```

- Only `draft` and `rejected` events can be edited or hard-deleted.
- Only `published` events that have not started can be rescheduled; ticket holders are notified via the outbox.
- Ticket types can only be added to `published` events that have not ended.

### 2. Booking, Payment, Ticket Issuance, and Refund Flow

1. **Reserve:** Customer submits `POST /api/v1/bookings` (optionally with `Idempotency-Key`). The backend locks the event row (`KEY SHARE`) and requested `ticket_types` rows (`FOR UPDATE` in ascending ID order), validates sale windows and stock, increments `quantity_reserved`, writes `bookings` (`pending`) and `booking_items` with price snapshots, and sets `expires_at` (`BOOKING_HOLD_MINUTES`).
2. **Confirm (Free):** If `total_paise == 0`, the customer calls `POST /api/v1/bookings/{booking_id}/confirm-free`.
3. **Pay (Paid):** Customer calls `POST /api/v1/bookings/{booking_id}/payments` to create (or reuse) a Razorpay order. The frontend lazily loads `https://checkout.razorpay.com/v1/checkout.js` and opens Checkout. After payment, `POST /api/v1/payments/verify` verifies the HMAC signature and fetches Razorpay's authoritative payment record before settling. Authorized-but-uncaptured payments return `202 Accepted` and settle automatically via webhooks.
4. **Webhook Settlement:** `POST /api/v1/webhooks/razorpay` verifies the raw-body `x-razorpay-signature`, deduplicates on `x-razorpay-event-id` via `payment_webhook_events`, and handles `payment.captured`, `order.paid`, `payment.failed`, `refund.processed`, and `refund.failed`.
5. **Issue Tickets:** On confirmation, one `tickets` row is created per admitted seat (`booking_item_id`, `sequence_no` unique), storing only the SHA-256 hash of the QR token. Outbox emails are inserted in the same transaction.
6. **Cancel / Expire / Refund:**
   - Pending holds past `expires_at` are released by `cleanup.expire_holds` (or `scripts/expire_bookings.py`).
   - Cancelling a confirmed booking before event start (or cancelling the event itself) marks tickets `cancelled`, decrements `quantity_sold`, and inserts a `refunds` row (`pending`) atomically. If a late payment arrives after expiry/cancellation, settlement records a refund instead of confirming.
   - Refunds are processed by FastAPI background tasks, the periodic `cleanup.process_refunds` task, or `scripts/process_refunds.py`.

### 3. QR Token Generation and Atomic Gate Check-In

- **Token format:** `EVT1.` + base64url(HMAC-SHA256(`QR_SIGNING_KEY`, `"eventora-ticket-qr-v1:" + ticket_code`)) (48 characters total, 256-bit HMAC digest).
- Only the 64-character SHA-256 hex digest is stored in `tickets.qr_token_hash`; raw QR tokens are never returned in JSON API responses and are embedded only in QR PNGs and PDFs.
- `POST /api/v1/tickets/validate` performs a read-only check without locking or logging.
- `POST /api/v1/tickets/check-in` validates token shape before querying, locks the ticket row (`SELECT ... FOR UPDATE`), checks staff authorization (before revealing ticket details), checks event pinning, eligibility, status, and expiration, updates status to `checked_in`, and writes an append-only `ticket_scan_logs` row in one transaction. A partial unique index (`result = 'checked_in'`) ensures at most one successful check-in per ticket even under concurrent scans.

### 4. Google OpenID Connect Flow

1. Frontend navigates top-level to `GET /api/v1/auth/google/start?intent=login` (or `register`), or an authenticated user calls `POST /api/v1/auth/google/link/start` to explicitly link a Google identity.
2. Backend stores hashed `state`, `nonce`, PKCE `code_verifier` (`S256`), and a hashed per-flow browser-binding token in `oauth_flows` (10-minute TTL), sets an `HttpOnly`, `SameSite=Lax` binding cookie scoped to `/api/v1/auth/google/callback` (`Secure` in production or HTTPS redirect URI), and redirects to Google.
3. On `GET /api/v1/auth/google/callback`, the backend validates `state` and the browser-binding cookie, exchanges the authorization code for an `id_token`, verifies RS256 signature against Google's cached JWKS (`iss`, `aud`, `exp`, `iat`, `sub`, `nonce`, `email_verified=true`), and discards Google's tokens.
4. Existing accounts are **never silently linked by email**; matching emails without a link return `account_exists_link_required`.
5. For login/register, the backend creates a 60-second, single-use opaque `exchange` code in `oauth_flows` and redirects to `GOOGLE_FRONTEND_CALLBACK_URL?code=...` so Eventora JWTs never appear in URL query strings. The frontend redeems it via `POST /api/v1/auth/google/exchange`.

---

## Authentication and Security

- **Password Security:** Argon2id hashing (`pwdlib` + `argon2-cffi`). Passwords must be 8–128 characters with at least one letter and one digit, checked against a locally maintained normalized common-password denylist (`app/core/common_passwords.txt`) loaded fail-fast on API startup.
- **Token Lifecycle:**
  - Short-lived JWT access tokens (`HS256`, default 15 min) with `sub`, `role`, `type="access"`, `iss`, `iat`, `exp`. Stored **in memory only** on the frontend.
  - Opaque 384-bit refresh tokens (default 7 days) stored as SHA-256 hashes in `refresh_sessions`, grouped by `family_id` for rotation and reuse detection. Stored in `sessionStorage` on the frontend and refreshed via a single-flight lock in `frontend/src/api/client.ts`.
  - Logout revokes the refresh session and always returns `204`.
- **Rate Limiting:** Redis-backed atomic Lua sliding-window counters across login (per IP and per IP+email-hash), registration, token refresh/logout, OAuth endpoints, booking creation, payment creation, ticket scans, and invalid webhook signatures. Falls back to bounded in-memory LRU counters if Redis is unavailable (30-second circuit breaker).
- **Proxy & Host Hardening:**
  - `TrustedHostMiddleware` enforces `ALLOWED_HOSTS` (required in production; wildcards forbidden).
  - `TRUSTED_PROXY_IPS` supports explicit IPs/CIDRs only (never `/0` or `*`) and walks `X-Forwarded-For` right-to-left. Configure proxy trust in one layer only (either Uvicorn `--no-proxy-headers` + `TRUSTED_PROXY_IPS`, or Uvicorn `--forwarded-allow-ips` with `TRUSTED_PROXY_IPS` empty).
- **CORS:** Explicit allowlist via `CORS_ORIGINS` (no `*`; HTTPS required in production). `allow_credentials=False` because authentication uses Bearer headers, not cookies.
- **HTTP Security Headers:** `SecurityHeadersMiddleware` sets `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Strict-Transport-Security: max-age=31536000` (production), `Content-Security-Policy: default-src 'none'; frame-ancestors 'none'` on JSON API responses, and `Cache-Control: no-store` on authenticated `/api/*` responses. QR PNG and ticket PDF endpoints return `Cache-Control: private, no-store`.
- **Frontend Security:** Production builds inject a strict `<meta http-equiv="Content-Security-Policy">` tag (`no unsafe-eval`, no `unsafe-inline` in `script-src`, no wildcards). Lazy-loads Razorpay's script only when paying. Validates all post-login redirect paths centrally (`frontend/src/lib/redirect.ts`).
- **Observability & Safe Errors:** `RequestContextMiddleware` attaches `X-Request-ID`, logs normalized paths without query strings or record IDs, and returns generic 500 payloads with `request_id`. Custom `RequestValidationError` handler strips `input` and `ctx` so submitted secrets are never echoed. Pydantic settings set `hide_input_in_errors=True`.
- **Interactive Docs Disabled in Production:** `/docs`, `/redoc`, and `/openapi.json` are set to `None` when `ENVIRONMENT=production`.

---

## Database Design Overview

Eventora defines 15 PostgreSQL tables across `app/models/`:

```mermaid
erDiagram
    users ||--o{ refresh_sessions : has
    users ||--o{ oauth_accounts : links
    users ||--o{ oauth_flows : initiates
    users ||--o{ events : organizes
    users ||--o{ bookings : places
    users ||--o{ payments : pays
    users ||--o{ tickets : owns
    users ||--o{ notification_outbox : receives
    users ||--o{ ticket_scan_logs : scans

    categories ||--o{ events : classifies
    events ||--o{ ticket_types : offers
    events ||--o{ bookings : receives
    events ||--o{ tickets : admits
    events ||--o{ ticket_scan_logs : logs

    bookings ||--|{ booking_items : contains
    ticket_types ||--o{ booking_items : referenced_by
    bookings ||--o{ payments : billed_via
    payments ||--o{ refunds : refunded_via

    booking_items ||--o{ tickets : issues
    tickets ||--o{ ticket_scan_logs : audited_by
```

| Table | Purpose | Key Constraints / Indexes |
|---|---|---|
| `users` | Accounts and roles (`customer`, `organizer`, `admin`) | Unique `email`, lowercase check, nullable `hashed_password` (for OAuth-only users) |
| `oauth_accounts` | Links Eventora users to Google OIDC `sub` | Unique `(provider, provider_subject)` and `(user_id, provider)`; never stores provider tokens |
| `oauth_flows` | Short-lived OIDC state, PKCE, binding, exchange codes | Unique `token_hash` (SHA-256), indexed `expires_at`, purpose check (`login`, `register`, `link`, `exchange`) |
| `refresh_sessions` | Rotating refresh token sessions | Unique `token_hash`, indexed `family_id` and `user_id` |
| `categories` | Event categories | Unique `slug`, case-insensitive unique index `uq_categories_name_lower` |
| `events` | Events with lifecycle status & IANA timezone | `end_datetime > start_datetime`, rejection reason check, `published_at` check, composite `(status, start_datetime)` and lower(`city`) indexes |
| `ticket_types` | Ticket tiers and inventory counters (`price_paise`) | `quantity_reserved + quantity_sold <= quantity_total`, non-negative checks, case-insensitive unique `(event_id, lower(name))` |
| `bookings` | Ticket reservations (`pending`, `confirmed`, `cancelled`, `expired`) | Unique `reference`, status timestamp checks, `(customer_id, created_at)` and `(status, expires_at)` indexes |
| `booking_items` | Line items with price snapshots | Unique `(booking_id, ticket_type_id)`, `line_total_paise = unit_price_paise * quantity` |
| `payments` | Razorpay payment attempts (`INR`, `amount_paise`) | Partial unique `uq_payments_booking_live` (at most one `initiated`/`created` per booking), unique provider order/payment IDs |
| `refunds` | Full refund records (`pending`, `processed`, `failed`) | Partial unique `uq_refunds_payment_active` (`status <> 'failed'`), queue index `(status, created_at)` |
| `payment_webhook_events` | Razorpay webhook deduplication and audit | Unique `provider_event_id`; stores minimal extract only, never raw payload |
| `tickets` | Issued admissions (one per seat) | Unique `ticket_code`, unique `qr_token_hash` (64-char SHA-256), unique `(booking_item_id, sequence_no)` |
| `ticket_scan_logs` | Append-only check-in audit log | Partial unique `uq_ticket_scan_logs_ticket_checked_in` (`result = 'checked_in'`) |
| `notification_outbox` | Transactional email queue (`JSONB` display context) | Unique `dedupe_key`, partial index `ix_notification_outbox_due` (`status = 'pending'`) |

---

## API Documentation

All business endpoints are mounted under `/api/v1`. System probe endpoints are mounted at the root.

When `ENVIRONMENT` is **not** `production`, interactive OpenAPI documentation is served locally at:
- Swagger UI: `http://localhost:8000/docs`
- ReDoc: `http://localhost:8000/redoc`
- OpenAPI JSON: `http://localhost:8000/openapi.json`

All three are disabled (`None`) when `ENVIRONMENT=production`.

### System (Root)
| Method | Path | Auth | Description |
|---|---|---|---|
| `GET` | `/` | Public | API metadata and docs URL |
| `GET` | `/health` | Public | Liveness probe |
| `GET` | `/health/ready` | Public | Readiness probe (`SELECT 1` on PostgreSQL) |

### Authentication (`/api/v1/auth`)
| Method | Path | Auth | Description |
|---|---|---|---|
| `POST` | `/api/v1/auth/register` | Public | Register a `customer` account |
| `POST` | `/api/v1/auth/login` | Public | OAuth2 form login (`username` = email, `password`) |
| `POST` | `/api/v1/auth/refresh` | Public | Rotate refresh token and issue new token pair |
| `POST` | `/api/v1/auth/logout` | Public | Revoke refresh session (always `204`) |
| `GET` | `/api/v1/auth/me` | Authenticated | Get current user profile |
| `GET` | `/api/v1/auth/google/start` | Public | Start Google OIDC login or register (`intent`) |
| `GET` | `/api/v1/auth/google/callback` | Public | Google OIDC callback redirect handler |
| `POST` | `/api/v1/auth/google/exchange` | Public | Redeem one-time code for Eventora tokens |
| `POST` | `/api/v1/auth/google/link/start` | Authenticated | Start explicit Google account linking |

### Categories & Events (`/api/v1/categories`, `/api/v1/events`)
| Method | Path | Auth | Description |
|---|---|---|---|
| `GET` | `/api/v1/categories` | Public | List event categories |
| `GET` | `/api/v1/events` | Public | List published upcoming events (search/filter/sort/paginate) |
| `GET` | `/api/v1/events/banners/{filename}` | Public | Serve uploaded WebP event banner |
| `GET` | `/api/v1/events/my-events` | Organizer | List caller's own events (any status) |
| `GET` | `/api/v1/events/{event_id}` | Optional Auth | Get event (non-published visible only to owner/admin) |
| `POST` | `/api/v1/events` | Organizer | Create a `draft` event |
| `PATCH` | `/api/v1/events/{event_id}` | Organizer | Update own `draft` or `rejected` event |
| `PATCH` | `/api/v1/events/{event_id}/banner` | Organizer | Set or clear event banner image URL |
| `POST` | `/api/v1/events/{event_id}/banner/upload` | Organizer | Upload JPEG/PNG/WebP banner (max 5 MB) |
| `DELETE` | `/api/v1/events/{event_id}` | Organizer | Delete own `draft` or `rejected` event |
| `POST` | `/api/v1/events/{event_id}/submit` | Organizer | Submit `draft`/`rejected` event for approval |
| `POST` | `/api/v1/events/{event_id}/cancel` | Organizer / Admin | Cancel event (queues refunds for confirmed bookings) |
| `POST` | `/api/v1/events/{event_id}/reschedule` | Organizer / Admin | Reschedule published upcoming event |

### Ticket Types
| Method | Path | Auth | Description |
|---|---|---|---|
| `GET` | `/api/v1/events/{event_id}/ticket-types` | Optional Auth | List active ticket types and availability |
| `GET` | `/api/v1/events/{event_id}/ticket-types/manage` | Organizer | List all ticket types and counters for own event |
| `POST` | `/api/v1/events/{event_id}/ticket-types` | Organizer | Add ticket type to own published event |
| `PATCH` | `/api/v1/ticket-types/{ticket_type_id}` | Organizer | Update own event's ticket type |

### Bookings, Payments & Webhooks
| Method | Path | Auth | Description |
|---|---|---|---|
| `POST` | `/api/v1/bookings` | Customer | Create booking hold (supports `Idempotency-Key`) |
| `GET` | `/api/v1/bookings` | Customer | List caller's bookings |
| `GET` | `/api/v1/bookings/{booking_id}` | Customer | Get booking detail |
| `GET` | `/api/v1/bookings/{booking_id}/tickets/download` | Customer | Download combined booking PDF |
| `POST` | `/api/v1/bookings/{booking_id}/cancel` | Customer | Cancel booking (queues refund if captured) |
| `POST` | `/api/v1/bookings/{booking_id}/confirm-free` | Customer | Confirm zero-total pending booking |
| `POST` | `/api/v1/bookings/{booking_id}/payments` | Customer | Create or replay Razorpay order (`201`/`200`) |
| `POST` | `/api/v1/payments/verify` | Customer | Verify Razorpay Checkout signature and capture (`200`/`202`) |
| `POST` | `/api/v1/webhooks/razorpay` | Signature-verified | Razorpay webhook receiver (max 128 KB body) |

### Tickets, Check-In & Organizer Reports
| Method | Path | Auth | Description |
|---|---|---|---|
| `GET` | `/api/v1/tickets/me` | Customer | List caller's issued tickets |
| `GET` | `/api/v1/tickets/{ticket_id}` | Customer | Get ticket detail |
| `GET` | `/api/v1/tickets/{ticket_id}/qr` | Customer | Get inline QR PNG (`private, no-store`) |
| `GET` | `/api/v1/tickets/{ticket_id}/download` | Customer | Download single ticket A4 PDF |
| `POST` | `/api/v1/tickets/validate` | Organizer / Admin | Read-only QR ticket validation |
| `POST` | `/api/v1/tickets/check-in` | Organizer / Admin | Atomic single-use QR check-in |
| `GET` | `/api/v1/events/{event_id}/tickets` | Organizer | List issued tickets for own event |
| `GET` | `/api/v1/events/{event_id}/check-in-stats` | Organizer | Get check-in counts for own event |
| `GET` | `/api/v1/events/{event_id}/check-ins` | Organizer | List append-only scan logs for own event |

### Organizer Analytics (`/api/v1/organizer/analytics`)
| Method | Path | Auth | Description |
|---|---|---|---|
| `GET` | `/api/v1/organizer/analytics/overview` | Organizer | Overview KPIs |
| `GET` | `/api/v1/organizer/analytics/revenue` | Organizer | Revenue breakdown |
| `GET` | `/api/v1/organizer/analytics/bookings` | Organizer | Booking metrics |
| `GET` | `/api/v1/organizer/analytics/events` | Organizer | Event performance (paginated) |
| `GET` | `/api/v1/organizer/analytics/ticket-sales` | Organizer | Ticket sales by type (paginated) |
| `GET` | `/api/v1/organizer/analytics/check-ins` | Organizer | Check-in rate report |

### Admin (`/api/v1/admin`)
| Method | Path | Auth | Description |
|---|---|---|---|
| `GET` | `/api/v1/admin/users` | Admin | Search and list users |
| `PATCH` | `/api/v1/admin/users/{user_id}/role` | Admin | Change a user's role |
| `POST` | `/api/v1/admin/categories` | Admin | Create category |
| `PATCH` | `/api/v1/admin/categories/{category_id}` | Admin | Rename category |
| `GET` | `/api/v1/admin/events` | Admin | List all events (filterable) |
| `GET` | `/api/v1/admin/events/pending` | Admin | List events awaiting approval |
| `POST` | `/api/v1/admin/events/{event_id}/approve` | Admin | Approve pending event |
| `POST` | `/api/v1/admin/events/{event_id}/reject` | Admin | Reject pending event with reason |
| `GET` | `/api/v1/admin/refunds` | Admin | List refunds (filterable by `status`) |
| `GET` | `/api/v1/admin/tickets/stats` | Admin | Platform ticket totals and scan outcomes |
| `GET` | `/api/v1/admin/system/status` | Admin | DB, Redis, Celery heartbeat, and email outbox status |
| `GET` | `/api/v1/admin/analytics/overview` | Admin | Platform overview metrics |
| `GET` | `/api/v1/admin/analytics/users` | Admin | User growth/role report |
| `GET` | `/api/v1/admin/analytics/events` | Admin | Platform event report |
| `GET` | `/api/v1/admin/analytics/revenue` | Admin | Platform revenue report |
| `GET` | `/api/v1/admin/analytics/bookings` | Admin | Platform booking report |

---

## Local Development Setup

All commands below target **Windows PowerShell**.

### Prerequisites
- Python 3.12 or newer
- Node.js (with npm) for the frontend
- PostgreSQL running on `localhost:5432`
- Git
- *(Optional)* Redis server running on `localhost:6379` (for shared rate limits, idempotency keys, Celery tasks, and test suite)
- *(Optional)* Local SMTP sink such as Mailpit (`localhost:1025`) if testing email delivery

### 1. Clone the Repository

```powershell
git clone https://github.com/manavchauhan9003-max/Eventora.git
cd Eventora
```

### 2. Create and Activate the Python Virtual Environment

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

If PowerShell blocks script execution, run once:

```powershell
Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned
```

### 3. Install Backend Dependencies

```powershell
python -m pip install --upgrade pip
pip install -r requirements.txt
```

### 4. Configure Environment Variables

```powershell
Copy-Item .env.example .env
```

Generate strong random values for `SECRET_KEY` and `QR_SIGNING_KEY` (each must be at least 32 characters and distinct in production):

```powershell
python -c "import secrets; print(secrets.token_urlsafe(64))"
```

Update `.env` with your local PostgreSQL credentials and generated keys. Set `REDIS_ENABLED=false` if you are not running Redis locally.

### 5. Create Local PostgreSQL Databases

Create both the development database (`eventora_db` or your `POSTGRES_DB` value) and the test database (`eventora_test_db` required by `tests/conftest.py`):

```powershell
psql -U postgres -c "CREATE DATABASE eventora_db;"
psql -U postgres -c "CREATE DATABASE eventora_test_db;"
```

### 6. Run Database Migrations

```powershell
alembic upgrade head
```

### 7. Bootstrap the First Admin User

```powershell
python -m scripts.create_admin --email admin@example.com --name "Admin User"
```

The password is prompted securely and never stored in shell history.

### 8. Install Frontend Dependencies

```powershell
cd frontend
npm install
cd ..
```

---

## Environment Variables Configuration

Backend configuration is validated at startup by `app/core/config.py` using `pydantic-settings` (reads `.env` from the repository root). Values below are placeholders only.

### Required Backend Variables

| Variable | Example / Default | Purpose |
|---|---|---|
| `POSTGRES_USER` | `postgres` | PostgreSQL username (no default) |
| `POSTGRES_PASSWORD` | `change_me` | PostgreSQL password (no default) |
| `POSTGRES_DB` | `eventora_db` | PostgreSQL database name (no default) |
| `SECRET_KEY` | `<64+ random chars>` | Signs HS256 JWT access tokens (min 32 chars) |
| `QR_SIGNING_KEY` | `<64+ random chars>` | HMAC key for ticket QR tokens (min 32 chars; must differ from `SECRET_KEY` in production) |

### Application, Database & Booking Settings (Optional with Defaults)

| Variable | Default | Purpose |
|---|---|---|
| `APP_NAME` | `Eventora API` | FastAPI application title |
| `ENVIRONMENT` | `development` | `development`, `testing`, or `production` |
| `DEBUG` | `false` (`.env.example`: `true`) | Must be `false` in production |
| `POSTGRES_HOST` | `localhost` | PostgreSQL hostname |
| `POSTGRES_PORT` | `5432` | PostgreSQL port |
| `DB_POOL_SIZE` | `5` | SQLAlchemy connection pool size per process |
| `DB_MAX_OVERFLOW` | `10` | Max extra connections under load |
| `DB_POOL_TIMEOUT` | `30` | Connection pool wait timeout (seconds) |
| `JWT_ALGORITHM` | `HS256` | JWT signing algorithm (only `HS256` allowed) |
| `JWT_ISSUER` | `eventora` | Expected `iss` claim in access tokens |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `15` | Access token lifetime (1–1440) |
| `REFRESH_TOKEN_EXPIRE_DAYS` | `7` | Refresh session lifetime (1–90) |
| `BOOKING_HOLD_MINUTES` | `15` | Pending reservation hold duration |
| `BOOKING_MAX_ITEMS` | `5` | Max distinct ticket types per booking |
| `BOOKING_MAX_QUANTITY_PER_ITEM` | `10` | Max seats per ticket type per booking |
| `LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING`, or `ERROR` |
| `LOG_FORMAT` | `auto` | `auto` (JSON in prod, text otherwise), `json`, or `text` |

### Redis & Celery (Optional)

| Variable | Default | Purpose |
|---|---|---|
| `REDIS_ENABLED` | `false` (`.env.example`: `true`) | Enables Redis client for rate limiting, idempotency, and heartbeat |
| `REDIS_SSL` | `false` | Enables TLS (`rediss://` with required cert verification; use `true` for Upstash) |
| `REDIS_HOST` | `localhost` | Redis hostname |
| `REDIS_PORT` | `6379` | Redis port |
| `REDIS_DB` | `0` | Redis DB index for app cache/limits (0–15) |
| `REDIS_PASSWORD` | unset | Redis password/token |
| `CELERY_REDIS_DB` | `1` | Redis DB index used as Celery broker (0–15) |
| `REMINDER_OFFSETS_HOURS` | `24` | Comma-separated whole hours (1–720) before event start to queue reminders |

### Razorpay Payments (Optional — endpoints return `503` if unset)

| Variable | Default | Purpose |
|---|---|---|
| `RAZORPAY_KEY_ID` | unset | Must start with `rzp_test_` outside prod and `rzp_live_` in prod |
| `RAZORPAY_KEY_SECRET` | unset | Must be set together with `RAZORPAY_KEY_ID` |
| `RAZORPAY_WEBHOOK_SECRET` | unset | Verifies `x-razorpay-signature`; required alongside keys in production |
| `RAZORPAY_TIMEOUT_SECONDS` | `10.0` | HTTP timeout for Razorpay API calls |
| `PAYMENT_WINDOW_MINUTES` | `15` | Payment window configuration |

### Google OpenID Connect (Optional — endpoints return `503` if unset)

All four Google variables must be set together to enable Google authentication (HTTPS required in production):

| Variable | Default | Purpose |
|---|---|---|
| `GOOGLE_CLIENT_ID` | unset | Google OAuth 2.0 client ID |
| `GOOGLE_CLIENT_SECRET` | unset | Google OAuth 2.0 client secret |
| `GOOGLE_REDIRECT_URI` | unset | Backend callback URL (e.g., `http://localhost:8000/api/v1/auth/google/callback`) |
| `GOOGLE_FRONTEND_CALLBACK_URL` | unset | Frontend callback URL (e.g., `http://localhost:5173/auth/google/callback`) |
| `GOOGLE_OAUTH_TIMEOUT_SECONDS` | `10.0` | HTTP timeout for token exchange and JWKS fetch |

### Email (Optional — disabled by default)

| Variable | Default | Purpose |
|---|---|---|
| `EMAIL_ENABLED` | `false` | Enables outbound email |
| `EMAIL_PROVIDER` | `smtp` | `smtp`, or `brevo_api` to send over HTTPS |
| `BREVO_API_KEY` | unset | Brevo API key (`xkeysib-...`); required for `brevo_api` |
| `EMAIL_DISPATCH_IN_API` | `false` | The API process sends queued emails every 15 seconds (no Celery needed) |
| `SMTP_HOST` | `localhost` | SMTP server host |
| `SMTP_PORT` | `1025` | SMTP server port |
| `SMTP_SECURITY` | `none` | `none`, `starttls`, or `ssl` (must be `starttls`/`ssl` in prod or remote auth) |
| `SMTP_USERNAME` | unset | SMTP username (must pair with `SMTP_PASSWORD`) |
| `SMTP_PASSWORD` | unset | SMTP password |
| `SMTP_TIMEOUT_SECONDS` | `10.0` | Send timeout (used by both providers) |
| `EMAIL_FROM_ADDRESS` | `no-reply@eventora.example.com` | Sender address (must be a verified sender in Brevo) |
| `EMAIL_FROM_NAME` | `Eventora` | Sender display name |

The `SMTP_HOST`, port, security and credential settings apply only when `EMAIL_PROVIDER=smtp`.

#### Brevo Setup

1. Create a Brevo account and add a sender under **Senders, Domains & Dedicated IPs**, then verify it. Authenticating your own domain is recommended for production.
2. Create an API key under **Settings → SMTP & API**.
3. Set in `.env` (never commit the key):

```dotenv
EMAIL_ENABLED=true
EMAIL_PROVIDER=brevo_api
BREVO_API_KEY=your-brevo-api-key
EMAIL_FROM_ADDRESS=your-verified-sender@yourdomain.com
EMAIL_FROM_NAME=Eventora
EMAIL_DISPATCH_IN_API=true
```

4. Send a test message: `python -m scripts.send_test_email you@yourdomain.com`

`Sent` means Brevo accepted the request. Confirm delivery under **Transactional → Logs**. If requests from your server return HTTP 401, check the key and Brevo's **Security → Authorised IPs** setting.

### Security, CORS, Proxy & Rate Limits

| Variable | Default | Purpose |
|---|---|---|
| `CORS_ORIGINS` | empty (disabled) | Comma-separated explicit `http(s)://` origins (no `*`; HTTPS required in prod) |
| `ALLOWED_HOSTS` | empty (any) | Comma-separated allowed Host headers (required in prod; no wildcards) |
| `TRUSTED_PROXY_IPS` | empty (trust none) | Explicit proxy IPs/CIDRs allowed to supply `X-Forwarded-For` |
| `RATE_LIMIT_ENABLED` | `true` | Toggle sliding-window rate limiting |
| `RATE_LIMIT_LOGIN` | `5/60` | Login attempts per IP + email hash (`requests/seconds`) |
| `RATE_LIMIT_LOGIN_IP` | `20/60` | Login attempts per IP |
| `RATE_LIMIT_REGISTER` | `5/3600` | Registration attempts per IP |
| `RATE_LIMIT_TOKEN` | `30/60` | Refresh/logout requests per IP |
| `RATE_LIMIT_OAUTH_START` | `20/60` | Google OAuth start per IP |
| `RATE_LIMIT_OAUTH_CALLBACK` | `20/60` | Google OAuth callback per IP |
| `RATE_LIMIT_OAUTH_EXCHANGE` | `20/60` | Google OAuth exchange per IP |
| `RATE_LIMIT_OAUTH_LINK` | `10/60` | Google account link start per user |
| `RATE_LIMIT_BOOKING` | `10/60` | Booking creation per user |
| `RATE_LIMIT_PAYMENT` | `10/60` | Payment order creation per user |
| `RATE_LIMIT_SCAN` | `120/60` | Validate/check-in scans per staff user |
| `RATE_LIMIT_WEBHOOK_INVALID` | `30/60` | Invalid-signature webhook attempts per client host |

### Frontend Environment Variables (`frontend/.env.example`)

| Variable | Default | Purpose |
|---|---|---|
| `VITE_API_BASE_URL` | empty | Leave empty locally (uses Vite proxy). Set to deployed API origin with no trailing slash for production builds. |
| `VITE_PROXY_TARGET` | `http://127.0.0.1:8000` | Optional override for Vite dev/preview proxy target (`vite.config.ts`) |

---

## Database Migrations

Migrations are managed by Alembic (`alembic.ini` and `migrations/env.py`), reading the database URL directly from `Settings.database_url` (no hardcoded URL in `alembic.ini`). The repository currently contains 14 migration files under `migrations/versions/`.

```powershell
# Apply all pending migrations
alembic upgrade head

# Check current applied revision
alembic current

# View migration history
alembic history

# Generate SQL without connecting to PostgreSQL
alembic upgrade head --sql

# Roll back one migration
alembic downgrade -1

# Generate a new migration after model changes
alembic revision --autogenerate -m "describe change"
```

---

## Running the Backend

From the repository root with `.venv` activated:

```powershell
# Development server with auto-reload
uvicorn app.main:app --reload
```

The API listens on `http://127.0.0.1:8000`. Verify health at `http://127.0.0.1:8000/health` and database readiness at `http://127.0.0.1:8000/health/ready`.

### Optional Celery Worker & Beat (Windows)

Requires Redis running and configured in `.env`:

```powershell
# Terminal 1: Celery worker (--pool=solo is required on Windows)
celery -A app.tasks.celery_app worker --pool=solo --loglevel=info

# Terminal 2: Celery Beat scheduler (run only ONE instance)
celery -A app.tasks.celery_app beat --loglevel=info
```

Scheduled tasks defined in `app/tasks/celery_app.py`:

| Task Name | Interval | Purpose |
|---|---|---|
| `email.dispatch_outbox` | 10s | Dispatch due SMTP notifications |
| `system.heartbeat` | 60s | Record worker heartbeat key in Redis |
| `cleanup.expire_holds` | 60s | Release expired pending booking holds |
| `reminders.queue_due` | 300s | Queue upcoming event reminders |
| `cleanup.process_refunds` | 300s | Process pending Razorpay refunds |
| `cleanup.complete_events` | 600s | Mark ended published events as `completed` |
| `cleanup.purge_oauth_flows` | 3600s | Delete expired OAuth flow rows |
| `cleanup.purge_sessions` | 86400s | Purge refresh sessions older than 30 days post-expiry |
| `cleanup.purge_outbox` | 86400s | Purge finished outbox rows older than 90 days |

### Operational Scripts (`scripts/`)

Run from the repository root with `.venv` activated:
- `python -m scripts.create_admin --email <email> --name "<name>"` — create or promote an admin user
- `python -m scripts.expire_bookings` — release expired booking holds manually
- `python -m scripts.process_refunds` — process pending refunds manually
- `python -m scripts.check_inventory` — verify ticket inventory consistency
- `python -m scripts.backfill_tickets` — backfill tickets if needed
- `python -m scripts.check_razorpay` — test Razorpay connectivity
- `python -m scripts.send_test_email <recipient>` — test the configured email provider
- `python -m scripts.send_test_webhook` — send a local signed test webhook

---

## Running the Frontend

```powershell
cd frontend

# Start Vite dev server (http://localhost:5173)
# Automatically proxies /api/* and /health* to http://127.0.0.1:8000
npm run dev

# Type-check only
npm run typecheck

# Production build (outputs frontend/dist/ with injected CSP meta tag)
npm run build

# Preview production build locally (http://localhost:4173, serves HTTP CSP header)
npm run preview
```

---

## Running Tests

### Backend Tests (Pytest)

`tests/conftest.py` automatically overrides environment variables before importing `app`:
- `POSTGRES_DB=eventora_test_db` (aborts if host is not `localhost` or `127.0.0.1`)
- `ENVIRONMENT=testing`
- `REDIS_DB=15` and `CELERY_REDIS_DB=14`
- `EMAIL_ENABLED=false` and `RATE_LIMIT_ENABLED=false` (specific tests toggle rate limiting)
- Dummy Razorpay test keys and QR signing key

The repository contains 67 `test_*.py` modules under `tests/` covering auth, Google OIDC, RBAC, CORS, security hardening, events, banners, ticket types, booking concurrency & idempotency, payments, webhooks, refunds, QR/PDF tickets, check-in, analytics, reminders, outbox, Celery tasks, rate limiting, and Redis failover.

Run from the repository root with `.venv` activated (ensure PostgreSQL `eventora_test_db` and Redis are running):

```powershell
# Run full suite
pytest

# Run a single module
pytest tests/test_google_auth.py
```

### Frontend Verification

`frontend/package.json` does not define a `test` script. Type-checking and build checks run via npm, and two Node built-in test suites exist under `frontend/tests/` (`b3-razorpay-csp.test.ts` and `b7-redirect.test.ts`). Note that `b3-razorpay-csp.test.ts` checks that `frontend/dist/index.html` exists after a build:

```powershell
cd frontend
npm run typecheck
npm run build
node --test tests/b3-razorpay-csp.test.ts tests/b7-redirect.test.ts
```

---

## Production Deployment Architecture

Version 1.0.0 is designed for free-tier cloud deployment across four services:

| Layer | Service | Role |
|---|---|---|
| Frontend | **Vercel** | Hosts static `frontend/dist/` SPA with SPA rewrite rules (`frontend/vercel.json`) |
| Backend | **Render** | Runs the FastAPI ASGI service (`uvicorn app.main:app`) |
| PostgreSQL | **Supabase** | Managed PostgreSQL primary database |
| Redis | **Upstash** | Managed TLS Redis (`REDIS_SSL=true`) for rate limits and idempotency |

```mermaid
flowchart TB
    Client["Users (Web / Mobile)"] --> Vercel["Vercel (React SPA)"]
    Vercel -->|"HTTPS + VITE_API_BASE_URL"| Render["Render (FastAPI Backend)"]
    Render -->|"PostgreSQL"| Supabase["Supabase (PostgreSQL)"]
    Render -->|"rediss:// (REDIS_SSL=true)"| Upstash["Upstash (Redis)"]
    Render -.->|"Optional"| Razorpay["Razorpay"]
    Render -.->|"Optional"| Google["Google OIDC"]
```

### Free-Tier Considerations
- **Cold starts / sleep:** Free web service tiers on Render may sleep after inactivity, adding latency on the first request.
- **Ephemeral filesystem:** Uploaded event banners are currently stored on local disk (`uploads/event_banners/`). On platforms with ephemeral filesystems, locally uploaded banners do not persist across container restarts or redeploys; external HTTPS banner URLs remain unaffected.
- **Background workers:** No Render blueprint or Celery worker/beat deployment is included. With `EMAIL_DISPATCH_IN_API=true` the API sends queued emails while it is awake. Hold expiration sweeps, event completion, reminders and token/flow purging still need Celery worker and Beat. Expired holds are also released when a new booking is attempted for the same ticket type. Pending refunds also execute via FastAPI `BackgroundTasks` on cancel/webhook/verify requests.
- **SMTP ports:** Free Render web services block outbound SMTP ports 25, 465 and 587, so use `EMAIL_PROVIDER=brevo_api`.
- **Redis database indexing & TLS:** Upstash Redis requires `REDIS_SSL=true` (supported in `app/core/config.py` and `app/core/redis_client.py` with `ssl_cert_reqs=required` for Celery broker URLs). Confirm database index support (`REDIS_DB=0`, `CELERY_REDIS_DB`) with your Redis provider plan.

---

## Deployment Configuration

### Frontend (Vercel)
- `frontend/vercel.json` configures a catch-all rewrite so deep links (`/events/:id`, `/auth/google/callback`, `/admin/*`, etc.) resolve to `/`.
- Set build environment variable:
  - `VITE_API_BASE_URL` = your deployed Render API origin (HTTPS, no trailing slash).
- Production builds inject `<meta http-equiv="Content-Security-Policy">` via `vite.config.ts`. Because browsers ignore `frame-ancestors` in `<meta>` tags, configure the full CSP and security headers as HTTP response headers on the hosting layer if desired (see `frontend/README.md` for the exact policy string).

### Backend (Render)
Set the following production environment variables (using real generated/provider values in the Render dashboard, never committed to Git):
- `ENVIRONMENT=production`
- `DEBUG=false`
- `POSTGRES_HOST`, `POSTGRES_PORT`, `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD` (Supabase connection details)
- `SECRET_KEY` and `QR_SIGNING_KEY` (distinct, 32+ random characters each)
- `ALLOWED_HOSTS` (your Render service hostname, comma-separated if multiple)
- `CORS_ORIGINS` (your Vercel HTTPS origin, no trailing slash, no `*`)
- `REDIS_ENABLED=true`, `REDIS_SSL=true`, `REDIS_HOST`, `REDIS_PORT`, `REDIS_PASSWORD` (Upstash details)
- Optional integrations as needed:
  - `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET` (all three must be set together in production, or all unset)
  - `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REDIRECT_URI`, `GOOGLE_FRONTEND_CALLBACK_URL` (all four together, HTTPS required)
  - `EMAIL_ENABLED=true`, `EMAIL_PROVIDER=brevo_api`, `BREVO_API_KEY`, `EMAIL_FROM_ADDRESS`, `EMAIL_FROM_NAME` and `EMAIL_DISPATCH_IN_API=true`

Run `alembic upgrade head` against the target database before serving traffic.

Proxy header configuration: configure proxy trust in one layer only — either run Uvicorn with `--no-proxy-headers` and set `TRUSTED_PROXY_IPS`, or use `--forwarded-allow-ips` with `TRUSTED_PROXY_IPS` left empty.

---

## Current Project Status — Version 1.0.0

Implemented in the repository:
- [x] FastAPI backend with layered architecture, request correlation IDs, structured logging, security headers, CORS, and trusted host enforcement
- [x] PostgreSQL schema with 15 ORM models, constraints, partial unique indexes, and 14 Alembic migrations
- [x] Email/password auth (Argon2id + denylist) and rotating refresh sessions with family reuse detection
- [x] Optional Google OpenID Connect (PKCE S256, RS256 JWKS verification, browser-binding cookie, one-time exchange code, explicit linking)
- [x] Role-based access control for `customer`, `organizer`, and `admin`
- [x] Event approval lifecycle, banner URL/WebP upload, rescheduling, cancellation, and public search/filtering
- [x] Concurrency-safe booking engine with row locking, hold windows, free confirmation, and Redis idempotency
- [x] Razorpay order creation, verification, signed webhook handling, and atomic refund queuing
- [x] HMAC-signed QR tickets, PNG/PDF generation, camera scanner UI, and atomic single-use check-in with audit logs
- [x] Organizer and admin analytics APIs and Recharts dashboards
- [x] Transactional email outbox, Jinja2 templates, and Celery task/beat definitions
- [x] Redis sliding-window rate limiting with TLS support and in-memory circuit-breaker fallback
- [x] React 19 + TypeScript + Vite + Tailwind CSS v4 frontend with Vercel SPA routing
- [x] Backend pytest suite (67 modules) and frontend Node test suites (2 modules)

---

## Future Improvements

The following items are planned or potential future work (not yet implemented):

- **Persistent object storage for banners:** Move uploaded event banners from local disk (`uploads/event_banners/`) to cloud object storage so uploads persist across stateless/ephemeral deployments.
- **Unicode font support & per-event timezones in PDFs:** Bundle a Unicode TTF font in ReportLab (currently replaces non-`cp1252` characters with `?`) and render event times using `event.timezone` instead of the hardcoded `Asia/Kolkata` display timezone in `app/services/ticket_pdf.py`.
- **Hosted background worker runtime:** Deploy dedicated Celery worker and Beat instances (or an alternative scheduled runner) so periodic hold expiration, reminders, event completion, refunds, and email dispatch run continuously in production.
- **CI/CD pipeline & frontend test script:** Add GitHub Actions workflows for automated backend/frontend checks and wire `node --test` into a `test` script in `frontend/package.json`.
- **Configuration & metadata alignment:** Add `REDIS_SSL`, `TRUSTED_PROXY_IPS`, and the four `RATE_LIMIT_OAUTH_*` variables to `.env.example`, and align the FastAPI `version` field in `app/main.py` (`0.1.0`) with `1.0.0`.
- **Deployment manifests:** Add infrastructure configuration (e.g., `Dockerfile` / `render.yaml`) and HTTP header configuration (`vercel.json` CSP/security headers) alongside the existing meta-tag CSP.
- **Admin category deletion & password reset:** Add category deletion/archiving rules and self-service email verification / password reset flows if required.
- **Licensing:** Add an explicit `LICENSE` file to define repository usage terms.

---

## Author

**Manav Chauhan** (`@manavchauhan9003-max`)  
Repository: [https://github.com/manavchauhan9003-max/Eventora](https://github.com/manavchauhan9003-max/Eventora)