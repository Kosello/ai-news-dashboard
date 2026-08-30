"""Plan Tasks 6-7 (+ amendment A2): immutable moderation batch creation.

create_next_batch(dispatch_id): claim up to `limit` pending Signals bound to an
eligible (execution_enabled) ModerationDispatch in ONE short transaction; the
canonical request snapshot (request_json + sha256) is written atomically with
the claim, before any networking happens.

create_catchup_batch(): same rules for run-less pending Signals (created by
brain.find_more), additionally gated by MODERATION_WRITES_ENABLED (default off).
"""
from __future__ import annotations

import logging
import uuid

from django.conf import settings
from django.db import transaction

from brain.models import ModerationBatch, ModerationBatchItem, ModerationDispatch, Signal
from ingest.moderation_contract import (
    MAX_BATCH_ITEMS,
    canonical_json_bytes,
    sha256_hex,
    signal_snapshot,
)

logger = logging.getLogger(__name__)

BATCH_LIMIT_DEFAULT = 8
POLICY_VERSION = "signal-desk-v1"


def _writes_enabled() -> bool:
    return bool(getattr(settings, "MODERATION_WRITES_ENABLED", False))


def signal_snapshot_fields(signal: Signal) -> dict:
    """Content-only snapshot (no id, no hash) — used for input_sha256."""
    snapshot = signal_snapshot(signal)
    snapshot.pop("input_sha256", None)
    return snapshot


def _signal_entry(sig: Signal) -> dict:
    snapshot = signal_snapshot_fields(sig)
    entry = {"id": sig.pk, "input_sha256": sha256_hex(canonical_json_bytes(snapshot))}
    entry.update(snapshot)
    return entry


def create_next_batch(dispatch_id: int, *, limit: int = 8) -> ModerationBatch | None:
    """Claim bounded pending Signals for one eligible dispatch (plan Task 7)."""
    return _create_batch(dispatch_id=dispatch_id, catchup=False, limit=limit)


def create_catchup_batch(*, limit: int = 8) -> ModerationBatch | None:
    """Claim run-less pending Signals (amendment A2); gated by MODERATION_WRITES_ENABLED."""
    if not _writes_enabled():
        return None
    return _create_batch(dispatch_id=None, catchup=True, limit=limit)


def _create_batch(*, dispatch_id, catchup: bool, limit: int) -> ModerationBatch | None:
    limit = max(1, min(int(limit), MAX_BATCH_ITEMS))
    with transaction.atomic():
        if catchup:
            dispatch = None
            run_id = None
            base = Signal.objects.filter(
                moderation=Signal.Moderation.PENDING, ingest_run__isnull=True
            )
        else:
            dispatch = ModerationDispatch.objects.filter(
                pk=dispatch_id, execution_enabled=True
            ).first()
            if dispatch is None:
                return None
            run_id = dispatch.ingest_run_id
            base = Signal.objects.filter(
                moderation=Signal.Moderation.PENDING, ingest_run_id=run_id
            )
        signal_ids = list(
            base.order_by("-published_at", "-pk").values_list("pk", flat=True)[:limit]
        )
        if not signal_ids:
            return None
        signal_rows = list(Signal.objects.filter(pk__in=signal_ids))

        request_id = uuid.uuid4().hex
        entries = [_signal_entry(s) for s in signal_rows]
        payload = {
            "environment": "development",
            "policy_version": POLICY_VERSION,
            "request_id": request_id,
            "schema_version": 1,
            "signals": entries,
        }
        request_bytes = canonical_json_bytes(payload)

        batch = ModerationBatch.objects.create(
            dispatch=dispatch,
            coordination=(
                ModerationBatch.CoordinationKind.CATCHUP
                if catchup
                else ModerationBatch.CoordinationKind.DISPATCH
            ),
            request_id=request_id,
            status=ModerationBatch.Status.READY,
            request_json=payload,
            request_sha256=sha256_hex(request_bytes),
            schema_version=1,
            policy_version=POLICY_VERSION,
            ingest_run_id=run_id,
        )

        # Conditional claim AFTER the batch row exists, in the same transaction:
        # row count must match exactly or the whole claim rolls back.
        claimed = Signal.objects.filter(
            pk__in=signal_ids, moderation=Signal.Moderation.PENDING
        ).update(
            moderation=Signal.Moderation.REVIEWING,
            moderation_claim_token=request_id,
            moderation_batch=batch,
        )
        if claimed != len(signal_ids):
            transaction.set_rollback(True)
            return None

        for ordinal, sig in enumerate(signal_rows):
            ModerationBatchItem.objects.create(
                batch=batch,
                signal=sig,
                ordinal=ordinal,
                input_sha256=_signal_entry(sig)["input_sha256"],
            )
        logger.info(
            "moderation batch created: request_id=%s items=%d coordination=%s",
            request_id,
            len(signal_rows),
            batch.coordination,
        )
        return batch


