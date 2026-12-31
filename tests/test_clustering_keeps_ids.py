"""A re-cluster must keep the id and age of clusters that are still there.

Bookmarks and shared links store the cluster id, and the dashboard counts
clusters created this week, so handing out new ids on every daily run broke both.
"""

from contextlib import asynccontextmanager
from datetime import UTC, datetime
from types import SimpleNamespace

import numpy as np
import pytest
from sqlalchemy import select

from apps.worker.tasks import clustering
from packages.core.models import Cluster, ClusterMembership, IdeaCandidate, RawPost

pytestmark = pytest.mark.requires_db

FIRST_SEEN = datetime(2026, 11, 1, tzinfo=UTC)


async def _ideas(db_session, topic: str, count: int) -> list[IdeaCandidate]:
    ideas = []
    for n in range(count):
        post = RawPost(
            url=f"https://example.com/{topic}-{n}",
            url_hash=f"{topic}{n}",
            title=f"{topic} {n}",
            source="hackernews",
            author=f"{topic}-{n}",
            source_metadata={},
        )
        db_session.add(post)
        await db_session.flush()
        idea = IdeaCandidate(
            raw_post_id=post.id,
            problem_statement=f"{topic} idea {n}",
            sentiment="neutral",
            sentiment_score=0.0,
            quality_score=0.9,
            domain="other",
            is_valid=True,
        )
        db_session.add(idea)
        await db_session.flush()
        ideas.append(idea)
    return ideas


async def _saved_cluster(db_session, label: str, ideas: list[IdeaCandidate]):
    cluster = Cluster(
        label=label, keywords=[label], idea_count=len(ideas), created_at=FIRST_SEEN
    )
    db_session.add(cluster)
    await db_session.flush()
    for idea in ideas:
        db_session.add(
            ClusterMembership(
                cluster_id=cluster.id, idea_id=idea.id, similarity_score=0.9
            )
        )
    await db_session.commit()
    return cluster.id


@pytest.fixture
def recluster(db_session, monkeypatch):
    """Run the task with clusters fixed by the first word of each idea."""

    @asynccontextmanager
    async def session():
        yield db_session

    async def nothing():
        return None

    def by_topic(texts, min_cluster_size):
        topics = sorted({t.split()[0] for t in texts})
        return SimpleNamespace(
            labels=np.array([topics.index(t.split()[0]) for t in texts]),
            n_clusters=len(topics),
            n_noise=0,
            keywords={i: [(t, 1.0)] for i, t in enumerate(topics)},
            probabilities=None,
        )

    monkeypatch.setattr(clustering, "AsyncSessionLocal", session)
    monkeypatch.setattr(clustering, "run_clustering_algorithm", by_topic)
    monkeypatch.setattr(clustering, "_relabel_top_clusters", lambda created: 0)
    monkeypatch.setattr(clustering, "invalidate_clusters_cache", nothing)
    monkeypatch.setattr(clustering, "invalidate_analytics_cache", nothing)
    monkeypatch.setattr(clustering, "schedule_notion_sync", nothing)

    async def run():
        await clustering._run_clustering_async(0.3, 3, True)
        rows = await db_session.execute(
            select(Cluster.id, Cluster.created_at, Cluster.keywords, Cluster.idea_count)
        )
        return {row.keywords[0]: row for row in rows}

    return run


@pytest.mark.asyncio
async def test_a_cluster_that_grew_keeps_its_id_and_age(db_session, recluster):
    books = await _ideas(db_session, "books", 5)
    old_id = await _saved_cluster(db_session, "books", books[:3])

    after = await recluster()

    assert after["books"].id == old_id
    assert after["books"].created_at == FIRST_SEEN
    assert after["books"].idea_count == 5


@pytest.mark.asyncio
async def test_a_new_cluster_gets_a_new_id_and_date(db_session, recluster):
    books = await _ideas(db_session, "books", 3)
    old_id = await _saved_cluster(db_session, "books", books)
    await _ideas(db_session, "music", 3)

    after = await recluster()

    assert after["books"].id == old_id
    assert after["music"].id != old_id
    assert after["music"].created_at > FIRST_SEEN


@pytest.mark.asyncio
async def test_a_split_cluster_passes_its_id_to_one_part_only(db_session, recluster):
    books = await _ideas(db_session, "books", 4)
    music = await _ideas(db_session, "music", 3)
    old_id = await _saved_cluster(db_session, "mixed", books + music)

    after = await recluster()

    assert after["books"].id == old_id
    assert after["music"].id != old_id


@pytest.mark.asyncio
async def test_merged_clusters_keep_the_id_of_the_larger_one(db_session, recluster):
    books = await _ideas(db_session, "books", 7)
    small = await _saved_cluster(db_session, "small", books[:3])
    large = await _saved_cluster(db_session, "large", books[3:])

    after = await recluster()

    assert after["books"].id == large
    assert after["books"].id != small
