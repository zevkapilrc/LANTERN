from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class SDKModel(BaseModel):
    model_config = ConfigDict(extra="ignore")


class EvaluationRunRead(SDKModel):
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


class ScorerResultRead(SDKModel):
    scorer_name: str
    scorer_version: str
    kind: Literal["deterministic", "statistical_estimate", "model_judged", "human_annotation"]
    unit: str
    score: float | None
    status: Literal["scored", "skipped", "error"]
    explanation: str
    evaluation_metadata: dict[str, Any]
    error_state: str | None


class TestResultRead(SDKModel):
    id: UUID
    evaluation_run_id: UUID
    test_case_id: UUID
    status: str
    response_text: str | None
    metrics: dict[str, list[ScorerResultRead]] | None
    created_at: datetime
    updated_at: datetime


class EvaluationEventRead(SDKModel):
    event_id: UUID
    evaluation_run: EvaluationRunRead
    results: list[TestResultRead]


class IntegrationEvaluationRead(SDKModel):
    evaluation_run: EvaluationRunRead
    results: list[TestResultRead]
