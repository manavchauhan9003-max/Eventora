# Eventora – Event Booking & Management Platform

A multi-role event booking backend built with FastAPI, PostgreSQL and SQLAlchemy 2.0.

**Roles (planned):**

- **Customer** – browse events, book tickets, pay, receive QR tickets
- **Organizer** – create and manage events, ticket categories, bookings and revenue
- **Administrator** – manage users, approve events, monitor transactions

## Tech stack

| Area | Technology |
|---|---|
| Language | Python 3.12+ |
| Web framework | FastAPI + Uvicorn (ASGI) |
| Database | PostgreSQL |
| ORM | SQLAlchemy 2.0 (synchronous) with the `psycopg` (v3) driver |
| Validation / config | Pydantic v2, pydantic-settings |
| Migrations | Alembic |
| Testing | Pytest, HTTPX (`TestClient`) |

Planned for later phases: JWT authentication, Redis, Celery, Razorpay (test mode), Docker, React frontend.

## Project status

**Phase 1 – Project setup & backend architecture: complete**

- [x] Environment and project initialization
- [x] FastAPI app with root and health endpoints
- [x] Configuration with pydantic-settings
- [x] PostgreSQL integration
- [x] Declarative base, session dependency, connection pool
- [x] Alembic migrations (baseline revision)
- [x] Pytest suite

## Project structure

```text
Eventora/
├── app/
│   ├── __init__.py
│   ├── main.py              # App creation and router wiring only
│   ├── core/
│   │   └── config.py        # Settings (pydantic-settings)
│   ├── database/
│   │   ├── base.py          # Declarative Base + constraint naming convention
│   │   └── session.py       # Engine, connection pool, SessionLocal, get_db, DbSession
│   ├── models/              # SQLAlchemy models (empty until Phase 2)
│   ├── schemas/
│   │   └── system.py        # Pydantic response models
│   ├── routers/
│   │   └── system.py        # Root, health and readiness endpoints
│   ├── services/            # Business logic (later phases)
│   ├── repositories/        # Database queries (later phases)
│   └── utils/
├── migrations/              # Alembic environment and versions
├── tests/
│   ├── conftest.py          # Shared fixtures (test client)
│   ├── test_system.py       # Endpoint and database tests
│   └── test_config.py       # Settings validation tests
├── docs/
├── alembic.ini
├── pytest.ini
├── requirements.txt
├── .env.example
├── .gitignore
└── README.md
```

### Layered architecture

```text
HTTP request
   → routers/        HTTP layer: parse request, return response
   → services/       business rules
   → repositories/   database access
   → models/         SQLAlchemy table definitions

schemas/   Pydantic request/response models
core/      configuration and shared settings
database/  engine, session, base class
```

## Prerequisites

- Windows with PowerShell (commands below are PowerShell)
- Python 3.12 or newer
- Git
- PostgreSQL (16 or 17) running on `localhost:5432`

## Local setup

### 1. Clone and enter the project

```powershell
git clone <your-repo-url> Eventora
cd Eventora
```

### 2. Create and activate a virtual environment

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

If PowerShell blocks the script, run this once:

```powershell
Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned
```

### 3. Install dependencies

```powershell
python -m pip install --upgrade pip
pip install -r requirements.txt
```

### 4. Configure environment variables

```powershell
Copy-Item .env.example .env
```

Open `.env` and set `POSTGRES_PASSWORD` to your real PostgreSQL password.

### 5. Create the database

```powershell
psql -U postgres -h localhost -c "CREATE DATABASE eventora_db;"
```

If `psql` is not recognized, add PostgreSQL to PATH for this terminal (adjust the version folder):

```powershell
$env:Path += ";C:\Program Files\PostgreSQL\17\bin"
```

### 6. Apply migrations

```powershell
alembic upgrade head
```

### 7. Run the server

```powershell
uvicorn app.main:app --reload
```

- API: http://127.0.0.1:8000
- Swagger UI: http://127.0.0.1:8000/docs
- ReDoc: http://127.0.0.1:8000/redoc
- OpenAPI schema: http://127.0.0.1:8000/openapi.json

`--reload` is for development only.

## Configuration

All configuration is loaded once through `app/core/config.py` (`get_settings()`).
Values come from OS environment variables first, then the `.env` file, then defaults.
The app refuses to start if a required variable is missing or invalid.

| Variable | Description | Default |
|---|---|---|
| `APP_NAME` | API title shown in docs | `Eventora API` |
| `ENVIRONMENT` | `development`, `testing` or `production` | `development` |
| `DEBUG` | Enable debug mode | `false` |
| `POSTGRES_USER` | Database user | **required** |
| `POSTGRES_PASSWORD` | Database password | **required** |
| `POSTGRES_HOST` | Database host | `localhost` |
| `POSTGRES_PORT` | Database port (1–65535) | `5432` |
| `POSTGRES_DB` | Database name | **required** |

Notes:

- `.env` is git-ignored. Never commit real secrets. Commit only `.env.example`.
- The database URL is built with `sqlalchemy.engine.URL.create`, which escapes special characters in passwords.
- The password is stored as `SecretStr`, so it is masked in logs and `repr`.
- When adding a new variable, update `.env.example` and this table.

## API endpoints

| Method | Path | Purpose | Success | Failure |
|---|---|---|---|---|
| GET | `/` | Welcome message and docs link | 200 | – |
| GET | `/health` | Liveness: process is running (no DB check) | 200 `{"status": "ok"}` | – |
| GET | `/health/ready` | Readiness: database accepts queries | 200 `{"status": "ready", "database": "up"}` | 503 `{"detail": "Database unavailable"}` |

Quick check from PowerShell:

