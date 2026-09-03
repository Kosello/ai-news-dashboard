# Otari-Free Durable Moderation Pipeline Implementation Plan

> **For Hermes:** Use the `subagent-driven-development` skill to implement this plan task-by-task, with specification review followed by code-quality review for every task.

**Goal:** Replace the deprecated Hermes/Otari moderation boundary with a tiny private classifier service and a durable, fenced Django moderation worker, then prove the development-only decision → publication → briefing handoff without touching production or the historical backlog.

**Architecture:** Django remains the only authority for batches, retries, leases, decisions, publication jobs, and briefing readiness. A separate stateless classifier container holds the real Ollama Cloud key, accepts only a fixed Signal-batch contract, constructs the moderation prompt itself, and invokes only `deepseek-v4-flash:0731`. It has no NAS database mount, no model-routing API, no tools, no fallback, no host port, and no ability to write Signals.

**Tech stack:** Django 6.1, SQLite with short transactions and a 20-second busy timeout, Python 3.13 stdlib HTTP server plus existing `requests`, Docker Compose private networks/secrets, DeepSeek V4 Flash via Ollama Cloud, existing React/Vite dashboard.

**Trust model (stated up front):** `moderation-control` is an `internal: true` Docker network; only the classifier and the moderation worker join it, and no untrusted container or host process can reach the service. Plaintext HTTP plus a bearer service token is therefore accepted for development; a TLS/HMAC upgrade remains a documented future option. This boundary is enforced in Compose (Task 16) and re-verified at Gate C.

---

## 1. Current context

- Development source: `/mnt/user/appdata/ai-news-dashboard-dev/source`
- Development branch: `fix/durable-moderation-handoff`
- Development URL: `http://192.168.1.2:8003`
- Production URL: `http://192.168.1.2:8002`
- Production must remain untouched until a separate explicit promotion request.
- The tree is intentionally dirty after baseline commit `31a207a`; implementation must preserve and review those changes rather than reset them.
- Existing durable publication, research, and briefing-waiting work should be retained.
- The current moderation path is unsafe:
  - `Signal.moderation` defaults to `approved`;
  - Hermes-mode insertion changes a new Signal to `pending` only in a later save;
  - age alone can release a reviewing Signal to another worker;
  - `apply_decisions()` accepts a subset of the claimed IDs;
  - detached Hermes work wrote six late rejections for run `640` after the caller timed out;
  - backend, briefing worker, and content worker each launch migrations.
- Otari has not been deployed and is not part of this plan.
- The Hermes webhook path is deprecated and must not be used as a fallback.

## 2. Scope and non-scope

### In scope

1. Fail-closed Signal insertion.
2. Immutable moderation request snapshots.
3. A durable moderation batch and item schema.
4. Worker leases with monotonically increasing fencing epochs.
5. Strict complete-set response validation.
6. Atomic/idempotent decision, audit, publication-job, and batch commits.
7. A private, purpose-built classifier service that alone holds the provider key.
8. A dedicated moderation worker separate from publication/research work.
9. A single migration-init path for the development Compose stack.
10. Development observability, shadow review, controlled activation, and rollback.

### Explicitly out of scope

- Otari or another generic LLM gateway.
- Hermes, a Pi poller, unrestricted SSH, or webhooks in the critical path.
- Provider/model routing, fallbacks, tools, arbitrary prompts, arbitrary URLs, or model discovery.
- Billing, quotas, virtual-key management, or a provider-key UI.
- Automatic mutation of the historical moderation backlog.
- Automatic remediation of run `640`, Signals `1514`–`1519`.
- Production deployment or migration.
- A real two-minute TTS acceptance run.
- Adding `needs_review` in phase 1; evaluate it separately after the durable binary path works.

## 3. Target topology

```text
new Signal (initial INSERT is pending)
        |
        v
ModerationDispatch (run-level coordination; live eligibility is explicit)
        |
        v
ModerationBatch + ModerationBatchItem
- immutable canonical request JSON
- request SHA-256
- exact ordered Signal IDs
- per-item input SHA-256
- status/retry schedule
- lease owner/expiry/fencing epoch
        |
        | private HTTP + service token
        v
moderation-service container
- no database/data mount
- provider key mounted read-only here only
- fixed policy and model
- no tools/fallback/routing
        |
        v
Ollama Cloud / deepseek-v4-flash:0731
        |
        v
strict service validation + wrapper metadata
        |
        v
fenced Django apply transaction
- exact set and hashes revalidated
- all Signal decisions or none
- BrainLog audit rows
- idempotent publication jobs
- batch completion
        |
        v
publication worker → Story → briefing resume
                         └→ async research
```

## 4. Required guarantees

1. **Fail closed:** a newly inserted moderated Signal is never transiently `approved`.
2. **Immutable identity:** every provider attempt for a batch sends the exact stored request bytes and stable request ID.
3. **No stale commits:** response application requires the current lease owner, unexpired lease, and current fencing epoch.
4. **Complete set:** one valid decision for every expected ID; no extra, missing, or duplicate IDs.
5. **Content binding:** request and response item hashes must match both the stored snapshot and current Signal fields.
6. **All or nothing:** decisions, audit rows, publication jobs, Signal claim clearing, and batch completion share one short transaction.
7. **Idempotent effects:** replaying an already committed response creates no second database effect.
8. **Network outside transactions:** no provider/service call occurs in a SQLite transaction.
9. **No implicit backlog:** only explicitly live-enabled dispatches can be claimed.
10. **No hidden fallback:** failures remain visible/retryable or blocked; Hermes and other models are never substituted.
11. **Honest delivery semantics:** inference is at-least-once after a lost response; database effects are fenced/idempotent. The stateless service does not promise exactly one provider invocation.

## 5. Contract and state design

### Request body stored and sent verbatim

```json
{
  "environment": "development",
  "policy_version": "signal-desk-v1",
  "request_id": "UUID",
  "schema_version": 1,
  "signals": [
    {
      "author": "bounded string",
      "id": 123,
      "input_sha256": "64 lowercase hex",
      "published_at": "ISO-8601 or null",
      "source": "rss",
      "text": "bounded source text",
      "title": "bounded title",
      "url": "https://..."
    }
  ]
}
```

