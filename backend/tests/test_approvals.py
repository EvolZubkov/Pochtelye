import pytest

from tests.conftest import ADMIN_SUB, EDITOR_SUB, OTHER_EDITOR_SUB, USER_SUB

BLOCKS = [{"id": 1, "type": "text"}]


def _as(sub):
    return {"x-test-sub": sub}


def _enable(client, *subs):
    """Группа с включённым согласованием в аудитории по умолчанию."""
    audience = client.get("/api/admin/audiences", headers=_as(ADMIN_SUB)).json()["data"][0]["id"]
    group = client.post(
        "/api/admin/groups",
        json={"audienceId": audience, "name": "Согласуют", "features": {"approval": True}},
        headers=_as(ADMIN_SUB),
    ).json()["data"]["id"]
    for sub in subs:
        user_id = client.get("/api/me", headers=_as(sub)).json()["data"]["id"]
        client.patch(
            f"/api/admin/users/{user_id}", json={"groupId": group}, headers=_as(ADMIN_SUB)
        )


def _id(client, sub):
    return client.get("/api/me", headers=_as(sub)).json()["data"]["id"]


def _request(client, approver=EDITOR_SUB, sub=USER_SUB, **extra):
    body = {
        "approverId": _id(client, approver),
        "message": "Проверьте",
        "template": {"name": "Акция", "blocks": BLOCKS},
        **extra,
    }
    return client.post("/api/approvals", json=body, headers=_as(sub))


def _decide(client, approval_id, sub=EDITOR_SUB, **body):
    return client.post(
        f"/api/approvals/{approval_id}/decide",
        json={"status": "approved", **body},
        headers=_as(sub),
    )


def _counts(client, sub):
    return client.get("/api/approvals/counts", headers=_as(sub)).json()["data"]


def test_feature_is_off_until_group_enables_it(multi_client):
    response = multi_client.get("/api/approvals/approvers", headers=_as(USER_SUB))

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "feature_disabled"
    assert _request(multi_client).status_code == 403


def test_approvers_are_editors_of_the_same_audience(multi_client):
    _enable(multi_client, USER_SUB)

    found = multi_client.get("/api/approvals/approvers", headers=_as(USER_SUB)).json()["data"]

    ids = {a["id"] for a in found}
    assert ids == {_id(multi_client, EDITOR_SUB), _id(multi_client, OTHER_EDITOR_SUB)}


def test_cannot_pick_a_non_editor_as_approver(multi_client):
    _enable(multi_client, USER_SUB)

    response = _request(multi_client, approver=ADMIN_SUB)

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "approver_invalid"


def test_request_reaches_the_approver_who_can_read_and_edit_it(multi_client):
    _enable(multi_client, USER_SUB)
    created = _request(multi_client).json()["data"]
    url = f"/api/templates/{created['templateId']}"

    incoming = multi_client.get("/api/approvals?box=incoming", headers=_as(EDITOR_SUB)).json()
    read = multi_client.get(url, headers=_as(EDITOR_SUB))
    edit = multi_client.patch(
        url, json={"blocks": [], "name": "Подмена"}, headers=_as(EDITOR_SUB)
    )
    stranger = multi_client.get(url, headers=_as(OTHER_EDITOR_SUB))
    delete = multi_client.delete(url, headers=_as(EDITOR_SUB))

    assert [a["id"] for a in incoming["data"]] == [created["id"]]
    assert read.status_code == 200
    assert edit.status_code == 200
    assert (edit.json()["data"]["blocks"], edit.json()["data"]["name"]) == ([], "Акция")
    assert stranger.status_code == 404
    assert delete.status_code == 403
    assert _counts(multi_client, EDITOR_SUB)["incoming"] == 1


def test_access_closes_after_the_decision_and_requester_is_notified(multi_client):
    _enable(multi_client, USER_SUB)
    created = _request(multi_client).json()["data"]

    decided = _decide(multi_client, created["id"], status="rejected", comment="Поправьте тему")
    again = _decide(multi_client, created["id"])
    late = multi_client.get(f"/api/templates/{created['templateId']}", headers=_as(EDITOR_SUB))

    assert decided.json()["data"]["status"] == "rejected"
    assert decided.json()["data"]["comment"] == "Поправьте тему"
    assert again.status_code == 409
    assert late.status_code == 404
    assert _counts(multi_client, USER_SUB)["outgoing"] == 1

    multi_client.post("/api/approvals/seen", headers=_as(USER_SUB))

    assert _counts(multi_client, USER_SUB)["outgoing"] == 0
    outgoing = multi_client.get("/api/approvals?box=outgoing", headers=_as(USER_SUB)).json()
    assert outgoing["data"][0]["seen"] is True


@pytest.mark.parametrize("body", [{"status": "rejected"}, {"status": "pending"}])
def test_invalid_decisions_are_rejected(multi_client, body):
    _enable(multi_client, USER_SUB)
    created = _request(multi_client).json()["data"]

    assert _decide(multi_client, created["id"], **body).status_code == 422


def test_only_the_chosen_approver_decides(multi_client):
    _enable(multi_client, USER_SUB)
    created = _request(multi_client).json()["data"]

    assert _decide(multi_client, created["id"], sub=OTHER_EDITOR_SUB).status_code == 404
    assert _decide(multi_client, created["id"], sub=USER_SUB).status_code == 404
    assert _decide(multi_client, "nope").status_code == 404


