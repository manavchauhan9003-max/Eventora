import pytest
from fastapi.testclient import TestClient

from app.core.security import create_access_token
from app.models.user import UserRole

API = "/api/v1"
ORGANIZER_AREA = f"{API}/events/my-events"
USERS = f"{API}/admin/users"
CUSTOMER, ORGANIZER, ADMIN = UserRole.CUSTOMER, UserRole.ORGANIZER, UserRole.ADMIN


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def hit_organizer_area(client: TestClient, token: str):
    return client.get(ORGANIZER_AREA, headers=bearer(token))


def hit_admin_area(client: TestClient, token: str):
    return client.post(f"{API}/admin/categories", json={"name": "Probe"}, headers=bearer(token))


@pytest.mark.parametrize(
    ("hit", "role", "expected"),
    [
        (hit_organizer_area, CUSTOMER, 403),
        (hit_organizer_area, ORGANIZER, 200),
        (hit_organizer_area, ADMIN, 403),
        (hit_admin_area, CUSTOMER, 403),
        (hit_admin_area, ORGANIZER, 403),
        (hit_admin_area, ADMIN, 201),
    ],
)
def test_role_matrix_with_real_logins(client: TestClient, token_for, hit, role, expected) -> None:
    assert hit(client, token_for(role)).status_code == expected


def test_forged_admin_claim_is_ignored(client: TestClient, make_user) -> None:
    customer = make_user("cust@example.com")
    forged = create_access_token(customer.id, "admin")  # validly signed, but the DB says customer

    assert hit_admin_area(client, forged).status_code == 403


def test_promotion_applies_to_an_existing_token(client: TestClient, make_user, login, update_user) -> None:
    user = make_user("cust@example.com")
    token = login("cust@example.com").json()["access_token"]
    assert hit_organizer_area(client, token).status_code == 403

    update_user(user.id, role=ORGANIZER)

    assert hit_organizer_area(client, token).status_code == 200


def test_deactivated_admin_loses_access(client: TestClient, make_user, login, update_user) -> None:
    admin = make_user("boss@example.com", role=ADMIN)
    token = login("boss@example.com").json()["access_token"]
    update_user(admin.id, is_active=False)

    response = hit_admin_area(client, token)

    assert response.status_code == 403
    assert response.json() == {"detail": "Account is disabled"}


# ---------------------------------------------------- role administration
def test_admin_can_promote_and_demote(client: TestClient, token_for, make_user) -> None:
    admin_token = token_for(ADMIN)
    target = make_user("target@example.com")

    promoted = client.patch(f"{USERS}/{target.id}/role", json={"role": "organizer"}, headers=bearer(admin_token))
    demoted = client.patch(f"{USERS}/{target.id}/role", json={"role": "customer"}, headers=bearer(admin_token))

    assert promoted.status_code == 200
    assert promoted.json()["role"] == "organizer"
    assert demoted.status_code == 200
    assert demoted.json()["role"] == "customer"


@pytest.mark.parametrize("role", [CUSTOMER, ORGANIZER])
def test_non_admins_cannot_change_roles(client: TestClient, token_for, make_user, update_user, role) -> None:
    token = token_for(role)
    target = make_user("target@example.com")

    response = client.patch(f"{USERS}/{target.id}/role", json={"role": "organizer"}, headers=bearer(token))

    assert response.status_code == 403
    # Prove nothing changed: the target can still only reach the customer area.
    target_token = client.post(
        "/api/v1/auth/login", data={"username": "target@example.com", "password": "Sup3rSecret9"}
    ).json()["access_token"]
    assert client.get(ORGANIZER_AREA, headers=bearer(target_token)).status_code == 403


def test_a_customer_cannot_promote_themselves(client: TestClient, make_user, login) -> None:
    me = make_user("cust@example.com")
    token = login("cust@example.com").json()["access_token"]

    response = client.patch(f"{USERS}/{me.id}/role", json={"role": "organizer"}, headers=bearer(token))

    assert response.status_code == 403
    assert client.get(ORGANIZER_AREA, headers=bearer(token)).status_code == 403


def test_admin_role_cannot_be_granted_through_the_api(client: TestClient, token_for, make_user) -> None:
    admin_token = token_for(ADMIN)
    target = make_user("target@example.com")

    response = client.patch(f"{USERS}/{target.id}/role", json={"role": "admin"}, headers=bearer(admin_token))

    assert response.status_code == 422
    assert all("input" not in error for error in response.json()["detail"])


def test_other_admins_cannot_be_modified_through_the_api(client: TestClient, token_for, make_user) -> None:
    admin_token = token_for(ADMIN)
    other_admin = make_user("admin2@example.com", role=ADMIN)

    response = client.patch(f"{USERS}/{other_admin.id}/role", json={"role": "customer"}, headers=bearer(admin_token))

    assert response.status_code == 409


def test_role_change_for_unknown_user_returns_404(client: TestClient, token_for) -> None:
    admin_token = token_for(ADMIN)

    response = client.patch(f"{USERS}/9999/role", json={"role": "organizer"}, headers=bearer(admin_token))

    assert response.status_code == 404


def test_role_change_with_unknown_role_returns_422(client: TestClient, token_for, make_user) -> None:
    admin_token = token_for(ADMIN)
    target = make_user("target@example.com")

    response = client.patch(f"{USERS}/{target.id}/role", json={"role": "superuser"}, headers=bearer(admin_token))

    assert response.status_code == 422