# Durable Briefing Generation Implementation Plan

> **For Hermes:** Use subagent-driven-development skill to implement this plan task-by-task.

**Goal:** Make custom daily briefings reliable, ordered, resumable, observable, and capable of explaining and safely recovering from failures.

**Architecture:** Replace the synchronous `POST /api/voice/` workflow with a persistent database-backed `BriefingJob` queue and one dedicated Docker worker. HTTP requests enqueue work and return immediately; the worker runs the refresh, story selection, script composition, routed/chunked TTS, validation, and publication stages. `VoiceSummary` represents only completed, playable audio. Failures are captured as structured facts, then optionally analyzed by the configured LLM; only allowlisted safe repairs run automatically.

**Tech Stack:** Django 6.1, Django REST Framework, SQLite with one serialized worker, React/Vite, Zustand, existing Pi LLM bridge, PC/Jetson SSH TTS routes.

---

## Design decisions

1. **Jobs and playable audio are separate.** `BriefingJob` holds requested/running/failed state. `VoiceSummary` is created only after a valid final WAV exists.
2. **Generation is asynchronous.** `POST /api/briefing-jobs/` returns HTTP 202 in under two seconds.
3. **Queue order is deterministic.** Jobs are FIFO by `requested_at`; one worker claims one job at a time. Duplicate clicks reuse the active equivalent job.
4. **Progress is stage-based.** `queued → refreshing → selecting → composing → tts_planning → tts_generating → validating → publishing → completed`, with failed/cancelled terminal states.
5. **Long TTS is resumable.** Every chunk has persistent text, hash, unique seed, route, attempt count, WAV path, duration, and status. Worker restart resumes at the first incomplete chunk.
6. **Routing policy is independent of voice/model names.** Route selection is PC-online first, Jetson when PC is off, then WOL PC after Jetson failure. The job records whether it woke the PC; shutdown is permitted only when that flag is true.
7. **Errors have two layers.** Deterministic system facts are authoritative. LLM diagnosis is clearly labeled and cannot overwrite those facts.
8. **Self-healing is policy-controlled.** Safe transient actions can happen automatically. Code/config changes, destructive operations, production writes, and power actions outside the stated TTS policy require approval.
9. **Development only.** All implementation and E2E tests remain on `http://192.168.1.2:8003/`; port 8002 is read-only verification.

## Task 1: Add persistent job, event, and chunk models

**Files:**
- Modify: `backend/brain/models.py`
- Create: `backend/brain/migrations/00xx_briefing_jobs.py`
- Modify: `backend/brain/admin.py`
- Test: `backend/brain/test_briefing_jobs.py`

Add:
- `BriefingJob`: UUID, kind, requested minutes, refresh flag, status, stage, progress current/total, idempotency key, requested/started/completed timestamps, selected story IDs, script, route, voice profile, `pc_was_online`, `pc_woken_by_job`, error code/message/details, retryable, retry count, LLM diagnosis fields, linked completed `VoiceSummary`.
- `BriefingJobEvent`: job, timestamp, stage, level, code, message, structured metadata.
- `BriefingChunk`: job, ordinal, text, SHA-256, unique seed, route, status, attempts, output path, duration, error.

Tests must prove valid transitions, stable ordering, uniqueness of active idempotency keys, and that failed/incomplete jobs are not playable summaries.

## Task 2: Implement atomic FIFO claiming and worker lifecycle

**Files:**
- Create: `backend/brain/jobs.py`
- Create: `backend/brain/management/commands/run_briefing_worker.py`
- Modify: development `docker-compose.yml`
- Test: `backend/brain/test_briefing_worker.py`

Use a single worker service with the same source, data, and read-only secrets as the backend. Claim jobs in a short transaction using conditional status updates. On worker startup, recover jobs left in a running state: resume resumable stages/chunks; otherwise move them to retrying with an event. Handle SIGTERM between chunks. Do not add Redis/Celery unless measured contention later proves SQLite insufficient.

## Task 3: Replace synchronous API generation with job endpoints

**Files:**
- Modify: `backend/brain/urls.py`
- Modify: `backend/brain/views.py`
- Create: `backend/brain/serializers_jobs.py`
- Test: `backend/brain/test_briefing_api.py`

