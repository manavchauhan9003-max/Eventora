"""QR token rules for tickets. Pure logic: no database, no HTTP.

The QR *image* is only a carrier. The security is the token inside it:
  token = "EVT1." + base64url( HMAC-SHA256(QR_SIGNING_KEY, ticket_code) )
Only the token's SHA-256 hash is stored, so the database alone can never reveal or forge one.
"""
import base64
import hashlib
import hmac
from io import BytesIO

import qrcode
from qrcode.constants import ERROR_CORRECT_M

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

def tokens_match(expected_hash: str, presented_token: str) -> bool:
    """Constant-time check that `presented_token` hashes to `expected_hash`.

    `==` stops at the first differing character, so response time could leak how much of a
    guess was right. hmac.compare_digest always takes the same time."""
    return hmac.compare_digest(expected_hash.encode("utf-8"), hash_qr_token(presented_token).encode("utf-8"))


def render_qr_png(token: str, *, box_size: int = 10) -> bytes:
    """Draw `token` as a QR code and return PNG bytes. The payload is the token and nothing else.

    Error correction M (~15% damage tolerated) survives a scuffed printout or a dirty phone
    screen while keeping the code small enough to scan quickly. The 4-module quiet border is
    the QR standard; scanners need it."""
    qr = qrcode.QRCode(version=None, error_correction=ERROR_CORRECT_M, box_size=box_size, border=4)
    qr.add_data(token)
    qr.make(fit=True)  # smallest version that fits the data
    buffer = BytesIO()
    qr.make_image(fill_color="black", back_color="white").save(buffer, format="PNG")
    return buffer.getvalue()


def ticket_qr_png(ticket_code: str, *, box_size: int = 10) -> bytes:
    """The QR image for one ticket, rebuilt on demand from its code (no image is stored)."""
    return render_qr_png(derive_qr_token(ticket_code), box_size=box_size)