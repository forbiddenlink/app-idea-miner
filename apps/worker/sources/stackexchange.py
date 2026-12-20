"""
Stack Exchange Source
Fetches recent questions from Software Recommendations, where every question is
someone describing software they need, plus the app-support sites (Web Apps,
Ask Different, Android) where "how do I make X do Y" questions with no answer
are feature gaps. Keyless public API (300 requests/day per IP; 4 sites x 4 runs
a day stays far under it).
"""

import html
import logging
import re
from datetime import UTC, datetime

import httpx

from apps.worker.sources.base import BaseSource
from packages.core.dedupe import generate_url_hash
from packages.core.models import RawPost

logger = logging.getLogger(__name__)

SE_API = "https://api.stackexchange.com/2.3/questions"
# Live 14-day volumes on 2026-12-20: softwarerecs 2, webapps 9, apple 27,
# android 12. superuser (75) was left out: mostly hardware and OS support.
SITES = ["softwarerecs", "webapps", "apple", "android"]
LOOKBACK_DAYS = 14
PAGE_SIZE = 100
REQUEST_TIMEOUT = 30.0

_HTML_TAG_RE = re.compile(r"<[^>]+>")


def _strip_html(text: str) -> str:
    """Remove tags and decode entities; the API returns titles like it&#39;s."""
    return html.unescape(_HTML_TAG_RE.sub("", text))


class StackExchangeSource(BaseSource):
    """
    Recent Software Recommendations questions. A question with no accepted
    answer after days is an unmet need, so it is flagged in metadata.
    """

    async def fetch(self) -> list[RawPost]:
        since = int(datetime.now(tz=UTC).timestamp()) - LOOKBACK_DAYS * 86400
        posts: list[RawPost] = []
        async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
            for site in SITES:
                try:
                    resp = await client.get(
                        SE_API,
                        params={
                            "site": site,
                            "order": "desc",
                            "sort": "creation",
                            "fromdate": since,
                            "pagesize": PAGE_SIZE,
                            "filter": "withbody",
                        },
                    )
                    resp.raise_for_status()
                    data = resp.json()
                    if data.get("quota_remaining", 1) < 10:
                        logger.warning(
                            "Stack Exchange quota low: %s", data.get("quota_remaining")
                        )
                    for item in data.get("items", []):
                        post = self._to_raw_post(item, site)
                        if post is not None:
                            posts.append(post)
                except Exception:
                    logger.exception("Stack Exchange fetch failed for %s", site)
        logger.info("StackExchangeSource fetched %d posts", len(posts))
        return posts

    def _to_raw_post(self, item: dict, site: str) -> RawPost | None:
        url = item.get("link")
        title = html.unescape(item.get("title") or "")
        if not url or not title:
            return None
        ts = item.get("creation_date")
        return RawPost(
            url=url,
            url_hash=generate_url_hash(url),
            title=title,
            content=_strip_html(item.get("body") or "").strip() or title,
            source="stackexchange",
            author=(item.get("owner") or {}).get("display_name", ""),
            published_at=datetime.fromtimestamp(ts, tz=UTC) if ts else None,
            fetched_at=datetime.now(tz=UTC),
            source_metadata={
                "site": site,
                "question_id": item.get("question_id"),
                "score": item.get("score", 0),
                "answer_count": item.get("answer_count", 0),
                "unmet": item.get("accepted_answer_id") is None,
                "tags": item.get("tags", []),
            },
            is_processed=False,
        )
