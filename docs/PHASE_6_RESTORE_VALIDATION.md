# Phase 6 — Isolated Disaster Recovery and Restore Validation

Validation window: 2026-12-29 15:30–16:00 IST (2026-12-29T10:00–10:30Z).
Backup directory: `$env:USERPROFILE\marvel-encyclopedia-backups` (outside the repository).
Scope: service-level restore validation for Kafka, Qdrant, OpenSearch, Redis, Prometheus, Grafana, and an Ollama backup-architecture assessment.

**Safety posture:** all tests used newly created, uniquely named Docker volumes and temporary containers. No production volume was deleted, overwritten, extracted into, reset, or pruned. The existing `marvel-encyclopedia` Compose stack was never stopped or restarted as part of restore testing.

## Status definitions

- **PASS** — service started from restored data and recovered data was verified usable.
- **PARTIAL** — some checks passed, but full recovery usability was not demonstrated.
- **FAIL** — restore or data verification failed.
- **NOT TESTED** — no meaningful service-level test performed.
- **NOT APPLICABLE** — service-level restore from the Docker volume is not the correct recovery model (reason documented).

## Summary results

| Service | Image / version | Archive | Isolated volume | Status | Key evidence |
| --- | --- | --- | --- | --- | --- |
| Kafka | `apache/kafka:3.9.0` | `kafka_data_persistent.tar.gz` | `marvel-restore-validate-20261229-155030-kafka` | **PASS** | `meta.properties` cluster/node IDs matched; broker started; all 5 expected topics listed; `rag.docs.indexed` metadata and broker API verified. |
| Qdrant | `qdrant/qdrant:v1.12.5` | `qdrant_data.tar.gz` | `marvel-restore-validate-20261229-155030-qdrant` | **PASS** | `/healthz` passed; `marvel_catalog_v1` loaded; 276 points; read-only scroll returned stored payload. |
| OpenSearch | `opensearchproject/opensearch:2.18.0` | `opensearch_data.tar.gz` | `marvel-restore-validate-20261229-155030-opensearch` | **PASS** | cluster health green; `marvel_catalog_v1` with 276 docs; read-only `match_all` search returned a stored document. |
| Redis | `redis:7.4-alpine` (7.4.12) | `redis_data.tar.gz` | `marvel-restore-validate-20261229-155030-redis` | **PASS** | RDB loaded (12 keys, 1 expired at load); `PONG`; `dataset:version=v-afa1c6a12089`; 9 `emb:nomic:*` keys. |
| Prometheus | `prom/prometheus:v2.55.1` | `prometheus_data.tar.gz` | `marvel-restore-validate-20261229-155030-prometheus`; fresh live-scrape volume `marvel-prom-restore-live-20261229-230913-prometheus` | **PASS** | TSDB/WAL replayed; `/-/ready` 200; 295 metric names; historical `up` series available with 7 hourly samples across 5 jobs. Follow-up live-scrape validation on an isolated network: all 5 targets `UP`, instant `up` returned `1` for all 5 jobs, 5 consecutive fresh scrape cycles succeeded at 10s intervals, and historical data remained queryable. See [Prometheus isolated live-scrape validation](#prometheus-isolated-live-scrape-validation-2026-12-29). |
| Grafana | `grafana/grafana:11.3.1` | `grafana_data.tar.gz` | `marvel-restore-validate-20261229-155030-grafana` | **PASS** | `/api/health` database `ok`; SQLite DB contained 1 dashboard (`Marvel RAG`), 2 data sources (`prometheus`, `jaeger`), and 1 user. Temporary test admin password was generated and never recorded. |
| Ollama | Host Ollama application (`ollama.exe`), not Compose service | `ollama_data.tar.gz` (empty) | none — empty archive, no volume created | **NOT APPLICABLE** (Docker-volume restore) / **NOT TESTED** (host model restore) | Archive contains only `./`; host models are under `%USERPROFILE%\.ollama\models` (~16.3 GB across 29 blobs); no model backup/restore was performed. |

Overall outcome (after the Prometheus follow-up run): 6 PASS, 0 PARTIAL, 0 FAIL, 1 NOT TESTED (Ollama host model recovery; intentionally deferred), 1 NOT APPLICABLE (Ollama Docker-volume restore). Service-level restore is validated; see [Workstream 3 — Isolated API-level recovery validation](#workstream-3--isolated-api-level-recovery-validation-2026-12-29) for the subsequent application-level proof.

> Correction to the initial 15:30 run inventory: no isolated volume `marvel-restore-validate-20261229-155030-ollama` was ever created (the empty Ollama archive was not extracted). Six service volumes from that run exist and were preserved.

## Preflight inventory and integrity

Preflight was executed before any restore. Production volume names were recorded read-only: `marvel-encyclopedia_kafka_data`, `marvel-encyclopedia_qdrant_data`, `marvel-encyclopedia_opensearch_data`, `marvel-encyclopedia_redis_data`, `marvel-encyclopedia_prometheus_data`, `marvel-encyclopedia_grafana_data`, `marvel-encyclopedia_ollama_data`. Existing restore-test volumes from earlier attempts were left intact.

Disk space: ~43.5 GB free on `C:`. Memory: ~16.5 GB total, ~2.5 GB free at preflight. Docker images ~10.92 GB, local volumes ~3.147 GB.

| Archive | Bytes | Modified (IST) | `tar -tzf` | Entries | SHA-256 |
| --- | ---: | --- | --- | ---: | --- |
| `kafka_data_persistent.tar.gz` | 1,961,580 | 2026-12-29 15:37:48 | OK | 345 | `e23dcc18d5a314ed1c9821b1c5659d874f95aaf84b20a987c0053eb197ee378a` |
| `qdrant_data.tar.gz` | 10,900,928 | 2026-12-29 15:14:08 | OK | 403 | `57d35aad0a3f3d7ccf360fa80a56cd096ac9c91db471ee4f426fff40e61ebcc9` |
| `opensearch_data.tar.gz` | 455,136 | 2026-12-29 15:14:56 | OK | 122 | `12cbbffa679ba9e4796d15d58510403cacaa94c7d40189da27b28c77366dfe8e` |
| `redis_data.tar.gz` | 82,135 | 2026-12-29 15:14:57 | OK | 2 | `0e08448cc03496b049c4c771d00ca608dcc3c48e89e7928d2a0fb3c7b1432c8e` |
| `prometheus_data.tar.gz` | 2,139,508 | 2026-12-29 15:14:59 | OK | 35 | `44f4184bd49577d6ed893b1be6014613503b0218b53bf1e5d0afc08e30851ed4` |
| `grafana_data.tar.gz` | 9,020,682 | 2026-12-29 15:15:00 | OK | 46 | `0398b251d68e755484e66e9b877a124d347fb39cb2cd27430f293c00889c6f3b` |
| `ollama_data.tar.gz` | 87 | 2026-12-29 15:15:09 | OK (empty) | 1 | `3f7cb3c5fce8dcc4424478dd8425f4b2b5ea6d87a30b36e03164aca5e253cd73` |
| `kafka_data.tar.gz` (obsolete, unused) | 93 | 2026-12-29 15:14:57 | OK (empty) | 1 | `3c8d0dbc8f5ee6f01b8ab1429e9239295534450828cfdf824512c98dba550dda` |

Configuration/version mismatches checked: Compose `kafka` now sets `KAFKA_LOG_DIRS=/var/lib/kafka/data`, matching the volume mount; `meta.properties` confirms `cluster.id=MkU3OEVBNTcwNTJENDM2Qk`, `directory.id=4nIrGSJyjzIgIZvOZAu8oQ`, `node.id=1`. Test containers used the same image tags as production, with loopback-only host ports and no attachment to the production Compose network.

## Commands and evidence by service

All extraction commands used the pattern:

```powershell
docker volume create <isolated_volume>
docker run --rm -v "<isolated_volume>:/data" -v "$env:USERPROFILE\marvel-encyclopedia-backups:/backup:ro" alpine sh -c "cd /data && tar -xzf /backup/<archive> && ..."
```

Temporary containers were named `marvel-restore-validate-<service>-20261229-155030`, started without `--network marvel-encyclopedia_default`, and removed (`docker stop`, `docker rm`) after each test. Isolated volumes were kept for inspection.

### Kafka (PASS)

- Extracted `kafka_data_persistent.tar.gz` into `marvel-restore-validate-20261229-155030-kafka`; 345 entries, including `meta.properties` and `__cluster_metadata-0`.
- `meta.properties`: `cluster.id=MkU3OEVBNTcwNTJENDM2Qk`, `directory.id=4nIrGSJyjzIgIZvOZAu8oQ`, `node.id=1`, `version=1`.
- Started `apache/kafka:3.9.0` with KRaft `KAFKA_NODE_ID=1`, `KAFKA_PROCESS_ROLES=broker,controller`, `KAFKA_LOG_DIRS=/var/lib/kafka/data`, `KAFKA_CONTROLLER_QUORUM_VOTERS=1@localhost:9093`, `CLUSTER_ID=MkU3OEVBNTcwNTJENDM2Qk`; no host port published and no production network attached.
- Logs: `[KafkaRaftServer nodeId=1] Kafka Server started` (2026-12-29T10:21:16Z); `BrokerServer id=1` transitioned from `RECOVERY` to `RUNNING`.
- `kafka-topics.sh --list` returned `__consumer_offsets`, `rag.csv.raw`, `rag.dlq`, `rag.docs.indexed`, `rag.docs.normalized`.
- `kafka-topics.sh --describe --topic rag.docs.indexed`: `TopicId=qvX7Bj_yQNiO_WOI-Sqlew`, `PartitionCount=1`, `ReplicationFactor=1`, `Leader: 1`, `Isr: 1`; `kafka-broker-api-versions.sh` confirmed broker id 1 responding.
- No replacement topics were created.

### Qdrant (PASS)

- Extracted `qdrant_data.tar.gz` into `marvel-restore-validate-20261229-155030-qdrant`; recovered `collections/marvel_catalog_v1`, `config.json`, `version.info`, shard segments, aliases, and `raft_state.json`.
- Started `qdrant/qdrant:v1.12.5` with only `/qdrant/storage` mounted; no host port published.
- Logs: `Recovered collection marvel_catalog_v1: 1/1 (100%)`.
- `GET /healthz`: `healthz check passed`.
- `GET /collections`: `marvel_catalog_v1`.
- `GET /collections/marvel_catalog_v1`: `points_count=276`, `segments_count=8`, `indexed_vectors_count=0`.
- Read-only `POST /collections/marvel_catalog_v1/points/scroll` with `limit=1` returned point `00acd52f-5029-1e30-e324-a448c3115787` with payload `{"title":"Fantastic Four"}`. No points were written.

### OpenSearch (PASS)

- Extracted `opensearch_data.tar.gz` into `marvel-restore-validate-20261229-155030-opensearch`; recovered `nodes/0/_state` and Lucene index data.
- Started `opensearchproject/opensearch:2.18.0` single-node with `DISABLE_SECURITY_PLUGIN=true` (matching local Compose), `OPENSEARCH_JAVA_OPTS=-Xms512m -Xmx512m`, `bootstrap.memory_lock=true`, loopback-only port `127.0.0.1:19200:9200`.
- `GET /_cluster/health`: `green`, 1 node, 4 active primary shards, `active_shards_percent_as_number=100.0`.
- `GET /_cat/indices`: `marvel_catalog_v1` `docs.count=276`, `store.size=690.2kb` (plus 2 system indices).
- Read-only `POST /marvel_catalog_v1/_search` with `match_all` returned `hits.total.value=276` and a stored document `The Guardians of the Galaxy Holiday Special`.

### Redis (PASS)

- Original Redis persistence inspected read-only with `CONFIG GET`: `appendonly=no`, `save=3600 1 300 100 60 10000`, `dbfilename=dump.rdb`, `dir=/data`; production `/data` contains `dump.rdb` (RDB only).
- Extracted `redis_data.tar.gz` into `marvel-restore-validate-20261229-155030-redis` (`dump.rdb`, 94,704 bytes).
- Started `redis:7.4-alpine` with `--appendonly no --dir /data --dbfilename dump.rdb`, loopback-only port `127.0.0.1:16379:6379`.
- Startup log: `Done loading RDB, keys loaded: 12, keys expired: 1. DB loaded from disk: 0.002 seconds`.
- `PING` -> `PONG`; `INFO keyspace` -> `db0:keys=12,expires=11`.
- Read-only checks: `TYPE dataset:version` -> `string`; `GET dataset:version` -> `v-afa1c6a12089`; 9 keys matching `emb:nomic:*`. No keys were flushed or modified.

### Prometheus (PASS after follow-up live-scrape validation)

Initial TSDB restore check (2026-12-29 15:30 IST) was **PARTIAL**: historical data was readable, but a fresh instant `up` query returned `0` because the isolated instance tried to scrape production service names, which did not resolve on its isolated network.

- Original image `prom/prometheus:v2.55.1`, config mounted from `infra/observability/prometheus.yml`, command `--config.file=/etc/prometheus/prometheus.yml --enable-feature=exemplar-storage --storage.tsdb.path=/prometheus`.
- Extracted `prometheus_data.tar.gz` into `marvel-restore-validate-20261229-155030-prometheus`: 4 TSDB blocks with `meta.json`, `chunks_head`, `wal`, `queries.active`.
- Started `prom/prometheus:v2.55.1` with the same config and flags, loopback-only port `127.0.0.1:19090:9090`.
- Logs: mappable chunks replay completed, WAL segments 3–6 loaded, `TSDB started`, `Server is ready to receive web requests`.
- `GET /-/ready`: `200 Prometheus Server is Ready.`
- `GET /api/v1/label/__name__/values`: 295 metric names (including `up`, `app_info`, `collections_total`).
- `GET /api/v1/query_range?query=up&start=2026-12-28T00:00:00Z&end=2026-12-29T12:00:00Z&step=3600s`: `success`, 5 series (`kafka`, `otel-collector`, `qdrant`, etc.), 7 hourly samples each from `1798480800` to `1798534800`.
- Historic instant `GET /api/v1/query?query=up{job="kafka"}&time=1798534800`: value `1` for `instance="kafka-exporter:9308"`.
- New instant scrape without `time` returned `0`, because the isolated Prometheus attempted to scrape production service names that are not resolvable on its isolated network. Historical archived data is usable; isolated scrape parity was not demonstrated in that run, so status was PARTIAL.
- Follow-up live-scrape validation on 2026-12-29 23:09–23:42 IST (17:39–18:12Z) made all five targets `UP` and proved fresh scrapes. See the next section. Status is now **PASS**.

### Grafana (PASS)

- Original image `grafana/grafana:11.3.1`; provisioning/dashboard bind mounts are host files, so only `/var/lib/grafana` is in the archive.
- Extracted `grafana_data.tar.gz` into `marvel-restore-validate-20261229-155030-grafana`: `grafana.db` (1,052,672 bytes), `plugins`, `pdf`, `csv`, `png`, `dashboards`.
- Started `grafana/grafana:11.3.1` with a freshly generated, non-recorded temporary `GF_SECURITY_ADMIN_PASSWORD`, `GF_AUTH_ANONYMOUS_ENABLED=false`, `GF_USERS_ALLOW_SIGN_UP=false`, loopback-only port `127.0.0.1:13002:3000`. No production Grafana user, password, or config was touched.
- `GET /api/health`: `200`, `database: "ok"`, `version: "11.3.1"`.
- Read-only SQLite inspection of restored `grafana.db`: 1 dashboard (`uid=cg8nqrvk1eayoe`, title `Marvel RAG`), 2 data sources (`prometheus`, `jaeger`), 1 user. No credentials were read or logged.

### Ollama (NOT APPLICABLE for Docker-volume restore; NOT TESTED for host model restore)

- `ollama_data.tar.gz` (87 bytes) contains only `./` — it is an empty Docker volume archive and contains no model data. `kafka_data.tar.gz` is similarly empty and must not be used.
- Host processes: `ollama.exe` and `ollama app.exe` under `C:\Users\Madhav\AppData\Local\Programs\Ollama\`.
- Docker: no Ollama container is running or exists (`docker ps -a --filter ancestor=ollama/ollama` empty); the Compose `ollama` service has profile `local-ollama` and is not started by default.
- Compose API/ingestor use `OLLAMA_BASE_URL=http://host.docker.internal:11434` with models `nomic-embed-text` (embedding) and `qwen3.5:4b` (chat).
- Host model store: `%USERPROFILE%\.ollama\models`, with 4 manifests (`gemma4:12b`, `nomic-embed-text:latest`, `qwen2.5-coder:7b`, `qwen3.5:4b`) and 29 blob files totaling ~16.3 GB. `GET http://127.0.0.1:11434/api/tags` confirms `nomic-embed-text:latest` (274 MB), `qwen3.5:4b` (3.32 GB), `qwen3.5:4b-fast` (3.32 GB), `gemma4:12b` (8.02 GB), `qwen2.5-coder:7b` (4.68 GB).
- Conclusion: the Compose `ollama_data` volume is unused in this deployment. A real disaster-recovery plan must back up `%USERPROFILE%\.ollama\models` (or re-pull the two required models) and verify `http://host.docker.internal:11434`; no host-model backup or restore was performed here.

## End-to-end production check after isolated tests

- `docker compose ps`: all 12 production services running; `kafka`, `opensearch`, `qdrant`, `rag-api`, and `redis` healthy.
- `GET http://127.0.0.1:8001/readyz`: `{"status":"ready","dependencies":{"redis":true,"qdrant":true,"opensearch":true,"ollama":true}}`.
- `python scripts/smoke_test.py` passed: `/readyz`, ingestion trigger (`dataset_version=v-afa1c6a12089`, `queued_docs=276`), Qdrant 276 points, OpenSearch 276 docs, Lionel Atwill answer, cache miss then cache hit, Prometheus metrics, and 5 Jaeger traces. `typo_corrected=false` remains an unresolved product-level behavior.
- No temporary restore containers remained; all isolated volumes were retained.

## Prometheus isolated live-scrape validation (2026-12-29)

Validation window: 2026-12-29 23:09–23:42 IST (2026-12-29T17:39–17:42Z).
Result: **PASS** — a Prometheus instance started from `prometheus_data.tar.gz` performed fresh scrapes of all five configured jobs on an isolated network and kept historical data queryable.

### Setup and isolation

- Archive `prometheus_data.tar.gz` re-verified before extraction: 2,139,508 bytes, 35 entries, SHA-256 `44f4184bd49577d6ed893b1be6014613503b0218b53bf1e5d0afc08e30851ed4` (matches the table above).
- Isolated network: `marvel-prom-restore-net-20261229-230913` (created for this test, removed after test).
- Fresh isolated volume: `marvel-prom-restore-live-20261229-230913-prometheus` (created 2026-12-29T17:39:14Z; preserved after test). The archive was extracted into this volume only. The production volume `marvel-encyclopedia_prometheus_data` was not mounted, changed, or touched.
- Temporary containers (all named `restore-prom-20261229-230913-*`, all removed after test):
  - `-prometheus`: `prom/prometheus:v2.55.1`, restored volume mounted read-write at `/prometheus`, fresh temp config mounted read-only at `/etc/prometheus/prometheus.yml`, flags `--config.file=/etc/prometheus/prometheus.yml --enable-feature=exemplar-storage --storage.tsdb.path=/prometheus`, loopback-only `127.0.0.1:19091:9090`.
  - `-rag-api`: `marvel-rag-api:dev` (network alias `marvel-rag-api`, no dependency connectivity to production) — target `marvel-rag-api:8000/metrics`.
  - `-qdrant`: `qdrant/qdrant:v1.12.5` (alias `qdrant`, no volume) — target `qdrant:6333/metrics`.
  - `-redis` + `-redis-exporter`: `redis:7.4-alpine` (alias `redis-test`, no volume) + `oliver006/redis_exporter:v1.66.0` (alias `redis-exporter`, `REDIS_ADDR=redis://redis-test:6379`) — target `redis-exporter:9121/metrics`.
  - `-kafka` + `-kafka-exporter`: `apache/kafka:3.9.0` (alias `kafka-test`, ephemeral container-layer storage only, no volume) + `danielqsj/kafka-exporter:v1.8.0` (alias `kafka-exporter`, `--kafka.server=kafka-test:9092`) — target `kafka-exporter:9308/metrics`.
  - `-otel`: `otel/opentelemetry-collector:0.114.0` (alias `otel-collector`) with a fresh copy of `infra/observability/otel-collector-config.yaml` — target `otel-collector:8888/metrics`.
- Temporary Prometheus config was a fresh copy of `infra/observability/prometheus.yml` with the same five job names (`marvel-rag-api`, `qdrant`, `redis`, `kafka`, `otel-collector`) and targets resolvable only on the isolated network (`marvel-rag-api:8000`, `qdrant:6333`, `redis-exporter:9121`, `kafka-exporter:9308`, `otel-collector:8888`). Scrape interval `10s`.
- No temporary container joined `marvel-encyclopedia_default` or any production network. After the test, the 12 production Compose containers were still only on `marvel-encyclopedia_default`; production Prometheus stayed running with its original mounts. No production data volume was used and no archive was modified.

### Test results

| Check | Timestamp (UTC) | Actual (sanitized) | Status |
| --- | --- | --- | --- |
| Restored TSDB/WAL startup | 17:40:40 | `WAL replay completed`, `TSDB started`, `Loading configuration file filename=/etc/prometheus/prometheus.yml`, `Server is ready to receive web requests.` | **PASS** |
| `GET /-/ready` | 17:41:40 and 17:42:29 | HTTP `200` | **PASS** |
| `/api/v1/targets` health | 17:41:40 and 17:42:24–27 | All 5 targets `up`: `marvel-rag-api` `http://marvel-rag-api:8000/metrics`, `qdrant` `http://qdrant:6333/metrics`, `redis` `http://redis-exporter:9121/metrics`, `kafka` `http://kafka-exporter:9308/metrics`, `otel-collector` `http://otel-collector:8888/metrics`; no `lastError`; scrape duration `0.0023`–`0.0204 s` | **PASS** |
| Fresh instant `up` query | 17:41:40 | `status=success`; `up=1` for all 5 series: `marvel-rag-api`/`marvel-rag-api:8000`, `qdrant`/`qdrant:6333`, `redis`/`redis-exporter:9121`, `kafka`/`kafka-exporter:9308`, `otel-collector`/`otel-collector:8888` | **PASS** |
| Consecutive fresh scrape cycles | 17:41:44–17:42:24 | `query_range(up, step=10s)` returned 5 fresh samples for each of the 5 jobs at `17:41:44`, `17:41:54`, `17:42:04`, `17:42:14`, `17:42:24` UTC (all value `1`); all timestamps are after restore startup at 17:40:40 | **PASS** |
| Historical TSDB queryable | 17:41:40 | `query_range(up, 2026-12-28T00:00:00Z..2026-12-29T12:00:00Z, step=3600s)`: `status=success`, 5 series, 7 hourly samples each, value `1`; historical `marvel-rag-api` series keeps original `instance="rag-api:8000"`; `__name__` label count 295 | **PASS** |

Harness notes: the first start attempts for the temporary Prometheus and OTel containers failed because Git Bash converted the `:/etc/...` mount paths; the containers were recreated with `MSYS2_ARG_CONV_EXCL='*'`. The Kafka exporter exited once before Kafka became ready and was started again after the broker was healthy. Neither issue involved production services. The temporary OTel collector logged `lookup jaeger: no such host` for its trace exporter because no Jaeger exists on the isolated network; its `/metrics` target still scraped `UP`.

### Cleanup and preservation

- Removed: the 8 temporary containers and the isolated network `marvel-prom-restore-net-20261229-230913`.
- Preserved: isolated volume `marvel-prom-restore-live-20261229-230913-prometheus`, all earlier restore-validation volumes, and all backup archives (backup directory unchanged).
- Production stack: all 12 services remained running, with only `marvel-encyclopedia_default` attached. Production Prometheus container and volume were not restarted, recreated, modified, or connected to the test network.

## Workstream 3 — Isolated API-level recovery validation (2026-12-29)

Validation window: 2026-12-29 16:08–16:45 IST (2026-12-29T10:38–11:15Z).
Overall API-level recovery status: **PASS** (all 8 planned tests PASS), with the explicit Ollama host-model limitation documented below.

### Recovery architecture and dependency map

Derived from `docker-compose.yml`, `app/common/config.py`, `app/api/main.py`, `app/rag/{chain,hybrid_retriever,qdrant_store,opensearch_store,cache}.py`, and `app/ingest/producer.py`:

| Dependency | Discovered via | Used at query time? | Recovery target |
| --- | --- | --- | --- |
| Qdrant | `QDRANT_URL` -> `Settings.qdrant_url` -> `QdrantStore` (`qdrant_client.QdrantClient`) | Yes — dense vector retrieval from `marvel_catalog_v1` (768-dim, 276 points) | `http://recovered-qdrant:6333` |
| OpenSearch | `OPENSEARCH_URL` -> `Settings.opensearch_url` -> `OpenSearchStore` (`opensearchpy.OpenSearch`) | Yes — fuzzy/n-gram search on `marvel_catalog_v1` (276 docs) | `http://recovered-opensearch:9200` |
| Redis | `REDIS_URL` -> `Settings.redis_url` -> `RedisCache` (`redis.asyncio.Redis.from_url`) | Yes — response cache, embedding cache, rate limit; `dataset:version` | `redis://recovered-redis:6379/0` |
| Kafka | `KAFKA_BOOTSTRAP_SERVERS` -> `Settings.kafka_bootstrap_servers` -> `publish_dataset` | No for queries; only `/api/v1/ingest/trigger` and ingestor | `recovered-kafka:9092` |
| Ollama embed | `OLLAMA_BASE_URL` + `OLLAMA_EMBED_MODEL` (`nomic-embed-text`) via `/api/embeddings` in `HybridMarvelRetriever._embed_query` | Yes — query embedding | `http://host.docker.internal:11434` (external host dependency) |
| Ollama chat | `OLLAMA_BASE_URL` + `OLLAMA_CHAT_MODEL` (`qwen3.5:4b`) via `ChatOllama` in `MarvelRAGService` | Yes — grounded answer generation | `http://host.docker.internal:11434` (external host dependency) |
| OTLP / Jaeger | `OTEL_EXPORTER_OTLP_ENDPOINT` | Optional telemetry only | left empty in recovery (no production telemetry target) |

API startup does **not** require the ingestion worker (`app.ingest.consumer`), and Kafka is not contacted during `/readyz` or `/api/v1/query`. The recovery environment nevertheless restored Kafka to prove topic/metadata availability for ingestion-dependent recovery.

### Fresh isolated recovery resources

- Network: `marvel-api-recovery-net-20261229-160801` (dedicated bridge, no route to `marvel-encyclopedia_default`; 0 containers after cleanup).
- Fresh volumes (none of the earlier `marvel-restore-validate-*` volumes were used):
  - `marvel-api-recovery-20261229-160801-kafka`
  - `marvel-api-recovery-20261229-160801-qdrant`
  - `marvel-api-recovery-20261229-160801-opensearch`
  - `marvel-api-recovery-20261229-160801-redis`
- Temporary containers (all removed after testing):
  - `marvel-api-recovery-20261229-160801-kafka` (`apache/kafka:3.9.0`, alias `recovered-kafka`, no published port)
  - `marvel-api-recovery-20261229-160801-qdrant` (`qdrant/qdrant:v1.12.5`, alias `recovered-qdrant`, no published port)
  - `marvel-api-recovery-20261229-160801-opensearch` (`opensearchproject/opensearch:2.18.0`, alias `recovered-opensearch`, loopback-only `127.0.0.1:19200:9200` for host read-only checks)
  - `marvel-api-recovery-20261229-160801-redis` (`redis:7.4-alpine` / 7.4.12, alias `recovered-redis`, no published port)
  - `marvel-api-recovery-20261229-160801-rag-api` (`marvel-rag-api:dev`, built from `app/Dockerfile` target `api`, alias `recovered-rag-api`, loopback-only `127.0.0.1:18001:8000`, `--add-host host.docker.internal:host-gateway`)

Fresh archive integrity / SHA-256 (verified with `tar -tzf` immediately before extraction):

| Archive | Bytes | Entries | SHA-256 |
| --- | ---: | ---: | --- |
| `kafka_data_persistent.tar.gz` | 1,961,580 | 345 | `e23dcc18d5a314ed1c9821b1c5659d874f95aaf84b20a987c0053eb197ee378a` |
| `qdrant_data.tar.gz` | 10,900,928 | 403 | `57d35aad0a3f3d7ccf360fa80a56cd096ac9c91db471ee4f426fff40e61ebcc9` |
| `opensearch_data.tar.gz` | 455,136 | 122 | `12cbbffa679ba9e4796d15d58510403cacaa94c7d40189da27b28c77366dfe8e` |
| `redis_data.tar.gz` | 82,135 | 2 | `0e08448cc03496b049c4c771d00ca608dcc3c48e89e7928d2a0fb3c7b1432c8e` |

Recovery API environment (secrets redacted; no `.env` or credentials used):

| Variable | Recovery value |
| --- | --- |
| `QDRANT_URL` | `http://recovered-qdrant:6333` |
| `OPENSEARCH_URL` | `http://recovered-opensearch:9200` |
| `REDIS_URL` | `redis://recovered-redis:6379/0` |
| `KAFKA_BOOTSTRAP_SERVERS` | `recovered-kafka:9092` |
| `OLLAMA_BASE_URL` | `http://host.docker.internal:11434` |
| `OLLAMA_EMBED_MODEL` | `nomic-embed-text` |
| `OLLAMA_CHAT_MODEL` | `qwen3.5:4b` |
| `OTEL_SERVICE_NAME` | `marvel-rag-api-recovery` |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | empty (no production telemetry) |

### Recovered dependency verification (before API start)

- **Kafka:** `meta.properties` preserved `cluster.id=MkU3OEVBNTcwNTJENDM2Qk`, `directory.id=4nIrGSJyjzIgIZvOZAu8oQ`, `node.id=1`; KRaft broker started and listed `__consumer_offsets`, `rag.csv.raw`, `rag.dlq`, `rag.docs.indexed`, `rag.docs.normalized`.
- **Qdrant:** `/healthz` passed; `marvel_catalog_v1` had 276 points and 8 segments; read-only scroll of `00acd52f-5029-1e30-e324-a448c3115787` (`doc_id=00acd52f50291e30e324a448c3115787`) returned `Fantastic Four` (2005) cast roster payload.
- **OpenSearch:** cluster `green`, 4/4 active shards; `marvel_catalog_v1` had 276 docs (690.2 kb); read-only search by `doc_id` returned the same `Fantastic Four` document with `dataset_version=v-afa1c6a12089`.
- **Redis:** `PING` -> `PONG`; `dataset:version=v-afa1c6a12089`; 9 `emb:nomic:*` keys; RDB-only persistence (`--appendonly no --dir /data --dbfilename dump.rdb`).

### API-level test results

| # | Test | Timestamp (IST) | Container / image | Endpoint / command | Expected | Actual (sanitized) | Status |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | API startup | 16:10 | `marvel-api-recovery-20261229-160801-rag-api` / `marvel-rag-api:dev` | `docker ps`; `docker logs` | Uvicorn healthy, no fatal dependency errors | `Up ... (healthy)`; `Started server process [1]`, `Application startup complete`, `GET /healthz -> 200 OK` | **PASS** |
| 2 | Readiness | 16:11 | same | `GET http://127.0.0.1:18001/readyz` | 200, all deps ready | `200 {"status":"ready","dependencies":{"redis":true,"qdrant":true,"opensearch":true,"ollama":true}}` | **PASS** |
| 3 | Existing document retrieval | 16:14 | same (using app `QdrantStore`/`OpenSearchStore` classes) | read-only `client.retrieve` and `client.get` by known IDs inside recovery API | Same recovered doc in both stores | Qdrant `doc_id=00acd52f50291e30e324a448c3115787`, `title=Fantastic Four`, `year=2005`, `doc_type=cast_roster`; OpenSearch same `_id`/`doc_id` and `dataset_version=v-afa1c6a12089` | **PASS** |
| 4 | Vector retrieval | 16:14 | same | `QdrantStore.search` with fresh `nomic-embed-text` vector for `Fantastic Four 2005 cast roster` | Recovered Qdrant vectors usable | top hit `00acd52f50291e30e324a448c3115787` (`Fantastic Four`, score `0.7992`, backend `qdrant`), followed by 2 more Fantastic Four docs | **PASS** |
| 5 | Search retrieval | 16:14 | same | `OpenSearchStore.search("Captain America 1944 Lionel Atwill")` | Recovered index usable | top hits `Captain America` (1944, `title_overview` and `cast_roster`), score `41.1823`, backend `opensearch`; cast roster contains `Lionel Atwill as Cyrus Maldor` | **PASS** |
| 6 | End-to-end grounded RAG query | 16:32 | same | `POST /api/v1/query` `{"query":"Who played Cyrus Maldor in Captain America (1944)? [recovery-c52823c8dd1f]","top_k":5}` | 200; citations from recovered stores; Ollama answer grounded in retrieved Lionel Atwill record | `200`; answer `In *Captain America* (1944), the character Cyrus Maldor was played by Lionel Atwill [1].`; `cache_hit=false`, `latency_ms=8503.91`; first citation `doc_id=9b187906cb32cae147a554cacccf0735`, `Captain America (1944)`, `cast_roster`, `source=qdrant,opensearch` | **PASS** |
| 7 | Cache behavior | 16:34 | same + `marvel-api-recovery-20261229-160801-redis` | repeat identical `POST /api/v1/query` | response cache hit from isolated Redis | `cache_hit=true`, `latency_ms=2.04`, identical answer and first citation `9b187906cb32cae147a554cacccf0735`; 1 `resp:*` key present in recovered Redis | **PASS** |
| 8 | Dependency failure isolation | 16:44 | same + `marvel-api-recovery-20261229-160801-qdrant` | `docker stop` recovered Qdrant -> `GET /readyz` -> `docker start` -> `GET /readyz` | degraded while dependency down; ready after restore | `503 {"status":"degraded","dependencies":{"redis":true,"qdrant":false,"opensearch":true,"ollama":true}}`; after restart `200 {"status":"ready",...}` | **PASS** |

### Isolation and Ollama limitation evidence

- `docker exec <recovery-api> sh -c 'for h in qdrant opensearch redis kafka rag-api; do getent hosts ...; done'` returned `NO_RESOLUTION` for all production Compose service names; recovery network contained only the 5 recovery containers (`marvel-api-recovery-net-20261229-160801`).
- Host Ollama was verified from the isolated network via `marvel-rag-api:dev` with `--add-host host.docker.internal:host-gateway`: `/api/tags` returned `nomic-embed-text:latest` and `qwen3.5:4b` (plus 3 other local models). No models were pulled or modified.
- This validates API recovery **with host Ollama available as an external model dependency**. It does **not** demonstrate independent recovery of Ollama model storage; no host model backup or restore was performed.

### Failed / partial tests and harness notes

- No API-level test failed. The read-only helper script used for tests 3–5 raised a `RuntimeError: Event loop is closed` during its final `RedisCache.close()` because it called `asyncio.run()` twice; this occurred after all assertions and printed evidence, and is a harness artifact, not an API error.

### Remaining risks

1. Host Ollama model storage (`%USERPROFILE%\.ollama\models`, ~16.3 GB) is still not backed up or independently restored; a host failure requires re-pulling `nomic-embed-text` and `qwen3.5:4b`.
2. Prometheus isolated scrape parity is validated (see [Prometheus isolated live-scrape validation](#prometheus-isolated-live-scrape-validation-2026-12-29)); the remaining limitation is that validation was not performed on a clean host.
3. Obsolete empty `kafka_data.tar.gz` remains in the backup directory; use `kafka_data_persistent.tar.gz`.
4. Backups remain on the same disk as production volumes; off-disk copies and scheduled consistent snapshots are still needed.
5. Grafana admin credential rotation was confirmed by the operator on 2026-12-29; the replacement credential was not inspected or recorded. The `typo_corrected=false` product behavior remains open.

### Observed recovery time (API-level run)

Archive verification/extraction for 4 services: ~10 s total; dependency startup and verification: ~45 s (Kafka ~20 s, OpenSearch ~30 s, Qdrant/Redis ~5 s); API startup: ~6 s; readiness and read-only checks: ~10 s; grounded RAG query (including host Ollama embedding + generation): `8503.91 ms`; cached repeat: `2.04 ms`. Total hands-on API-level recovery to first grounded answer: **~2 minutes** once host Ollama is available, excluding any model re-pull (~3.6 GB for the two required models).
