from collections import Counter
from datetime import datetime

from app.repository.approvals_base import (
    Approval,
    ApprovalBox,
    ApprovalCounts,
    ApprovalStatus,
    NewApproval,
)
from app.repository.files.base import locked
from app.repository.files.store import decode_time, encode_time
from app.repository.models import new_id, utcnow


def to_approval(record: dict) -> Approval:
    return Approval(
        id=record["id"],
        template_id=record["template_id"],
        template_name=record["template_name"],
        requester_id=record["requester_id"],
        approver_id=record["approver_id"],
        message=record["message"],
        status=ApprovalStatus(record["status"]),
        comment=record["comment"],
        created_at=decode_time(record["created_at"]),
        decided_at=decode_time(record["decided_at"]),
        seen_at=decode_time(record["seen_at"]),
        notes=tuple(record.get("notes") or ()),
    )


class ApprovalsFiles:
    @locked
    def create_approval(self, new: NewApproval) -> Approval:
        record = {
            "id": new_id(),
            "template_id": new.template_id,
            "template_name": new.template_name,
            "requester_id": new.requester_id,
            "approver_id": new.approver_id,
            "message": new.message,
            "status": ApprovalStatus.PENDING.value,
            "comment": "",
            "notes": [],
            "created_at": encode_time(utcnow()),
            "decided_at": None,
            "seen_at": None,
            "deleted_at": None,
        }
        return to_approval(self._approvals.save(record))

    @locked
    def get_approval(self, approval_id: str) -> Approval | None:
        record = self._approvals.get(approval_id)
        return to_approval(record) if record else None

    @locked
    def list_approvals(self, user_id: str, box: ApprovalBox) -> tuple[Approval, ...]:
        key = "approver_id" if box == ApprovalBox.INCOMING else "requester_id"
        found = self._approvals.find(lambda r: r[key] == user_id)
        found = sorted(found, key=lambda r: (r["created_at"], r["id"]), reverse=True)
        return tuple(to_approval(r) for r in found)

    @locked
    def decide_approval(
        self, approval_id: str, status: ApprovalStatus, comment: str, now: datetime
    ) -> Approval | None:
        record = self._approvals.get(approval_id)
        if record is None or record["status"] != ApprovalStatus.PENDING.value:
            return None
        decided = {
            **record,
            "status": status.value,
            "comment": comment,
            "decided_at": encode_time(now),
        }
        return to_approval(self._approvals.save(decided))

    @locked
    def set_approval_notes(self, approval_id: str, notes: tuple[dict, ...]) -> Approval | None:
        record = self._approvals.get(approval_id)
        if record is None or record["status"] != ApprovalStatus.PENDING.value:
            return None
        return to_approval(self._approvals.save({**record, "notes": list(notes)}))

    @locked
    def reopen_approval(self, approval_id: str, message: str) -> Approval | None:
        record = self._approvals.get(approval_id)
        if record is None or record["status"] != ApprovalStatus.REVISION.value:
            return None
        reopened = {
            **record,
            "status": ApprovalStatus.PENDING.value,
            "message": message,
            "comment": "",
            "decided_at": None,
            "seen_at": None,
        }
        return to_approval(self._approvals.save(reopened))

    @locked
    def see_approvals(
        self, requester_id: str, now: datetime, status: ApprovalStatus | None = None
    ) -> None:
        unseen = self._approvals.find(
            lambda r: r["requester_id"] == requester_id
            and _unseen_decision(r)
            and (status is None or r["status"] == status.value)
        )
        for record in list(unseen):
            self._approvals.save({**record, "seen_at": encode_time(now)})

    @locked
    def withdraw_approval(self, approval_id: str, now: datetime) -> Approval | None:
        record = self._approvals.get(approval_id)
        open_statuses = (ApprovalStatus.PENDING.value, ApprovalStatus.REVISION.value)
        if record is None or record["status"] not in open_statuses:
            return None
        stamp = encode_time(now)
        withdrawn = {
            **record,
            "status": ApprovalStatus.WITHDRAWN.value,
            "decided_at": stamp,
            "seen_at": stamp,
        }
        return to_approval(self._approvals.save(withdrawn))

    @locked
    def has_pending_approval(self, template_id: str, approver_id: str) -> bool:
        return bool(
            list(
                self._approvals.find(
                    lambda r: r["template_id"] == template_id
                    and r["approver_id"] == approver_id
                    and r["status"] == ApprovalStatus.PENDING.value
                )
            )
        )

    @locked
    def approval_counts(self, user_id: str) -> ApprovalCounts:
        incoming = self._approvals.find(
            lambda r: r["approver_id"] == user_id and r["status"] == ApprovalStatus.PENDING.value
        )
        unseen = Counter(
            r["status"]
            for r in self._approvals.find(
                lambda r: r["requester_id"] == user_id and _unseen_decision(r)
            )
        )
        return ApprovalCounts(len(list(incoming)), **unseen)


def _unseen_decision(record: dict) -> bool:
    return record["status"] != ApprovalStatus.PENDING.value and record["seen_at"] is None
