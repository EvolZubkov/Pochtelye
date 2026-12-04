import pytest

from tests.conftest import ADMIN_SUB, EDITOR_SUB, OTHER_EDITOR_SUB, USER_SUB

BLOCKS = [{"id": 1, "type": "text"}]


def _as(sub: str) -> dict:
    return {"x-test-sub": sub}


def _create(client, sub: str, **body):
    payload = {"name": "Шаблон", "blocks": BLOCKS, **body}
    return client.post("/api/templates", json=payload, headers=_as(sub))


def test_editor_creates_personal_template_in_camel_case(multi_client):
    response = _create(multi_client, EDITOR_SUB, category="HR")

    assert response.status_code == 201
    data = response.json()["data"]
    assert data["scope"] == "personal"
    assert data["ownerSub"] == EDITOR_SUB
    assert data["blocks"] == BLOCKS
    assert "createdAt" in data


def test_user_creates_personal_but_not_shared(multi_client):
    personal = _create(multi_client, USER_SUB)
    shared = _create(multi_client, USER_SUB, scope="shared")

    assert personal.status_code == 201
    assert shared.status_code == 403
    assert shared.json()["error"]["code"] == "forbidden"


def test_editor_and_above_create_shared_but_user_does_not(multi_client):
    assert _create(multi_client, USER_SUB, scope="shared").status_code == 403
    assert _create(multi_client, EDITOR_SUB, scope="shared").status_code == 201
    assert _create(multi_client, ADMIN_SUB, scope="shared").status_code == 201


def test_editor_cannot_change_shared_for_everyone_unless_author(multi_client):
    foreign = _create(multi_client, ADMIN_SUB, scope="shared").json()["data"]["id"]
    own = _create(multi_client, EDITOR_SUB, scope="shared").json()["data"]["id"]

    mine = multi_client.patch(f"/api/templates/{own}", json={"name": "x"}, headers=_as(EDITOR_SUB))
    other = multi_client.patch(
        f"/api/templates/{foreign}", json={"name": "x"}, headers=_as(EDITOR_SUB)
    )
    removed = multi_client.delete(f"/api/templates/{own}", headers=_as(EDITOR_SUB))

    assert mine.status_code == 200
    assert other.status_code == 403
    assert removed.status_code == 200


def _audience(client, name):
    body = {"name": name, "profile": {"name": name, "blocks": {"text": {"enabled": True}}}}
    return client.post("/api/admin/audiences", json=body, headers=_as(ADMIN_SUB)).json()["data"][
        "id"
    ]


def _put_in_audience(client, sub, audience_id):
    users = client.get("/api/admin/users?limit=200", headers=_as(ADMIN_SUB)).json()["data"]
    user_id = next(u["id"] for u in users if u["sub"] == sub)
    client.patch(
        f"/api/admin/users/{user_id}", json={"audienceId": audience_id}, headers=_as(ADMIN_SUB)
    )


def _names(client, sub):
    return {t["id"] for t in client.get("/api/templates", headers=_as(sub)).json()["data"]}


def test_shared_template_is_visible_only_to_its_audiences(multi_client):
    b2c = _audience(multi_client, "B2C")
    b2b = _audience(multi_client, "B2B")
    _put_in_audience(multi_client, EDITOR_SUB, b2c)
    _put_in_audience(multi_client, OTHER_EDITOR_SUB, b2b)
    only_b2c = _create(multi_client, ADMIN_SUB, scope="shared", audienceIds=[b2c]).json()["data"]
    everyone = _create(multi_client, ADMIN_SUB, scope="shared").json()["data"]

    assert {only_b2c["id"], everyone["id"]} <= _names(multi_client, EDITOR_SUB)
    assert only_b2c["id"] not in _names(multi_client, OTHER_EDITOR_SUB)
    assert everyone["id"] in _names(multi_client, OTHER_EDITOR_SUB)
    assert (
        multi_client.get(
            f"/api/templates/{only_b2c['id']}", headers=_as(OTHER_EDITOR_SUB)
        ).status_code
        == 404
    )
    assert only_b2c["id"] in _names(multi_client, ADMIN_SUB)


