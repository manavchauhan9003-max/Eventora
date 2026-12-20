from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.cors import configure_cors

ORIGIN = "http://127.0.0.1:5500"


def make_client(origins: list[str]) -> TestClient:
    app = FastAPI()
    configure_cors(app, origins)

    @app.get("/ping")
    def ping() -> dict:
        return {"ok": True}

    return TestClient(app)


def preflight(client: TestClient, origin: str = ORIGIN, method: str = "POST", headers: str = "authorization,content-type,idempotency-key"):
    return client.options(
        "/ping",
        headers={"Origin": origin, "Access-Control-Request-Method": method, "Access-Control-Request-Headers": headers},
    )


def test_an_allowed_origin_passes_the_preflight() -> None:
    response = preflight(make_client([ORIGIN]))

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == ORIGIN
    assert "authorization" in response.headers["access-control-allow-headers"].lower()


def test_another_origin_is_refused() -> None:
    response = preflight(make_client([ORIGIN]), origin="http://evil.example.com")

    assert response.status_code == 400
    assert "access-control-allow-origin" not in response.headers


def test_a_method_outside_the_list_is_refused() -> None:
    assert preflight(make_client([ORIGIN]), method="PUT").status_code == 400


def test_a_header_outside_the_list_is_refused() -> None:
    assert preflight(make_client([ORIGIN]), headers="x-custom-secret").status_code == 400


def test_credentials_are_never_allowed() -> None:
    response = preflight(make_client([ORIGIN]))

    assert "access-control-allow-credentials" not in response.headers


def test_a_normal_request_from_an_allowed_origin_gets_the_header() -> None:
    response = make_client([ORIGIN]).get("/ping", headers={"Origin": ORIGIN})

    assert response.headers["access-control-allow-origin"] == ORIGIN


def test_with_no_origins_configured_cors_is_off() -> None:
    client = make_client([])

    assert preflight(client).status_code == 405
    assert "access-control-allow-origin" not in client.get("/ping", headers={"Origin": ORIGIN}).headers