"""A write whose commit fails must not reach the client as a success."""

from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import Depends, FastAPI
from httpx import ASGITransport, AsyncClient

from apps.api.app import database
from apps.api.app.database import get_db

app = FastAPI()


@app.post("/write")
async def write(db=Depends(get_db, scope="function")):
    return {"ok": True}


@pytest.mark.asyncio
async def test_failed_commit_returns_server_error_not_success():
    session = MagicMock()
    session.commit = AsyncMock(side_effect=RuntimeError("commit failed"))
    session.rollback = AsyncMock()
    session.close = AsyncMock()

    @asynccontextmanager
    async def fake_session_local():
        yield session

    with patch.object(database, "AsyncSessionLocal", fake_session_local):
        async with AsyncClient(
            transport=ASGITransport(app=app, raise_app_exceptions=False),
            base_url="http://test",
        ) as ac:
            response = await ac.post("/write")

    session.commit.assert_awaited()
    assert response.status_code == 500


def test_every_route_closes_its_session_before_responding():
    """Request scope runs the commit after the response is sent; see above."""
    import pathlib
    import re

    bare = [
        f"{path}:{n}"
        for path in pathlib.Path("apps").rglob("*.py")
        for n, line in enumerate(path.read_text().splitlines(), 1)
        if re.search(r"Depends\(get_db\)", line)
    ]
    assert bare == []
