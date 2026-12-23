"""One logging setup for the API and the Celery worker.

- every record carries the request ID (or the Celery task ID)
- secrets that slip into a message are masked
- outside development an exception's MESSAGE is withheld: database errors quote SQL and
  the values being saved. The traceback (file, line, function) is kept."""
import json
import logging
import re
import traceback
from datetime import UTC, datetime

from app.core.config import get_settings
from app.core.request_context import request_id_var

_SECRET_KEYS = (
    r"smtp_password|postgres_password|password|passwd"
    r"|client_secret|secret_key|key_secret|webhook_secret"
    r"|razorpay_key_secret|razorpay_webhook_secret|qr_signing_key|secret"
    r"|api_key|apikey|x-api-key"
    r"|refresh_token|access_token|id_token|token"
    r"|x-razorpay-signature|signature"
    r"|authorization|set-cookie|cookie"
    r"|code_verifier|code|nonce"
)

_JWT_PATTERN = re.compile(r"eyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]*")
_AUTH_SCHEME_PATTERN = re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]+")
_RAZORPAY_KEY_ID_PATTERN = re.compile(r"rzp_(?:live|test)_[A-Za-z0-9]+")
_DSN_PASSWORD_PATTERN = re.compile(r"(?i)\b([a-z][a-z0-9+.-]*://[^:\s/@]*:)[^@\s/]+(@)")
_COOKIE_HEADER_PATTERN = re.compile(r"(?i)(?<!\w)(set-cookie|cookie)(\s*[:=]\s*)(?![\"'])([^\r\n]+)")
_KV_SECRET_PATTERN = re.compile(
    rf"""(?i)(?<!\w)(["']?(?:{_SECRET_KEYS})["']?\s*[:=]\s*)"""
    r"""(?!["']?(?:bearer|basic)\s+\*\*\*)"""
    r"""(?:("(?:\\.|[^"\\])*")|('(?:\\.|[^'\\])*')|([^\s&"',}\]]+))"""
)
_HANDLER_MARK = "_eventora_handler"


def _scrub_kv(match: re.Match[str]) -> str:
    prefix = match.group(1)
    if match.group(2) is not None:
        return f'{prefix}"***"'
    if match.group(3) is not None:
        return f"{prefix}'***'"
    return f"{prefix}***"


def scrub(text: str) -> str:
    text = _JWT_PATTERN.sub("***", text)
    text = _AUTH_SCHEME_PATTERN.sub(lambda m: f"{m.group(1)} ***", text)
    text = _RAZORPAY_KEY_ID_PATTERN.sub("***", text)
    text = _DSN_PASSWORD_PATTERN.sub(r"\1***\2", text)
    text = _COOKIE_HEADER_PATTERN.sub(r"\1\2***", text)
    text = _KV_SECRET_PATTERN.sub(_scrub_kv, text)
    return text


class SafeFormatter(logging.Formatter):
    def __init__(self, *, as_json: bool, show_exception_text: bool) -> None:
        super().__init__()
        self.as_json = as_json
        self.show_exception_text = show_exception_text

    def formatException(self, exc_info) -> str:
        if self.show_exception_text:
            return scrub(super().formatException(exc_info))
        parsed = traceback.TracebackException(*exc_info)
        frames = "".join(parsed.stack.format())
        return f"Traceback (most recent call last):\n{frames}{exc_info[0].__qualname__}: (message withheld)"

    def format(self, record: logging.LogRecord) -> str:
        message = scrub(record.getMessage())
        exception = self.formatException(record.exc_info) if record.exc_info else None
        if not self.as_json:
            line = f"{self.formatTime(record)} {record.levelname:<7} [{record.request_id}] {record.name}: {message}"
            return f"{line}\n{exception}" if exception else line
        entry = {
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "request_id": record.request_id,
            "message": message,
        }
        if exception:
            entry["exception"] = exception
        return json.dumps(entry, ensure_ascii=False)


_installed = False


def configure_logging(level: str | int | None = None) -> None:
    """Safe to call more than once."""
    global _installed
    settings = get_settings()
    development = settings.environment == "development"
    as_json = settings.log_format == "json" or (
        settings.log_format == "auto" and settings.environment == "production"
    )

    if not _installed:
        previous = logging.getLogRecordFactory()

        def factory(*args, **kwargs):
            record = previous(*args, **kwargs)
            record.request_id = request_id_var.get()
            return record

        logging.setLogRecordFactory(factory)
        _installed = True

    handler = logging.StreamHandler()
    handler.setFormatter(SafeFormatter(as_json=as_json, show_exception_text=development))
    setattr(handler, _HANDLER_MARK, True)

    root = logging.getLogger()
    for old in [h for h in root.handlers if getattr(h, _HANDLER_MARK, False)]:
        root.removeHandler(old)
    root.addHandler(handler)
    root.setLevel(level or settings.log_level)

    for name in ("uvicorn", "uvicorn.error"):  # one format for everything
        logger = logging.getLogger(name)
        logger.handlers.clear()
        logger.propagate = True
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)  # it prints query strings
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)