```powershell
Invoke-RestMethod http://127.0.0.1:8000/
Invoke-RestMethod http://127.0.0.1:8000/health
Invoke-RestMethod http://127.0.0.1:8000/health/ready
```

## Database architecture

- **Sync SQLAlchemy** is used deliberately. Endpoints are `def`, so FastAPI runs them in a threadpool and blocking DB calls are safe. It keeps transactions and row locking simple, and it works naturally with Alembic, Celery and Pytest.
- **One engine** (shared) with explicit pool settings in `app/database/session.py`:

  | Setting | Value | Meaning |
  |---|---|---|
  | `pool_pre_ping` | `True` | Test a connection before lending it out |
  | `pool_size` | 5 | Connections kept open |
  | `max_overflow` | 10 | Extra temporary connections |
  | `pool_timeout` | 30 | Seconds to wait for a free connection |
  | `pool_recycle` | 1800 | Replace connections older than 30 minutes |

  Maximum DB connections ≈ `workers × (pool_size + max_overflow)`. Keep this below PostgreSQL's `max_connections`.
- **One session per request** via the `get_db` dependency. Use it in endpoints as `db: DbSession`.
- `get_db` never commits. The service layer decides when to commit. Closing a session rolls back uncommitted work.
- **Constraint naming convention** is defined on `Base.metadata` so Alembic migrations are predictable.
- Use SQLAlchemy 2.0 style only: `select()` with `db.execute()` / `db.scalars()`, and `Mapped` / `mapped_column`. Do not use `session.query()`.

## Migrations (Alembic)

Alembic reads the database URL from the app settings (not from `alembic.ini`) and uses `Base.metadata` from the models.

```powershell
alembic upgrade head                           # apply all migrations
alembic revision --autogenerate -m "message"   # create a migration from model changes
alembic downgrade -1                           # undo the last migration
alembic downgrade base                         # undo everything
alembic current                                # show the applied revision
alembic history --verbose                      # show the revision chain
```

Rules:

1. **Every new model must be imported in `app/models/__init__.py`**, otherwise autogenerate cannot see it and produces an empty migration.
2. **Always review generated migrations before applying them.** Autogenerate cannot detect renames (it emits drop + add, which deletes data).
3. **Never edit a migration that has already been applied.** Create a new one instead.
4. Never use `Base.metadata.create_all()` alongside Alembic.

## Tests

```powershell
pytest                          # run all tests
pytest -v                       # verbose
pytest -x                       # stop at first failure
pytest -k readiness -v          # only tests whose name contains "readiness"
pytest tests/test_config.py -v  # one file
```

- `tests/test_system.py` – endpoint tests plus database integration tests, including a simulated database outage (via `app.dependency_overrides`) that checks the 503 response does not leak internal error details.
- `tests/test_config.py` – settings validation (defaults, required fields, invalid values, secret masking, URL escaping). These tests pass `_env_file=None` and use `monkeypatch`, so they ignore your real `.env` and shell variables.
- Integration tests need PostgreSQL running and `.env` configured.
- Current tests only read from the development database (`SELECT 1`). A dedicated `eventora_test_db` will be added before tests start writing data (Phase 2).

## Git workflow

Commit in small steps using Conventional Commit prefixes:

```powershell
git add .
git commit -m "feat: add something"   # also: fix:, chore:, docs:, test:, refactor:
```

`.venv/` and `.env` are git-ignored. After installing a new package, refresh the pinned dependencies:

```powershell
pip freeze | Out-File -Encoding utf8 requirements.txt
```

(Use `Out-File -Encoding utf8`. In Windows PowerShell 5.1, `>` writes UTF-16, which `pip install -r` cannot read.)

## Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| `running scripts is disabled` | PowerShell execution policy | `Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned` |
| `ModuleNotFoundError: No module named 'app'` | Wrong working directory | Run commands from the project root |
| `'uvicorn' is not recognized` | venv not active | Activate it, or use `python -m uvicorn app.main:app --reload` |
| `ValidationError ... Field required` on startup | `.env` missing, misnamed or incomplete | Check `.env` is in the project root and has all required variables |
| `password authentication failed` | Wrong `POSTGRES_PASSWORD` | Fix `.env`, restart the server (settings are cached at startup) |
| `database "eventora_db" does not exist` | Database not created | Run the `CREATE DATABASE` command |
| `connection refused` | PostgreSQL service stopped | `Get-Service -Name "postgresql*"`, then `Start-Service` (as Administrator) |
| `/health/ready` returns 503 | Database unreachable | Check the Uvicorn terminal for the logged traceback |
| `Target database is not up to date` | Unapplied migrations | `alembic upgrade head` |
| Alembic autogenerate is empty | Model not imported | Add the import to `app/models/__init__.py` |
| `QueuePool limit ... reached` | Sessions not being closed | Use `DbSession` or `with SessionLocal()` |
| Port 8000 already in use | Old server still running | Stop it, or use `--port 8001` |

## Roadmap

1. ~~Phase 1: Project setup and backend architecture~~
2. ~~Phase 2: Users, authentication (JWT), role-based access control~~
3. ~~Phase 3: Events, organizer management, admin approval~~
4. ~~Phase 4: Ticket types, inventory and bookings (concurrency-safe)~~
5. ~~Phase 5: Razorpay test-mode payments, webhooks, idempotency, refunds~~
6. ~~Phase 6: Digital tickets, QR codes, PDF downloads, QR check-in~~
7. Phase 7: Redis and Celery (emails, booking expiry, reminders)
8. Phase 8: Admin and reporting
9. Phase 9: Hardening (rate limiting, caching, logging)
10. Phase 10: Docker, CI, full test suite, React integration


