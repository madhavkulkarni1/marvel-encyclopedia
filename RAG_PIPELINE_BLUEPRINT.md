# Marvel Dataset RAG Pipeline — Architecture Blueprint & Recipe Book

> **Dataset:** 4 CSV files in repository root (~493 KB total)  
> **Models:** Ollama `nomic-embed-text` (embeddings) + `qwen3.5:4b` (generation)  
> **Core Stack:** LangChain · Qdrant · OpenSearch (typo tolerance) · Redis · Kafka · Kubernetes · Helm · Terraform · Amazon ECR · AWS ALB / NGINX Ingress · OpenTelemetry · Jaeger · Prometheus · Grafana · GitHub Actions CI/CD

---

## 1. Dataset Analysis & Ingestion Strategy (Root CSVs)

Your root directory contains **492,691 bytes (~481 KiB)** across 4 CSV files:

| File | Size (Bytes) | Records | Columns | Role in RAG Pipeline |
|---|---:|---:|---:|---|
| `marvel_rag.csv` | 130,942 | 161 | 6 (`id, title, year, universe, mcu_phase, document`) | Pre-formatted narrative document per title (Title, Year, Universe, Phase, Plot, Cast, Ratings, Keywords) |
| `marvel_master.csv` | 115,349 | 161 | 50 (`id, title, year, imdb_id, type, rated, runtime_min, genre, director, plot, ...`) | Canonical metadata for structured Qdrant payload filters & OpenSearch fields (`is_mcu_canon`, `box_office_usd`, `director`, `tmdb_id`, etc.) |
| `marvel_cast.csv` | 224,456 | 1,628 | 9 (`title, year, tmdb_id, actor_name, character, cast_order, actor_tmdb_id, popularity, profile_path`) | Full cast-to-character mappings beyond `top5_cast` (enables character/supporting-actor queries) |
| `marvel_ratings.csv` | 21,944 | 554 | 4 (`title, year, source, score`) | Normalized per-source scores (`IMDb`, `TMDB`, etc.) for cross-checking and filtering |

### Data Nuances & Chunking Design

