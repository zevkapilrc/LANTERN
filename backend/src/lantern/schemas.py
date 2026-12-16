from datetime import UTC, datetime
from typing import Any, Generic, Literal, TypeVar
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator, model_validator


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=10_000)


class ProjectUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=10_000)

    @model_validator(mode="after")
    def validate_patch(self) -> "ProjectUpdate":
        if not self.model_fields_set:
            raise ValueError("at least one field must be provided")
        if "name" in self.model_fields_set and self.name is None:
            raise ValueError("name cannot be null")
        return self


class ProjectRead(ORMModel):
    id: UUID
    owner_id: UUID | None
    name: str
    description: str | None
    created_at: datetime
    updated_at: datetime


class DatasetCreate(BaseModel):
    project_id: UUID
    name: str = Field(min_length=1, max_length=160)
    version: str = Field(min_length=1, max_length=80)
    description: str | None = Field(default=None, max_length=10_000)


class DatasetUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    version: str | None = Field(default=None, min_length=1, max_length=80)
    description: str | None = Field(default=None, max_length=10_000)

    @model_validator(mode="after")
    def validate_patch(self) -> "DatasetUpdate":
        if not self.model_fields_set:
            raise ValueError("at least one field must be provided")
        for field in ("name", "version"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class DatasetRead(ORMModel):
    id: UUID
    project_id: UUID
    name: str
    version: str
    description: str | None
    created_at: datetime
    updated_at: datetime


class DatasetIngestionRead(ORMModel):
    id: UUID
    dataset_id: UUID
    input_format: str
    content_sha256: str
    record_count: int
    artifact_path: str
    created_at: datetime


class ModelRegistrationCreate(BaseModel):
    project_id: UUID
    name: str = Field(min_length=1, max_length=160)
    provider: str = Field(min_length=1, max_length=100)
    model_identifier: str = Field(min_length=1, max_length=240)
    version: str = Field(min_length=1, max_length=80)


class ModelRead(ORMModel):
    id: UUID
    project_id: UUID
    name: str
    provider: str
    model_identifier: str
    version: str
    created_at: datetime
    updated_at: datetime


class TestCaseCreate(BaseModel):
    project_id: UUID
    dataset_id: UUID | None = None
    external_id: str | None = Field(default=None, max_length=160)
    title: str = Field(min_length=1, max_length=240)
    input_text: str = Field(min_length=1, max_length=100_000)
    observed_output: str | None = Field(default=None, max_length=100_000)
    expected_output: str | None = Field(default=None, max_length=100_000)
    expected_format: Literal["json", "json_object", "non_empty"] | None = None
    latency_ms: float | None = Field(default=None, ge=0)
    previous_responses: list[str] = Field(default_factory=list, max_length=20)
    metadata_json: dict[str, Any] = Field(default_factory=dict)


class DatasetRecordInput(BaseModel):
    external_id: str | None = Field(default=None, max_length=160)
    title: str | None = Field(default=None, min_length=1, max_length=240)
    input_text: str = Field(
        min_length=1,
        max_length=100_000,
        validation_alias=AliasChoices("input_text", "input"),
    )
    observed_output: str = Field(
        max_length=100_000,
        validation_alias=AliasChoices("observed_output", "output"),
    )
    expected_output: str | None = Field(default=None, max_length=100_000)
    expected_format: Literal["json", "json_object", "non_empty"] | None = None
    latency_ms: float | None = Field(default=None, ge=0)
    previous_responses: list[str] = Field(default_factory=list, max_length=20)
    metadata_json: dict[str, Any] = Field(default_factory=dict)


class TestCaseUpdate(BaseModel):
    dataset_id: UUID | None = None
    external_id: str | None = Field(default=None, max_length=160)
    title: str | None = Field(default=None, min_length=1, max_length=240)
    input_text: str | None = Field(default=None, min_length=1, max_length=100_000)
    observed_output: str | None = Field(default=None, max_length=100_000)
    expected_output: str | None = Field(default=None, max_length=100_000)
    expected_format: Literal["json", "json_object", "non_empty"] | None = None
    latency_ms: float | None = Field(default=None, ge=0)
    previous_responses: list[str] | None = Field(default=None, max_length=20)
    metadata_json: dict[str, Any] | None = None

    @model_validator(mode="after")
    def validate_patch(self) -> "TestCaseUpdate":
        if not self.model_fields_set:
            raise ValueError("at least one field must be provided")
        for field in ("title", "input_text", "previous_responses", "metadata_json"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class TestCaseRead(ORMModel):
    id: UUID
    project_id: UUID
    dataset_id: UUID | None
    external_id: str | None
    title: str
    input_text: str
    observed_output: str | None
    source_type: str
    model_name: str | None
    model_version: str | None
    context_text: str | None
    occurred_at: datetime
    expected_output: str | None
    expected_format: str | None
    latency_ms: float | None
    previous_responses: list[str]
    metadata_json: dict[str, Any]
    created_at: datetime
    updated_at: datetime


class EvaluationRunRead(ORMModel):
    id: UUID
    project_id: UUID
    model_id: UUID | None
    dataset_id: UUID | None
    status: str
    started_at: datetime | None
    completed_at: datetime | None
    configuration: dict[str, Any]
    created_at: datetime
    updated_at: datetime


class EvaluationRunCreate(BaseModel):
    dataset_id: UUID
    model_id: UUID | None = None
    scorer_names: list[str] | None = Field(default=None, min_length=1, max_length=20)

    @model_validator(mode="after")
    def reject_duplicate_scorers(self) -> "EvaluationRunCreate":
        if self.scorer_names is not None and len(set(self.scorer_names)) != len(self.scorer_names):
            raise ValueError("scorer_names must not contain duplicates")
        return self


class EvaluationEventCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: UUID
    source_type: Literal["BROWSER_EXTENSION", "PYTHON_SDK", "REST_API", "OFFLINE_IMPORT"]
    model_id: UUID | None = None
    model_name: str | None = Field(default=None, min_length=1, max_length=160)
    model_version: str | None = Field(default=None, min_length=1, max_length=80)
    input_text: str = Field(min_length=1, max_length=100_000)
    output_text: str = Field(max_length=100_000)
    context_text: str | None = Field(default=None, max_length=100_000)
    expected_output: str | None = Field(default=None, max_length=100_000)
    expected_format: Literal["json", "json_object", "non_empty"] | None = None
    latency_ms: float | None = Field(default=None, ge=0)
    dataset_id: UUID | None = None
    test_case_id: UUID | None = None
    metadata_json: dict[str, Any] = Field(default_factory=dict)
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @model_validator(mode="after")
    def require_timezone_aware_timestamp(self) -> "EvaluationEventCreate":
        if self.timestamp.tzinfo is None or self.timestamp.utcoffset() is None:
            raise ValueError("timestamp must include a UTC offset")
        if len(self.metadata_json) > 100 or len(self.model_dump_json()) > 256_000:
            raise ValueError("event metadata or serialized body exceeds the allowed size")
        self.timestamp = self.timestamp.astimezone(UTC)
        return self


class TestResultRead(ORMModel):
    id: UUID
    evaluation_run_id: UUID
    test_case_id: UUID
    status: str
    response_text: str | None
    metrics: dict[str, Any] | None
    created_at: datetime
    updated_at: datetime


class ScorerOutput(BaseModel):
    scorer_name: str
    scorer_version: str
    kind: Literal["deterministic", "statistical_estimate", "model_judged", "human_annotation"]
    unit: str
    score: float | None
    status: Literal["scored", "skipped", "error"]
    explanation: str
    evaluation_metadata: dict[str, Any] = Field(default_factory=dict)
    error_state: str | None = None


class ScorerInfo(BaseModel):
    name: str
    version: str
    kind: str
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]


class ScorerAggregate(BaseModel):
    scorer_name: str
    scorer_version: str
    kind: str
    unit: str
    result_count: int
    scored_count: int
    skipped_count: int
    error_count: int
    mean: float | None
    standard_deviation: float | None


class EvaluationSummary(BaseModel):
    evaluation_run_id: UUID
    result_count: int
    scorers: list[ScorerAggregate]


class EvaluationEventRead(BaseModel):
    event_id: UUID
    evaluation_run: EvaluationRunRead
    results: list[TestResultRead]


class IntegrationEvaluationRead(BaseModel):
    evaluation_run: EvaluationRunRead
    results: list[TestResultRead]


class ConversationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=200)

    @field_validator("title")
    @classmethod
    def validate_title(cls, value: str) -> str:
        title = value.strip()
        if not title:
            raise ValueError("title cannot be blank")
        return title


class ConversationUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=200)

    @field_validator("title")
    @classmethod
    def validate_title(cls, value: str) -> str:
        title = value.strip()
        if not title:
            raise ValueError("title cannot be blank")
        return title


class ConversationRead(ORMModel):
    id: UUID
    project_id: UUID
    title: str
    created_at: datetime
    updated_at: datetime


class ConversationMessageCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content: str = Field(min_length=1, max_length=100_000)

    @field_validator("content")
    @classmethod
    def validate_content(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("content cannot be blank")
        return value


class ConversationMessageRead(ORMModel):
    id: UUID
    conversation_id: UUID
    role: Literal["user", "assistant"]
    content: str
    metadata_json: dict[str, Any]
    created_at: datetime
    updated_at: datetime


AssistantTaskType = Literal[
    "general",
    "summarization",
    "reasoning",
    "research_synthesis",
    "page_understanding",
    "code_assistance",
    "document_analysis",
    "structured_extraction",
]


class ContextSourceCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_id: str = Field(min_length=1, max_length=100)
    source_type: Literal["page", "selected_text", "document", "manual"]
    title: str = Field(default="Untitled source", max_length=500)
    url: str | None = Field(default=None, max_length=2_048)
    captured_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    content: str = Field(min_length=1, max_length=20_000)

    @field_validator("url")
    @classmethod
    def validate_source_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        parsed = urlsplit(value)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username
            or parsed.password
        ):
            raise ValueError("source URL must be an HTTP(S) URL without credentials")
        return f"{parsed.scheme}://{parsed.netloc}{parsed.path}"

    @field_validator("captured_at")
    @classmethod
    def require_aware_capture_time(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("captured_at must include a UTC offset")
        return value.astimezone(UTC)


class AssistantGenerationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message: str = Field(min_length=1, max_length=20_000)
    task_type: AssistantTaskType = "general"
    context_sources: list[ContextSourceCreate] = Field(default_factory=list, max_length=5)
    context_text: str = Field(default="", max_length=10_000)

    @field_validator("message")
    @classmethod
    def validate_message(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("message cannot be blank")
        return value.strip()

    @model_validator(mode="after")
    def validate_sources(self) -> "AssistantGenerationRequest":
        source_ids = [source.source_id for source in self.context_sources]
        if len(set(source_ids)) != len(source_ids):
            raise ValueError("context source IDs must be unique")
        context_size = len(self.context_text) + sum(
            len(source.content) for source in self.context_sources
        )
        if context_size > 60_000:
            raise ValueError("combined context exceeds 60,000 characters")
        return self


class AssistantProviderStatus(BaseModel):
    configured: bool
    provider: str | None
    model: str | None
    missing_configuration: list[str]
    configuration_errors: list[str] = Field(default_factory=list)
    streaming_supported: bool = False
    supported_tasks: list[AssistantTaskType]


class GenerationUsage(BaseModel):
    input_tokens: int | None
    output_tokens: int | None


class AssistantGenerationRead(BaseModel):
    user_message: ConversationMessageRead
    assistant_message: ConversationMessageRead
    provider: str
    model: str
    usage: GenerationUsage


class TavilySearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=1, max_length=500)
    search_depth: Literal["basic", "advanced"] = "basic"
    max_results: int = Field(default=5, ge=1, le=20)

    @field_validator("query")
    @classmethod
    def validate_query(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("query cannot be blank")
        return value.strip()


class TavilyStatus(BaseModel):
    configured: bool
    search_depths: list[Literal["basic", "advanced"]] = ["basic", "advanced"]
    message: str


class TavilySource(BaseModel):
    title: str
    url: str
    content: str
    score: float | None = None
    published_date: str | None = None


class TavilySearchRead(BaseModel):
    id: UUID
    query: str
    search_depth: str
    result_count: int
    results: list[TavilySource]
    created_at: datetime


class KnowledgeItemCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=500)
    item_type: Literal["webpage", "selected_text", "research", "note", "reference"] = "note"
    content: str = Field(min_length=1, max_length=100_000)
    source_url: str | None = Field(default=None, max_length=2_048)
    tags: list[str] = Field(default_factory=list, max_length=50)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("source_url")
    @classmethod
    def validate_source_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        parsed = urlsplit(value)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username
            or parsed.password
        ):
            raise ValueError("source_url must be an HTTP(S) URL without credentials")
        return f"{parsed.scheme}://{parsed.netloc}{parsed.path}"


class KnowledgeItemUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=1, max_length=500)
    item_type: Literal["webpage", "selected_text", "research", "note", "reference"] | None = None
    content: str | None = Field(default=None, min_length=1, max_length=100_000)
    source_url: str | None = None
    tags: list[str] | None = Field(default=None, max_length=50)
    metadata: dict[str, Any] | None = None
    archived: bool | None = None

    @model_validator(mode="after")
    def validate_patch(self) -> "KnowledgeItemUpdate":
        if not self.model_fields_set:
            raise ValueError("at least one field must be provided")
        return self


class KnowledgeItemRead(ORMModel):
    id: UUID
    owner_user_id: UUID
    project_id: UUID
    title: str
    item_type: str
    content: str
    source_url: str | None
    tags: list[str] = Field(validation_alias=AliasChoices("tags_json", "tags"))
    metadata: dict[str, Any] = Field(validation_alias=AliasChoices("metadata_json", "metadata"))
    archived: bool
    created_at: datetime
    updated_at: datetime


class ErrorDetail(BaseModel):
    code: str
    message: str
    details: Any = None


class ErrorResponse(BaseModel):
    error: ErrorDetail


class AuthUserRead(BaseModel):
    id: UUID
    email: str
    display_name: str


class AuthTokenRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    grant_type: Literal["authorization_code", "refresh_token"]
    client_id: str = Field(min_length=1, max_length=80)
    code: str | None = Field(default=None, min_length=16, max_length=256)
    redirect_uri: str | None = Field(default=None, min_length=1, max_length=512)
    code_verifier: str | None = Field(default=None, min_length=43, max_length=128)
    refresh_token: str | None = Field(default=None, min_length=16, max_length=256)

    @model_validator(mode="after")
    def validate_grant_fields(self) -> "AuthTokenRequest":
        if self.grant_type == "authorization_code":
            if not self.code or not self.redirect_uri or not self.code_verifier:
                raise ValueError("authorization_code requires code, redirect_uri, and verifier")
            if self.refresh_token is not None:
                raise ValueError("refresh_token is not valid for authorization_code")
        elif not self.refresh_token:
            raise ValueError("refresh_token grant requires refresh_token")
        elif any(value is not None for value in (self.code, self.redirect_uri, self.code_verifier)):
            raise ValueError("authorization-code fields are not valid for refresh_token")
        return self


class AuthTokenRead(BaseModel):
    access_token: str
    refresh_token: str
    token_type: Literal["Bearer"] = "Bearer"
    expires_in: int
    user: AuthUserRead


ItemT = TypeVar("ItemT")


class Page(BaseModel, Generic[ItemT]):
    items: list[ItemT]
    total: int
    page: int
    page_size: int
    pages: int
