from __future__ import annotations

from app.models import User
from app.security import hash_password, verify_password
from tests.conftest import EMAIL, PASSWORD


def test_password_hash_roundtrip():
    stored = hash_password("correct horse battery staple")
    assert stored.startswith("scrypt$")
    assert verify_password("correct horse battery staple", stored)
    assert not verify_password("wrong", stored)
    assert not verify_password("anything", "not-a-hash")


def test_protected_page_redirects_to_login(client):
    response = client.get("/", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"].startswith("/login?next=")


def test_login_with_bad_password_returns_401(client):
    response = client.post("/login", data={"email": EMAIL, "password": "nope", "next": "/"})
    assert response.status_code == 401
    assert "Invalid email or password" in response.text


def test_login_and_logout(client):
    response = client.post("/login", data={"email": EMAIL, "password": PASSWORD, "next": "/"}, follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/"

    dashboard = client.get("/")
    assert dashboard.status_code == 200
    assert "Dashboard" in dashboard.text

    logout = client.post("/logout", follow_redirects=False)
    assert logout.status_code == 303
    assert client.get("/", follow_redirects=False).status_code == 303


def test_login_next_cannot_be_external(client):
    response = client.post(
        "/login",
        data={"email": EMAIL, "password": PASSWORD, "next": "//evil.example/steal"},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert response.headers["location"] == "/"


def test_cross_origin_post_is_blocked(auth_client):
    response = auth_client.post(
        "/tickets",
        data={"title": "Cross site attempt", "description": "", "priority": "low", "assignee": ""},
        headers={"Origin": "https://evil.example"},
        follow_redirects=False,
    )
    assert response.status_code == 403


def test_seeded_user_is_hashed(db):
    user = db.query(User).filter_by(email=EMAIL).one()
    assert user.password_hash != PASSWORD
    assert verify_password(PASSWORD, user.password_hash)
