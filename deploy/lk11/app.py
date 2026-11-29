"""Instrument the pinned native MLflow FastAPI server without changing predictions."""

import json
import os
import time
from pathlib import Path

import mlflow.pyfunc
from fastapi.responses import Response
from mlflow.pyfunc import scoring_server
from monitoring import ModelMetrics, ObservedModel
from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, generate_latest


def create_app(model=None, baseline=None, production=None):
    """Build one serving app with an isolated registry for each replica."""
    config = Path(os.getenv("LK11_CONFIG", "/opt/lk11/config"))
    if baseline is None:
        baseline = json.loads((config / "baseline.json").read_text())
    if production is None:
        production = json.loads((config / "production.json").read_text())
    if model is None:
        model = mlflow.pyfunc.load_model(os.getenv("MODEL_PATH", "/opt/ml/model"))
    registry = CollectorRegistry()
    metrics = ModelMetrics(registry, baseline, production)
    app = scoring_server.init(ObservedModel(model, metrics))
    app.state.metrics = metrics

    @app.middleware("http")
    async def measure_request(request, call_next):
        if request.url.path != "/invocations":
            return await call_next(request)
        started = time.perf_counter()
        status = "500"
        try:
            response = await call_next(request)
            status = str(response.status_code)
            return response
        finally:
            metrics.requests.labels(status).inc()
            metrics.http_duration.observe(time.perf_counter() - started)

    @app.get("/metrics")
    def scrape():
        metrics.refresh_resources()
        return Response(
            generate_latest(registry), headers={"Content-Type": CONTENT_TYPE_LATEST}
        )

    return app


if os.getenv("LK11_NO_AUTOLOAD") != "1":
    app = create_app()