| `SECRET_KEY` | JWT signing key, at least 32 chars. Generate: `python -c "import secrets; print(secrets.token_urlsafe(64))"` | **required** |
| `JWT_ALGORITHM` | Signing algorithm (only `HS256` supported) | `HS256` |
| `JWT_ISSUER` | `iss` claim value | `eventora` |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | Access token lifetime (1–1440) | `15` |
| `REFRESH_TOKEN_EXPIRE_DAYS` | Refresh token lifetime (1–90) | `7` |

| POST | `/api/v1/auth/register` | Create a customer account | 201 | 409 duplicate, 422 invalid |
| POST | `/api/v1/auth/login` | Form login (`username` = email) → access token | 200 | 401 bad credentials, 403 disabled |
| POST | `/api/v1/auth/refresh` | Rotate refresh token → new access + refresh token | 200 | 401 invalid/expired/reused |
| POST | `/api/v1/auth/logout` | Revoke a refresh token | 204 | 422 invalid body |
| PATCH | `/api/v1/admin/users/{id}/role` | Admin only: set role to customer/organizer | 200 | 401, 403, 404, 409, 422 |
| GET | `/api/v1/rbac-demo/{customer,organizer,admin}` | Temporary RBAC demo routes | 200 | 401, 403 |

### Test database

Tests run against a **separate** database and never touch `eventora_db`:

```powershell
psql -U postgres -h localhost -c "CREATE DATABASE eventora_test_db;"
pytest
```

`tests/conftest.py` points the app at `eventora_test_db`, applies the Alembic migrations once per run,
and truncates all tables before every test. It refuses to run against any other database or a non-local host.


## Events (Phase 3)

Lifecycle: `draft → pending_approval → published`, with `rejected` (edit and resubmit),
`cancelled` and `completed`. All status changes go through `app/services/event_status.py`.

| Method | Path | Who | Notes |
|---|---|---|---|
| GET | `/api/v1/categories` | public | filter dropdown |
| POST/PATCH | `/api/v1/admin/categories[/{id}]` | admin | create, rename |
| GET | `/api/v1/events` | public | published, upcoming. `q`, `category_id`, `city`, `date_from`, `date_to`, `sort_by`, `order`, `page`, `page_size` |
| GET | `/api/v1/events/{id}` | public / owner / admin | non-visible events return 404 |
| POST | `/api/v1/events` | organizer | creates a draft |
| GET | `/api/v1/events/my-events` | organizer | own events, `status` filter |
| PATCH/DELETE | `/api/v1/events/{id}` | owner | draft or rejected only |
| POST | `/api/v1/events/{id}/submit` | owner | draft/rejected to pending |
| POST | `/api/v1/events/{id}/cancel` | owner or admin | |
| GET | `/api/v1/admin/events[/pending]` | admin | pending is oldest first |
| POST | `/api/v1/admin/events/{id}/approve` / `reject` | admin | reject needs `reason` |

Rules: non-owners get 404 (not 403); invalid transitions get 409; datetimes must carry a timezone;
page size max 100. Route order matters: `/my-events` is declared before `/{event_id}`.
Known gaps: `completed` is derived at read time until Phase 7; title search is a sequential
`ILIKE` (add a `pg_trgm` index if the table grows).

| `BOOKING_HOLD_MINUTES` | How long a pending booking holds tickets (1–120) | `15` |
| `BOOKING_MAX_ITEMS` | Max ticket types per booking | `5` |
| `BOOKING_MAX_QUANTITY_PER_ITEM` | Max quantity of one ticket type per booking | `10` |
| `REDIS_ENABLED` | Use Redis helpers (idempotency, hold markers). The app works without it | `false` |
| `REDIS_HOST` / `REDIS_PORT` / `REDIS_DB` | Redis location (tests use DB 15) | `localhost` / `6379` / `0` |
| `REDIS_PASSWORD` | Optional Redis password | none |

| POST | `/api/v1/events/{id}/ticket-types` | owner organizer | published, not-ended events only |
| GET | `/api/v1/events/{id}/ticket-types` | public | active types, `quantity_available`, `on_sale` |
| GET | `/api/v1/events/{id}/ticket-types/manage` | owner organizer | all types with inventory counters |
| PATCH | `/api/v1/ticket-types/{id}` | owner organizer | cannot lower total below reserved + sold |

| POST | `/api/v1/bookings` | customer | holds tickets; server computes prices; 409 when sold out |
| GET | `/api/v1/bookings` | customer | own bookings, newest first, paginated |
| GET | `/api/v1/bookings/{id}` | customer | own booking only (404 otherwise) |

| POST | `/api/v1/bookings/{id}/cancel` | customer | own booking; releases reserved or sold tickets |

| POST | `/api/v1/bookings` | customer | optional `Idempotency-Key` header (8-64 chars): a retry returns the same booking (200 + `Idempotent-Replay: true`) |


## Bookings (Phase 4)

| Method | Path | Who | Notes |
|---|---|---|---|
| POST | `/api/v1/events/{id}/ticket-types` | owner organizer | published, not-ended events only |
| GET | `/api/v1/events/{id}/ticket-types` | public | active types with `quantity_available` |
| GET | `/api/v1/events/{id}/ticket-types/manage` | owner organizer | all types and counters |
| PATCH | `/api/v1/ticket-types/{id}` | owner organizer | cannot lower total below reserved + sold |
| POST | `/api/v1/bookings` | customer | holds tickets; optional `Idempotency-Key` header |
| GET | `/api/v1/bookings`, `/api/v1/bookings/{id}` | customer | own bookings only (404 otherwise) |
| POST | `/api/v1/bookings/{id}/cancel` | customer | releases reserved or sold tickets |

Money is integer paise. Prices are read from the database and snapshotted on each booking item.
Inventory: `available = total - reserved - sold`. A PostgreSQL CHECK enforces `reserved + sold <= total`.

