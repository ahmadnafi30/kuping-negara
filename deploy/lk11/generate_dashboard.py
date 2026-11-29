"""Generate the version-controlled, provisioned Grafana dashboard."""

import json
from pathlib import Path

PANELS = []


def panel(
    title, expression, x, y, w=12, h=8, unit="short", legend="", kind="timeseries"
):
    item = {
        "id": len(PANELS) + 1,
        "title": title,
        "type": kind,
        "gridPos": {"x": x, "y": y, "w": w, "h": h},
        "datasource": {"type": "prometheus", "uid": "prometheus"},
        "targets": [{"expr": expression, "refId": "A", "legendFormat": legend}],
        "fieldConfig": {
            "defaults": {
                "unit": unit,
                "color": {"mode": "palette-classic"},
                "custom": {"lineWidth": 2, "fillOpacity": 12},
            },
            "overrides": [],
        },
        "options": {
            "legend": {"displayMode": "list", "placement": "bottom"},
            "tooltip": {"mode": "multi"},
        },
    }
    if kind == "stat":
        item["options"] = {
            "reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False},
            "colorMode": "value",
            "graphMode": "area",
            "textMode": "auto",
        }
    PANELS.append(item)
    return item


def main():
    panel(
        "Healthy model replicas / target 3",
        'sum(up{job="model"})',
        0,
        0,
        6,
        4,
        kind="stat",
    )
    panel(
        "Inference requests / second",
        "sum(rate(kn_inference_requests_total[1m]))",
        6,
        0,
        6,
        4,
        unit="reqps",
        kind="stat",
    )
    panel(
        "Server latency p95",
        "histogram_quantile(0.95, sum by (le) (rate(kn_inference_http_duration_seconds_bucket[1m])))",
        12,
        0,
        6,
        4,
        unit="s",
        kind="stat",
    )
    panel(
        "HTTP errors (4xx + 5xx)",
        '100 * (sum(rate(kn_inference_requests_total{status=~"[45].."}[1m])) or vector(0)) / clamp_min(sum(rate(kn_inference_requests_total[1m])), 0.001)',
        18,
        0,
        6,
        4,
        unit="percent",
        kind="stat",
    )
    panel(
        "Traffic distribution per replica",
        "sum by (instance) (rate(kn_inference_requests_total[1m]))",
        0,
        4,
        unit="reqps",
        legend="{{instance}}",
    )
    latency = panel(
        "Inference HTTP vs model predict p95",
        "histogram_quantile(0.95, sum by (le) (rate(kn_inference_http_duration_seconds_bucket[1m])))",
        12,
        4,
        unit="s",
        legend="HTTP including probability monitoring",
    )
    latency["targets"].append(
        {
            "expr": "histogram_quantile(0.95, sum by (le) (rate(kn_model_predict_duration_seconds_bucket[1m])))",
            "refId": "B",
            "legendFormat": "MLflow predict only",
        }
    )
    panel(
        "CPU per replica (100% = one core)",
        "100 * rate(kn_resource_cpu_seconds_total[1m])",
        0,
        12,
        unit="percent",
        legend="{{instance}} / {{scope}}",
    )
    panel(
        "RAM per replica",
        "kn_resource_memory_bytes",
        12,
        12,
        unit="bytes",
        legend="{{instance}} / {{scope}}",
    )
    confidence = panel(
        "Mean confidence / synthetic reference",
        "sum(rate(kn_prediction_confidence_sum[1m])) / clamp_min(sum(rate(kn_prediction_confidence_count[1m])), 0.001)",
        0,
        20,
        unit="percentunit",
        legend="current confidence (not accuracy)",
    )
    confidence["targets"].append(
        {
            "expr": "avg(kn_reference_confidence)",
            "refId": "B",
            "legendFormat": "synthetic reference",
        }
    )
    panel(
        "Predicted sentiment distribution",
        "100 * sum by (sentiment) (rate(kn_predictions_total[1m])) / scalar(clamp_min(sum(rate(kn_predictions_total[1m])), 0.001))",
        12,
        20,
        unit="percent",
        legend="{{sentiment}}",
    )
    drift = panel(
        "Prediction JSD vs synthetic reference (0-1)",
        "kn_prediction_js_divergence",
        0,
        28,
        legend="{{instance}}",
    )
    drift["description"] = (
        "Rolling last 1000 rows per replica. JSD is a screening signal, not proof of data drift or model decay. Alert only after 100 rows and one minute above 0.1."
    )
    panel(
        "Mean probability per sentiment",
        "sum by (sentiment) (rate(kn_class_probability_sum[1m])) / clamp_min(sum by (sentiment) (rate(kn_class_probability_count[1m])), 0.001)",
        12,
        28,
        unit="percentunit",
        legend="{{sentiment}}",
    )
    panel(
        "Input rows per second (batch aware)",
        "sum by (instance) (rate(kn_predictions_total[1m]))",
        0,
        36,
        legend="{{instance}}",
        unit="ops",
    )
    panel(
        "Alerts pending / firing",
        'ALERTS{alertstate=~"pending|firing"}',
        12,
        36,
        legend="{{alertname}} / {{alertstate}}",
    )
    PANELS.append(
        {
            "id": len(PANELS) + 1,
            "type": "text",
            "title": "Interpretation and model status",
            "gridPos": {"x": 0, "y": 44, "w": 24, "h": 4},
            "options": {
                "mode": "markdown",
                "content": "**LK-11 | Kuping Negara** - model Production for coursework simulation, deployment_approved=false. Synthetic baseline and synthetic shifted traffic. Confidence is not accuracy. Confirm decay using newly labeled, representative samples and Macro-F1/recall against an approved baseline. Provisional alert thresholds are demo settings, not LK-01 SLOs. CPU/RAM legends identify container or process scope.",
            },
        }
    )
    dashboard = {
        "uid": "kuping-negara-lk11",
        "title": "Kuping Negara | LK-11 Observability",
        "tags": ["lk11", "mlflow", "simulation"],
        "schemaVersion": 40,
        "version": 1,
        "timezone": "Asia/Jakarta",
        "refresh": "5s",
        "time": {"from": "now-10m", "to": "now"},
        "editable": False,
        "panels": PANELS,
        "annotations": {"list": []},
    }
    destination = Path(__file__).parent / "grafana/dashboards/kuping-negara.json"
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(dashboard, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
