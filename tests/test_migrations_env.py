"""Alembic must accept the same Neon-style URL the app accepts."""

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _alembic(url: str, *args: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "DATABASE_URL": url}
    return subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )


def test_neon_style_url_reaches_the_network_instead_of_failing_on_the_driver():
    # Port 1 refuses connections, so a correctly built engine fails on connect.
    result = _alembic(
        "postgresql://u:p@127.0.0.1:1/db?sslmode=require&channel_binding=require",
        "upgrade",
        "head",
    )
    assert result.returncode != 0
    assert "requires an async driver" not in result.stderr
    assert "sslmode" not in result.stderr
    assert "Connect call failed" in result.stderr or "refused" in result.stderr


def test_offline_sql_creates_pg_trgm_before_the_trigram_index():
    result = _alembic(
        "postgresql+asyncpg://u:p@localhost/db", "upgrade", "head", "--sql"
    )
    assert result.returncode == 0, result.stderr[-2000:]
    sql = result.stdout
    ext = sql.find("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    assert ext != -1, "no migration creates pg_trgm"
    assert ext < sql.find("gin_trgm_ops")
