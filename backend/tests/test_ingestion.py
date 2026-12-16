import json

import pytest

from lantern.errors import ServiceError
from lantern.evaluation.ingestion import parse_records


def test_parse_json_array_and_jsonl_records() -> None:
    record = {
        "input": "Question?",
        "output": "Answer.",
        "expected_output": "Answer.",
    }
    json_records, json_hash = parse_records(
        json.dumps([record]).encode(),
        "json",
        max_bytes=1024,
        max_records=10,
    )
    jsonl_records, jsonl_hash = parse_records(
        (json.dumps(record) + "\n").encode(),
        "jsonl",
        max_bytes=1024,
        max_records=10,
    )
    assert json_records[0].input_text == "Question?"
    assert jsonl_records[0].observed_output == "Answer."
    assert len(json_hash) == 64
    assert len(jsonl_hash) == 64


@pytest.mark.parametrize(
    ("content", "input_format", "code"),
    [
        (b"{broken", "json", "invalid_dataset_json"),
        (b'{"input":"Q"}', "jsonl", "invalid_dataset_record"),
        (b'{"input":"Q","output":"A"}\n{bad}', "jsonl", "invalid_dataset_jsonl"),
        (b"[]", "json", "empty_dataset"),
    ],
)
def test_invalid_dataset_content_is_rejected_atomically(
    content: bytes, input_format: str, code: str
) -> None:
    with pytest.raises(ServiceError) as error:
        parse_records(content, input_format, max_bytes=1024, max_records=10)
    assert error.value.code == code


def test_dataset_size_and_count_limits_are_enforced() -> None:
    with pytest.raises(ServiceError) as size_error:
        parse_records(b"[]", "json", max_bytes=1, max_records=10)
    assert size_error.value.status_code == 413

    content = json.dumps(
        [{"input": "Q1", "output": "A1"}, {"input": "Q2", "output": "A2"}]
    ).encode()
    with pytest.raises(ServiceError) as count_error:
        parse_records(content, "json", max_bytes=1024, max_records=1)
    assert count_error.value.code == "too_many_dataset_records"


def test_dataset_rejects_repeated_external_ids() -> None:
    content = json.dumps(
        [
            {"external_id": "same", "input": "Q1", "output": "A1"},
            {"external_id": "same", "input": "Q2", "output": "A2"},
        ]
    ).encode()
    with pytest.raises(ServiceError) as error:
        parse_records(content, "json", max_bytes=1024, max_records=10)
    assert error.value.code == "duplicate_dataset_record_id"
