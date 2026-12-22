"""A correlation ID for every request (and every background task), plus one access-log line."""
import logging
import re
import time
import uuid
from contextvars import ContextVar

from starlette.datastructures import Headers, MutableHeaders

logger = logging.getLogger("app.request")

request_id_var: ContextVar[str] = ContextVar("request_id", default="-")

_VALID_ID = re.compile(r"^[A-Za-z0-9._-]{8,64}$")  # anything else could forge log lines
_NUMBER = re.compile(r"/\d+(?=/|$)")
_QUIET_PATHS = {"/health", "/health/ready"}  # probes run every few seconds


class RequestContextMiddleware:
    """Pure ASGI middleware. Also the last line of defence: an unhandled error becomes a
    generic 500 that carries the request ID but no internal detail."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        incoming = Headers(scope=scope).get("x-request-id", "")
        request_id = incoming if _VALID_ID.match(incoming) else uuid.uuid4().hex
        token = request_id_var.set(request_id)
        started = time.perf_counter()
        status_code = 500
        response_started = False

        async def send_with_id(message) -> None:
            nonlocal status_code, response_started
            if message["type"] == "http.response.start":
                status_code, response_started = message["status"], True
                MutableHeaders(scope=message)["X-Request-ID"] = request_id
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        except Exception as exc:
            logger.error("Unhandled %s", type(exc).__name__, exc_info=True)
            if not response_started:
                await self._send_500(send, request_id)
        finally:
            path = _NUMBER.sub("/{id}", scope["path"])  # "/bookings/{id}": no per-record IDs in logs
            level = logging.DEBUG if path in _QUIET_PATHS else logging.INFO
            logger.log(
                level,
                "%s %s -> %s in %.1f ms",
                scope["method"], path, status_code, (time.perf_counter() - started) * 1000,
            )  # never the query string: it can carry tokens or personal data
            request_id_var.reset(token)

    @staticmethod
    async def _send_500(send, request_id: str) -> None:
        body = b'{"detail":"Internal server error","request_id":"%s"}' % request_id.encode()
        await send({
            "type": "http.response.start",
            "status": 500,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode()),
                (b"x-request-id", request_id.encode()),
            ],
        })
        await send({"type": "http.response.body", "body": body})