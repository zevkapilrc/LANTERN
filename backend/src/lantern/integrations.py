import logging
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from lantern.errors import ServiceError
from lantern.evaluation.service import evaluation_service
from lantern.models import Dataset, EvaluationRun, Project, RegisteredModel, TestCase, TestResult
from lantern.schemas import (
    EvaluationEventCreate,
    EvaluationEventRead,
    EvaluationRunRead,
    IntegrationEvaluationRead,
    TestResultRead,
)

logger = logging.getLogger(__name__)


class IntegrationService:
    def submit_event(
        self, session: Session, project_id: UUID, payload: EvaluationEventCreate
    ) -> EvaluationEventRead:
        if payload.project_id != project_id:
            raise ServiceError(
                403,
                "project_key_scope_mismatch",
                "The API key is not authorized for the requested project.",
            )
        project = session.get(Project, project_id)
        if project is None:
            raise ServiceError(404, "project_not_found", "Project not found.")

        dataset: Dataset | None = None
        if payload.dataset_id is not None:
            dataset = session.get(Dataset, payload.dataset_id)
            if dataset is None or dataset.project_id != project_id:
                raise ServiceError(404, "dataset_not_found", "Dataset not found.")

        source_case: TestCase | None = None
        if payload.test_case_id is not None:
            source_case = session.get(TestCase, payload.test_case_id)
            if source_case is None or source_case.project_id != project_id:
                raise ServiceError(404, "test_case_not_found", "Test case not found.")
            if (
                dataset is not None
                and source_case.dataset_id is not None
                and source_case.dataset_id != dataset.id
            ):
                raise ServiceError(
                    422,
                    "test_case_dataset_mismatch",
                    "The referenced test case does not belong to the requested dataset.",
                )
            if dataset is None and source_case.dataset_id is not None:
                dataset = session.get(Dataset, source_case.dataset_id)

        model: RegisteredModel | None = None
        if payload.model_id is not None:
            model = session.get(RegisteredModel, payload.model_id)
            if model is None or model.project_id != project_id:
                raise ServiceError(404, "model_not_found", "Registered model not found.")
            if payload.model_name is not None and payload.model_name != model.name:
                raise ServiceError(
                    422,
                    "model_name_mismatch",
                    "The supplied model name does not match the registered model.",
                )
            if payload.model_version is not None and payload.model_version != model.version:
                raise ServiceError(
                    422,
                    "model_version_mismatch",
                    "The supplied model version does not match the registered model.",
                )

        metadata = dict(payload.metadata_json)
        if source_case is not None:
            metadata["source_test_case_id"] = str(source_case.id)
        event_id = uuid4()
        test_case = TestCase(
            project_id=project_id,
            dataset_id=dataset.id if dataset else None,
            external_id=str(event_id) if dataset else None,
            title=f"Integration event {event_id}",
            input_text=payload.input_text,
            observed_output=payload.output_text,
            source_type=payload.source_type,
            model_name=model.name if model else payload.model_name,
            model_version=model.version if model else payload.model_version,
            context_text=payload.context_text,
            expected_output=(
                payload.expected_output
                if payload.expected_output is not None
                else (source_case.expected_output if source_case else None)
            ),
            expected_format=(
                payload.expected_format
                if payload.expected_format is not None
                else (source_case.expected_format if source_case else None)
            ),
            latency_ms=payload.latency_ms,
            metadata_json=metadata,
            occurred_at=payload.timestamp,
        )
        session.add(test_case)
        try:
            session.commit()
        except IntegrityError as exc:
            session.rollback()
            raise ServiceError(
                409, "event_persistence_conflict", "Evaluation event could not be stored."
            ) from exc

        run = evaluation_service.execute_records(
            session,
            project_id=project_id,
            dataset_id=dataset.id if dataset else None,
            model_id=model.id if model else None,
            cases=[test_case],
        )
        results = list(
            session.scalars(select(TestResult).where(TestResult.evaluation_run_id == run.id))
        )
        return EvaluationEventRead(
            event_id=test_case.id,
            evaluation_run=EvaluationRunRead.model_validate(run),
            results=[TestResultRead.model_validate(result) for result in results],
        )

    @staticmethod
    def get_evaluation(
        session: Session, project_id: UUID, run_id: UUID
    ) -> IntegrationEvaluationRead:
        run = session.get(EvaluationRun, run_id)
        if run is None or run.project_id != project_id:
            raise ServiceError(404, "evaluation_run_not_found", "Evaluation run not found.")
        results = list(
            session.scalars(
                select(TestResult)
                .where(TestResult.evaluation_run_id == run.id)
                .order_by(TestResult.test_case_id)
            )
        )
        return IntegrationEvaluationRead(
            evaluation_run=EvaluationRunRead.model_validate(run),
            results=[TestResultRead.model_validate(result) for result in results],
        )


integration_service = IntegrationService()
