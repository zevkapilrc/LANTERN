import hashlib
import logging
import time
from typing import Any
from uuid import UUID

import httpx
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from lantern.config import get_settings
from lantern.errors import ServiceError
from lantern.models import KnowledgeItem, TavilySearch
from lantern.schemas import (
    KnowledgeItemCreate,
    KnowledgeItemUpdate,
    TavilySearchRequest,
)

logger = logging.getLogger(__name__)


class ResearchService:
    def __init__(self) -> None:
        self._cache: dict[str, tuple[float, list[dict[str, Any]]]] = {}

    def status(self) -> dict[str, Any]:
        settings = get_settings()
        configured = settings.tavily_api_key is not None and bool(
            settings.tavily_api_key.get_secret_value().strip()
        )
        return {
            "configured": configured,
            "search_depths": ["basic", "advanced"],
            "message": (
                "Tavily search is configured."
                if configured
                else (
                    "Tavily search is not configured. "
                    "Saved sources and manual URLs remain available."
                )
            ),
        }

    async def search(
        self,
        session: Session,
        *,
        user_id: UUID,
        project_id: UUID,
        payload: TavilySearchRequest,
    ) -> dict[str, Any]:
        settings = get_settings()
        if settings.tavily_api_key is None:
            raise ServiceError(
                503,
                "tavily_not_configured",
                "Tavily search is not configured.",
            )
        key = hashlib.sha256(
            f"{payload.query}|{payload.search_depth}|{payload.max_results}".encode()
        ).hexdigest()
        cached = self._cache.get(key)
        now = time.monotonic()
        if cached and now - cached[0] < 900:
            results = cached[1]
        else:
            try:
                async with httpx.AsyncClient(
                    timeout=30,
                    follow_redirects=False,
                ) as client:
                    response = await client.post(
                        "https://api.tavily.com/search",
                        json={
                            "api_key": settings.tavily_api_key.get_secret_value(),
                            "query": payload.query,
                            "search_depth": payload.search_depth,
                            "max_results": payload.max_results,
                            "include_answer": False,
                            "include_raw_content": False,
                        },
                    )
            except httpx.TimeoutException as exc:
                raise ServiceError(
                    504,
                    "tavily_timeout",
                    "Tavily search timed out.",
                ) from exc
            except httpx.RequestError as exc:
                raise ServiceError(
                    502,
                    "tavily_transport_error",
                    "Tavily search failed.",
                ) from exc
            if not response.is_success:
                raise ServiceError(
                    502,
                    "tavily_search_failed",
                    "Tavily rejected or failed the search request.",
                    {"upstream_status": response.status_code},
                )
            try:
                body = response.json()
            except ValueError as exc:
                raise ServiceError(
                    502,
                    "tavily_invalid_response",
                    "Tavily returned an invalid response.",
                ) from exc
            raw_results = body.get("results") if isinstance(body, dict) else None
            if not isinstance(raw_results, list):
                raise ServiceError(
                    502,
                    "tavily_invalid_response",
                    "Tavily returned no valid search results.",
                )
            seen: set[str] = set()
            results = []
            for raw in raw_results:
                if not isinstance(raw, dict):
                    continue
                url = raw.get("url")
                title = raw.get("title")
                content = raw.get("content")
                if not isinstance(url, str) or not isinstance(title, str):
                    continue
                try:
                    normalized = httpx.URL(url)
                    if normalized.scheme not in {"http", "https"}:
                        continue
                    normalized_url = f"{normalized.scheme}://{normalized.host}{normalized.path}"
                except (httpx.InvalidURL, ValueError):
                    continue
                if normalized_url in seen:
                    continue
                seen.add(normalized_url)
                score = raw.get("score")
                results.append(
                    {
                        "title": title.strip()[:500] or "Untitled source",
                        "url": normalized_url,
                        "content": content.strip()[:20_000] if isinstance(content, str) else "",
                        "score": score if isinstance(score, (int, float)) else None,
                        "published_date": (
                            raw.get("published_date")
                            if isinstance(raw.get("published_date"), str)
                            else None
                        ),
                    }
                )
                if len(results) >= payload.max_results:
                    break
            self._cache[key] = (now, results)

        record = TavilySearch(
            user_id=user_id,
            project_id=project_id,
            query=payload.query,
            search_depth=payload.search_depth,
            results_json=results,
            result_count=len(results),
        )
        session.add(record)
        session.commit()
        return {
            "id": record.id,
            "query": record.query,
            "search_depth": record.search_depth,
            "result_count": record.result_count,
            "results": results,
            "created_at": record.created_at,
        }

    def history(
        self,
        session: Session,
        *,
        user_id: UUID,
        project_id: UUID,
        page: int,
        page_size: int,
    ) -> dict[str, Any]:
        statement = (
            select(TavilySearch)
            .where(
                TavilySearch.user_id == user_id,
                TavilySearch.project_id == project_id,
            )
            .order_by(TavilySearch.created_at.desc(), TavilySearch.id)
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        items = list(session.scalars(statement))
        total = int(
            session.scalar(
                select(func.count())
                .select_from(TavilySearch)
                .where(
                    TavilySearch.user_id == user_id,
                    TavilySearch.project_id == project_id,
                )
            )
            or 0
        )
        return {
            "items": [
                {
                    "id": item.id,
                    "query": item.query,
                    "search_depth": item.search_depth,
                    "result_count": item.result_count,
                    "results": item.results_json,
                    "created_at": item.created_at,
                }
                for item in items
            ],
            "total": total,
            "page": page,
            "page_size": page_size,
            "pages": (total + page_size - 1) // page_size,
        }


class KnowledgeService:
    @staticmethod
    def _get(
        session: Session,
        *,
        user_id: UUID,
        project_id: UUID,
        item_id: UUID,
    ) -> KnowledgeItem:
        item = session.scalar(
            select(KnowledgeItem).where(
                KnowledgeItem.id == item_id,
                KnowledgeItem.owner_user_id == user_id,
                KnowledgeItem.project_id == project_id,
            )
        )
        if item is None:
            raise ServiceError(404, "knowledge_item_not_found", "Knowledge item not found.")
        return item

    def create(
        self,
        session: Session,
        *,
        user_id: UUID,
        project_id: UUID,
        payload: KnowledgeItemCreate,
    ) -> KnowledgeItem:
        item = KnowledgeItem(
            owner_user_id=user_id,
            project_id=project_id,
            title=payload.title,
            item_type=payload.item_type,
            content=payload.content,
            source_url=payload.source_url,
            tags_json=payload.tags,
            metadata_json=payload.metadata,
            archived=False,
        )
        session.add(item)
        session.commit()
        return item

    def list(
        self,
        session: Session,
        *,
        user_id: UUID,
        project_id: UUID,
        page: int,
        page_size: int,
        query: str | None,
        item_type: str | None,
        archived: bool,
    ) -> dict[str, Any]:
        statement = select(KnowledgeItem).where(
            KnowledgeItem.owner_user_id == user_id,
            KnowledgeItem.project_id == project_id,
            KnowledgeItem.archived.is_(archived),
        )
        if item_type:
            statement = statement.where(KnowledgeItem.item_type == item_type)
        if query:
            pattern = f"%{query}%"
            statement = statement.where(
                KnowledgeItem.title.ilike(pattern) | KnowledgeItem.content.ilike(pattern)
            )
        statement = (
            statement.order_by(KnowledgeItem.updated_at.desc(), KnowledgeItem.id)
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        items = list(session.scalars(statement))
        count_statement = (
            select(func.count())
            .select_from(KnowledgeItem)
            .where(
                KnowledgeItem.owner_user_id == user_id,
                KnowledgeItem.project_id == project_id,
                KnowledgeItem.archived.is_(archived),
            )
        )
        if item_type:
            count_statement = count_statement.where(KnowledgeItem.item_type == item_type)
        if query:
            pattern = f"%{query}%"
            count_statement = count_statement.where(
                KnowledgeItem.title.ilike(pattern) | KnowledgeItem.content.ilike(pattern)
            )
        total = int(session.scalar(count_statement) or 0)
        return {
            "items": items,
            "total": total,
            "page": page,
            "page_size": page_size,
            "pages": (total + page_size - 1) // page_size,
        }

    def get(
        self,
        session: Session,
        *,
        user_id: UUID,
        project_id: UUID,
        item_id: UUID,
    ) -> KnowledgeItem:
        return self._get(
            session,
            user_id=user_id,
            project_id=project_id,
            item_id=item_id,
        )

    def update(
        self,
        session: Session,
        *,
        user_id: UUID,
        project_id: UUID,
        item_id: UUID,
        payload: KnowledgeItemUpdate,
    ) -> KnowledgeItem:
        item = self._get(
            session,
            user_id=user_id,
            project_id=project_id,
            item_id=item_id,
        )
        for field in (
            "title",
            "item_type",
            "content",
            "source_url",
            "archived",
        ):
            if field in payload.model_fields_set:
                setattr(item, field, getattr(payload, field))
        if "tags" in payload.model_fields_set:
            item.tags_json = payload.tags or []
        if "metadata" in payload.model_fields_set:
            item.metadata_json = payload.metadata or {}
        session.commit()
        return item

    def delete(
        self,
        session: Session,
        *,
        user_id: UUID,
        project_id: UUID,
        item_id: UUID,
    ) -> None:
        item = self._get(
            session,
            user_id=user_id,
            project_id=project_id,
            item_id=item_id,
        )
        session.delete(item)
        session.commit()


research_service = ResearchService()
knowledge_service = KnowledgeService()
