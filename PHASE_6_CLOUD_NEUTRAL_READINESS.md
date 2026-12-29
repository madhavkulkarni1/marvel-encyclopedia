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

## Current baseline and risks to address

The Phase 2 Compose stack already defines persistent named volumes for Qdrant, OpenSearch, Redis, Kafka, Prometheus, Grafana, and Ollama. It also includes API and ingestor containers plus observability services.

The current Compose file needs a deployment-safety review before it is treated as a public or production configuration:

- Host ports are published without an explicit loopback bind address, which can expose services on network interfaces.
- Grafana anonymous access is configured with the Admin role.
- OpenSearch runs with its security plugin disabled.
- Ollama uses the mutable `latest` image tag.
- Backup and restore procedures for named volumes are not yet defined in the Compose documentation.
- Local Ollama connectivity defaults to a host service, so first-run setup and model availability need explicit checks.

These are readiness findings, not claims that the local Phase 2 validation failed.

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

Initial hardening has been committed on the Phase 6 branch:

- All published Compose ports now bind to `127.0.0.1` by default, configurable through `HOST_BIND_IP`.
- Grafana anonymous access is disabled and Compose requires `GRAFANA_ADMIN_PASSWORD`.
- The Ollama image is pinned to an explicit version tag rather than `latest`.
- `.env.example` documents the local bind address, required Grafana password, and Ollama image setting.
- `docs/LOCAL_COMPOSE_RUNBOOK.md` documents startup, endpoints, routine operation, volume backup, and restore.

**Validation status:** these changes have not yet been executed against a Docker daemon. Compose interpolation, image availability, service startup, and backup/restore must be verified on the local Windows/Docker environment before the Phase 6 exit gate can be marked complete.
