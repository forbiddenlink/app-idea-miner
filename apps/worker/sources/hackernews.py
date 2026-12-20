"""
HackerNews Source
Fetches "Ask HN" and "Show HN" posts via the public HN Firebase API.
"""

import asyncio
import html
import logging
import re
from datetime import UTC, datetime, timezone

import httpx

from apps.worker.sources.base import BaseSource
from packages.core.dedupe import generate_url_hash
from packages.core.models import RawPost

logger = logging.getLogger(__name__)

HN_API_BASE = "https://hacker-news.firebaseio.com/v0"
HN_WEB_BASE = "https://news.ycombinator.com/item?id="
REQUEST_TIMEOUT = 30.0
MAX_ITEMS_PER_FEED = 30
MAX_CONCURRENCY = 10

# Keywords that suggest an app/product idea
IDEA_KEYWORDS = re.compile(
    r"\b(app|tool|build|built|wish|need|want|idea|startup|project|product|saas|side[\s-]?project)\b",
    re.IGNORECASE,
)

_HTML_TAG_RE = re.compile(r"<[^>]+>")


def _strip_html(text: str) -> str:
    """Remove HTML tags and decode entities (&#x27; and friends) from a string."""
    return html.unescape(_HTML_TAG_RE.sub("", text))


class HackerNewsSource(BaseSource):
    """
    Fetches Ask HN and Show HN posts from the HN Firebase API,
    filtering for posts related to app/product ideas.
    """

    async def fetch(self) -> list[RawPost]:
        posts: list[RawPost] = []

        async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
            for feed, label in [
                ("askstories", "ask"),
                ("showstories", "show"),
            ]:
                try:
                    ids = await self._fetch_story_ids(client, feed)
                    items = await self._fetch_items(client, ids[:MAX_ITEMS_PER_FEED])
                    for item in items:
                        post = self._to_raw_post(item, label)
                        if post is not None:
                            posts.append(post)
                except Exception:
                    logger.exception("Error fetching %s feed", feed)

        logger.info("HackerNewsSource fetched %d posts", len(posts))
        return posts

    # ------------------------------------------------------------------

    async def _fetch_story_ids(self, client: httpx.AsyncClient, feed: str) -> list[int]:
        resp = await client.get(f"{HN_API_BASE}/{feed}.json")
        resp.raise_for_status()
        return resp.json()

    async def _fetch_items(
        self, client: httpx.AsyncClient, ids: list[int]
    ) -> list[dict]:
        """Fetch item details in parallel with bounded concurrency."""
        semaphore = asyncio.Semaphore(MAX_CONCURRENCY)

        async def _get(item_id: int) -> dict | None:
            async with semaphore:
                try:
                    resp = await client.get(f"{HN_API_BASE}/item/{item_id}.json")
                    resp.raise_for_status()
                    return resp.json()
                except Exception:
                    logger.warning("Failed to fetch HN item %s", item_id)
                    return None

        results = await asyncio.gather(*[_get(i) for i in ids])
        return [r for r in results if r]

    # ------------------------------------------------------------------

    def _to_raw_post(self, item: dict, feed_type: str) -> RawPost | None:
        """Convert an HN item dict to a RawPost, or None if irrelevant."""
        title = item.get("title", "")
        if not title:
            return None

        if not IDEA_KEYWORDS.search(title):
            return None

        hn_id = item["id"]
        url = f"{HN_WEB_BASE}{hn_id}"
        raw_text = item.get("text") or ""
        content = _strip_html(raw_text).strip() or title

        published_at = None
        ts = item.get("time")
        if ts:
            published_at = datetime.fromtimestamp(ts, tz=UTC)

        return RawPost(
            url=url,
            url_hash=generate_url_hash(url),
            title=title,
            content=content,
            source="hackernews",
            author=item.get("by", ""),
            published_at=published_at,
            fetched_at=datetime.now(tz=UTC),
            source_metadata={
                "score": item.get("score", 0),
                "comments": item.get("descendants", 0),
                "hn_id": hn_id,
                "type": feed_type,
            },
            is_processed=False,
        )


# ---------------------------------------------------------------------------
# Demand-phrase search
# ---------------------------------------------------------------------------

