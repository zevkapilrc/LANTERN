import json
import re
from collections.abc import Sequence
from typing import Protocol
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from lantern.schemas import ScorerOutput

STOP_WORDS = {
    "a",
    "an",
    "and",
    "are",
    "as",
    "at",
    "be",
    "by",
    "for",
    "from",
    "how",
    "in",
    "is",
    "it",
    "of",
    "on",
    "or",
    "that",
    "the",
    "to",
    "was",
    "what",
    "when",
    "where",
    "which",
    "who",
    "why",
    "with",
}


class EvaluationInput(BaseModel):
    model_config = ConfigDict(frozen=True)

    test_case_id: UUID
    input_text: str
    observed_output: str
    expected_output: str | None = None
    expected_format: str | None = None
    latency_ms: float | None = None
    previous_responses: list[str] = Field(default_factory=list)


class Scorer(Protocol):
    name: str
    version: str
    kind: str
    unit: str
    input_schema: type[BaseModel]
    output_schema: type[BaseModel]

    def score(self, record: EvaluationInput) -> ScorerOutput: ...


def _tokens(text: str) -> set[str]:
    return {
        token for token in re.findall(r"\b[\w'-]+\b", text.casefold()) if token not in STOP_WORDS
    }


def _similarity(left: str, right: str) -> float:
    if not left.strip() or not right.strip():
        return 0.0
    try:
        vectors = TfidfVectorizer().fit_transform([left, right])
    except ValueError:
        return float(left.casefold().strip() == right.casefold().strip())
    similarity = float(cosine_similarity(vectors[0:1], vectors[1:2])[0, 0])
    return min(1.0, max(0.0, similarity))


def _result(
    name: str,
    *,
    kind: str,
    unit: str,
    score: float | None,
    status: str,
    explanation: str,
    metadata: dict | None = None,
    error_state: str | None = None,
) -> ScorerOutput:
    return ScorerOutput(
        scorer_name=name,
        scorer_version="1.0.0",
        kind=kind,
        unit=unit,
        score=score,
        status=status,
        explanation=explanation,
        evaluation_metadata=metadata or {},
        error_state=error_state,
    )


class RelevanceScorer:
    name = "relevance"
    version = "1.0.0"
    kind = "deterministic"
    unit = "input_term_coverage"
    input_schema = EvaluationInput
    output_schema = ScorerOutput

    def score(self, record: EvaluationInput) -> ScorerOutput:
        terms = _tokens(record.input_text)
        if not terms:
            return _result(
                self.name,
                kind=self.kind,
                unit=self.unit,
                score=None,
                status="skipped",
                explanation="Input has no scorable content terms.",
                error_state="no_content_terms",
            )
        response_terms = _tokens(record.observed_output)
        covered = len(terms & response_terms)
        return _result(
            self.name,
            kind=self.kind,
            unit=self.unit,
            score=covered / len(terms),
            status="scored",
            explanation=(
                "Fraction of non-stopword input terms present in the response; "
                "this lexical heuristic is not a factuality judgment."
            ),
            metadata={"input_term_count": len(terms), "covered_term_count": covered},
        )


class CompletenessScorer:
    name = "completeness"
    version = "1.0.0"
    kind = "deterministic"
    unit = "reference_term_recall"
    input_schema = EvaluationInput
    output_schema = ScorerOutput

    def score(self, record: EvaluationInput) -> ScorerOutput:
        if record.expected_output is None:
            return _result(
                self.name,
                kind=self.kind,
                unit=self.unit,
                score=None,
                status="skipped",
                explanation="No reference output was supplied.",
                error_state="missing_reference",
            )
        reference_terms = _tokens(record.expected_output)
        if not reference_terms:
            return _result(
                self.name,
                kind=self.kind,
                unit=self.unit,
                score=None,
                status="skipped",
                explanation="Reference output has no scorable content terms.",
                error_state="empty_reference",
            )
        covered = len(reference_terms & _tokens(record.observed_output))
        return _result(
            self.name,
            kind=self.kind,
            unit=self.unit,
            score=covered / len(reference_terms),
            status="scored",
            explanation=(
                "Fraction of non-stopword reference terms present in the response; "
                "this overlap proxy does not establish semantic completeness."
            ),
            metadata={"reference_term_count": len(reference_terms), "covered_term_count": covered},
        )