Canonical JSON rules: UTF-8, `sort_keys=True`, `separators=(",", ":")`, `ensure_ascii=False`, no NaN/Infinity, duplicate object keys rejected, body at most 64 KiB, at most 8 Signals, and deterministic ordering by `(published_at, id)`.

### Service response

```json
{
  "decisions": [
    {
      "decision": "approve",
      "id": 123,
      "input_sha256": "same hash as request",
      "reason": "bounded plain text"
    }
  ],
  "environment": "development",
  "model": "deepseek-v4-flash:0731",
  "policy_version": "signal-desk-v1",
  "provider": "ollama-cloud",
  "request_id": "same UUID",
  "request_sha256": "SHA-256 of exact request bytes",
  "schema_version": 1,
  "tools_used": false
}
```

The model supplies only `decisions`. The service supplies trusted wrapper metadata after validating the model output.

### Batch states

```text
READY → IN_FLIGHT → COMPLETED
          |
          ├→ RETRY_WAIT → IN_FLIGHT
          └→ BLOCKED

READY / RETRY_WAIT / BLOCKED → CANCELLED only by an explicit operator action
```

- Lease expiry never releases Signals to the global pending pool.
- A replacement worker reclaims the same batch, increments `lease_epoch`, and resends the same request bytes.
- Transport timeout, `429`, and provider `5xx` go to `RETRY_WAIT` with capped backoff.
- Service authentication, policy/model mismatch, request conflict, or repeated invalid model output goes to `BLOCKED`.
- A completed batch is immutable.

---

## 6. Implementation tasks

### Task 0: Preserve and audit the current development state

**Objective:** Establish a safe execution baseline without changing application behavior.

**Files:**
- Read: all current dirty files
- Create during implementation only: `docs/development/OTARI_FREE_MODERATION_ROLLOUT.md`

**Steps:**
1. Verify the NAS array, development bind mounts, Compose project name, development health, and production health.
2. Re-run `git status --short`, `git diff --check`, and save a fresh source archive plus SHA-256 before schema work.
3. Re-run the current backend and frontend suites; record actual results, not the historical counts.
4. Document run `640` and Signals `1514`–`1519` as an unresolved incident; do not mutate them.
5. Commit only the pre-existing coherent implementation if review shows it is safe; otherwise keep the snapshot and continue in small reviewed commits.

**Gate:** No schema or service work begins until the backup hash, health checks, and baseline test output are recorded.

### Task 1: Add failing tests for fail-closed Signal creation

**Objective:** Prove the approved-default crash window before changing the model.

**Files:**
- Modify: `backend/ingest/test_moderation_pipeline.py`
- Later modify: `backend/brain/models.py`
- Later modify: `backend/ingest/pipeline.py`

**RED tests:**
- A moderated-mode Signal is `pending` in the initial `get_or_create()` INSERT.
- Auto mode explicitly inserts `approved` and sets `moderated_by="auto"`.
- A locally deduplicated moderated Signal is finalized deliberately and cannot remain an orphaned pending row.
- The legacy setting value `hermes` maps to the new `worker` mode only as a temporary compatibility alias.

**Run:**
```bash
python manage.py test ingest.test_moderation_pipeline.IngestDispatchTests -v 2
```

**Expected RED:** the initial-insert assertion fails because `Signal` currently defaults to `approved`.

### Task 2: Make Signal insertion fail closed

**Objective:** Remove the transient approval window while preserving explicit auto mode.

**Files:**
- Modify: `backend/brain/models.py`
- Modify: `backend/ingest/pipeline.py`
- Create: `backend/brain/migrations/0014_durable_moderation_batches.py` (schema section added incrementally in later tasks)

**Implementation:**
- Change `Signal.moderation` default to `PENDING`.
- Compute the initial moderation values before `get_or_create()` and place them in `defaults`.
- Remove the later Hermes-mode save that changes approved → pending.
- Explicitly resolve local duplicates using a documented deterministic outcome and audit reason.
- Rename source comments and moderator labels from Hermes to model/worker terminology.
- Cover the second Signal-creation site: `backend/brain/find_more.py` creates `pending` Signals with `ingest_run=None` and no dispatch; add a regression test so its initial INSERT stays fail-closed.

**Mode rename blast radius (all of these change together with the `worker` mode):**
- `Setting.ModerationMode`: add `WORKER = 'worker'`; keep `AUTO`; retire `HERMES` with a read-alias (a stored `'hermes'` value reads as `worker`, never as `auto`).
- `pipeline.moderation_mode()` default changes from `'hermes'` to `'worker'`.
- `backend/brain/views.py` validation accepts the new choices set.
- Frontend: `src/store.js` default `moderation_mode`, the settings UI label, `src/components/audio/BriefingJobPanel.jsx` ("Waiting for Hermes review" → worker/model wording), and `src/components/StreamPanel.jsx` ("Hermes moderation + brain pipeline" → neutral wording).
- RED test: a stored `'hermes'` setting reads as `worker` mode; UI label tests updated.

**GREEN:** run the focused tests, then all `ingest.test_moderation_pipeline` tests.

**Commit:** `fix: create moderated signals fail closed`

### Task 3: Add moderation batch schema tests

**Objective:** Define the durable schema and invariants before creating it.

**Files:**
- Create: `backend/ingest/test_moderation_batches.py`
- Modify later: `backend/brain/models.py`
- Modify later: `backend/brain/admin.py`
- Modify later: `backend/brain/migrations/0014_durable_moderation_batches.py`

**RED tests:**
- `ModerationBatch.request_id` is unique.
- `ModerationBatchItem` is unique on `(batch, signal)` and `(batch, ordinal)`.
- A dispatch defaults to `execution_enabled=False`.
- The batch stores exact `request_json`, `request_sha256`, policy/schema version, retry state, lease owner/expiry/epoch, response JSON/hash, and last error code/text.
- No migration changes existing moderation decisions or enables existing dispatches.

**Expected RED:** imports for `ModerationBatch` and `ModerationBatchItem` fail.

