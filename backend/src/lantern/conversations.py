from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from lantern.errors import ServiceError
from lantern.models import Conversation, ConversationMessage
from lantern.schemas import (
    ConversationCreate,
    ConversationMessageCreate,
    ConversationUpdate,
)


def _commit(session: Session) -> None:
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise ServiceError(
            409,
            "conversation_conflict",
            "The conversation change conflicts with existing data.",
        ) from exc


def _page(items: list[Any], total: int, page: int, page_size: int) -> dict[str, Any]:
    return {
        "items": items,
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": (total + page_size - 1) // page_size,
    }


class ConversationService:
    @staticmethod
    def _get(
        session: Session,
        project_id: UUID,
        conversation_id: UUID,
        owner_user_id: UUID | None = None,
        owner_session_id: UUID | None = None,
    ) -> Conversation:
        owner_filter = (
            Conversation.owner_session_id == owner_session_id
            if owner_session_id is not None
            else Conversation.owner_user_id.is_(None)
            if owner_user_id is None
            else Conversation.owner_user_id == owner_user_id
        )
        conversation = session.scalar(
            select(Conversation).where(
                Conversation.id == conversation_id,
                Conversation.project_id == project_id,
                owner_filter,
            )
        )
        if conversation is None:
            raise ServiceError(404, "conversation_not_found", "Conversation not found.")
        return conversation

    def create(
        self,
        session: Session,
        project_id: UUID,
        payload: ConversationCreate,
        owner_user_id: UUID | None = None,
        owner_session_id: UUID | None = None,
    ) -> Conversation:
        conversation = Conversation(
            project_id=project_id,
            owner_user_id=owner_user_id,
            owner_session_id=owner_session_id,
            title=payload.title,
        )
        session.add(conversation)
        _commit(session)
        return conversation

    @staticmethod
    def list(
        session: Session,
        project_id: UUID,
        page: int,
        page_size: int,
        owner_user_id: UUID | None = None,
        owner_session_id: UUID | None = None,
    ) -> dict[str, Any]:
        owner_filter = (
            Conversation.owner_session_id == owner_session_id
            if owner_session_id is not None
            else Conversation.owner_user_id.is_(None)
            if owner_user_id is None
            else Conversation.owner_user_id == owner_user_id
        )
        statement = (
            select(Conversation)
            .where(Conversation.project_id == project_id, owner_filter)
            .order_by(Conversation.updated_at.desc(), Conversation.id)
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        items = list(session.scalars(statement))
        total = int(
            session.scalar(
                select(func.count())
                .select_from(Conversation)
                .where(Conversation.project_id == project_id, owner_filter)
            )
            or 0
        )
        return _page(items, total, page, page_size)

    def get(
        self,
        session: Session,
        project_id: UUID,
        conversation_id: UUID,
        owner_user_id: UUID | None = None,
        owner_session_id: UUID | None = None,
    ) -> Conversation:
        return self._get(session, project_id, conversation_id, owner_user_id, owner_session_id)

    def update(
        self,
        session: Session,
        project_id: UUID,
        conversation_id: UUID,
        payload: ConversationUpdate,
        owner_user_id: UUID | None = None,
        owner_session_id: UUID | None = None,
    ) -> Conversation:
        conversation = self._get(
            session, project_id, conversation_id, owner_user_id, owner_session_id
        )
        conversation.title = payload.title
        conversation.updated_at = datetime.now(UTC)
        _commit(session)
        return conversation

    def delete(
        self,
        session: Session,
        project_id: UUID,
        conversation_id: UUID,
        owner_user_id: UUID | None = None,
        owner_session_id: UUID | None = None,
    ) -> None:
        conversation = self._get(
            session, project_id, conversation_id, owner_user_id, owner_session_id
        )
        session.delete(conversation)
        _commit(session)

    def append_user_message(
        self,
        session: Session,
        project_id: UUID,
        conversation_id: UUID,
        payload: ConversationMessageCreate,
        owner_user_id: UUID | None = None,
        owner_session_id: UUID | None = None,
    ) -> ConversationMessage:
        conversation = self._get(
            session, project_id, conversation_id, owner_user_id, owner_session_id
        )
        message = ConversationMessage(
            conversation_id=conversation.id,
            role="user",
            content=payload.content,
        )
        conversation.updated_at = datetime.now(UTC)
        session.add(message)
        _commit(session)
        return message

    def append_generation_exchange(
        self,
        session: Session,
        project_id: UUID,
        conversation_id: UUID,
        user_content: str,
        assistant_content: str,
        user_metadata: dict[str, Any],
        assistant_metadata: dict[str, Any],
        owner_user_id: UUID,
        owner_session_id: UUID | None = None,
    ) -> tuple[ConversationMessage, ConversationMessage]:
        conversation = self._get(
            session,
            project_id,
            conversation_id,
            owner_user_id=owner_user_id,
            owner_session_id=owner_session_id,
        )
        user_message = ConversationMessage(
            conversation_id=conversation.id,
            role="user",
            content=user_content,
            metadata_json=user_metadata,
        )
        assistant_message = ConversationMessage(
            conversation_id=conversation.id,
            role="assistant",
            content=assistant_content,
            metadata_json=assistant_metadata,
        )
        conversation.updated_at = datetime.now(UTC)
        session.add_all((user_message, assistant_message))
        _commit(session)
        return user_message, assistant_message

    def list_messages(
        self,
        session: Session,
        project_id: UUID,
        conversation_id: UUID,
        page: int,
        page_size: int,
        owner_user_id: UUID | None = None,
        owner_session_id: UUID | None = None,
    ) -> dict[str, Any]:
        conversation = self._get(
            session, project_id, conversation_id, owner_user_id, owner_session_id
        )
        statement = (
            select(ConversationMessage)
            .where(ConversationMessage.conversation_id == conversation.id)
            .order_by(ConversationMessage.created_at, ConversationMessage.id)
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        items = list(session.scalars(statement))
        total = int(
            session.scalar(
                select(func.count())
                .select_from(ConversationMessage)
                .where(ConversationMessage.conversation_id == conversation.id)
            )
            or 0
        )
        return _page(items, total, page, page_size)


conversation_service = ConversationService()
