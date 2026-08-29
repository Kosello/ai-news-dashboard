"""Durable, claimed moderation operations for Hermes review."""

from __future__ import annotations

import json
import uuid
from datetime import timedelta
from typing import Any

from django.db import transaction
from django.utils import timezone

from brain.models import BrainLog, Signal, SignalPublicationJob

CLAIM_LEASE = timedelta(minutes=10)
MAX_BATCH = 50


def _signal_payload(signal: Signal) -> dict[str, Any]:
    return {
        "id": signal.pk,
        "source": signal.get_source_display(),
        "title": signal.title,
        "url": signal.url,
        "author": signal.author,
        "published_at": signal.published_at.isoformat() if signal.published_at else None,
        "text": (signal.text or "")[:400],
        "ingest_run_id": signal.ingest_run_id,
    }


def _release_stale_claims(run_id=None) -> int:
    cutoff = timezone.now() - CLAIM_LEASE
    qs = Signal.objects.filter(
        moderation=Signal.Moderation.REVIEWING,
        moderation_claimed_at__lt=cutoff,
    )
    if run_id is not None:
        qs = qs.filter(ingest_run_id=run_id)
    return qs.update(
        moderation=Signal.Moderation.PENDING,
        moderation_claim_token="",
        moderation_claimed_at=None,
        moderation_claimed_by="",
    )


def claim_pending_signals(
    *,
    run_id=None,
    limit: int = 10,
    claim_token: str | None = None,
    claimed_by: str = "hermes",
) -> dict[str, Any]:
    """Atomically claim a bounded newest-first batch for one Hermes run."""
    limit = max(1, min(int(limit), MAX_BATCH))
    token = (claim_token or uuid.uuid4().hex).strip()
    if not token or len(token) > 64:
        raise ValueError("claim_token must contain 1-64 characters")
    claimed_by = (claimed_by or "hermes").strip()[:96]
    with transaction.atomic():
        _release_stale_claims(run_id)
        qs = Signal.objects.filter(moderation=Signal.Moderation.PENDING)
        if run_id is not None:
            qs = qs.filter(ingest_run_id=run_id)
        ids = list(
            qs.order_by("-published_at", "-pk")[:limit].values_list("pk", flat=True)
        )
        if ids:
            changed = Signal.objects.filter(
                pk__in=ids, moderation=Signal.Moderation.PENDING
            ).update(
                moderation=Signal.Moderation.REVIEWING,
                moderation_claim_token=token,
                moderation_claimed_at=timezone.now(),
                moderation_claimed_by=claimed_by,
            )
            if changed != len(ids):
                ids = list(
                    Signal.objects.filter(
                        moderation=Signal.Moderation.REVIEWING,
                        moderation_claim_token=token,
                    ).values_list("pk", flat=True)
                )
        signals = list(
            Signal.objects.filter(
                moderation=Signal.Moderation.REVIEWING,
                moderation_claim_token=token,
            ).order_by("-published_at", "-pk")
        )
    return {
        "claim_token": token,
        "claimed_by": claimed_by,
        "signals": [_signal_payload(signal) for signal in signals],
    }


def _log_moderation(signal: Signal, decision: str, moderator: str, reason: str) -> None:
    BrainLog.objects.create(
        stage=BrainLog.Stage.MODERATE,
        signal=signal,
        response=json.dumps(
            {"decision": decision, "moderator": moderator, "reason": reason[:500]},
            ensure_ascii=False,
        ),
        ok=True,
        duration_ms=0,
    )


def _decide_locked(signal, decision: str, moderator: str, reason: str) -> Signal:
    signal.moderation = decision
    signal.moderated_by = (moderator or "hermes")[:16]
    signal.moderation_claim_token = ""
    signal.moderation_claimed_at = None
    signal.moderation_claimed_by = ""
    signal.save(update_fields=[
        "moderation", "moderated_by", "moderation_claim_token",
        "moderation_claimed_at", "moderation_claimed_by", "updated_at",
    ])
    _log_moderation(signal, decision, moderator, reason)
    if decision == Signal.Moderation.APPROVED:
        SignalPublicationJob.objects.get_or_create(signal=signal)
    return signal


