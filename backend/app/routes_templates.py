import re
from typing import Annotated

import structlog
from fastapi import APIRouter, Depends, Query
from pydantic import Field, field_validator

from app import permissions
from app.access import Access, get_access
from app.approvers import is_reviewing
from app.block_sanitizer import clean_blocks
from app.config import Settings
from app.deps import get_current_user, get_repository, get_settings
from app.envelope import CamelModel, Envelope, ok
from app.errors import AppError
from app.repository import (
    NewTemplate,
    Repository,
    StaleVersionError,
    Template,
    TemplateScope,
    TemplateSummary,
    User,
)

router = APIRouter(prefix="/api/templates")
log = structlog.get_logger()

MAX_BLOCKS = 1000
PREVIEW_PATTERN = re.compile(r"^data:image/(png|jpeg|webp);base64,[A-Za-z0-9+/=]+$")
MAX_PREVIEW_CHARS = 700_000
DEFAULT_PAGE_SIZE = 50
MAX_PAGE_SIZE = 200
MAX_AUDIENCES = 100


def _image_data_url(value: str | None) -> str | None:
    """Миниатюра — только картинка-data URL: никаких внешних адресов и разметки."""
    if value is not None and not PREVIEW_PATTERN.match(value):
        raise ValueError("превью должно быть data:image (png, jpeg, webp)")
    return value


class TemplateSummaryDto(CamelModel):
    id: str
    name: str
    category: str
    scope: TemplateScope
    preview: str | None
    audience_ids: list[str]
    owner_sub: str
    #: Кто последним сохранил шаблон (sub): авторство правок.
    updated_by: str | None = None
    created_at: str
    updated_at: str


class TemplateDto(TemplateSummaryDto):
    blocks: list[dict]


class TemplateCreate(CamelModel):
    name: str = Field(min_length=1, max_length=200)
    category: str = Field(default="", max_length=100)
    scope: TemplateScope = TemplateScope.PERSONAL
    blocks: list[dict] = Field(default_factory=list, max_length=MAX_BLOCKS)
    preview: str | None = Field(default=None, max_length=MAX_PREVIEW_CHARS)
    audience_ids: list[str] = Field(default_factory=list, max_length=MAX_AUDIENCES)

    _preview = field_validator("preview")(_image_data_url)
    _blocks = field_validator("blocks")(clean_blocks)


