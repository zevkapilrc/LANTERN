from typing import Any
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from lantern.errors import ServiceError
from lantern.models import (
    Dataset,
    Project,
    RegisteredModel,
    TestCase,
)
from lantern.repositories import (
    Repository,
    datasets,
    evaluation_runs,
    projects,
    registered_models,
    test_cases,
    test_results,
)
from lantern.schemas import (
    DatasetCreate,
    DatasetUpdate,
    ModelRegistrationCreate,
    ProjectCreate,
    ProjectUpdate,
    TestCaseCreate,
    TestCaseUpdate,
)


def _commit(session: Session) -> None:
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise ServiceError(
            409,
            "resource_conflict",
            "The operation conflicts with existing or referenced data.",
        ) from exc


def _get_or_404(repository: Repository[Any], session: Session, entity_id: UUID, kind: str) -> Any:
    entity = repository.get(session, entity_id)
    if entity is None:
        raise ServiceError(
            404, f"{kind}_not_found", f"{kind.replace('_', ' ').capitalize()} not found."
        )
    return entity


def _page(
    repository: Repository[Any], session: Session, page: int, page_size: int, **filters: Any
) -> dict[str, Any]:
    items, total = repository.list(
        session,
        page=page,
        page_size=page_size,
        filters={key: value for key, value in filters.items() if value is not None},
    )
    return {
        "items": items,
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": (total + page_size - 1) // page_size,
    }


class ProjectService:
    def list(self, session: Session, page: int, page_size: int) -> dict[str, Any]:
        return _page(projects, session, page, page_size)

    def get(self, session: Session, project_id: UUID) -> Project:
        return _get_or_404(projects, session, project_id, "project")

    def create(self, session: Session, payload: ProjectCreate) -> Project:
        project = Project(**payload.model_dump())
        projects.add(session, project)
        _commit(session)
        return project

    def update(self, session: Session, project_id: UUID, payload: ProjectUpdate) -> Project:
        project = self.get(session, project_id)
        for key, value in payload.model_dump(exclude_unset=True).items():
            setattr(project, key, value)
        _commit(session)
        return project

    def delete(self, session: Session, project_id: UUID) -> None:
        project = self.get(session, project_id)
        projects.delete(session, project)
        _commit(session)


class DatasetService:
    def list(
        self, session: Session, page: int, page_size: int, project_id: UUID | None
    ) -> dict[str, Any]:
        return _page(datasets, session, page, page_size, project_id=project_id)

    def get(self, session: Session, dataset_id: UUID) -> Dataset:
        return _get_or_404(datasets, session, dataset_id, "dataset")

    def create(self, session: Session, payload: DatasetCreate) -> Dataset:
        _get_or_404(projects, session, payload.project_id, "project")
        dataset = Dataset(**payload.model_dump())
        datasets.add(session, dataset)
        _commit(session)
        return dataset

    def update(self, session: Session, dataset_id: UUID, payload: DatasetUpdate) -> Dataset:
        dataset = self.get(session, dataset_id)
        for key, value in payload.model_dump(exclude_unset=True).items():
            setattr(dataset, key, value)
        _commit(session)
        return dataset

    def delete(self, session: Session, dataset_id: UUID) -> None:
        dataset = self.get(session, dataset_id)
        datasets.delete(session, dataset)
        _commit(session)


class ModelService:
    def list(
        self, session: Session, page: int, page_size: int, project_id: UUID | None
    ) -> dict[str, Any]:
        return _page(registered_models, session, page, page_size, project_id=project_id)

    def register(self, session: Session, payload: ModelRegistrationCreate) -> RegisteredModel:
        _get_or_404(projects, session, payload.project_id, "project")
        model = RegisteredModel(**payload.model_dump())
        registered_models.add(session, model)
        _commit(session)
        return model


class TestCaseService:
    def list(
        self, session: Session, page: int, page_size: int, project_id: UUID | None
    ) -> dict[str, Any]:
        return _page(test_cases, session, page, page_size, project_id=project_id)

    def get(self, session: Session, test_case_id: UUID) -> TestCase:
        return _get_or_404(test_cases, session, test_case_id, "test_case")

    @staticmethod
    def _validate_dataset(session: Session, project_id: UUID, dataset_id: UUID | None) -> None:
        if dataset_id is None:
            return
        dataset = _get_or_404(datasets, session, dataset_id, "dataset")
        if dataset.project_id != project_id:
            raise ServiceError(
                422,
                "dataset_project_mismatch",
                "The dataset must belong to the same project as the test case.",
            )

    def create(self, session: Session, payload: TestCaseCreate) -> TestCase:
        _get_or_404(projects, session, payload.project_id, "project")
        self._validate_dataset(session, payload.project_id, payload.dataset_id)
        test_case = TestCase(**payload.model_dump())
        test_cases.add(session, test_case)
        _commit(session)
        return test_case

    def update(self, session: Session, test_case_id: UUID, payload: TestCaseUpdate) -> TestCase:
        test_case = self.get(session, test_case_id)
        changes = payload.model_dump(exclude_unset=True)
        self._validate_dataset(
            session, test_case.project_id, changes.get("dataset_id", test_case.dataset_id)
        )
        for key, value in changes.items():
            setattr(test_case, key, value)
        _commit(session)
        return test_case

    def delete(self, session: Session, test_case_id: UUID) -> None:
        test_case = self.get(session, test_case_id)
        test_cases.delete(session, test_case)
        _commit(session)


class EvaluationReadService:
    def list_runs(
        self, session: Session, page: int, page_size: int, project_id: UUID | None
    ) -> dict[str, Any]:
        return _page(evaluation_runs, session, page, page_size, project_id=project_id)

    def list_results(
        self, session: Session, run_id: UUID, page: int, page_size: int
    ) -> dict[str, Any]:
        _get_or_404(evaluation_runs, session, run_id, "evaluation_run")
        return _page(test_results, session, page, page_size, evaluation_run_id=run_id)


project_service = ProjectService()
dataset_service = DatasetService()
model_service = ModelService()
test_case_service = TestCaseService()
evaluation_read_service = EvaluationReadService()