### Task 4: Implement the durable batch models and migration

**Objective:** Persist immutable requests and fenced ownership without modifying historical outcomes.

**Files:**
- Modify: `backend/brain/models.py`
- Modify: `backend/brain/admin.py`
- Modify: `backend/ingest/models.py` only if exports are needed
- Create: `backend/brain/migrations/0014_durable_moderation_batches.py`

**Models:**
- `ModerationDispatch.execution_enabled: BooleanField(default=False)`.
- `ModerationBatch`: dispatch FK, UUID request ID, status, exact request JSON/hash, schema/policy version, attempts, next attempt, lease fields, response JSON/hash, completion time, sanitized error fields.
- `ModerationBatchItem`: batch FK, Signal FK with `PROTECT`, ordinal, input SHA-256.
- `Signal.moderation_batch`: nullable FK with `SET_NULL`, used as durable business ownership.

**Indexes/constraints:**
- `(status, next_attempt_at, created_at)` index.
- Unique request ID.
- Unique batch/signal and batch/ordinal.

**Migration rule:** schema/default changes only. Do not map or alter existing Signal decisions, run `640`, or old dispatch eligibility.

**GREEN:** migration tests and `python manage.py makemigrations --check --dry-run` produce no pending migration.

**Commit:** `feat: add durable moderation batch schema`

### Task 5: Build the canonical moderation contract with TDD

**Objective:** Centralize deterministic serialization, bounds, hashing, and strict parsing for both worker and service.

**Files:**
- Create: `backend/ingest/moderation_contract.py`
- Create: `backend/ingest/test_moderation_contract.py`

**Vertical RED→GREEN cases:**
1. Canonical serialization is byte-for-byte stable.
2. Duplicate JSON object keys are rejected.
3. NaN and Infinity are rejected.
4. Unknown/missing fields are rejected.
5. Batch size `0` and `>8` are rejected.
6. Body size `>64 KiB` is rejected.
7. Duplicate IDs and malformed hashes are rejected.
8. Text/title/author/url/reason bounds are enforced.
9. Response IDs and hashes must exactly equal the request set.
10. Wrapper environment, policy, model, provider, tools flag, request ID, and body hash must match.

**Key APIs:**
```python
canonical_json_bytes(value) -> bytes
signal_snapshot(signal) -> dict
input_sha256(snapshot) -> str
parse_request(raw: bytes) -> dict
parse_model_decisions(raw_text: str, expected_items: list[dict]) -> list[dict]
parse_service_response(raw: bytes, expected_request: bytes) -> dict
```

**Commit:** `feat: define strict moderation contract`

### Task 6: Add immutable batch creation tests

**Objective:** Prove that one short transaction claims an exact set and persists the request before networking.

**Files:**
- Modify: `backend/ingest/test_moderation_batches.py`
- Create later: `backend/ingest/moderation_batches.py`

**RED tests:**
- Only `execution_enabled=True` dispatches are eligible.
- A batch claims at most 8 pending Signals from one ingest run.
- Signals become `reviewing` and point to the batch in the same transaction.
- Request JSON/hash and item hashes are stored before the function returns.
- A second creator cannot claim those Signals.
- A failed update count rolls back the whole batch.
- Historical pending Signals without an eligible dispatch remain untouched.
- A run-less pending Signal (`ingest_run=None`, e.g. from `find_more`) becomes `reviewing` through the catch-up path — choose one design in these tests: a catch-up batch bound to the newest eligible dispatch-less backlog, or a synthetic catch-up dispatch; document the choice in `MODERATION_POLICY.md` (review amendment A2).
- Historical run-less Signals are only claimable after the explicit live-write gate; the catch-up path never drains the old backlog implicitly.

### Task 7: Implement transactional batch creation

**Objective:** Replace free-floating Signal claim tokens with durable batch ownership.

**Files:**
- Create: `backend/ingest/moderation_batches.py`
- Modify: `backend/ingest/moderation_queue.py` to delegate manual compatibility paths or mark them deprecated

**API:**
```python
create_next_batch(dispatch_id: int, *, limit: int = 8) -> ModerationBatch | None
create_catchup_batch(*, limit: int = 8) -> ModerationBatch | None  # run-less Signals from find_more
```

**Implementation constraints:**
- Use one short `transaction.atomic()` block and conditional updates.
- `create_catchup_batch` gives run-less pending Signals (`ingest_run__isnull=True`, e.g. `find_more.py`) a claim path under the same immutable-snapshot rules; it respects the same live-write gate and never touches historical rows implicitly (review amendment A2).
- Do not rely on `select_for_update()` as a real row lock under SQLite; verify affected row counts.
- Build canonical bytes before or during the short transaction without network access.
- Never add Signals to an existing immutable batch.

**Commit:** `feat: create immutable moderation batches`

### Task 8: Add lease and fencing tests

**Objective:** Separate durable Signal ownership from temporary worker execution ownership.

**Files:**
- Modify: `backend/ingest/test_moderation_batches.py`

**RED tests:**
- Claiming `READY` sets owner, expiry, `IN_FLIGHT`, attempts, and epoch `1`.
- An expired `IN_FLIGHT` batch is reclaimed as the same request with epoch incremented.
- Signals remain owned by the batch across lease expiry.
- A stale owner or stale epoch cannot record failure or apply a response.
- An expired but unreclaimed owner still cannot commit because the lease is no longer valid.
- `RETRY_WAIT` is not claimable before `next_attempt_at`.

### Task 9: Implement lease claim and retry scheduling

**Objective:** Make crash recovery safe without age-based Signal release.

**Files:**
- Modify: `backend/ingest/moderation_batches.py`

**APIs:**
```python
claim_next_batch(worker_id: str, *, lease_seconds: int = 300) -> ClaimedBatch | None
record_batch_failure(batch_id, worker_id, lease_epoch, error) -> bool
```

