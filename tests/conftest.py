from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.models import ROLE_AGENT, ROLE_REQUESTER, User
from app.security import hash_password

EMAIL = "agent@example.com"
PASSWORD = "secret123"


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(
        app_env="test",
        secret_key="test-secret-key",
        database_url="sqlite:///:memory:",
        storage_backend="local",
        local_storage_dir=tmp_path / "attachments",
        max_upload_bytes=1024 * 1024,
        session_https_only=False,
    )


@pytest.fixture
def app(settings):
    application = create_app(settings)
    with application.state.session_factory() as db:
        db.add(User(email=EMAIL, name="Test Agent", password_hash=hash_password(PASSWORD), role=ROLE_AGENT))
        db.commit()
    return application


@pytest.fixture
def client(app):
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def db(client):
    # Depends on client so the session closes before the app engine is disposed.
    session = client.app.state.session_factory()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def auth_client(client):
    response = client.post("/login", data={"email": EMAIL, "password": PASSWORD, "next": "/"}, follow_redirects=False)
    assert response.status_code == 303, response.text
    return client


def create_ticket(client, title="Printer is on fire", priority="medium") -> int:
    response = client.post(
        "/tickets",
        data={"title": title, "description": "Smoke coming out", "priority": priority, "assignee": "Unassigned"},
        follow_redirects=False,
    )
    assert response.status_code == 303, response.text
    location = response.headers["location"]
    return int(location.rsplit("/", 1)[-1])


REQUESTER_EMAIL = "requester@example.com"


@pytest.fixture
def requester_client(client):
    with client.app.state.session_factory() as db:
        db.add(
            User(
                email=REQUESTER_EMAIL,
                name="Test Requester",
                password_hash=hash_password(PASSWORD),
                role=ROLE_REQUESTER,
            )
        )
        db.commit()
    response = client.post(
        "/login", data={"email": REQUESTER_EMAIL, "password": PASSWORD, "next": "/"}, follow_redirects=False
    )
    assert response.status_code == 303, response.text
    return client
