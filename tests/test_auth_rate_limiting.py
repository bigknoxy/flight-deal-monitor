"""Regression tests for issue #24: /auth/login and /auth/register had no
per-IP rate limiting, allowing unbounded password brute-forcing and
registration spam.

These tests fail on the pre-fix code (every login/register attempt returns
200/303 and the 6th login still succeeds in checking credentials), so they
also prove the guard bites.
"""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import ASGITransport, AsyncClient
from passlib.hash import bcrypt
from passlib.hash import bcrypt as auth_bcrypt

from app.main import app
from app.routes.auth import (
    LOGIN_MAX_FAILURES,
    REGISTER_MAX_ATTEMPTS,
)
from app.utils import auth_rate_limiter as limiter


@pytest.fixture
async def client():
    """Async test client without lifespan events (matches tests/test_auth.py)."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac


@pytest.fixture
def fake_bcrypt(monkeypatch):
    """Make the credential check deterministic when the backend is missing.

    The rate limit under test does not depend on hashing. This container has
    passlib but not its bcrypt backend, so stub both primitives; where a real
    bcrypt backend is installed (CI: passlib[bcrypt]) the real ones are used.
    """
    try:
        auth_bcrypt.hash("credential-check")
    except Exception:
        monkeypatch.setattr(auth_bcrypt, "hash", lambda password: "fake-hash")
        monkeypatch.setattr(
            auth_bcrypt,
            "verify",
            lambda password, hashed: password == "correct-password",
        )


def _mock_session(existing=None):
    """Build a mocked AsyncSession returning ``existing`` for the user lookup."""
    session = MagicMock()
    session.__aenter__ = AsyncMock(return_value=session)
    session.__aexit__ = AsyncMock(return_value=None)

    result = MagicMock()
    result.scalar_one_or_none.return_value = existing
    session.execute = AsyncMock(return_value=result)

    session.add = MagicMock()
    session.commit = AsyncMock()

    async def _refresh(obj):
        if getattr(obj, "id", None) is None:
            obj.id = 2

    session.refresh = AsyncMock(side_effect=_refresh)
    return session


def _login(email="victim@example.com", password="wrong-password"):
    return {
        "email": email,
        "password": password,
    }


@pytest.mark.asyncio
async def test_login_brute_force_is_rate_limited(client):
    """Five failed logins are allowed; the sixth is 429 with Retry-After."""
    with patch("app.routes.auth.AsyncSessionLocal", return_value=_mock_session()):
        for _ in range(LOGIN_MAX_FAILURES):
            response = await client.post("/auth/login", data=_login())
            assert response.status_code == 200
            assert "Invalid email or password" in response.text

        blocked = await client.post("/auth/login", data=_login())

    assert blocked.status_code == 429
    assert int(blocked.headers["Retry-After"]) > 0
    assert "Too many failed sign-in attempts" in blocked.text


@pytest.mark.asyncio
async def test_successful_login_clears_failure_counter(client, fake_bcrypt):
    """A valid sign-in resets the IP counter instead of locking the user out."""
    with patch("app.routes.auth.AsyncSessionLocal", return_value=_mock_session()):
        for _ in range(3):
            response = await client.post("/auth/login", data=_login())
            assert response.status_code == 200

    user = MagicMock()
    user.id = 1
    user.email = "ok@example.com"
    user.password_hash = bcrypt.hash("correct-password")

    with patch(
        "app.routes.auth.AsyncSessionLocal",
        return_value=_mock_session(existing=user),
    ):
        response = await client.post(
            "/auth/login",
            data={"email": "ok@example.com", "password": "correct-password"},
            follow_redirects=False,
        )
        assert response.status_code == 303

    # Counter was cleared: five more failures are allowed, the sixth blocked.
    with patch("app.routes.auth.AsyncSessionLocal", return_value=_mock_session()):
        for _ in range(5):
            response = await client.post("/auth/login", data=_login())
            assert response.status_code == 200
        assert (await client.post("/auth/login", data=_login())).status_code == 429


@pytest.mark.asyncio
async def test_register_spam_is_rate_limited(client, fake_bcrypt):
    """Three registrations per IP per hour are allowed; the fourth is 429."""
    with patch("app.routes.auth.AsyncSessionLocal", return_value=_mock_session()):
        for i in range(REGISTER_MAX_ATTEMPTS):
            response = await client.post(
                "/auth/register",
                data={"email": f"new{i}@example.com", "password": "password123"},
                follow_redirects=False,
            )
            assert response.status_code == 303

        blocked = await client.post(
            "/auth/register",
            data={"email": "late@example.com", "password": "password123"},
            follow_redirects=False,
        )

    assert blocked.status_code == 429
    assert int(blocked.headers["Retry-After"]) > 0
    assert "Too many registration attempts" in blocked.text


@pytest.mark.asyncio
async def test_register_invalid_attempts_count_toward_limit(client):
    """Probing with malformed addresses still consumes the registration budget."""
    with patch("app.routes.auth.AsyncSessionLocal", return_value=_mock_session()):
        for _ in range(REGISTER_MAX_ATTEMPTS):
            response = await client.post(
                "/auth/register",
                data={"email": "not-an-email", "password": "password123"},
            )
            assert response.status_code == 200
            assert "valid email" in response.text.lower()

        blocked = await client.post(
            "/auth/register",
            data={"email": "late@example.com", "password": "password123"},
            follow_redirects=False,
        )

    assert blocked.status_code == 429


def test_limiter_is_per_ip(monkeypatch):
    """Attempts from one IP do not consume another IP's budget."""
    limiter.reset_all()
    now = 1000.0
    monkeypatch.setattr(limiter, "time", SimpleNamespace(monotonic=lambda: now))

    assert limiter.check_rate_limit("login", "1.1.1.1", 2, 60)[0] is True
    limiter.record_attempt("login", "1.1.1.1", 60)
    limiter.record_attempt("login", "1.1.1.1", 60)

    allowed, retry_after = limiter.check_rate_limit("login", "1.1.1.1", 2, 60)
    assert allowed is False
    assert retry_after > 0

    # A different IP has an independent budget.
    assert limiter.check_rate_limit("login", "2.2.2.2", 2, 60)[0] is True


def test_limiter_window_expires(monkeypatch):
    """Attempts age out of the sliding window and the limit resets."""
    limiter.reset_all()
    now = 1000.0
    monkeypatch.setattr(limiter, "time", SimpleNamespace(monotonic=lambda: now))

    limiter.record_attempt("login", "1.1.1.1", 60)
    assert limiter.check_rate_limit("login", "1.1.1.1", 1, 60)[0] is False

    monkeypatch.setattr(limiter, "time", SimpleNamespace(monotonic=lambda: now + 61))
    assert limiter.check_rate_limit("login", "1.1.1.1", 1, 60)[0] is True