class TemplateUpdate(CamelModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    category: str | None = Field(default=None, max_length=100)
    blocks: list[dict] | None = Field(default=None, max_length=MAX_BLOCKS)
    preview: str | None = Field(default=None, max_length=MAX_PREVIEW_CHARS)
    audience_ids: list[str] | None = Field(default=None, max_length=MAX_AUDIENCES)
    #: updatedAt версии, которую правили: если шаблон с тех пор изменили, правка отклоняется.
    expected_updated_at: str | None = Field(default=None, max_length=40)

    _preview = field_validator("preview")(_image_data_url)

    @field_validator("blocks")
    @classmethod
    def _blocks(cls, value: list[dict] | None) -> list[dict] | None:
        return clean_blocks(value) if value is not None else None


def _summary_dto(t: TemplateSummary) -> dict:
    return TemplateSummaryDto(
        id=t.id,
        name=t.name,
        category=t.category,
        scope=t.scope,
        preview=t.preview,
        audience_ids=list(t.audience_ids),
        owner_sub=t.owner_sub,
        updated_by=t.updated_by,
        created_at=t.created_at.isoformat(),
        updated_at=t.updated_at.isoformat(),
    ).model_dump(by_alias=True, mode="json")


def _full_dto(t: Template) -> dict:
    # Очистка и при выдаче: в хранилище могли остаться блоки, записанные раньше.
    return {**_summary_dto(t), "blocks": clean_blocks(list(t.blocks))}


def _audiences_for_shared(
    user: User, access: Access, repository: Repository, requested: list[str]
) -> tuple[str, ...]:
    """Аудитории общего шаблона: администратор выбирает любые, редактор только свою."""
    wanted = tuple(dict.fromkeys(requested))
    if user.role.is_manager:
        for audience_id in wanted:
            if repository.get_audience(audience_id) is None:
                raise AppError("audience_not_found", "Аудитория не найдена", 404)
        return wanted
    own = access.audience_id
    if own is None or any(audience_id != own for audience_id in wanted):
        raise AppError("forbidden_audience", "Шаблон можно отдать только своей аудитории", 403)
    return (own,)


def _load_readable(
    repository: Repository, user: User, access: Access, settings: Settings, template_id: str
) -> Template:
    template = repository.get_template(template_id)
    if template is None:
        raise permissions.not_found()
    readable = permissions.can_read_template(
        user, template, access.shared_categories, access.audience_scope
    )
    # Согласующему чужой личный шаблон открыт, пока его запрос ждёт решения.
    if not readable and not is_reviewing(user, template, repository, settings):
        raise permissions.not_found()
    return template


@router.get("", response_model=Envelope)
def list_templates(
    page: Annotated[int, Query(ge=1)] = 1,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = DEFAULT_PAGE_SIZE,
    scope: TemplateScope | None = None,
    user: User = Depends(get_current_user),
    access: Access = Depends(get_access),
    repository: Repository = Depends(get_repository),
) -> dict:
    result = repository.list_templates(
        user.sub, page, limit, scope, access.shared_categories, access.audience_scope
    )
    meta = {"total": result.total, "page": page, "limit": limit}
    return ok([_summary_dto(t) for t in result.items], meta)


@router.get("/{template_id}", response_model=Envelope)
def get_template(
    template_id: str,
    user: User = Depends(get_current_user),
    access: Access = Depends(get_access),
    repository: Repository = Depends(get_repository),
    settings: Settings = Depends(get_settings),
) -> dict:
    return ok(_full_dto(_load_readable(repository, user, access, settings, template_id)))


@router.post("", response_model=Envelope, status_code=201)
def create_template(
    body: TemplateCreate,
    user: User = Depends(get_current_user),
    access: Access = Depends(get_access),
    repository: Repository = Depends(get_repository),
) -> dict:
    permissions.require(permissions.can_create_template(user, body.scope))
    audience_ids = (
        _audiences_for_shared(user, access, repository, body.audience_ids)
        if body.scope == TemplateScope.SHARED
        else ()
    )
    created = repository.create_template(
        NewTemplate(
            owner_sub=user.sub,
            scope=body.scope,
            name=body.name,
            category=body.category,
            blocks=tuple(body.blocks),
            preview=body.preview,
            audience_ids=audience_ids,
        )
    )
    log.info("template_saved", template_id=created.id, sub=user.sub, action="create")
    return ok(_full_dto(created))


def _template_changed() -> AppError:
    return AppError("template_changed", "Шаблон уже изменили: откройте его заново", 409)


@router.patch("/{template_id}", response_model=Envelope)
def update_template(
    template_id: str,
    body: TemplateUpdate,
    user: User = Depends(get_current_user),
    access: Access = Depends(get_access),
    repository: Repository = Depends(get_repository),
    settings: Settings = Depends(get_settings),
) -> dict:
    existing = _load_readable(repository, user, access, settings, template_id)
    allowed = permissions.can_modify_template(user, existing, access.audience_id)
    approving = not allowed and is_reviewing(user, existing, repository, settings)
    permissions.require(allowed or approving)
    changes = body.model_dump(exclude_unset=True)
    expected = changes.pop("expected_updated_at", None)
    if expected is None and changes.get("blocks") is not None:
        # Без версии сохранение затёрло бы чужую правку или то, что согласующий уже просмотрел.
        raise AppError("version_required", "Откройте шаблон заново и сохраните ещё раз", 422)
    if expected is not None and expected != existing.updated_at.isoformat():
        raise _template_changed()
    if not user.role.is_manager:
        # Привязку меняет только администратор: редактор, правящий шаблон своей аудитории,
        # иначе отобрал бы его у остальных.
        changes.pop("audience_ids", None)
    if approving:
        # Согласующий правит само письмо, а не название и привязку чужого шаблона.
        changes = {k: v for k, v in changes.items() if k in ("blocks", "preview")}
    if changes.get("audience_ids") is None:
        changes.pop("audience_ids", None)
    elif existing.scope == TemplateScope.SHARED:
        changes["audience_ids"] = _audiences_for_shared(
            user, access, repository, changes["audience_ids"]
        )
    else:
        changes.pop("audience_ids")
    changes["updated_by"] = user.sub
    try:
        updated = repository.update_template(
            template_id,
            changes,
            expected_updated_at=existing.updated_at if expected is not None else None,
        )
    except StaleVersionError:
        raise _template_changed() from None
    if updated is None:
        raise permissions.not_found()
    log.info(
        "template_saved",
        template_id=template_id,
        sub=user.sub,
        action="approver_edit" if approving else "update",
        fields=sorted(k for k in changes if k != "updated_by"),
    )
    return ok(_full_dto(updated))


@router.delete("/{template_id}", response_model=Envelope)
def delete_template(
    template_id: str,
    user: User = Depends(get_current_user),
    access: Access = Depends(get_access),
    repository: Repository = Depends(get_repository),
    settings: Settings = Depends(get_settings),
) -> dict:
    existing = _load_readable(repository, user, access, settings, template_id)
    permissions.require(permissions.can_modify_template(user, existing, access.audience_id))
    if not repository.delete_template(template_id):
        raise permissions.not_found()
    log.info("template_saved", template_id=template_id, sub=user.sub, action="delete")
    return ok({"id": template_id})
