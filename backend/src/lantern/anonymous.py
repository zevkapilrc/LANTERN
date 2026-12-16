"""Anonymous browser workspaces and their private conversation API."""

import secrets
import threading
import time
from collections import defaultdict, deque
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header, Query, Request, Response, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from lantern.ai.service import assistant_service
from lantern.conversations import conversation_service
from lantern.db import get_session
from lantern.errors import ServiceError
from lantern.integrations import integration_service
from lantern.models import AnonymousSession, Project
from lantern.schemas import (
    AssistantGenerationRead,
    AssistantGenerationRequest,
    AssistantProviderStatus,
    ConversationCreate,
    ConversationMessageCreate,
    ConversationMessageRead,
    ConversationRead,
    ConversationUpdate,
    EvaluationEventCreate,
    EvaluationEventRead,
    IntegrationEvaluationRead,
    KnowledgeItemCreate,
    KnowledgeItemRead,
    KnowledgeItemUpdate,
    Page,
)

router = APIRouter(prefix="/anonymous", tags=["anonymous workspace"])
SessionDep = Annotated[Session, Depends(get_session)]
SessionHeader = Annotated[str | None, Header(alias="X-LANTERN-Session-ID")]
_creation_lock = threading.Lock()
_creation_attempts: dict[str, deque[float]] = defaultdict(deque)


def _workspace(db: Session, session_id: str | None) -> AnonymousSession:
    try:
        parsed = UUID(session_id or "")
    except ValueError as exc:
        raise ServiceError(
            401, "anonymous_session_required", "A valid LANTERN session is required."
        ) from exc
    row = db.get(AnonymousSession, parsed)
    if row is None:
        raise ServiceError(401, "anonymous_session_invalid", "The LANTERN session is invalid.")
    return row


@router.post("/sessions", status_code=status.HTTP_201_CREATED)
def create_session(request: Request, db: SessionDep) -> dict[str, str]:
    # A modest per-IP burst limit makes anonymous project creation harder to abuse.
    address = request.client.host if request.client else "unknown"
    now = time.monotonic()
    with _creation_lock:
        recent = _creation_attempts[address]
        while recent and recent[0] < now - 3600:
            recent.popleft()
        if len(recent) >= 10:
            raise ServiceError(
                429,
                "session_creation_limited",
                "Too many workspaces were created from this network. Try later.",
            )
        recent.append(now)
    session_id, project_id = uuid4(), uuid4()
    project = Project(
        id=project_id,
        name=f"browser-{secrets.token_hex(16)}",
        description="Private anonymous LANTERN browser workspace",
    )
    db.add(project)
    db.flush()
    db.add(AnonymousSession(id=session_id, project_id=project_id))
    db.commit()
    return {"session_id": str(session_id), "project_id": str(project_id)}


@router.get("/assistant/capabilities", response_model=AssistantProviderStatus)
def capabilities(db: SessionDep, session_id: SessionHeader = None) -> AssistantProviderStatus:
    _workspace(db, session_id)
    return assistant_service.provider_status()


@router.get("/assistant/usage")
def assistant_usage(db: SessionDep, session_id: SessionHeader = None):
    owner = _workspace(db, session_id)
    return assistant_service.usage_read(
        db, user_id=None, session_id=owner.id, project_id=owner.project_id
    )


@router.post("/events", response_model=EvaluationEventRead, status_code=201)
def submit_event(payload: EvaluationEventCreate, db: SessionDep, session_id: SessionHeader = None):
    owner = _workspace(db, session_id)
    return integration_service.submit_event(db, owner.project_id, payload)


@router.get("/evaluations/{run_id}", response_model=IntegrationEvaluationRead)
def get_evaluation(run_id: UUID, db: SessionDep, session_id: SessionHeader = None):
    owner = _workspace(db, session_id)
    return integration_service.get_evaluation(db, owner.project_id, run_id)


@router.get("/conversations", response_model=Page[ConversationRead])
def list_conversations(
    db: SessionDep,
    session_id: SessionHeader = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=100),
) -> dict:
    owner = _workspace(db, session_id)
    return conversation_service.list(
        db, owner.project_id, page, page_size, owner_session_id=owner.id
    )


@router.post("/conversations", response_model=ConversationRead, status_code=201)
def create_conversation(
    payload: ConversationCreate, db: SessionDep, session_id: SessionHeader = None
):
    owner = _workspace(db, session_id)
    return conversation_service.create(db, owner.project_id, payload, owner_session_id=owner.id)


def _owned(db: Session, session_id: str | None, conversation_id: UUID):
    owner = _workspace(db, session_id)
    return owner, conversation_service.get(
        db, owner.project_id, conversation_id, owner_session_id=owner.id
    )


@router.get("/conversations/{conversation_id}", response_model=ConversationRead)
def get_conversation(conversation_id: UUID, db: SessionDep, session_id: SessionHeader = None):
    return _owned(db, session_id, conversation_id)[1]


