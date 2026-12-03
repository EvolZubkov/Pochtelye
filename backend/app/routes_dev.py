"""Только для ENV=dev: войти тестовым пользователем нужной роли, чтобы увидеть её глазами.

Тестовые пользователи заводятся сами (dev-as-<роль>), кука dev_as_sub переключает вход
(см. DevIdentityProvider). В проде этот роутер не подключается вообще.
"""

from fastapi import APIRouter, Depends, Request, Response

from app.deps import get_repository
from app.envelope import CamelModel, Envelope, ok
from app.identity import DEV_AS_COOKIE, DEV_AS_PREFIX
from app.repository import NewUser, Repository, Role

router = APIRouter(prefix="/api/dev")

ROLE_TITLES = {
    Role.SUPERUSER: "суперпользователь",
    Role.ADMIN: "администратор",
    Role.EDITOR: "редактор",
    Role.USER: "пользователь",
}


class LoginAs(CamelModel):
    role: Role | None = None  # None: вернуться к себе (суперпользователь dev-режима)


def _as_role(request: Request) -> Role | None:
    cookie = request.cookies.get(DEV_AS_COOKIE, "")
    name = cookie.removeprefix(DEV_AS_PREFIX)
    roles = {role.value: role for role in ROLE_TITLES}
    return roles.get(name) if cookie.startswith(DEV_AS_PREFIX) else None


@router.get("/state", response_model=Envelope)
def state(request: Request) -> dict:
    return ok({"roles": [r.value for r in ROLE_TITLES], "asRole": _as_role(request)})


@router.post("/as", response_model=Envelope)
def login_as(
    body: LoginAs, response: Response, repository: Repository = Depends(get_repository)
) -> dict:
    if body.role is None:
        response.delete_cookie(DEV_AS_COOKIE)
        return ok({"asRole": None})
    sub = f"{DEV_AS_PREFIX}{body.role.value}"
    if repository.get_user_by_sub(sub) is None:
        repository.create_user(
            NewUser(
                email=f"{sub}@example.local",
                role=body.role,
                display_name=f"Тест: {ROLE_TITLES[body.role]}",
                sub=sub,
            )
        )
    response.set_cookie(DEV_AS_COOKIE, sub, httponly=True, samesite="lax")
    return ok({"asRole": body.role})
