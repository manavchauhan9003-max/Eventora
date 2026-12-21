"""Send one sample email with your SMTP settings.

Usage (from the project root):  python -m scripts.send_test_email you@example.com
"""
import sys

from app.services import email_provider, email_service


def main() -> int:
    if len(sys.argv) != 2:
        print("Usage: python -m scripts.send_test_email <address>")
        return 2
    email = email_service.build_email(
        email_service.EmailType.WELCOME, to_address=sys.argv[1], to_name="Test User"
    )
    try:
        email_provider.get_email_provider().send(email)
    except email_provider.EmailError as exc:
        print(f"Not sent: {exc}")
        return 1
    print("Sent")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())