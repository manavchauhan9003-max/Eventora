from datetime import UTC, datetime

import pytest
from sqlalchemy import delete, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError

from app.database.session import SessionLocal
from app.models.booking import Booking
from app.models.payment import (
    Payment,
    PaymentStatus,
    PaymentWebhookEvent,
    Refund,
    RefundReason,
    RefundStatus,
    WebhookEventStatus,
)

INITIATED, CREATED, CAPTURED = PaymentStatus.INITIATED, PaymentStatus.CREATED, PaymentStatus.CAPTURED
REFUNDED, FAILED, CANCELLED = PaymentStatus.REFUNDED, PaymentStatus.FAILED, PaymentStatus.CANCELLED


def violated(exc_info: pytest.ExceptionInfo) -> str | None:
    return getattr(getattr(exc_info.value.orig, "diag", None), "constraint_name", None)


def run_sql(sql: str, **params) -> None:
    with SessionLocal() as db:
        db.execute(text(sql), params)
        db.commit()


# ================================================================== payments
def test_new_payment_gets_safe_defaults(make_payment) -> None:
    payment = make_payment()

    with SessionLocal() as db:
        stored = db.get(Payment, payment.id)

    assert stored.status == INITIATED
    assert (stored.currency, stored.provider) == ("INR", "razorpay")
    assert stored.provider_order_id is None
    assert stored.provider_payment_id is None
    assert stored.captured_at is None
    assert stored.created_at.tzinfo is not None


@pytest.mark.parametrize("status", list(PaymentStatus))
def test_every_payment_status_can_be_stored(make_payment, status) -> None:
    assert make_payment(status=status).status == status


@pytest.mark.parametrize("amount", [0, -1])
def test_amount_must_be_positive(make_payment, amount) -> None:
    with pytest.raises(IntegrityError) as exc_info:
        make_payment(amount_paise=amount)

    assert violated(exc_info) == "ck_payments_amount_positive"


def test_only_inr_is_accepted(make_payment) -> None:
    with pytest.raises(IntegrityError) as exc_info:
        make_payment(currency="USD")

    assert violated(exc_info) == "ck_payments_currency_inr"


def test_only_razorpay_is_accepted(make_payment) -> None:
    with pytest.raises(IntegrityError) as exc_info:
        make_payment(provider="stripe")

    assert violated(exc_info) == "ck_payments_provider_valid"


def test_unknown_status_is_rejected(make_payment) -> None:
    payment = make_payment()

    with pytest.raises(IntegrityError) as exc_info:
        run_sql("UPDATE payments SET status = 'paid' WHERE id = :id", id=payment.id)

    assert violated(exc_info) == "ck_payments_status_valid"


@pytest.mark.parametrize(
    ("assignment", "constraint"),
    [
        # Each statement breaks exactly ONE rule, so the reported constraint is unambiguous.
        ("status = 'created'", "ck_payments_order_id_set"),
        ("status = 'captured', provider_order_id = 'order_X', captured_at = now()", "ck_payments_payment_id_set"),
        ("status = 'captured', provider_order_id = 'order_X', provider_payment_id = 'pay_X'", "ck_payments_captured_at_set"),
    ],
)
def test_a_status_requires_the_facts_that_prove_it(make_payment, assignment, constraint) -> None:
    payment = make_payment()

    with pytest.raises(IntegrityError) as exc_info:
        run_sql(f"UPDATE payments SET {assignment} WHERE id = :id", id=payment.id)

    assert violated(exc_info) == constraint


def test_provider_order_ids_are_unique(make_payment) -> None:
    first = make_payment(status=CREATED)

    with pytest.raises(IntegrityError) as exc_info:
        make_payment(status=CREATED, provider_order_id=first.provider_order_id)

    assert violated(exc_info) == "uq_payments_provider_order_id"


def test_provider_payment_ids_are_unique(make_payment) -> None:
    first = make_payment(status=CAPTURED)

    with pytest.raises(IntegrityError) as exc_info:
        make_payment(status=CAPTURED, provider_payment_id=first.provider_payment_id)

    assert violated(exc_info) == "uq_payments_provider_payment_id"


def test_missing_provider_ids_never_collide(make_payment) -> None:
    make_payment()
    make_payment()  # two initiated payments, both with NULL order ids: allowed


def test_a_booking_cannot_have_two_live_payments(make_booking, make_payment) -> None:
    booking = make_booking()
    make_payment(booking)

    with pytest.raises(IntegrityError) as exc_info:
        make_payment(booking)

    assert violated(exc_info) == "uq_payments_booking_live"


