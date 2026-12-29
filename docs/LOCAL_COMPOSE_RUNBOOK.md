# Local Docker Compose operations

This runbook is the operator entry point for the cloud-neutral local deployment. It assumes Docker Engine and the Docker Compose v2 plugin are installed.

## First start

1. Copy the example environment file:
   ```bash
   cp .env.example .env
   ```
   On PowerShell: `Copy-Item .env.example .env`.
2. Set `GRAFANA_ADMIN_PASSWORD` and `RAG_ADMIN_TOKEN` in `.env` to unique, strong values. Compose refuses to start Grafana or the RAG API if either is empty. `RAG_ADMIN_TOKEN` is the shared secret required by `POST /api/v1/ingest/trigger` via the `X-Admin-Token` header; the ingestion endpoint is disabled when no token is configured.
3. Keep `HOST_BIND_IP=127.0.0.1`. This binds published ports to the local machine only.
4. Start the stack:
   ```bash
   docker compose config
   docker compose up -d --build
   docker compose ps
   ```
5. Pull the Ollama models into the host Ollama instance if not already present:
   ```bash
   ollama pull nomic-embed-text
   ollama pull qwen3.5:4b
   ```
   The Compose-managed Ollama service is optional and uses the `local-ollama` profile. If using that profile, set `OLLAMA_BASE_URL=http://ollama:11434` for the API and ingestor and start it with `docker compose --profile local-ollama up -d`. Do not run both host and container Ollama endpoints unintentionally.

6. Kafka topics are initialized automatically by the one-shot `kafka-init` service after the broker is healthy and before the API or ingestor starts. It creates `rag.csv.raw`, `rag.docs.normalized`, `rag.docs.indexed`, and `rag.dlq` if they do not already exist. It does not delete or recreate existing topics.
7. Kafka broker data is stored in the named `kafka_data` volume. The Kafka service must set `KAFKA_LOG_DIRS=/var/lib/kafka/data`; do not rely on the image's default `/tmp/kafka-logs`, which is inside the container writable layer and is lost when the container is replaced. Verify the active setting with:
   ```bash
   docker compose exec kafka sh -c "grep -n '^log.dirs=' /opt/kafka/config/server.properties"
   ```
   Expected output includes `log.dirs=/var/lib/kafka/data`.

## Endpoints

With the default loopback bind:

- RAG API: http://127.0.0.1:8001
- Qdrant: http://127.0.0.1:6333
- OpenSearch: http://127.0.0.1:9200
- Redis: 127.0.0.1:6379
- Kafka external listener: 127.0.0.1:29092
- Jaeger: http://127.0.0.1:16686
- Prometheus: http://127.0.0.1:9090
- Grafana: http://127.0.0.1:${GRAFANA_HOST_PORT:-3001} (set `GRAFANA_HOST_PORT=3002` in `.env` if 3001 is occupied)

Grafana anonymous access is disabled. Sign in as `admin` using the password configured in `.env`.

OpenSearch security remains disabled in this development stack. Loopback binding limits host-network exposure but is not a substitute for authentication or TLS. Do not change `HOST_BIND_IP` to `0.0.0.0` on an untrusted network, and do not expose internal service ports through a router or tunnel.

## Routine operation

```bash
docker compose ps
docker compose logs --tail=200 rag-api rag-ingestor
docker compose restart rag-api
docker compose down
```

Run the end-to-end smoke test from the repository root after the stack is ready:

```bash
python scripts/smoke_test.py
```

The script defaults to the Compose-published API port `http://localhost:8001` and sends `X-Admin-Token: $RAG_ADMIN_TOKEN` when triggering ingestion. Export `RAG_ADMIN_TOKEN` from `.env` (for example, set it in the shell or use an env-file loader) before running it. Override the target with `RAG_API_URL` only when using a different host port. The test triggers CSV ingestion and performs a live LLM query, so it is not a read-only check and may incur local compute time.

Use `docker compose down` to stop and remove containers and the default network. It preserves named volumes. **Never add `-v` to routine shutdown commands**; `docker compose down -v` deletes persisted data.

## Backup

Back up while stateful services are stopped to avoid inconsistent snapshots. The following Bash commands work in Linux, macOS, or WSL with Docker access:

```bash
mkdir -p backups
docker compose stop qdrant opensearch redis kafka prometheus grafana ollama
for volume in qdrant_data opensearch_data redis_data kafka_data prometheus_data grafana_data ollama_data; do
  full_volume="marvel-encyclopedia_${volume}"
  docker run --rm \
    -v "${full_volume}:/source:ro" \
    -v "$PWD/backups:/backup" \
    alpine:3.20 \
    tar -czf "/backup/${volume}.tar.gz" -C /source .
done
docker compose start
```

Kafka backup is valid only when the broker's active `log.dirs` points to `/var/lib/kafka/data`. Verify this before taking the archive; otherwise the named volume may be empty while Kafka is writing to an ephemeral container path. A quick post-backup integrity and content check is:

