"""
Async database configuration with asyncpg driver.

Provides async SQLAlchemy engine and session management.
Uses production-ready connection pooling patterns.

Supports lazy initialization for serverless environments (Vercel).
"""

import os
from functools import lru_cache

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import declarative_base
from sqlalchemy.pool import NullPool

from packages.core.db_url import _normalize_for_asyncpg


def _api_database_url(raw: str) -> tuple[str, dict]:
    """Accept a standard libpq/Neon URL and always run it on asyncpg.

    A plain `postgresql://` URL makes SQLAlchemy load psycopg, which the Vercel
    bundle does not install, and libpq query params break asyncpg.
    """
    url, connect_args = _normalize_for_asyncpg(raw)
    scheme, sep, rest = url.partition("://")
    if sep and scheme in ("postgres", "postgresql"):
        url = f"postgresql+asyncpg://{rest}"
    return url, connect_args


# Database URL with asyncpg driver (8x faster than psycopg2)
DATABASE_URL, DATABASE_CONNECT_ARGS = _api_database_url(
    os.getenv(
        "DATABASE_URL", "postgresql+asyncpg://postgres:postgres@localhost:5432/appideas"
    )
)

IS_SERVERLESS = os.getenv("VERCEL", "") == "1"
HAS_DATABASE = bool(os.getenv("DATABASE_URL"))

# Declarative base for models (always available)
Base = declarative_base()

# Lazy engine and session initialization for serverless
_engine = None
_session_local = None


@lru_cache(maxsize=1)
def get_engine():
    """Get or create async engine (lazy initialization)."""
    global _engine
    if _engine is None:
        if IS_SERVERLESS:
            # Serverless: use NullPool (no persistent connections)
            # Each request creates/closes its own connection
            _engine = create_async_engine(
                DATABASE_URL,
                poolclass=NullPool,
                echo=False,
                connect_args=DATABASE_CONNECT_ARGS,
            )
        else:
            # Docker/local: use connection pool for performance
            _engine = create_async_engine(
                DATABASE_URL,
                pool_size=10,
                max_overflow=20,
                pool_recycle=1800,
                pool_pre_ping=True,
                echo=False,
                connect_args=DATABASE_CONNECT_ARGS,
            )
    return _engine


def get_session_local():
    """Get or create async session maker (lazy initialization)."""
    global _session_local
    if _session_local is None:
        _session_local = async_sessionmaker(
            get_engine(),
            class_=AsyncSession,
            expire_on_commit=False,
            autocommit=False,
            autoflush=False,
        )
    return _session_local


def AsyncSessionLocal():
    """Get a session from the lazy-initialized session maker."""
    return get_session_local()()


async def get_db() -> AsyncSession:
    """
    Dependency function for FastAPI to get async database sessions.

    Usage in FastAPI route:
        @app.get("/items")
        async def get_items(db: AsyncSession = Depends(get_db, scope="function")):
            ...

    Yields:
        AsyncSession: Database session with automatic cleanup
    """
    async with AsyncSessionLocal() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise
        else:
            # Only commit if no exception occurred
            await session.commit()
        finally:
            await session.close()
