import hashlib
import json
import os
import tempfile
from pathlib import Path
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from lantern.errors import ServiceError
from lantern.models import Dataset, DatasetIngestion, TestCase
from lantern.schemas import DatasetRecordInput

SUPPORTED_FORMATS = {"json", "jsonl"}


def parse_records(
    content: bytes,
    input_format: str,
    *,
    max_bytes: int,
    max_records: int,
) -> tuple[list[DatasetRecordInput], str]:
    if input_format not in SUPPORTED_FORMATS:
        raise ServiceError(422, "unsupported_dataset_format", "Format must be json or jsonl.")
    if not content:
        raise ServiceError(422, "empty_dataset", "Dataset content is empty.")
    if len(content) > max_bytes:
        raise ServiceError(
            413,
            "dataset_too_large",
            "Dataset exceeds the configured import size limit.",
            {"max_bytes": max_bytes},
        )
    try:
        text_content = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ServiceError(
            422, "invalid_dataset_encoding", "Dataset must be UTF-8 encoded."
        ) from exc

    raw_records: list[object]
    if input_format == "json":
        try:
            document = json.loads(text_content)
        except json.JSONDecodeError as exc:
            raise ServiceError(
                422,
                "invalid_dataset_json",
                "Dataset is not valid JSON.",
                {"line": exc.lineno, "column": exc.colno},
            ) from exc
        if isinstance(document, dict):
            raw_records = document.get("records", [])
        else:
            raw_records = document
        if not isinstance(raw_records, list):
            raise ServiceError(
                422,
                "invalid_dataset_shape",
                "JSON must be an array of records or an object containing a records array.",
            )
    else:
        raw_records = []
        for line_number, line in enumerate(text_content.splitlines(), start=1):
            if not line.strip():
                continue
            try:
                raw_records.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise ServiceError(
                    422,
                    "invalid_dataset_jsonl",
                    "JSONL contains an invalid JSON record.",
                    {"line": line_number, "column": exc.colno},
                ) from exc

    if not raw_records:
        raise ServiceError(422, "empty_dataset", "Dataset contains no records.")
    if len(raw_records) > max_records:
        raise ServiceError(
            413,
            "too_many_dataset_records",
            "Dataset exceeds the configured record limit.",
            {"max_records": max_records},
        )

    records: list[DatasetRecordInput] = []
    seen_external_ids: set[str] = set()
    for index, raw_record in enumerate(raw_records, start=1):
        try:
            record = DatasetRecordInput.model_validate(raw_record)
        except ValidationError as exc:
            details = [
                {
                    "location": list(error["loc"]),
                    "message": error["msg"],
                    "type": error["type"],
                }
                for error in exc.errors()
            ]
            raise ServiceError(
                422,
                "invalid_dataset_record",
                f"Dataset record {index} is invalid.",
                {"record": index, "errors": details},
            ) from exc
        if record.external_id is not None:
            if record.external_id in seen_external_ids:
                raise ServiceError(
                    422,
                    "duplicate_dataset_record_id",
                    "Dataset external_id values must be unique within an import.",
                    {"record": index, "external_id": record.external_id},
                )
            seen_external_ids.add(record.external_id)
        records.append(record)

    return records, hashlib.sha256(content).hexdigest()


def store_dataset_artifact(
    content: bytes,
    dataset_id: UUID,
    checksum: str,
    input_format: str,
    artifacts_dir: Path,
) -> tuple[str, Path, bool]:
    root = artifacts_dir.expanduser().resolve()
    directory = root / "datasets" / str(dataset_id)
    directory.mkdir(parents=True, exist_ok=True)
    resolved_directory = directory.resolve()
    if root not in resolved_directory.parents:
        raise OSError("Dataset artifact path resolves outside the configured artifact directory.")

    artifact = directory / f"{checksum}.{input_format}"
    if artifact.exists():
        existing_checksum = hashlib.sha256(artifact.read_bytes()).hexdigest()
        if existing_checksum != checksum:
            raise OSError("Existing artifact content does not match its content-addressed path.")
        return str(artifact.relative_to(root)), artifact, False

    file_descriptor, temporary_name = tempfile.mkstemp(
        prefix=".ingestion-", suffix=".tmp", dir=directory
    )
    temporary_path = Path(temporary_name)
    try:
        with os.fdopen(file_descriptor, "wb") as temporary_file:
            temporary_file.write(content)
            temporary_file.flush()
            os.fsync(temporary_file.fileno())
        os.replace(temporary_path, artifact)
    finally:
        temporary_path.unlink(missing_ok=True)
    return str(artifact.relative_to(root)), artifact, True


def ingest_dataset(
    session: Session,
    dataset_id,
    content: bytes,
    input_format: str,
    *,
    max_bytes: int,
    max_records: int,
    artifacts_dir: Path,
) -> DatasetIngestion:
    dataset = session.get(Dataset, dataset_id)
    if dataset is None:
        raise ServiceError(404, "dataset_not_found", "Dataset not found.")

    records, checksum = parse_records(
        content,
        input_format,
        max_bytes=max_bytes,
        max_records=max_records,
    )
    duplicate = session.scalar(
        select(DatasetIngestion.id).where(
            DatasetIngestion.dataset_id == dataset_id,
            DatasetIngestion.content_sha256 == checksum,
        )
    )
    if duplicate is not None:
        raise ServiceError(
            409,
            "dataset_import_exists",
            "This exact dataset content has already been imported.",
            {"ingestion_id": str(duplicate)},
        )

    try:
        artifact_path, artifact_file, artifact_created = store_dataset_artifact(
            content,
            dataset.id,
            checksum,
            input_format,
            artifacts_dir,
        )
    except OSError as exc:
        raise ServiceError(
            500, "artifact_storage_failed", "Dataset artifact could not be stored locally."
        ) from exc

    ingestion = DatasetIngestion(
        dataset_id=dataset.id,
        input_format=input_format,
        content_sha256=checksum,
        record_count=len(records),
        artifact_path=artifact_path,
    )
    session.add(ingestion)
    session.add_all(
        [
            TestCase(
                project_id=dataset.project_id,
                dataset_id=dataset.id,
                external_id=record.external_id,
                title=record.title or record.external_id or f"record-{index:05d}",
                input_text=record.input_text,
                observed_output=record.observed_output,
                expected_output=record.expected_output,
                expected_format=record.expected_format,
                latency_ms=record.latency_ms,
                previous_responses=record.previous_responses,
                metadata_json=record.metadata_json,
            )
            for index, record in enumerate(records, start=1)
        ]
    )
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        if artifact_created:
            artifact_file.unlink(missing_ok=True)
        raise ServiceError(
            409,
            "dataset_import_conflict",
            "Dataset records conflict with records already stored for this dataset.",
        ) from exc
    except SQLAlchemyError as exc:
        session.rollback()
        if artifact_created:
            artifact_file.unlink(missing_ok=True)
        raise ServiceError(
            500,
            "dataset_ingestion_persistence_failed",
            "Dataset records could not be persisted.",
        ) from exc
    return ingestion
