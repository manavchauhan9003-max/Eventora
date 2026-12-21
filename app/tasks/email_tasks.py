"""Delivering one email in the background.

Tasks receive IDs and plain values, never ORM objects, and open their own database session.
NOTE: running this twice sends twice. Step 4 adds the outbox that prevents that."""
import logging

from app.database.session import SessionLocal
from app.models.user import User
from app.services import email_provider, email_service
from app.tasks.celery_app import celery_app

logger = logging.getLogger(__name__)


@celery_app.task(
    name="email.send",
    autoretry_for=(email_provider.TemporaryEmailError,),
    retry_backoff=30,        # about 30s, 60s, 120s, 240s, 480s ...
    retry_backoff_max=900,
    retry_jitter=True,       # ... randomised, so failures don't all retry at once
    max_retries=5,
)
def send_email(user_id: int, email_type: str, context: dict | None = None) -> str:
    with SessionLocal() as db:
        user = db.get(User, user_id)
        if user is None or not user.is_active:
            return "skipped"
        address, name = user.email, user.full_name
    # The session is closed here: no database connection is held while SMTP is slow.

    email = email_service.build_email(
        email_service.EmailType(email_type), to_address=address, to_name=name, context=context
    )
    try:
        email_provider.get_email_provider().send(email)
    except email_provider.EmailNotConfiguredError:
        logger.warning("Email is disabled; %s for user %s was not sent", email_type, user_id)
        return "disabled"
    except email_provider.PermanentEmailError as exc:
        logger.error("Giving up on %s for user %s: %s", email_type, user_id, exc)
        return "failed"
    logger.info("Sent %s to user %s", email_type, user_id)
    return "sent"