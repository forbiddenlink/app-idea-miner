"""Slow sync work (DNS, bcrypt) must not run on the event loop thread."""

import threading
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient


def _no_dns(*args, **kwargs):
    raise AssertionError("schema validation must not resolve DNS")


def test_webhook_schema_check_does_not_resolve_dns():
    from apps.api.app.schemas.saved_searches import WebhookTestRequest

    with patch("socket.getaddrinfo", _no_dns):
        req = WebhookTestRequest(
            webhook_url="https://hooks.slack.com/services/x", webhook_type="slack"
        )
    assert req.webhook_url.startswith("https://")


@pytest.mark.parametrize(
    "url",
    ["ftp://example.com/x", "http://169.254.169.254/latest", "http://127.0.0.1:6379"],
)
def test_webhook_schema_still_rejects_bad_scheme_and_private_literals(url):
    from pydantic import ValidationError

    from apps.api.app.schemas.saved_searches import WebhookTestRequest

    with patch("socket.getaddrinfo", _no_dns), pytest.raises(ValidationError):
        WebhookTestRequest(webhook_url=url, webhook_type="generic")


@pytest.mark.asyncio
async def test_login_password_check_runs_off_the_event_loop():
    from apps.api.app.database import get_db
    from apps.api.app.routers import auth as auth_router

    loop_thread = threading.current_thread()
    seen: list[threading.Thread] = []

    def fake_verify(plain, hashed):
        seen.append(threading.current_thread())
        return True

    session = MagicMock()
    session.scalar = AsyncMock(
        return_value=SimpleNamespace(id="u1", hashed_password="h", is_active=True)
    )

    async def fake_db():
        yield session

    app = FastAPI()
    app.include_router(auth_router.router)
    app.dependency_overrides[get_db] = fake_db

    with patch.object(auth_router, "verify_password", fake_verify):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="https://test"
        ) as ac:
            path = next(r.path for r in app.routes if r.path.endswith("/login"))
            response = await ac.post(
                path, json={"email": "a@example.com", "password": "pw-123456"}
            )

    assert response.status_code == 200, response.text
    assert seen and seen[0] is not loop_thread
