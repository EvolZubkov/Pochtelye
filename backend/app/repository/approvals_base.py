"""Согласование шаблонов (ADR-0008): пользователь просит редактора аудитории проверить шаблон."""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Protocol


class ApprovalStatus(StrEnum):
    PENDING = "pending"
    REVISION = "revision"  # вернули на доработку: тот же запрос можно отправить снова
    APPROVED = "approved"
    REJECTED = "rejected"
    WITHDRAWN = "withdrawn"  # просящий отозвал запрос


class ApprovalBox(StrEnum):
    INCOMING = "incoming"  # где пользователь согласующий
    OUTGOING = "outgoing"  # где пользователь просящий


@dataclass(frozen=True)
class NewApproval:
    template_id: str
    template_name: str
    requester_id: str
    approver_id: str
    message: str


@dataclass(frozen=True)
class Approval:
    id: str
    template_id: str
    template_name: str
    requester_id: str
    approver_id: str
    message: str
    status: ApprovalStatus
    comment: str
    created_at: datetime
    decided_at: datetime | None
    seen_at: datetime | None  # когда просящий увидел решение
    # Замечания согласующего по местам письма: {blockId, block, text}; blockId None: в целом.
    notes: tuple[dict, ...] = ()


@dataclass(frozen=True)
class ApprovalCounts:
    incoming: int  # ждут решения пользователя
    # Решения по его запросам, которые он ещё не видел, по видам.
    approved: int = 0
    revision: int = 0
    rejected: int = 0

    @property
    def outgoing(self) -> int:
        return self.approved + self.revision + self.rejected


class ApprovalRepository(Protocol):
    def create_approval(self, new: NewApproval) -> Approval: ...

    def get_approval(self, approval_id: str) -> Approval | None: ...

    def list_approvals(self, user_id: str, box: ApprovalBox) -> tuple[Approval, ...]:
        """Свежие первыми."""
        ...

    def decide_approval(
        self, approval_id: str, status: ApprovalStatus, comment: str, now: datetime
    ) -> Approval | None:
        """Решение только по ожидающему запросу; None, если запроса нет или он уже решён."""
        ...

    def set_approval_notes(self, approval_id: str, notes: tuple[dict, ...]) -> Approval | None:
        """Заменяет замечания ожидающего запроса; None, если его нет или он решён."""
        ...

    def see_approvals(
        self, requester_id: str, now: datetime, status: ApprovalStatus | None = None
    ) -> None:
        """Отмечает увиденными решения по запросам пользователя (все или одного вида)."""
        ...

    def reopen_approval(self, approval_id: str, message: str) -> Approval | None:
        """Доработанное снова ждёт решения; None, если запрос не на доработке."""
        ...

    def withdraw_approval(self, approval_id: str, now: datetime) -> Approval | None:
        """Отзывает ждущий или возвращённый на доработку запрос; None, если он уже закрыт.
        Отозванное не считается новым ответом."""
        ...

    def has_pending_approval(self, template_id: str, approver_id: str) -> bool: ...

    def approval_counts(self, user_id: str) -> ApprovalCounts: ...
