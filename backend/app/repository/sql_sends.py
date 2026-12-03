from collections.abc import Callable

from sqlalchemy import func, select

from app.repository.convert import as_utc, required_utc
from app.repository.models import SendJobRow, utcnow
from app.repository.send_codec import decode_recipients, encode_recipients
from app.repository.sends_base import (
    NewSendJob,
    SendJob,
    SendJobFilter,
    SendJobPage,
    SendJobSummary,
    SendKind,
    SendStatus,
    search_text,
)


def _fields(row: SendJobRow) -> dict:
    return {
        "id": row.id,
        "sender_id": row.sender_id,
        "kind": SendKind(row.kind),
        "subject": row.subject,
        "from_address": row.from_address,
        "send_at": required_utc(row.send_at),
        "created_at": required_utc(row.created_at),
        "updated_at": required_utc(row.updated_at),
        "canceled_by": row.canceled_by,
        "canceled_at": as_utc(row.canceled_at),
    }


def _to_summary(row: SendJobRow) -> SendJobSummary:
    return SendJobSummary(
        **_fields(row),
        status=SendStatus(row.status),
        recipient_count=row.recipient_count,
        sent_count=row.sent_count,
        pending_count=row.pending_count,
    )


def _to_job(row: SendJobRow) -> SendJob:
    return SendJob.build(recipients=decode_recipients(row.recipients), **_fields(row))


def _write(row: SendJobRow, job: SendJob) -> None:
    row.subject = job.subject
    row.send_at = job.send_at
    row.canceled_by = job.canceled_by
    row.canceled_at = job.canceled_at
    row.recipients = encode_recipients(job.recipients)
    row.status = job.status.value
    row.recipient_count = job.recipient_count
    row.sent_count = job.sent_count
    row.pending_count = job.pending_count
    row.search_text = search_text(job.subject, job.recipients)


def _conditions(flt: SendJobFilter) -> list:
    conditions = []
    if flt.sender_id:
        conditions.append(SendJobRow.sender_id == flt.sender_id)
    if flt.date_from:
        conditions.append(SendJobRow.send_at >= flt.date_from)
    if flt.date_to:
        conditions.append(SendJobRow.send_at < flt.date_to)
    needle = flt.query.strip().casefold()
    if needle:
        conditions.append(SendJobRow.search_text.contains(needle, autoescape=True))
    return conditions


class SendJobsMixin:
    def create_send_job(self, new: NewSendJob) -> SendJob:
        now = utcnow()
        job = SendJob.build(
            id="",
            sender_id=new.sender_id,
            kind=new.kind,
            subject=new.subject,
            from_address=new.from_address,
            send_at=new.send_at,
            created_at=now,
            updated_at=now,
            recipients=new.recipients,
        )
        with self._sessions.begin() as session:
            row = SendJobRow(
                sender_id=job.sender_id,
                kind=job.kind.value,
                from_address=job.from_address,
                created_at=now,
                updated_at=now,
            )
            _write(row, job)
            session.add(row)
            session.flush()
            return _to_job(row)

    def get_send_job(self, job_id: str) -> SendJob | None:
        with self._sessions() as session:
            row = session.get(SendJobRow, job_id)
            return _to_job(row) if row else None

    def change_send_job(self, job_id: str, apply: Callable[[SendJob], SendJob]) -> SendJob | None:
        with self._sessions.begin() as session:
            row = session.get(SendJobRow, job_id, with_for_update=True)
            if row is None:
                return None
            _write(row, apply(_to_job(row)))
            row.updated_at = utcnow()
            return _to_job(row)

    def list_send_jobs(
        self,
        flt: SendJobFilter,
        statuses: tuple[SendStatus, ...],
        page: int,
        limit: int,
        ascending: bool,
    ) -> SendJobPage:
        conditions = _conditions(flt)
        selected = SendJobRow.status.in_([status.value for status in statuses])
        order = SendJobRow.send_at.asc() if ascending else SendJobRow.send_at.desc()
        with self._sessions() as session:
            counted = session.execute(
                select(SendJobRow.status, func.count())
                .where(*conditions)
                .group_by(SendJobRow.status)
            ).all()
            rows = session.scalars(
                select(SendJobRow)
                .where(*conditions, selected)
                .order_by(order, SendJobRow.id)
                .offset((page - 1) * limit)
                .limit(limit)
            ).all()
            counts = {SendStatus(status): count for status, count in counted}
            total = sum(counts.get(status, 0) for status in statuses)
            return SendJobPage(tuple(_to_summary(r) for r in rows), total, counts)

    def list_send_job_senders(self) -> tuple[str, ...]:
        with self._sessions() as session:
            return tuple(session.scalars(select(SendJobRow.sender_id).distinct()).all())
