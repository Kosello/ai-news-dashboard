"""Plan Task 14: Django moderation service client (implementation).

Sends the EXACT stored batch bytes; token read from a mounted read-only file
with fail-closed semantics; bounded timeouts; strict response validation;
typed outcomes the worker can classify retryable vs blocked.
"""
import json
from dataclasses import dataclass

import requests
from django.conf import settings


_CONNECT_TIMEOUT = 5
_READ_TIMEOUT = 95  # service may spend up to ~90s at the provider; +5s margin
_MAX_RESPONSE_BYTES = 512 * 1024


class ClientError(Exception):
    def __init__(self, error_code: str, detail: str = ""):
        super().__init__(detail or error_code)
        self.error_code = error_code
        self.detail = detail or error_code


@dataclass
class Outcome:
    ok: bool
    retryable: bool
    error_code: str = ""
    detail: str = ""
    response_json: dict | None = None


def read_service_token() -> str:
    path = getattr(settings, "MODERATION_SERVICE_TOKEN_FILE", "")
    if not path:
        raise ClientError("token_unavailable", "no token file configured")
    try:
        raw = open(path, "r", encoding="utf-8").read().strip()
    except OSError as exc:
        raise ClientError("token_unavailable", str(exc)[:120]) from exc
    if not raw or raw.upper().startswith("INSECURE"):
        raise ClientError("token_unavailable", "token file empty or insecure")
    return raw


def send_classify_request(request_bytes: bytes) -> dict:
    """POST the exact stored bytes. Returns the parsed JSON response dict.
    Raises ClientError on transport/protocol problems."""
    token = read_service_token()
    base = getattr(settings, "MODERATION_SERVICE_URL", "http://moderation-service:8090")
    url = base.rstrip("/") + "/v1/classify"
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "Content-Length": str(len(request_bytes)),
    }
    try:
        resp = requests.post(
            url,
            data=request_bytes,
            headers=headers,
            timeout=(_CONNECT_TIMEOUT, _READ_TIMEOUT),
            allow_redirects=False,
        )
    except requests.Timeout as exc:
        raise ClientError("service_timeout") from exc
    except requests.RequestException as exc:
        raise ClientError("service_unreachable", str(exc)[:120]) from exc

    if resp.status_code in (301, 302, 303, 307, 308):
        raise ClientError("unexpected_redirect", f"status={resp.status_code}")
    ctype = (resp.headers.get("Content-Type") or "").split(";")[0].strip().lower()
    if resp.status_code == 200 and ctype != "application/json":
        raise ClientError("bad_content_type", ctype)
    length = int(resp.headers.get("Content-Length") or 0)
    if length > _MAX_RESPONSE_BYTES:
        raise ClientError("response_too_large")
    try:
        payload = resp.json()
    except ValueError as exc:
        if resp.status_code == 200:
            raise ClientError("bad_content_type") from exc
        payload = {}
    payload["_status"] = resp.status_code
    return payload


def label_from_status(status: int, payload: dict | None = None) -> Outcome:
    """Classify a service response status into worker-relevant outcome."""
    code = (payload or {}).get("error_code", "")
    if status == 200:
        if payload and "decisions" not in payload:
            return Outcome(ok=True, retryable=True, error_code="missing_decisions")
        return Outcome(ok=True, retryable=False, response_json=payload)
    default_code = "model_output_invalid" if status == 502 else f"service_status_{status}"
    return Outcome(
        ok=False,
        retryable=status in (429, 502, 503, 504) or code == "model_output_invalid",
        error_code=code or default_code,
        detail=str((payload or {}).get("detail", ""))[:200],
    )