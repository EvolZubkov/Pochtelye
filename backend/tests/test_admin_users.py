from tests.conftest import ADMIN_SUB, EDITOR_SUB, SUPER_SUB, USER_SUB


def _as(sub):
    return {"x-test-sub": sub}


def _create(client, email="new@rt.ru", **extra):
    return client.post("/api/admin/users", json={"email": email, **extra}, headers=_as(ADMIN_SUB))


def _my_id(client, sub):
    return client.get("/api/me", headers=_as(sub)).json()["data"]["id"]


def test_non_admin_cannot_use_admin_api(multi_client):
    for path in ("/api/admin/users", "/api/admin/audiences"):
        response = multi_client.get(path, headers=_as(EDITOR_SUB))
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "forbidden"


def test_admin_creates_invited_user_and_gets_one_time_code(multi_client):
    response = _create(multi_client, "Ivan@RT.ru", displayName="Иван", role="user")

    data = response.json()["data"]
    assert response.status_code == 201
    assert data["user"]["email"] == "ivan@rt.ru"
    assert data["user"]["status"] == "invited"
    assert data["user"]["role"] == "user"
    assert len(data["inviteCode"]) == 19  # XXXX-XXXX-XXXX-XXXX


def test_invite_code_is_not_stored_or_listed(multi_client):
    code = _create(multi_client).json()["data"]["inviteCode"]

    listing = multi_client.get("/api/admin/users", headers=_as(ADMIN_SUB)).text

    assert code not in listing
    assert "inviteHash" not in listing


def test_create_rejects_duplicate_and_bad_email(multi_client):
    assert _create(multi_client, "dup@rt.ru").status_code == 201

    duplicate = _create(multi_client, "DUP@rt.ru")
    bad = _create(multi_client, "not-an-email")

    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "email_taken"
    assert bad.status_code == 422


def test_create_with_unknown_audience_is_rejected(multi_client):
    response = _create(multi_client, audienceId="nope")

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "audience_not_found"


def test_list_users_has_pagination_meta_and_search(multi_client):
    _create(multi_client, "findme@rt.ru")

    body = multi_client.get(
        "/api/admin/users?search=findme&limit=10", headers=_as(ADMIN_SUB)
    ).json()

    assert [u["email"] for u in body["data"]] == ["findme@rt.ru"]
    assert body["meta"] == {"total": 1, "page": 1, "limit": 10}


def test_update_user_role_and_audience(multi_client):
    audiences = multi_client.get("/api/admin/audiences", headers=_as(ADMIN_SUB)).json()["data"]
    audience_id = audiences[0]["id"]
    user_id = _create(multi_client).json()["data"]["user"]["id"]

    response = multi_client.patch(
        f"/api/admin/users/{user_id}",
        json={"role": "editor", "audienceId": audience_id, "displayName": "Анна"},
        headers=_as(ADMIN_SUB),
    )

    data = response.json()["data"]
    expected = ("editor", audience_id, "Анна")
    assert (data["role"], data["audienceId"], data["displayName"]) == expected


def test_admin_cannot_demote_or_delete_self(multi_client):
    admin_id = _my_id(multi_client, ADMIN_SUB)

    demote = multi_client.patch(
        f"/api/admin/users/{admin_id}", json={"role": "user"}, headers=_as(ADMIN_SUB)
    )
    delete = multi_client.delete(f"/api/admin/users/{admin_id}", headers=_as(ADMIN_SUB))

    assert demote.status_code == 409
    assert delete.status_code == 409
    assert demote.json()["error"]["code"] == "cannot_modify_self"


def test_update_and_delete_unknown_user_is_404(multi_client):
    patch = multi_client.patch(
        "/api/admin/users/nope", json={"role": "user"}, headers=_as(ADMIN_SUB)
    )
    delete = multi_client.delete("/api/admin/users/nope", headers=_as(ADMIN_SUB))

    assert patch.status_code == 404
    assert delete.status_code == 404


def test_update_email_conflict_is_409(multi_client):
    _create(multi_client, "one@rt.ru")
    other = _create(multi_client, "two@rt.ru").json()["data"]["user"]["id"]

    response = multi_client.patch(
        f"/api/admin/users/{other}", json={"email": "one@rt.ru"}, headers=_as(ADMIN_SUB)
    )

    assert response.status_code == 409


def test_deleted_user_loses_access(multi_client):
    editor_id = _my_id(multi_client, EDITOR_SUB)

    deleted = multi_client.delete(f"/api/admin/users/{editor_id}", headers=_as(ADMIN_SUB))
    after = multi_client.get("/api/me", headers=_as(EDITOR_SUB))

    assert deleted.status_code == 200
    assert after.status_code == 403
    assert after.json()["error"]["code"] == "not_activated"


