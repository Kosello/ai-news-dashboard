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
