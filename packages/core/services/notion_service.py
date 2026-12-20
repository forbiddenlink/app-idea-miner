"""
Notion service for syncing top-quality idea clusters to the "Ideas Pipeline" database.

Idempotent: queries the data source by the "Source ID" property before writing, so
re-runs PATCH the existing page instead of creating a duplicate.

No-ops (fail open) when NOTION_API_KEY / NOTION_IDEAS_DB_ID are not configured, so a
missing Notion setup never breaks a clustering run.
"""

import logging
import os
from datetime import UTC, datetime
from typing import Any

import httpx

logger = logging.getLogger(__name__)


class NotionService:
    """Service for pushing clusters to the Notion Ideas Pipeline data source."""

    NOTION_VERSION = "2025-09-03"
    API_BASE = "https://api.notion.com/v1"
    REQUEST_TIMEOUT = 10.0
    # Jaccard overlap of keyword sets at which a Notion row is the same idea.
    KEYWORD_OVERLAP_MIN = 0.5

    def __init__(
        self,
        api_key: str | None = None,
        data_source_id: str | None = None,
    ) -> None:
        self.api_key = api_key if api_key is not None else os.getenv("NOTION_API_KEY")
        self.data_source_id = (
            data_source_id
            if data_source_id is not None
            else os.getenv("NOTION_IDEAS_DB_ID")
        )
        self.enabled = bool(self.api_key and self.data_source_id)

        if not self.enabled:
            logger.warning(
                "NOTION_API_KEY or NOTION_IDEAS_DB_ID not set. Notion sink disabled."
            )

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Notion-Version": self.NOTION_VERSION,
            "Content-Type": "application/json",
        }

    async def push_cluster(
        self, cluster: Any, top_competitors: list[dict] | None = None
    ) -> bool:
        """
        Push a single cluster to the Notion Ideas Pipeline database.

        Queries for an existing page by "Source ID" first (idempotency key), then
        PATCHes it if found, or POSTs a new page otherwise.

        Args:
            cluster: A Cluster model instance (label, description, keywords, id)
            top_competitors: Optional ranked ``[{"name", "count"}]`` incumbent
                mentions for this cluster (market-gap signal), rendered into Notes.

        Returns:
            True if the page was created or updated, False otherwise (including no-op
            when the Notion sink is not configured).
        """
        if not self.enabled:
            logger.info(
                f"Notion sink disabled - skipping push for cluster {getattr(cluster, 'id', 'unknown')}"
            )
            return False

        source_id = str(cluster.id)

        try:
            existing_page_id = await self._find_existing_page(
                source_id, cluster.label, cluster.keywords or []
            )
            properties = self._build_properties(cluster, top_competitors)
            if existing_page_id:
                # Status, Context and Date Added belong to the human once the row
                # exists; re-sending them would undo manual triage every run.
                for curated in ("Status", "Context", "Date Added"):
                    properties.pop(curated, None)

            async with httpx.AsyncClient(timeout=self.REQUEST_TIMEOUT) as client:
                if existing_page_id:
                    response = await client.patch(
                        f"{self.API_BASE}/pages/{existing_page_id}",
                        headers=self._headers(),
                        json={"properties": properties},
                    )
                else:
                    response = await client.post(
                        f"{self.API_BASE}/pages",
                        headers=self._headers(),
                        json={
                            "parent": {"data_source_id": self.data_source_id},
                            "properties": properties,
                        },
                    )

                if response.status_code in (200, 201):
                    logger.info(f"Notion push succeeded for cluster {source_id}")
                    return True
                else:
                    logger.error(
                        f"Notion push failed for cluster {source_id}: "
                        f"{response.status_code} - {response.text}"
                    )
                    return False

        except Exception as e:
            logger.error(f"Notion push error for cluster {source_id}: {e}")
            return False

    async def _find_existing_page(
        self, source_id: str, label: str, keywords: list[str]
    ) -> str | None:
        """
        Find the page for this cluster by "Source ID", title, or keyword line.

        Clustering rebuilds every cluster each run, so cluster ids are not stable.
        Matching on the label as well keeps the same idea on one Notion row; the
        PATCH then moves the row's Source ID to the new cluster id.

        Args:
            source_id: str(cluster.id)
            label: cluster.label, written to the "Idea" title property
            keywords: cluster.keywords. Labels change between runs, so rows
                whose Notes contain any of the top three keywords are fetched
                and re-checked in code (_page_matches) for keyword-set overlap.

        Returns:
            The existing page id, or None if no match was found (or the query failed).
        """
        clauses: list[dict[str, Any]] = [
            {"property": "Source ID", "rich_text": {"equals": source_id}},
            {"property": "Idea", "title": {"equals": label}},
        ]
        # Candidate rows for the keyword-overlap check in _page_matches.
        clauses.extend(
            {"property": "Notes", "rich_text": {"contains": keyword}}
            for keyword in keywords[:3]
        )
        query_payload = {"filter": {"or": clauses}, "page_size": 100}

        async with httpx.AsyncClient(timeout=self.REQUEST_TIMEOUT) as client:
            response = await client.post(
                f"{self.API_BASE}/data_sources/{self.data_source_id}/query",
                headers=self._headers(),
                json=query_payload,
            )

            if response.status_code != 200:
                logger.warning(
                    f"Notion idempotency query failed: "
                    f"{response.status_code} - {response.text}"
                )
                return None

            for page in response.json().get("results", []):
                if self._page_matches(page, source_id, label, keywords):
                    return page["id"]
            return None

    @staticmethod
    def _page_matches(
        page: dict[str, Any], source_id: str, label: str, keywords: list[str]
    ) -> bool:
        """
        Confirm a query hit really is this cluster.

        Clusters are rebuilt every run, so the same need comes back with a new
        id, often a new LLM label, and a keyword list that has drifted by a few
        words. A row counts as this cluster when the two keyword sets overlap by
        at least KEYWORD_OVERLAP_MIN (Jaccard). On 2026-12-20 an exact-line match
        let "Subscription management..." and "Tools to audit... subscription
        costs" become two rows while sharing 8 of 12 keywords.
        """
        props = page.get("properties", {})

        def plain(name: str, kind: str) -> str:
            parts = props.get(name, {}).get(kind) or []
            return "".join(p.get("plain_text", "") for p in parts)

        if plain("Source ID", "rich_text") == source_id:
            return True
        if plain("Idea", "title") == label:
            return True
        ours = {k.strip().lower() for k in keywords if k.strip()}
        if not ours:
            return False
        for line in plain("Notes", "rich_text").splitlines():
            if line.startswith("Keywords: "):
                theirs = {
                    k.strip().lower()
                    for k in line[len("Keywords: ") :].split(",")
                    if k.strip()
                }
                if not theirs:
                    return False
                overlap = len(ours & theirs) / len(ours | theirs)
                return overlap >= NotionService.KEYWORD_OVERLAP_MIN
        return False

    def _build_properties(
        self, cluster: Any, top_competitors: list[dict] | None = None
    ) -> dict[str, Any]:
        """
        Map a Cluster to Notion page properties.

        Only sets the fields the miner owns (Idea, Notes, Context, Status, Date Added,
        Source ID). Potential Revenue/Confidence/Complexity/Skill Fit/Stack are left
        untouched for manual curation. Competitor mentions are appended to Notes
        rather than a dedicated property so no Notion DB schema change is required.
        """
        keywords = ", ".join(cluster.keywords or [])
        description = cluster.description or ""
        notes = f"{description}\nKeywords: {keywords}"
        if top_competitors:
            incumbents = ", ".join(
                f"{c['name']} ({c['count']})" for c in top_competitors
            )
            notes += f"\nIncumbents mentioned: {incumbents}"
        notes += "\n[auto-mined by app-idea-miner]"

        today = datetime.now(UTC).date().isoformat()

        return {
            "Idea": {"title": [{"text": {"content": cluster.label}}]},
            "Notes": {"rich_text": [{"text": {"content": notes}}]},
            "Context": {"select": {"name": "Personal"}},
            "Status": {"select": {"name": "Idea"}},
            "Date Added": {"date": {"start": today}},
            "Source ID": {"rich_text": [{"text": {"content": str(cluster.id)}}]},
        }