HN_ALGOLIA_URL = "https://hn.algolia.com/api/v1/search_by_date"
DEMAND_LOOKBACK_DAYS = 30
DEMAND_HITS_PER_PHRASE = 50

# Phrases where someone states an unmet need, not a launch. Comments carry most
# of these, so the search covers comments as well as stories.
DEMAND_PHRASES = [
    "is there an app",
    "is there a tool",
    "i wish there was",
    "i wish there were",
    "someone should build",
    "someone should make",
    "would pay for",
    "i'd pay for",
    "why is there no",
    "looking for a tool",
]

# A demand phrase only counts when the same text names a product-shaped thing.
# "I wish there was more content like this" matches the phrase but asks for nothing buildable.
PRODUCT_NOUNS = re.compile(
    r"\b(app|apps|tool|tools|software|service|website|site|extension|plugin|add-?on|saas|"
    r"api|library|platform|program|dashboard|bot|cli|integration|tracker|generator)\b",
    re.IGNORECASE,
)


DEMAND_WINDOW_CHARS = 80


def _asks_for_product(text: str, phrase: str) -> bool:
    """True when a product noun follows the demand phrase closely enough to be its object."""
    lower = text.lower()
    start = lower.find(phrase)
    while start != -1:
        window = text[start : start + len(phrase) + DEMAND_WINDOW_CHARS]
        if PRODUCT_NOUNS.search(window):
            return True
        start = lower.find(phrase, start + 1)
    return False


class HNDemandSource(BaseSource):
    """
    Searches recent HN stories and comments for explicit demand phrases
    ("is there an app", "would pay for") via the public Algolia API.

    The front-page feeds in HackerNewsSource repeat between runs and mostly
    carry launches; these hits are people asking for something that does not
    exist yet, which is the signal the clustering and scoring want.
    """

    async def fetch(self) -> list[RawPost]:
        since = int(datetime.now(tz=UTC).timestamp()) - DEMAND_LOOKBACK_DAYS * 86400
        posts: dict[str, RawPost] = {}
        async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
            for phrase in DEMAND_PHRASES:
                try:
                    resp = await client.get(
                        HN_ALGOLIA_URL,
                        params={
                            "query": f'"{phrase}"',
                            "tags": "(story,comment)",
                            "numericFilters": f"created_at_i>{since}",
                            "hitsPerPage": DEMAND_HITS_PER_PHRASE,
                        },
                    )
                    resp.raise_for_status()
                    for hit in resp.json().get("hits", []):
                        post = self._to_raw_post(hit, phrase)
                        if post is not None and post.url_hash not in posts:
                            posts[post.url_hash] = post
                except Exception:
                    logger.exception("HN demand search failed for %r", phrase)

        logger.info("HNDemandSource fetched %d posts", len(posts))
        return list(posts.values())

    def _to_raw_post(self, hit: dict, phrase: str) -> RawPost | None:
        object_id = hit.get("objectID")
        if not object_id:
            return None
        body = _strip_html(
            hit.get("comment_text") or hit.get("story_text") or ""
        ).strip()
        # The phrase must appear in the text itself: Algolia also matches titles
        # of the parent story, which would attribute someone else's words.
        text = body + " " + (hit.get("title") or "")
        if not _asks_for_product(text, phrase):
            return None
        is_comment = bool(hit.get("comment_text"))
        title = hit.get("title") or (body[:117] + "..." if len(body) > 120 else body)
        if not title:
            return None
        url = f"{HN_WEB_BASE}{object_id}"
        ts = hit.get("created_at_i")
        return RawPost(
            url=url,
            url_hash=generate_url_hash(url),
            title=title,
            content=body or title,
            source="hackernews",
            author=hit.get("author") or "",
            published_at=datetime.fromtimestamp(ts, tz=UTC) if ts else None,
            fetched_at=datetime.now(tz=UTC),
            source_metadata={
                "hn_id": object_id,
                "type": "demand_comment" if is_comment else "demand_story",
                "matched_phrase": phrase,
                "score": hit.get("points") or 0,
                "parent_story": hit.get("story_title"),
            },
            is_processed=False,
        )
