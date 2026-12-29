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
| Prometheus | `prom/prometheus:v2.55.1` | `prometheus_data.tar.gz` | `marvel-restore-validate-20261229-155030-prometheus` | **PARTIAL** | TSDB/WAL replayed; `/-/ready` 200; 295 metric names; historical `up{job="kafka"}` at 2026-12-28T10:00Z was `1` (7 hourly samples across 5 jobs). A live instant query after startup returned `0` because scrapes targeted production endpoints; full isolated scrape topology was not reproduced. |
| Grafana | `grafana/grafana:11.3.1` | `grafana_data.tar.gz` | `marvel-restore-validate-20261229-155030-grafana` | **PASS** | `/api/health` database `ok`; SQLite DB contained 1 dashboard (`Marvel RAG`), 2 data sources (`prometheus`, `jaeger`), and 1 user. Temporary test admin password was generated and never recorded. |
| Ollama | Host Ollama application (`ollama.exe`), not Compose service | `ollama_data.tar.gz` (empty) | `marvel-restore-validate-20261229-155030-ollama` (created only for inventory consistency) | **NOT APPLICABLE** (Docker-volume restore) / **NOT TESTED** (host model restore) | Archive contains only `./`; host models are under `%USERPROFILE%\.ollama\models` (~16.3 GB across 29 blobs); no model backup/restore was performed. |

Overall outcome: 5 PASS, 1 PARTIAL, 0 FAIL, 0 NOT TESTED (service-level), 1 NOT APPLICABLE (Ollama Docker-volume restore). Service-level restore is validated; full application-level recovery from an isolated restored stack (API answering a live query against only restored backends) remains an untested recovery gap.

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

### Prometheus (PARTIAL)

- Original image `prom/prometheus:v2.55.1`, config mounted from `infra/observability/prometheus.yml`, command `--config.file=/etc/prometheus/prometheus.yml --enable-feature=exemplar-storage --storage.tsdb.path=/prometheus`.
- Extracted `prometheus_data.tar.gz` into `marvel-restore-validate-20261229-155030-prometheus`: 4 TSDB blocks with `meta.json`, `chunks_head`, `wal`, `queries.active`.
- Started `prom/prometheus:v2.55.1` with the same config and flags, loopback-only port `127.0.0.1:19090:9090`.
- Logs: mappable chunks replay completed, WAL segments 3–6 loaded, `TSDB started`, `Server is ready to receive web requests`.
- `GET /-/ready`: `200 Prometheus Server is Ready.`
- `GET /api/v1/label/__name__/values`: 295 metric names (including `up`, `app_info`, `collections_total`).
- `GET /api/v1/query_range?query=up&start=2026-12-28T00:00:00Z&end=2026-12-29T12:00:00Z&step=3600s`: `success`, 5 series (`kafka`, `otel-collector`, `qdrant`, etc.), 7 hourly samples each from `1798480800` to `1798534800`.
- Historic instant `GET /api/v1/query?query=up{job="kafka"}&time=1798534800`: value `1` for `instance="kafka-exporter:9308"`.
- New instant scrape without `time` returned `0`, because the isolated Prometheus attempted to scrape production service names that are not resolvable on its isolated network. Historical archived data is usable; isolated scrape parity was not demonstrated, so status is PARTIAL.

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

## Recovery gaps and recommended next steps

1. Perform an application-level recovery test on a separate disposable Compose project using restored Qdrant, OpenSearch, Redis, and Kafka volumes, then run an API query. This is the Workstream 3 exit gate and is not yet demonstrated.
2. Replace the empty `kafka_data.tar.gz` with `kafka_data_persistent.tar.gz` in operator procedures; remove or clearly mark the obsolete archive so it is never used for restore.
3. Document and test a host-Ollama model backup/recovery procedure covering `%USERPROFILE%\.ollama\models` (or explicit `ollama pull nomic-embed-text` and `ollama pull qwen3.5:4b` plus readiness verification).
4. For Prometheus full-fidelity restore, run the restored TSDB with a matching isolated scrape topology or document that historical queries are verified separately from live scraping.
5. Refresh backups on a schedule with consistent quiescing, and store at least one copy off-disk; local archives on the same disk do not protect against disk loss.
6. Confirm the Grafana admin credential rotation and keep temporary test credentials out of documentation and Git.

## Observed recovery-time estimate

Based on the observed isolated tests (excluding host/model download time): archive extraction ~1–3 s per service, container startup ~5–10 s for Qdrant/Redis/Prometheus/Grafana, ~20 s for Kafka, and ~30 s for OpenSearch; full seven-service isolated service-level restore can be executed in roughly 5–10 minutes including verification queries. A full application-level recovery with host-Ollama model restoration or re-pull would add model download time (~16 GB for all local models; ~3.6 GB for the two required models if absent).
