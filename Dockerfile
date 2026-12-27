FROM python:3.12-slim AS build
WORKDIR /src
COPY requirements-api.txt .
RUN pip wheel --no-cache-dir -r requirements-api.txt -w /wheels
FROM python:3.12-slim AS backend
WORKDIR /app
RUN --mount=type=bind,from=build,source=/wheels,target=/wheels pip install --no-cache-dir --no-index /wheels/*.whl
COPY src/ src/
COPY models/a.onnx models/b.onnx models/manifest.json models/
USER 10001
CMD ["uvicorn","src.service.app:app","--host","0.0.0.0","--port","8080","--no-access-log"]
FROM python:3.12-slim AS tools
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates && rm -rf /var/lib/apt/lists/*
COPY requirements*.txt .
RUN pip install --no-cache-dir -r requirements.txt 'dvc[s3]==3.68.0' boto3==1.43.117
COPY src/ src/
RUN mkdir data models reports && chown -R 10001 /app
USER 10001
CMD ["dvc","version"]
FROM python:3.12-slim AS webbuild
WORKDIR /src
COPY src/data/schema.py src/data/
COPY ui/index.html .
RUN python -c "from src.data.schema import FEATURES; import json,pathlib; p=pathlib.Path('index.html'); p.write_text(p.read_text().replace('FEATURE_LIST',json.dumps(FEATURES)))"
FROM nginxinc/nginx-unprivileged:alpine AS frontend
COPY --from=webbuild /src/index.html /usr/share/nginx/html/index.html
USER 101
FROM tools AS gpu
USER root
RUN pip uninstall -y onnxruntime && pip install --no-cache-dir 'onnxruntime-gpu[cuda,cudnn]==1.23.2'
COPY models/a.onnx models/manifest.json models/
ENV INSTANCE=gpu-standard-v2
USER 10001
CMD ["sh","-ec","python -m src.data.prepare && python -m src.data.split && python -m src.evaluation.benchmark --gpu"]
