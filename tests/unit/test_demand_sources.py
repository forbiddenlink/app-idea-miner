"""Unit tests for the keyless demand sources: HN demand-phrase search and Stack Exchange."""

from apps.worker.sources.hackernews import HNDemandSource, _asks_for_product
from apps.worker.sources.stackexchange import StackExchangeSource


class TestAsksForProduct:
    def test_product_noun_after_phrase_counts(self):
        assert _asks_for_product(
            "Honestly someone should build an app for this", "someone should build"
        )

    def test_phrase_without_product_is_rejected(self):
        assert not _asks_for_product(
            "I wish there was more content like this", "i wish there was"
        )

    def test_product_noun_far_from_phrase_is_rejected(self):
        text = "I wish there was " + "x" * 200 + " and my app is fine"
        assert not _asks_for_product(text, "i wish there was")

    def test_second_occurrence_can_match(self):
        text = "I wish there was time. Also I wish there was a tool for invoices."
        assert _asks_for_product(text, "i wish there was")


class TestHNDemandToRawPost:
    def _hit(self, **kw):
        base = {
            "objectID": "123",
            "comment_text": "<p>Is there an app that tracks my plant watering? I&#x27;d pay.</p>",
            "author": "pg",
            "created_at_i": 1_800_000_000,
            "story_title": "Ask HN: What do you wish existed?",
        }
        base.update(kw)
        return base

    def test_comment_hit_becomes_post(self):
        post = HNDemandSource()._to_raw_post(self._hit(), "is there an app")
        assert post is not None
        assert post.source == "hackernews"
        assert post.url == "https://news.ycombinator.com/item?id=123"
        assert "I'd pay" in post.content  # entities decoded, tags stripped
        assert post.source_metadata["type"] == "demand_comment"
        assert post.source_metadata["matched_phrase"] == "is there an app"

    def test_hit_without_phrase_in_own_text_is_dropped(self):
        hit = self._hit(comment_text="Great post, thanks.")
        assert HNDemandSource()._to_raw_post(hit, "is there an app") is None

    def test_missing_id_is_dropped(self):
        assert (
            HNDemandSource()._to_raw_post(self._hit(objectID=None), "is there an app")
            is None
        )


class TestStackExchangeToRawPost:
    def _item(self, **kw):
        base = {
            "link": "https://softwarerecs.stackexchange.com/questions/1/x",
            "title": "Offline budgeting app with CSV import?",
            "body": "<p>I need a <b>budget</b> app.</p>",
            "creation_date": 1_800_000_000,
            "question_id": 1,
            "score": 3,
            "answer_count": 0,
            "tags": ["budgeting"],
            "owner": {"display_name": "asker"},
        }
        base.update(kw)
        return base

    def test_unanswered_question_is_unmet(self):
        post = StackExchangeSource()._to_raw_post(self._item(), "softwarerecs")
        assert post is not None
        assert post.source == "stackexchange"
        assert post.content == "I need a budget app."
        assert post.source_metadata["unmet"] is True

    def test_accepted_answer_is_not_unmet(self):
        post = StackExchangeSource()._to_raw_post(
            self._item(accepted_answer_id=9), "softwarerecs"
        )
        assert post.source_metadata["unmet"] is False

    def test_missing_link_is_dropped(self):
        assert (
            StackExchangeSource()._to_raw_post(self._item(link=None), "softwarerecs")
            is None
        )


class TestBlueskyToRawPost:
    from apps.worker.sources.bluesky import BlueskySource as _Src

    def _item(
        self,
        text="Is there an app that tracks my plant watering?",
        created="2026-12-18T10:00:00Z",
    ):
        return {
            "uri": "at://did:plc:abc/app.bsky.feed.post/3n54abc",
            "author": {"handle": "someone.bsky.social"},
            "record": {"text": text, "createdAt": created},
            "likeCount": 3,
        }

    def test_demand_post_becomes_raw_post(self):
        post = self._Src()._to_raw_post(self._item(), "is there an app")
        assert post is not None
        assert post.url == "https://bsky.app/profile/someone.bsky.social/post/3n54abc"
        assert post.source == "bluesky"
        assert post.author == "someone.bsky.social"
        assert post.source_metadata["likes"] == 3
        assert post.published_at.year == 2026

    def test_phrase_without_product_is_dropped(self):
        item = self._item(text="I wish there was more snow this year")
        assert self._Src()._to_raw_post(item, "i wish there was") is None

    def test_post_older_than_cutoff_is_dropped(self):
        from datetime import UTC, datetime

        cutoff = datetime(2026, 12, 19, tzinfo=UTC)
        assert self._Src()._to_raw_post(self._item(), "is there an app", cutoff) is None

    def test_missing_handle_is_dropped(self):
        item = self._item()
        item["author"] = {}
        assert self._Src()._to_raw_post(item, "is there an app") is None


class TestStackExchangeEntities:
    def test_title_entities_are_decoded(self):
        item = {
            "link": "https://webapps.stackexchange.com/q/1",
            "title": "Why can&#39;t I hide the panel?",
            "body": "<p>It&#39;s always there</p>",
            "creation_date": 1766000000,
        }
        post = StackExchangeSource()._to_raw_post(item, "webapps")
        assert post.title == "Why can't I hide the panel?"
        assert post.content == "It's always there"
