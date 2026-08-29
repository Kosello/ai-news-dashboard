# Review-Amendment Plan: Otari-Free Moderation Pipeline Plan

> **For Hermes:** Execute Phase A tasks A1–A11 in order, then run the Phase C consistency verification. Phase A is editorial (one markdown document); Phase B notes code-level facts verified during review; no application code changes in this plan — the amended main plan governs those.

**Goal:** Fold all verified review findings into `2026-08-29_100003-otari-free-moderation-pipeline.md` so the plan is internally consistent and execution-ready, without disturbing its task numbering or its gates.

**Architecture:** Treat the NAS copy (`docs/development/otari-free-moderation-plan.md` on the dev source tree, branch `fix/durable-moderation-handoff`) as the canonical document; regenerate the local `.hermes/plans/` mirror from it after amendment. Insert new tasks with letter suffixes (`15b`, `16b`, `19b`) instead of renumbering, because the main plan cross-references task numbers in its gates and review sections.

**Tech stack:** plain markdown edits, `grep`/`diff` verification over `ssh nas`, no code execution against the dev stack, production untouched.

---

## 0. Verified findings this plan implements

| ID | Finding | Severity | Disposition |
|----|---------|----------|-------------|
| S1 | `OLLAMA_API_KEY` live in backend/briefing-worker/content-worker via `dashboard.env`; plan never removes it; Gate C would fail | blocker | Amend Task 16 (A1) |
| B1 | `find_more.py` Signals have `ingest_run=None`, no dispatch → never moderated | blocker | Amend Task 2 (A2) |
| S2 | `extends:`/`env_file:` inheritance trap for `moderation-worker` | major | Amend Task 16 (A1) |
| S3 | `BRAIN_API_KEY` (Pi bridge token) in all three containers — constraint tension | major | Open decision for Paul (A10) |
| M1/M2b | Task 9 removes `_release_stale_claims` while legacy commands/tests exist until Task 19 | major | Amend Task 9 (A3) |
| M2 | `ModerationDispatch` semantics change lacks status-set statement | major | Amend Task 17 (A4) |
| M3 | Rollback promises cancel/requeue; no task implements it | major | New Task 15b (A5) |
| M3b | Heartbeat test-only; no Compose healthcheck wiring | major | Amend Task 15 (A6) |
| M3c | Mode rename blast radius unlisted (choices, views, frontend, labels) | major | Amend Task 2 (A7) |
| M4 | Chunked batches vs run-level dispatch advance ambiguity | major | Amend Task 11 (A8) |
| m1 | Lease/timeout invariant not stated as invariant+test | minor | Amend Task 9 (A9) |
| m2 | Preview command doesn't verify writes-disabled at runtime | minor | Amend Task 18 (A9) |
| m3 | Env-name sweep is prose, not scripted | minor | Amend Task 16 (A1) |
| S4 | Provider-key reader separation is mount-enforced, not import-enforced | minor | Amend Task 12 (A9) |
| S5 | Threat model buried in Task 25 docs | minor | Move to header (A9) |
| S6 | No token/key rotation procedure | minor | Amend Task 25 (A9) |

## 1. Code facts verified during review (do not re-verify)

- `dashboard.env` defines exactly: `BRAIN_API_KEY`, `HERMES_MODERATION_WEBHOOK_URL`, `NEWS_DASHBOARD_SECRET_KEY`, `OLLAMA_API_KEY`. Confirmed `OLLAMA_API_KEY` present by name in all three live dev containers.
- `brain/client.py resolve_api_key()` returns `BRAIN_API_KEY` immediately when set; `OLLAMA_API_KEY` env is only a fallback. All dev services set `BRAIN_PROVIDER=pi-hermes-bridge`, so the brain pipeline never consumes `OLLAMA_API_KEY` while `BRAIN_API_KEY` exists. Removing it is safe for the brain, **provided `BRAIN_API_KEY` stays**.
- `HERMES_MODERATION_WEBHOOK_URL` sole consumer is `moderation_webhook.py` (deleted in Task 19); `content_worker.py` imports it until Task 15/19. Therefore its env removal belongs in Task 19, not Task 16.
- `find_more.py:145` creates Signals with `moderation=PENDING`, `ingest_run=None`, no dispatch.
- `Setting.ModerationMode` choices are only `auto`/`hermes`; `pipeline.moderation_mode()` hard-defaults `hermes`; `views.py` validates against choices; `src/store.js` defaults `moderation_mode: 'auto'`; UI strings say "Hermes" in `BriefingJobPanel.jsx` and `StreamPanel.jsx`.
- Legacy commands `claim_pending_signals.py`, `moderate_batch.py`, `release_moderation_claim.py` import from `ingest.moderation_queue`; `test_moderation_pipeline.py` exercises `claim_pending_signals`/`apply_decisions`.
- `BriefingWorkerLease` + `briefing_jobs.py` already implement acquire/renew/release lease with heartbeat — reference pattern for batch leases.
- Docker Compose is v2.40.3.

