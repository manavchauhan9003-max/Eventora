# Eventora Frontend (Phase 8)

Modern, responsive React + TypeScript + Vite + Tailwind CSS v4 frontend for the Eventora Event Booking & Management Platform.

## Features

- **Public & Customer:** Event discovery with search/category/city/date filters, event details, concurrency-safe ticket reservation (with `Idempotency-Key`), live hold countdown timer, free booking confirmation, Razorpay Test Mode Checkout + server-side verification, booking cancellation (with automatic refund queuing), and secure PDF QR ticket preview & download.
- **Organizer Hub:** Dashboard analytics (revenue, bookings, conversion, event performance, ticket inventory, check-in rates), full event draft lifecycle (create, edit, delete, submit, reschedule, cancel), ticket type & inventory management, issued tickets & scan logs.
- **Admin Portal:** Platform-wide analytics, pending event approval queue (approve / reject with reason), all-events moderation, category management, refund monitoring, system-wide ticket stats, user registration analytics + role updates by User ID, and live system health (`database`, `redis`, Celery heartbeat, email outbox).
- **QR Gate Check-in:** Shared Organizer/Admin scanner with live camera scanning (`html5-qrcode`), manual QR token entry, event pinning, read-only Validate mode vs. atomic Check-in mode, and instant color-coded result feedback.

## Local Development

1. Start the FastAPI backend (and PostgreSQL/Redis/Celery if testing payments, reminders, or email):
   ```powershell
   uvicorn app.main:app --reload
   ```
2. Install frontend dependencies (first time only):
   ```powershell
   cd frontend
   npm install
   ```
3. Start the Vite dev server:
   ```powershell
   npm run dev
   ```
   Open `http://localhost:5173`. Requests to `/api/*` and `/health*` are proxied automatically to `http://127.0.0.1:8000` via `vite.config.ts` — no backend CORS changes required for local dev.

## Production Build

Copy `.env.example` to `.env.production` and set `VITE_API_BASE_URL` to your HTTPS FastAPI origin (and add your frontend origin to the backend's `CORS_ORIGINS`):

```powershell
cd frontend
npm run typecheck
npm run build
```

The static bundle is generated in `frontend/dist/`.

## Auth & Security Notes

- The short-lived JWT **access token** is stored in memory only.
- The **refresh token** is stored in `sessionStorage` and rotated via a single-flight lock inside `src/api/client.ts` when an API call returns `401`.
- Raw QR tokens are never returned by JSON APIs — customers preview and download their passes as PDFs directly from `/api/v1/tickets/{id}/download` and `/api/v1/bookings/{id}/tickets/download`.
- Razorpay Checkout verifies payment signatures and capture status on the backend via `POST /api/v1/payments/verify`.