**Concurrency rules.** Locks are always taken in this order: event, then ticket types by ascending id,
then bookings by ascending id. Bookings take the event `FOR SHARE`; cancel/approve take it `FOR UPDATE`.
No Redis or network call happens while row locks are held.

**Expiry.** Holds last `BOOKING_HOLD_MINUTES`. Expired holds are released lazily when someone books the
same ticket types, and by `python -m scripts.expire_bookings` (Celery will schedule it in Phase 7).

**Redis is optional and fail-open.** It only deduplicates retries via `Idempotency-Key` (best effort).
Without Redis bookings work normally; retries are just not deduplicated.

**Operations.**
```powershell
python -m scripts.expire_bookings   # release overdue holds
python -m scripts.check_inventory   # audit counters against bookings (exit code 1 on mismatch)
```

Known gaps: there is no confirm endpoint until payments (Phase 6); refunds on cancelling paid bookings
(Phase 6); no rate limiting or per-customer ticket limits (Phase 9); idempotency is best effort, an exact
version needs a unique `(customer_id, key)` row in PostgreSQL.


## Payments data model (Phase 5)

| Table | Purpose |
|---|---|
| `payments` | One row per Razorpay order. At most one *live* (`initiated`/`created`) payment per booking. |
| `refunds` | Full refunds only. At most one non-failed refund per payment. |
| `payment_webhook_events` | One row per Razorpay event; the unique event ID is the deduplication. |

All amounts are integer paise (INR only). No endpoint exists yet; they arrive in the next steps.

| `RAZORPAY_KEY_ID` | Public key ID (`rzp_test_...`; `rzp_live_...` only in production) | none |
| `RAZORPAY_KEY_SECRET` | API secret. Server only, never sent to clients | none |
| `RAZORPAY_WEBHOOK_SECRET` | Secret you choose when creating the Dashboard webhook | none (required in production) |
| `RAZORPAY_TIMEOUT_SECONDS` | Timeout for Razorpay API calls (1–60) | `10` |
| `PAYMENT_WINDOW_MINUTES` | How long a booking is held while the customer pays (1–120) | `15` |

| POST | `/api/v1/bookings/{id}/payments` | customer | creates (or returns) the Razorpay order; no body, amount comes from the booking; 200 on replay, 201 on create |
| POST | `/api/v1/bookings/{id}/confirm-free` | customer | confirms a pending booking whose total is 0 |

| POST | `/api/v1/payments/verify` | customer | body: Checkout's order id, payment id, signature. 200 confirmed, 202 authorized-not-captured, 400 bad signature, 409 mismatch or unfulfilled (refund queued) |

| POST | `/api/v1/webhooks/razorpay` | public (HMAC signature) | Razorpay events: payment.captured, order.paid, payment.failed, refund.processed, refund.failed. 200 processed/ignored/duplicate/failed, 400 bad signature, 500 retry |

| POST | `/api/v1/bookings/{id}/cancel` | customer | a paid booking is refunded in full until the event starts (409 afterwards) |
| GET | `/api/v1/admin/refunds` | admin | refunds newest first; `?status=failed` shows ones needing attention |## Payments (Phase 5, Razorpay test mode)

Flow: `POST /bookings` holds tickets → `POST /bookings/{id}/payments` creates the order → Razorpay Checkout in
the browser → `POST /payments/verify` and the Razorpay webhook both settle the payment (idempotently).
The server alone decides a booking is paid: signature **and** the provider's own record must agree.

| Method | Path | Who | Notes |
|---|---|---|---|
| POST | `/api/v1/bookings/{id}/payments` | customer | no body; amount from the booking; 201 new, 200 replay |
| POST | `/api/v1/bookings/{id}/confirm-free` | customer | only when the total is 0 |
| POST | `/api/v1/payments/verify` | customer | order id, payment id, signature from Checkout |
| POST | `/api/v1/webhooks/razorpay` | public (HMAC) | payment.captured, order.paid, payment.failed, refund.processed, refund.failed |
| POST | `/api/v1/bookings/{id}/cancel` | customer | a paid booking is refunded in full until the event starts |
| GET | `/api/v1/admin/refunds` | admin | `?status=failed` shows refunds needing attention |

Configuration: `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET`, `RAZORPAY_TIMEOUT_SECONDS`,
`PAYMENT_WINDOW_MINUTES`, `CORS_ORIGINS` (see the configuration table). Key prefixes are enforced:
`rzp_test_` outside production, `rzp_live_` in production.

Operations:
```powershell
python -m scripts.check_razorpay       # one Rs 1 test-mode order, no payment
python -m scripts.process_refunds      # send queued refunds (Celery will schedule this later)
python -m scripts.send_test_webhook --event payment.captured --order-id order_X --amount 20000
python -m scripts.check_inventory      # counters vs bookings
```
Manual testing: serve `docs/checkout-test` with `python -m http.server 5500 --bind 127.0.0.1 --directory docs\checkout-test`
and set `CORS_ORIGINS=http://127.0.0.1:5500`. Tests never reach the network: the `requests` library is blocked
and Razorpay is replaced by a fake.

Known limitations: INR only; full refunds only; accounts must use automatic capture; background refund
processing is not durable without a scheduler; payments are not rate limited; no email receipts or tickets.

## Tickets data model (Phase 6)

| Table | Purpose |
|---|---|
| `tickets` | One row per admission. `ticket_code` is the human-readable code, `qr_token_hash` is the SHA-256 of the QR token (the raw token is never stored). |
| `ticket_scan_logs` | Append-only audit of check-in attempts, successful or not. |

