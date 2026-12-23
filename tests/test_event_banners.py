"""Tests for updating and uploading event banners on existing (including published) events."""
import io

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.models.event import EventStatus
from app.utils import banner_storage

API = "/api/v1"


def _make_png_bytes(color=(109, 74, 255), size=(64, 36)) -> bytes:
    img = Image.new("RGB", size, color=color)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


@pytest.fixture(autouse=True)
def isolated_banner_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(banner_storage, "BANNER_DIR", tmp_path)
    return tmp_path


def test_owner_can_upload_and_serve_banner_on_published_event(
    client: TestClient, org, make_event, isolated_banner_dir
):
    event = make_event(organizer=org.user, status=EventStatus.PUBLISHED)
    png_bytes = _make_png_bytes()

    resp = client.post(
        f"{API}/events/{event.id}/banner/upload",
        files={"file": ("poster.png", png_bytes, "image/png")},
        headers=org.headers,
    )
    assert resp.status_code == 200, resp.text
    banner_url = resp.json()["banner_image_url"]
    assert banner_url and banner_url.startswith("/api/v1/events/banners/")
    assert banner_url.endswith(".webp")

    # Public fetch serves the WebP image with nosniff.
    img_resp = client.get(banner_url)
    assert img_resp.status_code == 200
    assert img_resp.headers["content-type"] == "image/webp"
    assert img_resp.headers["x-content-type-options"] == "nosniff"
    assert len(list(isolated_banner_dir.glob("*.webp"))) == 1

    # Clearing via PATCH removes the old local file too.
    clear_resp = client.patch(
        f"{API}/events/{event.id}/banner",
        json={"banner_image_url": None},
        headers=org.headers,
    )
    assert clear_resp.status_code == 200
    assert clear_resp.json()["banner_image_url"] is None
    assert list(isolated_banner_dir.glob("*.webp")) == []


def test_owner_can_update_banner_url_on_published_event(client: TestClient, org, make_event):
    event = make_event(organizer=org.user, status=EventStatus.PUBLISHED, banner_image_url=None)
    new_url = "https://cdn.example.com/live-show.jpg"

    resp = client.patch(
        f"{API}/events/{event.id}/banner",
        json={"banner_image_url": new_url},
        headers=org.headers,
    )
    assert resp.status_code == 200
    assert resp.json()["banner_image_url"] == new_url


def test_banner_endpoints_enforce_ownership_and_status(
    client: TestClient, org, other_org, customer, make_event
):
    published = make_event(organizer=org.user, status=EventStatus.PUBLISHED)
    cancelled = make_event(organizer=org.user, status=EventStatus.CANCELLED)
    png_bytes = _make_png_bytes()

    # Another organizer gets 404 (no existence leak).
    r1 = client.patch(
        f"{API}/events/{published.id}/banner",
        json={"banner_image_url": "https://example.com/hack.png"},
        headers=other_org.headers,
    )
    assert r1.status_code == 404

    r2 = client.post(
        f"{API}/events/{published.id}/banner/upload",
        files={"file": ("hack.png", png_bytes, "image/png")},
        headers=other_org.headers,
    )
    assert r2.status_code == 404

    # Customer gets 403.
    r3 = client.patch(
        f"{API}/events/{published.id}/banner",
        json={"banner_image_url": "https://example.com/hack.png"},
        headers=customer.headers,
    )
    assert r3.status_code == 403

    # Cancelled event returns 409.
    r4 = client.patch(
        f"{API}/events/{cancelled.id}/banner",
        json={"banner_image_url": "https://example.com/a.png"},
        headers=org.headers,
    )
    assert r4.status_code == 409


def test_invalid_banner_upload_and_traversal_rejected(client: TestClient, org, make_event):
    event = make_event(organizer=org.user, status=EventStatus.PUBLISHED)

    # Disallowed content type.
    r_svg = client.post(
        f"{API}/events/{event.id}/banner/upload",
        files={"file": ("bad.svg", b"<svg></svg>", "image/svg+xml")},
        headers=org.headers,
    )
    assert r_svg.status_code == 422

    # Spoofed MIME with garbage bytes.
    r_bad = client.post(
        f"{API}/events/{event.id}/banner/upload",
        files={"file": ("fake.png", b"not-a-real-image", "image/png")},
        headers=org.headers,
    )
    assert r_bad.status_code == 422

    # Non-matching filename returns 404.
    assert client.get(f"{API}/events/banners/not-a-valid-hash.webp").status_code == 404
