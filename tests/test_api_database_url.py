"""The API engine must accept a standard Neon URL pasted into DATABASE_URL.

On 2026-12-21 production went down because apps/api/app/database.py passed
DATABASE_URL to SQLAlchemy unchanged: `postgresql://` loaded psycopg (not
installed on Vercel) and `sslmode` broke asyncpg.
"""

import pytest
from sqlalchemy.ext.asyncio import create_async_engine

from apps.api.app.database import _api_database_url

NEON = (
    "postgresql://u:p@ep-x-pooler.us-east-2.aws.neon.tech/neondb"
    "?sslmode=require&channel_binding=require"
)


@pytest.mark.parametrize(
    "raw",
    [
        NEON,
        "postgresql://u:p@host/db",
        "postgres://u:p@host/db",
        "postgresql+asyncpg://u:p@host/db?ssl=require",
    ],
)
def test_engine_uses_asyncpg_without_libpq_params(raw):
    url, connect_args = _api_database_url(raw)
    engine = create_async_engine(url, connect_args=connect_args)
    try:
        assert engine.url.drivername == "postgresql+asyncpg"
        assert not {"sslmode", "channel_binding"} & set(engine.url.query)
    finally:
        engine.sync_engine.dispose()


def test_neon_url_requests_tls():
    url, connect_args = _api_database_url(NEON)
    assert connect_args == {"ssl": True}
    assert "neon.tech" in url


def test_engine_passes_connect_args():
    import inspect

    from apps.api.app import database

    source = inspect.getsource(database.get_engine)
    assert source.count("connect_args=DATABASE_CONNECT_ARGS") == 2
