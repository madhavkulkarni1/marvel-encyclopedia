# Application security audit and remediation (Phase 6)

Date: 2026-12-29
Scope: code-level audit of the Marvel Encyclopedia RAG application (`app/`), Compose deployment (`docker-compose.yml`, `app/Dockerfile`), ingestion scripts, and test suite on branch `feat/phase-6-cloud-neutral-readiness` (base commit `6a53905`).

No production containers, images, or Docker volumes were stopped, restarted, recreated, rebuilt, or modified. All verification ran in a temporary Git worktree with a local Python virtualenv and mocked downstream services. No live attacks, no external authentication services, no AWS resources, and no production data changes were performed.

## Status legend

- **PASS (implemented + tested)** — fix is in code and covered by an executed regression test.
- **PARTIAL** — real protection exists but material residual risk remains (documented under blockers).
- **NOT TESTED** — fix is in code but not exercised in the target runtime (for example, rebuilt container or hosted CI).
- **NOT APPLICABLE** — no such attack surface in this codebase.
- **FAIL** — unresolved confirmed vulnerability.

## Security control matrix

| # | Control / attack surface | Status | Evidence and residual risk |
|---|---|---|---|
| 1 | Direct prompt injection (system-prompt & secret disclosure) | PASS (implemented + tested) | `app/rag/chain.py` adds a non-negotiable trust hierarchy, a heuristic gate for overt override/disclosure requests, and `SAFE_REFUSAL` on both `answer_query` and `stream_query`. 9 adversarial question/output cases in `tests/test_prompt_injection.py`. Live Ollama red-teaming: NOT TESTED. |
| 2 | Indirect prompt injection via retrieved documents, Kafka events, CSVs | PASS (implemented + tested) | Retrieved documents are delimited with unique `<<<UNTRUSTED_RETRIEVED_DOCUMENT>>>` / `<<<END_UNTRUSTED_DOCUMENT>>>` markers and sanitized (`app/common/security.py`, `app/rag/chain.py`). Delimiter breakout is neutralized; heuristic signals increment `rag_injection_signals_total`. 6 poisoned-document cases plus CSV injection-signal telemetry. Structural control applies even when heuristic signals are absent. |
| 3 | Output validation and citation integrity | PASS (implemented + tested) | `validate_model_output` rejects empty/oversized answers, secret-like material, system-prompt/override phrases, missing citations, and invented `[Title (Year)]` or out-of-range `[n]` references. Streaming buffers the full answer before emission so unsafe tokens are never sent. Blocked answers are never cached. `tests/test_prompt_injection.py`, `tests/test_injection_and_validation.py`. |
| 4 | External actions / tool abuse by the LLM | NOT APPLICABLE | `MarvelRAGService` invokes a plain `ChatOllama` / LangChain prompt chain with no tools, shell, browser, or network callbacks. Verified by code inspection; prompt also states this restriction. |
| 5 | Admin authorization for `POST /api/v1/ingest/trigger` | PASS (implemented + tested) | `RAG_ADMIN_TOKEN` is required via `X-Admin-Token` and compared with SHA-256 + `hmac.compare_digest`. Missing token → 403 (endpoint disabled); wrong token → 401. `docker-compose.yml` refuses to start `rag-api` without `RAG_ADMIN_TOKEN`. `tests/test_api_security.py`. Live Compose startup with the new env var: NOT TESTED. |
| 6 | Rate-limit identity and header rotation bypass | PASS (implemented + tested) | `_enforce_rate_limit` derives identity solely from `request.client.host`, hashed with SHA-256 in `hash_client_id` before building `rl:<hash>` Redis keys. The attacker-controlled `x-api-key` header is ignored. `tests/test_api_security.py`, `tests/test_injection_and_validation.py`. Redis outage still fails open (`check_rate_limit` returns `True` for availability); see blocker B3. |
| 7 | Request body-size limit | PASS (implemented + tested) | `MaxBodySizeMiddleware` checks `Content-Length` and streams the request body with a 16 KiB default (`max_request_body_bytes`), returning HTTP 413. `tests/test_api_security.py`. |
| 8 | Cross-origin requests (CORS) | PASS (implemented + tested) | No `CORSMiddleware` is registered; `Origin` header receives no `Access-Control-Allow-Origin`. `tests/test_api_security.py`. |
| 9 | OpenSearch / Qdrant query and filter injection | PASS (implemented + tested) | Queries remain structured JSON (`multi_match`, `term`); no `script` or `query_string` clauses. Qdrant uses typed `FieldCondition`/`MatchValue`. Query/filter strings are bounded and sanitized. 12 parameterized payload cases in `tests/test_injection_and_validation.py`. |
| 10 | Metadata override of canonical document fields | PASS (implemented + tested) | `index_document` applies `doc_id`, `doc_type`, `document`, `dataset_version` **after** `event.metadata`; `upsert_document` applies canonical fields after sanitized metadata; `NormalizedDocEvent` whitelists metadata keys; `RetrievalHit` strips canonical keys from hit metadata on read. `tests/test_injection_and_validation.py`. |
| 11 | Unsafe deserialization / SQL-style injection | NOT APPLICABLE | No SQL database, no pickle/yaml deserialization, no server-side template evaluation. `csv.DictReader`, `json.loads`, and Pydantic validation are used. No string-built database queries. |
| 12 | API schema abuse (query length, `top_k`, filters) | PASS (implemented + tested) | `QueryRequest` bounds `query` to 1–1000 chars and rejects control characters; `top_k` 1–20; `QueryFilters` enforces year 1800–2100, 100-char string bounds, and typed `doc_type`. `tests/test_api_security.py`. |
| 13 | Cache poisoning (embeddings, response keys, dataset version) | PASS (implemented + tested) | `get_embedding`/`set_embedding` validate vector length, numeric types, and finiteness; `get_dataset_version`/`set_dataset_version` enforce `^[A-Za-z0-9._-]{1,64}$` (no colon namespace injection). `tests/test_injection_and_validation.py`. |
| 14 | Secret leakage in CSV ingestion and DLQ | PASS (implemented + tested) | `csv_loader` caps files at 10 MiB / 10,000 rows, reads only fixed filenames with strict UTF-8, redacts secret-like patterns, and bounds field text. `IngestionConsumer._send_to_dlq` redacts/truncates both payload and error string and no longer logs raw exception text. `tests/test_ingestion_security.py`. |
| 15 | Model input size / Kafka event validation | PASS (implemented + tested) | `NormalizedDocEvent` requires a 32-hex `doc_id`, real `UUID` `point_uuid`, bounded `text`, whitelisted/bounded `metadata`, and a safe `dataset_version`. `tests/test_ingestion_security.py`. |
| 16 | HTTP error disclosure | PASS (implemented + tested) | Generic exception handler returns `{"detail": "Internal server error"}` with status 500; timeouts return 504. `tests/test_api_security.py`. |
| 17 | Container runtime hardening | PARTIAL (NOT TESTED in rebuilt image) | `app/Dockerfile` runtime runs as UID/GID `10001` with `PYTHONDONTWRITEBYTECODE=1`; Compose adds `no-new-privileges:true`, `cap_drop: ALL`, `read_only: true`, `tmpfs: /tmp` for `rag-api` and `rag-ingestor`; `KAFKA_AUTO_CREATE_TOPICS_ENABLE: "false"`. Not rebuilt or restarted in this audit (production containers untouched), so runtime behavior under read-only FS is NOT TESTED. |
| 18 | Dependency vulnerabilities (Python) | PARTIAL | Removed unused `orjson>=3.10.0` from `app/pyproject.toml` (the installed `orjson 3.13.0` carried 8 `pip-audit` advisories: `PYSEC-2026-4403/4404/4405/4406` and 3 `docker scout` CVEs). Fresh installs no longer pull `orjson`; the existing `.venv` and `marvel-rag-api:dev` image were not modified. |
| 19 | Base-image OS vulnerabilities | PARTIAL | `docker scout cves --only-severity critical,high marvel-rag-api:dev` (pre-existing image): 10 vulnerabilities in 3 packages — `perl 5.40.1-6+deb13u1` (2 critical, 1 high), `orjson 3.13.0` (1 critical, 2 high), `krb5 1.21.3-5+deb13u2` (4 high). Debian trixie fixes for perl/krb5 are not yet available (`Fixed version: not fixed`). No base-image rebuild performed. |
| 20 | Internal service authentication / transport | PARTIAL | OpenSearch runs with `DISABLE_SECURITY_PLUGIN=true`; Kafka, Redis, and Qdrant internal listeners are plaintext without authentication. `HOST_BIND_IP` defaults to `127.0.0.1`, which limits host exposure, but setting it to `0.0.0.0` on a shared network removes that boundary. No TLS or internal auth added (would be an architectural change). |
| 21 | Git and secret hygiene | PASS | `.env` is gitignored; `git ls-files` finds no credential files; no secrets printed or committed. `RAG_ADMIN_TOKEN` is an operator-supplied secret passed only as an environment variable, never a default value. |
| 22 | Automated security regression CI | NOT TESTED | `.github/workflows/security.yml` runs ruff, mypy, bandit, `pip-audit --local`, and pytest on push/PR. Workflow was authored locally but not executed on GitHub Actions. |

