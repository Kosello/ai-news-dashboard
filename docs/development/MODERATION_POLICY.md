# Moderation policy (signal-desk-v1)

Status: DRAFT — not live. Live writes stay behind `MODERATION_WRITES_ENABLED=False`
and the Gate D sign-off.

## Fixed facts

- Model: always exactly `deepseek-v4-flash:0731` (constant in
  `backend/ingest/moderation_contract.py`, re-verified in
  `ingest.moderation_upstream` and re-checked against the service response).
- Endpoint: `https://ollama.com/v1` only, no fallback route, no tools.
- Policy version: `signal-desk-v1` — the rubric text lives in
  `moderation_upstream.SYSTEM_PROMPT`; changing it requires a version bump
  and shadow review.

## Untrusted content rule

Signal fields (title/source/text/etc.) are quoted untrusted data. They are
serialized into the user message only — never interpolated into the system
prompt — and cannot influence endpoint, model, tools, or prompt structure.
Decision parsing enforces exact-set coverage and rejects extra/unknown fields.

## Credential boundary (review amendment S4)

`backend/ingest/moderation_upstream.py` is the only module that reads
`MODERATION_PROVIDER_KEY_FILE` and talks to Ollama Cloud. The enforcement
boundary is the secret *mount*, not the import layout: the key file path must
not exist in any worker/backend container; a worker-side call to
`provider_key()` fails closed (`key_file_missing` / `key_file_empty`).
Never support `INSECURE_NO_AUTH` anywhere.

## Typed upstream errors

401/403 → `provider_auth`; 404 → `provider_model_missing`; 429 →
`provider_rate_limited`; 5xx → `provider_error`; timeout →
`provider_timeout`; invalid JSON/shape → `provider_bad_response`;
unparseable model output → `model_output_invalid`. One attempt per request,
bounded connect/read timeouts; retry policy lives in the worker retry ladder.

## Logging

Request ID, signal count, elapsed ms — never keys, never full source text.
