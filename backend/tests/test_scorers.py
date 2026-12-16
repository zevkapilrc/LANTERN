from uuid import uuid4

import pytest

from lantern.evaluation.pipeline import ScoringPipeline
from lantern.evaluation.scorers import (
    CompletenessScorer,
    EvaluationInput,
    FormatComplianceScorer,
    LatencyScorer,
    RelevanceScorer,
    ResponseConsistencyScorer,
    ScorerRegistry,
    SemanticSimilarityScorer,
)


def make_input(**changes) -> EvaluationInput:
    fields = {
        "test_case_id": uuid4(),
        "input_text": "What is the capital of France?",
        "observed_output": "Paris is the capital of France.",
    }
    fields.update(changes)
    return EvaluationInput(**fields)


def test_relevance_is_a_deterministic_lexical_coverage_measure() -> None:
    result = RelevanceScorer().score(make_input())
    assert result.status == "scored"
    assert result.kind == "deterministic"
    assert result.score == 1.0
    assert result.evaluation_metadata["covered_term_count"] == 2
    assert "not a factuality judgment" in result.explanation


def test_completeness_and_similarity_require_a_reference() -> None:
    record = make_input()
    completeness = CompletenessScorer().score(record)
    similarity = SemanticSimilarityScorer().score(record)
    assert completeness.status == "skipped"
    assert completeness.error_state == "missing_reference"
    assert similarity.status == "skipped"
    assert similarity.score is None


def test_reference_scorers_return_individual_scores() -> None:
    record = make_input(expected_output="The capital of France is Paris.")
    completeness = CompletenessScorer().score(record)
    similarity = SemanticSimilarityScorer().score(record)
    assert completeness.score == 1.0
    assert 0.0 <= similarity.score <= 1.0
    assert similarity.kind == "deterministic"
    assert "not proof" in similarity.explanation


def test_consistency_format_and_latency_have_explicit_missing_data_states() -> None:
    record = make_input()
    assert ResponseConsistencyScorer().score(record).status == "skipped"
    assert FormatComplianceScorer().score(record).error_state == "missing_expected_format"
    assert LatencyScorer().score(record).error_state == "missing_latency"

    consistent = ResponseConsistencyScorer().score(
        make_input(previous_responses=["The capital of France is Paris."])
    )
    valid_json = FormatComplianceScorer().score(
        make_input(observed_output='{"answer":"Paris"}', expected_format="json_object")
    )
    latency = LatencyScorer().score(make_input(latency_ms=25.5))
    assert consistent.status == "scored"
    assert consistent.score == 1.0
    assert valid_json.score == 1.0
    assert latency.score == 25.5
    assert latency.unit == "milliseconds"


def test_scorer_pipeline_isolates_a_failing_scorer(caplog: pytest.LogCaptureFixture) -> None:
    class BrokenScorer:
        name = "broken"
        version = "0.0.1"
        kind = "deterministic"
        unit = "none"
        input_schema = EvaluationInput
        output_schema = RelevanceScorer.output_schema

        def score(self, record: EvaluationInput):
            raise RuntimeError("intentional test fault")

    registry = ScorerRegistry([BrokenScorer(), RelevanceScorer()])
    results = ScoringPipeline(registry).run(make_input(), ["broken", "relevance"])
    assert [result.status for result in results] == ["error", "scored"]
    assert results[0].error_state == "scorer_execution_error"
    assert results[1].score == 1.0
    assert "Scorer execution failed" in caplog.text
