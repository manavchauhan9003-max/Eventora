from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import delete, select, text
from sqlalchemy.exc import IntegrityError

from app.database.session import SessionLocal
from app.models.category import Category
from app.models.event import Event, EventStatus
from app.models.user import User, UserRole


def violated(exc_info: pytest.ExceptionInfo) -> str | None:
    return getattr(getattr(exc_info.value.orig, "diag", None), "constraint_name", None)


def run_sql(sql: str, **params) -> None:
    with SessionLocal() as db:
        db.execute(text(sql), params)
        db.commit()


def test_new_event_gets_safe_defaults(make_event) -> None:
    event = make_event()

    with SessionLocal() as db:
        stored = db.get(Event, event.id)

    assert stored.status == EventStatus.DRAFT
    assert stored.rejection_reason is None
    assert stored.published_at is None
    assert stored.created_at is not None
    assert stored.created_at.tzinfo is not None


@pytest.mark.parametrize("status", list(EventStatus))
def test_every_status_can_be_stored(make_event, status) -> None:
    assert make_event(status=status).status == status


def test_end_before_start_is_rejected(make_event) -> None:
    start = datetime.now(UTC) + timedelta(days=5)

    with pytest.raises(IntegrityError) as exc_info:
        make_event(start_datetime=start, end_datetime=start - timedelta(hours=1))

    assert violated(exc_info) == "ck_events_end_after_start"


def test_end_equal_to_start_is_rejected(make_event) -> None:
    start = datetime.now(UTC) + timedelta(days=5)

    with pytest.raises(IntegrityError) as exc_info:
        make_event(start_datetime=start, end_datetime=start)

    assert violated(exc_info) == "ck_events_end_after_start"


def test_unknown_status_is_rejected_by_the_database(make_event) -> None:
    event = make_event()

    with pytest.raises(IntegrityError) as exc_info:
        run_sql("UPDATE events SET status = 'archived' WHERE id = :id", id=event.id)

    assert violated(exc_info) == "ck_events_status_valid"


@pytest.mark.parametrize("reason", ["NULL", "''", "'   '"])
def test_rejected_without_a_real_reason_is_refused(make_event, reason) -> None:
    event = make_event()

    with pytest.raises(IntegrityError) as exc_info:
        run_sql(f"UPDATE events SET status = 'rejected', rejection_reason = {reason} WHERE id = :id", id=event.id)

    assert violated(exc_info) == "ck_events_rejection_reason_required"


def test_rejected_with_a_reason_is_accepted(make_event) -> None:
    event = make_event()

    run_sql("UPDATE events SET status = 'rejected', rejection_reason = 'Needs a venue' WHERE id = :id", id=event.id)


def test_published_without_published_at_is_refused(make_event) -> None:
    event = make_event()

    with pytest.raises(IntegrityError) as exc_info:
        run_sql("UPDATE events SET status = 'published' WHERE id = :id", id=event.id)

    assert violated(exc_info) == "ck_events_published_at_set"


def test_duplicate_slug_is_refused(make_event) -> None:
    make_event(slug="same-slug")

    with pytest.raises(IntegrityError) as exc_info:
        make_event(slug="same-slug")

    assert violated(exc_info) == "uq_events_slug"


def test_a_user_with_events_cannot_be_deleted(make_event) -> None:
    event = make_event()

    with pytest.raises(IntegrityError) as exc_info:
        with SessionLocal() as db:
            db.execute(delete(User).where(User.id == event.organizer_id))
            db.commit()

    assert violated(exc_info) == "fk_events_organizer_id_users"


def test_a_category_with_events_cannot_be_deleted(make_event) -> None:
    event = make_event()

    with pytest.raises(IntegrityError) as exc_info:
        with SessionLocal() as db:
            db.execute(delete(Category).where(Category.id == event.category_id))
            db.commit()

    assert violated(exc_info) == "fk_events_category_id_categories"


def test_deleting_a_reviewing_admin_keeps_the_event(make_event, make_user) -> None:
    admin = make_user("boss@example.com", role=UserRole.ADMIN)
    event = make_event(status=EventStatus.PUBLISHED, reviewed_by_id=admin.id)

    with SessionLocal() as db:
        db.execute(delete(User).where(User.id == admin.id))
        db.commit()

    with SessionLocal() as db:
        stored = db.scalar(select(Event).where(Event.id == event.id))
    assert stored is not None
    assert stored.reviewed_by_id is None


def test_updated_at_changes_when_the_orm_updates_a_row(make_event) -> None:
    event = make_event()

    with SessionLocal() as db:
        row = db.get(Event, event.id)
        row.title = "Renamed"
        db.commit()

    with SessionLocal() as db:
        assert db.get(Event, event.id).updated_at > event.created_at