"""QR token rules for tickets. Pure logic: no database, no HTTP.

The QR *image* is only a carrier. The security is the token inside it:
  token = "EVT1." + base64url( HMAC-SHA256(QR_SIGNING_KEY, ticket_code) )
Only the token's SHA-256 hash is stored, so the database alone can never reveal or forge one.
"""
import base64
import hashlib
import hmac

from app.core.config import get_settings

TOKEN_PREFIX = "EVT1."
_DOMAIN = b"eventora-ticket-qr-v1:"  # keeps these HMACs separate from any other use of the key


def derive_qr_token(ticket_code: str) -> str:
    """The secret that goes into the QR code. Unguessable without QR_SIGNING_KEY."""
    key = get_settings().qr_signing_key.get_secret_value().encode("utf-8")
    digest = hmac.new(key, _DOMAIN + ticket_code.encode("utf-8"), hashlib.sha256).digest()
    return TOKEN_PREFIX + base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def hash_qr_token(token: str) -> str:
    """SHA-256 hex digest (64 characters). Fast hashing is fine: the token has 256 bits of entropy."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()