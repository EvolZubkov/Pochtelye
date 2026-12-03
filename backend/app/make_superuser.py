"""Назначает суперпользователя (только так он появляется в проде, docs/adr/0007).

Запуск из backend:
    .venv\Scripts\python -m app.make_superuser person@rt.ru

Если пользователя с такой почтой нет, заводится приглашение: код вводится при первом входе.
Если он есть, ему выдаётся роль суперпользователя. Хранилище то же, что у приложения.
"""

import sys
from datetime import UTC, datetime

from app import invites
from app.config import Settings
from app.repository import DuplicateEmailError, NewUser, Repository, Role
from app.repository.factory import build_repository
from app.routes_admin import _check_email


def make_superuser(repository: Repository, email: str) -> tuple[str, str | None]:
    """Возвращает (id, код приглашения или None, если человек уже входил)."""
    address = _check_email(email)
    existing = next(
        (u for u in repository.list_users(1, 5, address).items if u.email == address), None
    )
    if existing is not None:
        updated = repository.update_user(existing.id, {"role": Role.SUPERUSER}) or existing
        return updated.id, None
    try:
        created = repository.create_user(NewUser(email=address, role=Role.SUPERUSER))
    except DuplicateEmailError as exc:  # гонка с параллельным созданием
        raise SystemExit(f"Почта {address} уже занята") from exc
    code = invites.generate_code()
    expires = invites.expires_at(datetime.now(UTC))
    repository.set_invite(created.id, invites.hash_code(code), expires)
    return created.id, code


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("Использование: python -m app.make_superuser person@rt.ru")
        return 2
    repository = build_repository(Settings())
    user_id, code = make_superuser(repository, argv[1])
    print(f"Суперпользователь: {user_id}")
    if code:
        print(f"Код приглашения (показывается один раз): {code}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
