"""Prepare, exercise, and verify the real LK-11 monitoring stack."""

from __future__ import annotations

import argparse
import base64
import concurrent.futures
import importlib.util
import json
import math
import os
import secrets
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ARTIFACTS = ROOT / ".artifacts"
EVIDENCE = ROOT / ".evidence"
PROGRAMS = ["mbg", "ckg", "kopdes", "sekolah_rakyat"]
REFERENCE_TEXTS = [
    "program ini sangat membantu warga",
    "pelayanan buruk dan mengecewakan",
    "pendaftaran program dibuka hari ini",
    "bantuan pemerintah bermanfaat dan bagus",
    "saya kecewa pelayanan lambat sekali",
    "pemerintah mengumumkan jadwal program",
    "saya mendukung program yang baik ini",
    "bantuan tidak tepat sasaran mengecewakan",
    "informasi program tersedia di website",
    "pelayanan bagus cepat dan memuaskan",
    "pelaksanaan buruk banyak masalah",
    "rapat pembahasan program berlangsung hari ini",
]


def write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )


def run(*command: str) -> str:
    result = subprocess.run(
        command, cwd=ROOT, capture_output=True, text=True, encoding="utf-8"
    )
    if result.returncode:
        raise RuntimeError(
            f"Command failed: {command[0]}\n{result.stdout}\n{result.stderr}"
        )
    return result.stdout.strip()


def compose(*args: str) -> str:
    return run("docker", "compose", "-f", str(ROOT / "docker-compose.yaml"), *args)


def request(
    url: str, payload: dict | None = None, headers: dict | None = None
) -> tuple[dict, object]:
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(
        url, data=data, headers={"Content-Type": "application/json", **(headers or {})}
    )
    with urllib.request.urlopen(req, timeout=30) as response:
        return dict(response.headers), json.load(response)


def query(expression: str, prometheus: str = "http://127.0.0.1:9090") -> list:
    _, value = request(
        prometheus + "/api/v1/query?" + urllib.parse.urlencode({"query": expression})
    )
    if value["status"] != "success":
        raise RuntimeError("Prometheus query failed")
    return value["data"]["result"]


