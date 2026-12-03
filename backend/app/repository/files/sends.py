from collections import Counter
from collections.abc import Callable

from app.repository.convert import as_utc
from app.repository.files.base import locked
from app.repository.files.store import decode_time, encode_time
from app.repository.models import new_id, utcnow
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


def _fields(record: dict) -> dict:
    return {
        "id": record["id"],
        "sender_id": record["sender_id"],
        "kind": SendKind(record["kind"]),
        "subject": record["subject"],
        "from_address": record["from_address"],
        "send_at": decode_time(record["send_at"]),
        "created_at": decode_time(record["created_at"]),
        "updated_at": decode_time(record["updated_at"]),
        "canceled_by": record["canceled_by"],
        "canceled_at": decode_time(record["canceled_at"]),
    }


def _to_summary(record: dict) -> SendJobSummary:
    return SendJobSummary(
        **_fields(record),
        status=SendStatus(record["status"]),
        recipient_count=record["recipient_count"],
        sent_count=record["sent_count"],
        pending_count=record["pending_count"],
    )


def _to_job(record: dict) -> SendJob:
    return SendJob.build(recipients=decode_recipients(record["recipients"]), **_fields(record))


def _content(job: SendJob) -> dict:
    return {
        "subject": job.subject,
        "send_at": encode_time(job.send_at),
        "canceled_by": job.canceled_by,
        "canceled_at": encode_time(job.canceled_at),
        "recipients": encode_recipients(job.recipients),
        "status": job.status.value,
        "recipient_count": job.recipient_count,
        "sent_count": job.sent_count,
        "pending_count": job.pending_count,
        "search_text": search_text(job.subject, job.recipients),
    }


class SendJobsFiles:
    @locked
    def create_send_job(self, new: NewSendJob) -> SendJob:
        now = utcnow()
        job = SendJob.build(
            id=new_id(),
            sender_id=new.sender_id,
            kind=new.kind,
            subject=new.subject,
            from_address=new.from_address,
            send_at=new.send_at,
            created_at=now,
            updated_at=now,
            recipients=new.recipients,
        )
        record = {
            "id": job.id,
            "sender_id": job.sender_id,
            "kind": job.kind.value,
            "from_address": job.from_address,
            "created_at": encode_time(now),
            "updated_at": encode_time(now),
            **_content(job),
        }
        return _to_job(self._sends.save(record))

    @locked
    def get_send_job(self, job_id: str) -> SendJob | None:
        record = self._sends.load(job_id)
        return _to_job(record) if record else None

    @locked
    def change_send_job(self, job_id: str, apply: Callable[[SendJob], SendJob]) -> SendJob | None:
        record = self._sends.load(job_id)
        if record is None:
            return None
        changed = apply(_to_job(record))
        updated = {**record, **_content(changed), "updated_at": encode_time(utcnow())}
        return _to_job(self._sends.save(updated))

    @locked
    def list_send_jobs(
        self,
        flt: SendJobFilter,
        statuses: tuple[SendStatus, ...],
        page: int,
        limit: int,
        ascending: bool,
    ) -> SendJobPage:
        since, before = as_utc(flt.date_from), as_utc(flt.date_to)
        needle = flt.query.strip().casefold()

        def matches(record: dict) -> bool:
            send_at = decode_time(record["send_at"])
            return (
                (not flt.sender_id or record["sender_id"] == flt.sender_id)
                and (since is None or send_at >= since)
                and (before is None or send_at < before)
                and needle in record["search_text"]
            )

        found = self._sends.find(matches)
        counts = Counter(SendStatus(r["status"]) for r in found)
        selected = sorted(
            (r for r in found if SendStatus(r["status"]) in statuses), key=lambda r: r["id"]
        )
        selected.sort(key=lambda r: r["send_at"], reverse=not ascending)
        start = (page - 1) * limit
        items = tuple(_to_summary(r) for r in selected[start : start + limit])
        return SendJobPage(items, len(selected), dict(counts))

    @locked
    def list_send_job_senders(self) -> tuple[str, ...]:
        return tuple({r["sender_id"] for r in self._sends.find()})