Statuses: `valid`, `checked_in`, `cancelled`. "Expired" is derived (event end time has passed), never stored.
Guarantees enforced by the database: one ticket per `(booking_item_id, sequence_no)`, one successful check-in per ticket
(partial unique index), `checked_in` requires time and scanner, `cancelled` requires a timestamp.
Relationships: booking 1—N tickets, booking item 1—N tickets, ticket type 1—N tickets, event 1—N tickets.
Known gaps: tickets are not issued yet (Step 3); no holder names (the booking flow does not collect them).

## Ticket issuance (Phase 6)

Tickets are created inside the booking's confirmation transaction (`booking_service._apply_transition`), so
verify, webhook and free confirmation all issue them, and a failure rolls the confirmation back.

- One `Ticket` per purchased seat, with its own `ticket_code` and QR token. Quantity 3 gives 3 tickets.
- Pending, failed, cancelled and late-paid bookings never get tickets.
- Confirmed booking cancelled (by the customer or because the event was cancelled) gives all its tickets `cancelled`.
- Idempotent: a repeat verify or webhook issues nothing new. `UNIQUE(booking_item_id, sequence_no)` is the backstop.
- QR token = `HMAC-SHA256(QR_SIGNING_KEY, ticket_code)`. Only its SHA-256 hash is stored. **Changing `QR_SIGNING_KEY`
  invalidates every QR code already issued**, so treat it like a database password.
- `python -m scripts.backfill_tickets` issues tickets for bookings confirmed before Phase 6. Safe to repeat.

Known gaps: no endpoints yet to view tickets (Step 5), QR images and PDFs (Steps 4–5), and check-in (Step 6).

## QR validation and check-in (Phase 6)

| Method | Path | Who | Notes |
|---|---|---|---|
| POST | `/api/v1/tickets/validate` | organizer (own events) or admin | read-only; body `{"qr_token", "event_id"?}` |
| POST | `/api/v1/tickets/check-in` | organizer (own events) or admin | atomic; one success per ticket |

Outcomes (`detail.code`): `invalid` 404, `unauthorized` 403, `event_mismatch` 422, `already_checked_in` 409,
`cancelled` 409, `expired` 409. Customers get 403, anonymous callers 401.

Check-in locks the ticket row (`SELECT ... FOR UPDATE`) and writes the ticket change and an audit row
(`ticket_scan_logs`) in one transaction. A partial unique index guarantees one successful check-in per ticket
even if the application logic failed. Refused scans are audited; malformed garbage is not.
"Expired" means the event's end time has passed (or the event is completed); it is derived, never stored.
The QR token is sent in the request body, never in the URL.
Known gaps: no rate limiting on the scan endpoints (Phase 9); organizer ticket lists, check-in history and statistics are still to come.

### Organizer views (Phase 6)

| Method | Path | Who | Notes |
|---|---|---|---|
| GET | `/api/v1/events/{id}/tickets` | event owner or admin | `status` (valid, checked_in, cancelled, expired), `page`, `page_size`; no buyer information |
| GET | `/api/v1/events/{id}/check-in-stats` | event owner or admin | totals, attendance rate, per ticket type |
| GET | `/api/v1/events/{id}/check-ins` | event owner or admin | scan history, newest first (successful and refused) |
| GET | `/api/v1/admin/tickets/stats` | admin | system-wide totals and scans by result |

Events that are not yours return 404, not 403. "Expired" is derived from the event's end time, so the status filter,
the stats and the scanner always agree. Scans of unknown tokens have no event and are not part of any event's history.
Known gaps: no export (CSV), no per-scanner statistics, no date-range filters on the history.

| `QR_SIGNING_KEY` | Secret used to derive ticket QR tokens, at least 32 chars. Generate: `python -c "import secrets; print(secrets.token_urlsafe(64))"`. **Changing it invalidates every issued QR code.** | **required** |

## Digital tickets and check-in (Phase 6)

### Ticket lifecycle

```
booking CONFIRMED ──► one ticket per purchased seat (status: valid)
        │                       │
        │                       ├── scanned at the gate ──► checked_in
        │                       └── booking cancelled ────► cancelled
        └── event end time passes ──► shown as "expired" (derived, never stored)
```

- Tickets are created inside the same database transaction that confirms the booking
  (`booking_service._apply_transition`). The three confirmation paths (Razorpay verify,
  webhook, free confirmation) all pass through that one function, so none can skip it.
- Issuance is idempotent: the booking state machine, a count guard and
  `UNIQUE(booking_item_id, sequence_no)` all prevent duplicates, including under retries.
- If ticket creation fails, the whole confirmation rolls back. A booking is never
  "confirmed without tickets".
- Existing confirmed bookings from before Phase 6 are covered by `python -m scripts.backfill_tickets`.

### QR security

| Decision | Reason |
|---|---|
| Token = `EVT1.` + base64url(HMAC-SHA256(`QR_SIGNING_KEY`, ticket code)), 48 chars | The ticket code is printed on the ticket, so it cannot be the secret. The key never leaves the server. |
| Only the SHA-256 hash of the token is stored | A database leak alone cannot forge or replay a ticket. |
| The token is derived, not random | The QR image and PDF can be regenerated on demand without storing the token. |
| Constant-time comparison (`hmac.compare_digest`) | No timing side channel. |
| Token travels in a POST body | Never in URLs, access logs or browser history. |
| The token and its hash are never in any API response | Enforced by an OpenAPI-schema test. |
| Rotating `QR_SIGNING_KEY` invalidates every issued QR | Treat it as a deliberate, rare operation. |

### Check-in workflow

1. The organizer's scanner sends the QR payload to `POST /api/v1/tickets/validate` (read-only preview)
   or `POST /api/v1/tickets/check-in` (admits the ticket).