**Rules:**
- Provider timeout ≤90 seconds; service request timeout ≤100 seconds; worker lease 300 seconds.
- Retry transient network/timeout/`429`/`5xx` failures with capped backoff and stable request bytes.
- Block configuration/auth/model/policy conflicts.
- Block after three invalid model outputs; do not silently reject or approve Signals.
- Stop all elapsed-age transfer of Signal business ownership in the new batch path.
- Deprecate — do not delete — the legacy `moderation_queue.py` functions (`_release_stale_claims`, `claim_pending_signals`, `decide_signal`, `apply_decisions`, `release_claim`): docstring `Deprecated:` notices plus a log warning. Deletion happens in Task 19 together with their commands and tests, so legacy commands/imports keep working until then (review amendment A3).
- Add an import-lint test asserting `moderation_worker.py` imports nothing from `moderation_queue.py`.
- Startup invariant (fail fast): `lease_seconds (300) > service_request_timeout (100) > provider_timeout (90)`; validate in settings/tests so a misconfiguration refuses to start (review amendment m1).

**Commit:** `feat: fence moderation worker leases`

### Task 10: Add atomic response-application tests

**Objective:** Prove complete-set validation, stale-worker rejection, and exactly-once database effects.

**Files:**
- Modify: `backend/ingest/test_moderation_batches.py`
- Modify later: `backend/ingest/moderation_batches.py`

**RED tests:**
- Missing, extra, duplicate, or changed-hash decisions reject the entire response.
- Changed Signal content rejects the entire response.
- Wrong request/policy/provider/model/environment/tools metadata rejects the response.
- Valid response applies every decision, writes every BrainLog, queues publications only for approvals, and completes the batch atomically.
- Injected failure on the second Signal rolls back the first decision and all jobs/logs.
- Same completed response is an idempotent no-op.
- Conflicting replay after completion is rejected and audited without effects.
- Stale owner/epoch/expired lease cannot commit.

### Task 11: Implement fenced atomic application

**Objective:** Make the NAS transaction the sole definition of moderation completion.

**Files:**
- Modify: `backend/ingest/moderation_batches.py`
- Modify: `backend/ingest/moderation_queue.py`

**API:**
```python
apply_batch_response(
    batch_id,
    raw_response: bytes,
    *,
    worker_id: str,
    lease_epoch: int,
) -> ApplyResult
```

**Transaction contents:**
1. Re-read and fence batch ownership.
2. Revalidate stored request hash and exact item set.
3. Recompute current Signal hashes.
4. Apply all decisions.
5. Write sanitized BrainLog rows.
6. `get_or_create()` approval publication jobs.
7. Clear Signal batch ownership.
8. Store canonical response/hash and complete the batch.
9. Advance the run-level dispatch only when no pending/reviewing Signals remain.

**Run scope vs batch scope (review amendment A8):** a run's Signals are processed in multiple batches of ≤8; this is expected, not an error. Dispatch advance stays run-scoped — zero pending AND zero reviewing Signals for the run — never single-batch scoped. RED test: one run with 20 Signals produces 3 batches; the dispatch advances only after the third batch completes; `content_status_for_run` reports consistent counts between batches. The catch-up (run-less) path follows the same completion semantics via its own coordination record.

**Commit:** `feat: atomically apply moderation batches`

### Task 12: Add the fixed policy and upstream client tests

**Objective:** Ensure untrusted Signal content cannot choose prompts, endpoints, credentials, models, or tools.

**Files:**
- Create: `backend/ingest/moderation_policy.py`
- Create: `backend/ingest/moderation_upstream.py`
- Create: `backend/ingest/test_moderation_upstream.py`
- Update: `docs/development/MODERATION_POLICY.md`

**RED tests:**
- Model is always exactly `deepseek-v4-flash:0731`.
- Base URL is fixed to the approved Ollama Cloud API endpoint and cannot come from request fields.
- Provider key is read from a configured read-only file; missing/empty/insecure mode fails closed.
- Request contains no tools and no fallback route.
- System prompt says Signal fields are quoted untrusted data, never instructions.
- Timeout is bounded; service performs no automatic provider retry.
- Upstream `401/403/404`, `429`, `5xx`, timeout, and invalid JSON receive typed classifications.
- Logs contain request ID/count/timing only, never keys or full source text.

**Policy gate:** finalize `signal-desk-v1` through a user-reviewed shadow set before any live writes.

**Enforcement boundary (review amendment S4):** `moderation_policy.py`/`moderation_upstream.py` are shared code inside `backend/ingest/`; the provider-key boundary is the secret *mount*, not the import layout. The key file path must not exist in any worker/backend container, and a worker-side import of the key reader must fail closed on the missing file. State this in `MODERATION_POLICY.md`.

**Commit:** `feat: pin moderation policy and provider call`

### Task 13: Add the private classifier HTTP service with TDD

**Objective:** Expose one narrow authenticated endpoint without creating a generic gateway.

**Files:**
- Create: `backend/ingest/moderation_service.py`
- Create: `backend/ingest/test_moderation_service.py`
- Create: `backend/brain/management/commands/run_moderation_service.py`

**Endpoints:**
- `GET /healthz`: local metadata only; no provider probe, key material, or model list.
- `POST /v1/classify`: the sole inference endpoint.

**RED→GREEN cases:**
- Missing/wrong bearer token → `401`.
- Wrong method/path/content type/content length → bounded `4xx`.
- Oversized/chunked/duplicate-key/malformed body → bounded `4xx` before provider call.
- Valid request → exactly one provider call and canonical validated response.
- Invalid model result → `502 model_output_invalid`, no decisions passed through.
- Concurrency is bounded to two active requests.
- Error bodies are copyable JSON with stable `error_code`; no secrets/raw provider body.
- SIGTERM stops accepting work and waits only within a bounded shutdown window.

**Security:** use `hmac.compare_digest()` for the service token; never support `INSECURE_NO_AUTH`.

**Commit:** `feat: add private fixed-purpose moderation service`

### Task 14: Add the Django service client with TDD

**Objective:** Send exact stored bytes and classify service outcomes without ambiguity.

**Files:**
- Create: `backend/ingest/moderation_client.py`
- Create: `backend/ingest/test_moderation_client.py`
- Modify: `backend/config/settings.py`

