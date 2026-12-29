# Phase 6 — Cloud-Neutral Deployment Readiness

## Objective

Make the existing Docker Compose deployment repeatable, safer to operate, recoverable, and suitable for local demonstration without requiring a cloud account or paid infrastructure.

**AWS is out of scope for this phase.** Do not provision cloud resources, run Terraform plans against a cloud provider, or run `terraform apply`. The existing Phase 3 AWS Terraform work remains separate and is not part of this deployment path.

## Constraints

- No paid services or infrastructure are assumed.
- Docker Compose remains the reference runtime.
- Persistent state must survive container recreation.
- Host-published ports should bind to loopback by default; remote exposure must be an explicit operator decision.
- Secrets must not be committed to Git or embedded in images.
- No destructive volume reset is part of normal startup or recovery.
- The full stack is resource-intensive; document minimum host resources and provide service profiles where practical.

## Initial baseline findings

The initial Phase 2 Compose stack defined persistent named volumes for Qdrant, OpenSearch, Redis, Kafka, Prometheus, Grafana, and Ollama, alongside the API, ingestor, and observability services.

The initial safety review identified broad host-port bindings, Grafana anonymous administrator access, a mutable Ollama image tag, and missing backup/restore guidance. Subsequent implementation work addresses several of these findings. OpenSearch security remains disabled for local development and must not be exposed beyond loopback without a separate security design.

## Workstream 1 — Safe local runtime

1. Keep Docker Compose as the canonical runtime.
2. Bind host-published service ports to `127.0.0.1` by default using a documented override variable.
3. Remove anonymous Grafana Admin access; require an operator-provided admin password or a documented local-only development override.
4. Pin the Ollama image to a tested version instead of `latest`.
5. Review health checks, startup dependencies, restart policies, and resource limits.
6. Keep internal service-to-service traffic on the Compose network; publish only the API and explicitly selected operator UIs.

**Exit gate:** Compose config validates; all intended services become healthy; the API readiness endpoint succeeds; no backend port is reachable from another host by default.

## Workstream 2 — Configuration and secrets

1. Keep `.env.example` non-secret and complete.
2. Document creation of a local `.env`; ensure it is ignored by Git.
3. Fail clearly when required production-like secrets are missing.
4. Avoid passing secrets through command-line arguments or committing generated credentials.
5. Document which settings are development-only (for example, disabled OpenSearch security).

**Exit gate:** clean checkout can be configured from the example file; secret scanning finds no committed credentials; configuration behavior is documented.

## Workstream 3 — Persistence, backup, and recovery

1. Inventory every named volume and the data it contains.
2. Provide backup commands that stop or quiesce stateful services where consistency requires it.
3. Store backups outside the Compose-managed volumes and outside the repository.
4. Provide restore commands and a verification procedure.
5. Test container recreation separately from volume deletion.
6. Document recovery points, retention, and the fact that local backups on the same disk do not protect against disk loss.

**Exit gate:** a backup can be restored into a clean local stack and the API can answer a known query using the restored indexes.

## Workstream 4 — Operational observability

1. Document API, dependency, Prometheus, Grafana, and Jaeger endpoints.
2. Provide a concise health/status command and log collection instructions.
3. Define basic service-level checks: API availability, readiness, query latency, retrieval errors, and ingestion completion.
4. Ensure Grafana dashboards do not require anonymous administrator access.

**Exit gate:** an operator can identify an unhealthy dependency from documented commands and telemetry.

## Workstream 5 — Validation and release

1. Run Compose configuration validation.
2. Run Python lint, type checks, and tests.
3. Run the existing end-to-end smoke test against the local stack.
4. Verify restart persistence for Qdrant and OpenSearch.
5. Exercise backup/restore and record the result.
6. Update the README with clean-start, stop, upgrade, backup, restore, and troubleshooting instructions.

**Exit gate:** all checks pass on a clean checkout with no cloud credentials and no cloud resources.

## Public access decision

The default Phase 6 outcome is a local deployment. A public, always-on deployment cannot be promised at zero cost for this multi-service stack.

If temporary remote demonstration is later required, evaluate a narrowly scoped tunnel to the API only, with authentication and rate limiting. Do not expose Qdrant, OpenSearch, Redis, Kafka, Ollama, Prometheus, Grafana, or Jaeger directly to the public internet.

A continuously available public deployment requires a separate hosting and budget decision. Do not add a paid provider or provision a VPS without explicit approval.

## Explicitly excluded

