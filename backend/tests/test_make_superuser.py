from app.make_superuser import make_superuser
from app.repository import NewUser, Role


def test_creates_invited_superuser_with_code(repository):
    user_id, code = make_superuser(repository, " Boss@RT.ru ")

    user = repository.get_user(user_id)
    assert (user.email, user.role, user.sub) == ("boss@rt.ru", Role.SUPERUSER, None)
    assert code and len(code) == 19


def test_promotes_existing_user_without_new_code(repository):
    existing = repository.create_user(NewUser(email="a@rt.ru", role=Role.USER, sub="s-1"))

    user_id, code = make_superuser(repository, "a@rt.ru")

    assert user_id == existing.id
    assert code is None
    assert repository.get_user(user_id).role == Role.SUPERUSER


def test_rejects_invalid_email(repository):
    import pytest

    with pytest.raises(ValueError):
        make_superuser(repository, "not-an-email")
