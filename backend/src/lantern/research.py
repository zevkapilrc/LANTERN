from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from lantern.errors import ServiceError
from lantern.models import KnowledgeItem
from lantern.schemas import (
    KnowledgeItemCreate,
    KnowledgeItemUpdate,
)


def _owner_filter(model: Any, user_id: UUID | None, session_id: UUID | None):
    return (
        model.owner_session_id == session_id
        if session_id is not None
        else model.owner_user_id == user_id
    )


class KnowledgeService:
    @staticmethod
    def _get(
        session: Session,
        *,
        user_id: UUID | None,
        project_id: UUID,
        item_id: UUID,
        session_id: UUID | None = None,
    ) -> KnowledgeItem:
        item = session.scalar(
            select(KnowledgeItem).where(
                KnowledgeItem.id == item_id,
                _owner_filter(KnowledgeItem, user_id, session_id),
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
        user_id: UUID | None,
        project_id: UUID,
        payload: KnowledgeItemCreate,
        session_id: UUID | None = None,
    ) -> KnowledgeItem:
        item = KnowledgeItem(
            owner_user_id=user_id,
            owner_session_id=session_id,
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
        user_id: UUID | None,
        project_id: UUID,
        page: int,
        page_size: int,
        query: str | None,
        item_type: str | None,
        archived: bool,
        session_id: UUID | None = None,
    ) -> dict[str, Any]:
        statement = select(KnowledgeItem).where(
            _owner_filter(KnowledgeItem, user_id, session_id),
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
                _owner_filter(KnowledgeItem, user_id, session_id),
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
        user_id: UUID | None,
        project_id: UUID,
        item_id: UUID,
        session_id: UUID | None = None,
    ) -> KnowledgeItem:
        return self._get(
            session,
            user_id=user_id,
            project_id=project_id,
            item_id=item_id,
            session_id=session_id,
        )

    def update(
        self,
        session: Session,
        *,
        user_id: UUID | None,
        project_id: UUID,
        item_id: UUID,
        payload: KnowledgeItemUpdate,
        session_id: UUID | None = None,
    ) -> KnowledgeItem:
        item = self._get(
            session,
            user_id=user_id,
            project_id=project_id,
            item_id=item_id,
            session_id=session_id,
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
        user_id: UUID | None,
        project_id: UUID,
        item_id: UUID,
        session_id: UUID | None = None,
    ) -> None:
        item = self._get(
            session,
            user_id=user_id,
            project_id=project_id,
            item_id=item_id,
            session_id=session_id,
        )
        session.delete(item)
        session.commit()


knowledge_service = KnowledgeService()