2. The server parses the payload, hashes it and looks the ticket up by the unique hash.
3. The ticket row is locked (`SELECT ... FOR UPDATE`), the checks are repeated under the lock, and the
   ticket and an audit row in `ticket_scan_logs` are written in one transaction.
4. If two scanners scan the same ticket at once, exactly one is admitted. The other gets
   `already_checked_in`. A partial unique index (`UNIQUE(ticket_id) WHERE result = 'checked_in'`)
   enforces this in the database even if the application code were wrong.
5. Every refused scan is audited, and malformed garbage is not.

Check-in is allowed any time until the event ends. Organizers act only on their own events, and admins on any.
"Expired" is derived from the event's end time and never stored, because nothing updates a stored
value until a scheduler exists (Phase 7).

### Tables

| Table | Purpose |
|---|---|
| `tickets` | One row per admission: code, sequence number, QR token hash, status, check-in time and scanner. |
| `ticket_scan_logs` | Append-only audit of every scan and its result. |

Relationships: `bookings 1—N tickets`, `booking_items 1—N tickets`, `events 1—N tickets`,
`users 1—N tickets` (customer), `tickets 1—N ticket_scan_logs`. Foreign keys are `RESTRICT`.

### Endpoints

| Method | Path | Who | Purpose |
|---|---|---|---|
| POST | `/api/v1/tickets/validate` | organizer, admin | Preview a scan without changing anything |
| POST | `/api/v1/tickets/check-in` | organizer, admin | Admit a ticket (atomic) |
| GET | `/api/v1/events/{id}/tickets` | event owner, admin | Tickets of an event, filter by `status`, paginated, no buyer data |
| GET | `/api/v1/events/{id}/check-in-stats` | event owner, admin | Issued, checked in, remaining, per ticket type |
| GET | `/api/v1/events/{id}/check-ins` | event owner, admin | Scan history, newest first |
| GET | `/api/v1/admin/tickets/stats` | admin | System-wide ticket and scan totals |
| GET | `/api/v1/tickets/me` | customer | The customer's own tickets |
| GET | `/api/v1/tickets/{ticket_id}` | customer | One ticket |
| GET | `/api/v1/tickets/{ticket_id}/download` | customer | PDF with QR code |
| GET | `/api/v1/bookings/{booking_id}/tickets/download` | customer | All tickets of a booking in one PDF |

Scan request body: `{"qr_token": "<scanned text>", "event_id": 12}` (`event_id` is optional and pins the scan
to one event so a ticket for another event is rejected).

Scan outcomes (error body is `{"detail": {"code": "...", "message": "..."}}`):

| code | HTTP | Meaning |
|---|---|---|
| `invalid` | 404 | Not a token we issued |
| `unauthorized` | 403 | The event belongs to another organizer |
| `event_mismatch` | 422 | Ticket belongs to a different event than the one pinned |
| `already_checked_in` | 409 | Already used |
| `cancelled` | 409 | Booking was cancelled |
| `expired` | 409 | The event has ended |

### Dependencies added

| Package | Used for |
|---|---|
| `qrcode[pil]` (and Pillow) | Rendering the QR PNG |
| `reportlab` | Building the PDF ticket |

### Testing Phase 6

```powershell
pytest tests/test_ticket_model.py tests/test_ticket_issuance.py tests/test_ticket_qr.py `
       tests/test_ticket_schema.py tests/test_ticket_checkin.py tests/test_ticket_reports.py `
       tests/test_ticket_security.py -v
```

These tests need PostgreSQL (`eventora_test_db`) and the test settings in `tests/conftest.py`.

### Known limitations

- No rate limiting on the scan endpoints (Phase 9).
- Scans of unknown tokens are not tied to an event, so they are absent from an event's history.
- Cancelling a confirmed booking also cancels any checked-in tickets of that booking (allowed only before the event starts).
- Emails and automatic ticket delivery arrive with Celery (Phase 7).


## Phase 7: Background jobs, email, analytics and hardening

### Running locally (Windows PowerShell)

PostgreSQL and Redis must be running. Use one terminal for each process.

```powershell
uvicorn app.main:app --reload
celery -A app.tasks.celery_app worker --pool=solo --loglevel=info
celery -A app.tasks.celery_app beat --loglevel=info
```

Run only **one** beat process, or tasks are scheduled twice.
With `--pool=solo`, Celery task time limits are not enforced.

### Notification lifecycle (transactional outbox)

1. A business change and a row in `notification_outbox` are committed in the same transaction.
2. Beat triggers the dispatcher every 10 seconds.
3. The worker claims a due row and sends the email with no row lock held.
4. The row becomes `sent`, `skipped` (no longer true) or `failed`.

- A unique `dedupe_key` allows one row per business fact.
- Temporary failures are retried with a doubling delay (30 seconds up to 1 hour), 8 attempts at most.
- Emails older than 2 days are skipped.
- Sent and skipped rows are deleted after 90 days.
- Delivery is **at least once**: a crash between sending and saving can repeat an email.

### Email

Templates are in `app/templates/email/` (HTML and plain text). The booking confirmation email also
covers payment success and ticket delivery, with the tickets attached as a PDF.

For local testing:

```powershell
pip install aiosmtpd
python -m aiosmtpd -n -l localhost:1025
```

Set `EMAIL_ENABLED=true`, `SMTP_HOST=localhost`, `SMTP_PORT=1025`, `SMTP_SECURITY=none`.
For a real provider, use `starttls` or `ssl` and keep the credentials in `.env`.
Test it with `python -m scripts.send_test_email you@example.com`.

### Scheduled tasks

