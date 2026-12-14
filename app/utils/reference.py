import secrets

# 32 characters: no I, O, 0 or 1, which are easy to misread aloud or on a printout.
_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
_LENGTH = 8


def generate_booking_reference() -> str:
    return "EVT-" + "".join(secrets.choice(_ALPHABET) for _ in range(_LENGTH))