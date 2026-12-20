"""QR token rules for tickets. Pure logic: no database, no HTTP.

The QR *image* is only a carrier. The security is the token inside it:
  token = "EVT1." + base64url( HMAC-SHA256(QR_SIGNING_KEY, ticket_code) )
Only the token's SHA-256 hash is stored, so the database alone can never reveal or forge one.
"""
import base64
import hashlib
import hmac
import io
import re

from app.core.config import get_settings

TOKEN_PREFIX = "EVT1."
_DOMAIN = b"eventora-ticket-qr-v1:"  # keeps these HMACs separate from any other use of the key

# "EVT1." + 43 base64url characters (a 32-byte HMAC digest without padding): exactly 48 characters.
_TOKEN_PATTERN = re.compile(rf"{re.escape(TOKEN_PREFIX)}[A-Za-z0-9_-]{{43}}")


def derive_qr_token(ticket_code: str) -> str:
    """The secret that goes into the QR code. Unguessable without QR_SIGNING_KEY."""
    key = get_settings().qr_signing_key.get_secret_value().encode("utf-8")
    digest = hmac.new(key, _DOMAIN + ticket_code.encode("utf-8"), hashlib.sha256).digest()
    return TOKEN_PREFIX + base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def hash_qr_token(token: str) -> str:
    """SHA-256 hex digest (64 characters). Fast hashing is fine: the token has 256 bits of entropy."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def parse_scanned_payload(raw: str) -> str | None:
    """Return the token if `raw` looks exactly like one, else None.

    A cheap shape check BEFORE touching the database: garbage, URLs and oversized input are
    rejected without a query. It proves nothing about validity; only the database lookup does."""
    candidate = raw.strip()
    return candidate if _TOKEN_PATTERN.fullmatch(candidate) else None


def token_matches_hash(token: str, stored_hash: str) -> bool:
    """Constant-time comparison. Defense in depth after the database lookup by hash."""
    return hmac.compare_digest(hash_qr_token(token).encode("ascii"), stored_hash.encode("ascii"))


def render_qr_png(token: str, *, box_size: int = 10, border: int = 4) -> bytes:
    """Draw the QR code for a ticket token as PNG bytes.

    Refuses anything that is not a well-formed token, so personal or payment data can never be
    put into a QR code by mistake. Error correction 'M' (15%) survives a creased printout."""
    if _TOKEN_PATTERN.fullmatch(token) is None:
        raise ValueError("Only well-formed ticket tokens may be placed in a QR code")

    # Imported here, not at the top: the image library is needed only for drawing, so a problem with
    # it must never be able to break booking confirmation (which imports this module).
    import qrcode
    from qrcode.constants import ERROR_CORRECT_M

    qr = qrcode.QRCode(version=None, error_correction=ERROR_CORRECT_M, box_size=box_size, border=border)
    qr.add_data(token)
    qr.make(fit=True)  # pick the smallest QR version that fits
    image = qr.make_image(fill_color="black", back_color="white")
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()

def ticket_qr_png(ticket_code: str) -> bytes:
    """QR image for one ticket. The token is rebuilt from the printed code, so nothing secret is stored."""
    return render_qr_png(derive_qr_token(ticket_code))


def tokens_match(stored_hash: str, token: str) -> bool:
    """Same check as token_matches_hash, with the stored hash first (the original Step 4 argument order)."""
    return token_matches_hash(token, stored_hash)