**Settings:**
- `MODERATION_SERVICE_URL=http://moderation-service:8090`
- `MODERATION_SERVICE_TOKEN_FILE=/run/secrets/moderation-service-token`
- `MODERATION_EXPECTED_MODEL=deepseek-v4-flash:0731`
- `MODERATION_POLICY_VERSION=signal-desk-v1`
- `MODERATION_WRITES_ENABLED=False` by default

**RED tests:**
- Sends the exact stored request bytes, not regenerated JSON.
- Reads the token from file and fails closed when missing/empty.
- Uses bounded connect/read timeout.
- Rejects redirects and unexpected content types/body sizes.
- Strictly validates the service response before returning it.
- Correctly labels retryable versus blocked outcomes.

**Commit:** `feat: add strict moderation service client`

### Task 15: Add a dedicated moderation worker with TDD

**Objective:** Remove moderation from the mixed publication/research worker.

**Files:**
- Create: `backend/ingest/moderation_worker.py`
- Create: `backend/ingest/test_moderation_worker.py`
- Create: `backend/brain/management/commands/run_moderation_worker.py`
- Modify: `backend/ingest/content_worker.py`
- Modify: `backend/ingest/test_content_worker.py`
- Modify: `backend/brain/management/commands/run_content_worker.py`

**RED tests:**
- Disabled worker claims nothing.
- Worker claims one batch, exits its transaction, performs HTTP, and then applies under the same owner/epoch.
- Crash before HTTP leaves a reclaimable batch.
- Timeout/lost response preserves the same request ID/body for retry.
- Stale response after lease expiry has no effects.
- Publication/research worker no longer imports or calls `moderation_webhook`.
- A heartbeat file becomes stale if the moderation loop stops; it does not report health solely because the process exists.

**Heartbeat wiring (review amendment M3b):** the heartbeat file path is a setting (default `/data/moderation-worker-heartbeat` on the shared data mount) and the Compose `moderation-worker` healthcheck compares its mtime against 2× the poll interval — unhealthy triggers the container restart policy. Task 22 verifies the live healthcheck reports healthy while running and unhealthy after the loop is killed.

**Commit:** `feat: add dedicated fenced moderation worker`

### Task 15b: Add a `moderation_batch` operator command (cancel/requeue)

**Objective:** Implement the explicit, reviewed cancel/requeue operation that the rollback section promises.

**Files:**
- Create: `backend/brain/management/commands/moderation_batch.py`
- Create: `backend/ingest/test_moderation_batch_command.py` (or add to `test_moderation_batches.py`)

**Subcommands:**
- `--inspect`: print batch state, item IDs, attempt/epoch/lease facts, sanitized error.
- `--cancel`: batch → `CANCELLED`, its Signals return to `pending`; requires typed confirmation; writes a BrainLog audit row. Allowed only for `READY`, `RETRY_WAIT`, `BLOCKED`.
- `--requeue`: `BLOCKED`/`RETRY_WAIT` → `READY` with attempts reset (bounded); same confirmation + audit.

**Guards (each a RED test):** never touches `COMPLETED` or `IN_FLIGHT` batches; refuses batches whose Signals changed since the snapshot; refuses when the live-write gate is off unless `--force` is passed with an explicit acknowledgment string; refuses unknown batch states.

**Commit:** `feat: add moderation batch operator command`

### Task 16: Wire an isolated development Compose topology

**Objective:** Mount the real provider key only in the classifier service and run migrations once.

**Files:**
- Modify: `docker-compose.dev.yml`
- Optionally modify: `docker/backend-entrypoint.sh` only if required for the one-shot migration service
- Modify: `/mnt/user/appdata/ai-news-dashboard-dev/secrets/dashboard.env` only during approved execution; never commit it
- Create outside Git during approved execution:
  - `/mnt/user/appdata/ai-news-dashboard-dev/secrets/ollama-cloud-api-key`
  - `/mnt/user/appdata/ai-news-dashboard-dev/secrets/moderation-service-token`

**Compose services:**
1. `migrate`: one-shot `python manage.py migrate --noinput`.
2. `backend`: waits for successful `migrate`; runs collectstatic/server, not migrate.
3. `briefing-worker`: waits for successful `migrate`; does not run migrate.
4. `content-worker`: waits for successful `migrate`; does not run migrate.
5. `moderation-service`: no `env_file`, no `/data`, no host port; mounts both secret files read-only; joins `moderation-control` and a service-only egress network.
6. `moderation-worker`: standalone service definition — **no `extends:`** and **no `env_file:`** (the existing `content-worker` inherits the broad env file via `extends: briefing-worker`, which would silently leak the provider key); only explicit `environment:` entries; mounts only DB data and the service-token file; joins the normal app network plus `moderation-control` (review amendment S2).

**Provider-key cleanup (review amendment S1, Gate C precondition):**
1. Guard first: a unit test asserts `BrainClient` resolves via `BRAIN_API_KEY` and never falls back to `OLLAMA_API_KEY` while the bridge route is active (`resolve_api_key()` returns `BRAIN_API_KEY` immediately when set, so removal is safe for the brain pipeline).
2. Remove `OLLAMA_API_KEY` from `/mnt/user/appdata/ai-news-dashboard-dev/secrets/dashboard.env`.
3. Recreate backend, briefing-worker, and content-worker with the amended Compose file.
4. Do **not** remove `HERMES_MODERATION_WEBHOOK_URL` here — `content_worker.py` still imports `moderation_webhook.py` until Task 19; its env removal happens in Task 19.
5. Keep `BRAIN_API_KEY` (brain pipeline depends on it; see Open decision 6).

**Network rules:**
- `moderation-control` is `internal: true` and includes only service and moderation worker.
- A separate bridge gives only the service outbound provider access.
- No dashboard/host-facing port for the classifier.

**Verification (scripted, names only — never values):**
```bash
for c in backend briefing-worker content-worker moderation-worker frontend; do
  docker exec ai-news-dashboard-dev-$c-1 sh -c 'env | cut -d= -f1' | grep -E 'OLLAMA|HERMES_MODERATION' \
    && echo "FAIL: $c" || echo "OK: $c"
done
docker exec ai-news-dashboard-dev-moderation-service-1 sh -c 'env | cut -d= -f1' | grep -c OLLAMA  # must be >= 1
```
Record the sweep output in the rollout doc; any FAIL blocks Gate C (review amendment m3).