# ── Plan Tasks 8-9: lease claim, fencing, retry scheduling ──────────────
"""Plan Tasks 8-9 FINAL: lease claim, fencing, retry scheduling.

Appended to backend/ingest/moderation_batches.py (after Task 7 creation code).
"""
import logging
from datetime import timedelta

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from brain.models import ModerationBatch

logger = logging.getLogger(__name__)

# Amendment m1: fail-fast timeout invariant (lease > service > provider).
LEASE_SECONDS = 300
SERVICE_TIMEOUT = 100
PROVIDER_TIMEOUT = 90
if not (LEASE_SECONDS > SERVICE_TIMEOUT > PROVIDER_TIMEOUT > 0):  # pragma: no cover
    raise RuntimeError("timeout invariant violated: lease > service > provider required")

RETRY_DELAYS = (30, 120, 600)
MAX_ATTEMPTS = 5


class ClaimedBatch:
    """Stable view handed to the worker after a successful claim."""

    def __init__(self, batch):
        self.batch_id = batch.pk
        self.request_id = batch.request_id
        self.request_sha256 = batch.request_sha256
        self.request_bytes = canonical_json_bytes(batch.request_json)
        self.lease_epoch = batch.lease_epoch
        self.lease_expires_at = batch.lease_expires_at
        self.attempts = batch.attempts
        self.items = [
            {"ordinal": it.ordinal, "signal_id": it.signal_id, "input_sha256": it.input_sha256}
            for it in batch.items.all()
        ]


def _retry_delay(attempts: int) -> int:
    idx = min(max(int(attempts) - 1, 0), len(RETRY_DELAYS) - 1)
    return RETRY_DELAYS[idx]


def _claimable_qs(now):
    return (
        ModerationBatch.objects.filter(
            Q(status=ModerationBatch.Status.READY)
            | (Q(status=ModerationBatch.Status.RETRY_WAIT) & Q(next_attempt_at__lte=now))
            | (
                Q(status=ModerationBatch.Status.IN_FLIGHT)
                & (
                    Q(lease_owner="")
                    | Q(lease_expires_at__isnull=True)
                    | Q(lease_expires_at__lte=now)
                )
            )
        )
        .order_by("created_at", "pk")
    )