def test_initiated_and_created_count_as_the_same_live_payment(make_booking, make_payment) -> None:
    booking = make_booking()
    make_payment(booking, status=INITIATED)

    with pytest.raises(IntegrityError) as exc_info:
        make_payment(booking, status=CREATED)

    assert violated(exc_info) == "uq_payments_booking_live"


@pytest.mark.parametrize("finished", [FAILED, CANCELLED, CAPTURED, REFUNDED])
def test_finished_payments_do_not_block_a_new_attempt(make_booking, make_payment, finished) -> None:
    booking = make_booking()
    make_payment(booking, status=finished)

    make_payment(booking, status=INITIATED)  # allowed


def test_a_booking_with_payments_cannot_be_deleted(make_payment) -> None:
    payment = make_payment()

    with pytest.raises(IntegrityError) as exc_info:
        with SessionLocal() as db:
            db.execute(delete(Booking).where(Booking.id == payment.booking_id))
            db.commit()

    assert violated(exc_info) == "fk_payments_booking_id_bookings"


def test_updated_at_changes_when_the_orm_updates_a_payment(make_payment) -> None:
    payment = make_payment()

    with SessionLocal() as db:
        row = db.get(Payment, payment.id)
        row.failure_reason = "card declined"
        db.commit()

    with SessionLocal() as db:
        assert db.get(Payment, payment.id).updated_at > payment.created_at


# =================================================================== refunds
def test_new_refund_gets_safe_defaults(make_refund) -> None:
    refund = make_refund()

    with SessionLocal() as db:
        stored = db.get(Refund, refund.id)

    assert stored.status == RefundStatus.PENDING
    assert stored.attempts == 0
    assert stored.provider_refund_id is None
    assert stored.processed_at is None
    assert stored.created_at.tzinfo is not None


@pytest.mark.parametrize("status", list(RefundStatus))
def test_every_refund_status_can_be_stored(make_refund, status) -> None:
    assert make_refund(status=status).status == status


@pytest.mark.parametrize("reason", list(RefundReason))
def test_every_refund_reason_can_be_stored(make_refund, reason) -> None:
    assert make_refund(reason=reason).reason == reason


def test_refund_amount_must_be_positive(make_refund) -> None:
    with pytest.raises(IntegrityError) as exc_info:
        make_refund(amount_paise=0)

    assert violated(exc_info) == "ck_refunds_amount_positive"


def test_attempts_cannot_be_negative(make_refund) -> None:
    with pytest.raises(IntegrityError) as exc_info:
        make_refund(attempts=-1)

    assert violated(exc_info) == "ck_refunds_attempts_non_negative"


@pytest.mark.parametrize(
    "assignment",
    [
        "status = 'processed'",
        "status = 'processed', provider_refund_id = 'rfnd_X'",
        "status = 'processed', processed_at = now()",
    ],
)
def test_a_processed_refund_needs_its_proof(make_refund, assignment) -> None:
    refund = make_refund()

    with pytest.raises(IntegrityError) as exc_info:
        run_sql(f"UPDATE refunds SET {assignment} WHERE id = :id", id=refund.id)

    assert violated(exc_info) == "ck_refunds_processed_fields_set"


@pytest.mark.parametrize(
    ("column", "value", "constraint"),
    [("status", "done", "ck_refunds_status_valid"), ("reason", "because", "ck_refunds_reason_valid")],
)
def test_unknown_refund_values_are_rejected(make_refund, column, value, constraint) -> None:
    refund = make_refund()

    with pytest.raises(IntegrityError) as exc_info:
        run_sql(f"UPDATE refunds SET {column} = '{value}' WHERE id = :id", id=refund.id)

    assert violated(exc_info) == constraint


def test_a_payment_cannot_be_refunded_twice(make_payment, make_refund) -> None:
    payment = make_payment(status=CAPTURED)
    make_refund(payment)

    with pytest.raises(IntegrityError) as exc_info:
        make_refund(payment)

    assert violated(exc_info) == "uq_refunds_payment_active"


def test_a_processed_refund_also_blocks_another(make_payment, make_refund) -> None:
    payment = make_payment(status=CAPTURED)
    make_refund(payment, status=RefundStatus.PROCESSED)

    with pytest.raises(IntegrityError) as exc_info:
        make_refund(payment, status=RefundStatus.PENDING)

    assert violated(exc_info) == "uq_refunds_payment_active"