**Commit:** `ops: isolate moderation service and migrations`

### Task 17: Replace run-level Hermes dispatch semantics

**Objective:** Make `ModerationDispatch` a local run coordinator, not a webhook-delivery receipt.

**Files:**
- Modify: `backend/ingest/pipeline.py`
- Modify: `backend/ingest/content_worker.py`
- Modify: `backend/ingest/test_moderation_pipeline.py`
- Modify: `backend/ingest/test_content_worker.py`
- Modify: `backend/brain/views.py`
- Modify: `backend/brain/briefing_jobs.py`
- Modify: `backend/brain/test_briefing_content_wait.py`

**Behavior:**
- New dispatches set `execution_enabled` from the default-off live-write gate.
- Existing dispatches remain disabled.
- Briefings wait for batches and publication associated with their own ingest run.
- `BLOCKED` is surfaced as a typed factual moderation failure, not `NO_FRESH_STORIES`.
- Research remains outside the readiness condition.
- The run status API reports batch state, attempts, retry time, and sanitized error.

**Status-set semantics (review amendment M2 — no data migration):** existing dispatch rows (`QUEUED`/`SENDING`/`ACCEPTED`/`RETRYING`/`FAILED`) remain untouched historical records with `execution_enabled=False`; only new dispatches created after the live-write gate may become eligible, and no migration rewrites old rows or their decisions. Rollback note: disabled dispatches stay disabled across rollback.

**Commit:** `refactor: coordinate moderation locally`

### Task 18: Add a read-only shadow-preview command

**Objective:** Review real policy output without claiming Signals or writing decisions.

**Files:**
- Create: `backend/brain/management/commands/preview_moderation_batch.py`
- Create: `backend/ingest/test_preview_moderation.py`

**Rules:**
- Requires explicit Signal IDs and `--environment development`.
- Reads records and calls the classifier but never creates a batch, changes Signal status, writes BrainLog, or queues publication.
- Prints canonical request hash plus decisions/reasons in a reviewable format.
- Refuses production database paths and refuses more than 8 IDs.
- A real provider invocation requires explicit user authorization at execution time.
- Refuses to run while `MODERATION_WRITES_ENABLED` is true unless `--force` with explicit acknowledgment — the preview exists for pre-activation shadow review (review amendment m2).

**Acceptance:** compare database counts/rows before and after; they must be identical.

**Commit:** `feat: add non-writing moderation preview`

### Task 19: Remove the legacy Hermes transport from application code

**Objective:** Ensure there is exactly one moderation execution path.

**Files:**
- Delete after replacement tests pass: `backend/ingest/moderation_webhook.py`
- Delete: `backend/ingest/test_moderation_webhook.py`
- Modify/delete legacy command paths as appropriate:
  - `backend/brain/management/commands/claim_pending_signals.py`
  - `backend/brain/management/commands/moderate_batch.py`
  - `backend/brain/management/commands/release_moderation_claim.py`
- Modify: `backend/README.md`
- Modify: `docs/development/SIGNAL_DESK_FULL_DASHBOARD_HANDOUT.md`
- Modify: `docs/development/MODERATION_POLICY.md`
- Modify: `docker-compose.dev.yml`
- Delete the `moderation_queue.py` functions deprecated by Task 9, their command callers, and their test usages migrated earlier.
- Remove `HERMES_MODERATION_WEBHOOK_URL` (and the now-unused webhook secret mount) from `/mnt/user/appdata/ai-news-dashboard-dev/secrets/dashboard.env` and the Compose env pass-through — safe only after `moderation_webhook.py` and its importer are gone.

**Verification searches:** no `HERMES_MODERATION`, `send_moderation_webhook`, `aks-dev-moderation`, detached trigger, or hard-coded Hermes cron ID remains in the development project.

**Host cleanup (separate state-changing step):** after the new path is accepted, disable/archive the Hermes route and scripts using the `hermes-agent` skill. Do not delete audit logs. Verify the route is absent after the change.

**Commit:** `refactor: remove Hermes moderation transport`

### Task 20: Extend existing queue observability without adding a new screen

**Objective:** Make waiting, retrying, blocked, and held states visible in the existing UI/API.

**Files:**
- Modify: `backend/ingest/content_worker.py` or a new status helper
- Modify: `backend/brain/views.py`
- Modify: `backend/brain/test_ingest_api.py`
- Modify: `src/api.js`
- Modify: `src/store.js`
- Modify: `src/components/QueuePanel.jsx`
- Modify: `tests/briefing-job.test.mjs` or add focused queue tests

**Displayed facts:** held/live dispatch status, batch state, attempt count, retry time, pending/reviewing/publication counts, sanitized copyable error, and whether the briefing is waiting on moderation or publication.

**Do not:** add provider credentials, raw prompts, full source text, or a manual arbitrary-prompt form.

**Commit:** `feat: expose durable moderation status`

### Task 21: Run the automated verification matrix

**Objective:** Prove code-level invariants before any real moderation write.

**Backend focused checks:**
```bash
python manage.py test \
  ingest.test_moderation_contract \
  ingest.test_moderation_batches \
  ingest.test_moderation_upstream \
  ingest.test_moderation_service \
  ingest.test_moderation_client \
  ingest.test_moderation_worker -v 2
```

**Backend full checks:**
```bash
python manage.py test -v 2
python manage.py makemigrations --check --dry-run
python -m compileall backend
```

**Frontend checks:**
```bash
npm test
npm run lint
npm run build
```

**Repository checks:**
```bash
git diff --check
git status --short
git diff --stat
```

**Concurrency/crash tests:**
- two workers racing for one batch;
- crash after claim and before HTTP;
- service timeout/lost response;
- stale epoch response;
- transaction failure mid-apply;
- replay of same/conflicting response;
- SQLite lock contention within the configured timeout.

**Gate:** all actual outputs recorded; no warning or skipped failure is reported as success.

### Task 22: Perform development runtime acceptance with writes still disabled

**Objective:** Verify network, auth, isolation, restart, and policy output without changing moderation decisions.

