import json
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from lantern.ai.service import assistant_service
from lantern.api_keys import require_project_api_key
from lantern.auth import (
    CurrentUserDep,
    auth_router,
    require_owned_project,
)
from lantern.config import get_settings
from lantern.conversations import conversation_service
from lantern.db import get_session
from lantern.errors import ServiceError
from lantern.evaluation.service import evaluation_service
from lantern.integrations import integration_service
from lantern.models import ProjectAPIKey
from lantern.research import knowledge_service, research_service
from lantern.schemas import (
    AssistantGenerationRead,
    AssistantGenerationRequest,
    AssistantProviderStatus,
    ConversationCreate,
    ConversationMessageCreate,
    ConversationMessageRead,
    ConversationRead,
    ConversationUpdate,
    DatasetCreate,
    DatasetIngestionRead,
    DatasetRead,
    DatasetUpdate,
    EvaluationEventCreate,
    EvaluationEventRead,
    EvaluationRunCreate,
    EvaluationRunRead,
    EvaluationSummary,
    IntegrationEvaluationRead,
    KnowledgeItemCreate,
    KnowledgeItemRead,
    KnowledgeItemUpdate,
    ModelRead,
    ModelRegistrationCreate,
    Page,
    ProjectCreate,
    ProjectRead,
    ProjectUpdate,
    ScorerInfo,
    TavilySearchRead,
    TavilySearchRequest,
    TavilyStatus,
    TestCaseCreate,
    TestCaseRead,
    TestCaseUpdate,
    TestResultRead,
)
from lantern.services import (
    dataset_service,
    evaluation_read_service,
    model_service,
    project_service,
    test_case_service,
)

SessionDep = Annotated[Session, Depends(get_session)]
ProjectAPIKeyDep = Annotated[ProjectAPIKey, Depends(require_project_api_key)]
PageNumber = Annotated[int, Query(ge=1)]
PageSize = Annotated[int, Query(ge=1, le=100)]

router = APIRouter()


projects_router = APIRouter(prefix="/projects", tags=["projects"])


@projects_router.post("", response_model=ProjectRead, status_code=status.HTTP_201_CREATED)
def create_project(payload: ProjectCreate, session: SessionDep) -> ProjectRead:
    return project_service.create(session, payload)


@projects_router.get("", response_model=Page[ProjectRead])
def list_projects(session: SessionDep, page: PageNumber = 1, page_size: PageSize = 20) -> dict:
    return project_service.list(session, page, page_size)


@projects_router.get("/{project_id}", response_model=ProjectRead)
def get_project(project_id: UUID, session: SessionDep) -> ProjectRead:
    return project_service.get(session, project_id)


@projects_router.patch("/{project_id}", response_model=ProjectRead)
def update_project(project_id: UUID, payload: ProjectUpdate, session: SessionDep) -> ProjectRead:
    return project_service.update(session, project_id, payload)