def _notes(client, approval_id, notes, sub=EDITOR_SUB):
    return client.put(
        f"/api/approvals/{approval_id}/notes", json={"notes": notes}, headers=_as(sub)
    )


def test_notes_point_to_places_and_allow_rejecting_without_a_comment(multi_client):
    _enable(multi_client, USER_SUB)
    created = _request(multi_client).json()["data"]
    note = {"blockId": 1, "block": "Текст: Привет", "text": "Замените дату"}

    saved = _notes(multi_client, created["id"], [note])
    decided = _decide(multi_client, created["id"], status="rejected")
    late = _notes(multi_client, created["id"], [])
    seen_by_requester = multi_client.get(
        f"/api/approvals/{created['id']}", headers=_as(USER_SUB)
    ).json()["data"]

    assert saved.json()["data"]["notes"] == [note]
    assert decided.status_code == 200
    assert late.status_code == 409
    assert seen_by_requester["notes"] == [note]


def test_only_participants_read_and_only_approver_writes_notes(multi_client):
    _enable(multi_client, USER_SUB)
    created = _request(multi_client).json()["data"]
    url = f"/api/approvals/{created['id']}"

    assert multi_client.get(url, headers=_as(OTHER_EDITOR_SUB)).status_code == 404
    assert _notes(multi_client, created["id"], [], sub=USER_SUB).status_code == 404
    assert _notes(multi_client, created["id"], [{"text": ""}]).status_code == 422


def test_own_personal_template_is_approved_itself_and_edited_in_place(multi_client):
    _enable(multi_client, USER_SUB)
    mine = multi_client.post(
        "/api/templates", json={"name": "Моё", "blocks": []}, headers=_as(USER_SUB)
    ).json()["data"]["id"]

    created = _request(multi_client, templateId=mine).json()["data"]
    multi_client.patch(
        f"/api/templates/{mine}",
        json={"blocks": [{"id": 7, "type": "text"}]},
        headers=_as(EDITOR_SUB),
    )
    owner_view = multi_client.get(f"/api/templates/{mine}", headers=_as(USER_SUB)).json()["data"]

    assert created["templateId"] == mine
    assert owner_view["blocks"] == [{"id": 7, "type": "text"}]
    assert owner_view["name"] == "Акция"  # название, набранное в окне запроса


def test_someone_elses_template_id_makes_a_copy(multi_client):
    _enable(multi_client, USER_SUB)
    foreign = multi_client.post(
        "/api/templates", json={"name": "Чужое", "blocks": []}, headers=_as(EDITOR_SUB)
    ).json()["data"]["id"]

    created = _request(multi_client, templateId=foreign).json()["data"]

    assert created["templateId"] != foreign


def test_revision_returns_the_same_request_to_the_approver(multi_client):
    _enable(multi_client, USER_SUB)
    created = _request(multi_client).json()["data"]
    url = f"/api/templates/{created['templateId']}"

    empty = _decide(multi_client, created["id"], status="revision")
    returned = _decide(multi_client, created["id"], status="revision", comment="Дата")
    closed = multi_client.get(url, headers=_as(EDITOR_SUB))
    again = multi_client.post(
        f"/api/approvals/{created['id']}/resubmit", json={}, headers=_as(USER_SUB)
    )
    twice = multi_client.post(
        f"/api/approvals/{created['id']}/resubmit", json={}, headers=_as(USER_SUB)
    )
    reopened = multi_client.get(url, headers=_as(EDITOR_SUB))

    assert empty.status_code == 422
    assert returned.json()["data"]["status"] == "revision"
    assert closed.status_code == 404
    assert again.json()["data"]["id"] == created["id"]
    assert (again.json()["data"]["status"], again.json()["data"]["message"]) == (
        "pending",
        "Проверьте",
    )
    assert twice.status_code == 409
    assert reopened.status_code == 200
    outgoing = multi_client.get("/api/approvals?box=outgoing", headers=_as(USER_SUB)).json()
    assert len(outgoing["data"]) == 1


def test_only_requester_resubmits(multi_client):
    _enable(multi_client, USER_SUB)
    created = _request(multi_client).json()["data"]
    _decide(multi_client, created["id"], status="revision", comment="Дата")

    response = multi_client.post(
        f"/api/approvals/{created['id']}/resubmit", json={}, headers=_as(EDITOR_SUB)
    )

    assert response.status_code == 404


def test_counts_are_split_by_answer_and_cleared_per_category(multi_client):
    _enable(multi_client, USER_SUB)
    for status in ("approved", "revision", "rejected"):
        created = _request(multi_client).json()["data"]
        _decide(multi_client, created["id"], status=status, comment="x")

    before = _counts(multi_client, USER_SUB)
    multi_client.post("/api/approvals/seen?status=revision", headers=_as(USER_SUB))
    after = _counts(multi_client, USER_SUB)

    assert (before["approved"], before["revision"], before["rejected"]) == (1, 1, 1)
    assert (after["approved"], after["revision"], after["rejected"]) == (1, 0, 1)
    assert after["outgoing"] == 2