## Verification commands and results (temporary worktree)

| Check | Command | Result |
|---|---|---|
| Unit + security regression suite | `pytest -c app/pyproject.toml -q` | **61 passed** (11 baseline + 50 new security cases), 7 benign Qdrant client-version warnings |
| Lint | `ruff check --config app/pyproject.toml app tests` | **0 findings** |
| Type check | `mypy --config-file app/pyproject.toml app` | **Success: no issues found in 18 source files** |
| Static security scan | `bandit -r app -q -f txt` | **0 findings** |
| Python dependency audit | `pip-audit --local` (existing `.venv`) | 8 advisories, all in installed `orjson 3.13.0`; dependency removed from `app/pyproject.toml` |
| Container image CVE scan | `docker scout cves --only-severity critical,high marvel-rag-api:dev` | 10 vulnerabilities / 3 packages (pre-existing image; see row 19) |

## Remaining blockers and recommended follow-up

- **B1 — Base-image CVEs:** `perl` (2 critical, 1 high) and `krb5` (4 high) have no upstream Debian trixie fix at audit time. Rebuild the application image on a patched base once Debian publishes fixes; do not rebuild while production containers must remain untouched.
- **B2 — Internal service security:** OpenSearch security plugin disabled and plaintext Kafka/Redis/Qdrant. Appropriate for loopback-only local development; not safe to expose via `HOST_BIND_IP=0.0.0.0` or a tunnel without adding authentication/TLS and network isolation.
- **B3 — Rate limiter fail-open:** On Redis failure, `check_rate_limit` allows requests to preserve availability. A stricter deployment should fail closed for the ingestion trigger or use a local token bucket.
- **B4 — Heuristic vs. adaptive LLM attacks:** Prompt-injection signal detection is heuristic telemetry plus a strict structural trust boundary and output/citation checks. It has **not** been validated against a live Ollama model with adaptive red-team prompts; run a live evaluation before treating the LLM layer as fully hardened.
- **B5 — Runtime hardening and CI not exercised here:** The non-root/read-only image and the GitHub Actions workflow are implemented but NOT TESTED because production images/containers were not rebuilt and CI was not run on GitHub.
- **B6 — Operational secrets:** The operator confirmed on 2026-12-29 that the previously exposed Grafana admin password was rotated; the replacement was not inspected or recorded. Ensure `RAG_ADMIN_TOKEN` is unique and high-entropy in the local `.env` before deployment. No credentials were read or printed during this documentation update.