def test_failed_refunds_do_not_block_a_retry(make_payment, make_refund) -> None:
    payment = make_payment(status=CAPTURED)
    make_refund(payment, status=RefundStatus.FAILED)
    make_refund(payment, status=RefundStatus.FAILED)

    make_refund(payment, status=RefundStatus.PENDING)  # allowed


def test_provider_refund_ids_are_unique(make_refund) -> None:
    first = make_refund(status=RefundStatus.PROCESSED)

    with pytest.raises(IntegrityError) as exc_info:
        make_refund(status=RefundStatus.PROCESSED, provider_refund_id=first.provider_refund_id)

    assert violated(exc_info) == "uq_refunds_provider_refund_id"


def test_a_payment_with_a_refund_cannot_be_deleted(make_refund) -> None:
    refund = make_refund()

    with pytest.raises(IntegrityError) as exc_info:
        with SessionLocal() as db:
            db.execute(delete(Payment).where(Payment.id == refund.payment_id))
            db.commit()

    assert violated(exc_info) == "fk_refunds_payment_id_payments"


# ========================================================== webhook events
def add_event(**values) -> PaymentWebhookEvent:
    data = {"provider_event_id": "evt_TEST000001", "event_type": "payment.captured"}
    data.update(values)
    with SessionLocal() as db:
        event = PaymentWebhookEvent(**data)
        db.add(event)
        db.commit()
        return event


def test_new_webhook_event_gets_safe_defaults(clean_db) -> None:
    event = add_event()

    with SessionLocal() as db:
        stored = db.get(PaymentWebhookEvent, event.id)

    assert stored.status == WebhookEventStatus.RECEIVED
    assert stored.attempts == 1
    assert stored.processed_at is None
    assert stored.received_at.tzinfo is not None


def test_the_same_event_id_cannot_be_stored_twice(clean_db) -> None:
    add_event()

    with pytest.raises(IntegrityError) as exc_info:
        add_event()

    assert violated(exc_info) == "uq_payment_webhook_events_provider_event_id"


@pytest.mark.parametrize(
    ("status", "processed_at", "allowed"),
    [
        (WebhookEventStatus.RECEIVED, None, True),
        (WebhookEventStatus.FAILED, None, True),
        (WebhookEventStatus.PROCESSED, None, False),
        (WebhookEventStatus.IGNORED, None, False),
        (WebhookEventStatus.PROCESSED, datetime.now(UTC), True),
        (WebhookEventStatus.IGNORED, datetime.now(UTC), True),
    ],
)
def test_finished_events_need_a_processing_time(clean_db, status, processed_at, allowed) -> None:
    if allowed:
        add_event(status=status, processed_at=processed_at)
        return

    with pytest.raises(IntegrityError) as exc_info:
        add_event(status=status, processed_at=processed_at)

    assert violated(exc_info) == "ck_payment_webhook_events_processed_at_set"


def test_event_attempts_start_at_one(clean_db) -> None:
    with pytest.raises(IntegrityError) as exc_info:
        add_event(attempts=0)

    assert violated(exc_info) == "ck_payment_webhook_events_attempts_positive"


def test_unknown_event_status_is_rejected(clean_db) -> None:
    event = add_event()

    with pytest.raises(IntegrityError) as exc_info:
        run_sql("UPDATE payment_webhook_events SET status = 'lost' WHERE id = :id", id=event.id)

    assert violated(exc_info) == "ck_payment_webhook_events_status_valid"



def test_insert_on_conflict_do_nothing_deduplicates_atomically(clean_db) -> None:
    """The exact pattern Step 6 will use: the database decides which delivery is the first."""

    def receive() -> bool:
        with SessionLocal() as db:
            result = db.execute(
                pg_insert(PaymentWebhookEvent.__table__)
                .values(
                    provider_event_id="evt_ATOMIC01",
                    event_type="payment.captured",
                )
                .on_conflict_do_nothing(
                    index_elements=["provider_event_id"]
                )
                .returning(PaymentWebhookEvent.id)
            )

            inserted_id = result.scalar_one_or_none()
            db.commit()

            return inserted_id is not None

    assert receive() is True   # First delivery: inserted
    assert receive() is False  # Duplicate: silently ignored

    with SessionLocal() as db:
        assert len(list(db.scalars(select(PaymentWebhookEvent)))) == 1