def test_reissue_invite_changes_code_only_for_invited(multi_client):
    created = _create(multi_client).json()["data"]
    user_id = created["user"]["id"]
    editor_id = _my_id(multi_client, EDITOR_SUB)

    again = multi_client.post(f"/api/admin/users/{user_id}/invite", headers=_as(ADMIN_SUB))
    active = multi_client.post(f"/api/admin/users/{editor_id}/invite", headers=_as(ADMIN_SUB))
    unknown = multi_client.post("/api/admin/users/nope/invite", headers=_as(ADMIN_SUB))

    assert again.json()["data"]["inviteCode"] != created["inviteCode"]
    assert active.status_code == 409
    assert unknown.status_code == 404


def test_null_role_or_email_is_ignored_not_a_server_error(multi_client):
    user_id = _create(multi_client).json()["data"]["user"]["id"]

    response = multi_client.patch(
        f"/api/admin/users/{user_id}",
        json={"role": None, "email": None, "displayName": "Имя"},
        headers=_as(ADMIN_SUB),
    )

    data = response.json()["data"]
    assert response.status_code == 200
    assert data["role"] == "user"
    assert data["email"] == "new@rt.ru"
    assert data["displayName"] == "Имя"


def _role_of(client, user_id):
    users = client.get("/api/admin/users?limit=200", headers=_as(SUPER_SUB)).json()["data"]
    return next(u["role"] for u in users if u["id"] == user_id)


def test_admin_creates_only_editors_and_users(multi_client):
    assert _create(multi_client, "e@rt.ru", role="editor").status_code == 201
    assert _create(multi_client, "u@rt.ru", role="user").status_code == 201
    for role in ("admin", "superuser"):
        response = _create(multi_client, f"{role}@rt.ru", role=role)
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "forbidden_role"


def test_superuser_creates_any_role(multi_client):
    for role in ("superuser", "admin", "editor", "user"):
        response = multi_client.post(
            "/api/admin/users", json={"email": f"new-{role}@rt.ru", "role": role},
            headers=_as(SUPER_SUB),
        )
        assert response.status_code == 201


def test_admin_cannot_promote_to_admin_or_touch_equal_or_higher(multi_client):
    editor_id = _my_id(multi_client, EDITOR_SUB)
    admin_id = _my_id(multi_client, ADMIN_SUB)
    super_id = _my_id(multi_client, SUPER_SUB)

    promote = multi_client.patch(
        f"/api/admin/users/{editor_id}", json={"role": "admin"}, headers=_as(ADMIN_SUB)
    )
    block_super = multi_client.delete(f"/api/admin/users/{super_id}", headers=_as(ADMIN_SUB))
    edit_super = multi_client.patch(
        f"/api/admin/users/{super_id}", json={"displayName": "x"}, headers=_as(ADMIN_SUB)
    )

    assert promote.status_code == 403
    assert promote.json()["error"]["code"] == "forbidden_role"
    assert block_super.status_code == 403
    assert edit_super.json()["error"]["code"] == "forbidden_user"
    assert _role_of(multi_client, editor_id) == "editor"
    assert admin_id


def test_admin_changes_and_blocks_lower_roles(multi_client):
    user_id = _my_id(multi_client, USER_SUB)
    editor_id = _my_id(multi_client, EDITOR_SUB)

    change = multi_client.patch(
        f"/api/admin/users/{user_id}", json={"role": "editor"}, headers=_as(ADMIN_SUB)
    )
    block = multi_client.delete(f"/api/admin/users/{editor_id}", headers=_as(ADMIN_SUB))

    assert change.status_code == 200
    assert block.status_code == 200


def test_superuser_manages_admins_but_not_own_role(multi_client):
    admin_id = _my_id(multi_client, ADMIN_SUB)
    super_id = _my_id(multi_client, SUPER_SUB)

    demote_admin = multi_client.patch(
        f"/api/admin/users/{admin_id}", json={"role": "editor"}, headers=_as(SUPER_SUB)
    )
    demote_self = multi_client.patch(
        f"/api/admin/users/{super_id}", json={"role": "admin"}, headers=_as(SUPER_SUB)
    )
    delete_self = multi_client.delete(f"/api/admin/users/{super_id}", headers=_as(SUPER_SUB))

    assert demote_admin.status_code == 200
    assert demote_self.status_code == 409
    assert delete_self.status_code == 409


def test_admin_cannot_reissue_invite_for_higher_role(multi_client):
    invited = multi_client.post(
        "/api/admin/users", json={"email": "s2@rt.ru", "role": "superuser"}, headers=_as(SUPER_SUB)
    ).json()["data"]["user"]["id"]

    response = multi_client.post(f"/api/admin/users/{invited}/invite", headers=_as(ADMIN_SUB))

    assert response.status_code == 403


def test_editor_and_user_cannot_use_admin_api(multi_client):
    for sub in (EDITOR_SUB, USER_SUB):
        assert multi_client.get("/api/admin/users", headers=_as(sub)).status_code == 403
