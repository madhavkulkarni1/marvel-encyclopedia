FROM python:3.12-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /workspace

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    librdkafka-dev \
    && rm -rf /var/lib/apt/lists/*

COPY app/pyproject.toml /workspace/app/pyproject.toml
COPY app /workspace/app

RUN pip install --upgrade pip && pip install /workspace/app

FROM base AS api
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/healthz')"
CMD ["uvicorn", "app.api.main:app", "--host", "0.0.0.0", "--port", "8000"]

FROM base AS ingestor
COPY marvel_cast.csv marvel_master.csv marvel_rag.csv marvel_ratings.csv /workspace/
CMD ["python", "-m", "app.ingest.consumer"]
