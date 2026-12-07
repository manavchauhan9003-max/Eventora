import pytest
from fastapi.testclient import TestClient

from app.models.user import UserRole
from app.utils.slug import slugify

API = "/api/v1"


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def create(client: TestClient, token: str, name: str):
    return client.post(f"{API}/admin/categories", json={"name": name}, headers=bearer(token))


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Music", "music"),
        ("  Rock & Roll!  ", "rock-roll"),
        ("Café Culture", "cafe-culture"),
        ("Tech --- Talks", "tech-talks"),
        ("Web 3.0", "web-3-0"),
    ],
)
def test_slugify(name: str, expected: str) -> None:
    assert slugify(name) == expected


def test_slugify_returns_empty_for_unusable_names() -> None:
    assert slugify("!!!") == ""
    assert slugify("音楽") == ""


def test_admin_creates_a_category(client: TestClient, token_for) -> None:
    response = create(client, token_for(UserRole.ADMIN), "  Live Music ")

    assert response.status_code == 201
    body = response.json()
    assert body["name"] == "Live Music"
    assert body["slug"] == "live-music"
    assert set(body) == {"id", "name", "slug"}


def test_creating_a_category_requires_authentication(client: TestClient) -> None:
    response = client.post(f"{API}/admin/categories", json={"name": "Music"})

    assert response.status_code == 401


@pytest.mark.parametrize("role", [UserRole.CUSTOMER, UserRole.ORGANIZER])
def test_non_admins_cannot_create_categories(client: TestClient, token_for, role) -> None:
    response = create(client, token_for(role), "Music")

    assert response.status_code == 403
    assert client.get(f"{API}/categories").json() == []


def test_duplicate_name_is_rejected_case_insensitively(client: TestClient, token_for) -> None:
    token = token_for(UserRole.ADMIN)
    create(client, token, "Music")

    response = create(client, token, "MUSIC")

    assert response.status_code == 409
    assert response.json() == {"detail": "Category already exists"}
    assert len(client.get(f"{API}/categories").json()) == 1


def test_different_names_with_the_same_slug_are_rejected(client: TestClient, token_for) -> None:
    token = token_for(UserRole.ADMIN)
    create(client, token, "Rock & Roll")

    assert create(client, token, "Rock - Roll").status_code == 409


def test_name_without_letters_or_digits_returns_422(client: TestClient, token_for) -> None:
    response = create(client, token_for(UserRole.ADMIN), "!!!")

    assert response.status_code == 422
    error = response.json()["detail"][0]
    assert error["loc"] == ["body", "name"]
    assert "input" not in error


@pytest.mark.parametrize("body", [{}, {"name": ""}, {"name": "   "}, {"name": "x" * 101}, {"name": "Music", "slug": "hack"}])
def test_invalid_category_bodies_return_422(client: TestClient, token_for, body: dict) -> None:
    response = client.post(f"{API}/admin/categories", json=body, headers=bearer(token_for(UserRole.ADMIN)))

    assert response.status_code == 422


def test_public_list_needs_no_login_and_is_sorted_by_name(client: TestClient, token_for) -> None:
    token = token_for(UserRole.ADMIN)
    for name in ("Sports", "Art", "Music"):
        create(client, token, name)

    response = client.get(f"{API}/categories")

    assert response.status_code == 200
    assert [c["name"] for c in response.json()] == ["Art", "Music", "Sports"]


def test_public_list_is_empty_when_there_are_no_categories(client: TestClient) -> None:
    assert client.get(f"{API}/categories").json() == []


def test_admin_renames_a_category_and_the_slug_follows(client: TestClient, token_for) -> None:
    token = token_for(UserRole.ADMIN)
    category_id = create(client, token, "Musik").json()["id"]

    response = client.patch(f"{API}/admin/categories/{category_id}", json={"name": "Live Music"}, headers=bearer(token))

    assert response.status_code == 200
    assert response.json() == {"id": category_id, "name": "Live Music", "slug": "live-music"}


def test_renaming_only_the_case_of_a_name_is_allowed(client: TestClient, token_for) -> None:
    token = token_for(UserRole.ADMIN)
    category_id = create(client, token, "music").json()["id"]

    response = client.patch(f"{API}/admin/categories/{category_id}", json={"name": "Music"}, headers=bearer(token))

    assert response.status_code == 200


def test_renaming_to_an_existing_name_returns_409(client: TestClient, token_for) -> None:
    token = token_for(UserRole.ADMIN)
    create(client, token, "Music")
    other_id = create(client, token, "Art").json()["id"]

    response = client.patch(f"{API}/admin/categories/{other_id}", json={"name": "music"}, headers=bearer(token))

    assert response.status_code == 409


def test_renaming_an_unknown_category_returns_404(client: TestClient, token_for) -> None:
    response = client.patch(f"{API}/admin/categories/9999", json={"name": "Music"}, headers=bearer(token_for(UserRole.ADMIN)))

    assert response.status_code == 404


def test_non_admins_cannot_rename_categories(client: TestClient, token_for) -> None:
    admin_token = token_for(UserRole.ADMIN)
    category_id = create(client, admin_token, "Music").json()["id"]

    response = client.patch(
        f"{API}/admin/categories/{category_id}", json={"name": "Hacked"}, headers=bearer(token_for(UserRole.ORGANIZER))
    )

    assert response.status_code == 403
    assert client.get(f"{API}/categories").json()[0]["name"] == "Music"