@projects_router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project(project_id: UUID, session: SessionDep) -> Response:
    project_service.delete(session, project_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


datasets_router = APIRouter(prefix="/datasets", tags=["datasets"])


@datasets_router.post(
    "/{dataset_id}/ingest",
    response_model=DatasetIngestionRead,
    status_code=status.HTTP_201_CREATED,
)
async def ingest_dataset_records(
    dataset_id: UUID,
    request: Request,
    session: SessionDep,
    input_format: Literal["json", "jsonl"] = Query(default="json", alias="format"),
) -> DatasetIngestionRead:
    limit = get_settings().max_import_bytes
    content_chunks: list[bytes] = []
    received_bytes = 0
    async for chunk in request.stream():
        received_bytes += len(chunk)
        if received_bytes > limit:
            raise ServiceError(
                413,
                "dataset_too_large",
                "Dataset exceeds the configured import size limit.",
                {"max_bytes": limit},
            )
        content_chunks.append(chunk)
    return evaluation_service.ingest(
        session,
        dataset_id,
        b"".join(content_chunks),
        input_format,
        max_bytes=limit,
        max_records=get_settings().max_import_records,
        artifacts_dir=get_settings().artifacts_dir,
    )


@datasets_router.post("", response_model=DatasetRead, status_code=status.HTTP_201_CREATED)
def create_dataset(payload: DatasetCreate, session: SessionDep) -> DatasetRead:
    return dataset_service.create(session, payload)


@datasets_router.get("", response_model=Page[DatasetRead])
def list_datasets(
    session: SessionDep,
    page: PageNumber = 1,
    page_size: PageSize = 20,
    project_id: UUID | None = None,
) -> dict:
    return dataset_service.list(session, page, page_size, project_id)


@datasets_router.get("/{dataset_id}", response_model=DatasetRead)
def get_dataset(dataset_id: UUID, session: SessionDep) -> DatasetRead:
    return dataset_service.get(session, dataset_id)


@datasets_router.patch("/{dataset_id}", response_model=DatasetRead)
def update_dataset(dataset_id: UUID, payload: DatasetUpdate, session: SessionDep) -> DatasetRead:
    return dataset_service.update(session, dataset_id, payload)


@datasets_router.delete("/{dataset_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_dataset(dataset_id: UUID, session: SessionDep) -> Response:
    dataset_service.delete(session, dataset_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


models_router = APIRouter(prefix="/models", tags=["models"])


@models_router.post("", response_model=ModelRead, status_code=status.HTTP_201_CREATED)
def register_model(payload: ModelRegistrationCreate, session: SessionDep) -> ModelRead:
    return model_service.register(session, payload)


@models_router.get("", response_model=Page[ModelRead])
def list_models(
    session: SessionDep,
    page: PageNumber = 1,
    page_size: PageSize = 20,
    project_id: UUID | None = None,
) -> dict:
    return model_service.list(session, page, page_size, project_id)


test_cases_router = APIRouter(prefix="/test-cases", tags=["test cases"])


@test_cases_router.post("", response_model=TestCaseRead, status_code=status.HTTP_201_CREATED)
def create_test_case(payload: TestCaseCreate, session: SessionDep) -> TestCaseRead:
    return test_case_service.create(session, payload)


@test_cases_router.get("", response_model=Page[TestCaseRead])
def list_test_cases(
    session: SessionDep,
    page: PageNumber = 1,
    page_size: PageSize = 20,
    project_id: UUID | None = None,
) -> dict:
    return test_case_service.list(session, page, page_size, project_id)


@test_cases_router.get("/{test_case_id}", response_model=TestCaseRead)
def get_test_case(test_case_id: UUID, session: SessionDep) -> TestCaseRead:
    return test_case_service.get(session, test_case_id)


@test_cases_router.patch("/{test_case_id}", response_model=TestCaseRead)
def update_test_case(
    test_case_id: UUID, payload: TestCaseUpdate, session: SessionDep
) -> TestCaseRead:
    return test_case_service.update(session, test_case_id, payload)


@test_cases_router.delete("/{test_case_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_test_case(test_case_id: UUID, session: SessionDep) -> Response:
    test_case_service.delete(session, test_case_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


evaluation_router = APIRouter(prefix="/evaluation-runs", tags=["evaluations"])


@evaluation_router.post("", response_model=EvaluationRunRead, status_code=status.HTTP_201_CREATED)
def create_evaluation_run(payload: EvaluationRunCreate, session: SessionDep) -> EvaluationRunRead:
    return evaluation_service.execute(session, payload)


@evaluation_router.get("", response_model=Page[EvaluationRunRead])
def list_evaluation_runs(
    session: SessionDep,
    page: PageNumber = 1,
    page_size: PageSize = 20,
    project_id: UUID | None = None,
) -> dict:
    return evaluation_read_service.list_runs(session, page, page_size, project_id)


@evaluation_router.get("/{run_id}/summary", response_model=EvaluationSummary)
def get_evaluation_summary(run_id: UUID, session: SessionDep) -> EvaluationSummary:
    return evaluation_service.summary(session, run_id)


@evaluation_router.get("/{run_id}/results", response_model=Page[TestResultRead])
def get_evaluation_results(
    run_id: UUID,
    session: SessionDep,
    page: PageNumber = 1,
    page_size: PageSize = 20,
) -> dict:
    return evaluation_read_service.list_results(session, run_id, page, page_size)


scorers_router = APIRouter(prefix="/scorers", tags=["evaluations"])


@scorers_router.get("", response_model=list[ScorerInfo])
def list_scorers() -> list[ScorerInfo]:
    return evaluation_service.scorer_catalog()


integration_router = APIRouter(prefix="/integrations", tags=["integrations"])


@integration_router.post(
    "/events",
    response_model=EvaluationEventRead,
    status_code=status.HTTP_201_CREATED,
)
def submit_integration_event(
    payload: EvaluationEventCreate,
    session: SessionDep,
    api_key: ProjectAPIKeyDep,
) -> EvaluationEventRead:
    return integration_service.submit_event(session, api_key.project_id, payload)


@integration_router.get(
    "/evaluations/{run_id}",
    response_model=IntegrationEvaluationRead,
)
def get_integration_evaluation(
    run_id: UUID,
    session: SessionDep,
    api_key: ProjectAPIKeyDep,
) -> IntegrationEvaluationRead:
    return integration_service.get_evaluation(session, api_key.project_id, run_id)


conversations_router = APIRouter(prefix="/integrations/conversations", tags=["conversations"])
user_conversations_router = APIRouter(
    prefix="/user/projects/{project_id}/conversations",
    tags=["user conversations"],
)
user_assistant_router = APIRouter(
    prefix="/user/projects/{project_id}/assistant",
    tags=["user assistant"],
)
user_research_router = APIRouter(
    prefix="/user/projects/{project_id}/research",
    tags=["user research"],
)
user_library_router = APIRouter(
    prefix="/user/projects/{project_id}/library",
    tags=["user library"],
)


@conversations_router.post("", response_model=ConversationRead, status_code=status.HTTP_201_CREATED)
def create_conversation(
    payload: ConversationCreate,
    session: SessionDep,
    api_key: ProjectAPIKeyDep,
) -> ConversationRead:
    return conversation_service.create(session, api_key.project_id, payload)


@conversations_router.get("", response_model=Page[ConversationRead])
def list_conversations(
    session: SessionDep,
    api_key: ProjectAPIKeyDep,
    page: PageNumber = 1,
    page_size: PageSize = 20,
) -> dict:
    return conversation_service.list(session, api_key.project_id, page, page_size)


@conversations_router.get("/{conversation_id}", response_model=ConversationRead)
def get_conversation(
    conversation_id: UUID,
    session: SessionDep,
    api_key: ProjectAPIKeyDep,
) -> ConversationRead:
    return conversation_service.get(session, api_key.project_id, conversation_id)


@conversations_router.patch("/{conversation_id}", response_model=ConversationRead)
def update_conversation(
    conversation_id: UUID,
    payload: ConversationUpdate,
    session: SessionDep,
    api_key: ProjectAPIKeyDep,
) -> ConversationRead:
    return conversation_service.update(session, api_key.project_id, conversation_id, payload)


@conversations_router.delete("/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_conversation(
    conversation_id: UUID,
    session: SessionDep,
    api_key: ProjectAPIKeyDep,
) -> Response:
    conversation_service.delete(session, api_key.project_id, conversation_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@conversations_router.post(
    "/{conversation_id}/messages",
    response_model=ConversationMessageRead,
    status_code=status.HTTP_201_CREATED,
)
def append_conversation_message(
    conversation_id: UUID,
    payload: ConversationMessageCreate,
    session: SessionDep,
    api_key: ProjectAPIKeyDep,
) -> ConversationMessageRead:
    return conversation_service.append_user_message(
        session, api_key.project_id, conversation_id, payload
    )


@conversations_router.get(
    "/{conversation_id}/messages", response_model=Page[ConversationMessageRead]
)
def list_conversation_messages(
    conversation_id: UUID,
    session: SessionDep,
    api_key: ProjectAPIKeyDep,
    page: PageNumber = 1,
    page_size: PageSize = 20,
) -> dict:
    return conversation_service.list_messages(
        session, api_key.project_id, conversation_id, page, page_size
    )


@user_conversations_router.post(
    "",
    response_model=ConversationRead,
    status_code=status.HTTP_201_CREATED,
)
def create_user_conversation(
    project_id: UUID,
    payload: ConversationCreate,
    session: SessionDep,
    user: CurrentUserDep,
) -> ConversationRead:
    require_owned_project(session, user.id, project_id)
    return conversation_service.create(session, project_id, payload, owner_user_id=user.id)


@user_conversations_router.get("", response_model=Page[ConversationRead])
def list_user_conversations(
    project_id: UUID,
    session: SessionDep,
    user: CurrentUserDep,
    page: PageNumber = 1,
    page_size: PageSize = 20,
) -> dict:
    require_owned_project(session, user.id, project_id)
    return conversation_service.list(session, project_id, page, page_size, owner_user_id=user.id)


@user_assistant_router.get("/capabilities", response_model=AssistantProviderStatus)
def get_assistant_capabilities(
    project_id: UUID,
    session: SessionDep,
    user: CurrentUserDep,
) -> AssistantProviderStatus:
    require_owned_project(session, user.id, project_id)
    return assistant_service.provider_status()


@user_assistant_router.get("/usage")
def get_assistant_usage(
    project_id: UUID,
    session: SessionDep,
    user: CurrentUserDep,
) -> dict:
    require_owned_project(session, user.id, project_id)
    return assistant_service.usage_read(
        session,
        user_id=user.id,
        project_id=project_id,
    )


@user_conversations_router.get("/{conversation_id}", response_model=ConversationRead)
def get_user_conversation(
    project_id: UUID,
    conversation_id: UUID,
    session: SessionDep,
    user: CurrentUserDep,
) -> ConversationRead:
    require_owned_project(session, user.id, project_id)
    return conversation_service.get(session, project_id, conversation_id, owner_user_id=user.id)


@user_conversations_router.patch("/{conversation_id}", response_model=ConversationRead)
def update_user_conversation(
    project_id: UUID,
    conversation_id: UUID,
    payload: ConversationUpdate,
    session: SessionDep,
    user: CurrentUserDep,
) -> ConversationRead:
    require_owned_project(session, user.id, project_id)
    return conversation_service.update(
        session,
        project_id,
        conversation_id,
        payload,
        owner_user_id=user.id,
    )


@user_conversations_router.delete("/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_user_conversation(
    project_id: UUID,
    conversation_id: UUID,
    session: SessionDep,
    user: CurrentUserDep,
) -> Response:
    require_owned_project(session, user.id, project_id)
    conversation_service.delete(session, project_id, conversation_id, owner_user_id=user.id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@user_conversations_router.post(
    "/{conversation_id}/messages",
    response_model=ConversationMessageRead,
    status_code=status.HTTP_201_CREATED,
)
def append_user_conversation_message(
    project_id: UUID,
    conversation_id: UUID,
    payload: ConversationMessageCreate,
    session: SessionDep,
    user: CurrentUserDep,
) -> ConversationMessageRead:
    require_owned_project(session, user.id, project_id)
    return conversation_service.append_user_message(
        session,
        project_id,
        conversation_id,
        payload,
        owner_user_id=user.id,
    )


@user_conversations_router.post(
    "/{conversation_id}/generate",
    response_model=AssistantGenerationRead,
)
async def generate_user_conversation_response(
    project_id: UUID,
    conversation_id: UUID,
    payload: AssistantGenerationRequest,
    session: SessionDep,
    user: CurrentUserDep,
) -> AssistantGenerationRead:
    require_owned_project(session, user.id, project_id)
    return await assistant_service.generate(
        session,
        project_id=project_id,
        conversation_id=conversation_id,
        owner_user_id=user.id,
        request=payload,
    )


@user_conversations_router.post(
    "/{conversation_id}/generate/stream",
)
async def stream_user_conversation_response(
    project_id: UUID,
    conversation_id: UUID,
    payload: AssistantGenerationRequest,
    session: SessionDep,
    user: CurrentUserDep,
) -> StreamingResponse:
    require_owned_project(session, user.id, project_id)

    async def event_stream():
        try:
            async for event in assistant_service.stream_generate(
                session,
                project_id=project_id,
                conversation_id=conversation_id,
                owner_user_id=user.id,
                request=payload,
            ):
                yield event
        except ServiceError as exc:
            yield (
                "data: "
                + json.dumps(
                    {
                        "type": "error",
                        "code": exc.code,
                        "message": exc.message,
                        "details": exc.details,
                    },
                    ensure_ascii=False,
                )
                + "\n\n"
            )

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@user_conversations_router.get(
    "/{conversation_id}/messages", response_model=Page[ConversationMessageRead]
)
def list_user_conversation_messages(
    project_id: UUID,
    conversation_id: UUID,
    session: SessionDep,
    user: CurrentUserDep,
    page: PageNumber = 1,
    page_size: PageSize = 20,
) -> dict:
    require_owned_project(session, user.id, project_id)
    return conversation_service.list_messages(
        session,
        project_id,
        conversation_id,
        page,
        page_size,
        owner_user_id=user.id,
    )


@user_research_router.get("/status", response_model=TavilyStatus)
def get_tavily_status(
    project_id: UUID,
    session: SessionDep,
    user: CurrentUserDep,
) -> TavilyStatus:
    require_owned_project(session, user.id, project_id)
    return TavilyStatus.model_validate(research_service.status())


@user_research_router.post("/search", response_model=TavilySearchRead)
async def search_research_sources(
    project_id: UUID,
    payload: TavilySearchRequest,
    session: SessionDep,
    user: CurrentUserDep,
) -> TavilySearchRead:
    require_owned_project(session, user.id, project_id)
    result = await research_service.search(
        session,
        user_id=user.id,
        project_id=project_id,
        payload=payload,
    )
    return TavilySearchRead.model_validate(result)


@user_research_router.get("/history", response_model=Page[TavilySearchRead])
def get_research_history(
    project_id: UUID,
    session: SessionDep,
    user: CurrentUserDep,
    page: PageNumber = 1,
    page_size: PageSize = 20,
) -> dict:
    require_owned_project(session, user.id, project_id)
    return research_service.history(
        session,
        user_id=user.id,
        project_id=project_id,
        page=page,
        page_size=page_size,
    )


@user_library_router.post("", response_model=KnowledgeItemRead, status_code=status.HTTP_201_CREATED)
def create_library_item(
    project_id: UUID,
    payload: KnowledgeItemCreate,
    session: SessionDep,
    user: CurrentUserDep,
) -> KnowledgeItemRead:
    require_owned_project(session, user.id, project_id)
    item = knowledge_service.create(
        session,
        user_id=user.id,
        project_id=project_id,
        payload=payload,
    )
    return KnowledgeItemRead.model_validate(item)


@user_library_router.get("", response_model=Page[KnowledgeItemRead])
def list_library_items(
    project_id: UUID,
    session: SessionDep,
    user: CurrentUserDep,
    page: PageNumber = 1,
    page_size: PageSize = 20,
    query: str | None = Query(default=None, max_length=500),
    item_type: str | None = Query(default=None, max_length=40),
    archived: bool = False,
) -> dict:
    require_owned_project(session, user.id, project_id)
    return knowledge_service.list(
        session,
        user_id=user.id,
        project_id=project_id,
        page=page,
        page_size=page_size,
        query=query,
        item_type=item_type,
        archived=archived,
    )


@user_library_router.get("/{item_id}", response_model=KnowledgeItemRead)
def get_library_item(
    project_id: UUID,
    item_id: UUID,
    session: SessionDep,
    user: CurrentUserDep,
) -> KnowledgeItemRead:
    require_owned_project(session, user.id, project_id)
    item = knowledge_service.get(
        session,
        user_id=user.id,
        project_id=project_id,
        item_id=item_id,
    )
    return KnowledgeItemRead.model_validate(item)


@user_library_router.patch("/{item_id}", response_model=KnowledgeItemRead)
def update_library_item(
    project_id: UUID,
    item_id: UUID,
    payload: KnowledgeItemUpdate,
    session: SessionDep,
    user: CurrentUserDep,
) -> KnowledgeItemRead:
    require_owned_project(session, user.id, project_id)
    item = knowledge_service.update(
        session,
        user_id=user.id,
        project_id=project_id,
        item_id=item_id,
        payload=payload,
    )
    return KnowledgeItemRead.model_validate(item)


@user_library_router.delete("/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_library_item(
    project_id: UUID,
    item_id: UUID,
    session: SessionDep,
    user: CurrentUserDep,
) -> Response:
    require_owned_project(session, user.id, project_id)
    knowledge_service.delete(
        session,
        user_id=user.id,
        project_id=project_id,
        item_id=item_id,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


router.include_router(projects_router)
router.include_router(datasets_router)
router.include_router(models_router)
router.include_router(test_cases_router)
router.include_router(evaluation_router)
router.include_router(scorers_router)
router.include_router(integration_router)
router.include_router(auth_router)
router.include_router(conversations_router)
router.include_router(user_conversations_router)
router.include_router(user_assistant_router)
router.include_router(user_research_router)
router.include_router(user_library_router)