- AWS, EKS, ECR, S3, IAM, and Terraform deployment.
- Kubernetes, Helm, and managed databases.
- Paid PaaS or VPS provisioning.
- Public exposure of internal data services.
- Destructive cleanup of existing volumes.
- Merging unrelated infrastructure work.

## Completion criteria

Phase 6 is complete when the local Compose stack is safe by default, reproducible from documented steps, recoverable from tested backups, observable, and validated without cloud credentials or infrastructure.

## Implementation progress

Changes committed on the Phase 6 branch:

- Published Compose ports bind to `127.0.0.1` by default through `HOST_BIND_IP`.
- Grafana anonymous access and signups are disabled; a non-empty `GRAFANA_ADMIN_PASSWORD` is required.
- The Ollama image uses an explicit version tag instead of `latest`.
- `.env.example` documents local-only configuration.
- The `kafka-init` one-shot service creates the four application topics idempotently after Kafka becomes healthy. The API and ingestor wait for successful topic initialization.
- The Kafka service sets `KAFKA_LOG_DIRS=/var/lib/kafka/data`, matching the mounted `kafka_data` named volume. This avoids the Apache Kafka image's default ephemeral `/tmp/kafka-logs` path.
- The smoke test defaults to the Compose API host port `8001`.
- The Qdrant Python client is pinned to `1.13.3` to keep it within one minor version of the Compose Qdrant server `1.12.5`, rather than upgrading the existing data-bearing server across several minor versions. See [Qdrant compatibility guidance](https://qdrant.tech/documentation/faq/qdrant-fundamentals/).
- The local operations runbook documents startup, Kafka topic initialization, persistent Kafka storage, smoke testing, endpoints, backup, and restore.
- Service-level isolated restore validation was executed on 2026-12-29 for Kafka, Qdrant, OpenSearch, Redis, Prometheus, and Grafana, with an Ollama backup-architecture assessment. Full results, archive inventory, isolated volume names, commands, and evidence are recorded in [Phase 6 restore validation](docs/PHASE_6_RESTORE_VALIDATION.md).

### Runtime evidence supplied during local validation

The operator ran the local stack and reported:

- Compose configuration validated successfully.
- The API readiness endpoint returned `ready` with Redis, Qdrant, OpenSearch, and Ollama all reporting healthy.
- Kafka became healthy and exposed the four application topics: `rag.csv.raw`, `rag.dlq`, `rag.docs.indexed`, and `rag.docs.normalized`.
- Kafka's active `log.dirs` was verified as `/var/lib/kafka/data`. The persistent volume contained the recovered broker data and retained the original `cluster.id` and `directory.id`.
- Kafka was force-recreated without deleting its named volume. After recreation it returned healthy, retained the same cluster and directory IDs, and retained all four application topics plus `__consumer_offsets`.
- A fresh archive, `kafka_data_persistent.tar.gz`, was created from the named Kafka volume (1,961,580 bytes) and passed `tar -tzf` integrity validation. This verifies archive readability, not a restore.
- The end-to-end smoke test was subsequently reported as **PASSED** after the Kafka persistence correction.
- Qdrant collection `marvel_catalog_v1` and OpenSearch index `marvel_catalog_v1` each contained 276 documents in the earlier smoke validation.
- The earlier smoke test verified ingestion, the Lionel Atwill answer, Redis cache-hit behavior, Prometheus metrics, and Jaeger trace presence.
- The smoke test reported `typo_corrected=false`; successful retrieval of a misspelled query is not proof that the explicit typo-correction path ran.

### Isolated restore validation results (2026-12-29)

See [docs/PHASE_6_RESTORE_VALIDATION.md](docs/PHASE_6_RESTORE_VALIDATION.md) for the complete preflight inventory, SHA-256 hashes, isolated volume names, commands, and evidence.

| Service | Image / version | Archive | Status |
| --- | --- | --- | --- |
| Kafka | `apache/kafka:3.9.0` | `kafka_data_persistent.tar.gz` | PASS — `meta.properties` cluster/node IDs matched; broker started; all 5 expected topics listed; topic metadata verified. |
| Qdrant | `qdrant/qdrant:v1.12.5` | `qdrant_data.tar.gz` | PASS — `/healthz` passed; `marvel_catalog_v1` had 276 points; read-only scroll returned payload. |
| OpenSearch | `opensearchproject/opensearch:2.18.0` | `opensearch_data.tar.gz` | PASS — green cluster; `marvel_catalog_v1` had 276 docs; read-only search succeeded. |
| Redis | `redis:7.4-alpine` (7.4.12) | `redis_data.tar.gz` | PASS — RDB-only persistence; 12 keys loaded; `dataset:version` and 9 embedding keys verified read-only. |
| Prometheus | `prom/prometheus:v2.55.1` | `prometheus_data.tar.gz` | PASS — TSDB/WAL replayed; 295 metric names; historical `up` series available; isolated live-scrape validation on 2026-12-29 showed all 5 targets UP, fresh `up=1` for all 5 jobs across 5 consecutive scrape cycles, and historical data still queryable. |
| Grafana | `grafana/grafana:11.3.1` | `grafana_data.tar.gz` | PASS — `/api/health` database `ok`; restored `Marvel RAG` dashboard, 2 data sources, 1 user; temporary test password not recorded. |
| Ollama | Host Ollama app (no Docker service active) | `ollama_data.tar.gz` (empty) | NOT APPLICABLE / NOT TESTED — Docker volume archive has no model data; host `%USERPROFILE%\.ollama\models` (~16.3 GB, 29 blobs) is not covered. |

After all isolated tests, the production stack remained healthy (`docker compose ps`), `/readyz` reported all dependencies ready, and `python scripts/smoke_test.py` passed without disruption. No production volume was deleted, overwritten, extracted into, reset, or pruned; no AWS resource was provisioned; PR #5 was not merged.

### Isolated API-level recovery validation (Workstream 3 exit gate — PASS)

Executed 2026-12-29 16:08–16:45 IST on a dedicated network `marvel-api-recovery-net-20261229-160801` with fresh volumes `marvel-api-recovery-20261229-160801-{kafka,qdrant,opensearch,redis}` and temporary containers named `marvel-api-recovery-20261229-160801-*`. The recovery API used `marvel-rag-api:dev` with endpoints pointing only to recovered services plus the external host Ollama dependency.

All 8 checks passed (see [docs/PHASE_6_RESTORE_VALIDATION.md](docs/PHASE_6_RESTORE_VALIDATION.md)): API startup and `/readyz` all-ready; existing `Fantastic Four (2005)` document retrieval from both Qdrant and OpenSearch; vector and search retrieval via application stores; grounded RAG answer `Lionel Atwill` citing recovered `Captain America (1944)` cast roster `9b187906cb32cae147a554cacccf0735` (`source=qdrant,opensearch`); isolated Redis cache hit on repeat (`8503.91 ms` -> `2.04 ms`); and 503 degraded / 200 ready dependency failure isolation. Production service names did not resolve inside the recovery API container. Host Ollama models were available as an external dependency; independent recovery of host Ollama model storage remains untested.

### Reconciliation validation evidence (2026-12-29)

These results do not demonstrate full host-loss recovery: host Ollama model storage is NOT TESTED and is outside the Docker volume backup, and no restore was performed onto a clean host.

- **Qdrant compatibility — PASS.** Compose Qdrant server reports `1.12.5`. The `marvel-rag-api:dev` and rebuilt `marvel-rag-ingestor:dev` images include `qdrant-client 1.13.3`, and the running API and ingestor containers use those images. API and ingestor logs after the smoke query contained no client/server compatibility warning. The local dev `.venv` had a stale `qdrant-client 1.21.0`; it was aligned to the pinned `1.13.3` and pytest then passed with no version warning.
- **Kafka initialization and persistence — PASS.** `kafka-init` re-run on the existing broker exited 0 and did not change topic IDs or offsets. The `kafka` container was force-recreated without touching `marvel-encyclopedia_kafka_data` (volume creation timestamp unchanged); it became healthy with the same `cluster.id=MkU3OEVBNTcwNTJENDM2Qk` and `directory.id=4nIrGSJyjzIgIZvOZAu8oQ`. `KAFKA_LOG_DIRS` and the active `log.dirs` are `/var/lib/kafka/data`. Before and after recreation, `rag.csv.raw:0:9`, `rag.dlq:0:0`, `rag.docs.indexed:0:2484`, `rag.docs.normalized:0:2484`, and `__consumer_offsets:4:2492` were unchanged, and all four application topics kept their TopicIds.
- **Backup archives (read-only check) — PASS.** SHA-256 hashes of all archives in `$env:USERPROFILE\marvel-encyclopedia-backups` match `docs/PHASE_6_RESTORE_VALIDATION.md`. `kafka_data_persistent.tar.gz` is intact (1,961,580 bytes, 345 entries, includes `meta.properties`). The obsolete empty `kafka_data.tar.gz` (93 bytes) and `ollama_data.tar.gz` (87 bytes) remain untouched and must not be used.
- **Clean-checkout smoke test — PASS (default API URL).** With `RAG_API_URL` unset, the script defaulted to `http://localhost:8001` and exited 0. Evidence: `/readyz` all ready; ingestion queued 276 docs (`dataset_version=v-afa1c6a12089`); Qdrant 276 points and OpenSearch 276 docs; the answer named Lionel Atwill as Cyrus Maldor in *Captain America* (1944); 5 citations with title, year, doc type, and source; repeat query `cache_hit=True` in `1.94 ms`; Prometheus metrics verified; Jaeger returned 5 traces. The run reported `typo_corrected=False`; explicit typo correction is not validated.
- **Local checks — PASS.** `docker compose config --quiet` exit 0; `ruff check --config app/pyproject.toml app tests` passed; `mypy --config-file app/pyproject.toml app` passed (18 files); `bandit -q -r app` exit 0; `pytest -c app/pyproject.toml -q` 61 passed. The rebuilt ingestor image removes `orjson`, runs as UID/GID `10001`, and has `read_only`, `cap_drop: ALL`, and `no-new-privileges:true`, matching the API container.
- **Prometheus isolated live-scrape parity — PASS.** On 2026-12-29 23:09–23:42 IST (17:39–17:42Z), `prometheus_data.tar.gz` (SHA-256 `44f4184b…`) was extracted into a fresh isolated volume `marvel-prom-restore-live-20261229-230913-prometheus` on isolated network `marvel-prom-restore-net-20261229-230913`. Prometheus `v2.55.1` started with a fresh copy of the five-job config and restored data (read-write), with real test-only targets for all five jobs. `/-/ready` returned `200`; `/api/v1/targets` showed all five targets (`marvel-rag-api:8000`, `qdrant:6333`, `redis-exporter:9121`, `kafka-exporter:9308`, `otel-collector:8888`) as `up`; fresh instant `up` returned `1` for all five jobs; 5 consecutive scrape cycles succeeded at 10s intervals (`17:41:44`–`17:42:24` UTC); and historical `up` data from 2026-12-28..29 remained queryable (5 series, 7 hourly samples each, 295 metric names). Temporary containers and network were removed; the isolated volume, all earlier restore-validation volumes, and all archives were preserved. Production containers stayed on `marvel-encyclopedia_default`, and the production Prometheus container and volume were not touched. See [docs/PHASE_6_RESTORE_VALIDATION.md](docs/PHASE_6_RESTORE_VALIDATION.md).
- **CI and secret scanning — PASS (2026-12-29).** GitHub Actions workflow "Local security regression checks" completed with `success` for the current Phase 6 head `ae80c7bbbd7f5e8a4adc12671b96288e52f6edde` on both `push` (run `52574701264`) and `pull_request` (run `52574705191`) events. The workflow's `app-security` job passed. The operator verified in GitHub repository settings that Secret Protection and push protection are enabled, and reported that the secret-scanning alerts page shows no secrets found. This alert result is operator-reported; the connected GitHub integration cannot retrieve the sensitive secret-scanning alerts endpoint. `.env.example` contains blank placeholders for `GRAFANA_ADMIN_PASSWORD` and `RAG_ADMIN_TOKEN`; Compose requires both values.

### Remaining validation before Phase 6 completion

- Add and test a host-Ollama model backup/recovery procedure for `%USERPROFILE%\.ollama\models` (or explicit re-pull of `nomic-embed-text` and `qwen3.5:4b`) so API recovery does not depend on an unbacked host installation.
- The obsolete empty `kafka_data.tar.gz` (93 bytes) remains in the backup directory and must not be used; documentation and operator workflows reference `kafka_data_persistent.tar.gz`.
- **GitHub secret scanning — VERIFIED BY OPERATOR (2026-12-29).** Secret Protection and push protection are enabled; the operator reports no secrets found on the alerts page. The alert list was not independently retrieved through the connected API.
- Verify Ollama image/model compatibility; the optional `ollama` Compose profile was not started, and local validation uses host Ollama.
- The explicit typo-correction path remains unproven because `typo_corrected=false` was observed.
- **Grafana admin password rotation — OPERATOR-CONFIRMED (2026-12-29).** The operator confirmed that the password exposed during earlier troubleshooting has been rotated. The replacement remains local and is not recorded in this repository. This is operator attestation; no credential was inspected.
- Off-disk backup copies and scheduled consistent snapshots remain open.
- Confirm minimum host resource guidance and whether service profiles are needed for a constrained local machine.
- Set `GRAFANA_HOST_PORT=3002` in the local `.env` when port `3001` is occupied; the Compose file supports this override.

