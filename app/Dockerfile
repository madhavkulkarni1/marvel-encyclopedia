# Build Python dependencies with compilers and headers, then copy only the
# installed runtime artifacts into the smaller runtime stage.
FROM python:3.12-slim AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /workspace

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    librdkafka-dev \
    && rm -rf /var/lib/apt/lists/*

COPY app /workspace/app
RUN pip install --no-cache-dir --prefix=/install /workspace/app

# Runtime stage excludes compilers and development headers.
FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH=/usr/local/bin:$PATH

RUN groupadd --system --gid 10001 app && useradd --system --uid 10001 --gid app --home-dir /workspace --no-create-home app

WORKDIR /workspace

# Keep the librdkafka shared library if the installed Kafka client links to it.
RUN apt-get update && apt-get install -y --no-install-recommends \
    librdkafka1 \
    && rm -rf /var/lib/apt/lists/*

COPY --from=builder /install/ /usr/local/

USER 10001:10001

FROM runtime AS api
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/healthz')"
CMD ["uvicorn", "app.api.main:app", "--host", "0.0.0.0", "--port", "8000"]

FROM runtime AS ingestor
COPY marvel_cast.csv marvel_master.csv marvel_rag.csv marvel_ratings.csv /workspace/
CMD ["python", "-m", "app.ingest.consumer"]
