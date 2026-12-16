import json
from pathlib import Path

from fastapi.testclient import TestClient

from lantern.config import get_settings


def create_project_and_dataset(client: TestClient) -> tuple[str, str]:
    project = client.post("/api/v1/projects", json={"name": "evaluation-project"})
    assert project.status_code == 201
    dataset = client.post(
        "/api/v1/datasets",
        json={
            "project_id": project.json()["id"],
            "name": "support-records",
            "version": "2026-01",
        },
    )
    assert dataset.status_code == 201
    return project.json()["id"], dataset.json()["id"]


def test_ingestion_run_history_results_and_per_scorer_summary(client: TestClient) -> None:
    project_id, dataset_id = create_project_and_dataset(client)
    content = json.dumps(
        {
            "records": [
                {
                    "external_id": "case-1",
                    "input": "What is the capital of France?",
                    "output": "Paris is the capital of France.",
                    "expected_output": "Paris is the capital of France.",
                    "expected_format": "non_empty",
                    "latency_ms": 31.0,
                    "previous_responses": ["Paris is the capital of France."],
                },
                {
                    "external_id": "case-2",
                    "input": "What is the tallest mountain?",
                    "output": "Mount Everest.",
                },
            ]
        }
    ).encode()
    imported = client.post(
        f"/api/v1/datasets/{dataset_id}/ingest?format=json",
        content=content,
        headers={"content-type": "application/json"},
    )
    assert imported.status_code == 201
    assert imported.json()["record_count"] == 2
    assert len(imported.json()["content_sha256"]) == 64
    artifact = Path(get_settings().artifacts_dir) / imported.json()["artifact_path"]
    assert artifact.read_bytes() == content

    listed_cases = client.get(f"/api/v1/test-cases?project_id={project_id}")
    assert listed_cases.status_code == 200
    assert listed_cases.json()["total"] == 2

    run = client.post(
        "/api/v1/evaluation-runs",
        json={
            "dataset_id": dataset_id,
            "scorer_names": [
                "relevance",
                "completeness",
                "semantic_similarity",
                "format_compliance",
                "response_consistency",
                "latency",
            ],
        },
    )
    assert run.status_code == 201
    run_data = run.json()
    assert run_data["status"] == "completed"
    assert run_data["model_id"] is None
    assert run_data["configuration"]["runner_version"] == "1.0.0"

    history = client.get("/api/v1/evaluation-runs")
    assert history.status_code == 200
    assert history.json()["items"][0]["id"] == run_data["id"]

    results = client.get(f"/api/v1/evaluation-runs/{run_data['id']}/results")
    assert results.status_code == 200
    assert results.json()["total"] == 2
    first_scorers = results.json()["items"][0]["metrics"]["scorers"]
    assert {result["scorer_name"] for result in first_scorers} == {
        "relevance",
        "completeness",
        "semantic_similarity",
        "format_compliance",
        "response_consistency",
        "latency",
    }

    summary = client.get(f"/api/v1/evaluation-runs/{run_data['id']}/summary")
    assert summary.status_code == 200
    summary_data = summary.json()
    assert summary_data["result_count"] == 2
    by_name = {item["scorer_name"]: item for item in summary_data["scorers"]}
    assert by_name["relevance"]["scored_count"] == 2
    assert by_name["completeness"]["scored_count"] == 1
    assert by_name["completeness"]["skipped_count"] == 1
    assert by_name["latency"]["mean"] == 31.0
    assert "reliability" not in summary_data

    repeated_run = client.post(
        "/api/v1/evaluation-runs",
        json={
            "dataset_id": dataset_id,
            "scorer_names": [
                "relevance",
                "completeness",
                "semantic_similarity",
                "format_compliance",
                "response_consistency",
                "latency",
            ],
        },
    )
    assert repeated_run.status_code == 201
    repeated_results = client.get(f"/api/v1/evaluation-runs/{repeated_run.json()['id']}/results")
    original_by_case = {item["test_case_id"]: item["metrics"] for item in results.json()["items"]}
    repeated_by_case = {
        item["test_case_id"]: item["metrics"] for item in repeated_results.json()["items"]
    }
    assert original_by_case == repeated_by_case


def test_jsonl_import_is_atomic_and_reimport_is_detected(client: TestClient) -> None:
    project_id, dataset_id = create_project_and_dataset(client)
    valid = b'{"external_id":"1","input":"Q1","output":"A1"}\n'
    invalid = valid + b'{"external_id":"2","input":"Q2"}\n'
    rejected = client.post(
        f"/api/v1/datasets/{dataset_id}/ingest?format=jsonl",
        content=invalid,
        headers={"content-type": "application/x-ndjson"},
    )
    assert rejected.status_code == 422
    assert rejected.json()["error"]["code"] == "invalid_dataset_record"
    assert client.get(f"/api/v1/test-cases?project_id={project_id}").json()["total"] == 0

    accepted = client.post(
        f"/api/v1/datasets/{dataset_id}/ingest?format=jsonl",
        content=valid,
        headers={"content-type": "application/x-ndjson"},
    )
    assert accepted.status_code == 201
    repeated = client.post(
        f"/api/v1/datasets/{dataset_id}/ingest?format=jsonl",
        content=valid,
        headers={"content-type": "application/x-ndjson"},
    )
    assert repeated.status_code == 409
    assert repeated.json()["error"]["code"] == "dataset_import_exists"


def test_scorer_catalog_and_invalid_run_requests(client: TestClient) -> None:
    catalog = client.get("/api/v1/scorers")
    assert catalog.status_code == 200
    assert {scorer["name"] for scorer in catalog.json()} == {
        "relevance",
        "completeness",
        "response_consistency",
        "format_compliance",
        "semantic_similarity",
        "latency",
    }
    assert catalog.json()[0]["input_schema"]
    assert catalog.json()[0]["output_schema"]

    _, dataset_id = create_project_and_dataset(client)
    imported = client.post(
        f"/api/v1/datasets/{dataset_id}/ingest?format=json",
        content=b'[{"input":"Q","output":"A"}]',
        headers={"content-type": "application/json"},
    )
    assert imported.status_code == 201
    unknown = client.post(
        "/api/v1/evaluation-runs",
        json={"dataset_id": dataset_id, "scorer_names": ["not-registered"]},
    )
    assert unknown.status_code == 422
    assert unknown.json()["error"]["code"] == "unknown_scorers"
