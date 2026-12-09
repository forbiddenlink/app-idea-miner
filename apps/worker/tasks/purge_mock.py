"""
One-off cleanup of fabricated posts that reached the database.

Before commit 35e45e4, sources without credentials ingested made-up posts with
no mock tag, and before the ingestion guard even tagged ones got stored. Those
posts (e.g. "I need an app that tracks my sourdough starter") dominate the
clusters and leak into Notion.

A post is fabricated when:
- it carries source_metadata["mock"] = true, or
- it came from Reddit or Product Hunt before REAL_DATA_CUTOFF. Neither source
  had credentials before then, so every such post was mock output.

Deleting a raw post cascades to its idea candidates and cluster memberships.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.sql.elements import ColumnElement

from packages.core.database import AsyncSessionLocal
from packages.core.models import RawPost

logger = logging.getLogger(__name__)

# PRODUCT_HUNT_TOKEN was first set 2026-12-09T14:52:46Z; Reddit has never had
# credentials. Anything from these sources fetched earlier is fabricated.
REAL_DATA_CUTOFF = datetime(2026, 12, 9, 14, 52, tzinfo=UTC)
CREDENTIAL_LESS_SOURCES = ("reddit", "producthunt")


def fabricated_filter() -> ColumnElement[bool]:
    """WHERE clause matching every fabricated raw post."""
    return or_(
        RawPost.source_metadata["mock"].as_boolean().is_(True),
        and_(
            RawPost.source.in_(CREDENTIAL_LESS_SOURCES),
            RawPost.fetched_at < REAL_DATA_CUTOFF,
        ),
    )


async def _purge_async(apply: bool) -> dict[str, Any]:
    async with AsyncSessionLocal() as session:
        count_stmt = (
            select(RawPost.source, func.count())
            .where(fabricated_filter())
            .group_by(RawPost.source)
        )
        by_source = {src: n for src, n in (await session.execute(count_stmt)).all()}
        total = sum(by_source.values())
        logger.info("Fabricated raw posts found: %s (by source: %s)", total, by_source)

        if not apply:
            return {"applied": False, "matched": total, "by_source": by_source}

        result = await session.execute(delete(RawPost).where(fabricated_filter()))
        await session.commit()
        logger.info("Deleted %s fabricated raw posts", result.rowcount)
        return {"applied": True, "deleted": result.rowcount, "by_source": by_source}


def purge_mock_posts(apply: bool = False) -> dict[str, Any]:
    """Count fabricated posts; delete them only when apply=True."""
    return asyncio.run(_purge_async(apply))