## 2. Phase A — amend the main plan document

All tasks edit the NAS canonical copy first, then mirror (A11). No renumbering: new tasks use letter suffixes.

### Task A1: Amend Task 16 (secrets cleanup, standalone worker, scripted sweep)

**Objective:** Make Gate C actually achievable.

**Edits to main-plan Task 16:**
1. Add step: "Remove `OLLAMA_API_KEY` from `dashboard.env` before recreating services. Precondition test: unit test asserting `BrainClient` resolves via `BRAIN_API_KEY` and never falls back to `OLLAMA_API_KEY` when the bridge route is active (guard the removal)."
2. Add step: "Do **not** remove `HERMES_MODERATION_WEBHOOK_URL` here; it is removed in Task 19 together with `moderation_webhook.py` (content-worker imports it until then)."
3. Add hard rule: "`moderation-worker` MUST be a standalone service definition: no `extends:`, no `env_file:`, only explicit `environment:` entries. `extends:` from `briefing-worker` is forbidden because it inherits the broad env file and all secret mounts."
4. Replace the prose verification with a scripted env-name sweep:
```bash
for c in backend briefing-worker content-worker moderation-worker frontend; do
  docker exec ai-news-dashboard-dev-$c-1 sh -c 'env | cut -d= -f1' | grep -E 'OLLAMA|HERMES_MODERATION' && echo "FAIL: $c" || echo "OK: $c"
done
docker exec ai-news-dashboard-dev-moderation-service-1 sh -c 'env | cut -d= -f1' | grep -c OLLAMA  # must be >= 1
```
5. Add Gate C precondition wording: sweep output recorded in the rollout doc; names only, never values.

### Task A2: Amend Task 2 (find_more Signals reachable)

**Objective:** Close the stranded-content blocker.

**Edits to main-plan Task 2 and Task 7:**
1. Add to Task 2 scope: "`find_more.py` Signals (created `pending`, `ingest_run=None`)."
2. Add to Task 7 (`create_next_batch`) an explicit second eligibility path: "Run-less pending Signals (`ingest_run__isnull=True`) are claimable by a catch-up batch created against the newest eligible dispatch-less backlog, using the same immutable snapshot rules, OR by linking them to a synthetic catch-up dispatch. Pick one design in the task's RED tests and document the choice in `MODERATION_POLICY.md`."
3. Add RED tests: a run-less pending Signal becomes `reviewing` via the catch-up path; historical run-less Signals are only claimable through the explicit live-write gate like everything else (no implicit backlog drain).

### Task A3: Amend Task 9 (defer legacy deletion to Task 19)

**Objective:** Remove the dangling-import window.

**Edits to main-plan Task 9:**
1. Replace "Remove `_release_stale_claims()`" with "Mark `_release_stale_claims()`, `claim_pending_signals()`, `decide_signal()`, `apply_decisions()`, `release_claim()` as deprecated (docstring + log warning), but do not delete them; deletion happens in Task 19 together with their commands and tests."
2. Add: "The new worker must never call these functions; add an import-lint test asserting `moderation_worker.py` imports nothing from `moderation_queue.py`."

### Task A4: Amend Task 17 (dispatch status-set statement)

**Edits to main-plan Task 17:**
1. Add a status-set table: old rows (`QUEUED/SENDING/ACCEPTED/RETRYING/FAILED`) remain historical records with `execution_enabled=False`; only new dispatches (post-gate) may become eligible. No data migration rewrites them.
2. Add to rollback section: "Disabled dispatches stay disabled across rollback."

### Task A5: Insert new Task 15b (moderation_batch operator command)

**Objective:** Implement the cancel/requeue the rollback section promises.

**Insert after Task 15:**
- Create `backend/brain/management/commands/moderation_batch.py` with `--inspect`, `--cancel`, `--requeue` subcommands.
- `--cancel`: batch → `CANCELLED`, Signals back to `pending`, requires typed confirmation, writes BrainLog audit row. Only `READY/RETRY_WAIT/BLOCKED` cancellable.
- `--requeue`: `BLOCKED/RETRY_WAIT` → `READY` with reset attempts (bounded), same confirmation + audit.
- Never touches `COMPLETED` or `IN_FLIGHT` batches; refuses batches whose Signals changed; refuses when live-write gate is off unless `--force` with explicit acknowledgment.
- RED tests for each guard.

### Task A6: Amend Task 15 (heartbeat → Compose healthcheck)

**Edits:**
1. Worker heartbeat file path becomes a setting (`/data/moderation-worker-heartbeat` on the shared data mount).
2. `moderation-worker` Compose healthcheck: `python -c` comparing heartbeat mtime within 2× poll interval; unhealthy → restart.
3. RED test already in plan; add the Compose wiring step and a runtime check in Task 22.

