from typing import Any, Generic, TypeVar
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from lantern.models import (
    Dataset,
    EvaluationRun,
    Project,
    RegisteredModel,
    TestCase,
    TestResult,
)

EntityT = TypeVar("EntityT")


class Repository(Generic[EntityT]):
    def __init__(self, entity_type: type[EntityT]) -> None:
        self.entity_type = entity_type

    def get(self, session: Session, entity_id: UUID) -> EntityT | None:
        return session.get(self.entity_type, entity_id)

    def list(
        self,
        session: Session,
        *,
        page: int,
        page_size: int,
        filters: dict[str, Any] | None = None,
    ) -> tuple[list[EntityT], int]:
        statement = select(self.entity_type)
        count_statement = select(func.count()).select_from(self.entity_type)
        for field, value in (filters or {}).items():
            column = getattr(self.entity_type, field)
            statement = statement.where(column == value)
            count_statement = count_statement.where(column == value)
        statement = (
            statement.order_by(self.entity_type.created_at.desc(), self.entity_type.id)
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        items = list(session.scalars(statement))
        total = int(session.scalar(count_statement) or 0)
        return items, total

    def add(self, session: Session, entity: EntityT) -> EntityT:
        session.add(entity)
        return entity

    def delete(self, session: Session, entity: EntityT) -> None:
        session.delete(entity)


projects = Repository(Project)
datasets = Repository(Dataset)
registered_models = Repository(RegisteredModel)
test_cases = Repository(TestCase)
evaluation_runs = Repository(EvaluationRun)
test_results = Repository(TestResult)