def lk10_manager():
    spec = importlib.util.spec_from_file_location(
        "lk10", ROOT.parent / "lk10/manage.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def prepare() -> None:
    """Validate provenance and derive a labeled-as-synthetic monitoring reference."""
    import mlflow.pyfunc
    import pandas as pd

    lk10 = lk10_manager()
    lk10.validate_export()
    production = json.loads(lk10.PRODUCTION.read_text())
    model = mlflow.pyfunc.load_model(str(lk10.MODEL))
    frame = pd.DataFrame(
        {"model_text": REFERENCE_TEXTS, "target_program": PROGRAMS * 3}
    )
    labels = model.predict(frame).tolist()
    raw = model._model_impl.get_raw_model()
    scores = raw.predict_proba(frame)
    baseline = {
        "source": "synthetic_reference_not_representative_holdout",
        "created_at": datetime.now(UTC).isoformat(),
        "artifact_sha256": production["artifact_sha256"],
        "rows": len(frame),
        "classes": ["negative", "neutral", "positive"],
        "label_distribution": [
            labels.count(label) / len(labels)
            for label in ("negative", "neutral", "positive")
        ],
        "mean_confidence": float(scores.max(axis=1).mean()),
        "texts": REFERENCE_TEXTS,
        "predictions": labels,
        "accuracy_available": False,
    }
    write_json(ARTIFACTS / "production.json", production)
    write_json(ARTIFACTS / "baseline.json", baseline)
    env = ROOT / ".env"
    if not env.exists():
        env.write_text(
            "GRAFANA_ADMIN_USER=admin\nGRAFANA_ADMIN_PASSWORD="
            + secrets.token_urlsafe(24)
            + "\n",
            encoding="utf-8",
        )
        if os.name != "nt":
            env.chmod(0o600)
    print(
        "PASS: model checksum verified; synthetic reference prepared; Grafana credentials in .env"
    )


def up() -> None:
    lk10 = lk10_manager()
    lk10.validate_export()
    lk10.validate_image()
    base = json.loads(lk10.IMAGE_RECEIPT.read_text())
    baseline = json.loads((ARTIFACTS / "baseline.json").read_text())
    production = json.loads((ARTIFACTS / "production.json").read_text())
    if baseline["artifact_sha256"] != production["artifact_sha256"] or production[
        "artifact_sha256"
    ] != lk10.artifact_digest(lk10.MODEL):
        raise RuntimeError("Baseline/model identity mismatch; run prepare again")
    # BuildKit needs a local tag rather than a bare sha256 image ID in FROM.
    base_tag = "kuping-negara-lk11-base:" + base["image_id"].split(":")[-1][:16]
    run("docker", "tag", base["image_id"], base_tag)
    print(compose("build", "--build-arg", f"MODEL_IMAGE={base_tag}", "api-service"))
    print(
        compose(
            "up", "-d", "--wait", "--wait-timeout", "300", "--scale", "api-service=3"
        )
    )
    write_json(
        ARTIFACTS / "image.json",
        {
            "image_id": run(
                "docker",
                "image",
                "inspect",
                "kuping-negara-serving:lk11",
                "--format",
                "{{.Id}}",
            ),
            "base_image_id": base["image_id"],
            "artifact_sha256": production["artifact_sha256"],
            "built_at": datetime.now(UTC).isoformat(),
        },
    )


def load(url: str, duration: int, concurrency: int, phase: str, rps: float) -> dict:
    """Send bounded concurrent traffic. RPS is a target upper bound, not guaranteed."""
    if duration < 1 or concurrency < 1 or rps <= 0:
        raise ValueError("Duration, concurrency, and RPS must be positive")
    baseline = json.loads((ARTIFACTS / "baseline.json").read_text())
    stop = time.monotonic() + duration
    started_at = datetime.now(UTC).isoformat()

    def worker(index):
        results = []
        sequence = index
        while time.monotonic() < stop:
            began = time.perf_counter()
            text_index = sequence % len(REFERENCE_TEXTS)
            text = (
                REFERENCE_TEXTS[text_index]
                if phase == "baseline"
                else "zxqv blorpt qwxzz vvvxxx 999999"
            )
            program = PROGRAMS[text_index % 4]
            payload = {
                "dataframe_split": {
                    "columns": ["model_text", "target_program"],
                    "data": [[text, program]],
                }
            }
            item = {"ok": False}
            try:
                headers, result = request(url.rstrip("/") + "/invocations", payload)
                predictions = result.get("predictions", [])
                if len(predictions) != 1 or predictions[0] not in {
                    "negative",
                    "neutral",
                    "positive",
                }:
                    raise ValueError("Prediction contract failed")
                if (
                    phase == "baseline"
                    and predictions[0] != baseline["predictions"][text_index]
                ):
                    raise ValueError("Prediction differs from pinned model")
                item = {
                    "ok": True,
                    "backend": next(
                        (
                            v
                            for k, v in headers.items()
                            if k.lower() == "x-model-replica"
                        ),
                        "missing",
                    ),
                    "prediction": predictions[0],
                }
            except (urllib.error.URLError, ValueError, TimeoutError, OSError) as error:
                item["error"] = type(error).__name__
            item["seconds"] = time.perf_counter() - began
            results.append(item)
            sequence += 1
            time.sleep(max(0, concurrency / rps - item["seconds"]))
        return results

    with concurrent.futures.ThreadPoolExecutor(max_workers=concurrency) as pool:
        rows = [row for group in pool.map(worker, range(concurrency)) for row in group]
    timings = sorted(row["seconds"] for row in rows)
    passed = [row for row in rows if row["ok"]]
    result = {
        "started_at": started_at,
        "finished_at": datetime.now(UTC).isoformat(),
        "phase": phase,
        "synthetic_traffic": True,
        "duration_seconds": duration,
        "concurrency": concurrency,
        "target_rps": rps,
        "requests": len(rows),
        "successes": len(passed),
        "failures": len(rows) - len(passed),
        "observed_rps": len(rows) / duration,
        "client_p95_seconds": timings[
            min(len(timings) - 1, math.ceil(len(timings) * 0.95) - 1)
        ],
        "backends": dict(Counter(row["backend"] for row in passed)),
        "predictions": dict(Counter(row["prediction"] for row in passed)),
    }
    write_json(EVIDENCE / f"load-{phase}.json", result)
    print(json.dumps(result, indent=2))
    if (
        len(passed) != len(rows)
        or len(result["backends"]) != 3
        or "missing" in result["backends"]
    ):
        raise RuntimeError(
            "Load verification failed: errors or not all three backends reached"
        )
    return result


def verify(prometheus: str) -> dict:
    """Require actual healthy replicas, matching images, and independent UP targets."""
    containers = compose("ps", "-q", "api-service").splitlines()
    if len(containers) != 3:
        raise RuntimeError(f"Expected three replicas, found {len(containers)}")
    expected = json.loads((ARTIFACTS / "image.json").read_text())["image_id"]
    inspection = json.loads(run("docker", "inspect", *containers))
    for container in inspection:
        if (
            container["Image"] != expected
            or container["State"].get("Health", {}).get("Status") != "healthy"
        ):
            raise RuntimeError("A replica is unhealthy or has the wrong image")
    _, targets = request(prometheus + "/api/v1/targets")
    models = [
        target
        for target in targets["data"]["activeTargets"]
        if target["labels"]["job"] == "model"
    ]
    if len(models) != 3 or any(target["health"] != "up" for target in models):
        raise RuntimeError("Prometheus must scrape three UP model targets")
    checks = {}
    for expression in (
        'kn_resource_memory_bytes{scope="container"}',
        'kn_resource_cpu_seconds_total{scope="container"}',
        "kn_predictions_total",
        "kn_prediction_confidence_count",
        "kn_inference_http_duration_seconds_count",
    ):
        checks[expression] = query(expression, prometheus)
        instances = {row["metric"]["instance"] for row in checks[expression]}
        if len(instances) != 3:
            raise RuntimeError(f"Missing metrics on one or more replicas: {expression}")
    failed = query("sum(kn_monitoring_failures_total)", prometheus)
    if not failed or float(failed[0]["value"][1]) != 0:
        raise RuntimeError("Monitoring adapter reported failures")
    result = {
        "checked_at": datetime.now(UTC).isoformat(),
        "status": "PASS",
        "replicas": [
            {
                "name": c["Name"],
                "image_id": c["Image"],
                "health": c["State"]["Health"]["Status"],
            }
            for c in inspection
        ],
        "targets": models,
        "queries": checks,
        "alerts": request(prometheus + "/api/v1/alerts")[1],
        "production": json.loads((ARTIFACTS / "production.json").read_text()),
    }
    result["summary"] = {
        name: query(expression, prometheus)
        for name, expression in {
            "rps_per_replica": "sum by (instance) (rate(kn_inference_requests_total[1m]))",
            "http_p95_seconds": "histogram_quantile(0.95, sum by (le) (rate(kn_inference_http_duration_seconds_bucket[1m])))",
            "mean_confidence": "sum(rate(kn_prediction_confidence_sum[1m])) / sum(rate(kn_prediction_confidence_count[1m]))",
            "prediction_jsd": "kn_prediction_js_divergence",
            "cpu_percent_per_replica": '100 * rate(kn_resource_cpu_seconds_total{scope="container"}[1m])',
            "ram_bytes_per_replica": 'kn_resource_memory_bytes{scope="container"}',
        }.items()
    }
    env = dict(
        line.split("=", 1)
        for line in (ROOT / ".env").read_text().splitlines()
        if "=" in line
    )
    user = os.getenv("GRAFANA_ADMIN_USER", env.get("GRAFANA_ADMIN_USER", "admin"))
    password = os.getenv("GRAFANA_ADMIN_PASSWORD", env["GRAFANA_ADMIN_PASSWORD"])
    authorization = base64.b64encode(f"{user}:{password}".encode()).decode()
    grafana = "http://127.0.0.1:" + os.getenv(
        "GRAFANA_PORT", env.get("GRAFANA_PORT", "3000")
    )
    _, dashboard = request(
        grafana + "/api/dashboards/uid/kuping-negara-lk11",
        headers={"Authorization": "Basic " + authorization},
    )
    if len(dashboard["dashboard"]["panels"]) != 15:
        raise RuntimeError("Provisioned Grafana dashboard has missing panels")
    result["grafana"] = {
        "health": request(grafana + "/api/health")[1],
        "dashboard_uid": dashboard["dashboard"]["uid"],
        "panels": len(dashboard["dashboard"]["panels"]),
    }
    write_json(EVIDENCE / "verification.json", result)
    print(
        "PASS: three healthy identical replicas, three UP scrape targets, container CPU/RAM, prediction metrics, zero monitoring failures"
    )
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("prepare")
    sub.add_parser("up")
    check = sub.add_parser("verify")
    check.add_argument("--prometheus", default="http://127.0.0.1:9090")
    traffic = sub.add_parser("load")
    traffic.add_argument("--url", default="http://127.0.0.1:8003")
    traffic.add_argument("--duration", type=int, default=180)
    traffic.add_argument("--concurrency", type=int, default=6)
    traffic.add_argument("--rps", type=float, default=12)
    traffic.add_argument("--phase", choices=["baseline", "shifted"], default="baseline")
    args = parser.parse_args()
    if args.command == "prepare":
        prepare()
    elif args.command == "up":
        up()
    elif args.command == "verify":
        verify(args.prometheus)
    else:
        load(args.url, args.duration, args.concurrency, args.phase, args.rps)


if __name__ == "__main__":
    main()
