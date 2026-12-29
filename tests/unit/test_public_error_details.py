"""Public endpoints must not show exception text, tracebacks or env state."""

import runpy
import sys
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from apps.api.app import main

SECRET = "could not connect to db.internal.example"
ENTRYPOINT = Path(__file__).parents[2] / "api" / "index.py"


@pytest.mark.parametrize("path", ["/", "/health", "/api/v1/ideas"])
def test_import_failure_response_is_generic(monkeypatch, path):
    monkeypatch.delenv("SENTRY_DSN", raising=False)
    # A None entry makes the import raise ImportError.
    monkeypatch.setitem(sys.modules, "apps.api.app.main", None)
    app = runpy.run_path(str(ENTRYPOINT))["app"]

    response = TestClient(app).get(path)

    assert response.status_code == 500
    assert response.json() == {"status": "error", "error": "Service unavailable"}


@pytest.mark.asyncio
async def test_raw_fallback_is_generic_when_fastapi_is_missing(monkeypatch):
    monkeypatch.delenv("SENTRY_DSN", raising=False)
    monkeypatch.setitem(sys.modules, "apps.api.app.main", None)
    monkeypatch.setitem(sys.modules, "fastapi", None)
    app = runpy.run_path(str(ENTRYPOINT))["app"]
    send = AsyncMock()

    await app({"type": "http"}, None, send)

    body = send.await_args_list[1].args[0]["body"]
    assert body == b'{"status": "error", "error": "Service unavailable"}'


@pytest.mark.asyncio
async def test_database_check_hides_the_exception():
    with patch(
        "apps.api.app.database.AsyncSessionLocal", side_effect=RuntimeError(SECRET)
    ):
        info, degraded = await main._check_database(True, True)

    assert degraded is True
    assert info["status"] == "down"
    assert SECRET not in str(info)


@pytest.mark.asyncio
async def test_redis_check_hides_the_exception():
    client = AsyncMock()
    client.ping.side_effect = RuntimeError(SECRET)
    with patch("packages.core.cache.get_redis_client", return_value=client):
        info, degraded = await main._check_redis(True)

    assert degraded is True
    assert SECRET not in str(info)
