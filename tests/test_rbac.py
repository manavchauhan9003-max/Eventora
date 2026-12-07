import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.dependencies.auth import get_current_user, require_role
from app.main import app
from app.models.user import User, UserRole
from app.schemas.user import RoleUpdate

CUSTOMER, ORGANIZER, ADMIN = "customer", "organizer", "admin"


def fake_user(role: str) -> User:
    # Transient object: never added to a session, so no database is touched.
    return User(
        id=1, full_name="Test", email="t@example.com",
        hashed_password="x", role=UserRole(role), is_active=True,
    )


@pytest.mark.parametrize(
    ("path", "role", "expected"),
    [
        ("/api/v1/rbac-demo/customer", CUSTOMER, 200),
        ("/api/v1/rbac-demo/customer", ORGANIZER, 403),
        ("/api/v1/rbac-demo/customer", ADMIN, 403),
        ("/api/v1/rbac-demo/organizer", CUSTOMER, 403),
        ("/api/v1/rbac-demo/organizer", ORGANIZER, 200),
        ("/api/v1/rbac-demo/organizer", ADMIN, 200),
        ("/api/v1/rbac-demo/admin", CUSTOMER, 403),
        ("/api/v1/rbac-demo/admin", ORGANIZER, 403),
        ("/api/v1/rbac-demo/admin", ADMIN, 200),
    ],
)
def organizer_area(client: TestClient):
    return client.get("/api/v1/events/my-events")


def admin_area(client: TestClient):
    return client.post("/api/v1/admin/categories", json={"name": "Probe"})


# The customer-only guard returns when bookings exist (Phase 5).
@pytest.mark.parametrize(
    ("area", "role", "expected"),
    [
        (organizer_area, CUSTOMER, 403),
        (organizer_area, ORGANIZER, 200),
        (organizer_area, ADMIN, 403),  # exact match: admins are not organizers
        (admin_area, CUSTOMER, 403),
        (admin_area, ORGANIZER, 403),
        (admin_area, ADMIN, 201),
    ],
)
def test_role_matrix(client: TestClient, area, role: str, expected: int) -> None:
    app.dependency_overrides[get_current_user] = lambda: fake_user(role)

    assert area(client).status_code == expected


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/api/v1/events/my-events"),
        ("POST", "/api/v1/events"),
        ("PATCH", "/api/v1/events/1"),
        ("DELETE", "/api/v1/events/1"),
        ("POST", "/api/v1/admin/categories"),
        ("PATCH", "/api/v1/admin/users/1/role"),
    ],
)
def test_protected_routes_require_authentication(client: TestClient, method: str, path: str) -> None:
    response = client.request(method, path, json={"role": "organizer"})

    assert response.status_code == 401


@pytest.mark.parametrize("role", [CUSTOMER, ORGANIZER])
def test_non_admins_cannot_change_roles(client: TestClient, role: str) -> None:
    app.dependency_overrides[get_current_user] = lambda: fake_user(role)

    response = client.patch("/api/v1/admin/users/2/role", json={"role": "organizer"})

    assert response.status_code == 403
    assert response.json() == {"detail": "Insufficient permissions"}


def test_require_role_rejects_unknown_role_names_at_definition_time() -> None:
    with pytest.raises(ValueError):
        require_role("admn")


@pytest.mark.parametrize("role", ["customer", "organizer"])
def test_role_update_accepts_assignable_roles(role: str) -> None:
    assert RoleUpdate(role=role).role == role


def test_role_update_rejects_admin() -> None:
    with pytest.raises(ValidationError):
        RoleUpdate(role="admin")


def test_role_update_rejects_unknown_role() -> None:
    with pytest.raises(ValidationError):
        RoleUpdate(role="superuser")