@router.patch("/conversations/{conversation_id}", response_model=ConversationRead)
def update_conversation(
    conversation_id: UUID,
    payload: ConversationUpdate,
    db: SessionDep,
    session_id: SessionHeader = None,
):
    owner, _ = _owned(db, session_id, conversation_id)
    return conversation_service.update(
        db, owner.project_id, conversation_id, payload, owner_session_id=owner.id
    )


@router.delete("/conversations/{conversation_id}", status_code=204)
def delete_conversation(conversation_id: UUID, db: SessionDep, session_id: SessionHeader = None):
    owner, _ = _owned(db, session_id, conversation_id)
    conversation_service.delete(db, owner.project_id, conversation_id, owner_session_id=owner.id)
    return Response(status_code=204)


@router.get("/conversations/{conversation_id}/messages")
def list_messages(
    conversation_id: UUID,
    db: SessionDep,
    session_id: SessionHeader = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(100, ge=1, le=100),
):
    owner, _ = _owned(db, session_id, conversation_id)
    return conversation_service.list_messages(
        db, owner.project_id, conversation_id, page, page_size, owner_session_id=owner.id
    )


@router.post(
    "/conversations/{conversation_id}/messages",
    response_model=ConversationMessageRead,
    status_code=201,
)
def append_message(
    conversation_id: UUID,
    payload: ConversationMessageCreate,
    db: SessionDep,
    session_id: SessionHeader = None,
):
    owner, _ = _owned(db, session_id, conversation_id)
    return conversation_service.append_user_message(
        db, owner.project_id, conversation_id, payload, owner_session_id=owner.id
    )


@router.post("/conversations/{conversation_id}/generate", response_model=AssistantGenerationRead)
async def generate(
    conversation_id: UUID,
    payload: AssistantGenerationRequest,
    db: SessionDep,
    session_id: SessionHeader = None,
):
    owner, _ = _owned(db, session_id, conversation_id)
    return await assistant_service.generate(
        db,
        project_id=owner.project_id,
        conversation_id=conversation_id,
        owner_user_id=None,
        owner_session_id=owner.id,
        request=payload,
    )


@router.post("/conversations/{conversation_id}/generate/stream")
async def generate_stream(
    conversation_id: UUID,
    payload: AssistantGenerationRequest,
    db: SessionDep,
    session_id: SessionHeader = None,
):
    owner, _ = _owned(db, session_id, conversation_id)

    async def events():
        async for event in assistant_service.stream_generate(
            db,
            project_id=owner.project_id,
            conversation_id=conversation_id,
            owner_user_id=None,
            owner_session_id=owner.id,
            request=payload,
        ):
            yield event

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/library", response_model=KnowledgeItemRead, status_code=201)
def create_library_item(
    payload: KnowledgeItemCreate, db: SessionDep, session_id: SessionHeader = None
):
    owner = _workspace(db, session_id)
    from lantern.research import knowledge_service

    item = knowledge_service.create(
        db, user_id=None, session_id=owner.id, project_id=owner.project_id, payload=payload
    )
    return KnowledgeItemRead.model_validate(item)


@router.get("/library")
def list_library_items(
    db: SessionDep,
    session_id: SessionHeader = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    query: str | None = Query(None, max_length=500),
    item_type: str | None = Query(None, max_length=40),
    archived: bool = False,
):
    owner = _workspace(db, session_id)
    from lantern.research import knowledge_service

    result = knowledge_service.list(
        db,
        user_id=None,
        session_id=owner.id,
        project_id=owner.project_id,
        page=page,
        page_size=page_size,
        query=query,
        item_type=item_type,
        archived=archived,
    )
    result["items"] = [KnowledgeItemRead.model_validate(item) for item in result["items"]]
    return result


@router.get("/library/{item_id}", response_model=KnowledgeItemRead)
def get_library_item(item_id: UUID, db: SessionDep, session_id: SessionHeader = None):
    owner = _workspace(db, session_id)
    from lantern.research import knowledge_service

    return KnowledgeItemRead.model_validate(
        knowledge_service.get(
            db, user_id=None, session_id=owner.id, project_id=owner.project_id, item_id=item_id
        )
    )


@router.patch("/library/{item_id}", response_model=KnowledgeItemRead)
def update_library_item(
    item_id: UUID, payload: KnowledgeItemUpdate, db: SessionDep, session_id: SessionHeader = None
):
    owner = _workspace(db, session_id)
    from lantern.research import knowledge_service

    return KnowledgeItemRead.model_validate(
        knowledge_service.update(
            db,
            user_id=None,
            session_id=owner.id,
            project_id=owner.project_id,
            item_id=item_id,
            payload=payload,
        )
    )


@router.delete("/library/{item_id}", status_code=204)
def delete_library_item(item_id: UUID, db: SessionDep, session_id: SessionHeader = None):
    owner = _workspace(db, session_id)
    from lantern.research import knowledge_service

    knowledge_service.delete(
        db, user_id=None, session_id=owner.id, project_id=owner.project_id, item_id=item_id
    )
    return Response(status_code=204)