```bash
tar -tzf backups/kafka_data.tar.gz >/dev/null
tar -xzOf backups/kafka_data.tar.gz ./meta.properties
```

A valid Kafka archive must contain `meta.properties` (with `cluster.id`, `directory.id`, `node.id`), `__cluster_metadata-0`, the `rag.*` topic directories, and `__consumer_offsets-*`. An archive containing only `./` is empty and must not be used. In the validated backup set at `$env:USERPROFILE\marvel-encyclopedia-backups`, use `kafka_data_persistent.tar.gz` (1,961,580 bytes, 345 entries, `cluster.id=MkU3OEVBNTcwNTJENDM2Qk`, `directory.id=4nIrGSJyjzIgIZvOZAu8oQ`, `node.id=1`); the older `kafka_data.tar.gz` (93 bytes) is empty.

Keep the resulting archives outside the repository and preferably on a separate device. A backup on the same physical disk does not protect against disk failure. Store backups securely; they may contain indexed dataset content and operational data.

If the Compose project name has been overridden, inspect the actual volume names with `docker volume ls` and update `full_volume` accordingly before running the backup.

### Ollama model backup (host installation)

When using the default `OLLAMA_BASE_URL=http://host.docker.internal:11434`, Ollama runs on the **host**, not in Docker. The Compose `ollama_data` volume (and its `ollama_data.tar.gz` archive) is empty; model weights live in `%USERPROFILE%\.ollama\models` on Windows (`~/.ollama/models` on Linux/macOS). The project requires `nomic-embed-text` for embeddings and `qwen3.5:4b` for chat.

Back up the host model directory when Ollama is idle, or plan to re-pull the two required models after a host rebuild:

```powershell
# PowerShell, host Ollama stopped/idle; choose an external backup destination
tar -czf "$env:USERPROFILE\marvel-encyclopedia-backups\ollama_host_models.tar.gz" -C "$env:USERPROFILE\.ollama" models
```

Recovery is to restore that archive to `%USERPROFILE%\.ollama` or run `ollama pull nomic-embed-text` and `ollama pull qwen3.5:4b`, then verify `GET http://127.0.0.1:11434/api/tags` and the API `/readyz` endpoint. Do not start the Compose `ollama` service (`local-ollama` profile) at the same time as host Ollama on port 11434.

## Restore

Restore is destructive to the target volumes. Do this only after confirming the archive set and that the target is the intended local Compose project. Prefer restoring into newly created, isolated test volumes first; do not overwrite the only copy of live data during a restore test.

### Isolated restore verification (non-destructive to production)

Use a fresh, uniquely named volume and a temporary container per service; never extract into `marvel-encyclopedia_*` volumes during a test. Example for Qdrant:

```bash
# Bash
TEST_VOL="marvel-restore-verify-$(date +%Y%m%d-%H%M%S)-qdrant"
docker volume create "$TEST_VOL"
docker run --rm -v "$TEST_VOL:/data" -v "$BACKUP_DIR:/backup:ro" alpine:3.20 \
  tar -xzf /backup/qdrant_data.tar.gz -C /data
docker run -d --name "restore-verify-qdrant" -v "$TEST_VOL:/qdrant/storage" qdrant/qdrant:v1.12.5
curl -fsS http://localhost:6333/healthz
```

```powershell
# PowerShell (with a loopback-only host port to avoid conflicts)
$testVol = "marvel-restore-verify-" + (Get-Date -Format "yyyyMMdd-HHmmss") + "-qdrant"
docker volume create $testVol
docker run --rm -v "${testVol}:/data" -v "$env:USERPROFILE\marvel-encyclopedia-backups:/backup:ro" alpine sh -c "cd /data && tar -xzf /backup/qdrant_data.tar.gz"
docker run -d --name "restore-verify-qdrant" -p 127.0.0.1:16333:6333 -v "${testVol}:/qdrant/storage" qdrant/qdrant:v1.12.5
```

Keep test containers off `marvel-encyclopedia_default` to avoid interfering with the live stack. Verify restored service health and data (collection point counts, index document counts, Kafka topics, Redis keys, Grafana dashboards/data sources, historical Prometheus metrics) before considering the archive usable.

### Production restore (destructive; explicit operator action only)

1. Stop the stack: `docker compose down` (never `docker compose down -v`).
2. For each volume, inspect the exact volume name with `docker volume ls`.
3. Clear only the intended target volume contents, then extract the corresponding archive. Example for Qdrant:
   ```bash
   docker run --rm -v marvel-encyclopedia_qdrant_data:/target alpine:3.20 sh -c 'find /target -mindepth 1 -delete'
   docker run --rm -v marvel-encyclopedia_qdrant_data:/target -v "$PWD/backups:/backup:ro" alpine:3.20 tar -xzf /backup/qdrant_data.tar.gz -C /target
   ```
