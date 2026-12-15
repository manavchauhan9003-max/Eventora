"""Audit ticket inventory against bookings. Exit code 1 means something is wrong.

Usage (from the project root):  python -m scripts.check_inventory
"""
from app.database.session import SessionLocal
from app.services import booking_service


def main() -> int:
    with SessionLocal() as db:
        problems = booking_service.find_inventory_discrepancies(db)
    if not problems:
        print("Inventory is consistent")
        return 0
    for p in problems:
        print(
            f"ticket_type {p['id']}: reserved={p['quantity_reserved']} "
            f"(pending bookings hold {p['pending_quantity']}), "
            f"sold={p['quantity_sold']} (confirmed bookings hold {p['confirmed_quantity']})"
        )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())