def claim_next_batch(worker_id: str, *, lease_seconds: int = LEASE_SECONDS):
    """Claim the oldest claimable batch for this worker with epoch fencing.

    A live foreign lease is never stolen. An expired lease (or ownerless
    IN_FLIGHT batch) is reclaimed with lease_epoch incremented by 1; the
    immutable request identity is unchanged.
    """
    now = timezone.now()
    with transaction.atomic():
        for candidate in _claimable_qs(now):
            if (
                candidate.status == ModerationBatch.Status.IN_FLIGHT
                and candidate.lease_owner
                and candidate.lease_expires_at
                and candidate.lease_expires_at > now
            ):
                continue  # live foreign lease
            new_epoch = candidate.lease_epoch + 1
            changed = ModerationBatch.objects.filter(
                pk=candidate.pk,
                status=candidate.status,
                lease_owner=candidate.lease_owner,
                lease_epoch=candidate.lease_epoch,
            ).update(
                status=ModerationBatch.Status.IN_FLIGHT,
                lease_owner=worker_id,
                lease_expires_at=now + timedelta(seconds=lease_seconds),
                lease_epoch=new_epoch,
                attempts=candidate.attempts + 1,
            )
            if changed != 1:
                continue  # raced; try next candidate
            fresh = ModerationBatch.objects.get(pk=candidate.pk)
            return ClaimedBatch(fresh)
    return None


def record_batch_failure(
    batch_id: int,
    *,
    worker_id: str,
    lease_epoch: int,
    error: str = "",
    error_code: str = "service_timeout",
    retryable: bool = False,
) -> bool:
    """Fenced failure recording: owner + epoch + unexpired lease must all match."""
    now = timezone.now()
    with transaction.atomic():
        fresh = ModerationBatch.objects.filter(pk=batch_id).first()
        if fresh is None:
            return False
        if (
            fresh.status != ModerationBatch.Status.IN_FLIGHT
            or fresh.lease_owner != worker_id
            or fresh.lease_epoch != lease_epoch
            or fresh.lease_expires_at is None
            or fresh.lease_expires_at <= now
        ):
            return False
        if retryable and fresh.attempts >= MAX_ATTEMPTS:
            # Retry ladder exhausted: park the batch for operator attention.
            retryable = False
        if retryable:
            fresh.status = ModerationBatch.Status.RETRY_WAIT
            fresh.next_attempt_at = now + timedelta(
                seconds=_retry_delay(fresh.attempts)
            )
        else:
            fresh.status = ModerationBatch.Status.BLOCKED
            fresh.next_attempt_at = None
        fresh.lease_owner = ""
        fresh.lease_expires_at = None
        fresh.last_error_code = (error_code or "")[:32]
        fresh.last_error = str(error or "")[:500]
        fresh.save(update_fields=[
            "status", "next_attempt_at", "lease_owner",
            "last_error_code", "last_error", "updated_at",
        ])
        logger.info(
            "moderation batch failure recorded: batch=%s code=%s retryable=%s",
            batch_id,
            fresh.last_error_code,
            retryable,
        )
        return True# ── Plan Tasks 10-11: fenced atomic response application ────────────────────


class ApplyResult:
    def __init__(self, ok: bool, error_code: str = "", detail: str = "", replayed: bool = False):
        self.ok = ok
        self.error_code = error_code
        self.error = detail
        self.replayed = replayed


def _dec_for(decisions, signal_id):
    for d in decisions:
        if d["id"] == signal_id:
            return d
    return None


def _result(ok, code="", detail="", replayed=False):
    res = ApplyResult(ok=ok, error_code=code, detail=detail or code)
    res.replayed = replayed
    return res