def test_editor_edits_templates_of_own_audience_only(multi_client):
    b2c = _audience(multi_client, "B2C")
    b2b = _audience(multi_client, "B2B")
    _put_in_audience(multi_client, EDITOR_SUB, b2c)
    _put_in_audience(multi_client, OTHER_EDITOR_SUB, b2b)
    theirs = _create(multi_client, ADMIN_SUB, scope="shared", audienceIds=[b2c]).json()["data"]

    own_audience = multi_client.patch(
        f"/api/templates/{theirs['id']}", json={"name": "x"}, headers=_as(EDITOR_SUB)
    )
    other_audience = multi_client.patch(
        f"/api/templates/{theirs['id']}", json={"name": "x"}, headers=_as(OTHER_EDITOR_SUB)
    )

    assert own_audience.status_code == 200
    assert other_audience.status_code == 404  # чужой аудитории шаблон не виден вовсе


def test_editor_creates_shared_only_for_own_audience(multi_client):
    b2c = _audience(multi_client, "B2C")
    b2b = _audience(multi_client, "B2B")
    _put_in_audience(multi_client, EDITOR_SUB, b2c)

    default = _create(multi_client, EDITOR_SUB, scope="shared")
    foreign = _create(multi_client, EDITOR_SUB, scope="shared", audienceIds=[b2b])
    explicit = _create(multi_client, EDITOR_SUB, scope="shared", audienceIds=[b2c])

    assert default.json()["data"]["audienceIds"] == [b2c]
    assert foreign.status_code == 403
    assert foreign.json()["error"]["code"] == "forbidden_audience"
    assert explicit.status_code == 201


def test_editor_cannot_widen_template_to_everyone(multi_client):
    b2c = _audience(multi_client, "B2C")
    _put_in_audience(multi_client, EDITOR_SUB, b2c)
    own = _create(multi_client, EDITOR_SUB, scope="shared").json()["data"]["id"]

    response = multi_client.patch(
        f"/api/templates/{own}", json={"audienceIds": []}, headers=_as(EDITOR_SUB)
    )

    assert response.status_code == 200
    assert response.json()["data"]["audienceIds"] == [b2c]


def test_admin_sets_audiences_and_unknown_one_is_404(multi_client):
    b2c = _audience(multi_client, "B2C")
    template = _create(multi_client, ADMIN_SUB, scope="shared").json()["data"]["id"]

    changed = multi_client.patch(
        f"/api/templates/{template}", json={"audienceIds": [b2c]}, headers=_as(ADMIN_SUB)
    )
    unknown = multi_client.patch(
        f"/api/templates/{template}", json={"audienceIds": ["nope"]}, headers=_as(ADMIN_SUB)
    )
    personal = _create(multi_client, USER_SUB, audienceIds=[b2c]).json()["data"]

    assert changed.json()["data"]["audienceIds"] == [b2c]
    assert unknown.status_code == 404
    assert personal["audienceIds"] == []


def test_personal_template_is_hidden_from_others(multi_client):
    template_id = _create(multi_client, EDITOR_SUB).json()["data"]["id"]

    other = multi_client.get(f"/api/templates/{template_id}", headers=_as(OTHER_EDITOR_SUB))
    owner = multi_client.get(f"/api/templates/{template_id}", headers=_as(EDITOR_SUB))

    assert other.status_code == 404
    assert other.json()["error"]["code"] == "template_not_found"
    assert owner.status_code == 200


def test_list_shows_shared_and_own_with_pagination_meta(multi_client):
    _create(multi_client, ADMIN_SUB, scope="shared", name="Общий")
    _create(multi_client, EDITOR_SUB, name="Мой")
    _create(multi_client, OTHER_EDITOR_SUB, name="Чужой")

    body = multi_client.get("/api/templates", headers=_as(EDITOR_SUB)).json()

    assert [t["name"] for t in body["data"]] == ["Мой", "Общий"]
    assert body["meta"] == {"total": 2, "page": 1, "limit": 50}
    assert "blocks" not in body["data"][0]


def test_list_filters_by_scope_and_paginates(multi_client):
    for i in range(3):
        _create(multi_client, EDITOR_SUB, name=f"T{i}")
    _create(multi_client, ADMIN_SUB, scope="shared", name="S")

    page = multi_client.get(
        "/api/templates?scope=personal&limit=2&page=2", headers=_as(EDITOR_SUB)
    ).json()

    assert [t["name"] for t in page["data"]] == ["T2"]
    assert page["meta"]["total"] == 3


