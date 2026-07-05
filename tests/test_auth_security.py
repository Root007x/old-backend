"""Brute-force limiting and session revocation behavior."""

import uuid

from conftest import FakeRedis
from fastapi.testclient import TestClient

from app.main import app
from app.services.rate_limit import AuthAttemptLimiter

PASSWORD = "a-very-secure-password"


def register(client: TestClient) -> tuple[str, str]:
    """Create a fresh account (unique email — the in-memory DB outlives tests)."""
    email = f"user-{uuid.uuid4().hex}@example.com"
    response = client.post(
        "/auth/register",
        json={"name": "Victim User", "email": email, "password": PASSWORD},
    )
    assert response.status_code == 201, response.text
    return email, response.json()["access_token"]


def test_login_is_locked_after_repeated_failures() -> None:
    with TestClient(app) as client:
        app.state.redis = FakeRedis()
        email, _ = register(client)
        client.cookies.clear()

        for _ in range(AuthAttemptLimiter.IDENTIFIER_LIMIT):
            response = client.post(
                "/auth/login", json={"email": email, "password": "wrong-password"}
            )
            assert response.status_code == 401

        locked = client.post("/auth/login", json={"email": email, "password": PASSWORD})
        assert locked.status_code == 429
        assert "Retry-After" in locked.headers


def test_successful_login_resets_failure_budget() -> None:
    with TestClient(app) as client:
        app.state.redis = FakeRedis()
        email, _ = register(client)
        client.cookies.clear()

        for _ in range(AuthAttemptLimiter.IDENTIFIER_LIMIT - 1):
            client.post("/auth/login", json={"email": email, "password": "wrong-password"})
        ok = client.post("/auth/login", json={"email": email, "password": PASSWORD})
        assert ok.status_code == 200

        # The budget is fresh again: another failure is a 401, not a 429.
        response = client.post("/auth/login", json={"email": email, "password": "nope"})
        assert response.status_code == 401


def test_logout_revokes_the_token_server_side() -> None:
    with TestClient(app) as client:
        app.state.redis = FakeRedis()
        _, token = register(client)
        client.cookies.clear()
        headers = {"Authorization": f"Bearer {token}"}

        assert client.get("/auth/me", headers=headers).status_code == 200
        assert client.post("/auth/logout", headers=headers).status_code == 204
        response = client.get("/auth/me", headers=headers)
        assert response.status_code == 401
        assert response.json()["detail"] == "Session has been revoked"


def test_password_change_revokes_old_token_and_reissues_cookie() -> None:
    with TestClient(app) as client:
        app.state.redis = FakeRedis()
        _, token = register(client)
        client.cookies.clear()
        headers = {"Authorization": f"Bearer {token}"}

        response = client.post(
            "/auth/change-password",
            headers=headers,
            json={"current_password": PASSWORD, "new_password": "an-even-better-password"},
        )
        assert response.status_code == 204, response.text
        assert response.cookies.get("session")  # fresh session for the caller

        old = client.get("/auth/me", headers=headers)
        assert old.status_code == 401

        fresh = client.get(
            "/auth/me", headers={"Authorization": f"Bearer {response.cookies['session']}"}
        )
        assert fresh.status_code == 200