| Task | Every |
|---|---|
| Send outbox emails | 10 seconds |
| Release expired booking holds | 1 minute |
| Worker heartbeat | 1 minute |
| Queue event reminders | 5 minutes |
| Process pending refunds | 5 minutes |
| Mark ended events completed | 10 minutes |
| Purge old refresh sessions | 1 day |
| Purge old outbox rows | 1 day |

Reminder times come from `REMINDER_OFFSETS_HOURS` (for example `168,24`).
Rescheduling or cancelling an event stops outdated reminders from being sent.

### Analytics

Organizer (own events only), under `/api/v1/organizer/analytics/`:
`overview`, `revenue`, `bookings`, `events`, `ticket-sales`, `check-ins`.

Administrator (whole platform), under `/api/v1/admin/analytics/`:
`overview`, `users`, `events`, `revenue`, `bookings`.

Date filters `date_from` and `date_to` are inclusive, in `timezone` (default `Asia/Kolkata`).
Trends default to about 30 days (by day) or 12 months (by month).

| Metric | Meaning |
|---|---|
| `total_events`, `published_events` | Current counts, not date filtered |
| `total_bookings` | Bookings created in the period |
| `confirmed_bookings` | Of those, the ones confirmed now |
| `tickets_sold` (overview) | Quantity on bookings confirmed now, by confirmation date |
| `gross_paise` | Captured payments for bookings that were confirmed, by capture date. Late payments are excluded |
| `refunded_paise` | Processed refunds of that revenue, by processing date |
| `net_paise` | Gross minus refunded |
| `pending_refunds_paise` | Refunds still owed now, not date filtered |
| `conversion_percent` | Ever-confirmed bookings ÷ bookings no longer pending |
| `check_in_percent` | Checked-in tickets ÷ tickets not cancelled |
| Admin `payments`, `refunds` | All money received and returned, including late payments |

### Rate limits

Exceeding a limit returns `429` with `Retry-After`.

| Action | Default | Counted per |
|---|---|---|
| Login | 5 per minute, and 20 per minute | IP + email, and IP |
| Register | 5 per hour | IP |
| Refresh, logout | 30 per minute | IP |
| Google OAuth start | 20 per minute | IP |
| Google OAuth callback | 20 per minute | IP |
| Google OAuth code exchange | 20 per minute | IP |
| Google OAuth account link start | 10 per minute | User |
| Create booking, create payment | 10 per minute | User |
| Validate and check in tickets | 120 per minute | Staff member |
| Badly signed webhooks | 30 per minute | IP |

Correctly signed webhooks are not limited. If Redis is unavailable, each process falls back to a
bounded LRU in-memory counter (evicting expired entries first, then oldest entries — never wiping
all active counters).

Behind a reverse proxy, configure proxy trust in **one layer only** (Uvicorn's
`ProxyHeadersMiddleware` overwrites `scope["client"]` without keeping the original socket peer IP,
so enabling both layers with mismatched trust lists can misidentify the client IP):

- **Option A — App-level trust (recommended):** Start Uvicorn with `--no-proxy-headers` and set
  `TRUSTED_PROXY_IPS="<exact proxy IP(s) or CIDR(s)>"` (uses strict right-to-left
  `X-Forwarded-For` validation and normalizes IPv4-mapped IPv6 addresses).
- **Option B — Uvicorn layer (when `X-Forwarded-Proto` rewriting is also needed):** Start Uvicorn
  with `--forwarded-allow-ips="<exact proxy IP(s) or CIDR(s)>"` and leave `TRUSTED_PROXY_IPS`
  empty.

Never use `*` or `/0` in either setting. Note that Uvicorn enables `ProxyHeadersMiddleware`
trusting `127.0.0.1` by default unless `--no-proxy-headers` is passed.

### Health and monitoring

| Endpoint | Purpose |
|---|---|
| `GET /health` | The process is running |
| `GET /health/ready` | The database answers |
| `GET /api/v1/admin/system/status` | Admin only: database, Redis, worker heartbeat, outbox backlog |

Each response carries `X-Request-ID`, and log lines include it (tasks use the task ID).
Production logs are JSON. Known secret patterns are masked, and exception messages are withheld
outside development.

### Database changes

Migration `3694c71145dd` adds the `notification_outbox` table and `events.timezone`.

### Known limitations

- Cancelling a large event runs several queries per booking while holding locks.
- Readiness checks only the database, because Redis is optional for the API.
- Processed webhook records are not purged.
- Public title search has no text-search index.

---

## Google OpenID Connect (Sign-In & Registration)

Google authentication is an additive, optional sign-in provider alongside existing email/password authentication. Email/password registration, login (Argon2id), JWT access tokens, refresh-token rotation, logout revocation, and RBAC remain unchanged.

When the `GOOGLE_*` variables are left empty, all Google endpoints return `503 Service Unavailable`.

### Endpoints

| Method | Path | Auth | Purpose |
|---|---|---|---|
| `GET` | `/api/v1/auth/google/start` | Public (`token` IP limit) | Creates single-use `state`, `nonce`, and PKCE `S256` verifier in `oauth_flows`, then redirects (`302`) to Google's consent screen. |
| `GET` | `/api/v1/auth/google/callback` | Public (`token` IP limit) | Consumes `state`, exchanges the authorization code server-side, verifies the `RS256` ID token against Google's JWKS (`iss`, `aud`, `exp`, `iat`, `sub`, `nonce`, `email_verified`), resolves or creates the user, and redirects (`302`) to `GOOGLE_FRONTEND_CALLBACK_URL`. |
| `POST` | `/api/v1/auth/google/exchange` | Public (`token` IP limit) | Exchanges the one-time handoff `code` (60s TTL) for a standard Eventora `TokenResponse` (`access_token`, `refresh_token`, `token_type`, `expires_in`) with `Cache-Control: no-store`. |
| `POST` | `/api/v1/auth/google/link/start` | Bearer JWT (`token` user limit) | Returns `{ "authorization_url": "..." }` to explicitly link a Google identity to the currently signed-in account. |