def test_owner_updates_only_given_fields(multi_client):
    template_id = _create(multi_client, EDITOR_SUB, category="HR").json()["data"]["id"]

    response = multi_client.patch(
        f"/api/templates/{template_id}", json={"name": "Новое"}, headers=_as(EDITOR_SUB)
    )

    data = response.json()["data"]
    assert data["name"] == "Новое"
    assert data["category"] == "HR"
    assert data["blocks"] == BLOCKS


def test_editor_cannot_modify_shared(multi_client):
    template_id = _create(multi_client, ADMIN_SUB, scope="shared").json()["data"]["id"]

    patch = multi_client.patch(
        f"/api/templates/{template_id}", json={"name": "x"}, headers=_as(EDITOR_SUB)
    )
    delete = multi_client.delete(f"/api/templates/{template_id}", headers=_as(EDITOR_SUB))

    assert patch.status_code == 403
    assert delete.status_code == 403


def test_admin_modifies_shared_but_not_foreign_personal(multi_client):
    shared_id = _create(multi_client, ADMIN_SUB, scope="shared").json()["data"]["id"]
    personal_id = _create(multi_client, EDITOR_SUB).json()["data"]["id"]

    shared = multi_client.patch(
        f"/api/templates/{shared_id}", json={"name": "y"}, headers=_as(ADMIN_SUB)
    )
    foreign = multi_client.patch(
        f"/api/templates/{personal_id}", json={"name": "y"}, headers=_as(ADMIN_SUB)
    )

    assert shared.status_code == 200
    assert foreign.status_code == 404


def test_delete_is_soft_and_removes_from_list(multi_client):
    template_id = _create(multi_client, EDITOR_SUB).json()["data"]["id"]

    deleted = multi_client.delete(f"/api/templates/{template_id}", headers=_as(EDITOR_SUB))
    again = multi_client.get(f"/api/templates/{template_id}", headers=_as(EDITOR_SUB))

    assert deleted.json()["data"] == {"id": template_id}
    assert again.status_code == 404
    assert multi_client.get("/api/templates", headers=_as(EDITOR_SUB)).json()["meta"]["total"] == 0


@pytest.mark.parametrize(
    "body",
    [
        {"name": ""},
        {"name": "x" * 201},
        {"name": "ok", "scope": "weird"},
        {"name": "ok", "blocks": "no"},
    ],
)
def test_create_validates_input(multi_client, body):
    response = multi_client.post("/api/templates", json=body, headers=_as(EDITOR_SUB))

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


def test_dev_user_is_superuser_created_on_first_request(dev_client, repository):
    me = dev_client.get("/api/me").json()

    assert me["data"]["role"] == "superuser"
    assert repository.list_users(1, 10).total == 1


def test_dev_user_is_repromoted_if_demoted(dev_client, repository):
    me = dev_client.get("/api/me").json()["data"]
    repository.update_user(me["id"], {"role": "user"})

    assert dev_client.get("/api/me").json()["data"]["role"] == "superuser"


def test_unknown_sub_gets_no_access_in_prod(multi_client):
    response = multi_client.get("/api/me", headers=_as("stranger"))

    assert response.status_code == 403


def test_update_and_delete_unknown_template_is_404(multi_client):
    patch = multi_client.patch("/api/templates/nope", json={"name": "x"}, headers=_as(ADMIN_SUB))
    delete = multi_client.delete("/api/templates/nope", headers=_as(ADMIN_SUB))

    assert patch.status_code == 404
    assert delete.status_code == 404


@pytest.mark.parametrize(
    "preview",
    ["javascript:alert(1)", "https://evil.example/x.png", "data:text/html;base64,AAAA", "<svg/>"],
)
def test_preview_must_be_an_image_data_url(multi_client, preview):
    response = _create(multi_client, EDITOR_SUB, preview=preview)

    assert response.status_code == 422


def test_image_data_url_preview_is_accepted(multi_client):
    response = _create(multi_client, EDITOR_SUB, preview="data:image/png;base64,iVBORw0KGgo=")

    assert response.status_code == 201