### Task A7: Amend Task 2 (mode rename blast radius list)

**Edits:** add explicit checklist to Task 2:
- `Setting.ModerationMode`: add `WORKER = 'worker'`; keep `AUTO`; retire `HERMES` with read-alias (stored `hermes` values read as `worker`).
- `pipeline.moderation_mode()` default → `'worker'`.
- `views.py` validation accepts new choices.
- Frontend: `store.js` default, settings UI labels, `BriefingJobPanel` ("Waiting for Hermes review" → model/worker wording), `StreamPanel.jsx` ("Hermes moderation" → neutral wording).
- Test: stored `'hermes'` setting is read as `worker` mode (alias), never as `auto`.

### Task A8: Amend Task 11 (chunked batches vs dispatch advance)

**Edits:**
1. State explicitly: "A run's Signals are processed in multiple batches of ≤8; this is expected."
2. Dispatch-advance condition stays run-scoped: zero pending AND zero reviewing for the run.
3. Add RED test: one run, 20 Signals → 3 batches; dispatch advances only after the third batch completes; `content_status_for_run` stays consistent throughout.

### Task A9: Minor amendments (m1, m2, m3 covered above; S4, S5, S6 here)

1. **S5:** Move the trust-model paragraph from Task 25 into the plan header (after Architecture): `moderation-control` is `internal: true`; only service + moderation-worker join it; plaintext HTTP + bearer is accepted because no untrusted container can reach the service; TLS/HMAC upgrade is a documented future option.
2. **S4:** Task 12 add: "The provider-key reader is shared code; the enforcement boundary is the secret **mount**, not the import layout. The key file path must not exist in any worker/backend container; a worker import of `moderation_upstream` must fail closed on missing file."
3. **S6:** Task 25 add rotation subsection: rotate service token = write new file + recreate two containers; rotate provider key = same on service only; both verified by the A1 sweep.
4. **m1:** Task 9 add invariant: `lease_seconds(300) > service_request_timeout(100) > provider_timeout(90)` asserted in settings validation at startup (fail fast on misconfiguration).

### Task A10: Add S3 to Open Decisions (BRAIN_API_KEY)

**Edit:** append to Section 10 (Open decisions requiring Paul):
- "`BRAIN_API_KEY` (Pi bridge token) currently enters backend/briefing-worker/content-worker via `dashboard.env`. The brain pipeline depends on it for classification/summarization via the Pi bridge. Options: (a) accept as scoped bridge credential (it is not a Hermes-installation credential), (b) move brain calls behind a similar private service later, (c) restrict to fewer containers. This plan does not change it; removal would break the brain pipeline."

### Task A11: Sync mirrors and verify consistency

**Steps:**
1. After A1–A10, regenerate the local mirror from the NAS canonical copy (base64-pipe method used for the original).
2. `diff` both copies; must be identical.
3. `grep -n 'Task [0-9]' ` both copies; ensure no reference points at a renumbered task (letter suffixes only).
4. Read-through checklist: every finding ID in Section 0 maps to an amendment present; gates unchanged; run-640 untouched; production untouched.

## 3. Phase B — facts that change main-plan execution (no edits beyond A-tasks)

None beyond the amendments themselves. The env-file cleanup, catch-up batches, operator command, and healthcheck all execute as part of the amended main plan's tasks (16, 2/7, 15b, 15/22), under its existing gates.

## 4. Verification

```bash
# editorial consistency
ssh nas 'grep -c "Task 1[5-9]" /mnt/user/appdata/ai-news-dashboard-dev/source/docs/development/otari-free-moderation-plan.md'
diff <(ssh nas 'cat /mnt/user/appdata/ai-news-dashboard-dev/source/docs/development/otari-free-moderation-plan.md') /home/kosello/.hermes/plans/2026-08-29_100003-otari-free-moderation-pipeline.md
# must show no differences after A11 sync
```

Acceptance: findings table fully mapped; no dangling task references; mirrors identical; gates and run-640/production constraints unchanged.

## 5. Risks

- **Renumbering drift** — mitigated by letter-suffix insertions only.
- **Mirror drift** — mitigated by regenerating the local copy from the NAS canonical in A11.
- **A1 sequencing error** (removing webhook URL too early) — mitigated by the explicit Task-19 note.
- **A2 design choice** (synthetic dispatch vs catch-up batch) — deferred to RED tests per the main plan's TDD flow; either is acceptable, must be documented in MODERATION_POLICY.md.

## 6. Definition of done

- All 16 findings have a written amendment in the main plan.
- Mirrors identical; consistency greps clean.
- Amended plan re-offered for execution via subagent-driven-development, gates unchanged.