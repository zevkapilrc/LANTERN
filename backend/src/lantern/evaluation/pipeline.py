import logging
from collections.abc import Sequence

from lantern.evaluation.scorers import EvaluationInput, ScorerRegistry
from lantern.schemas import ScorerOutput

logger = logging.getLogger(__name__)


class ScoringPipeline:
    def __init__(self, registry: ScorerRegistry) -> None:
        self.registry = registry

    def run(self, record: EvaluationInput, scorer_names: Sequence[str]) -> list[ScorerOutput]:
        outputs: list[ScorerOutput] = []
        for name in scorer_names:
            scorer = self.registry.get(name)
            try:
                validated_input = scorer.input_schema.model_validate(record)
                output = scorer.score(validated_input)
                outputs.append(scorer.output_schema.model_validate(output))
            except Exception as exc:
                logger.exception("Scorer execution failed: %s", name)
                outputs.append(
                    ScorerOutput(
                        scorer_name=scorer.name,
                        scorer_version=scorer.version,
                        kind=scorer.kind,
                        unit=scorer.unit,
                        score=None,
                        status="error",
                        explanation="Scorer raised an exception; other scorers continued.",
                        evaluation_metadata={"exception_type": type(exc).__name__},
                        error_state="scorer_execution_error",
                    )
                )
        return outputs
