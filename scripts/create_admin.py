"""One-off command to create the first admin (or promote an existing user).

Usage (from the project root):
    python -m scripts.create_admin --email you@example.com --name "Your Name"
The password is prompted for and never stored in shell history.
"""
import argparse
import getpass
import sys

from pydantic import EmailStr, TypeAdapter, ValidationError

from app.core.security import WeakPasswordError, hash_password, validate_password_strength
from app.database.session import SessionLocal
from app.models.user import User, UserRole
from app.repositories import user_repository
from app.utils.email import normalize_email


def main() -> int:
    parser = argparse.ArgumentParser(description="Create or promote an Eventora admin")
    parser.add_argument("--email", required=True)
    parser.add_argument("--name", help="Full name (required when creating a new user)")
    args = parser.parse_args()

    email = normalize_email(args.email)
    try:
        TypeAdapter(EmailStr).validate_python(email)
    except ValidationError:
        print("Invalid email address")
        return 1

    with SessionLocal() as db:
        user = user_repository.get_by_email(db, email)

        if user is not None:
            if user.role == UserRole.ADMIN:
                print("User is already an admin")
                return 0
            user.role = UserRole.ADMIN
            db.commit()
            print(f"Promoted existing user {email} to admin")
            return 0

        if not args.name or not args.name.strip():
            print("--name is required when creating a new user")
            return 1

        password = getpass.getpass("Password: ")
        if password != getpass.getpass("Confirm password: "):
            print("Passwords do not match")
            return 1
        try:
            validate_password_strength(password)
        except WeakPasswordError as exc:
            print(exc)
            return 1

        user_repository.add(
            db,
            User(
                full_name=args.name.strip(),
                email=email,
                hashed_password=hash_password(password),
                role=UserRole.ADMIN,
                email_verified=True,  # created by whoever runs the server
            ),
        )
        db.commit()
        print(f"Created admin {email}")
        return 0


if __name__ == "__main__":
    sys.exit(main())

    