from app.repository.base import (
    NewSend,
    SenderSummary,
    SendFilter,
    SendLogStatus,
    SendPage,
    SendRecord,
)
from app.repository.convert import as_utc
from app.repository.files.base import locked
from app.repository.files.store import decode_time, encode_time
from app.repository.models import new_id, utcnow


def to_record(record: dict) -> SendRecord:
    return SendRecord(
        id=record["id"],
        sender_id=record["sender_id"],
        sender_email=record["sender_email"],
        sent_at=decode_time(record["sent_at"]),
        subject=record["subject"],
        recipients=tuple(record["recipients"]),
        status=SendLogStatus(record["status"]),
        error_code=record["error_code"],
        template_id=record["template_id"],
    )


class SendLogFiles:
    def _matching_sends(self, flt: SendFilter) -> list[dict]:
        """Новые первыми, при равном времени по id."""
        since, before = as_utc(flt.date_from), as_utc(flt.date_to)

        def matches(record: dict) -> bool:
            sent_at = decode_time(record["sent_at"])
            return (
                (not flt.sender_id or record["sender_id"] == flt.sender_id)
                and (since is None or sent_at >= since)
                and (before is None or sent_at < before)
            )

        by_id = sorted(self._sendlog.find(matches), key=lambda r: r["id"])
        return sorted(by_id, key=lambda r: r["sent_at"], reverse=True)

    @locked
    def record_send(self, new: NewSend) -> SendRecord:
        record = {
            "id": new_id(),
            "sender_id": new.sender_id,
            "sender_email": new.sender_email,
            "sent_at": encode_time(utcnow()),
            "subject": new.subject,
            "recipients": list(new.recipients),
            "recipient_count": len(new.recipients),
            "status": new.status.value,
            "error_code": new.error_code,
            "template_id": new.template_id,
        }
        return to_record(self._sendlog.save(record))

    @locked
    def list_sends(self, page: int, limit: int, flt: SendFilter) -> SendPage:
        found = self._matching_sends(flt)
        start = (page - 1) * limit
        return SendPage(
            items=tuple(to_record(r) for r in found[start : start + limit]), total=len(found)
        )

    @locked
    def summarize_senders(self, flt: SendFilter) -> tuple[SenderSummary, ...]:
        by_sender: dict[str, list[dict]] = {}
        for record in self._matching_sends(flt):
            by_sender.setdefault(record["sender_id"], []).append(record)
        # Группы появляются в порядке последней отправки: записи уже отсортированы.
        return tuple(
            SenderSummary(
                sender_id=sender_id,
                sender_email=max(
                    (r["sender_email"] for r in rows if r["sender_email"]), default=None
                ),
                messages=len(rows),
                recipients=sum(r["recipient_count"] for r in rows),
                failed=sum(r["status"] == SendLogStatus.FAILED.value for r in rows),
                last_sent_at=decode_time(rows[0]["sent_at"]),
            )
            for sender_id, rows in by_sender.items()
        )
