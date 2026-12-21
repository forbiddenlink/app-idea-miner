"""cluster_signals: demand signals that feed score_cluster."""

from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

from apps.worker.tasks.clustering import cluster_signals


def _idea(post_id, wtp=False, extracted=None):
    return SimpleNamespace(
        raw_post_id=post_id,
        has_wtp_signal=wtp,
        extracted_at=extracted or datetime(2026, 12, 1, tzinfo=UTC),
    )


def test_counts_distinct_authors_per_source():
    p1, p2, p3 = uuid4(), uuid4(), uuid4()
    meta = {
        p1: ("alice", "hackernews", None),
        p2: ("alice", "hackernews", None),
        p3: ("alice", "stackexchange", None),
    }
    s = cluster_signals([_idea(p1), _idea(p2), _idea(p3)], meta)
    assert s["distinct_authors"] == 2
    assert s["source_count"] == 2


def test_anonymous_posts_count_separately():
    p1, p2 = uuid4(), uuid4()
    meta = {p1: ("", "rss", None), p2: ("", "rss", None)}
    assert cluster_signals([_idea(p1), _idea(p2)], meta)["distinct_authors"] == 2


def test_wtp_share_and_published_timestamps():
    p1, p2 = uuid4(), uuid4()
    published = datetime(2026, 11, 2, tzinfo=UTC)
    meta = {p1: ("a", "hackernews", published), p2: ("b", "hackernews", None)}
    s = cluster_signals([_idea(p1, wtp=True), _idea(p2)], meta)
    assert s["wtp_share"] == 0.5
    assert s["timestamps"][0] == published
    assert s["timestamps"][1] == datetime(2026, 12, 1, tzinfo=UTC)


def test_empty_cluster():
    s = cluster_signals([], {})
    assert s["distinct_authors"] == 0 and s["wtp_share"] == 0.0


class TestRelabelTopClusters:
    def test_only_top_clusters_get_llm_labels(self, monkeypatch):
        from types import SimpleNamespace

        from apps.worker.tasks import clustering as task

        monkeypatch.setattr(task, "LLM_LABEL_TOP_CLUSTERS", 2)
        monkeypatch.setattr(
            task, "label_cluster_llm", lambda texts: f"Named {texts[0]}"
        )
        clusters = [
            (SimpleNamespace(label="raw a", quality_score=0.2), ["a"]),
            (SimpleNamespace(label="raw b", quality_score=0.9), ["b"]),
            (SimpleNamespace(label="raw c", quality_score=0.5), ["c"]),
        ]
        assert task._relabel_top_clusters(clusters) == 2
        assert [c.label for c, _ in clusters] == ["raw a", "Named b", "Named c"]

    def test_failed_llm_keeps_representative_label(self, monkeypatch):
        from types import SimpleNamespace

        from apps.worker.tasks import clustering as task

        monkeypatch.setattr(task, "label_cluster_llm", lambda texts: None)
        cluster = SimpleNamespace(label="raw", quality_score=0.9)
        assert task._relabel_top_clusters([(cluster, ["x"])]) == 0
        assert cluster.label == "raw"


class TestLabelClusterLlmGate:
    def test_disabled_without_flag(self, monkeypatch):
        from packages.core.nlp import label_cluster_llm

        monkeypatch.delenv("USE_LLM_EXTRACTION", raising=False)
        assert label_cluster_llm(["something"]) is None

    @staticmethod
    def _call_with_label(monkeypatch, label: str):
        from unittest.mock import MagicMock, patch

        from packages.core.nlp import LLMClusterLabel, label_cluster_llm

        monkeypatch.setenv("USE_LLM_EXTRACTION", "true")
        monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
        response = MagicMock(parsed_output=LLMClusterLabel(label=label))
        client = MagicMock()
        client.messages.parse.return_value = response
        with patch("anthropic.Anthropic", return_value=client):
            return label_cluster_llm(["something"])

    def test_keeps_twelve_word_label(self, monkeypatch):
        label = "Founder guidance and community for startup decisions, cofounders, and failure recovery"
        assert self._call_with_label(monkeypatch, label) == label

    def test_rejects_runaway_label(self, monkeypatch):
        label = " ".join(["word"] * 20)
        assert self._call_with_label(monkeypatch, label) is None


class TestReduceForDensity:
    def test_small_input_is_left_alone(self):
        import numpy as np

        from packages.core.clustering import ClusterEngine

        emb = np.random.default_rng(0).normal(size=(10, 384))
        assert ClusterEngine()._reduce_for_density(emb) is emb

    def test_large_input_is_reduced(self):
        import numpy as np

        from packages.core.clustering import ClusterEngine

        engine = ClusterEngine()
        emb = np.random.default_rng(0).normal(size=(60, 384))
        assert engine._reduce_for_density(emb).shape == (60, engine.UMAP_COMPONENTS)


class TestRebuildIsAtomic:
    """A failed or empty rebuild must leave the previous clusters in place."""

    @staticmethod
    def _session(ideas):
        from unittest.mock import AsyncMock, MagicMock

        session = MagicMock()
        result = MagicMock()
        result.scalars.return_value.all.return_value = ideas
        session.execute = AsyncMock(return_value=result)
        session.commit = AsyncMock()
        session.rollback = AsyncMock()
        session.flush = AsyncMock()
        return session

    @staticmethod
    def _run(monkeypatch, session):
        import asyncio
        from contextlib import asynccontextmanager

        from apps.worker.tasks import clustering as task

        @asynccontextmanager
        async def fake_session_local():
            yield session

        monkeypatch.setattr(task, "AsyncSessionLocal", fake_session_local)
        return asyncio.run(task._run_clustering_async(0.3, 3, True))

    def test_failure_after_delete_commits_nothing(self, monkeypatch):
        from types import SimpleNamespace

        import pytest

        from apps.worker.tasks import clustering as task

        async def no_meta(session, ideas):
            return {}

        def boom(*args, **kwargs):
            raise RuntimeError("clustering blew up")

        monkeypatch.setattr(task, "_load_post_meta", no_meta)
        monkeypatch.setattr(task, "run_clustering_algorithm", boom)
        session = self._session([SimpleNamespace(problem_statement="x")])

        with pytest.raises(RuntimeError):
            self._run(monkeypatch, session)
        session.commit.assert_not_awaited()
        session.rollback.assert_awaited()

    def test_empty_fetch_keeps_old_clusters(self, monkeypatch):
        session = self._session([])
        assert self._run(monkeypatch, session)["clusters_created"] == 0
        session.commit.assert_not_awaited()


def test_llm_label_longer_than_the_column_is_rejected(monkeypatch):
    """14 words of 30 chars passes the word cap but overflows String(255)."""
    label = " ".join(["x" * 30] * 14)
    assert TestLabelClusterLlmGate._call_with_label(monkeypatch, label) is None
