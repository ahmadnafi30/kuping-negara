ARG MODEL_IMAGE=kuping-negara-serving:lk10
FROM ${MODEL_IMAGE}
WORKDIR /opt/lk11
COPY requirements-monitoring.txt .
RUN python -m pip install --no-cache-dir -r requirements-monitoring.txt
COPY monitoring.py app.py ./
COPY .artifacts/production.json .artifacts/baseline.json /opt/lk11/config/
ENV MODEL_PATH=/opt/ml/model PYTHONUNBUFFERED=1 MLFLOW_DISABLE_TELEMETRY=true
ENTRYPOINT ["python", "-m", "uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8080", "--workers", "1"]
