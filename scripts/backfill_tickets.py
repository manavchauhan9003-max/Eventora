"""Issue tickets for bookings confirmed before Phase 6. Safe to run more than once.

Usage (from the project root):  python -m scripts.backfill_tickets
"""
from app.database.session import SessionLocal
from app.services import ticket_service


def main() -> int:
    with SessionLocal() as db:
        created = ticket_service.backfill_missing_tickets(db)
    print(f"Issued {created} missing ticket(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())