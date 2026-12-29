# Local Docker Compose operations

This runbook is the operator entry point for the cloud-neutral local deployment. It assumes Docker Engine and the Docker Compose v2 plugin are installed.

## First start

1. Copy the example environment file:
   ```bash
   cp .env.example .env
   ```
   On PowerShell: `Copy-Item .env.example .env`.
2. Set `GRAFANA_ADMIN_PASSWORD` in `.env` to a unique, strong password. Compose refuses to start Grafana if it is empty.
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

The script defaults to the Compose-published API port `http://localhost:8001`. Override it with `RAG_API_URL` only when using a different host port. The test triggers CSV ingestion and performs a live LLM query, so it is not a read-only check and may incur local compute time.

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

Kafka backup is valid only when the broker's active `log.dirs` points to `/var/lib/kafka/data`. Verify this before taking the archive; otherwise the named volume may be empty while Kafka is writing to an ephemeral container path. A quick post-backup integrity check is:

```bash
tar -tzf backups/kafka_data.tar.gz >/dev/null
```

Keep the resulting archives outside the repository and preferably on a separate device. A backup on the same physical disk does not protect against disk failure. Store backups securely; they may contain indexed dataset content and operational data.

If the Compose project name has been overridden, inspect the actual volume names with `docker volume ls` and update `full_volume` accordingly before running the backup.

## Restore

Restore is destructive to the target volumes. Do this only after confirming the archive set and that the target is the intended local Compose project. Prefer restoring into newly created, isolated test volumes first; do not overwrite the only copy of live data during a restore test.

1. Stop the stack: `docker compose down`.
2. For each volume, inspect the exact volume name with `docker volume ls`.
3. Clear only the intended target volume contents, then extract the corresponding archive. Example for Qdrant:
   ```bash
   docker run --rm -v marvel-encyclopedia_qdrant_data:/target alpine:3.20 sh -c 'find /target -mindepth 1 -delete'
   docker run --rm -v marvel-encyclopedia_qdrant_data:/target -v "$PWD/backups:/backup:ro" alpine:3.20 tar -xzf /backup/qdrant_data.tar.gz -C /target
   ```
4. Repeat for each backed-up volume, matching archive to volume name.
5. Start services with `docker compose up -d`, verify `docker compose ps`, and run the project smoke test.

Do not restore a volume archive over a running database. Do not delete volumes as a substitute for a restore.

## Troubleshooting

- Render the resolved configuration first: `docker compose config`. Missing Grafana password is an intentional configuration error.
- Check dependency health and logs with `docker compose ps` and `docker compose logs <service>`.
- If the API cannot reach Ollama, verify the selected host/container endpoint and that both required models are present.
- If ports are already occupied, change the host-side port mapping deliberately; keep the bind IP at loopback.
- If OpenSearch exits during startup, check available host memory and the platform's required virtual-memory settings before increasing JVM heap.