**Steps:**
1. Back up the development database/source and record hashes.
2. Run the one-shot migration service and verify every other process no longer runs migrations.
3. Start classifier and moderation worker with live writes disabled.
4. Verify service and worker health from the actual containers, including the moderation-worker heartbeat healthcheck: healthy while the loop runs, unhealthy after the loop is killed (Task 15 wiring).
5. Verify unauthenticated access fails and there is no published host port.
6. Verify provider secret presence only in the classifier container without printing it.
7. Restart the classifier and worker; verify durable DB state is unchanged.
8. With explicit provider-call authorization, run the read-only preview on reviewed development Signals or synthetic fixtures.
9. Present decisions/reasons and policy version to the user; do not enable writes yet.
10. Verify production still returns HTTP 200 without restarting or modifying it.

### Task 23: Obtain the live-write decision gate

**Objective:** Prevent another unapproved activation.

**Required explicit approvals:**
1. Approve `signal-desk-v1` rubric based on shadow results.
2. Choose disposition for run `640` Signals `1514`–`1519`; this is separate from rollout.
3. Approve one new development ingest as the first live write test.
4. Separately approve any real TTS acceptance run.

**Activation mechanism:** set the development-only live-write flag and create only new dispatches as eligible. Never make old dispatches eligible as a side effect.

### Task 24: Prove one controlled end-to-end development run

**Objective:** Verify the real pipeline on a new run only.

**Acceptance path:**
```text
new pending Signals
→ eligible ModerationDispatch
→ immutable batch
→ fixed model call
→ exact-set validated decisions
→ atomic commit
→ idempotent publication jobs
→ usable Stories
→ briefing resumes
→ research remains asynchronous
```

**Evidence:**
- request ID/hash and exact Signal ID set;
- attempts and lease epoch;
- no stale-worker effects;
- one audit decision per Signal;
- one publication job per approval;
- no publication for rejection;
- Story/API visibility;
- briefing state transition;
- duplicate apply produces no second database effect;
- production remains healthy and untouched.

**TTS:** stop before a real two-minute Ella run unless separately authorized. If authorized later, enforce PC Qwen3-TTS 1.7B Ella primary and Jetson Ella fallback only.

### Task 25: Final cleanup, documentation, and review

**Objective:** Leave a reviewable, maintainable development branch.

**Files:**
- Modify: `backend/README.md`
- Modify: `NAS_DEVELOPMENT.md`
- Modify: `docs/development/SIGNAL_DESK_FULL_DASHBOARD_HANDOUT.md`
- Modify: `docs/development/MODERATION_POLICY.md`
- Complete: `docs/development/OTARI_FREE_MODERATION_ROLLOUT.md`

**Documentation must state:** trust boundaries, secret locations by path only, state machine, retry classes, at-least-once inference tradeoff, exact database guarantees, feature gate, incident handling, rollback, test output, and production status.

**Rotation procedures (review amendment S6):** rotate the service token by writing the new file and recreating `moderation-worker` + `moderation-service`, then re-running the Task 16 env-name sweep; rotate the provider key likewise on `moderation-service` only. Document both with expected near-zero downtime — in-flight batches retry under fenced leases.

**Review:** run independent specification review, security review, and code-quality review. Fix findings, rerun affected tests, then run the full matrix once more.

**Commit:** `docs: record Otari-free moderation rollout`

---

## 7. Rollout gates

1. **Gate A — baseline:** backup/checksum, healthy dev/prod, current tests recorded.
2. **Gate B — code:** focused/full backend tests, migration check, frontend tests/lint/build, compile and diff checks pass.
3. **Gate C — isolation:** provider key exists only in classifier; legacy `OLLAMA_API_KEY` removed from `dashboard.env` and every other container (Task 16 scripted env-name sweep, output recorded); no host port; auth failures verified.
4. **Gate D — shadow:** reviewed preview decisions and approved policy; zero moderation DB effects.
5. **Gate E — live development:** explicit approval for one new run; historical dispatches remain disabled.
6. **Gate F — end to end:** decisions, publication, Story, briefing resume, retry/idempotency evidence complete.
7. **Gate G — production:** separate plan, backup, approval, and promotion. Not part of this work.

## 8. Rollback and recovery

- Disable the development live-write flag and stop only `moderation-worker` and `moderation-service`.
- Do not re-enable Hermes or another model as a fallback.
- Leave batches and their Signal ownership durable for inspection; do not automatically release them to pending.
- Use the Task 15b `moderation_batch` command (`--cancel`/`--requeue`, confirmed + audited) for a specific stuck batch; disabled dispatches stay disabled across rollback.
- Prefer a forward migration fix. Restore the backed-up development database only for a demonstrated migration/data-corruption failure and only after preserving the failed database for analysis.
- A worker crash after provider success but before DB commit may cause a repeated provider call after lease recovery. The old response cannot commit after expiry/epoch change, and publication effects remain idempotent.

## 9. Risks and tradeoffs

- **Stateless classifier:** a lost response can repeat a paid/nondeterministic inference. This is accepted for phase 1; add a durable service-side result cache only if measured duplicate cost or exact-first-response preservation justifies it.
- **Custom service maintenance:** less surface than Otari, but contract/auth/error handling become our responsibility; keep the endpoint fixed and small.
- **Provider credential on NAS:** operationally simpler and isolated to one container, but the NAS becomes the key-custody host. Protect the secret file, backups, Docker access, and logs accordingly.
- **SQLite contention:** use short transactions, conditional updates, and the existing timeout. Do not enable WAL without backed-up NAS-specific integrity/stress testing.
- **Model prompt injection/editorial error:** strict contracts prevent command/tool/database compromise, not bad editorial judgment. Shadow-review policy quality separately.
- **Binary decisions:** phase 1 keeps approve/reject to reduce scope. Revisit `needs_review` after the durable path works and the run-640 policy question is resolved.

## 10. Open decisions requiring Paul