1. **Multi-granularity document synthesis (instead of naive line-splitting):**
   - **Document Type A — `title_overview` (161 docs):** Join `marvel_rag.csv` + `marvel_master.csv` on `(id, title, year)` to produce one primary semantic document (~250–450 tokens, well inside `nomic-embed-text`'s context window) plus rich metadata (`id`, `tmdb_id`, `title`, `year`, `universe`, `mcu_phase`, `type`, `is_mcu_canon`, `is_animated`, `imdb_rating`, `tmdb_rating`).
   - **Document Type B — `cast_roster` (~161 docs, or grouped chunks of <=15 actors):** Aggregate `marvel_cast.csv` by `(title, year, tmdb_id)` ordered by `cast_order` into structured cast blocks (e.g., `"Captain America (1944) Cast: Dick Purcell as Captain America / Grant Gardner; Lionel Atwill as Cyrus Maldor..."`). This avoids embedding 1,628 tiny 1-line fragments while making every supporting character searchable.
   - **Document Type C — `ratings_profile` (~161 docs):** Fold `marvel_ratings.csv` into the `title_overview` payload & text so rating comparisons don't require separate joins at query time.
2. **Deduplication & collision handling:**
   - `marvel_master.csv` contains entries that share `(title, year)` or `tmdb_id` (e.g., two `Spider-Man` / `The Amazing Spider-Man` 1977 entries with `tt0076975`, and two 1978 `Spider-Man` entries). Use deterministic composite IDs: `sha256(f"{doc_type}:{id}:{tmdb_id}:{title}:{year}:{chunk_idx}")` as Qdrant point UUIDs and OpenSearch `_id`s so re-ingestion is **idempotent**.
3. **Embedding Prefixing (`nomic-embed-text`):**
   - Prefix documents with `"search_document: "` at ingestion time and user queries with `"search_query: "` at query time to preserve retrieval quality with `nomic-embed-text`.

### Right-Sizing Note (Honest Architecture Callout)

At **~493 KB (~322–400 total chunks)**, the entire vector + lexical index fits comfortably in <50 MB of RAM. Running Kafka, Qdrant, OpenSearch, Redis, EKS, and Jaeger purely for 161 movies is **architecturally over-dimensioned for static load**, *unless* this repository serves as a **production reference blueprint** designed to scale to millions of catalog items, live streaming updates, and multi-user SLAs. This blueprint implements the full enterprise topology cleanly while documenting lightweight `dev` Helm/Compose profiles so you don't burn cloud budget during local testing.

---

## 2. End-to-End Architecture

```mermaid
flowchart LR
    User["User / Client"] --> LB["AWS ALB + K8s Ingress (Load Balancer)"]
    LB --> API["RAG API Pods (FastAPI + LangChain, HPA)"]

    subgraph Cache_And_Retrieval["Retrieval & Cache Layer"]
        API --> Redis["Redis (Query/Embed Cache & Rate Limit)"]
        API --> OS["OpenSearch (BM25 + Fuzzy Typo Tolerance)"]
        API --> QD["Qdrant (768-d Cosine Vector Search)"]
    end

    subgraph Inference["Local LLM / Embeddings (Ollama)"]
        API --> Embed["Ollama: nomic-embed-text"]
        API --> LLM["Ollama: qwen3.5:4b"]
    end

    subgraph Event_Ingestion["Async Ingestion Pipeline"]
        CSV["Root CSVs / S3"] --> Producer["Ingest Job / Watcher"]
        Producer --> Kafka["Kafka (rag.csv.ingested / rag.docs.chunked / rag.dlq)"]
        Kafka --> Consumer["Ingestor Workers (Join, Chunk, Embed)"]
        Consumer --> Embed
        Consumer --> QD
        Consumer --> OS
        Consumer -->|"Invalidate Cache"| Redis
    end

    subgraph Observability["Telemetry & Monitoring"]
        API -.->|"OTLP :4317"| OTel["OTel Collector"]
        Consumer -.->|"OTLP :4317"| OTel
        OTel --> Jaeger["Jaeger (Distributed Tracing)"]
        API -.->|"/metrics"| Prom["Prometheus"]
        Kafka -.-> Prom
        QD -.-> Prom
        OS -.-> Prom
        Redis -.-> Prom
        Prom --> Graf["Grafana (Dashboards & Exemplars)"]
        Jaeger --> Graf
    end
```

---

## 3. Component-by-Component Design

### 3.1 Ingestion & Event Streaming (Kafka)
- **Why Kafka here:** Decouples CSV parsing/enrichment from slow local `nomic-embed-text` embedding generation, enforces schema contracts, handles backpressure, and triggers cache invalidation.
- **Topics:**
  1. `rag.csv.raw` (1 partition for small dev, 6 for prod, key=`dataset_version`): Triggered when CI/CD or S3 event detects a hash change in `marvel_*.csv`.
  2. `rag.docs.normalized` (key=`title_year`): Joined records from `marvel_master`, `marvel_rag`, `marvel_cast`, `marvel_ratings`.
  3. `rag.docs.indexed` (key=`doc_id`): Emitted after successful dual-write to **Qdrant** and **OpenSearch**; a listener deletes stale Redis `rag:resp:*` keys.
  4. `rag.dlq`: Malformed CSV rows, missing required fields, or retries exhausted after 3 exponential backoffs to Ollama.
- **Idempotency:** Deterministic document IDs + Qdrant `upsert` + OpenSearch `index` with `_id` ensure Kafka at-least-once delivery never creates duplicate chunks.

### 3.2 Hybrid Search & Typo Tolerance (Qdrant + OpenSearch + LangChain)

User queries against Marvel titles and actor names frequently contain typos (`"Captian Amreica 1944"`, `"Scarlet Johanson"`, `"Cyrus Maldro"`, `"Thanos Endgme"`). Pure dense embeddings (`nomic-embed-text`) degrade on rare proper nouns with typos, while pure BM25 misses semantic intent (`"movies about a psychiatrist becoming sorcerer supreme"`).

**Solution: Parallel Hybrid Retrieval + Reciprocal Rank Fusion (RRF) inside a custom LangChain `BaseRetriever`:**

1. **Qdrant (Semantic Vector Branch):**
   - Collection: `marvel_catalog_v1`
   - Vector config: `size: 768`, `distance: "Cosine"`, `on_disk_payload: false` (HNSW `m=16, ef_construct=100`).
   - Payload indexes (`keyword`, `integer`, `bool`): `year`, `universe`, `mcu_phase`, `type`, `is_mcu_canon`, `doc_type`, `actor_names`.
   - LangChain query path: `OllamaEmbeddings(model="nomic-embed-text")` embeds `"search_query: " + query` -> Qdrant top-`k=15` with optional metadata filters extracted from query.

2. **OpenSearch (Lexical + Typo Tolerance Branch):**
   - Index: `marvel_catalog_v1` with custom analyzer pipeline:
     - **Standard + ASCII folding + Lowercase** (`"Kôichi Takemoto"` matches `"Koichi Takemoto"`).
     - **Edge n-gram / `search_as_you_type`** subfields on `title`, `actors`, `characters`, `keywords` for partial/prefix matching.
     - **Synonym graph filter** at query time (`cap -> captain america`, `spidey -> spider-man`, `mcu -> marvel cinematic universe`).
     - **Fuzzy `multi_match` query:**
       ```json
       {
         "query": {
           "bool": {
             "should": [
               {
                 "multi_match": {
                   "query": "<USER_QUERY>",
                   "fields": ["title^4", "characters^3", "actors^3", "plot^1.5", "document"],
                   "type": "best_fields",
                   "fuzziness": "AUTO",
                   "prefix_length": 1,
                   "max_expansions": 50
                 }
               },
               {
                 "multi_match": {
                   "query": "<USER_QUERY>",
                   "fields": ["title.ngram^2", "actors.ngram^2", "characters.ngram^2"],
                   "type": "phrase_prefix"
                 }
               }
             ]
           }
         }
       }
       ```
     - **Optional Spellcheck / Phrase Suggester:** If max OpenSearch score `< threshold` and Qdrant top cosine `< 0.55`, invoke OpenSearch `phrase` suggester (or a fast `qwen3.5:4b` query-rewrite fallback—budgeted to <=1 rewrite) and record `rag_typo_corrections_total`.

3. **Fusion & Generation (LangChain LCEL + `qwen3.5:4b`):**
   - Fuse Qdrant rank list and OpenSearch rank list with **RRF**:
     $$\text{RRF}(d) = \sum_{r \in \{\text{qdrant}, \text{opensearch}\}} \frac{w_r}{k + \text{rank}_r(d)}, \quad k = 60$$
   - Keep top-5 fused documents (`~1,500–2,000` tokens total) -> inject into LangChain `ChatPromptTemplate` for `ChatOllama(model="qwen3.5:4b", temperature=0.1, num_ctx=4096)`.
   - Enforce grounded system prompt: *"Answer strictly from the provided Marvel context. Cite `[title (year)]` for every factual claim. If the context lacks the answer, say you do not have enough information."*

### 3.3 Caching & Rate Limiting (Redis)
- **Embedding Cache:** Key `emb:nomic:<sha256(normalized_query)>`, TTL `24h` (saves Ollama embedding round-trips for frequent/typo-normalized queries).
- **Response Cache:** Key `resp:<dataset_version>:<sha256(normalized_query + filters)>`, TTL `1h`. `dataset_version` increments on `rag.docs.indexed` Kafka event (instant logical invalidation).
- **Rate Limiter:** Token-bucket / sliding-window counter per client IP / API key (`100 req/min`) enforced at FastAPI middleware before hitting Ollama.

### 3.4 Load Balancing & Kubernetes Topology
- **External Load Balancer:** **AWS Application Load Balancer (ALB)** provisioned via `aws-load-balancer-controller` terminating TLS (ACM) and forwarding to an in-cluster **NGINX Ingress Controller** (or directly via TargetGroupBinding `ip` mode to `rag-api` pods).
- **SSE / Streaming Settings:** `qwen3.5:4b` streams tokens over Server-Sent Events (SSE). Set ALB idle timeout `>= 120s` and Ingress annotations:
  - `nginx.ingress.kubernetes.io/proxy-read-timeout: "120"`
  - `nginx.ingress.kubernetes.io/proxy-buffering: "off"`
- **Cluster Namespaces:**
  - `rag-app`: `rag-api` Deployment (HPA 2–10 pods on CPU + custom Prometheus `http_requests_per_second`), `rag-ingestor` Deployment (Kafka consumer), `ollama` StatefulSet (GPU node group `g5.xlarge` or CPU fallback in dev, with PVC for model weights so `nomic-embed-text` & `qwen3.5:4b` persist across restarts).
  - `rag-data`: `qdrant` StatefulSet (PVC `gp3`), `opensearch` StatefulSet (3-node in prod, 1-node in dev; also backs Jaeger storage), `redis` StatefulSet/Sentinel, `kafka` via Strimzi Operator (KRaft mode—no ZooKeeper!).
  - `rag-obs`: `kube-prometheus-stack` (Prometheus + Alertmanager + Grafana), `opentelemetry-collector`, `jaeger`.

### 3.5 Does Helm Fit? (Helm Template Strategy)

**Yes — Helm fits cleanly for Kubernetes workloads, while Terraform owns AWS infrastructure. Do NOT put AWS VPC/EKS/ECR inside Helm.**

| Layer | Tool | Why |
|---|---|---|
| VPC, EKS, Node Groups, ECR, IAM/IRSA, S3, KMS | **Terraform** | Cloud lifecycle, state locking, dependency graphs |
| Upstream Data & Obs Infra (Qdrant, OpenSearch, Redis, Strimzi Kafka, Prometheus/Grafana, Jaeger, OTel, ALB Controller) | **Upstream Helm Charts** (or umbrella `Chart.yaml` dependencies) | Battle-tested StatefulSets, RBAC, CRDs, upgrades |
| Custom App (`rag-api`, `rag-ingestor`, `ollama`, CSV seed Job, Ingress, HPA, `ServiceMonitor`) | **Custom Helm Chart (`charts/marvel-rag/`)** | Parameterized via `values-dev.yaml` vs `values-prod.yaml`; `helm template` renders clean manifests for CI validation (`kubeconform`) and optional GitOps (ArgoCD) |

### 3.6 Observability: OpenTelemetry + Jaeger + Prometheus + Grafana

1. **Distributed Tracing (OpenTelemetry -> Collector -> Jaeger):**
   - Instrument `rag-api` and `rag-ingestor` with `opentelemetry-sdk` + auto-instrumentation (`FastAPI`, `HTTPX`, `Redis`, `Kafka`).
   - Add a custom LangChain `BaseCallbackHandler` emitting child spans:
     - `rag.cache.lookup` (hit/miss attribute)
     - `rag.embed.ollama` (`model=nomic-embed-text`, `dim=768`)
     - `rag.retrieve.qdrant` (`top_k`, `filter_count`, `max_score`)
     - `rag.retrieve.opensearch` (`fuzziness=AUTO`, `typo_corrected=bool`, `hit_count`)
     - `rag.fusion.rrf` (`fused_count`)
     - `rag.generate.ollama` (`model=qwen3.5:4b`, `prompt_tokens`, `completion_tokens`, `ttft_ms`)
   - Propagate W3C `traceparent` inside Kafka message headers so an ingestion trace links across `Producer -> Kafka -> Consumer -> Qdrant/OpenSearch`.
   - Deploy **OpenTelemetry Collector** (`otlp` receiver `:4317/:4318` -> `batch` + `tail_sampling` processors -> `otlp/jaeger` exporter). In prod, **Jaeger** writes trace spans into the existing **OpenSearch** cluster!

2. **Metrics & Dashboards (Prometheus + Grafana):**
   - `rag-api` exposes `/metrics` scraped by Prometheus via `ServiceMonitor`:
     - `rag_request_duration_seconds_bucket` (with **exemplars** carrying `trace_id` so clicking a latency spike in Grafana jumps straight to the trace in Jaeger!)
     - `rag_retrieval_duration_seconds{backend="qdrant|opensearch"}`
     - `rag_cache_requests_total{result="hit|miss"}`
     - `rag_typo_fallback_total`
     - `rag_ollama_ttft_seconds` & `rag_ollama_tokens_total`
     - `rag_empty_context_total` (retrieval quality alert)
   - Scrape exporters for Kafka (`kafka_consumergroup_lag`), Qdrant (`/metrics`), OpenSearch (`opensearch-exporter`), and Redis (`redis_exporter`).

### 3.7 Amazon ECR & CI/CD (GitHub Actions)

- **Amazon ECR:** Two repositories (`marvel-rag/api`, `marvel-rag/ingestor`) with immutable image tags, scan-on-push enabled, and lifecycle rules keeping last 20 tagged images and expiring untagged after 7 days.
- **CI (Every PR):**
  1. Python lint & typecheck (`ruff`, `mypy`) + pytest unit tests (including **typo-tolerance regression fixtures**: e.g., `"Captian Amreica"`, `"Dick Purcel"`, `"Cyris Maldor"`).
  2. CSV schema gate validating headers & row integrity of `marvel_*.csv`.
  3. `terraform fmt -check` + `terraform validate` + `trivy config`.
  4. `helm lint charts/marvel-rag` + `helm template` piped into `kubeconform` to catch invalid K8s specs before merge.
  5. Container build + `trivy image` vulnerability scan.
- **CD (Merge to `main`):**
  1. Assume AWS IAM Role via GitHub OIDC (`aws-actions/configure-aws-credentials`, zero static secrets).
  2. Build & push Docker images tagged `sha-<short_sha>` to **Amazon ECR**.
  3. Run `helm upgrade --install marvel-rag charts/marvel-rag -f values-prod.yaml --set image.tag=sha-<short_sha> --atomic --timeout 10m`.
  4. If `marvel_*.csv` SHA changed in commit, trigger the Kubernetes `Job` (`rag-csv-publisher`) to publish updated rows to Kafka topic `rag.csv.raw` -> automatic zero-downtime re-index + Redis cache bust.

---

## 4. Target Repository Layout

```text
demo rag/
├── marvel_cast.csv
├── marvel_master.csv
├── marvel_rag.csv
├── marvel_ratings.csv
├── app/
│   ├── api/                  # FastAPI + /query, /healthz, /readyz, /metrics
│   ├── rag/
│   │   ├── chain.py          # LangChain LCEL + qwen3.5:4b prompt & streaming
│   │   ├── hybrid.py         # Qdrant + OpenSearch parallel retriever + RRF
│   │   ├── cache.py          # Redis embedding & response cache
│   │   └── telemetry.py      # OTel tracing + Prometheus custom metrics
│   ├── ingest/
│   │   ├── producer.py       # Reads 4 CSVs, joins, validates, publishes to Kafka
│   │   └── consumer.py       # Consumes Kafka -> nomic-embed-text -> Qdrant + OpenSearch -> Redis bust
│   └── Dockerfile
├── charts/
│   └── marvel-rag/
│       ├── Chart.yaml
│       ├── values.yaml
│       ├── values-dev.yaml
│       ├── values-prod.yaml
│       └── templates/
│           ├── deployment-api.yaml
│           ├── deployment-ingestor.yaml
│           ├── statefulset-ollama.yaml
│           ├── job-seed-csv.yaml
│           ├── ingress.yaml
│           ├── hpa.yaml
│           └── servicemonitor.yaml
├── infra/
│   ├── terraform/
│   │   ├── main.tf           # VPC, EKS, NodeGroups (CPU + GPU), S3
│   │   ├── ecr.tf            # ECR repos + scan-on-push + lifecycle policy
│   │   ├── iam-irsa.tf       # ALB controller, EBS CSI, GitHub OIDC role
│   │   └── variables.tf
│   └── observability/
│       ├── otel-collector-values.yaml
│       ├── prometheus-values.yaml
│       └── grafana-dashboard-rag.json
└── .github/
    └── workflows/
        └── ci-cd.yaml
```

---

## 5. Recipe Book (Step-by-Step Playbooks)

### Recipe 1: Local Bootstrap & Model Setup (Day 0)
Verify Ollama and pull the exact embedding and generation models locally before containerizing:
```bash
ollama pull nomic-embed-text
ollama pull qwen3.5:4b

# Smoke-test embeddings (expect 768 dimensions)
curl -s http://localhost:11434/api/embeddings \
  -d '{"model":"nomic-embed-text","prompt":"search_query: Captain America 1944"}' | jq '.embedding | length'
```
> **Note:** Check `ollama list` to confirm the exact tag `qwen3.5:4b` is available in your Ollama registry version.

---

### Recipe 2: OpenSearch Typo-Tolerant Index Mapping
Create `marvel_catalog_v1` with ASCII folding, edge n-grams for cast/titles, and English stemming for plots:

```json
PUT /marvel_catalog_v1
{
  "settings": {
    "number_of_shards": 1,
    "number_of_replicas": 1,
    "analysis": {
      "filter": {
        "marvel_synonyms": {
          "type": "synonym_graph",
          "synonyms": [
            "cap, captain america",
            "spidey, spider-man, spiderman",
            "im, iron man",
            "mcu, marvel cinematic universe"
          ]
        },
        "autocomplete_filter": {
          "type": "edge_ngram",
          "min_gram": 3,
          "max_gram": 15
        }
      },
      "analyzer": {
        "marvel_text": {
          "tokenizer": "standard",
          "filter": ["lowercase", "asciifolding", "marvel_synonyms"]
        },
        "marvel_ngram": {
          "tokenizer": "standard",
          "filter": ["lowercase", "asciifolding", "autocomplete_filter"]
        }
      }
    }
  },
  "mappings": {
    "properties": {
      "doc_id":      { "type": "keyword" },
      "doc_type":    { "type": "keyword" },
      "title":       { "type": "text", "analyzer": "marvel_text", "fields": { "ngram": { "type": "text", "analyzer": "marvel_ngram" }, "kw": { "type": "keyword" } } },
      "actors":      { "type": "text", "analyzer": "marvel_text", "fields": { "ngram": { "type": "text", "analyzer": "marvel_ngram" } } },
      "characters":  { "type": "text", "analyzer": "marvel_text", "fields": { "ngram": { "type": "text", "analyzer": "marvel_ngram" } } },
      "plot":        { "type": "text", "analyzer": "marvel_text" },
      "document":    { "type": "text", "analyzer": "marvel_text" },
      "year":        { "type": "integer" },
      "universe":    { "type": "keyword" },
      "mcu_phase":   { "type": "keyword" },
      "is_mcu_canon":{ "type": "boolean" },
      "imdb_rating": { "type": "float" }
    }
  }
}
```

---

### Recipe 3: Qdrant Collection Setup & Payload Indexes
```python
from qdrant_client import QdrantClient, models

client = QdrantClient(url="http://qdrant.rag-data.svc.cluster.local:6333")
client.recreate_collection(
    collection_name="marvel_catalog_v1",
    vectors_config=models.VectorParams(size=768, distance=models.Distance.COSINE),
)
for field, schema in [
    ("year", models.PayloadSchemaType.INTEGER),
    ("universe", models.PayloadSchemaType.KEYWORD),
    ("mcu_phase", models.PayloadSchemaType.KEYWORD),
    ("doc_type", models.PayloadSchemaType.KEYWORD),
    ("is_mcu_canon", models.PayloadSchemaType.BOOL),
]:
    client.create_payload_index("marvel_catalog_v1", field_name=field, field_schema=schema)
```

---

### Recipe 4: Terraform — Provision AWS VPC, EKS, and Amazon ECR
`infra/terraform/ecr.tf` (excerpt):
```hcl
locals {
  repos = toset(["marvel-rag/api", "marvel-rag/ingestor"])
}

resource "aws_ecr_repository" "rag" {
  for_each             = local.repos
  name                 = each.value
  image_tag_mutability = "IMMUTABLE"

  image_scanning_configuration {
    scan_on_push = true
  }
}

resource "aws_ecr_lifecycle_policy" "rag" {
  for_each   = aws_ecr_repository.rag
  repository = each.value.name
  policy = jsonencode({
    rules = [{
      rulePriority = 1
      description  = "Expire untagged images after 7 days"
      selection = {
        tagStatus   = "untagged"
        countType   = "sinceImagePushed"
        countUnit   = "days"
        countNumber = 7
      }
      action = { type = "expire" }
    }]
  })
}
```
Run Terraform:
```bash
cd infra/terraform
terraform init
terraform plan -out=tfplan
terraform apply tfplan
aws eks update-kubeconfig --name marvel-rag-eks --region us-east-1
```

---

### Recipe 5: Helm Chart Templates (`charts/marvel-rag/`)

`charts/marvel-rag/Chart.yaml`:
```yaml
apiVersion: v2
name: marvel-rag
description: Marvel CSV RAG Pipeline (LangChain + Qdrant + OpenSearch + Kafka + Ollama)
type: application
version: 0.1.0
appVersion: "1.0.0"
```

`charts/marvel-rag/templates/deployment-api.yaml` (key sections showing OTel, Prometheus, Redis, Qdrant, OpenSearch, Ollama wiring):
```yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: {{ include "marvel-rag.fullname" . }}-api
  labels:
    app: rag-api
spec:
  replicas: {{ .Values.api.replicas }}
  selector:
    matchLabels:
      app: rag-api
  template:
    metadata:
      labels:
        app: rag-api
    spec:
      containers:
        - name: api
          image: "{{ .Values.api.image.repository }}:{{ .Values.api.image.tag }}"
          ports:
            - name: http
              containerPort: 8000
          env:
            - name: OLLAMA_BASE_URL
              value: {{ .Values.ollama.url | quote }}
            - name: OLLAMA_EMBED_MODEL
              value: "nomic-embed-text"
            - name: OLLAMA_CHAT_MODEL
              value: "qwen3.5:4b"
            - name: QDRANT_URL
              value: {{ .Values.qdrant.url | quote }}
            - name: OPENSEARCH_URL
              value: {{ .Values.opensearch.url | quote }}
            - name: REDIS_URL
              value: {{ .Values.redis.url | quote }}
            - name: KAFKA_BOOTSTRAP_SERVERS
              value: {{ .Values.kafka.bootstrapServers | quote }}
            - name: OTEL_EXPORTER_OTLP_ENDPOINT
              value: {{ .Values.otel.collectorEndpoint | quote }}
            - name: OTEL_SERVICE_NAME
              value: "marvel-rag-api"
          readinessProbe:
            httpGet:
              path: /readyz
              port: http
            initialDelaySeconds: 10
            periodSeconds: 10
          livenessProbe:
            httpGet:
              path: /healthz
              port: http
            initialDelaySeconds: 15
            periodSeconds: 20
          resources:
            {{- toYaml .Values.api.resources | nindent 12 }}
```

`charts/marvel-rag/templates/ingress.yaml` (AWS ALB Load Balancer with SSE streaming support):
```yaml
apiVersion: networking.k8s.io/v1
kind: Ingress
metadata:
  name: {{ include "marvel-rag.fullname" . }}-ingress
  annotations:
    kubernetes.io/ingress.class: alb
    alb.ingress.kubernetes.io/scheme: internet-facing
    alb.ingress.kubernetes.io/target-type: ip
    alb.ingress.kubernetes.io/load-balancer-attributes: idle_timeout.timeout_seconds=120
    alb.ingress.kubernetes.io/healthcheck-path: /healthz
spec:
  rules:
    - host: {{ .Values.ingress.host }}
      http:
        paths:
          - path: /
            pathType: Prefix
            backend:
              service:
                name: {{ include "marvel-rag.fullname" . }}-api
                port:
                  number: 8000
```

`charts/marvel-rag/templates/servicemonitor.yaml`:
```yaml
apiVersion: monitoring.coreos.com/v1
kind: ServiceMonitor
metadata:
  name: {{ include "marvel-rag.fullname" . }}-api
  labels:
    release: kube-prometheus-stack
spec:
  selector:
    matchLabels:
      app: rag-api
  endpoints:
    - port: http
      path: /metrics
      interval: 15s
```

Render & validate locally with `helm template`:
```bash
helm lint charts/marvel-rag -f charts/marvel-rag/values-prod.yaml
helm template marvel-rag charts/marvel-rag -f charts/marvel-rag/values-prod.yaml | kubeconform -strict -ignore-missing-schemas -
```

---

### Recipe 6: Deploy Platform Dependencies & Application
```bash
# 1. Data & Messaging namespace
kubectl create namespace rag-data
helm install qdrant qdrant/qdrant -n rag-data --set persistence.size=10Gi
helm install opensearch opensearch/opensearch -n rag-data --set singleNode=true # 3 nodes in prod
helm install redis bitnami/redis -n rag-data --set architecture=standalone     # replication in prod
helm install strimzi strimzi/strimzi-kafka-operator -n rag-data
# Apply Kafka KRaft CR + topics (rag.csv.raw, rag.docs.normalized, rag.docs.indexed, rag.dlq)

# 2. Observability namespace
kubectl create namespace rag-obs
helm install kube-prometheus-stack prometheus-community/kube-prometheus-stack -n rag-obs \
  --set prometheus.prometheusSpec.enableFeatures={exemplar-storage}
helm install jaeger jaegertracing/jaeger -n rag-obs
helm install otel-collector open-telemetry/opentelemetry-collector -n rag-obs -f infra/observability/otel-collector-values.yaml

# 3. Application namespace
kubectl create namespace rag-app
helm upgrade --install marvel-rag charts/marvel-rag -n rag-app -f charts/marvel-rag/values-prod.yaml
```

---

### Recipe 7: CI/CD Workflow (`.github/workflows/ci-cd.yaml`)
```yaml
name: RAG Pipeline CI/CD
on:
  pull_request:
  push:
    branches: [main]

permissions:
  id-token: write
  contents: read

jobs:
  test-and-validate:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with: { python-version: "3.12" }
      - name: Validate CSV dataset schema
        run: python -m pytest tests/test_csv_schema.py tests/test_typo_tolerance.py
      - name: Lint & render Helm templates
        run: |
          helm lint charts/marvel-rag
          helm template marvel-rag charts/marvel-rag > /tmp/rendered.yaml

  build-push-deploy:
    needs: test-and-validate
    if: github.ref == 'refs/heads/main'
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: aws-actions/configure-aws-credentials@v4
        with:
          role-to-assume: ${{ secrets.AWS_OIDC_ROLE_ARN }}
          aws-region: us-east-1
      - uses: aws-actions/amazon-ecr-login@v2
        id: login-ecr
      - name: Build & Push API + Ingestor to ECR
        env:
          REGISTRY: ${{ steps.login-ecr.outputs.registry }}
          TAG: sha-${{ github.sha }}
        run: |
          docker build -t $REGISTRY/marvel-rag/api:$TAG -f app/Dockerfile --target api .
          docker push $REGISTRY/marvel-rag/api:$TAG
          docker build -t $REGISTRY/marvel-rag/ingestor:$TAG -f app/Dockerfile --target ingestor .
          docker push $REGISTRY/marvel-rag/ingestor:$TAG
      - name: Helm Deploy to EKS
        run: |
          aws eks update-kubeconfig --name marvel-rag-eks --region us-east-1
          helm upgrade --install marvel-rag charts/marvel-rag -n rag-app \
            -f charts/marvel-rag/values-prod.yaml \
            --set api.image.tag=sha-${{ github.sha }} \
            --set ingestor.image.tag=sha-${{ github.sha }} \
            --atomic --timeout 10m
```

---

### Recipe 8: Verification & Typo-Tolerance Smoke Tests
1. **Trigger ingestion & check Kafka lag:**
   - Run the seed Job -> confirm `rag.docs.indexed` emits ~322 docs (`title_overview` + `cast_roster`) and `kafka_consumergroup_lag == 0`.
2. **Typo-tolerance check:**
   - Query `"Who played Cyrus Maldro in Captian Amreica 1944?"`
   - Expected flow: Redis miss -> OpenSearch `fuzziness: AUTO` matches `Captain America` + `Cyrus Maldor` -> Qdrant matches `1944 Captain America` -> RRF surfaces both `title_overview` and `cast_roster` -> `qwen3.5:4b` answers `Lionel Atwill` with citation `[Captain America (1944)]`.
3. **Trace & Metrics check:**
   - Open **Grafana** -> check `rag_request_duration_seconds` p95 and click an exemplar -> confirm **Jaeger** displays the full trace tree (`rag.cache.lookup` -> `rag.embed.ollama` -> `rag.retrieve.qdrant` || `rag.retrieve.opensearch` -> `rag.fusion.rrf` -> `rag.generate.ollama`).
4. **Cache check:**
   - Re-run the exact same query -> `rag_cache_requests_total{result="hit"}` increments, latency drops from seconds to `<15ms`, and Ollama is not called.

---

## 6. Operational Guardrails & Failure Playbook

| Failure Mode | Symptom | Automated Mitigation |
|---|---|---|
| Ollama `qwen3.5:4b` OOM / Cold Start | High TTFT (`>10s`) or 502 from ALB | Keep `ollama` StatefulSet `replicas >= 1` with PVC preloaded + startupProbe calling `/api/tags`; set ALB idle timeout `120s`. |
| Ollama Embedding Bottleneck during Re-index | `rag.docs.normalized` lag climbing | Kafka consumer `max.poll.records=16`, backoff retry, dead-letter to `rag.dlq` after 3 attempts. |
| Stale Answers After CSV Update | Users get old box-office/rating values | `rag.docs.indexed` event bumps `dataset_version` key in Redis, invalidating `resp:*` lookups immediately. |
| Bad Helm Release in CD | Readiness probes fail on `rag-api` | `helm upgrade --atomic` auto-rolls back to last healthy revision. |
