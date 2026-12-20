import secrets

# 32 characters: no I, O, 0 or 1, which are easy to misread aloud or on a printout.
_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
_LENGTH = 8


def generate_booking_reference() -> str:
    return "EVT-" + "".join(secrets.choice(_ALPHABET) for _ in range(_LENGTH))

_TICKET_CODE_LENGTH = 10


def generate_ticket_code() -> str:
    """Human-readable ticket code printed on the ticket. A label, not a secret."""
    return "TKT-" + "".join(secrets.choice(_ALPHABET) for _ in range(_TICKET_CODE_LENGTH))