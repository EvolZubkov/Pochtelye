from datetime import UTC, datetime, timedelta

import pytest

from app.errors import AppError
from app.repository import Recipient, RecipientStatus, SendJob, SendKind, SendStatus, status_of
from app.send_rules import apply_edit, can_cancel, can_retry, cancel_job, retry_job

NOW = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
LATER = NOW + timedelta(days=1)


def job(*statuses: str) -> SendJob:
    recipients = tuple(
        Recipient(f"r{i}@rt.ru", RecipientStatus(status)) for i, status in enumerate(statuses)
    )
    return SendJob.build(
        id="1",
        sender_id="u1",
        kind=SendKind.BULK,
        subject="Тема",
        from_address="me@rt.ru",
        send_at=LATER,
        created_at=NOW,
        updated_at=NOW,
        recipients=recipients,
    )


def states(value: SendJob) -> list[str]:
    return [f"{r.email}:{r.status}" for r in value.recipients]


@pytest.mark.parametrize(
    ("statuses", "expected"),
    [
        (["pending", "pending"], SendStatus.SCHEDULED),
        (["sent", "pending"], SendStatus.SENDING),
        (["failed", "pending"], SendStatus.SENDING),
        (["sending", "canceled"], SendStatus.SENDING),
        (["sent", "failed"], SendStatus.FAILED),
        (["sent", "canceled"], SendStatus.SENT),
        (["canceled", "canceled"], SendStatus.CANCELED),
    ],
)
def test_status_follows_recipients(statuses, expected):
    assert status_of(job(*statuses).recipients) == expected


def test_build_counts_recipients():
    value = job("sent", "pending", "failed")

    assert (value.recipient_count, value.sent_count, value.pending_count) == (3, 1, 1)


def test_scheduled_send_can_be_edited_completely():
    edited = apply_edit(
        job("pending"),
        NOW,
        subject="  Новая  ",
        send_at=LATER + timedelta(hours=1),
        recipients=["new@rt.ru"],
    )

    assert edited.subject == "Новая"
    assert edited.send_at == LATER + timedelta(hours=1)
    assert states(edited) == ["new@rt.ru:pending"]


def test_started_send_changes_only_unsent_recipients():
    edited = apply_edit(job("sent", "pending"), NOW, recipients=["r0@rt.ru", "x@rt.ru"])

    assert states(edited) == ["r0@rt.ru:sent", "x@rt.ru:pending"]
    assert edited.recipient_count == 2


@pytest.mark.parametrize(
    ("code", "source", "changes"),
    [
        ("not_editable", job("sent"), {"recipients": ["a@rt.ru"]}),
        ("not_editable", job("sent", "pending"), {"subject": "x"}),
        ("not_editable", job("sent", "pending"), {"send_at": LATER}),
        ("subject_required", job("pending"), {"subject": "  "}),
        ("time_in_past", job("pending"), {"send_at": NOW - timedelta(minutes=1)}),
        ("recipients_required", job("pending"), {"recipients": []}),
    ],
)
def test_rejected_changes(code, source, changes):
    with pytest.raises(AppError) as error:
        apply_edit(source, NOW, **changes)

    assert error.value.code == code


def test_cancel_stops_only_what_has_not_started_and_records_who():
    canceled = cancel_job(job("sent", "sending", "pending"), "u1", NOW)

    assert [r.status for r in canceled.recipients] == ["sent", "sending", "canceled"]
    assert (canceled.canceled_by, canceled.canceled_at) == ("u1", NOW)
    assert not can_cancel(canceled)


def test_finished_send_cannot_be_canceled():
    with pytest.raises(AppError):
        cancel_job(job("sent"), "u1", NOW)


def test_retry_queues_failed_recipients_again_without_the_error():
    failed = job("sent", "failed")

    retried = retry_job(failed, NOW)

    assert can_retry(failed)
    assert retried.send_at == NOW
    assert retried.recipients[1] == Recipient("r1@rt.ru", RecipientStatus.PENDING)
    assert retried.status == SendStatus.SENDING


def test_only_a_failed_send_can_be_retried():
    with pytest.raises(AppError):
        retry_job(job("pending"), NOW)
