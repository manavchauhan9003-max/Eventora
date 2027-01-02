"""Safe local storage for uploaded event banner images."""
import logging
import httpx
from app.core.config import get_settings
import io
import re
import secrets
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError

logger = logging.getLogger(__name__)
BANNER_DIR = Path(__file__).resolve().parents[2] / "uploads" / "event_banners"
BANNER_URL_PREFIX = "/api/v1/events/banners/"
MAX_BANNER_BYTES = 5 * 1024 * 1024  # 5 MiB
MAX_DIMENSION = 1920
_ALLOWED_FORMATS = {"JPEG", "PNG", "WEBP"}
_FILENAME_RE = re.compile(r"^[a-f0-9]{32}\.webp$")

# Guard against decompression bombs.
Image.MAX_IMAGE_PIXELS = 25_000_000


class InvalidBannerImageError(ValueError):
    """Raised when uploaded bytes are not a valid, supported image."""

def _use_supabase() -> bool:
    settings = get_settings()
    return bool(settings.supabase_url and settings.supabase_secret_key)


def _object_url(filename: str, *, public: bool = False) -> str:
    settings = get_settings()
    middle = "public/" if public else ""
    base = settings.supabase_url.rstrip("/")
    return f"{base}/storage/v1/object/{middle}{settings.supabase_bucket}/{filename}"


def _auth_headers() -> dict:
    key = get_settings().supabase_secret_key.get_secret_value()
    headers = {"apikey": key}
    # New sb_secret_ keys are not JWTs; only legacy service_role keys go in Authorization.
    if not key.startswith("sb_"):
        headers["Authorization"] = f"Bearer {key}"
    return headers


def public_banner_url(filename: str) -> str | None:
    """Supabase address of a banner, or None when not configured or the name is invalid."""
    if not _use_supabase() or not _FILENAME_RE.fullmatch(filename):
        return None
    return _object_url(filename, public=True)

def save_banner_image(raw_bytes: bytes) -> str:
    """Validate, strip metadata, resize if oversized, save as WebP, and return its URL path."""
    if not raw_bytes:
        raise InvalidBannerImageError("Image file is empty")
    if len(raw_bytes) > MAX_BANNER_BYTES:
        raise InvalidBannerImageError("Image must be 5 MB or smaller")

    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            if img.format not in _ALLOWED_FORMATS:
                raise InvalidBannerImageError("Only JPEG, PNG, and WebP images are supported")
            img.load()
            oriented = ImageOps.exif_transpose(img)
            if oriented.mode in ("RGBA", "LA") or (
                oriented.mode == "P" and "transparency" in oriented.info
            ):
                processed = oriented.convert("RGBA")
            else:
                processed = oriented.convert("RGB")
            processed.thumbnail((MAX_DIMENSION, MAX_DIMENSION), Image.Resampling.LANCZOS)

            output = io.BytesIO()
            processed.save(output, format="WEBP", quality=85, method=4)
            webp_bytes = output.getvalue()
    except InvalidBannerImageError:
        raise
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError, ValueError) as exc:
        raise InvalidBannerImageError("Could not process image file") from exc

    filename = f"{secrets.token_hex(16)}.webp"
    if _use_supabase():
        try:
            httpx.post(
                _object_url(filename),
                content=webp_bytes,
                headers={**_auth_headers(), "Content-Type": "image/webp", "cache-control": "max-age=31536000"},
                timeout=20,
            ).raise_for_status()
        except httpx.HTTPError as exc:
            logger.warning("Banner upload failed (%s)", type(exc).__name__)
            raise InvalidBannerImageError("Could not upload the image. Please try again.") from None
        return f"{BANNER_URL_PREFIX}{filename}"

    BANNER_DIR.mkdir(parents=True, exist_ok=True)
    dest = BANNER_DIR / filename
    dest.write_bytes(webp_bytes)
    return f"{BANNER_URL_PREFIX}{filename}"


def resolve_banner_path(filename: str) -> Path | None:
    """Return the safe absolute path for a stored banner filename, or None if invalid/missing."""
    if not _FILENAME_RE.fullmatch(filename):
        return None
    candidate = (BANNER_DIR / filename).resolve()
    try:
        candidate.relative_to(BANNER_DIR.resolve())
    except ValueError:
        return None
    return candidate if candidate.is_file() else None


def delete_local_banner(banner_url: str | None) -> None:
    """Best-effort delete of an old locally uploaded banner file; ignores external URLs."""
    if not banner_url or not banner_url.startswith(BANNER_URL_PREFIX):
        return
    filename = banner_url[len(BANNER_URL_PREFIX) :]
    if _use_supabase() and _FILENAME_RE.fullmatch(filename):
        try:
            httpx.delete(_object_url(filename), headers=_auth_headers(), timeout=10).raise_for_status()
        except httpx.HTTPError as exc:
            logger.warning("Banner delete failed (%s)", type(exc).__name__)
    path = resolve_banner_path(filename)
    if path is not None:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
