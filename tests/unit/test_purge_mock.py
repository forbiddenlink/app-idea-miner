"""The purge must target only fabricated posts."""

from sqlalchemy import select
from sqlalchemy.dialects import postgresql

from apps.worker.tasks.purge_mock import (
    CREDENTIAL_LESS_SOURCES,
    REAL_DATA_CUTOFF,
    fabricated_filter,
)
from packages.core.models import RawPost


def _sql() -> str:
    stmt = select(RawPost.id).where(fabricated_filter())
    return str(
        stmt.compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )


def test_filter_matches_mock_tag():
    assert "source_metadata" in _sql()
    assert "'mock'" in _sql()


def test_filter_limits_untagged_purge_to_credential_less_sources_before_cutoff():
    sql = _sql()
    assert set(CREDENTIAL_LESS_SOURCES) == {"reddit", "producthunt"}
    for src in CREDENTIAL_LESS_SOURCES:
        assert f"'{src}'" in sql
    assert "hackernews" not in sql and "appstore" not in sql
    assert "fetched_at <" in sql
    assert REAL_DATA_CUTOFF.isoformat()[:10] in sql
