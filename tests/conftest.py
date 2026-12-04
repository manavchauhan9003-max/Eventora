from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture
def client() -> Generator[TestClient, None, None]:
    """An in-process HTTP client for the app; overrides are cleared after each test."""
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()