def _me(client):
    return client.get("/api/me").json()["data"]


def test_login_as_switches_role_and_back(dev_client):
    assert _me(dev_client)["role"] == "superuser"

    for role in ("admin", "editor", "user"):
        response = dev_client.post("/api/dev/as", json={"role": role})
        assert response.status_code == 200
        assert _me(dev_client)["role"] == role
        assert dev_client.get("/api/dev/state").json()["data"]["asRole"] == role

    dev_client.post("/api/dev/as", json={"role": None})
    assert _me(dev_client)["role"] == "superuser"


def test_login_as_reuses_the_test_user(dev_client, repository):
    dev_client.post("/api/dev/as", json={"role": "editor"})
    first = _me(dev_client)["id"]
    dev_client.post("/api/dev/as", json={"role": "editor"})

    assert _me(dev_client)["id"] == first


def test_forged_cookie_does_not_pick_someone_else(dev_client):
    dev_client.cookies.set("dev_as_sub", "00000000-0000-0000-0000-000000000009")

    assert _me(dev_client)["role"] == "superuser"


def test_state_ignores_unknown_cookie_role(dev_client):
    dev_client.cookies.set("dev_as_sub", "dev-as-root")

    assert dev_client.get("/api/dev/state").json()["data"]["asRole"] is None


def test_dev_router_absent_in_prod(prod_client):
    assert prod_client.post("/api/dev/as", json={"role": "admin"}).status_code in (404, 405)
