"""Additional authentication/session tests on an isolated database."""

from __future__ import annotations

import os
import shutil
import tempfile
from datetime import timedelta
from pathlib import Path

TEST_ROOT = Path(tempfile.mkdtemp(prefix="dg_sessions_"))
TEST_DB = TEST_ROOT / "test.db"

os.environ["DATABASE_URL"] = f"sqlite:///{TEST_DB.as_posix()}"
os.environ["AUTO_SEED"] = "true"
os.environ["ADMIN_EMAIL"] = "owner@sessions.test"
os.environ["ADMIN_PASSWORD"] = "sessions-password"
os.environ["MEDIA_DIR"] = str(TEST_ROOT / "media")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import select  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.core.security import hash_token  # noqa: E402
from app.db.session import SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import AdminSession, AdminUser, utcnow  # noqa: E402


@pytest.fixture(scope="module")
def client():
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client
    engine.dispose()
    shutil.rmtree(TEST_ROOT, ignore_errors=True)


def login(client) -> None:
    response = client.post(
        "/api/v1/auth/login",
        json={"email": "owner@sessions.test", "password": "sessions-password"},
    )
    assert response.status_code == 200, response.text


def test_session_expiry_is_enforced(client):
    login(client)
    token = client.cookies.get(settings.session_cookie_name)
    assert token
    with SessionLocal() as db:
        session = db.scalar(
            select(AdminSession).where(AdminSession.token_hash == hash_token(token))
        )
        assert session is not None
        session.expires_at = utcnow() - timedelta(minutes=1)
        db.commit()
    assert client.get("/api/v1/auth/me").status_code == 401
    assert client.get("/api/v1/admin/products").status_code == 401
    client.cookies.clear()


def test_revoked_session_is_rejected(client):
    login(client)
    token = client.cookies.get(settings.session_cookie_name)
    assert token
    assert client.post("/api/v1/auth/logout").status_code == 204
    # Restore the pre-logout cookie to prove the server rejects the revoked token.
    client.cookies.set(settings.session_cookie_name, token)
    assert client.get("/api/v1/auth/me").status_code == 401
    assert client.get("/api/v1/admin/dashboard/summary").status_code == 401
    client.cookies.clear()


def test_inactive_admin_is_rejected(client):
    login(client)
    with SessionLocal() as db:
        user = db.scalar(select(AdminUser).where(AdminUser.email == "owner@sessions.test"))
        assert user is not None
        user.is_active = False
        db.commit()
    assert client.get("/api/v1/auth/me").status_code == 401
    with SessionLocal() as db:
        user = db.scalar(select(AdminUser).where(AdminUser.email == "owner@sessions.test"))
        user.is_active = True
        db.commit()
    client.cookies.clear()


def test_session_token_is_stored_hashed(client):
    login(client)
    token = client.cookies.get(settings.session_cookie_name)
    assert token
    with SessionLocal() as db:
        plaintext = db.scalar(
            select(AdminSession).where(AdminSession.token_hash == token)
        )
        hashed = db.scalar(
            select(AdminSession).where(AdminSession.token_hash == hash_token(token))
        )
    assert plaintext is None
    assert hashed is not None
    client.cookies.clear()


def test_bearer_token_authentication(client):
    login(client)
    token = client.cookies.get(settings.session_cookie_name)
    assert token
    client.cookies.clear()
    response = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 200
    assert response.json()["email"] == "owner@sessions.test"


def test_wrong_method_and_unknown_route(client):
    assert client.get("/api/v1/auth/login").status_code == 405
    assert client.get("/api/v1/does-not-exist").status_code == 404