def decide_signal(
    signal_id: int,
    decision: str,
    *,
    moderator: str = "hermes",
    claim_token: str | None = None,
    reason: str = "",
):
    """Apply one decision, retaining compatibility with the old command."""
    try:
        signal_id = int(signal_id)
        decision = str(decision).strip().lower()
    except (TypeError, ValueError):
        return None, None, "signal_id and decision are invalid"
    decision = {"approve": Signal.Moderation.APPROVED, "reject": Signal.Moderation.REJECTED}.get(
        decision, decision
    )
    if decision not in {Signal.Moderation.APPROVED, Signal.Moderation.REJECTED}:
        return None, None, f"Unknown decision: {decision}"
    try:
        with transaction.atomic():
            signal = Signal.objects.select_for_update().get(pk=signal_id)
            if signal.moderation == Signal.Moderation.REVIEWING:
                if not claim_token or signal.moderation_claim_token != claim_token:
                    return signal, None, f"Signal {signal_id} is owned by another moderation claim"
            elif signal.moderation != Signal.Moderation.PENDING:
                return signal, None, f"Signal {signal_id} is not pending (currently {signal.moderation})"
            _decide_locked(signal, decision, moderator, reason)
            return signal, None, None
    except Signal.DoesNotExist:
        return None, None, f"Signal {signal_id} not found"


def apply_decisions(
    decisions: list[dict[str, Any]],
    *,
    claim_token: str,
    moderator: str = "hermes",
) -> list[Signal]:
    """Validate and atomically apply every decision belonging to a claim."""
    if not isinstance(decisions, list) or not decisions:
        raise ValueError("decisions must be a non-empty list")
    token = (claim_token or "").strip()
    if not token:
        raise ValueError("claim_token is required")
    ids = []
    normalized = []
    for item in decisions:
        if not isinstance(item, dict):
            raise ValueError("each decision must be an object")
        try:
            signal_id = int(item["id"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("each decision needs an integer id") from exc
        if signal_id in ids:
            raise ValueError(f"duplicate signal id: {signal_id}")
        decision = str(item.get("decision", "")).strip().lower()
        decision = {"approve": Signal.Moderation.APPROVED, "reject": Signal.Moderation.REJECTED}.get(
            decision, decision
        )
        if decision not in {Signal.Moderation.APPROVED, Signal.Moderation.REJECTED}:
            raise ValueError(f"invalid decision for signal {signal_id}: {decision}")
        ids.append(signal_id)
        normalized.append((signal_id, decision, str(item.get("reason") or "")[:500]))

    with transaction.atomic():
        signals = {
            signal.pk: signal
            for signal in Signal.objects.select_for_update().filter(
                pk__in=ids,
                moderation=Signal.Moderation.REVIEWING,
                moderation_claim_token=token,
            )
        }
        missing = [signal_id for signal_id in ids if signal_id not in signals]
        if missing:
            raise ValueError(f"signals are not owned by this claim: {missing}")
        result = []
        for signal_id, decision, reason in normalized:
            result.append(_decide_locked(signals[signal_id], decision, moderator, reason))
    return result


def pending_for_run(run_id) -> int:
    return Signal.objects.filter(
        ingest_run_id=run_id,
        moderation__in=(Signal.Moderation.PENDING, Signal.Moderation.REVIEWING),
    ).count()


def publication_pending_for_run(run_id) -> int:
    return SignalPublicationJob.objects.filter(
        signal__ingest_run_id=run_id,
        status__in=(
            SignalPublicationJob.Status.QUEUED,
            SignalPublicationJob.Status.RUNNING,
            SignalPublicationJob.Status.RETRYING,
        ),
    ).count()


def release_claim(claim_token: str) -> int:
    """Return all Signals in one failed claim to the pending queue."""
    token = (claim_token or "").strip()
    if not token:
        raise ValueError("claim_token is required")
    return Signal.objects.filter(
        moderation=Signal.Moderation.REVIEWING,
        moderation_claim_token=token,
    ).update(
        moderation=Signal.Moderation.PENDING,
        moderation_claim_token="",
        moderation_claimed_at=None,
        moderation_claimed_by="",
    )
