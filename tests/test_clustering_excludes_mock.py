"""Fabricated Reddit mock posts saved before the ingestion filter must not be clustered."""

import pytest

from apps.worker.tasks.clustering import clusterable_ideas_stmt
from packages.core.models import IdeaCandidate, RawPost

pytestmark = pytest.mark.requires_db


async def _post_with_idea(db_session, n: int, **post_kwargs) -> IdeaCandidate:
    post = RawPost(
        url=f"https://example.com/p-{n}",
        url_hash=f"mockhash{n}",
        title=f"Post {n}",
        source="reddit",
        **post_kwargs,
    )
    db_session.add(post)
    await db_session.flush()
    idea = IdeaCandidate(
        raw_post_id=post.id,
        problem_statement=f"Need number {n}",
        sentiment="neutral",
        sentiment_score=0.0,
        quality_score=0.9,
        domain="other",
        is_valid=True,
    )
    db_session.add(idea)
    await db_session.flush()
    return idea


@pytest.mark.asyncio
async def test_mock_posts_are_not_clusterable(db_session):
    real = await _post_with_idea(db_session, 1, author="someone", source_metadata={})
    await _post_with_idea(db_session, 2, author="x", source_metadata={"mock": True})
    await _post_with_idea(db_session, 3, author="mock_user", source_metadata={})
    await _post_with_idea(db_session, 4, author="maker_mock", source_metadata={})
    no_author = await _post_with_idea(db_session, 5, author=None, source_metadata={})
    await db_session.commit()

    ideas = (await db_session.execute(clusterable_ideas_stmt(0.3))).scalars().all()

    assert {i.id for i in ideas} == {real.id, no_author.id}