4. Repeat for each backed-up volume, matching archive to volume name. For Kafka, use `kafka_data_persistent.tar.gz` (or a freshly verified archive) and confirm `meta.properties` matches the configured `KAFKA_NODE_ID` and `CLUSTER_ID`. For Prometheus, preserve ownership (`nobody:nobody`) when extracting into `/prometheus`.
5. Start services with `docker compose up -d`, verify `docker compose ps`, confirm `GET http://127.0.0.1:8001/readyz`, and run the project smoke test.

Do not restore a volume archive over a running database. Do not delete volumes as a substitute for a restore. Do not reuse a temporary test admin password for Grafana; supply the operator's configured `GF_SECURITY_ADMIN_PASSWORD` via `.env`.

## Validated restore evidence (2026-12-29)

Service-level isolated restore validation was completed on 2026-12-29 using volumes named `marvel-restore-validate-20261229-155030-<service>` and temporary containers `marvel-restore-validate-<service>-20261229-155030`. Results: Kafka PASS, Qdrant PASS, OpenSearch PASS, Redis PASS, Prometheus PARTIAL (historical data verified; isolated scrape topology not reproduced), Grafana PASS, Ollama NOT APPLICABLE for Docker-volume restore / NOT TESTED for host model restore. The production stack stayed healthy throughout; `/readyz` and `python scripts/smoke_test.py` passed afterward. Full archive hashes, exact commands, and verification output are in [Phase 6 restore validation](PHASE_6_RESTORE_VALIDATION.md).

### Isolated API-level recovery (Workstream 3 exit gate)

A second, independent recovery run on 2026-12-29 16:08–16:45 IST proved that the RAG API operates on freshly recovered data without touching production:

```powershell
$ts = "20261229-160801"
$net = "marvel-api-recovery-net-$ts"
$map = @{
  kafka      = "kafka_data_persistent.tar.gz"
  qdrant     = "qdrant_data.tar.gz"
  opensearch = "opensearch_data.tar.gz"
  redis      = "redis_data.tar.gz"
}
docker network create $net
foreach ($s in @("kafka","qdrant","opensearch","redis")) {
  $v = "marvel-api-recovery-$ts-$s"
  docker volume create $v
  docker run --rm -v "${v}:/data" -v "$env:USERPROFILE\marvel-encyclopedia-backups:/backup:ro" `
    alpine sh -c "cd /data && tar -xzf /backup/$($map[$s])"
}
# Start recovered Kafka (KRaft, cluster ID MkU3OEVBNTcwNTJENDM2Qk),
# Qdrant v1.12.5, OpenSearch 2.18.0, Redis 7.4-alpine on $net with aliases
# recovered-kafka, recovered-qdrant, recovered-opensearch, recovered-redis.
# Start only the API (no ingestion worker), pointing to the recovered aliases:
docker run -d --name "marvel-api-recovery-$ts-rag-api" `
  --network $net --add-host host.docker.internal:host-gateway -p 127.0.0.1:18001:8000 `
  -e QDRANT_URL="http://recovered-qdrant:6333" `
  -e OPENSEARCH_URL="http://recovered-opensearch:9200" `
  -e REDIS_URL="redis://recovered-redis:6379/0" `
  -e KAFKA_BOOTSTRAP_SERVERS="recovered-kafka:9092" `
  -e OLLAMA_BASE_URL="http://host.docker.internal:11434" `
  -e OLLAMA_EMBED_MODEL="nomic-embed-text" `
  -e OLLAMA_CHAT_MODEL="qwen3.5:4b" `
  -e OTEL_EXPORTER_OTLP_ENDPOINT="" `
  marvel-rag-api:dev
```

Result: **PASS** — `/readyz` all-ready; existing `Fantastic Four (2005)` document retrieved from both recovered stores (276 points/docs); Qdrant vector search and OpenSearch search succeeded; `POST /api/v1/query` returned the grounded `Lionel Atwill` answer with citation `9b187906cb32cae147a554cacccf0735` (`source=qdrant,opensearch`); isolated Redis cached the repeat query (`8503.91 ms` -> `2.04 ms`); stopping recovered Qdrant produced `503 degraded` and restarting it restored `200 ready`. Production service names did not resolve from the recovery API container.

Limitation: host Ollama models (`nomic-embed-text`, `qwen3.5:4b`) were used as an external dependency at `host.docker.internal:11434`; independent recovery of host Ollama model storage was not tested. All temporary containers were removed; the four `marvel-api-recovery-20261229-160801-*` volumes and the network were retained as evidence.

## Troubleshooting

- Render the resolved configuration first: `docker compose config`. Missing Grafana password is an intentional configuration error.
- Check dependency health and logs with `docker compose ps` and `docker compose logs <service>`.
- If the API cannot reach Ollama, verify the selected host/container endpoint and that both required models are present.
- If ports are already occupied, change the host-side port mapping deliberately; keep the bind IP at loopback.
- If OpenSearch exits during startup, check available host memory and the platform's required virtual-memory settings before increasing JVM heap.
