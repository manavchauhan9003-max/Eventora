def normalize_email(email: str) -> str:
    """Canonical form used everywhere: trimmed and lowercase."""
    return email.strip().lower()