"""Authenticated event handoff from the NAS app to Hermes on the Pi."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import ssl
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from django.conf import settings


class ModerationWebhookError(RuntimeError):
    """A signed moderation dispatch failed at the transport boundary."""

    def __init__(self, message: str, *, status: int | None = None, retryable: bool = True):
        super().__init__(message)
        self.status = status
        self.retryable = retryable


def _webhook_url() -> str:
    return os.environ.get("HERMES_MODERATION_WEBHOOK_URL", "").strip()


def _secret_path() -> Path:
    return Path(
        os.environ.get(
            "HERMES_MODERATION_WEBHOOK_SECRET_FILE",
            "/run/secrets/hermes-moderation-webhook-secret",
        )
    )


def _secret() -> bytes:
    path = _secret_path()
    try:
        value = path.read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise ModerationWebhookError(
            "Hermes moderation webhook secret is unavailable",
            retryable=False,
        ) from exc
    if not value:
        raise ModerationWebhookError(
            "Hermes moderation webhook secret is empty",
            retryable=False,
        )
    return value.encode("utf-8")


def _ssl_context():
    if not _webhook_url().lower().startswith("https://"):
        return None
    ca_path = os.environ.get(
        "HERMES_MODERATION_CA_CERT",
        os.environ.get("BRAIN_CA_CERT", ""),
    ).strip()
    if ca_path and Path(ca_path).is_file():
        return ssl.create_default_context(cafile=ca_path)
    return ssl.create_default_context()


def build_moderation_request(run_id: int, dispatch_id: int, *, timestamp: int | None = None) -> Request:
    """Build a byte-stable V2-signed webhook request without sending it."""
    url = _webhook_url()
    if not url:
        raise ModerationWebhookError(
            "HERMES_MODERATION_WEBHOOK_URL is not configured",
            retryable=False,
        )
    secret = _secret()
    timestamp = int(time.time() if timestamp is None else timestamp)
    payload = {
        "event_type": "aks.moderation.requested",
        "environment": "development",
        "ingest_run_id": int(run_id),
        "dispatch_id": int(dispatch_id),
    }
    body = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    signed = str(timestamp).encode("ascii") + b"." + body
    signature = hmac.new(secret, signed, hashlib.sha256).hexdigest()
    request = Request(url, data=body, method="POST")
    request.add_header("Content-Type", "application/json")
    request.add_header("X-Webhook-Timestamp", str(timestamp))
    request.add_header("X-Webhook-Signature-V2", signature)
    request.add_header("X-Request-ID", f"aks-dev-moderation-{int(dispatch_id)}")
    return request


def send_moderation_webhook(run_id: int, dispatch_id: int, *, timeout: float = 45.0) -> dict:
    """Send one idempotent moderation event and return the gateway response."""
    request = build_moderation_request(run_id, dispatch_id)
    try:
        with urlopen(request, timeout=timeout, context=_ssl_context()) as response:
            status = int(response.status)
            raw = response.read(4096)
    except HTTPError as exc:
        retryable = exc.code == 429 or exc.code >= 500
        raise ModerationWebhookError(
            f"Hermes moderation webhook returned HTTP {exc.code}",
            status=exc.code,
            retryable=retryable,
        ) from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise ModerationWebhookError(
            "Hermes moderation webhook could not be reached",
            retryable=True,
        ) from exc

    if status not in (200, 202):
        raise ModerationWebhookError(
            f"Hermes moderation webhook returned HTTP {status}",
            status=status,
            retryable=status == 429 or status >= 500,
        )
    try:
        payload = json.loads(raw.decode("utf-8")) if raw else {}
    except (UnicodeDecodeError, json.JSONDecodeError):
        payload = {}
    return {"status": status, **payload}
