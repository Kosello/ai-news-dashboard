"""Plan Task 13: private classifier HTTP service — implementation.

Stdlib-only HTTP layer (http.server in the management command); this module
holding the pure request-handling logic keeps it testable without sockets.
Django settings provide MODERATION_SERVICE_TOKEN (from mounted token file)
and the pinned model; classify_signals comes from moderation_upstream —
the provider credential is read inside that module only.
"""
import hashlib
import hmac
import json
import logging

from django.conf import settings

from ingest.moderation_contract import (
    MODEL,
    POLICY_VERSION,
    ContractError,
    MAX_BODY_BYTES,
    parse_request,
    sha256_hex,
)
from ingest.moderation_upstream import classify_signals

logger = logging.getLogger(__name__)

MAX_TOKEN_LEN = 256


class ServiceError(Exception):
    def __init__(self, status: int, error_code: str, detail: str = ""):
        super().__init__(detail or error_code)
        self.status = status
        self.error_code = error_code
        self.detail = detail or error_code


def check_token(header_value: str) -> None:
    if not header_value or not header_value.startswith("Bearer "):
        raise ServiceError(401, "unauthorized")
    expected = getattr(settings, "MODERATION_SERVICE_TOKEN", "")
    if not expected:
        # No token configured: fail closed, never open.
        raise ServiceError(401, "unauthorized")
    supplied = header_value[len("Bearer "):]
    if len(supplied) > MAX_TOKEN_LEN or len(expected) > MAX_TOKEN_LEN:
        raise ServiceError(401, "unauthorized")
    if not hmac.compare_digest(supplied.encode(), expected.encode()):
        raise ServiceError(401, "unauthorized")


def handle_request(method: str, path: str, headers: dict, body: bytes) -> dict:
    """Return {'status': int, 'body': bytes, 'ctype': str}."""
    ctype = (headers.get("Content-Type") or "").split(";")[0].strip().lower()

    if path == "/healthz":
        if method != "GET":
            raise ServiceError(405, "method_not_allowed")
        payload = json.dumps({
            "status": "ok",
            "model": MODEL_SAFE(),
            "policy_version": POLICY_VERSION,
        }).encode()
        return {"status": 200, "body": payload, "ctype": "application/json"}

    if path != "/v1/classify":
        raise ServiceError(404, "not_found")
    if method != "POST":
        raise ServiceError(405, "method_not_allowed")
    check_token(headers.get("Authorization") or "")
    if ctype != "application/json":
        raise ServiceError(415, "unsupported_media_type")
    declared_len = headers.get("Content-Length")
    try:
        declared = int(declared_len) if declared_len is not None else len(body)
    except ValueError:
        raise ServiceError(400, "bad_request", "bad content-length")
    if declared > MAX_BODY_BYTES or len(body) > MAX_BODY_BYTES:
        raise ServiceError(413, "payload_too_large")
    if declared != len(body):
        raise ServiceError(400, "length_mismatch")
    if not body:
        raise ServiceError(400, "empty_body")

    try:
        req = parse_request(body)
    except ContractError as exc:
        raise ServiceError(400, "invalid_batch", str(exc)[:300])

    request_id = req["request_id"]
    try:
        decisions = classify_signals(req["signals"], request_id=request_id)
    except Exception as exc:  # upstream/parse failures: no leakage
        logger.warning("classify failed: request=%s err=%s", request_id, type(exc).__name__)
        error_code = str(getattr(exc, "error_code", "model_output_invalid"))[:64]
        detail = str(getattr(exc, "detail", ""))[:300]
        raise ServiceError(502, error_code, detail) from exc

    out = json.dumps({
        "environment": req["environment"],
        "schema_version": req["schema_version"],
        "provider": "ollama-cloud",
        "request_id": request_id,
        "request_sha256": sha256_hex(body),
        "policy_version": POLICY_VERSION,
        "model": MODEL_SAFE(),
        "tools_used": False,
        "decisions": decisions,
    }).encode()
    return {"status": 200, "body": out, "ctype": "application/json"}


def MODEL_SAFE() -> str:
    import ingest.moderation_contract as mc
    return mc.MODEL


def handle_error_response(exc: ServiceError) -> dict:
    return {
        "status": exc.status,
        "ctype": "application/json",
        "body": json.dumps({"error_code": exc.error_code, "detail": exc.detail}).encode(),
    }