Endpoints:
- `POST /api/briefing-jobs/` → validate 2/5/15/30, dedupe active equivalent request, return 202 with job.
- `GET /api/briefing-jobs/` → active queue plus recent completed/failed jobs.
- `GET /api/briefing-jobs/<uuid>/` → status, stage, progress, events, diagnosis, actions.
- `POST /api/briefing-jobs/<uuid>/retry/`
- `POST /api/briefing-jobs/<uuid>/cancel/`
- `POST /api/briefing-jobs/<uuid>/resolve/` → execute one approved remediation action.

Keep `GET /api/voice/` for playable audio. Deprecate its POST path by delegating to job creation, never running work inline.

## Task 4: Make the content pipeline a resumable sequence

**Files:**
- Create: `backend/brain/briefing_pipeline.py`
- Modify: `backend/brain/voice.py`
- Modify: `backend/ingest/pipeline.py`
- Test: `backend/brain/test_briefing_pipeline.py`

Implement explicit stages:
1. Refresh sources and record the `IngestRun`.
2. Complete the intended moderation/classification path for this manual refresh without changing the persistent moderation preference.
3. Snapshot eligible story IDs so the job does not change beneath itself.
4. Exclude stories from the most recent **completed playable daily briefing**, not failed jobs or drafts.
5. Compose and validate the requested script.
6. Pass the validated script to TTS planning.

For 15/30 minutes, compose an outline plus bounded sections and a closing, then assemble them. This avoids one oversized LLM JSON response. Validate word count, repeated paragraphs, repeated story coverage, and malformed/truncated endings before TTS.

## Task 5: Separate voice profile from TTS route and capabilities

**Files:**
- Refactor: `backend/brain/tts.py`
- Create: `backend/brain/tts_routes.py`
- Test: `backend/brain/test_tts_routing.py`

Replace model-name dispatch with:
- `VoiceProfile` (desired voice/style)
- `TTSProvider` adapters (`PcTtsProvider`, `JetsonTtsProvider`)
- capability probes declaring supported profiles/models
- a deterministic `TTSRoutePlan`

Required route tests:
- PC online and capable → PC, no WOL, no shutdown.
- PC offline → Jetson.
- Jetson fails while PC initially offline → WOL PC, generate, then shutdown.
- PC initially online but generation fails → never shutdown it.
- WOL fails → failed job with actionable error.
- Worker restart retains `pc_woken_by_job`; cleanup performs shutdown exactly once when appropriate.

Do not claim PC support for Ella until a real short capability probe on the PC succeeds. If PC uses a different mapped voice, show that route/profile in the job UI.

## Task 6: Persist and resume chunked TTS

**Files:**
- Create: `backend/brain/tts_chunks.py`
- Modify: provider adapters
- Test: `backend/brain/test_tts_chunks.py`

Plan sentence-aligned chunks before generation. Persist each chunk before execution. Use unique per-chunk seeds, hashes, bounded per-chunk timeouts, bounded retries, and atomic `.part` → WAV promotion. Never use one global 600-second timeout for an entire 30-minute briefing. Validate each chunk and resume only missing/failed chunks. Concatenate only when all chunks pass. Run duplicate-text and duplicate-audio/hash checks before publication.

## Task 7: Publish atomically and cleanly order the library

**Files:**
- Modify: `backend/brain/briefing_pipeline.py`
- Modify: `backend/brain/views.py`
- Test: `backend/brain/test_voice_archive.py`

Write the final WAV to a temporary path, validate RIFF metadata and duration, then atomically rename it. Create `VoiceSummary` and link it to the job in one database transaction. Order:
- Queue: FIFO requested time.
- Job history: newest request first.
- Playable library: newest completion first.
- Current daily: latest completed playable daily only.

A failed job must never replace the current playable daily briefing.

## Task 8: Add structured error taxonomy and evidence capture

**Files:**
- Create: `backend/brain/job_errors.py`
- Modify: pipeline and providers to raise typed errors
- Test: `backend/brain/test_job_errors.py`

