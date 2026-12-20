"""
Bluesky Source
Searches public Bluesky posts for explicit demand phrases ("is there an app",
"someone should build") through the keyless AppView search endpoint.

Reddit closed self-service API access, so Bluesky is the largest open social
firehose left where people say out loud what they wish existed.
"""

import logging
from datetime import UTC, datetime, timedelta

import httpx

from apps.worker.sources.base import BaseSource
from apps.worker.sources.hackernews import DEMAND_PHRASES, _asks_for_product
from packages.core.dedupe import generate_url_hash
from packages.core.models import RawPost

logger = logging.getLogger(__name__)

# public.api.bsky.app answers searchPosts with 403; api.bsky.app serves it
# without auth (verified 2026-12-20).
BSKY_SEARCH_URL = "https://api.bsky.app/xrpc/app.bsky.feed.searchPosts"
BSKY_WEB_BASE = "https://bsky.app/profile"
BSKY_LOOKBACK_DAYS = 30
# The pipeline runs every 6 hours and processes 100 posts per run, so a small
# page of the newest hits per phrase keeps up without flooding the backlog.
BSKY_HITS_PER_PHRASE = 50
REQUEST_TIMEOUT = 30.0
USER_AGENT = "AppIdeaMiner/0.1 (+https://github.com/forbiddenlink/app-idea-miner)"


def _parse_ts(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


class BlueskySource(BaseSource):
    """Recent Bluesky posts that ask for a product that does not exist yet."""

    async def fetch(self) -> list[RawPost]:
        cutoff = datetime.now(tz=UTC) - timedelta(days=BSKY_LOOKBACK_DAYS)
        posts: dict[str, RawPost] = {}
        async with httpx.AsyncClient(
            timeout=REQUEST_TIMEOUT, headers={"User-Agent": USER_AGENT}
        ) as client:
            for phrase in DEMAND_PHRASES:
                try:
                    resp = await client.get(
                        BSKY_SEARCH_URL,
                        params={
                            "q": f'"{phrase}"',
                            "sort": "latest",
                            "limit": BSKY_HITS_PER_PHRASE,
                            "lang": "en",
                        },
                    )
                    resp.raise_for_status()
                    for item in resp.json().get("posts", []):
                        post = self._to_raw_post(item, phrase, cutoff)
                        if post is not None and post.url_hash not in posts:
                            posts[post.url_hash] = post
                except Exception:
                    logger.exception("Bluesky search failed for %r", phrase)

        logger.info("BlueskySource fetched %d posts", len(posts))
        return list(posts.values())

    def _to_raw_post(
        self, item: dict, phrase: str, cutoff: datetime | None = None
    ) -> RawPost | None:
        uri = item.get("uri") or ""
        author = item.get("author") or {}
        handle = author.get("handle")
        record = item.get("record") or {}
        text = (record.get("text") or "").strip()
        if not uri or not handle or not text:
            return None
        if not _asks_for_product(text, phrase):
            return None
        published_at = _parse_ts(record.get("createdAt"))
        if cutoff and published_at and published_at < cutoff:
            return None
        rkey = uri.rsplit("/", 1)[-1]
        url = f"{BSKY_WEB_BASE}/{handle}/post/{rkey}"
        title = text if len(text) <= 120 else text[:117] + "..."
        return RawPost(
            url=url,
            url_hash=generate_url_hash(url),
            title=title,
            content=text,
            source="bluesky",
            author=handle,
            published_at=published_at,
            fetched_at=datetime.now(tz=UTC),
            source_metadata={
                "uri": uri,
                "type": "demand_post",
                "matched_phrase": phrase,
                "likes": item.get("likeCount") or 0,
                "replies": item.get("replyCount") or 0,
                "reposts": item.get("repostCount") or 0,
            },
            is_processed=False,
        )
