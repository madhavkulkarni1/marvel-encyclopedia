# End-to-End Implementation Plan & Technical Specification

This document translates [RAG_PIPELINE_BLUEPRINT.md](file:///c:/Users/Madhav/projects/demo%20rag/RAG_PIPELINE_BLUEPRINT.md) into a concrete build plan with **exact file paths, service endpoints, schemas, resource specs, and phase exit gates** for the Marvel CSV dataset in the repository root.

---

## 1. Complete Repository & Path Specification

```text
c:\Users\Madhav\projects\demo rag\
├── marvel_cast.csv                         # Existing (224,456 B | 1,628 rows)
├── marvel_master.csv                       # Existing (115,349 B | 161 rows)
├── marvel_rag.csv                          # Existing (130,942 B | 161 rows)
├── marvel_ratings.csv                      # Existing (21,944 B  | 554 rows)
├── RAG_PIPELINE_BLUEPRINT.md               # Existing architecture blueprint
├── IMPLEMENTATION_PLAN.md                  # This end-to-end execution spec
├── .dockerignore
├── .gitignore
├── Makefile                                # Unified local dev / lint / helm / tf commands
├── docker-compose.yml                      # Full local dev stack (CPU/GPU Ollama + data + obs)
│
├── app/
│   ├── pyproject.toml                      # Dependencies, ruff, mypy, pytest config
│   ├── Dockerfile                          # Multi-stage targets: `api` and `ingestor`
│   ├── common/
│   │   ├── __init__.py
│   │   ├── config.py                       # Pydantic BaseSettings (env vars & defaults)
│   │   ├── models.py                       # Request/Response & Kafka event schemas
│   │   └── telemetry.py                    # OTel TracerProvider + W3C Kafka propagation + Prom metrics
│   ├── rag/
│   │   ├── __init__.py
│   │   ├── cache.py                        # Redis: embedding cache, response cache, rate limiter
│   │   ├── qdrant_store.py                 # Qdrant collection bootstrap & filtered vector search
│   │   ├── opensearch_store.py             # OpenSearch index mapping, fuzzy + ngram + synonym search
│   │   ├── hybrid_retriever.py             # LangChain BaseRetriever (parallel Qdrant+OS + RRF fusion)
│   │   └── chain.py                        # LangChain LCEL chain (nomic-embed-text + qwen3.5:4b)
│   ├── api/
│   │   ├── __init__.py
│   │   └── main.py                         # FastAPI routes: /api/v1/query, /stream, /healthz, /readyz, /metrics
│   └── ingest/
│       ├── __init__.py
│       ├── csv_loader.py                   # Joins 4 root CSVs -> deterministic chunks + metadata
│       ├── producer.py                     # CLI/Job: validates CSVs & produces to Kafka `rag.docs.normalized`
│       └── consumer.py                     # Kafka worker: embed -> Qdrant + OpenSearch -> `rag.docs.indexed` -> Redis bust
│
├── tests/
│   ├── test_csv_schema.py                  # Validates root CSV headers, encodings, non-null invariants
│   ├── test_csv_loader.py                  # Validates joins, deduplication, deterministic doc_id SHA-256
│   ├── test_rrf_fusion.py                  # Unit tests for Reciprocal Rank Fusion ranking math
│   ├── test_typo_tolerance.py              # Typo regression tests ("Captian Amreica", "Cyris Maldro", etc.)
│   └── test_api_contract.py                # FastAPI TestClient: schema, cache hit/miss, 429 rate-limit
│
├── scripts/
│   ├── init_stores.py                      # Idempotent bootstrap for Qdrant collection & OpenSearch index
│   ├── pull_ollama_models.sh               # Pulls `nomic-embed-text` and `qwen3.5:4b`
│   └── smoke_test.py                       # End-to-end query + typo + cache + OTel trace verification
│
├── charts/
│   └── marvel-rag/
│       ├── Chart.yaml
│       ├── values.yaml                     # Default chart values
│       ├── values-dev.yaml                 # Local kind/minikube overrides (CPU Ollama, 1 replica)
│       ├── values-prod.yaml                # EKS prod overrides (ECR tags, GPU Ollama, ALB Ingress, HPA)
│       └── templates/
│           ├── _helpers.tpl
│           ├── configmap.yaml              # Non-secret env vars + OpenSearch index JSON
│           ├── deployment-api.yaml         # RAG API Deployment + probes + OTel env
│           ├── deployment-ingestor.yaml    # Kafka Consumer Deployment
│           ├── statefulset-ollama.yaml     # Ollama StatefulSet + 30Gi PVC for models
│           ├── service-api.yaml            # ClusterIP :8000 (named port `http`)
│           ├── service-ollama.yaml         # ClusterIP :11434
│           ├── ingress.yaml                # AWS ALB Ingress (SSE idle_timeout=120s)
│           ├── hpa.yaml                    # HPA (2..10 replicas on CPU 70%)
│           ├── pdb.yaml                    # PodDisruptionBudget (minAvailable: 1)
│           ├── servicemonitor.yaml         # Prometheus ServiceMonitor scraping /metrics
│           └── job-seed-csv.yaml           # Post-install/post-upgrade Hook Job running ingest producer
│
├── infra/
│   ├── terraform/
│   │   ├── backend.tf                      # S3 remote state + DynamoDB lock table
│   │   ├── providers.tf                    # aws (~> 5.x)
│   │   ├── variables.tf                    # region, cluster_name, env, github_repo
│   │   ├── outputs.tf                      # ecr_urls, eks_cluster_name, alb_role_arn, s3_bucket
│   │   ├── vpc.tf                          # 10.0.0.0/16, 2-3 AZs, public + private subnets, NAT GW
│   │   ├── eks.tf                          # EKS 1.31, CPU node group + GPU (`g5.xlarge`) node group
│   │   ├── ecr.tf                          # `marvel-rag/api`, `marvel-rag/ingestor` (immutable + scan)
│   │   ├── iam_irsa.tf                     # ALB controller, EBS CSI, GitHub OIDC deploy role
│   │   └── s3.tf                           # Dataset & artifacts bucket (versioned + KMS encrypted)
│   │
│   └── platform-values/
│       ├── qdrant.yaml                     # `qdrant/qdrant` Helm values
│       ├── opensearch.yaml                 # `opensearch/opensearch` Helm values
│       ├── redis.yaml                      # `bitnami/redis` Helm values
│       ├── kafka-strimzi.yaml              # Strimzi KRaft `Kafka` + `KafkaTopic` CRDs
│       ├── kube-prometheus-stack.yaml      # Prometheus (with exemplar-storage) + Grafana datasources
│       ├── otel-collector.yaml             # OTLP :4317/:4318 -> batch + tail_sampling -> Jaeger
│       ├── jaeger.yaml                     # Jaeger Collector + Query (OpenSearch storage in prod)
│       └── grafana-dashboards/
│           └── marvel-rag-overview.json    # Provisioned Grafana dashboard (Golden Signals + RAG SLIs)
│
└── .github/
    └── workflows/
        ├── ci-pr.yaml                      # Lint, mypy, pytest, CSV checks, tf validate, helm template + kubeconform
        └── cd-main.yaml                    # OIDC -> ECR build/push -> Helm atomic deploy -> smoke test
```

---

## 2. Service & Interface Specifications

### 2.1 Kubernetes Namespaces, DNS & Ports

| Component | Namespace | K8s Service DNS | Port(s) | Protocol |
|---|---|---|---|---|
| **RAG API** | `rag-app` | `marvel-rag-api.rag-app.svc.cluster.local` | `8000` | HTTP / SSE + `/metrics` |
| **Ollama** | `rag-app` | `marvel-rag-ollama.rag-app.svc.cluster.local` | `11434` | HTTP JSON |
| **Qdrant** | `rag-data` | `qdrant.rag-data.svc.cluster.local` | `6333` (HTTP), `6334` (gRPC) | HTTP / gRPC |
| **OpenSearch** | `rag-data` | `opensearch-cluster-master.rag-data.svc.cluster.local` | `9200` | HTTP(S) |
| **Redis** | `rag-data` | `redis-master.rag-data.svc.cluster.local` | `6379` | RESP |
| **Kafka (KRaft)** | `rag-data` | `marvel-kafka-kafka-bootstrap.rag-data.svc.cluster.local` | `9092` | Kafka |
| **OTel Collector** | `rag-obs` | `otel-collector-opentelemetry-collector.rag-obs.svc.cluster.local` | `4317` (gRPC), `4318` (HTTP) | OTLP |
| **Jaeger Query UI** | `rag-obs` | `jaeger-query.rag-obs.svc.cluster.local` | `16686` | HTTP |
| **Prometheus** | `rag-obs` | `kube-prometheus-stack-prometheus.rag-obs.svc.cluster.local` | `9090` | HTTP |
| **Grafana** | `rag-obs` | `kube-prometheus-stack-grafana.rag-obs.svc.cluster.local` | `80` | HTTP |

---

### 2.2 Ingestion Data Contract (`app/ingest/csv_loader.py`)

1. **Input Join Logic:**
   - Load `marvel_master.csv` (161 rows) and `marvel_rag.csv` (161 rows) keyed on `(id, title, year)`.
   - Group `marvel_cast.csv` (1,628 rows) by `(title, year)` sorted ascending by `cast_order`, formatting `"<actor_name> as <character>"`.
   - Group `marvel_ratings.csv` (554 rows) by `(title, year)` into `{"IMDb": 5.3, "TMDB": 5.4, ...}`.
2. **Generated Document Types:**
   - `title_overview` (~161 docs): combines `marvel_rag.document` + normalized rating string + director/writer/plot/keywords.
   - `cast_roster` (~161 docs, chunked at max 15 cast entries per chunk so embeddings stay focused): full cast + character pairs so non-top-5 actors/characters are retrievable.
3. **Deterministic ID & Deduplication:**
   - `doc_id = hashlib.sha256(f"{doc_type}|{master_id}|{tmdb_id}|{title}|{year}|{chunk_idx}".encode()).hexdigest()[:32]`
   - Converts to UUIDv5/hex for Qdrant `PointStruct.id` and directly as OpenSearch `_id`.
4. **Embedding Format (`nomic-embed-text`):**
   - Document text passed to Ollama: `f"search_document: {content}"` -> 768-float vector.
   - Query text passed to Ollama: `f"search_query: {query}"` -> 768-float vector.

---

### 2.3 Kafka Topics & Event Schemas

| Topic | Partitions (Dev / Prod) | Retention | Key | Payload Schema |
|---|---|---|---|---|
| `rag.csv.raw` | `1 / 3` | `7d` | `dataset_version` | `{"dataset_version": str, "files": [str], "sha256": str, "triggered_at": iso8601}` |
| `rag.docs.normalized` | `1 / 6` | `7d` | `doc_id` | `{"doc_id": str, "doc_type": str, "text": str, "metadata": {...}, "dataset_version": str}` |
| `rag.docs.indexed` | `1 / 3` | `24h` | `doc_id` | `{"doc_id": str, "dataset_version": str, "qdrant_ok": bool, "opensearch_ok": bool}` |
| `rag.dlq` | `1 / 3` | `30d` | `doc_id` | `{"failed_topic": str, "error": str, "attempts": int, "raw_payload": str}` |

*Trace propagation:* `producer.py` injects W3C `traceparent` into Kafka headers; `consumer.py` extracts it as a parent span link so Jaeger shows ingestion latency end-to-end.

---

### 2.4 FastAPI Endpoints & Payloads (`app/api/main.py`)

| Method & Path | Purpose | Request / Response Contract |
|---|---|---|
| `POST /api/v1/query` | Standard synchronous RAG answer | Req: `{"query": str, "filters": {"year"?: int, "universe"?: str, "mcu_phase"?: str, "is_mcu_canon"?: bool}, "top_k"?: int}` <br> Res: `{"answer": str, "citations": [{"doc_id", "title", "year", "doc_type", "score"}], "cache_hit": bool, "typo_corrected": bool, "trace_id": str, "latency_ms": float}` |
| `POST /api/v1/query/stream` | SSE token streaming from `qwen3.5:4b` | `text/event-stream` emitting `token`, `citations`, and `done` events |
| `POST /api/v1/ingest/trigger` | Manual/CI trigger to publish CSVs to Kafka | Req: `{"source": "local_csv" \| "s3"}` -> Res: `202 Accepted {"dataset_version": str, "queued_docs": int}` |
| `GET /healthz` | Liveness probe | `200 {"status": "ok"}` |
| `GET /readyz` | Readiness probe (pings Qdrant, OpenSearch, Redis, Ollama) | `200 {"status": "ready", "dependencies": {...}}` or `503` |
| `GET /metrics` | Prometheus scrape endpoint | OpenMetrics / Prometheus text format (with trace exemplars) |

---

### 2.5 Hybrid Retrieval, Typo Tolerance & Redis Keyspace

1. **Redis Keyspace:**
   - `dataset:version` -> string (e.g. `"v-20261228-a1b2c3"`), incremented/updated after `rag.docs.indexed` batch completes.
   - `emb:nomic:<sha256(normalized_query)>` -> JSON float[768], `TTL = 86400s` (24h).
   - `resp:<dataset_version>:<sha256(normalized_query + sorted_filters)>` -> JSON `QueryResponse`, `TTL = 3600s` (1h).
   - `rl:<client_ip_or_key>` -> sliding-window counter, `100 req / 60s`.
2. **OpenSearch Query & Typo Tolerance (`marvel_catalog_v1`):**
   - Index analyzers: `marvel_text` (`standard` + `lowercase` + `asciifolding` + `marvel_synonyms`) and `marvel_ngram` (`edge_ngram` 3..15).
   - Query: `bool.should` combining `multi_match` (`fuzziness: "AUTO"`, `prefix_length: 1`, `max_expansions: 50`, boosted `title^4`, `characters^3`, `actors^3`, `plot^1.5`, `document`) + `phrase_prefix` on `*.ngram^2`.
   - Fallback: If OpenSearch top score `< 1.5` and Qdrant top cosine `< 0.55`, run OpenSearch `phrase` suggester (`text` field) and re-query once, incrementing `rag_typo_fallback_total`.
3. **RRF Fusion & LLM Generation (`app/rag/chain.py`):**
   - Merge top-15 Qdrant + top-15 OpenSearch results via $\text{score}(d) = \sum \frac{1}{60 + \text{rank}_i(d)}$, keep top-5 docs.
   - Prompt `ChatOllama(model="qwen3.5:4b", temperature=0.1, num_ctx=4096)` with strict citation instruction (`[Title (Year)]`).

---

### 2.6 Telemetry Contract (OpenTelemetry + Jaeger + Prometheus + Grafana)

- **OTel Spans (in order):**
  1. `HTTP POST /api/v1/query` (FastAPI auto-instrumentation)
  2. `rag.cache.lookup` (`cache.hit=true|false`)
  3. `rag.embed.ollama` (`model=nomic-embed-text`)
  4. `rag.retrieve.qdrant` + `rag.retrieve.opensearch` (parallel async child spans; `typo_corrected=bool`)
  5. `rag.fusion.rrf` (`fused_count=5`)
  6. `rag.generate.ollama` (`model=qwen3.5:4b`, `ttft_ms`, `tokens_out`)
- **Prometheus Metrics:**
  - `rag_request_duration_seconds` (Histogram with `trace_id` exemplar)
  - `rag_retrieval_duration_seconds{backend="qdrant|opensearch"}`
  - `rag_cache_requests_total{type="response|embedding",result="hit|miss"}`
  - `rag_typo_fallback_total`
  - `rag_ollama_ttft_seconds` & `rag_ollama_tokens_total`
  - `rag_empty_context_total`
  - Infra scrapes: `kafka_consumergroup_lag`, Qdrant `/metrics`, OpenSearch exporter, Redis exporter.
- **Grafana Panels (`marvel-rag-overview.json`):** Request Rate/Error/p95 Latency (with Jaeger exemplar links), Cache Hit Ratio, Qdrant vs OpenSearch Latency, Typo Fallback Rate, Ollama TTFT & Tokens/sec, Kafka Consumer Lag & DLQ Count.

---

## 3. Phased End-to-End Execution Plan

### Phase 0 — Local Prerequisites & Model Verification
- **Deliverables:** `scripts/pull_ollama_models.sh`, verified `nomic-embed-text` (768-d) & `qwen3.5:4b`.
- **Steps:**
  1. Install local tooling: `python 3.12`, `docker`, `helm`, `kubectl`, `terraform`, `kubeconform`.
  2. Pull & smoke-test Ollama models (`ollama pull nomic-embed-text`, `ollama pull qwen3.5:4b`).
- **Exit Gate:** `POST /api/embeddings` returns 768 floats; `POST /api/generate` responds cleanly from `qwen3.5:4b`.

### Phase 1 — Core Python RAG & Ingestion Services (`app/` + `tests/`)
- **Deliverables:** `app/common/*`, `app/ingest/*`, `app/rag/*`, `app/api/main.py`, `app/Dockerfile`, `tests/*`.
- **Steps:**
  1. Implement `csv_loader.py` and run `pytest tests/test_csv_schema.py tests/test_csv_loader.py` against the 4 root CSVs.
  2. Implement `qdrant_store.py`, `opensearch_store.py`, `cache.py`, `hybrid_retriever.py`, and `chain.py`.
  3. Implement `producer.py` and `consumer.py` with OTel Kafka header propagation and `rag.dlq` retry handling.
  4. Build FastAPI entrypoint with `/metrics` and OTel instrumentation; pass `tests/test_rrf_fusion.py`, `tests/test_typo_tolerance.py`, `tests/test_api_contract.py`.
- **Exit Gate:** `pytest` 100% passing; `docker build` succeeds for both `api` and `ingestor` targets.

### Phase 2 — Local Full-Stack Integration (`docker-compose.yml`)
- **Deliverables:** `docker-compose.yml`, `scripts/init_stores.py`, `scripts/smoke_test.py`, `Makefile`.
- **Steps:**
  1. Bring up local Qdrant, OpenSearch, Redis, Kafka (KRaft), Ollama, OTel Collector, Jaeger, Prometheus, Grafana.
  2. Run `init_stores.py` -> run `producer.py` -> verify `consumer.py` indexes all `title_overview` + `cast_roster` docs into both Qdrant and OpenSearch with `rag.dlq == 0`.
  3. Run `smoke_test.py` with typo query `"Who played Cyris Maldro in Captian Amreica 1944?"`.
- **Exit Gate:** Answer cites `[Captain America (1944)]` (`Lionel Atwill`), 2nd identical query hits Redis `<15ms`, Jaeger shows full trace tree, Grafana renders metrics + exemplars.

### Phase 3 — Cloud Infrastructure via Terraform (`infra/terraform/`)
- **Deliverables:** `backend.tf`, `vpc.tf`, `eks.tf`, `ecr.tf`, `iam_irsa.tf`, `s3.tf`.
- **Steps:**
  1. Bootstrap remote state S3 bucket & DynamoDB lock table.
  2. `terraform init && terraform plan && terraform apply` to provision VPC, EKS (CPU + GPU node groups), ECR repos (`marvel-rag/api`, `marvel-rag/ingestor`), S3 dataset bucket, and IRSA roles (ALB Controller + GitHub OIDC).
  3. Install AWS Load Balancer Controller & EBS CSI driver on EKS.
- **Exit Gate:** `kubectl get nodes` shows healthy CPU and GPU nodes; `aws ecr describe-repositories` confirms both immutable repos.

### Phase 4 — Platform Services & Custom Helm Chart (`charts/marvel-rag/` + `infra/platform-values/`)
- **Deliverables:** Helm chart `charts/marvel-rag/`, `values-dev.yaml`, `values-prod.yaml`, platform Helm values.
- **Steps:**
  1. Deploy `rag-data` namespace: Qdrant, OpenSearch, Redis, Strimzi Kafka Operator + KRaft cluster + topics.
  2. Deploy `rag-obs` namespace: `kube-prometheus-stack` (Prometheus + Grafana), `otel-collector`, `jaeger`.
  3. Validate custom chart locally:
     ```bash
     helm lint charts/marvel-rag -f charts/marvel-rag/values-prod.yaml
     helm template marvel-rag charts/marvel-rag -f charts/marvel-rag/values-prod.yaml | kubeconform -strict -ignore-missing-schemas -
     ```
  4. Install `marvel-rag` into `rag-app`, triggering `job-seed-csv.yaml` to ingest CSVs via Kafka.
- **Exit Gate:** All pods `Running/Ready`, AWS ALB provisions external DNS, `/readyz` returns `200`, Prometheus targets `UP`, Jaeger receiving spans.

### Phase 5 — CI/CD Automation (`.github/workflows/`)
- **Deliverables:** `.github/workflows/ci-pr.yaml`, `.github/workflows/cd-main.yaml`.
- **Steps:**
  1. Configure PR pipeline: `ruff`, `mypy`, `pytest` (including CSV schema & typo tests), `terraform fmt/validate`, `helm lint` + `helm template` + `kubeconform`, `trivy` scan.
  2. Configure `main` CD pipeline: GitHub OIDC AWS auth -> Docker build/push `sha-<short_sha>` to ECR -> `helm upgrade --install --atomic` -> conditional CSV seed job -> automated smoke check against ALB URL.
- **Exit Gate:** Test PR passes all CI gates; merge to `main` rolls out zero-downtime update and automatically updates ECR + EKS.

### Phase 6 — Load, Chaos & Production Readiness Sign-Off
- **Tests to Run:**
  1. **Typo & Accuracy Eval:** Run a 25-question benchmark derived from `marvel_master.csv`, `marvel_cast.csv`, and `marvel_ratings.csv` (clean + typo + synonym + filter queries).
  2. **Scale & Failover:** Verify HPA scales `rag-api` under load; simulate `consumer` pod kill mid-ingest to confirm zero data loss and idempotent Qdrant/OpenSearch writes.
  3. **Cache Invalidation:** Append/update a test row, publish to Kafka, confirm `dataset:version` increments in Redis and stale answers are never served.