Error fields:
- code: e.g. `LLM_TIMEOUT`, `LLM_INVALID_JSON`, `NO_FRESH_STORIES`, `PC_OFFLINE`, `JETSON_TIMEOUT`, `WOL_FAILED`, `SSH_AUTH_FAILED`, `WAV_INVALID`, `WORKER_RESTARTED`
- stage and failed component
- plain-language factual message
- sanitized technical details
- retryable boolean
- attempts/routes already tried
- safe remediation actions available

Secrets, tokens, private-key paths, full prompts, and sensitive host details must be redacted before persistence or LLM analysis.

## Task 9: Add LLM diagnosis and guarded self-healing

**Files:**
- Create: `backend/brain/error_diagnosis.py`
- Modify: `backend/brain/client.py`
- Test: `backend/brain/test_error_diagnosis.py`

After a terminal failure, ask the configured LLM for strict JSON:
- `explanation`
- `likely_cause`
- `evidence_used`
- `solution_steps`
- `can_self_heal`
- `proposed_action`
- `question_for_user`
- `confidence`

The UI must label this as “AI diagnosis” and show deterministic facts separately. The LLM may propose but not directly execute tools.

Allowlisted automatic repairs:
- retry a transient LLM/TTS/SSH stage with bounded backoff
- resume incomplete chunks
- re-run capability/health probes
- clean temporary remote files
- follow the already-approved Jetson → WOL PC fallback policy

Require a user decision for:
- changing model/provider/configuration
- modifying code or Compose
- deleting completed data
- touching production
- any power action outside the existing TTS routing policy

If approval is needed, display one concrete question, for example: “Jetson timed out after chunk 8 of 31. Hermes can resume on the PC and shut it down afterward because this job will wake it. Continue?” Buttons: **Let Hermes fix it**, **Retry same route**, **Cancel**, **Show details**.

## Task 10: Rebuild the frontend around job state

**Files:**
- Modify: `src/api.js`
- Modify: `src/store.js`
- Modify: `src/App.jsx`
- Modify: `src/components/stories/BriefingCard.jsx`
- Create: `src/components/audio/BriefingJobPanel.jsx`
- Modify: `src/App.css`
- Test: frontend component/store tests or a Playwright E2E harness

UI behavior:
- Button label: `Generate around 30 min briefing` using the selected option.
- Click returns immediately and shows queue position.
- One active card shows stage, progress, route, elapsed time, and estimated remaining work when measurable.
- Disable/reuse duplicate requests instead of enqueuing duplicates.
- Completed job changes to **Play briefing**.
- Failed job shows factual error, AI explanation, solution, and the applicable self-heal question/actions.
- Existing playable briefing remains visible while a new job runs or fails.
- Story audio stays on-demand and separate from daily job controls.

Poll the job endpoint initially; WebSockets/SSE are out of scope until polling is proven insufficient.

## Task 11: Configuration cleanup and model consistency

**Files:**
- Modify: development Compose/env configuration
- Update: development handout/docs

Move `BRAIN_MODEL` out of a stale hardcoded Compose value and into the development environment source of truth. Verify it reports the currently selected configured model (`gpt-5.6-sol` at planning time) without changing production. Document all worker timeouts, retry limits, and self-heal policy.

## Task 12: End-to-end acceptance and failure drills

Run and record:
1. 2-minute job: request returns 202 quickly, completes, valid WAV and archive entry.
2. Duplicate click: one active job, same returned UUID.
3. 30-minute job: browser remains responsive; progress continues beyond normal HTTP timeout; valid final WAV eventually appears.
4. Worker restart halfway through: resumes from persisted chunks.
5. PC already on: uses PC and leaves it on.
6. PC off + Jetson succeeds: uses Jetson; no WOL/shutdown.
7. PC off + injected Jetson failure: WOL PC, generate, shutdown only because job woke it.
8. Injected LLM/TTS/SSH/WAV failures: factual error plus AI diagnosis and correct action/question.
9. Failed job never replaces current playable briefing.
10. Development `:8003` passes all tests/builds; production `:8002` remains healthy and untouched.

**Release gate:** No manual briefing button points to synchronous generation; no incomplete `VoiceSummary` can exist; every job has an auditable stage/event trail; all PC power-safety tests pass.
