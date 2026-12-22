import json
import logging

from fastapi import APIRouter, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from starlette.background import BackgroundTask
from app.core.config import get_settings
from app.database.session import SessionLocal
from app.services import payment_gateway, webhook_service, refund_service

from app.core.rate_limit import enforce

logger = logging.getLogger(__name__)
router = APIRouter(tags=["Webhooks"])

MAX_BODY_BYTES = 128 * 1024  # real payloads are a few KB


async def _read_limited_body(request: Request) -> bytes | None:
    chunks, size = [], 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > MAX_BODY_BYTES:
            return None
        chunks.append(chunk)
    return b"".join(chunks)


def _process(event_id: str, payload: dict) -> str:
    with SessionLocal() as db:  # its own session: this runs in a worker thread
        return webhook_service.handle_razorpay_event(db, event_id, payload).value


@router.post("/webhooks/razorpay")
async def razorpay_webhook(request: Request):
    """Public by design: protected by the HMAC signature, not by a login."""
    secret = get_settings().razorpay_webhook_secret
    if secret is None:
        return JSONResponse(status_code=503, content={"detail": "Webhooks are not configured"})

    body = await _read_limited_body(request)
    if body is None:
        return JSONResponse(status_code=413, content={"detail": "Payload too large"})

    # Verify the RAW bytes first. Nothing below runs for an unverified request.
    if not payment_gateway.verify_webhook_signature(
    body, request.headers.get("x-razorpay-signature"), secret.get_secret_value()
    ):
        identity = request.client.host if request.client else "unknown"
        enforce("webhook_invalid", identity)

        logger.warning("Rejected a webhook with an invalid signature")
        return JSONResponse(status_code=400, content={"detail": "Invalid signature"})

    event_id = request.headers.get("x-razorpay-event-id", "")
    if not 1 <= len(event_id) <= 100 or not event_id.isprintable():
        return JSONResponse(status_code=400, content={"detail": "Missing or invalid event id"})
    try:
        payload = json.loads(body)
    except ValueError:
        payload = None
    if not isinstance(payload, dict):
        return JSONResponse(status_code=400, content={"detail": "Invalid payload"})

    try:
        outcome = await run_in_threadpool(_process, event_id, payload)
    except Exception:  # boundary: Razorpay must get a clean 5xx so it retries
        logger.exception("Webhook processing failed")
        return JSONResponse(status_code=500, content={"detail": "Temporary failure, please retry"})
    if outcome == "processed":
        return JSONResponse(
            content={"status": outcome}, background=BackgroundTask(refund_service.process_pending_refunds_task)
        )
    return {"status": outcome}