"""Operator-only write routes cannot be reached through the injected browser key.

ServerSideApiKeyMiddleware attaches the server API_KEY to requests that look
same-origin, and those headers are forgeable. require_operator closes that gap
for mutating routes: a request whose key was injected must also carry a JWT for
an active admin. A caller that sends its own X-API-Key (Makefile, CI) is
unaffected.
"""

from types import SimpleNamespace

import pytest
from fastapi import Depends, FastAPI
from httpx import ASGITransport, AsyncClient

from apps.api.app.core import auth, browser_key
from apps.api.app.core.auth import create_session_token, require_operator
from apps.api.app.core.browser_key import ServerSideApiKeyMiddleware
from apps.api.app.core.security import get_api_key
from apps.api.app.database import get_db

SERVER_KEY = "server-only-key-0123456789"
FORGED = {"Sec-Fetch-Site": "same-origin"}

USERS = {
    "admin": SimpleNamespace(
        id="admin", is_admin=True, is_active=True, hashed_password="h"
    ),
    "member": SimpleNamespace(
        id="member", is_admin=False, is_active=True, hashed_password="h"
    ),
    "retired-admin": SimpleNamespace(
        id="retired-admin", is_admin=True, is_active=False, hashed_password="h"
    ),
}


class _FakeSession:
    async def scalar(self, stmt):
        user_id = stmt.compile().params["id_1"]
        return USERS.get(user_id)


def _app(monkeypatch):
    monkeypatch.setattr(
        browser_key,
        "get_settings",
        lambda: SimpleNamespace(
            API_KEY=SERVER_KEY,
            ENV="production",
            is_deployed=True,
            CORS_ORIGINS=["https://app-idea-miner.vercel.app"],
        ),
    )
    monkeypatch.setattr(
        "apps.api.app.core.security.settings", SimpleNamespace(API_KEY=SERVER_KEY)
    )
    app = FastAPI()
    app.add_middleware(ServerSideApiKeyMiddleware)

    async def fake_db():
        yield _FakeSession()

    app.dependency_overrides[get_db] = fake_db

    @app.post(
        "/api/v1/write",
        dependencies=[Depends(get_api_key), Depends(require_operator)],
    )
    async def write():
        return {"ok": True}

    return app


def _bearer(user_id):
    return {"Authorization": f"Bearer {create_session_token(user_id, 'h')}"}


async def _post(app, headers):
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        return await ac.post("/api/v1/write", headers=headers)


@pytest.mark.asyncio
async def test_forged_browser_header_without_login_is_rejected(monkeypatch):
    r = await _post(_app(monkeypatch), FORGED)
    assert r.status_code == 403


@pytest.mark.asyncio
async def test_forged_header_with_non_admin_login_is_rejected(monkeypatch):
    r = await _post(_app(monkeypatch), {**FORGED, **_bearer("member")})
    assert r.status_code == 403


@pytest.mark.asyncio
async def test_forged_header_with_deactivated_admin_is_rejected(monkeypatch):
    r = await _post(_app(monkeypatch), {**FORGED, **_bearer("retired-admin")})
    assert r.status_code == 403


@pytest.mark.asyncio
async def test_forged_header_with_unknown_user_is_rejected(monkeypatch):
    r = await _post(_app(monkeypatch), {**FORGED, **_bearer("ghost")})
    assert r.status_code == 403


@pytest.mark.asyncio
async def test_browser_request_from_active_admin_is_allowed(monkeypatch):
    r = await _post(_app(monkeypatch), {**FORGED, **_bearer("admin")})
    assert r.status_code == 200


@pytest.mark.asyncio
async def test_explicit_server_key_is_allowed_without_login(monkeypatch):
    r = await _post(_app(monkeypatch), {"X-API-Key": SERVER_KEY})
    assert r.status_code == 200


@pytest.mark.asyncio
async def test_wrong_explicit_key_with_browser_header_is_rejected(monkeypatch):
    r = await _post(_app(monkeypatch), {**FORGED, "X-API-Key": "wrong"})
    assert r.status_code == 403


def test_require_operator_is_exported_from_auth():
    assert auth.require_operator is require_operator


def _route_dependencies(route):
    return {dep.call for dep in route.dependant.dependencies}


def test_every_operator_write_route_requires_an_operator():
    from apps.api.app.routers import jobs, posts

    writes = [
        route
        for router in (jobs.router, posts.router)
        for route in router.routes
        if route.methods & {"POST", "PUT", "PATCH", "DELETE"}
    ]
    assert len(writes) == 5
    for route in writes:
        assert require_operator in _route_dependencies(route), route.path


def test_job_status_stays_readable_without_operator():
    from apps.api.app.routers import jobs

    reads = [r for r in jobs.router.routes if r.methods == {"GET"}]
    assert reads
    for route in reads:
        assert require_operator not in _route_dependencies(route), route.path
