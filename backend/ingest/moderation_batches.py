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