def apply_batch_response(batch_id: int, *, raw_response: bytes, worker_id: str,
                         lease_epoch: int) -> ApplyResult:
    """Fenced, all-or-nothing application of one validated service response.

    Plan Task 11 order: fence → revalidate stored request hash and exact item
    set → recompute current Signal hashes → apply all decisions → BrainLog
    audit rows → idempotent publication jobs → clear ownership → store the
    canonical response and complete the batch → advance the dispatch only when
    no pending/reviewing Signals remain for the run (amendment A8).
    """
    import json as _json

    from brain.models import BrainLog, SignalPublicationJob
    from ingest.moderation_contract import (
        ContractError,
        canonical_json_bytes,
        parse_service_response,
        sha256_hex,
    )

    now = timezone.now()
    response_digest = sha256_hex(raw_response)

    with transaction.atomic():
        fresh = ModerationBatch.objects.filter(pk=batch_id).first()
        if fresh is None:
            return _result(False, "batch_not_found")

        # Idempotent replay: an already committed identical response is a no-op.
        if fresh.status == ModerationBatch.Status.COMPLETED:
            if fresh.response_sha256 == response_digest:
                res = _result(True, replayed=True)
                return res
            return _result(False, "already_completed")

        if (
            fresh.status != ModerationBatch.Status.IN_FLIGHT
            or fresh.lease_owner != worker_id
            or fresh.lease_epoch != lease_epoch
            or fresh.lease_expires_at is None
            or fresh.lease_expires_at <= now
        ):
            return _result(False, "not_lease_owner")

        request_bytes = canonical_json_bytes(fresh.request_json)
        if sha256_hex(request_bytes) != fresh.request_sha256:
            return _result(False, "request_conflict")
        try:
            parsed = parse_service_response(raw_response, request_bytes)
        except ContractError as exc:
            return _result(False, "contract_invalid", str(exc))

        items = list(fresh.items.select_related("signal").order_by("ordinal"))
        expected_ids = {it.signal_id for it in items}
        decisions = parsed["decisions"]
        decision_ids = {d["id"] for d in decisions}
        if len(decisions) != len(items) or decision_ids != expected_ids:
            return _result(False, "incomplete_set")

        # Content binding: current Signal fields must still hash to the snapshot.
        for it in items:
            current = signal_snapshot(it.signal)
            current.pop("input_sha256", None)
            if sha256_hex(canonical_json_bytes(current)) != it.input_sha256:
                return _result(False, "content_changed", f"signal {it.signal_id}")

        by_id = {d["id"]: d for d in decisions}
        for it in items:
            sig = it.signal
            decision = by_id[sig.pk]["decision"]
            reason = by_id[sig.pk].get("reason", "")
            sig.moderation = (
                Signal.Moderation.APPROVED
                if decision == "approved"
                else Signal.Moderation.REJECTED
            )
            sig.moderated_by = "model-worker"
            sig.moderation_claim_token = ""
            sig.moderation_batch = None
            sig.save(update_fields=[
                "moderation", "moderated_by", "moderation_claim_token",
                "moderation_batch", "updated_at",
            ])
            BrainLog.objects.create(
                stage=BrainLog.Stage.MODERATE,
                signal=sig,
                response=_json.dumps(
                    {"decision": decision, "moderator": "model-worker", "reason": reason[:500]},
                    ensure_ascii=False,
                ),
                ok=True,
                duration_ms=0,
            )
            if sig.moderation == Signal.Moderation.APPROVED:
                SignalPublicationJob.objects.get_or_create(signal=sig)

        # R2: CAS the completion — a concurrently bumped epoch/owner aborts here.
        completed = ModerationBatch.objects.filter(
            pk=fresh.pk,
            status=ModerationBatch.Status.IN_FLIGHT,
            lease_owner=worker_id,
            lease_epoch=lease_epoch,
        ).update(
            status=ModerationBatch.Status.COMPLETED,
            completed_at=now,
            response_json=parsed,
            response_sha256=response_digest,
            lease_owner="",
            lease_expires_at=None,
        )
        if completed != 1:
            transaction.set_rollback(True)
            return _result(False, "fence_lost")

        # Amendment A8: dispatch advance is run-scoped, not batch-scoped.
        if fresh.ingest_run_id is not None:
            remaining = Signal.objects.filter(
                ingest_run_id=fresh.ingest_run_id,
                moderation__in=(Signal.Moderation.PENDING, Signal.Moderation.REVIEWING),
            ).count()
            if remaining == 0:
                ModerationDispatch.objects.filter(
                    ingest_run_id=fresh.ingest_run_id,
                ).update(status=ModerationDispatch.Status.MODERATED)

        logger.info(
            "moderation batch applied: batch=%s decisions=%d ok=True",
            batch_id,
            len(decisions),
        )
        return _result(True)
