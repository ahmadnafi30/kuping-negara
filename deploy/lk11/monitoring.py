"""Metrics around an unchanged MLflow prediction contract, one worker per replica."""

from __future__ import annotations

import math
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any

import numpy as np
import psutil
from prometheus_client import Counter, Gauge, Histogram, Info

LABELS = ("negative", "neutral", "positive")
PROGRAMS = {"mbg", "ckg", "kopdes", "sekolah_rakyat"}


def js_divergence(observed: list[float], reference: list[float]) -> float:
    """Return Jensen-Shannon divergence in bits, bounded by zero and one."""
    midpoint = [(a + b) / 2 for a, b in zip(observed, reference, strict=True)]
    return sum(
        value * math.log2(value / middle) / 2
        for values in (observed, reference)
        for value, middle in zip(values, midpoint, strict=True)
        if value > 0
    )


class ModelMetrics:
    """Expose bounded labels, prediction windows, and resource measurements."""

    def __init__(self, registry: Any, baseline: dict, production: dict) -> None:
        self.requests = Counter(
            "kn_inference_requests_total",
            "Inference HTTP requests, not input rows",
            ["status"],
            registry=registry,
        )
        self.http_duration = Histogram(
            "kn_inference_http_duration_seconds",
            "Full server inference request time",
            buckets=(0.001, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10),
            registry=registry,
        )
        self.model_duration = Histogram(
            "kn_model_predict_duration_seconds",
            "MLflow predict time excluding monitoring",
            buckets=(0.001, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2, 5),
            registry=registry,
        )
        self.predictions = Counter(
            "kn_predictions_total",
            "Predicted input rows",
            ["sentiment", "program"],
            registry=registry,
        )
        self.confidence = Histogram(
            "kn_prediction_confidence",
            "Maximum class probability; not accuracy",
            ["program"],
            buckets=(0.34, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 0.95, 1),
            registry=registry,
        )
        self.probability = Histogram(
            "kn_class_probability",
            "Predicted probability for each sentiment",
            ["sentiment"],
            buckets=(0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1),
            registry=registry,
        )
        self.failures = Counter(
            "kn_monitoring_failures_total",
            "Monitoring failures; predictions still returned",
            registry=registry,
        )
        self.window_rows = Gauge(
            "kn_prediction_window_rows", "Rows in rolling window", registry=registry
        )
        self.drift = Gauge(
            "kn_prediction_js_divergence",
            "Label JSD versus synthetic reference in bits",
            registry=registry,
        )
        self.reference_confidence = Gauge(
            "kn_reference_confidence",
            "Mean confidence on synthetic reference",
            registry=registry,
        )
        self.reference_confidence.set(baseline["mean_confidence"])
        self.cpu = Gauge(
            "kn_resource_cpu_seconds_total",
            "Cumulative CPU time",
            ["scope"],
            registry=registry,
        )
        self.ram = Gauge(
            "kn_resource_memory_bytes",
            "Current RAM usage",
            ["scope"],
            registry=registry,
        )
        self.info = Info(
            "kn_model", "Pinned model identity and evaluation status", registry=registry
        )
        self.info.info(
            {
                key: str(production[key])
                for key in (
                    "model_name",
                    "version",
                    "artifact_sha256",
                    "simulation_only",
                    "deployment_approved",
                )
            }
        )
        self.baseline = baseline
        self.window: deque[str] = deque(maxlen=1000)
        self.lock = threading.Lock()

    def observe_predictions(
        self, frame: Any, labels: Any, probabilities: Any, classes: Any
    ) -> None:
        """Record rows only after prediction succeeds; never store user text."""
        probabilities = np.asarray(probabilities, dtype=float)
        if (
            probabilities.shape != (len(labels), len(LABELS))
            or set(classes) != set(LABELS)
            or not np.isfinite(probabilities).all()
            or (probabilities < 0).any()
            or (probabilities > 1).any()
            or not np.allclose(probabilities.sum(axis=1), 1)
        ):
            raise ValueError("Invalid probability contract")
        programs = frame["target_program"].tolist()
        if any(str(label) not in LABELS for label in labels):
            raise ValueError("Unknown prediction label")
        for label, program, scores in zip(labels, programs, probabilities, strict=True):
            program = str(program) if str(program) in PROGRAMS else "other"
            self.predictions.labels(str(label), program).inc()
            self.confidence.labels(program).observe(float(max(scores)))
            for sentiment, score in zip(classes, scores, strict=True):
                self.probability.labels(str(sentiment)).observe(float(score))
        with self.lock:
            self.window.extend(str(label) for label in labels)
            distribution = [
                self.window.count(label) / len(self.window) for label in LABELS
            ]
            self.window_rows.set(len(self.window))
            self.drift.set(
                js_divergence(distribution, self.baseline["label_distribution"])
            )

    def refresh_resources(self) -> None:
        """Use cgroup v2 container metrics, with explicit process-only fallback."""
        try:
            stats = dict(
                line.split()
                for line in Path("/sys/fs/cgroup/cpu.stat").read_text().splitlines()
            )
            cpu = int(stats["usage_usec"]) / 1_000_000
            memory = int(Path("/sys/fs/cgroup/memory.current").read_text())
            scope = "container"
        except (OSError, KeyError, ValueError):
            process = psutil.Process()
            times = process.cpu_times()
            cpu, memory = times.user + times.system, process.memory_info().rss
            scope = "process"
        self.cpu.labels(scope).set(cpu)
        self.ram.labels(scope).set(memory)


class ObservedModel:
    """Delegate predictions to MLflow and collect probabilities from the same model."""

    def __init__(self, model: Any, metrics: ModelMetrics) -> None:
        self.model, self.metrics = model, metrics
        self.metadata = model.metadata
        # This adapter is tested against the pinned MLflow 3.17.1 sklearn flavor.
        self.raw = model._model_impl.get_raw_model()
        if not callable(getattr(self.raw, "predict_proba", None)):
            raise ValueError(
                "LK-11 requires predict_proba on the exported sklearn model"
            )

    def predict(self, data: Any, params: dict | None = None) -> Any:
        started = time.perf_counter()
        result = self.model.predict(data, params=params)
        self.metrics.model_duration.observe(time.perf_counter() - started)
        try:
            self.metrics.observe_predictions(
                data, result, self.raw.predict_proba(data), self.raw.classes_
            )
        except Exception:
            self.metrics.failures.inc()
        return result
