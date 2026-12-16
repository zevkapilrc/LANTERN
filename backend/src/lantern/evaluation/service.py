import logging
from collections import defaultdict
from pathlib import Path
from statistics import fmean, pstdev
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from lantern.errors import ServiceError
from lantern.evaluation.ingestion import ingest_dataset
from lantern.evaluation.pipeline import ScoringPipeline
from lantern.evaluation.scorers import EvaluationInput, ScorerRegistry, create_default_registry
from lantern.models import (
    Dataset,
    EvaluationRun,
    RegisteredModel,
    TestCase,
    TestResult,
    utc_now,
)
from lantern.schemas import (
    DatasetIngestionRead,
    EvaluationRunCreate,
    EvaluationSummary,
    ScorerAggregate,
    ScorerInfo,
)

logger = logging.getLogger(__name__)
RUNNER_VERSION = "1.0.0"


class EvaluationService:
    def __init__(self, registry: ScorerRegistry | None = None) -> None:
        self.registry = registry or create_default_registry()
        self.pipeline = ScoringPipeline(self.registry)

    def scorer_catalog(self) -> list[ScorerInfo]:
        return [
            ScorerInfo(
                name=scorer.name,
                version=scorer.version,
                kind=scorer.kind,
                input_schema=scorer.input_schema.model_json_schema(),
                output_schema=scorer.output_schema.model_json_schema(),
            )
            for scorer in self.registry.list()
        ]

    def ingest(
        self,
        session: Session,
        dataset_id: UUID,
        content: bytes,
        input_format: str,
        *,
        max_bytes: int,
        max_records: int,
        artifacts_dir: Path,
    ) -> DatasetIngestionRead:
        ingestion = ingest_dataset(
            session,
            dataset_id,
            content,
            input_format,
            max_bytes=max_bytes,
            max_records=max_records,
            artifacts_dir=artifacts_dir,
        )
        return DatasetIngestionRead.model_validate(ingestion)

    def execute(self, session: Session, request: EvaluationRunCreate) -> EvaluationRun:
        dataset = session.get(Dataset, request.dataset_id)
        if dataset is None:
            raise ServiceError(404, "dataset_not_found", "Dataset not found.")
        cases = list(
            session.scalars(
                select(TestCase).where(TestCase.dataset_id == dataset.id).order_by(TestCase.id)
            )
        )
        if not cases:
            raise ServiceError(
                422, "dataset_has_no_records", "Evaluation requires at least one dataset record."
            )

        model: RegisteredModel | None = None
        if request.model_id is not None:
            model = session.get(RegisteredModel, request.model_id)
            if model is None:
                raise ServiceError(404, "model_not_found", "Registered model not found.")
            if model.project_id != dataset.project_id:
                raise ServiceError(
                    422,
                    "model_project_mismatch",
                    "The registered model must belong to the dataset project.",
                )

        scorer_names = request.scorer_names or [scorer.name for scorer in self.registry.list()]
        return self.execute_records(
            session,
            project_id=dataset.project_id,
            dataset_id=dataset.id,
            model_id=model.id if model else None,
            cases=cases,
            scorer_names=scorer_names,
        )

    def execute_records(
        self,
        session: Session,
        *,
        project_id: UUID,
        dataset_id: UUID | None,
        model_id: UUID | None,
        cases: list[TestCase],
        scorer_names: list[str] | None = None,
    ) -> EvaluationRun:
        if not cases:
            raise ServiceError(
                422, "evaluation_has_no_records", "Evaluation requires at least one test case."
            )
        scorer_names = scorer_names or [scorer.name for scorer in self.registry.list()]
        unknown = [
            name for name in scorer_names if name not in {s.name for s in self.registry.list()}
        ]
        if unknown:
            raise ServiceError(
                422,
                "unknown_scorers",
                "One or more requested scorers are not registered.",
                {"unknown_scorers": unknown},
            )

        run = EvaluationRun(
            project_id=project_id,
            model_id=model_id,
            dataset_id=dataset_id,
            status="running",
            started_at=utc_now(),
            configuration={
                "runner_version": RUNNER_VERSION,
                "scorers": [
                    {
                        "name": name,
                        "version": self.registry.get(name).version,
                    }
                    for name in scorer_names
                ],
                "execution_mode": "local_synchronous",
            },
        )
        session.add(run)
        session.commit()

        results: list[TestResult] = []
        for case in cases:
            evaluation_input = EvaluationInput(
                test_case_id=case.id,
                input_text=case.input_text,
                observed_output=case.observed_output or "",
                expected_output=case.expected_output,
                expected_format=case.expected_format,
                latency_ms=case.latency_ms,
                previous_responses=case.previous_responses,
            )
            scorer_results = self.pipeline.run(evaluation_input, scorer_names)
            results.append(
                TestResult(
                    evaluation_run_id=run.id,
                    test_case_id=case.id,
                    status="completed",
                    response_text=case.observed_output,
                    metrics={
                        "scorers": [result.model_dump(mode="json") for result in scorer_results]
                    },
                )
            )

        run.completed_at = utc_now()
        run.status = "completed"
        session.add_all(results)
        try:
            session.commit()
        except SQLAlchemyError as exc:
            session.rollback()
            failed_run = session.get(EvaluationRun, run.id)
            if failed_run is not None:
                failed_run.status = "failed"
                failed_run.completed_at = utc_now()
                session.commit()
            logger.exception("Could not persist evaluation results for run %s", run.id)
            raise ServiceError(
                500,
                "evaluation_persistence_failed",
                "Evaluation results could not be persisted.",
            ) from exc
        return run

    def summary(self, session: Session, run_id: UUID) -> EvaluationSummary:
        run = session.get(EvaluationRun, run_id)
        if run is None:
            raise ServiceError(404, "evaluation_run_not_found", "Evaluation run not found.")
        results = list(
            session.scalars(
                select(TestResult)
                .where(TestResult.evaluation_run_id == run_id)
                .order_by(TestResult.test_case_id)
            )
        )
        grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for result in results:
            for scorer_result in (result.metrics or {}).get("scorers", []):
                grouped[scorer_result["scorer_name"]].append(scorer_result)

        aggregates: list[ScorerAggregate] = []
        for scorer_name in sorted(grouped):
            values = grouped[scorer_name]
            scored = [
                float(item["score"])
                for item in values
                if item["status"] == "scored" and item["score"] is not None
            ]
            first = values[0]
            aggregates.append(
                ScorerAggregate(
                    scorer_name=scorer_name,
                    scorer_version=first["scorer_version"],
                    kind=first["kind"],
                    unit=first["unit"],
                    result_count=len(values),
                    scored_count=len(scored),
                    skipped_count=sum(item["status"] == "skipped" for item in values),
                    error_count=sum(item["status"] == "error" for item in values),
                    mean=fmean(scored) if scored else None,
                    standard_deviation=pstdev(scored) if scored else None,
                )
            )
        return EvaluationSummary(
            evaluation_run_id=run_id,
            result_count=len(results),
            scorers=aggregates,
        )


evaluation_service = EvaluationService()