### Account Rules

- **First-time Google user**: creates a `users` row with `role="customer"` and `hashed_password=NULL`, stores `(provider="google", provider_subject, provider_email)` in `oauth_accounts`, and queues the welcome email. Password login returns `401 Incorrect email or password`.
- **Existing Google-linked user**: authenticates the linked user and preserves their existing Eventora role (OAuth never elevates privileges).
- **Existing email/password user**: never silently linked by email. Callback redirects with `?error=account_exists_link_required`; the user must sign in with email/password and explicitly initiate `POST /api/v1/auth/google/link/start`.
- **Account linking**: never modifies the user's `email`, `hashed_password`, or `role`. Prevents duplicate links (`409` / `provider_already_linked`) and cross-account takeover (`google_already_linked`).
- **Token hygiene**: Google access, refresh, and ID tokens are discarded immediately and never stored or logged. Raw `state` and `exchange_code` values are stored only as SHA-256 hashes.

### Callback Query Parameters

Redirects always go to `GOOGLE_FRONTEND_CALLBACK_URL`:

- `?code=<one-time-code>` — exchange via `POST /api/v1/auth/google/exchange` with `{"code": "<one-time-code>"}`.
- `?linked=google` — authenticated account linking succeeded.
- `?error=<code>` — one of: `oauth_cancelled`, `invalid_state`, `invalid_code`, `invalid_token`, `account_disabled`, `account_exists_link_required`, `google_already_linked`, `provider_already_linked`, `provider_error`.

### Environment Variables

All four required variables must be set together (or all left blank to disable):

| Variable | Description | Example |
|---|---|---|
| `GOOGLE_CLIENT_ID` | OAuth 2.0 Web Client ID from Google Cloud Console | `12345.apps.googleusercontent.com` |
| `GOOGLE_CLIENT_SECRET` | Client secret (backend only — never expose in frontend) | *(secret)* |
| `GOOGLE_REDIRECT_URI` | Backend callback URL registered in Google Cloud Console (`https://` required in production) | `http://localhost:8000/api/v1/auth/google/callback` |
| `GOOGLE_FRONTEND_CALLBACK_URL` | Allowlisted SPA URL where the backend redirects after callback (`https://` required in production) | `http://localhost:5173/login` |
| `GOOGLE_OAUTH_TIMEOUT_SECONDS` | HTTP timeout for Google token/JWKS calls (1–60s) | `10` |

### Google Cloud Console Setup

1. Open [Google Cloud Console](https://console.cloud.google.com/) and create or select a project.
2. Go to **Google Auth platform** (or **APIs & Services → OAuth consent screen**):
   - Choose **External** (or **Internal** for Google Workspace only).
   - Fill in app name (**Eventora**), user support email, and developer contact email.
   - Add scopes: `openid`, `email`, and `profile`.
   - While in **Testing** mode, add the Google accounts you want to test under **Test users**.
3. Go to **APIs & Services → Credentials → Create Credentials → OAuth client ID**:
   - Application type: **Web application**.
   - Under **Authorized redirect URIs**, add the exact `GOOGLE_REDIRECT_URI`:
     - Local development: `http://localhost:8000/api/v1/auth/google/callback`
     - Production: `https://<your-api-domain>/api/v1/auth/google/callback`
   - Copy the generated **Client ID** and **Client Secret**.
4. Add `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REDIRECT_URI`, and `GOOGLE_FRONTEND_CALLBACK_URL` to your local `.env` (never commit `.env`).
5. Run `alembic upgrade head` (applies migration `c8e4b2a91f07`) and restart the API.
6. Ensure `CORS_ORIGINS` includes your frontend origin so `POST /api/v1/auth/google/exchange` and `POST /api/v1/auth/google/link/start` are allowed.
7. Before going live, switch the OAuth consent screen to **In production**, use `https://` URLs for both `GOOGLE_REDIRECT_URI` and `GOOGLE_FRONTEND_CALLBACK_URL`, and schedule the Celery task `cleanup.purge_oauth_flows` periodically if desired.

### Frontend Integration Contract (Deferred — Phase D)

The editable frontend source (`src/`, `package.json`) is not present in this repository (`frontend/` contains only compiled `dist/` assets). When integrating into the frontend repo:

1. **Login & Registration pages**: add a **Continue with Google** button that navigates to `${API_BASE_URL}/api/v1/auth/google/start` (with loading state and error banner).
2. **Callback handling** on `GOOGLE_FRONTEND_CALLBACK_URL`:
   - If `?code=...` is present, call `POST /api/v1/auth/google/exchange` with `{ code }`, strip the query string from history (`window.history.replaceState`), store tokens using the existing auth store (`access_token` in memory, `refresh_token` in `sessionStorage`), fetch `/api/v1/auth/me`, and redirect by role (`admin → /admin`, `organizer → /organizer`, `customer → /events`).
   - If `?linked=google` is present, display a success message.
   - If `?error=...` is present, map the code to a user-friendly message and strip the query string.
3. **Profile page (account linking)**: add a **Link Google Account** button that calls `POST /api/v1/auth/google/link/start` with the Bearer token and redirects the browser to `data.authorization_url`.

### Database Migration

Migration `c8e4b2a91f07` (revises `3694c71145dd`) creates `oauth_accounts` and `oauth_flows`, and makes `users.hashed_password` nullable.

### Verification

- `alembic check` reports no drift.
- Google OIDC and existing auth/RBAC/security tests (`212 passed`) live in `tests/test_google_auth.py`, `tests/test_config.py`, and the existing auth test suite.