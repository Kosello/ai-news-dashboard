"""Plan Task 15: dedicated fenced moderation worker (implementation).

Loop: claim ready/expired batch -> exit transaction -> HTTP to
moderation-service -> apply under the same owner/epoch -> typed failure
recording with retry ladder. Fenced batch creation happens in the
coordination path (create_next_batch requires a dispatch id; the catch-up
path covers run-less signals).
"""
import json
import logging
import os
import socket
import time

from django.conf import settings
from django.utils import timezone

from ingest.moderation_batches import (
    apply_batch_response,
    claim_next_batch,
    create_catchup_batch,
    create_next_batch,
    record_batch_failure,
)
from ingest.moderation_client import label_from_status, send_classify_request
from django.db.utils import OperationalError


logger = logging.getLogger(__name__)


def _is_db_locked(exc: Exception) -> bool:
    msg = str(exc).lower()
    return "database is locked" in msg or "database table is locked" in msg



def _worker_id() -> str:
    return f"mod-worker-{socket.gethostname()[:24]}-{os.getpid()}"


def _hb() -> str:
    return getattr(settings, "MODERATION_WORKER_HEARTBEAT", "")


def _touch() -> None:
    path = _hb()
    if not path:
        return
    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w") as fh:
            fh.write(str(int(time.time())))
        os.replace(tmp, path)
    except OSError:
        logger.warning("heartbeat write failed", exc_info=True)


def heartbeat_is_stale(path: str, max_age_seconds: int = 300) -> bool:
    try:
        mtime = os.stat(path).st_mtime
    except OSError:
        return True
    return (time.time() - mtime) > max_age_seconds


def write_heartbeat(path: str = "") -> None:
    """Compatibility wrapper — heartbeat path can be passed explicitly."""
    if path:
        _write_heartbeat_at(path)
    else:
        _touch()


def _write_heartbeat_at(path: str) -> None:
    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w") as fh:
            fh.write(str(int(time.time())))
        os.replace(tmp, path)
    except OSError:
        logger.warning("heartbeat write failed", exc_info=True)


def _fail(batch_id, worker_id, lease_epoch, code, detail, retryable):
    try:
        record_batch_failure(
            batch_id,
            worker_id=worker_id,
            lease_epoch=lease_epoch,
            error_code=code,
            error=detail,
            retryable=retryable,
        )
    except Exception:
        logger.exception("record_batch_failure failed for batch %s", batch_id)


def process_one_batch() -> bool:
    """Claim and process at most one batch. True when work was done."""
    if not getattr(settings, "MODERATION_WORKER_ENABLED", False):
        return False
    worker_id = _worker_id()
    try:
        claimed = claim_next_batch(worker_id=worker_id)
    except OperationalError as exc:
        # Transient SQLite lock: no batch claimed, nothing to park. Log and
        # let the poll loop continue; the next iteration retries the claim.
        if _is_db_locked(exc):
            logger.warning("claim_next_batch hit a database lock; retrying next poll")
        else:
            logger.exception("claim_next_batch failed")
        _touch()
        return False
    if claimed is None:
        # catch-up for run-less signals; next dispatch batch is created by the
        # coordination path after dispatch completion, so do not loop here.
        created = create_catchup_batch()
        if created is not None:
            # Catch-up creation returns the database row so callers can inspect
            # the immutable batch. Claim it through the normal fencing path
            # before handing it to the HTTP/apply flow, which expects a
            # ClaimedBatch view rather than a raw ModerationBatch.
            claimed = claim_next_batch(worker_id=worker_id)
    if claimed is None:
        _touch()
        return False
    batch_id = claimed.batch_id
    lease_epoch = claimed.lease_epoch
    try:
        payload = send_classify_request(claimed.request_bytes)
    except Exception as exc:
        code = getattr(exc, "error_code", "service_error")
        logger.warning("batch %s send failed: %s", batch_id, code)
        _fail(batch_id, worker_id, lease_epoch, code, str(exc)[:500], True)
        _touch()
        return False
    except BaseException:
        # Simulated crash / SIGKILL-equivalent: leave the lease owned and the
        # batch IN_FLIGHT so it becomes reclaimable only after lease expiry.
        raise
    outcome = label_from_status(payload.get("_status", 500), payload)
    if not outcome.ok:
        _fail(
            batch_id, worker_id, lease_epoch,
            outcome.error_code or "service_error", outcome.detail, outcome.retryable,
        )
        _touch()
        return False
    clean = {k: v for k, v in payload.items() if k != "_status"}
    try:
        result = apply_batch_response(
            batch_id,
            raw_response=json.dumps(clean).encode(),
            worker_id=worker_id,
            lease_epoch=lease_epoch,
        )
    except OperationalError as exc:
        # Transient SQLite lock while applying the fenced response: park the
        # batch on the existing retry ladder instead of leaving the lease
        # stranded IN_FLIGHT for the full lease timeout.
        if _is_db_locked(exc):
            _fail(batch_id, worker_id, lease_epoch, "DATABASE_LOCKED", str(exc)[:500], True)
        else:
            raise
        _touch()
        return False
    if not result.ok:
        retryable = getattr(result, "replayed", False) is False and result.error_code in (
            "contract_invalid", "model_output_invalid",
        )
        _fail(batch_id, worker_id, lease_epoch, result.error_code, result.error, retryable)
    _touch()
    return True