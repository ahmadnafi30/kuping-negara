"""Verify real MLflow HTTP handling, metric semantics, and failure isolation."""

import os
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from mlflow.models import Model, infer_signature

os.environ["LK11_NO_AUTOLOAD"] = "1"
sys.path.insert(0, str(Path(__file__).parents[1]))
from app import create_app
from monitoring import js_divergence


@pytest.fixture
def client():
    frame = pd.DataFrame({"model_text": ["contoh"], "target_program": ["mbg"]})
    raw = SimpleNamespace(
        classes_=np.array(["negative", "neutral", "positive"]),
        predict_proba=lambda data: np.tile([0.1, 0.2, 0.7], (len(data), 1)),
    )
    model = SimpleNamespace(
        metadata=Model(signature=infer_signature(frame, np.array(["positive"]))),
        _model_impl=SimpleNamespace(get_raw_model=lambda: raw),
        predict=lambda data, params=None: np.array(["positive"] * len(data)),
    )
    baseline = {"mean_confidence": 0.7, "label_distribution": [0, 0, 1]}
    production = {
        "model_name": "test",
        "version": "1",
        "artifact_sha256": "test",
        "simulation_only": True,
        "deployment_approved": False,
    }
    return TestClient(create_app(model, baseline, production))


def invoke(client, program="mbg"):
    return client.post(
        "/invocations",
        json={
            "dataframe_split": {
                "columns": ["model_text", "target_program"],
                "data": [["a", program], ["b", program], ["c", program]],
            }
        },
    )


def test_mlflow_contract_and_request_vs_row_counts(client):
    assert invoke(client).json() == {"predictions": ["positive"] * 3}
    text = client.get("/metrics").text
    assert 'kn_inference_requests_total{status="200"} 1.0' in text
    assert 'kn_predictions_total{program="mbg",sentiment="positive"} 3.0' in text
    assert 'kn_prediction_confidence_count{program="mbg"} 3.0' in text
    assert "kn_prediction_js_divergence 0.0" in text


def test_scrapes_and_health_are_excluded_from_inference_requests(client):
    client.get("/ping")
    client.get("/health")
    client.get("/metrics")
    assert "kn_inference_requests_total{status=" not in client.get("/metrics").text


def test_invalid_requests_count_as_errors_without_predictions(client):
    response = client.post("/invocations", json={"invalid": []})
    assert response.status_code == 400
    text = client.get("/metrics").text
    assert 'kn_inference_requests_total{status="400"} 1.0' in text
    assert "kn_predictions_total{program=" not in text


def test_monitoring_failure_does_not_break_predictions(client):
    def fail(*args):
        raise ValueError("bad probability output")

    client.app.state.metrics.observe_predictions = fail
    assert invoke(client).status_code == 200
    assert "kn_monitoring_failures_total 1.0" in client.get("/metrics").text


def test_unknown_program_does_not_create_unbounded_labels(client):
    invoke(client, "unbounded-user-value")
    text = client.get("/metrics").text
    assert 'program="other"' in text
    assert "unbounded-user-value" not in text


def test_jsd_is_bounded_and_uses_base_two():
    assert js_divergence([1, 0, 0], [0, 1, 0]) == 1
    assert js_divergence([0.2, 0.3, 0.5], [0.2, 0.3, 0.5]) == 0
