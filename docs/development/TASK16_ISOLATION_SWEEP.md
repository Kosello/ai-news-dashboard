# Task 16 isolation verification record

Executed: 2026-08-30 (dev only; production :8002 untouched)

## Env-name sweep (names only, values never read)
- `OLLAMA_API_KEY`: removed from `secrets/dashboard.env`
  (backup: `secrets/dashboard.env.bak-before-ollama-removal-20260830T142548Z`).
- Sweep output (all containers): OK for backend, briefing-worker,
  content-worker, moderation-worker, frontend — no `OLLAMA*` env names.
- moderation-service: no `OLLAMA*` env either; the provider key is a
  read-only file mount (`/run/secrets/ollama-cloud-api-key`, 0600).
- Known remainder by plan scope: `HERMES_MODERATION_WEBHOOK_URL` /
  `HERMES_MODERATION_WEBHOOK_SECRET_FILE` still present in
  backend/briefing/content until Task 19 (webhook module still referenced by
  legacy command paths scheduled for removal there).

## Network isolation
- `moderation-control` (`internal: true`) member set = exactly
  {moderation-service, moderation-worker}. Verified via docker network inspect.
- moderation-service has no host port; both secret files mounted 0600 read-only.

## Functional checks
- `GET /healthz` from the worker network: 200
  `{"status":"ok","model":"deepseek-v4-flash:0731","policy_version":"signal-desk-v1"}`
- Unauthenticated `POST /v1/classify` -> 401; `GET` -> 405.
- moderation-worker env: `MODERATION_WORKER_ENABLED=1`,
  `MODERATION_WRITES_ENABLED=0` (live writes stay disabled), heartbeat path set.
- Brain pipeline resolves its key via `BRAIN_API_KEY` (bridge route) after the
  Ollama env removal — resolve guard verified at runtime (len 43, value not printed).

## Startup fix included
- `run_moderation_service` now accepts `--host/--concurrency`, loads the token
  from `MODERATION_SERVICE_TOKEN_FILE` at boot (fail-closed), and binds the
  configured host.
