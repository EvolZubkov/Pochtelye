from datetime import datetime

from sqlalchemy import func, select, update

from app.repository.approvals_base import (
    Approval,
    ApprovalBox,
    ApprovalCounts,
    ApprovalStatus,
    NewApproval,
)
from app.repository.convert import as_utc, required_utc
from app.repository.models import ApprovalRow


def to_approval(row: ApprovalRow) -> Approval:
    return Approval(
        id=row.id,
        template_id=row.template_id,
        template_name=row.template_name,
        requester_id=row.requester_id,
        approver_id=row.approver_id,
        message=row.message,
        status=ApprovalStatus(row.status),
        comment=row.comment,
        created_at=required_utc(row.created_at),
        decided_at=as_utc(row.decided_at),
        seen_at=as_utc(row.seen_at),
        notes=tuple(row.notes or ()),
    )


class ApprovalsMixin:
    def create_approval(self, new: NewApproval) -> Approval:
        with self._sessions.begin() as session:
            row = ApprovalRow(
                template_id=new.template_id,
                template_name=new.template_name,
                requester_id=new.requester_id,
                approver_id=new.approver_id,
                message=new.message,
                status=ApprovalStatus.PENDING.value,
                comment="",
            )
            session.add(row)
            session.flush()
            return to_approval(row)

    def get_approval(self, approval_id: str) -> Approval | None:
        with self._sessions() as session:
            row = session.get(ApprovalRow, approval_id)
            return to_approval(row) if row else None

    def list_approvals(self, user_id: str, box: ApprovalBox) -> tuple[Approval, ...]:
        column = (
            ApprovalRow.approver_id if box == ApprovalBox.INCOMING else ApprovalRow.requester_id
        )
        with self._sessions() as session:
            rows = session.scalars(
                select(ApprovalRow)
                .where(column == user_id)
                .order_by(ApprovalRow.created_at.desc(), ApprovalRow.id)
            ).all()
            return tuple(to_approval(r) for r in rows)

    def decide_approval(
        self, approval_id: str, status: ApprovalStatus, comment: str, now: datetime
    ) -> Approval | None:
        with self._sessions.begin() as session:
            changed = session.execute(
                update(ApprovalRow)
                .where(
                    ApprovalRow.id == approval_id,
                    ApprovalRow.status == ApprovalStatus.PENDING.value,
                )
                .values(status=status.value, comment=comment, decided_at=now)
            )
            if changed.rowcount != 1:
                return None
            return to_approval(session.get(ApprovalRow, approval_id))

    def set_approval_notes(self, approval_id: str, notes: tuple[dict, ...]) -> Approval | None:
        with self._sessions.begin() as session:
            row = session.get(ApprovalRow, approval_id)
            if row is None or row.status != ApprovalStatus.PENDING.value:
                return None
            row.notes = list(notes)
            return to_approval(row)

    def see_approvals(
        self, requester_id: str, now: datetime, status: ApprovalStatus | None = None
    ) -> None:
        conditions = [
            ApprovalRow.requester_id == requester_id,
            ApprovalRow.status != ApprovalStatus.PENDING.value,
            ApprovalRow.seen_at.is_(None),
        ]
        if status is not None:
            conditions.append(ApprovalRow.status == status.value)
        with self._sessions.begin() as session:
            session.execute(update(ApprovalRow).where(*conditions).values(seen_at=now))

    def reopen_approval(self, approval_id: str, message: str) -> Approval | None:
        with self._sessions.begin() as session:
            row = session.get(ApprovalRow, approval_id)
            if row is None or row.status != ApprovalStatus.REVISION.value:
                return None
            row.status = ApprovalStatus.PENDING.value
            row.message = message
            row.comment = ""
            row.decided_at = None
            row.seen_at = None
            return to_approval(row)

    def withdraw_approval(self, approval_id: str, now: datetime) -> Approval | None:
        with self._sessions.begin() as session:
            changed = session.execute(
                update(ApprovalRow)
                .where(
                    ApprovalRow.id == approval_id,
                    ApprovalRow.status.in_(
                        (ApprovalStatus.PENDING.value, ApprovalStatus.REVISION.value)
                    ),
                )
                .values(status=ApprovalStatus.WITHDRAWN.value, decided_at=now, seen_at=now)
            )
            if changed.rowcount != 1:
                return None
            return to_approval(session.get(ApprovalRow, approval_id))

    def has_pending_approval(self, template_id: str, approver_id: str) -> bool:
        with self._sessions() as session:
            return (
                session.scalar(
                    select(func.count())
                    .select_from(ApprovalRow)
                    .where(
                        ApprovalRow.template_id == template_id,
                        ApprovalRow.approver_id == approver_id,
                        ApprovalRow.status == ApprovalStatus.PENDING.value,
                    )
                )
                > 0
            )

    def approval_counts(self, user_id: str) -> ApprovalCounts:
        pending = ApprovalRow.status == ApprovalStatus.PENDING.value
        with self._sessions() as session:
            incoming = session.scalar(
                select(func.count())
                .select_from(ApprovalRow)
                .where(ApprovalRow.approver_id == user_id, pending)
            )
            unseen = session.execute(
                select(ApprovalRow.status, func.count())
                .where(
                    ApprovalRow.requester_id == user_id, ~pending, ApprovalRow.seen_at.is_(None)
                )
                .group_by(ApprovalRow.status)
            ).all()
        return ApprovalCounts(incoming or 0, **{status: count for status, count in unseen})