## Files changed

- Added: `app/common/security.py`, `.github/workflows/security.yml`, `docs/SECURITY_AUDIT.md`, `tests/security_helpers.py`, `tests/test_prompt_injection.py`, `tests/test_injection_and_validation.py`, `tests/test_api_security.py`, `tests/test_ingestion_security.py`.
- Modified: `app/api/main.py`, `app/common/config.py`, `app/common/models.py`, `app/common/telemetry.py`, `app/rag/chain.py`, `app/rag/cache.py`, `app/rag/opensearch_store.py`, `app/rag/qdrant_store.py`, `app/ingest/csv_loader.py`, `app/ingest/consumer.py`, `app/Dockerfile`, `app/pyproject.toml`, `docker-compose.yml`, `.env.example`, `scripts/smoke_test.py`, `docs/LOCAL_COMPOSE_RUNBOOK.md`.

## Post-audit verification update (2026-12-29, commit 6b735fa)

This addendum records verification performed after the audit above. The audit matrix remains the record of that audit run.

- GitHub Actions workflow "Local security regression checks" ran on GitHub Actions for commit `6b735fa` and completed with `success` on both `push` and `pull_request` events. All `app-security` job steps (ruff, mypy, bandit, `pip-audit`, pytest) succeeded. This changes row 22 from NOT TESTED to PASS for that commit and supersedes the CI part of blocker B5.
- The API and ingestor images were rebuilt/recreated on the hardened configuration and verified at runtime. Both running containers use `read_only: true`, `no-new-privileges:true`, and `cap_drop: ALL`, and run as UID/GID `10001:10001`; the current API and ingestor images no longer contain `orjson`. This supersedes the "not rebuilt" statements in rows 17 and 18 and the runtime-hardening part of blocker B5 for these images.
- The rebuilt images were not rescanned for base-image CVEs or Python dependency advisories in this update. Blockers B1–B4 remain as documented. The operator confirmed on 2026-12-29 that the previously exposed Grafana admin password was rotated; the replacement was not inspected or recorded. The operator also verified that GitHub Secret Protection and push protection are enabled and reported no secrets on the repository's secret-scanning alerts page. This alert result is operator-reported because the connected GitHub integration cannot retrieve the sensitive secret-scanning alerts endpoint.