class ResponseConsistencyScorer:
    name = "response_consistency"
    version = "1.0.0"
    kind = "deterministic"
    unit = "tfidf_cosine_similarity"
    input_schema = EvaluationInput
    output_schema = ScorerOutput

    def score(self, record: EvaluationInput) -> ScorerOutput:
        if not record.previous_responses:
            return _result(
                self.name,
                kind=self.kind,
                unit=self.unit,
                score=None,
                status="skipped",
                explanation="No prior responses were supplied for comparison.",
                error_state="missing_prior_responses",
            )
        similarities = [
            _similarity(record.observed_output, prior) for prior in record.previous_responses
        ]
        return _result(
            self.name,
            kind=self.kind,
            unit=self.unit,
            score=sum(similarities) / len(similarities),
            status="scored",
            explanation=(
                "Mean TF-IDF cosine similarity to supplied prior responses. "
                "Text similarity is only a consistency proxy, not truth verification."
            ),
            metadata={"comparison_count": len(similarities)},
        )


class FormatComplianceScorer:
    name = "format_compliance"
    version = "1.0.0"
    kind = "deterministic"
    unit = "boolean_compliance"
    input_schema = EvaluationInput
    output_schema = ScorerOutput

    def score(self, record: EvaluationInput) -> ScorerOutput:
        expected_format = record.expected_format
        if expected_format is None:
            return _result(
                self.name,
                kind=self.kind,
                unit=self.unit,
                score=None,
                status="skipped",
                explanation="No expected response format was specified.",
                error_state="missing_expected_format",
            )
        if expected_format == "non_empty":
            compliant = bool(record.observed_output.strip())
        else:
            try:
                parsed = json.loads(record.observed_output)
                compliant = expected_format != "json_object" or isinstance(parsed, dict)
            except json.JSONDecodeError:
                compliant = False
        return _result(
            self.name,
            kind=self.kind,
            unit=self.unit,
            score=float(compliant),
            status="scored",
            explanation=(
                f"Response {'matches' if compliant else 'does not match'} {expected_format}."
            ),
            metadata={"expected_format": expected_format},
        )


class SemanticSimilarityScorer:
    name = "semantic_similarity"
    version = "1.0.0"
    kind = "deterministic"
    unit = "tfidf_cosine_similarity"
    input_schema = EvaluationInput
    output_schema = ScorerOutput

    def score(self, record: EvaluationInput) -> ScorerOutput:
        if record.expected_output is None:
            return _result(
                self.name,
                kind=self.kind,
                unit=self.unit,
                score=None,
                status="skipped",
                explanation="No reference output was supplied.",
                error_state="missing_reference",
            )
        return _result(
            self.name,
            kind=self.kind,
            unit=self.unit,
            score=_similarity(record.observed_output, record.expected_output),
            status="scored",
            explanation=(
                "TF-IDF bag-of-words cosine similarity to the reference. "
                "This lexical baseline is not proof of semantic equivalence or truth."
            ),
            metadata={"vectorizer": "scikit-learn TfidfVectorizer"},
        )


class LatencyScorer:
    name = "latency"
    version = "1.0.0"
    kind = "deterministic"
    unit = "milliseconds"
    input_schema = EvaluationInput
    output_schema = ScorerOutput

    def score(self, record: EvaluationInput) -> ScorerOutput:
        if record.latency_ms is None:
            return _result(
                self.name,
                kind=self.kind,
                unit=self.unit,
                score=None,
                status="skipped",
                explanation="No measured latency was supplied.",
                error_state="missing_latency",
            )
        return _result(
            self.name,
            kind=self.kind,
            unit=self.unit,
            score=record.latency_ms,
            status="scored",
            explanation="Recorded latency in milliseconds; the engine does not time model calls.",
        )


class ScorerRegistry:
    def __init__(self, scorers: Sequence[Scorer] = ()) -> None:
        self._scorers: dict[str, Scorer] = {}
        for scorer in scorers:
            self.register(scorer)

    def register(self, scorer: Scorer) -> None:
        if scorer.name in self._scorers:
            raise ValueError(f"Scorer already registered: {scorer.name}")
        self._scorers[scorer.name] = scorer

    def get(self, name: str) -> Scorer:
        try:
            return self._scorers[name]
        except KeyError as exc:
            raise KeyError(f"Unknown scorer: {name}") from exc

    def list(self) -> list[Scorer]:
        return list(self._scorers.values())


def create_default_registry() -> ScorerRegistry:
    return ScorerRegistry(
        (
            RelevanceScorer(),
            CompletenessScorer(),
            ResponseConsistencyScorer(),
            FormatComplianceScorer(),
            SemanticSimilarityScorer(),
            LatencyScorer(),
        )
    )