def test_editor_cannot_take_a_shared_template_from_other_audiences(multi_client):
    b2c = _audience(multi_client, "B2C")
    b2b = _audience(multi_client, "B2B")
    _put_in_audience(multi_client, EDITOR_SUB, b2c)
    both = _create(multi_client, ADMIN_SUB, scope="shared", audienceIds=[b2c, b2b]).json()["data"]

    response = multi_client.patch(
        f"/api/templates/{both['id']}",
        json={"name": "Новое", "audienceIds": [b2c]},
        headers=_as(EDITOR_SUB),
    )

    assert response.json()["data"]["name"] == "Новое"
    assert sorted(response.json()["data"]["audienceIds"]) == sorted([b2c, b2b])


def test_change_of_an_outdated_version_is_refused(multi_client):
    created = _create(multi_client, USER_SUB).json()["data"]
    url = f"/api/templates/{created['id']}"
    first = multi_client.patch(url, json={"name": "Свежее"}, headers=_as(USER_SUB)).json()["data"]

    stale = multi_client.patch(
        url,
        json={"name": "Старое", "expectedUpdatedAt": created["updatedAt"]},
        headers=_as(USER_SUB),
    )
    fresh = multi_client.patch(
        url,
        json={"name": "Дальше", "expectedUpdatedAt": first["updatedAt"]},
        headers=_as(USER_SUB),
    )

    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "template_changed"
    assert fresh.json()["data"]["name"] == "Дальше"


def test_me_reports_the_audience_the_api_judges_by(multi_client):
    default = multi_client.get("/api/me", headers=_as(EDITOR_SUB)).json()["data"]["audienceId"]
    b2c = _audience(multi_client, "B2C")
    _put_in_audience(multi_client, EDITOR_SUB, b2c)

    moved = multi_client.get("/api/me", headers=_as(EDITOR_SUB)).json()["data"]["audienceId"]

    assert default is not None
    assert moved == b2c


def test_template_remembers_who_saved_it_last(multi_client):
    created = _create(multi_client, EDITOR_SUB).json()["data"]
    assert created["updatedBy"] == EDITOR_SUB

    response = multi_client.patch(
        f"/api/templates/{created['id']}", json={"name": "Правка"}, headers=_as(EDITOR_SUB)
    )

    assert response.json()["data"]["updatedBy"] == EDITOR_SUB


def test_a_stale_save_is_refused_by_the_repository_too(repository):
    from app.repository import NewTemplate, StaleVersionError, TemplateScope

    made = repository.create_template(
        NewTemplate("s1", TemplateScope.PERSONAL, "Т", "", ({"id": 1},))
    )
    repository.update_template(made.id, {"name": "Первая правка", "updated_by": "s2"})

    with pytest.raises(StaleVersionError):
        repository.update_template(made.id, {"name": "Вторая"}, expected_updated_at=made.updated_at)
    fresh = repository.get_template(made.id)
    saved = repository.update_template(
        made.id, {"name": "Третья"}, expected_updated_at=fresh.updated_at
    )

    assert saved.name == "Третья"
    assert saved.updated_by == "s2"


def test_saving_blocks_without_a_version_is_refused(multi_client):
    template_id = _create(multi_client, EDITOR_SUB).json()["data"]["id"]

    response = multi_client.patch(
        f"/api/templates/{template_id}", json={"blocks": []}, headers=_as(EDITOR_SUB)
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "version_required"


def test_saving_over_a_newer_version_is_a_conflict(multi_client):
    created = _create(multi_client, EDITOR_SUB).json()["data"]
    url = f"/api/templates/{created['id']}"
    first = {"blocks": [{"id": 2}], "expectedUpdatedAt": created["updatedAt"]}
    multi_client.patch(url, json=first, headers=_as(EDITOR_SUB))

    late = multi_client.patch(
        url,
        json={"blocks": [{"id": 3}], "expectedUpdatedAt": created["updatedAt"]},
        headers=_as(EDITOR_SUB),
    )

    assert late.status_code == 409
    assert late.json()["error"]["code"] == "template_changed"
    assert multi_client.get(url, headers=_as(EDITOR_SUB)).json()["data"]["blocks"] == [{"id": 2}]