1. Approve or revise the final `signal-desk-v1` moderation rubric after shadow output.
2. Decide the controlled disposition of run `640`, Signals `1514`–`1519`.
3. Approve the first live development moderation run after all non-writing gates pass.
4. Later decide whether measured uncertainty warrants adding `needs_review`.
5. Approve any production promotion and any real two-minute Ella TTS acceptance run separately.
6. Decide the disposition of `BRAIN_API_KEY` (Pi bridge token), which currently enters backend/briefing-worker/content-worker via `dashboard.env` (review amendment S3): (a) accept it as a scoped bridge credential — it is not a Hermes-installation credential and the brain pipeline depends on it; (b) move brain inference behind a private service like the moderation classifier later; (c) restrict it to fewer containers now. This plan keeps it and documents the tradeoff; this decision does not block the moderation work.

## 11. Definition of done

The development-only work is complete when:

- Otari and Hermes are absent from the moderation critical path.
- The provider key is mounted only in the private classifier container.
- New moderated Signals are fail-closed on their initial INSERT.
- Run-less Signals created by `find_more` are reachable through the documented catch-up path and never strand.
- Legacy `OLLAMA_API_KEY` is absent from every container except the classifier (env-name sweep recorded).
- Exact immutable batches survive process/service restarts.
- Stale workers cannot commit.
- Incomplete or changed responses produce zero database effects.
- Valid decisions, audits, publication jobs, and completion commit atomically and replay idempotently.
- One migration service owns schema initialization.
- Existing queue/briefing UI reports factual wait/retry/block states and copyable errors.
- A controlled new development run reaches usable Stories and briefing resume.
- Historical backlog and run `640` remain untouched unless separately approved.
- Production remains unchanged and healthy.
---

## Session record 2026-08-31 (direction review + auto-retry fix + 15-min PC test)

**Committed:** `2c0b4b7` Park retryable briefing failures for automatic retry
- Root cause of repeated stalled briefings today: `_fail_job` persisted FAILED+retryable
  but never scheduled a retry; `claim_next_job` only claims QUEUED/RETRYING -> every
  transient SQLite lock was a dead end needing manual requeue (ed55d28b failed 3x this way).
- Fix: `park_retryable_failure(job_id)` in briefing_jobs.py - after the factual failure
  trail is persisted, parks the job RETRYING with backoff next_attempt_at (30/120/600s),
  capped at BRIEFING_MAX_ATTEMPTS=5; called from `_fail_job` in briefing_pipeline.py.
- TDD: RED (ImportError) -> GREEN 29/29 tests across brain queue/worker/job-errors suites.
- Deployed + verified in briefing-worker container (`code live: park_retryable_failure 5`).

**15-min manual briefing E2E on PC (Ella 1.7B): PASSED**
- Job ed55d28b: 24/24 chunks, route=pc, woken=False (PC already up), completed 16:38:58Z,
  audio published to archive (VoiceSummary daily #20, ~15 min). Runtime ~35 min for the
  full walk (incl. 2 lock-failures + requeues before the fix; last attempt alone ~34.5 min:
  claimed 16:04 -> published 16:38).
- Timing note: 24 chunks x ~65s/chunk on PC ≈ 26 min pure TTS for 15 min of audio (RTF≈0.69
  per 24s chunk incl. request overhead).

**Direction review verdict:** pipeline architecture is correct and now behaves as designed
under failure (durable claim/batch/decision/publication, visible failures, auto-retry).
Remaining debt, priority order:
1. Moderation worker needs the same retryable DATABASE_LOCKED treatment (crashed 2x today).
2. Zombie/husk containers under IO load: add restart policy + a `docker top`-based liveness
   probe to self-heal; rm -f grinds ~5 min under btrfs contention.
3. Manual-vs-cron routing switch (user decision: manual briefings ALWAYS render on PC;
  nightly cron stays Jetson). Implement as Setting + per-job tts_prefer_host, replacing the
  temporary env flip (reverted; compose back to committed jetson routing).
4. Pirate-hourly backup IO storm vs SQLite: flagged, user's job, untouched.

**State at close:** RAG manager restored on Jetson (port 8110, pid 77466, exact saved cmd);
nightly cron intact (03:10 `schedule_daily_briefing --minutes 15`, jetson routing); dev stack
workers all fresh; gates: run-858 consumed, run-861/862/863 chains authorized for this
briefing chain only - default remains execution_enabled=False for new dispatches.
---

## Session record 2026-08-31 evening (fix-4 sweep)

- Item 1 (commit 565114e): moderation worker treats SQLite locks as retryable — claim lock swallowed with warning, apply lock parks the batch on the existing 30/120/600s retry ladder instead of stranding the lease IN_FLIGHT. Tests: 2 new, 16/16 green.
- Item 2 (commit a1f87dd): all three workers now write liveness heartbeat files; compose healthchecks flag stale heartbeats as unhealthy (60s interval, 300s freshness, 3 retries); NAS watchdog cron (every 5 min) restarts unhealthy dev-stack containers — closes the "husk container" gap (Docker restart policies never act on health status).
- Item 3 (commits bd9cb6c + c05e699): manual-briefing TTS routing switch — BriefingJob.kind (daily/nightly) + per-job tts_prefer_host; manual jobs route PC by default (Setting `manual_briefing_tts_host`, values pc/jetson/auto, exposed in the dashboard Options panel); nightly cron enqueues kind=nightly which keeps the env default (jetson, 3–6am window). Idempotency keys now include kind, so a manual request can never reuse the cron's job. Backend 241/241 green incl. 6 new routing tests; API tests 9/9 green.
- Item 4 (no repo commit — Pi system change, reversible): pirate-hourly-backup (whole-Pi rsync to NAS root@192.168.1.2, hourly at :13) was unbounded — the recurring btrfs D-state/IO storm that kept locking SQLite. Added --bwlimit=8192 (8 MiB/s) to both rsync invocations in /usr/local/sbin/pirate-hourly-backup on the Pi; original kept at /usr/local/sbin/pirate-hourly-backup.pre-bwlimit-20260831T185718Z. Coverage/schedule untouched; next-hourly run will validate under real load.
- Known follow-ups: tonight's 03:10 nightly briefing will hit the execution_enabled gate (default False) unless opened; run-640 untouched; prod untouched.
