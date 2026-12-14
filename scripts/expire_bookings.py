"""Release overdue booking holds. Run by hand now; Celery beat will schedule it in Phase 7.

Usage (from the project root):  python -m scripts.expire_bookings
"""
from app.database.session import SessionLocal
from app.services import booking_service


def main() -> int:
    with SessionLocal() as db:
        released = booking_service.expire_stale_bookings(db)
    print(f"Released {released} expired booking(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())